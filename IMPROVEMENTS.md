# DnevnikTrade — План улучшений инфраструктуры

Roadmap: четыре этапа, выявленных при архитектурном обзоре. Каждый раскрыт в отдельный детальный план в `plans/`. Этап 4 (API/worker split) отменён после решения «все синки — on-demand от юзера»; файл оставлен в `plans/` как архив.

| # | Этап | Приоритет | Оценка | Зависимости | Детальный план |
|---|------|-----------|--------|-------------|----------------|
| 0 | On-demand sync (убираем периодические брокерские циклы) | 🔥🔥 Высший | ~2 ч | — | [plans/on_demand_sync.md](plans/on_demand_sync.md) |
| 1 | Observability (Sentry + `/health` + JSON-логи) | 🔥 Высокий | ~1 день | — | [plans/observability.md](plans/observability.md) |
| 2 | Alembic вместо стартовых `ALTER TABLE` | ⬆ Высокий | ~8–10 ч | — | [plans/alembic_migrations.md](plans/alembic_migrations.md) |
| 3 | Redis как внешнее состояние | ➡ Средний | ~2–3 дня | (1) желательно | [plans/redis_integration.md](plans/redis_integration.md) |
| ~~4~~ | ~~API/Worker split~~ | **отменён** | — | — | [plans/worker_split.md](plans/worker_split.md) (архив) |

Рекомендованная последовательность: **0 → 1 → 2 → 3**. Этап 0 — самый быстрый и снимает основной argument для этапа 4, поэтому сначала он. Дальше 1 и 2 независимы, их можно делать параллельно. Этап 3 удобнее с развёрнутой Sentry — будет видно, что ломается при переходе.

---

## 0. On-demand sync

Сейчас cTrader дёргается каждые 5 минут в `main.py:lifespan` через `ctrader_sync.start_sync_loop()`. Это единственный периодический брокерский синк — MT5, Bybit и Binance уже работают только по юзерскому триггеру (проверено). Решение: нормализовать cTrader под ту же схему и официально отказаться от идеи «бэкенд держит актуальное состояние во сне». Юзер жмёт «Синхронизировать» — синкаемся один раз.

**Что делается:** удалить одну строку `ctrader_sync.start_sync_loop()` из main.py, удалить мёртвый `_trigger_user_sync` из `routers/auth.py`, добавить мелкий throttle на `/connect-*` роутах через уже существующий `sync_status` (полный Redis-throttle придёт на этапе 3), обновить CLAUDE.md чтобы не врал про «5-минутные циклы».

**Почему сначала:** этап 4 (API/worker split) был придуман ровно для того, чтобы убрать брокерские циклы из API-процесса. После on-demand этой проблемы нет. Экономим ~4 дня работы. Плюс убираем лишние HTTP-запросы к Spotware от неактивных аккаунтов.

Полный план: **[plans/on_demand_sync.md](plans/on_demand_sync.md)**.

---

## 1. Observability

Без неё слепая диагностика прод-инцидентов: ошибки теряются, метрик нет, нет индикатора жив ли бэкенд и фоновые потоки. Окупается первым же инцидентом.

**Что делается:** Sentry (бэк + фронт) со скрабингом секретов, `/health` + `/health/detailed`, JSON-логи через `python-json-logger` с contextvars, UptimeRobot на `/health`.

**Ключевые тонкости:**
- `sentry_sdk.init` ставится до создания `FastAPI()`, чтобы middleware увидели его.
- `binance_sync.get_status()` отсутствует в коде — план требует добавить его по образцу `bybit_sync.py`.
- Явный список полей для скрабинга: `stripe-signature`, `authorization`, тела auth/billing webhook, все `*_password` / `*_api_key` / `*_api_secret` / `ctrader_*_token`.
- `traces_sample_rate=0.1`, `profiles_sample_rate=0.0` — под текущий трафик и бесплатный тариф.
- Логи через `RotatingFileHandler` (10 МБ × 5 файлов) — на Windows VPS нет journald/Docker collector.
- После этапа 0: `/health/detailed` поле `sync.*` трактуется как «идёт ли сейчас ручной синк», а не heartbeat демона — мониторинг не алертит на `state: "idle"` (это норма).

