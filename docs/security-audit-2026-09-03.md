# Аудит безопасности DnevnikTrade — 2026-09-03

**Метод.** Статический обзор кода бэкенда (FastAPI) и фронтенда (Next.js),
`npm audit` по `frontend/package-lock.json`, поиск секретов по всей истории git.
Динамическое тестирование на живом стенде не проводилось. Всё, что зависит от
конфигурации nginx/Cloudflare (её нет в репозитории), помечено как «проверить».

**Итог.** Классических IDOR («любой пользователь читает чужие данные») не найдено:
практически все эндпоинты корректно ограничивают выборку по `user_id`, загрузки
отдаются только после проверки владельца, вебхук Stripe проверяет подпись, ключи
брокеров шифруются Fernet, секретов в истории git нет. Найдено **3 проблемы
высокой важности, 7 средней** и ряд низких / hardening.

## Статус исправлений (обновлено 2026-09-03, та же ветка)

Регрессионные тесты: `backend/tests/test_security_hardening.py`,
`backend/tests/test_trading_lock.py`, `backend/tests/test_email_verification_policy.py`,
обновлены `test_global_rate_limit.py`, `test_login_rate_limit.py`, `test_ctrader_endpoints.py`.

| # | Важность | Проблема | Статус |
|---|---|---|---|
| 1 | Высокая | Гонка при live-торговле MT5 | ✅ исправлено — `_terminal_session` (лок + проверка счёта), границы `OrderRequest` |
| 2 | Высокая | Перехват аккаунта: непроверенный email + Google | ✅ исправлено — вход Google в неподтверждённый аккаунт ротирует пароль и верифицирует; ✅ строгая политика: без подтверждения email вход невозможен (`REQUIRE_EMAIL_VERIFICATION`), публичный resend, автоудаление пустых неподтверждённых (без данных и без платёжной истории) через 30 дней (`unverified_cleanup`). ❌ lower-case email — не сделано (нужна миграция) |
| 3 | Высокая | `is_active` не проверяется | ✅ исправлено — login / сессия / WS / sliding refresh / Google; деактивация убивает живые токены |
| 4 | Средняя | Демо-аккаунт без лимитов | ✅ исправлено — демо ключуется по IP во всех лимитерах, `/auth/demo` и `preview-csv` лимитированы, `check_not_demo` на `/auth/me`, feature-request, tags, billing |
| 5 | Средняя | Захват чужого крипто-платежа по TX hash | ❌ осталось — нужна переработка потока оплаты (уникальная сумма / on-chain проверка) |
| 6 | Средняя | Rate limit доверяет заголовкам IP | ✅ код: заголовки принимаются только от доверенного прокси (`TRUSTED_PROXIES`, loopback), порядок `CLIENT_IP_HEADERS`, `X-Forwarded-For` читается справа налево; Cloudflare перед сайтом подтверждён по DNS. ⚠️ инфраструктура: firewall origin на диапазоны Cloudflare и `proxy_set_header` в nginx — см. раздел «nginx / Cloudflare» ниже, проверить руками |
| 7 | Средняя | Уязвимые npm-зависимости | ✅ исправлено — next 16.3.4, axios 1.20.0, @tiptap/* 3.31.2, `npm audit fix`: 0 уязвимостей; tsc/lint/jest/build зелёные |
| 8 | Средняя | Python-зависимости | ✅ исправлено — `backend/requirements.lock` (pip-compile, Python 3.13), CI и прод ставят из него; `ctrader-open-api` вынесен в опциональный `requirements-ctrader.txt`, т.к. жёстко пинит Twisted 24.3/pyOpenSSL 24.1/protobuf 3.20.1/requests 2.32.3 (20 известных CVE через cryptography 42 и др.). `python-jose` заменён на `PyJWT` (тот же HS256, без транзитивных `ecdsa`/`rsa`), `cryptography` объявлен явно. `pip-audit -r requirements.lock`: 0 находок |
| 9 | Средняя | Статус синка утекает между пользователями | ✅ исправлено — движки помечают `user_id` запуска, роутер скрывает чужие `current_account`/ошибки |
| 10 | Средняя | Токен сброса пароля многоразовый | ✅ исправлено — токен с `iat` раньше `password_changed_at` отклоняется |
| 11 | Низкая | cTrader callback | ✅ исправлено — `postMessage` только на origin `APP_URL`; личность пользователя только по одноразовому `state` (из URL или из httpOnly-cookie `ctrader_oauth_state`, которую ставит `/authorize`), fallback на session-cookie удалён |
| 12 | Низкая | Удаление общих тегов | ✅ исправлено — удалять можно только свои |
| 13 | Низкая | Админ может выдать `is_admin` демо | ✅ исправлено |
| 14 | Низкая | `/internal/notify` | ✅ исправлено — маршрут и `INTERNAL_KEY` удалены (вызовов в коде не было) |
| 15 | Низкая | Заголовки безопасности | ✅ исправлено — HSTS + Permissions-Policy на фронте, `nosniff` на API, Content-Security-Policy в `frontend/proxy.ts`: строгая (nonce + sha256 для своих inline-сниппетов, без `unsafe-inline`) для `/dashboard` и `/admin`, мягкая для публичных prerendered-страниц; проверено headless-Chromium на 14 страницах |
| 16 | Низкая | CSRF на `/auth/demo`, `/auth/logout` | ✅ исправлено — проверка `Origin` |
| 17 | Низкая | JWT в теле ответа логина | ✅ исправлено — `/auth/login`, `/auth/google`, `/auth/demo` возвращают `{ok: true}`, токен только в httpOnly-cookie |
| 18 | Низкая | Нет абсолютного срока сессии / отзыва при logout | ❌ осталось (дизайн-решение) |
| 19 | Низкая | `SECRET_KEY` без проверки | ✅ частично — предупреждение в логе при старте, если короче 32 символов; жёсткий отказ не включён |
| 20 | Низкая | `date` в журнале не валидируется | ✅ исправлено |
| 21 | Низкая | Перечисление пользователей | ❌ осталось (UX-компромисс) |
| 22 | Низкая | Алфавит username | ❌ осталось (продуктовое решение — кириллица допустима сейчас) |
| 23 | Низкая | CI | ✅ исправлено — `permissions: contents: read`, lint блокирующий, `dependency-audit` job |
| 24 | Низкая | Регистр email | ❌ осталось (нужна миграция данных) |
| 25 | Низкая | Внешние картинки в дневнике | ❌ осталось (продуктовое решение) |
| 26 | Низкая | Параметры импорта | ✅ исправлено — `currency` ≤ 10 символов, `tz_offset` в [-14, 14] |

## Сводка

| # | Важность | Проблема | Где |
|---|---|---|---|
| 1 | Высокая | Гонка при live-торговле MT5: ордер может уйти на чужой счёт | `backend/routers/trading.py` |
| 2 | Высокая | Перехват аккаунта: непроверенный email + вход через Google | `backend/routers/auth.py:310-368` |
| 3 | Высокая | `User.is_active` нигде не проверяется, бан админом не работает | `backend/auth.py`, `backend/routers/auth.py` |
| 4 | Средняя | Демо-аккаунт = анонимный канал без лимитов (DoS, спам, запись) | `backend/main.py:108`, `backend/routers/trades.py:3848` |
| 5 | Средняя | Захват чужого крипто-платежа по TX hash | `backend/routers/crypto_billing.py:103-148` |
| 6 | Средняя | Rate limit по IP доверяет подделываемым заголовкам | `backend/rate_limit.py:28-55` |
| 7 | Средняя | Уязвимые версии npm-зависимостей (next, axios, tiptap, …) | `frontend/package.json` |
| 8 | Средняя | Python-зависимости без lock-файла; `protobuf==3.20.1` с CVE | `backend/requirements.txt` |
| 9 | Средняя | Статус синка утекает между пользователями | `backend/routers/accounts.py:140-166` |
| 10 | Средняя | Токен сброса пароля многоразовый | `backend/routers/auth.py:569-603` |
| 11–26 | Низкая | см. раздел «Низкие / hardening» | |

Ссылки на строки ниже относятся к состоянию кода **до** исправлений (коммит `096a030`).

---

## Высокая важность

### 1. Гонка в live-торговле MT5 — ордер на чужом счёте

**Где:** `backend/routers/trading.py` — `_login_account()` (стр. 16–25),
`place_order` (188–268), `close_position` (271–314), `cancel_order` (317–339).

**Суть.** Терминал MetaTrader5 в процессе один: `mt5.login()` переключает
*весь* терминал на указанный счёт. Синк (`mt5_sync.py`) сериализует доступ через
`_terminal_lock`, а роутер торговли этот лок **не берёт** вообще. Хендлеры
объявлены как `def`, поэтому FastAPI выполняет их параллельно в threadpool.

**Сценарий.** Пользователь A вызывает `POST /trading/order`, между его
`mt5.login()` и `mt5.order_send()` пользователь B делает свой `login()` (или
кто-то запустил `connect-mt5` и синк переключил терминал). `order_send` A
исполняется на счёте B. Аналогично `cancel_order` шлёт `TRADE_ACTION_REMOVE`
по тикету на тот счёт, который сейчас залогинен. Дополнительно после
`login()` не проверяется, что терминал реально на нужном счёте
(`_verify_account` из `mt5_sync.py` здесь не используется), а `OrderRequest`
не ограничивает `volume` / `deviation` / длину `comment`.

**Рекомендация.**

```python
# trading.py
from ..mt5_sync import _terminal_lock, _verify_account

@router.post("/order")
def place_order(...):
    account = _get_mt5_account(data.account_id, user, db)
    with _terminal_lock:                      # держим лок на весь цикл login→send
        _login_account(mt5, account)
        if not _verify_account(mt5, account.mt5_login, account.name):
            raise HTTPException(503, "MT5 account mismatch")
        ...
        result = mt5.order_send(request)
```

Плюс `volume: float = Field(gt=0, le=…)`, `deviation: int = Field(ge=0, le=1000)`,
`comment: str = Field(max_length=31)` (лимит MT5).

### 2. Перехват аккаунта через непроверенный email + Google-вход (pre-hijacking)

**Где:** `backend/routers/auth.py` — `register` (204), `login` (255),
`_upsert_google_user` (310, поиск по email на стр. 330); `backend/auth.py:107`
`get_current_user`.

**Суть.** Регистрация создаёт полностью рабочий аккаунт без подтверждения
email: `is_verified` не проверяется ни при логине, ни в `get_current_user`
(единственные использования — статистика админки и `resend-verification`).
Google-вход находит существующего пользователя по email и логинит в него, не
проверяя, что владение этим email когда-либо подтверждалось, и не трогая пароль.

**Сценарий.** Атакующий регистрирует `victim@gmail.com` со своим паролем.
Позже жертва нажимает «Войти через Google» — попадает в аккаунт атакующего
(выглядит как новый, пустой). Жертва подключает брокерские API-ключи, ведёт
журнал. Атакующий в любой момент входит по своему паролю: видит все сделки,
дневник, запускает синки по чужим ключам. Классическая схема
«account pre-hijacking» (Sudhodanan & Paverd, 2022).

**Рекомендация.**
- В `_upsert_google_user`, если найден существующий пользователь с
  `is_verified == False`: сбросить пароль (`hash_password(secrets.token_hex(32))`),
  поставить `password_changed_at = now` (убивает чужие сессии) и `is_verified = True`
  — Google подтвердил владение адресом. Либо отказывать во входе и просить
  подтвердить email.
- Требовать подтверждение email хотя бы для чувствительных действий
  (добавление брокерских ключей, биллинг, партнёрка) или для логина вообще;
  удалять неподтверждённые аккаунты через N дней.
- Нормализовать email в lower-case при регистрации и поиске (сейчас
  `Victim@x.com` и `victim@x.com` — два разных пользователя, см. п. 24).

### 3. `is_active` не enforced — бан пользователя админом не работает

**Где:** `backend/auth.py` (`get_current_user`, `get_user_from_token`),
`backend/routers/auth.py` (`login`, `_upsert_google_user`),
`backend/main.py:137` (`_sliding_refresh_allowed`).

**Суть.** Админка умеет ставить `is_active=False` (`UserAdminUpdate`), но
ни один из путей аутентификации это поле не смотрит (единственные проверки —
для партнёров в `_resolve_referrer` и `award_partner_commission`).
Деактивированный пользователь продолжает логиниться, а sliding-session
продлевает его текущие сессии.

**Рекомендация.** Проверять `user.is_active` в `get_current_user`,
`get_user_from_token`, `login`, `_upsert_google_user` и `_sliding_refresh_allowed`
(401/403 «Account disabled»); при деактивации проставлять
`password_changed_at = now`, чтобы моментально отозвать выданные токены.

---

## Средняя важность

### 4. Демо-аккаунт — анонимный канал без лимитов

**Где:** `backend/routers/auth.py:489` (`demo_login`), `backend/main.py:108`
(исключение demo из `GlobalRateLimitMiddleware`), `backend/routers/trades.py:230,
1290` (исключение из `heavy_read_limiter`), `trades.py:3848` (`preview_csv`).

**Суть.** `POST /auth/demo` без rate limit выдаёт полноценную сессию любому
анониму. Демо-пользователь намеренно исключён из глобального и «тяжёлого»
лимитеров, поэтому анонимно и без ограничений доступны:
- `GET /trades/analytics` — полный пересчёт по всей выборке демо на каждый вызов;
- `GET /trades/?page_size=5000`;
- `POST /trades/preview-csv` — нет ни `check_not_demo`, ни лимитера; до 10 МБ
  XLSX целиком парсится openpyxl в памяти (xlsx — это zip, «бомба» в пару МБ
  раскрывается в сотни МБ XML). На одном uvicorn-воркере это дешёвый DoS.

Кроме того, демо может **писать**, потому что `check_not_demo` отсутствует в:
- `PATCH /auth/me` (auth.py:627) — меняет `base_currency` всем демо-посетителям;
- `POST /auth/feature-request` (auth.py:608) — неограниченный спам записями по 5 КБ;
- `POST /tags/`, `DELETE /tags/{id}` (tags.py:23, 33);
- `POST /billing/checkout`, `/billing/sync`, `/billing/portal`
  (stripe_billing.py:249, 278, 338) — любой посетитель создаёт Stripe-customer
  для демо-пользователя и получает доступ к его Customer Portal.

**Рекомендация.** Не исключать демо из лимитов, а ключевать его запросы по IP
(`client_ip`) вместо `sub`; добавить per-IP лимитер на `/auth/demo` и
`trade_import_limiter` на `preview-csv`; добавить `check_not_demo` в
перечисленные write-эндпоинты; на `feature-request` — лимит вида 5/сутки.

### 5. Захват чужого крипто-платежа по TX hash

**Где:** `backend/routers/crypto_billing.py` — `crypto_info` (75),
`submit_payment` (103–148), уникальность `tx_hash` (124 + unique index).

**Суть.** Адрес кошелька доступен любому залогиненному (включая демо). Хэш
транзакции — публичная информация в Tronscan, а `tx_hash` уникален глобально:
«кто первый прислал, тот и владелец». Админ сверяет только сумму on-chain и
не может определить, кто отправитель.

**Сценарий.** Атакующий следит за входящими на кошелёк; увидев перевод на
129 USDT, за секунды отправляет его хэш от своего аккаунта (лимит 3/час не
мешает). Админ видит правдоподобный pending с совпадающей суммой и подтверждает
— атакующий получает год Pro, а честный плательщик получает 409 «already
submitted» и идёт в поддержку.

**Рекомендация.** Привязывать платёж к пользователю *до* перевода: создавать
намерение с уникальной суммой (например 129 + случайные копейки) и/или
требовать адрес отправителя; при submit проверять on-chain (TronGrid API):
`to == наш кошелёк`, сумма совпадает с намерением, транзакция свежая;
показывать админу ожидаемого отправителя/сумму; давать админу переназначать
хэш вместо жёсткого 409.

### 6. Rate limit по IP доверяет подделываемым заголовкам

**Где:** `backend/rate_limit.py:28-55` (`client_ip`), используется в
`login`, `register`, `economic_calendar`.

**Суть.** Берётся `CF-Connecting-IP`, затем **первый** элемент
`X-Forwarded-For`, затем `X-Real-IP`. Это безопасно только если nginx
*перезаписывает* эти заголовки. Типовой конфиг
`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` *дописывает*
к клиентскому значению — первый элемент остаётся под контролем клиента;
`CF-Connecting-IP` nginx по умолчанию пропускает как есть, так что любой,
кто дошёл до origin в обход Cloudflare, ставит произвольное значение.

**Последствия.** Обход `login_limiter` (5/5 мин) и `register_limiter` →
credential stuffing по многим аккаунтам (per-account лимит 10/15 мин спасает
только отдельный аккаунт), массовая регистрация, обход лимита календаря.

**Рекомендация (проверить конфиг).** В nginx использовать `ngx_http_realip_module`
(`set_real_ip_from` с диапазонами Cloudflare, `real_ip_header CF-Connecting-IP`)
и передавать наверх только `X-Real-IP $remote_addr`, обнуляя
`CF-Connecting-IP`/`X-Forwarded-For` от клиента; закрыть origin firewall-ом на
IP Cloudflare. В коде читать один настроенный заголовок и брать **последний**
hop `X-Forwarded-For`, а не первый.

### 7. Уязвимые версии npm-зависимостей

`npm audit --omit=dev` по lock-файлу: **32 уязвимости (13 high)** в prod-зависимостях.

| Пакет | Сейчас | Нужно | Что важно |
|---|---|---|---|
| `next` | 16.1.7 | 16.3.4 | Middleware/Proxy bypass через segment-prefetch (обходит гейт `proxy.ts` для `/dashboard`, `/admin` — это только SEO/UX-гейт, бэкенд защищает данные), DoS в Server Components, cache poisoning редиректов middleware, XSS при CSP nonce; вложенные `sharp` <0.35.0 (libvips CVE-2026-33327/33328/35590/35591, используется `next/image`) и `postcss` ≤8.5.22 |
| `axios` | 1.13.6 | 1.20.0 | SSRF через NO_PROXY (только SSR), prototype-pollution гаджеты, CRLF в multipart |
| `@tiptap/*` | 3.20.4 | ≥3.30.4 | `mergeAttributes()` prototype pollution → исполняемые DOM-атрибуты. **Важно:** HTML дневника ученика рендерится в браузере ментора (`JournalContent.tsx` → `editor.commands.setContent(html)`), так что XSS в парсере TipTap = межпользовательский XSS. Сейчас HTML фильтруется схемой ProseMirror (скрипты/обработчики отбрасываются) — так и оставить, но обновиться |
| транзитивные | | `npm audit fix` | `form-data`, `follow-redirects`, `qs`, `fast-uri`, `js-yaml`, `nanoid`, … |

**Рекомендация.** `npm audit fix`, поднять `next`/`axios`/`@tiptap/*`, добавить
в CI `npm audit --omit=dev --audit-level=high` (сейчас CI делает
`npm run lint || true` и аудита нет), включить Dependabot.

### 8. Python-зависимости: нет lock-файла, floor-версии пропускают известные CVE

**Где:** `backend/requirements.txt` (стр. 9, 12, 19, 25).

- Только нижние границы (`>=`) — прод получает то, что `pip` разрешил в день
  установки; воспроизводимости и аудита нет.
- `python-jose>=3.3.0`: 3.3.0 уязвим к CVE-2024-33663 (algorithm confusion;
  смягчено жёстким `algorithms=["HS256"]`) и CVE-2024-33664 (JWT-bomb DoS,
  **не** смягчено) — исправлено в 3.4.0.
- `python-multipart>=0.0.9`: CVE-2024-53981 (DoS multipart-парсера, все
  upload-эндпоинты) — исправлено в 0.0.18.
- `Pillow>=10.0.0`: CVE-2023-50447 (fixed 10.2.0), CVE-2024-28219 (fixed
  10.3.0) — Pillow декодирует пользовательские загрузки.
- `protobuf==3.20.1` (жёсткий пин под `ctrader-open-api`): CVE-2022-1941
  (fixed 3.20.2) и CVE-2025-4565 (неограниченная рекурсия, в ветке 3.x не
  исправлено) — парсит сообщения с сервера cTrader (фича сейчас выключена).

**Рекомендация.** Сгенерировать lock (`pip-compile` или `pip freeze >
requirements.lock`) и ставить на проде из него; поднять floor-ы
(`python-jose>=3.4.0` или перейти на `PyJWT`, `python-multipart>=0.0.18`,
`Pillow>=10.3.0`); добавить `pip-audit -r backend/requirements.txt` в CI;
для protobuf — проверить, есть ли версия `ctrader-open-api` под protobuf 4/5,
либо выносить cTrader-клиент в отдельный процесс/venv.

### 9. Статус синка утекает между пользователями

**Где:** `backend/routers/accounts.py:140-166` (`get_sync_status`) отдаёт
модульные глобальные `sync_status` из `mt5_sync`, `bybit_sync`, `binance_sync`,
`ctrader_sync`.

**Суть.** `current_account` = `account.name` того, кто синкается прямо сейчас
(имя чужого счёта), `account_errors` = `{account_id: error}` по MT5-счетам
**всех** пользователей, `errors_by_broker` — последняя ошибка любого
пользователя. Утечка низкой чувствительности (имена, id, коды ошибок;
креды вырезаются `safe_errors`), плюс путаница в UI («у меня чужая ошибка»).

**Рекомендация.** Хранить статус per-user (`sync_status[user_id]`) или
фильтровать `current_account` / `account_errors` по id счетов запрашивающего.

### 10. Токен сброса пароля многоразовый

**Где:** `backend/routers/auth.py:569-603` (`reset_password`).

**Суть.** Проверяются только `type == "reset"` и срок (1 ч). После успешного
сброса та же ссылка продолжает работать до истечения — утёкший URL (история
браузера, referrer, логи прокси, расшаренный экран) позволяет сменить пароль
ещё раз. Нужная проверка уже есть в кодовой базе —
`token_invalidated_by_password_change()`.

**Рекомендация.** Отклонять reset-токен, если его `iat` раньше
`user.password_changed_at`; опционально хранить `jti` для строгой одноразовости.

---

## Низкие / hardening

11. **cTrader OAuth callback** (`backend/routers/ctrader_oauth.py:167-247`).
    Без `state` идёт fallback на cookie сессии (стр. 199) — GET с побочным
    эффектом, вызываемый кросс-сайтово; `_callback_html` шлёт `link_state` и
    список счетов (номера, балансы, брокер) в `window.opener` с targetOrigin
    `'*'` (стр. 70). Страница атакующего может `window.open` URL согласия
    Spotware с нашим `client_id`; после согласия жертвы callback выполняется под
    её cookie, и opener атакующего получает её список счетов. Токены сервер не
    отдаёт, `/link` требует cookie жертвы. Фича за `CTRADER_ENABLED=false`.
    Исправить: требовать `state`, targetOrigin = `settings.APP_URL`.
12. **Общие теги удаляет кто угодно** (`backend/routers/tags.py:33`).
    `DELETE /tags/{id}` матчит и legacy-теги с `user_id IS NULL`, общие для
    всех — любой пользователь удаляет их для всех. Ограничить своими тегами,
    смигрировать legacy-теги в per-user копии.
13. **Админ может выдать `is_admin` демо-пользователю**
    (`backend/routers/admin.py:336-344`): защищён только `is_partner`.
    `is_admin=True` на `demo` = каждый посетитель становится админом.
    Добавить guard на `is_admin`/`is_verified`/`is_active` для `DEMO_USERNAMES`.
14. **`/internal/notify`** (`backend/routers/ws.py:48`): ключ сравнивается
    через `!=` (timing), маршрут публичный. `hmac.compare_digest` + закрыть в
    nginx на loopback.
15. **Заголовки безопасности.** `frontend/next.config.ts` ставит
    X-Frame-Options / nosniff / Referrer-Policy, но нет
    `Content-Security-Policy`, `Strict-Transport-Security`, `Permissions-Policy`;
    ответы API (в т.ч. `/api/uploads/*`) без `X-Content-Type-Options: nosniff`.
    Добавить CSP (`frame-ancestors 'none'`, `script-src` self + Метрика/GA),
    HSTS (можно на nginx/Cloudflare), nosniff на API.
16. **CSRF на POST без тела.** `POST /auth/demo` и `POST /auth/logout` не
    требуют JSON, поэтому кросс-сайтовая `<form method=POST>` проходит и
    подменяет сессию жертвы на демо-сессию (forced logout / login-CSRF).
    JSON-эндпоинты защищены content-type + SameSite=Lax. Проверять
    `Origin`/`Sec-Fetch-Site` или требовать JSON-тело / кастомный заголовок.
17. **JWT дублируется в теле ответа логина** (`login`, `google_login`,
    `demo_login`): httpOnly-cookie теряет смысл — при любом XSS токен читается
    из ответа. Фронт использует cookie; убрать `access_token` из тела.
18. **Нет абсолютного срока сессии и отзыва при logout.** Sliding refresh
    продлевает сессию бесконечно; logout лишь чистит cookie, JWT валиден до
    `exp`. Ввести claim абсолютного срока и небольшой denylist (или сессии в БД).
19. **`SECRET_KEY` без проверки стойкости** (`backend/config.py:11`): короткий
    ключ в `.env` молча делает подделку JWT реальной. Валидировать длину ≥ 32
    при старте.
20. **Путь `date` в журнале не валидируется** (`backend/routers/journal.py:159`):
    любая строка становится ключом заметки (`max_length=20` из `DailyNoteIn`
    на path не действует). Проверять `^\d{4}-\d{2}-\d{2}$`.
21. **Перечисление пользователей.** `register` различает «Email already
    registered» / «Username already taken»; `login` не вызывает bcrypt для
    несуществующего пользователя (timing). Осознанный UX-компромисс; можно
    делать dummy-сравнение хэша.
22. **Алфавит username** (`UserCreate.username`): любые символы, включая
    пробелы/HTML/RTL. React экранирует, в письмах экранируется где
    используется. Ввести `^[A-Za-z0-9_.-]{3,50}$`.
23. **CI.** `npm run lint || true` прячет ошибки линтера; нет блока
    `permissions:`; нет `npm audit` / `pip-audit`; нет Dependabot.
24. **Регистр email.** `User.email` сравнивается чувствительно к регистру —
    дубли личностей и путаница с Google-линковкой (см. п. 2). Нормализовать в
    lower-case (нужна миграция данных).
25. **Внешние картинки в дневнике.** `ResizableImage` принимает любой `src`;
    ученик может вставить tracking-pixel, который сработает в браузере ментора
    (утечка IP). Опционально ограничить `src` до `/uploads/` и `data:`.
26. **Параметры импорта.** В `import_csv` / `import_mapped` `currency` не
    ограничен по длине (пишется в `Trade.currency`), `tz_offset` — любой int
    (огромное значение → `OverflowError` → 500). Добавить границы.

---

## nginx / Cloudflare — что проверить руками на проде

Код теперь доверяет заголовкам с IP клиента только когда TCP-peer — доверенный
прокси (`TRUSTED_PROXIES`, по умолчанию loopback), но он не может отличить
Cloudflare-edge от атакующего, который нашёл IP origin-сервера и сам поставил
`CF-Connecting-IP`. Это закрывается только на уровне инфраструктуры:

1. **Firewall origin на диапазоны Cloudflare** (Windows Firewall / панель Vultr):
   80/443 принимать только с https://www.cloudflare.com/ips-v4 и /ips-v6.
   Тогда подделать `CF-Connecting-IP` нельзя — Cloudflare переписывает его на
   каждом запросе.
2. **nginx**: в `location /api` (и `/health`, `/ws`) заголовки должны
   *перезаписываться*, а не пробрасываться от клиента:
   ```nginx
   # реальный IP посетителя из Cloudflare (модуль realip)
   set_real_ip_from 173.245.48.0/20;   # ... все диапазоны из cloudflare.com/ips
   set_real_ip_from 2400:cb00::/32;    # ... и IPv6
   real_ip_header CF-Connecting-IP;
   real_ip_recursive on;

   location /api/ {
       proxy_pass http://127.0.0.1:8000;
       proxy_set_header Host              $host;
       proxy_set_header X-Real-IP         $remote_addr;
       proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
       proxy_set_header X-Forwarded-Proto $scheme;
       # CF-Connecting-IP приходит от Cloudflare и проходит наверх как есть —
       # допустимо ТОЛЬКО вместе с п.1 (иначе: proxy_set_header CF-Connecting-IP "";)
   }
   ```
   Если Cloudflare когда-нибудь уберут — поменять `CLIENT_IP_HEADERS` в `.env`
   на `X-Real-IP,X-Forwarded-For`.
3. **uvicorn** должен оставаться на `127.0.0.1:8000` (так в `backend.bat`) —
   иначе `TRUSTED_PROXIES` теряет смысл.
4. `/internal/notify` больше не существует; `location /internal/` в nginx,
   если был, можно удалить.

Проверка: `curl -H "CF-Connecting-IP: 1.2.3.4" https://<origin-ip>/api/health`
напрямую на IP сервера должен не отвечать (firewall), а через домен — Cloudflare
перепишет заголовок.

## Что уже сделано хорошо (сохранить)

- httpOnly + SameSite=Lax + Secure cookie; типизированные токены
  (`verify`/`reset` не могут стать сессией); смена пароля отзывает сессии;
  bcrypt; sliding-refresh перепроверяет инвалидацию.
- Ownership-скоупинг практически везде: trades/tags/confluences/rules/
  journal/tickets/accounts фильтруются по `user_id`; менторский режим
  read-only через отдельные dependency; админ читает чужие данные только через
  GET.
- Загрузки отдаются через аутентифицированный эндпоинт с проверкой владельца
  и защитой от path traversal (`main.py:312`); UUID-имена; guard от
  decompression-bomb; лимиты на текст/строки/картинки; SVG не проходит.
- Stripe: проверка подписи вебхука, crypto/admin-подписки иммунны к событиям
  Stripe, выплаты партнёрам под `FOR UPDATE`.
- Брокерские креды зашифрованы Fernet и маскируются в ответах; Sentry
  вырезает PII; ошибки брокеров проходят через `safe_errors`.
- Секретов в истории git нет; `.gitignore` покрывает `.env`, ключи, uploads,
  бэкапы.
- Есть тесты на эскалацию привилегий (`test_privilege_escalation_audit.py`,
  `test_login_rate_limit.py`, `test_admin_mentor_access.py`).

## Рекомендуемый порядок исправлений

1. **#1** — лок в `trading.py` (маленький патч, максимальный эффект).
2. **#3** (`is_active`) и **#10** (reset-токен) — по несколько строк.
3. **#2** — обработка неподтверждённых аккаунтов при Google-входе + политика
   верификации.
4. **#4** — лимиты для демо и `check_not_demo` на write-эндпоинтах.
5. **#7 / #8** — обновление зависимостей, аудиты в CI, lock-файл.
6. **#5** — переработка крипто-оплаты (уникальная сумма / on-chain проверка).
7. **#6** — ревизия nginx/real_ip и firewall origin.
8. Остальное по списку.
