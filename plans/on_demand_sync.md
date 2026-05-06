# On-demand sync — план перевода всех брокерских синков на ручной режим

Убираем все периодические фоновые циклы синхронизации у брокерских движков. Юзер жмёт «Синхронизировать» — бэкенд один раз дёргает `_sync_one`. Дальше — тишина, пока юзер не нажмёт снова.

## 1. Цель и non-goals

**Цель.** Ни один брокерский аккаунт не синхронизируется без явного действия юзера. Это снимает с проекта нагрузку «держать живым терминал MT5 + 3 HTTP-клиента круглосуточно ради неактивных юзеров», убирает невидимые траты на API брокеров и упрощает инфраструктуру: не нужен worker-процесс, не нужны разговоры про масштабирование синк-потоков.

**Non-goals.**
- Убирать **не-брокерские** демоны. `db_backup`, `gdrive_backup`, `subscription_expiry`, `demo_reseed` — остаются в фоне. Они не ходят в торговые API, должны работать без юзера (бэкапы нужны всегда, истечения подписок проставляются на стороне платформы).
- Запрет на sync. UX кнопки «Синхронизировать» остаётся как есть.
- Добавлять глобальный rate limit уровня «5 запросов в минуту на юзера» — это попадёт в `plans/redis_integration.md`.
- Скрытый «авто-синк при логине» — у нас его и нет (см. §2.3).

## 2. Текущее состояние (актуально на момент плана)

### 2.1 Что уже on-demand

- **MT5** — нет `start_sync_loop` в `main.py:lifespan`. Дёргается только из `routers/accounts.py`: `/sync-all`, `/{id}/connect-mt5`. В `mt5_sync.py` есть `set_loop(loop)` — это сохраняется (нужно для WS-уведомлений из потока).
- **Binance** — то же самое. `sync_accounts_now` вызывается только из `/sync-all`, `/{id}/connect-binance`.
- **Bybit** — то же самое. Ручные триггеры `/sync-all`, `/{id}/connect-bybit`.

### 2.2 Что периодическое

- **cTrader** — `ctrader_sync.start_sync_loop()` в `backend/main.py:397`. Цикл раз в `settings.CTRADER_SYNC_INTERVAL_MINUTES` (по умолчанию 5 минут). Это единственный периодический брокерский цикл в проекте.

### 2.3 Мёртвый код

- `backend/routers/auth.py:16-33` — функция `_trigger_user_sync(user_id, db)` определена, но нигде не вызывается (проверено `grep -rn`). Предназначалась для автосинка при логине, но логика была вынесена в UI-триггер. Удаляем как часть этой же задачи.

### 2.4 Что есть для UX

- `backend/ctrader_sync.py:48` — `sync_status: {"state": "idle"|"running", "current_account": ...}`. Экспонируется через `/api/accounts/sync-status`. Есть у всех трёх движков (mt5, bybit, ctrader), у binance — проверить отдельно.
- На `Account` **нет колонки `last_synced_at`**. Для показа «последний синк» в UI сейчас используется `MAX(Trade.close_time)` — что, строго говоря, не то же самое (может быть старше фактической синхронизации, если новых закрытий не было).

## 3. Что меняется в коде

### 3.1 `backend/main.py`

Удалить строку:
```python
ctrader_sync.start_sync_loop()
```

Оставить как есть:
```python
mt5_sync.set_loop(loop)
bybit_sync.set_loop(loop)
ctrader_sync.set_loop(loop)
db_backup.start_backup_thread()
subscription_expiry.start_expiry_thread()
demo_reseed.start_demo_reseed_thread()
```

`set_loop` для cTrader остаётся: `sync_accounts_now` запускается из ручного треда (`routers/accounts.py:325`) и должен уметь пушить WS-уведомление через `run_coroutine_threadsafe(main_loop, ...)`.

### 3.2 `backend/ctrader_sync.py`

Функция `start_sync_loop()` сама по себе не удаляется — она помечается как deprecated (docstring-комментарий), чтобы можно было откатиться одним изменением в `main.py`, если передумаем. Позже (через ~месяц после прод-выката) удалить вместе с приватным `_sync_loop`-хелпером.

Docstring на уровне модуля тоже требует правки:
```python
"""cTrader sync engine.

Triggered on-demand from routers. No background thread — a user clicks
"Sync" on the Accounts page and ``sync_accounts_now`` runs once.
"""
```

Сейчас там написано «Background thread that polls every active cTrader account every N minutes» — противоречит реальности.

### 3.3 `backend/routers/auth.py`

Удалить функцию `_trigger_user_sync` и её единственный импорт (`threading`, если нигде больше не используется — проверить в контексте файла).

### 3.4 `CLAUDE.md`

В разделе «Sync engines» сейчас написано «Background thread (5-min cycle)» для каждого из четырёх движков. Переписать одним абзацем:

> **Sync engines** (`mt5_sync.py`, `bybit_sync.py`, `binance_sync.py`, `ctrader_sync.py`) — on-demand only. Triggered by UI button via `/api/accounts/{id}/connect-*` or `/api/accounts/sync-all`. Each engine runs `sync_accounts_now([ids])` in a background Thread, polls the broker once, upserts to DB with per-user dedup, calls `_notify(user_id)` to push a WS update. No periodic daemon.

В разделе «Cache invalidation flow» — добавить оговорку «only after user-triggered sync».

### 3.5 Опциональное: `Account.last_synced_at`

Чтобы UI аккуратно показывал «Последний синк: 2 дня назад», добавить колонку:

```python
# models.py Account
last_synced_at = Column(DateTime(timezone=True), nullable=True)
```

Заполняется в конце `_sync_one` для каждого движка:
```python
account.last_synced_at = datetime.now(timezone.utc)
db.commit()
```

**Пока откладываем** — ждём `plans/alembic_migrations.md`, чтобы не добавлять колонку через старый `ALTER TABLE IF NOT EXISTS` — а это деплой-костыль, от которого мы как раз уходим. До введения Alembic UI продолжает выводить `MAX(Trade.close_time)`, это не критично.

### 3.6 Frontend

Проверить в `frontend/app/dashboard/accounts/page.tsx`:
1. Кнопка «Синхронизировать» есть для каждого типа аккаунта (MT5/Binance/Bybit/cTrader). ✅ ожидаемо, они и так работали.
2. Во время синка показывается состояние (через `/api/accounts/sync-status` poll каждые 2–3 с).
3. После успеха — TanStack сам инвалидирует `["trades"]` через WS-push (работает уже сейчас).
4. **Удалить** любые тексты вроде «Синхронизируется каждые 5 минут автоматически» из i18n (`frontend/lib/i18n.ts`), если такие есть — grep по `каждые 5 минут`, `every 5 minutes`, `automatic sync`.

## 4. Throttle ручного синка

Без защиты юзер может задолбать кнопку и получить ban от Bybit (они пишут про 10 req/s на аккаунт) или Binance (1200 req/min на IP). Нужен серверный дросель.

### 4.1 Короткий горизонт (до введения Redis)

В каждом роуте `POST /api/accounts/{id}/connect-*` проверять `*_sync.get_status()`:
```python
status = ctrader_sync.get_status()
if status["state"] == "running" and account_id in status.get("queued_accounts", []):
    raise HTTPException(status_code=429, detail="Sync already in progress for this account")
```
Одно условие на все четыре роута. Защищает от двойного клика и от одновременных синков одного аккаунта.

### 4.2 После Redis (см. `plans/redis_integration.md`)

Добавить ключ `rl:sync:{account_id}` с TTL 10 секунд. Первая успешная постановка синка создаёт ключ, повторный клик в пределах 10 с получает 429. Это попадает в Redis-план как отдельный пункт (см. патч там).

### 4.3 Per-user daily cap (долгосрочно)

В будущем — ограничить, например, 50 ручных синков в день на юзера (на free-плане — 10). Не делаем сейчас: пока нет прецедентов, добавит frustration на ровном месте. Оставляем в back-log.

## 5. Тестирование

### 5.1 Smoke-тест (обязателен)

После выката:
1. Открыть `/dashboard/accounts`.
2. Для MT5 / Binance / Bybit / cTrader (по одному аккаунту каждого типа) нажать «Синхронизировать».
3. Наблюдать:
   - Badge «Синхронизация» появляется на секунды/минуты (в зависимости от типа).
   - `/api/accounts/sync-status` возвращает `state: "running"` → `state: "idle"`.
   - После завершения в `/dashboard/trades` появляются новые трейды (если они были).
   - Лог бэкенда: одна запись о начале синка, одна о завершении, никаких таймеров/циклов.
4. Подождать 10 минут — убедиться, что в логах нет повторного запуска cTrader-синка (раньше он шёл автоматически).

### 5.2 Regression-тест

Удалить пустую строку `ctrader_sync.start_sync_loop()` и запустить бэкенд → убедиться, что тесты зелёные, API отвечает, ручные триггеры работают.

### 5.3 Chaos

1. Два клика подряд по «Синхронизировать» у одного аккаунта. Ожидание: второй получает 429 (или не получает, если throttle ещё не добавлен — тогда хотя бы дедуп в БД защитит от дублей).
2. Синк во время потерянного интернета у бэка: сервис должен вернуть ошибку, не повиснуть.

## 6. Риски и оговорки