Полный план: **[plans/observability.md](plans/observability.md)**.

---

## 2. Alembic

Сейчас в `main.py`'s lifespan выполняется блок `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` + создание composite unique индексов. Работает, но нет истории, отката, безопасных миграций на большой таблице. Чем позже ввести Alembic, тем тяжелее baseline.

**Что делается:** `alembic init` внутри `backend/`, baseline текущей прод-схемы через диф pg_dump vs autogenerate, `alembic stamp head` на проде, удаление стартовых `ALTER TABLE` из `main.py`, интеграция `alembic upgrade head` в деплой (Docker и Windows VPS).

**Ключевые тонкости:**
- Прод накопил schema drift — baseline нельзя доверять одному autogenerate. План даёт A–N чек-лист сверки.
- Autogenerate неправильно видит 8 composite unique-индексов на `trades` (`uq_trades_user_{mt5_ticket,bybit_order_id,binance_trade_id,quik_trade_num,ctrader_deal_id,ctrader_order_id,external_id}` + `uq_import_templates_user_name`). Ручная правка обязательна.
- Enum `tradestatus` со значением `cancelled`, `BigInteger mt5_ticket`, `TIMESTAMPTZ` vs `TIMESTAMP`, server_default на boolean-колонках — всё с ручной правкой baseline.
- Большие таблицы: добавление колонки → backfill → `NOT NULL` тремя отдельными миграциями, индексы через `CREATE INDEX CONCURRENTLY`.
- `Base.metadata.create_all()` остаётся за флагом `DB_AUTO_CREATE=1` только для dev.
- Первая миграция после Alembic — добавление `Account.last_synced_at` (см. §3.5 плана on_demand_sync), чтобы UI показывал «последний синк» честно.

Полный план: **[plans/alembic_migrations.md](plans/alembic_migrations.md)**.

---

## 3. Redis как внешнее состояние

Сейчас всё критичное шэренное состояние в памяти одного процесса: `ws_manager`, rate-limiter, cTrader OAuth state, demo-счётчик. Это фиксирует `--workers 1` и не переживает рестарт. Redis развязывает эти руки.

**Что делается:** `redis:7-alpine` в docker-compose, Memurai на проде, клиент `redis>=5` (asyncio), миграция WS на pub/sub, rate-limiter через `INCR+EXPIRE`, cTrader OAuth state через `SET EX NX`, демо-счётчик через `INCR`, Redis-кэш курсов валют, sync-throttle `dt:rl:sync:{account_id}` (10 с TTL, подхватывается `/connect-*` роутами).

**Ключевые тонкости:**
- Библиотека — `redis>=5` (native asyncio), не устаревший `aioredis`.
- WS pub/sub: per-process subscriber task на `PSUBSCRIBE ws:user:*`, локальный dict сокетов остаётся как «кто на этом воркере».
- Fail-open для rate-limiter (Redis down — пропускаем с WARN), fail-closed для OAuth state (безопасность критичнее).
- Фазовый rollout: `REDIS_ENABLED=false` → демо-счётчик → rate-limit → sync-throttle → OAuth state → WS pub/sub (самое рисковое последним).
- Windows прод: Memurai Developer, не Upstash (10k команд/день не хватит на rate-limit).
- Мульти-воркер smoke-тест: `uvicorn --workers 2`, открытый сокет на воркере A получает уведомление от `_notify` на воркере B.

Полный план: **[plans/redis_integration.md](plans/redis_integration.md)**.

---

## ~~4. Разделение api / worker — отменён~~

Исходная мотивация — вынести брокерские sync-циклы из API-процесса, чтобы они не воровали CPU у event loop и не роняли API вместе с MT5-терминалом. После решения «все брокерские синки — on-demand» этой мотивации больше нет. Остающиеся фоновые демоны (`db_backup`, `gdrive_backup`, `subscription_expiry`, `demo_reseed`) суммарно потребляют секунды CPU в сутки — монолит-архитектура их тянет без проблем.

План архивирован в [plans/worker_split.md](plans/worker_split.md) — достать и переписать, если проект вырастет радикально (тяжёлые ML-джобы, стриминг котировок и т. п.).