- **cTrader refresh token обновляется при логине**. В `routers/auth.py:_refresh_ctrader_tokens_for_user` фоновый поток после успешного `login` / `google_login` ротирует все refresh-токены юзера. Это не sync (никаких сделок), а только продление OAuth-сессии. Покрывает кейс «юзер заходит регулярно, но не жмёт Синхронизировать» — refresh-токен Spotware (30 дней) живёт пока юзер вообще логинится в приложение. Истечение остаётся возможным, только если юзер не заходит >30 дней — тогда `needs_reauth=True`, юзер видит подсветку «переподключите cTrader».
- **UX регрессия на «пассивных» юзерах**. Раньше юзер заходил в календарь и видел синхронизированные данные. Теперь — те, что были на момент последнего клика. Митигация: при входе на `/dashboard/accounts` автоматически запускать `/sync-status` и, если аккаунт не синкался >24ч, показать подсветку кнопки «Синхронизировать» (не сам синк, а приглашение нажать). Это UX-задача, не бэкендная; отдельным тикетом.
- **Binance-аккаунты ничего не ломают**. У binance_sync никогда не было периодического цикла, так что для него это чистый no-op.
- **Feature flag не нужен**. Изменение — удаление одной строки. Откат — одна строка обратно. Любая пропущенная регрессия чинится за 30 секунд.

## 7. Как связан с остальными этапами

- **С `plans/observability.md`** — в `/health/detailed` раздел «Sync daemons» теперь не показывает cTrader-heartbeat. Вместо этого показывает «последний успешный синк на аккаунт» (требует §3.5 — `last_synced_at`, так что полная версия появится после Alembic). Патч применяется отдельно.
- **С `plans/redis_integration.md`** — §4.2 этого плана (throttle через Redis) становится подпунктом там. Без Redis — обходимся §4.1.
- **С `plans/worker_split.md`** — отменяет его. Без периодических брокерских циклов выделенный worker не нужен, хватает текущей архитектуры. `plans/worker_split.md` переводится в архив.

## 8. Оценка

| Шаг | Время |
|---|---|
| Удалить `ctrader_sync.start_sync_loop()` из main.py + docstring-правка cTrader | 15 мин |
| Удалить `_trigger_user_sync` из auth.py | 10 мин |
| Throttle §4.1 (status-based) во все четыре роута | 30 мин |
| Правка `CLAUDE.md` (2 раздела) | 15 мин |
| i18n grep + правка текстов «каждые 5 минут» (если такие есть) | 20 мин |
| Smoke-тест по четырём брокерам | 40 мин |
| **Итого** | **~2 часа** |

Добавление колонки `last_synced_at` — ещё ~1 час, но отложено до Alembic.

## 9. File-by-file deliverables

- `backend/main.py` — удалить строку 397 (`ctrader_sync.start_sync_loop()`).
- `backend/ctrader_sync.py` — правка module docstring; `start_sync_loop` помечается deprecated (комментарий), тело остаётся, чтобы откат был атомарным.
- `backend/routers/auth.py` — удалить `_trigger_user_sync` (строки 16–33); проверить импорты на мёртвый `threading`.
- `backend/routers/accounts.py` — в каждый из четырёх `connect-*` роутов и `sync-all` добавить проверку §4.1 (throttle на уровне sync_status).
- `CLAUDE.md` — правка раздела «Sync engines», правка «Cache invalidation flow».
- `frontend/lib/i18n.ts` — grep и правка упоминаний периодического синка, если они есть.
- `frontend/app/dashboard/accounts/page.tsx` — проверить (не правка по умолчанию), что UI-состояние sync-кнопки корректно отражает отсутствие периодики.
- `plans/worker_split.md` — шапка с пометкой об архивации (делается в связанной задаче, не в этом плане).
- `plans/observability.md`, `plans/redis_integration.md` — малые патчи (делаются в связанной задаче, не в этом плане).
- `IMPROVEMENTS.md` — перекрёстное обновление: этот план выходит на приоритет 0.

## 10. Ready-to-execute checklist

- [ ] `grep -n "start_sync_loop" backend/main.py` — убедиться, что только одна строка (у cTrader).
- [ ] Удалить строку.
- [ ] `grep -rn "_trigger_user_sync" backend/` — убедиться, что ноль вызовов.
- [ ] Удалить функцию `_trigger_user_sync` в `routers/auth.py`.
- [ ] Обновить docstring в `backend/ctrader_sync.py`.
- [ ] Добавить throttle (§4.1) в `routers/accounts.py` — 4 роута + `/sync-all`.
- [ ] Обновить секцию «Sync engines» в `CLAUDE.md`.
- [ ] `grep -rn "каждые 5 минут\|every 5 minutes\|automatic sync" frontend/lib/` — поправить найденное.
- [ ] Локально: рестарт бэка, smoke для четырёх брокеров.
- [ ] Прод: деплой в тихое окно, проверка по Sentry (после landing этапа 1) и логам, что нет `CTRADER sync started` без юзерского триггера.
- [ ] Через 24 часа: посмотреть логи — убедиться, что никаких фоновых синков не осталось.
- [ ] Через месяц: окончательно удалить `start_sync_loop` и `_sync_loop` из `ctrader_sync.py`.
