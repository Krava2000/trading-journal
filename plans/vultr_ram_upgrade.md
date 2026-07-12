# Апгрейд RAM прод-сервера Vultr (dnevnik.trade)

Дата составления: 2026-07-12. Инвентаризация прода снята по WinRM в этот же день (read-only).

## TL;DR

**Переносить ничего не нужно.** Vultr умеет апгрейд «на месте» (Settings → Change Plan):
диск, все данные, ключи и **IP-адрес (45.77.88.42) сохраняются**, даунтайм — несколько
минут на перезагрузку. Миграция на новый сервер нужна только если менять линейку планов
(например, на High Frequency) или локацию — и даже тогда переезд делается снапшотом
всего диска, а не ручным переносом файлов.

Главные грабли (по результатам инвентаризации):
1. **AutoAdminLogon выключен** → после ЛЮБОЙ перезагрузки backend и MT5 не поднимутся,
   пока не зайдёшь по RDP (backend.bat живёт в Startup-папке и стартует только при
   интерактивном входе Administrator).
2. **Сервер не перезагружался с 11.04.2026** и висит флаг pending reboot (CBS) —
   первый ребут за 3 месяца сам по себе самый рискованный шаг, отделяем его от ресайза.
3. **Даунгрейд назад невозможен** (диск после апгрейда вырастет, а уменьшать Vultr не
   умеет) — размер выбираем осознанно.
4. Снапшот перед началом обязателен — это точка отката целиком.

---

## Факты с прода (инвентаризация 2026-07-12)

| Параметр | Значение |
|---|---|
| ОС | Windows Server 2025 Standard, последний ребут 11.04.2026 |
| План | Vultr Cloud Compute (Shared CPU), 2 vCPU / 4 GB RAM / 80 GB SSD, London |
| RAM | 4 GB всего, свободно ~1.1 GB |
| **Pagefile** | **пик 7.3 GB** (при 4 GB RAM — пиковый commit ~11 GB; сервер уходил глубоко в своп, почти наверняка во время `npm run build` при деплоях фронта) |
| Диск C: | 77.7 GB, свободно 39.5 GB (диск НЕ узкое место) |
| БД | PostgreSQL 16.13, база 21 MB, 100 юзеров, 3404 сделки |
| Uploads | 291 файл, 52 MB |
| Сервисы (auto) | postgresql-x64-16, TradeLensFrontend (NSSM), TradeLensNginx (NSSM) |
| Backend | python 3.12 uvicorn, сессия 2 (desktop), ~286 MB; старт через Startup\backend.bat |
| MT5 | terminal64.exe в сессии 2, C:\Program Files\MetaTrader 5; в Startup НЕ прописан — после ребута запускать руками (или через первый sync: `mt5.initialize(path)` поднимет его сам, `MT5_TERMINAL_PATH` в .env есть) |
| AutoAdminLogon | **0 (выключен)** |
| Pending reboot | **CBS RebootPending = True** |
| Git | af8a498 (чисто; untracked: dt_pull.bat, restart_backend.bat — служебные обёртки) |
| .env | backend/.env — ~44 ключа (см. приложение), frontend/.env.local — 6 ключей |

---

## Выбор нового плана

Апгрейд «на месте» возможен только внутри той же линейки (Regular Cloud Compute,
Shared CPU). Ориентиры (точную итоговую цену с Windows-лицензией покажет сам диалог
Change Plan — лицензия дорожает вместе с планом):

| План | vCPU | RAM | SSD | База (Linux-цена) |
|---|---|---|---|---|
| текущий vc2-2c-4gb | 2 | 4 GB | 80 GB | $20/мес |
| **vc2-4c-8gb — рекомендую** | 4 | 8 GB | 160 GB | $40/мес |
| vc2-6c-16gb | 6 | 16 GB | 320 GB | $80/мес |

**Рекомендация: 8 GB / 4 vCPU.** Пиковый commit ~11 GB случался в момент билда фронта —
редкое событие; 8 GB снимает удушение свопом в обычной работе, а 4 vCPU вдвое ускорит
`npm run build` (сейчас 2–3 мин даунтайма при каждом деплое фронта). 16 GB имеет смысл
брать сразу, только если в обозримом будущем на прод поедет копир (каждый слейв = свой
MT5-терминал) плюс заметный рост юзеров — иначе это ×2 по деньгам впустую, а
проапгрейдиться ещё раз можно в любой момент тем же способом.

---

## Путь A (основной): апгрейд на месте, без переноса

### Фаза 0 — подготовка (можно за день до окна)

- [ ] **Выбрать окно**: выходные, рынки закрыты, юзеров мало (суббота/воскресенье вечер по Лондону — идеально). Суммарный даунтайм по плану: два ребута по ~5–15 мин.
- [ ] **Свежий ручной бэкап** (не ждать полуночи) — на сервере:
  ```powershell
  $env:PGPASSWORD='<пароль postgres>'
  & 'C:\Program Files\PostgreSQL\16\bin\pg_dump.exe' -Fc -U postgres trading_journal -f C:\backups\pre_upgrade.dump
  Compress-Archive -Path C:\trading-journal\backend\uploads -DestinationPath C:\backups\uploads_pre_upgrade.zip -Force
  ```
  и скачать обе копии К СЕБЕ на локальную машину (не только на сервере держать).
  Заодно убедиться, что ночной бэкап в Google Drive за сегодня на месте.
- [ ] **Скопировать к себе оба .env** (backend\.env, frontend\.env.local) — при пути A они никуда не денутся, но это дешёвая страховка: ENCRYPTION_KEY невосстановим.
- [ ] **Снапшот в Vultr**: портал → инстанс → Snapshots → Take Snapshot. Делается на живом сервере (crash-consistent — для точки отката достаточно, консистентность БД добьём свежим dump'ом в окне). Дождаться статуса Available. Стоимость ~$0.05/GB/мес — после успешного апгрейда можно удалить.
- [ ] Проверить в портале: Settings → Change Plan — есть ли в списке целевой план. Если списка нет/пусто — на физ. хосте нет места, тогда путь B.

### Фаза 1 — контролируемый ребут + Windows Updates (отдельно от ресайза)

Смысл: снять накопившийся pending reboot и проверить холодный старт ДО апгрейда,
чтобы при проблемах точно знать, что их вызвало.

- [ ] Установить накопившиеся Windows Updates (Settings → Windows Update) и перезагрузить.
- [ ] После ребута — **зайти по RDP** (обязательно: без входа не будет desktop-сессии).
- [ ] Проверить холодный старт: backend.bat стартанул из Startup (alembic → uvicorn), postgres/frontend/nginx поднялись сами, MT5-терминал запустить руками.
- [ ] Быстрый прогон: `http://127.0.0.1:8000/health` → 200, https://dnevnik.trade открывается, логин работает.

### Фаза 2 — сам апгрейд

- [ ] Аккуратно остановить сервисы (чтобы Postgres лёг чисто):
  ```powershell
  Stop-Process -Name python -Force            # backend
  C:\nssm\win64\nssm.exe stop TradeLensFrontend
  C:\nssm\win64\nssm.exe stop TradeLensNginx
  Stop-Process -Name terminal64 -Force -ErrorAction SilentlyContinue   # MT5
  net stop postgresql-x64-16
  ```
- [ ] Портал Vultr: инстанс → **Settings → Change Plan** → выбрать план → Upgrade.
- [ ] Ждать несколько минут: сервер выключится, ресайзнется и включится сам. IP не меняется.

### Фаза 3 — после ребута

- [ ] **Зайти по RDP** → интерактивная сессия поднимет backend.bat; postgres/frontend/nginx стартуют сами (Automatic).
- [ ] Запустить MT5-терминал (terminal64.exe) в этой же сессии.
- [ ] Проверить, что RAM видна новая: `systeminfo | findstr "Total Physical"` (или Task Manager).
- [ ] Если план дал диск больше 80 GB — партиция сама НЕ вырастет. Не срочно, но сделать: Computer Management → Disk Management → правый клик на C: → **Extend Volume** (Vultr это официально документирует; это безопасно, но снапшот у нас уже есть).
- [ ] НЕ закрывать RDP крестом окна консоли бэкенда; RDP-сессию просто отключать (Disconnect), не Log off.

### Фаза 4 — верификация (чек-лист)

- [ ] `Get-Service postgresql-x64-16, TradeLensFrontend, TradeLensNginx` → все Running
- [ ] На сервере: `http://127.0.0.1:8000/health` → 200
- [ ] https://dnevnik.trade — лендинг, логин (пароль + Google OAuth), дашборд
- [ ] MT5-синк любого аккаунта из UI → проходит без IPC timeout
- [ ] WebSocket: дашборд получает realtime-обновление после синка
- [ ] Stripe Dashboard → Webhooks → Send test event → 200
- [ ] Backend-лог чистый: C:\trading-journal\backend\logs\app.log
- [ ] Sentry — нет всплеска новых ошибок
- [ ] Загрузка картинки в журнал работает (uploads пишется)
- [ ] На следующий день: ночной бэкап появился в Google Drive
- [ ] Через 2–3 спокойных дня — удалить снапшот (или оставить как страховку за ~$4/мес)

### Откат (если после ресайза сервер не ожил)

1. Vultr → Snapshots → deploy новый инстанс из снапшота (план с диском ≥ 80 GB). У него будет **новый IP**.
2. Cloudflare → DNS: A `@` и A `www` → новый IP (proxied/оранжевое облако оставить). Благодаря прокси подхватится за минуты.
3. RDP на новый IP (те же учётки — это байт-в-байт тот же диск) → поднять сессию, MT5, проверить чек-лист.
4. Дельту БД с момента снапшота догнать из pre_upgrade.dump (`pg_restore`), если успела появиться.
5. Старый инстанс — destroy (пока не уничтожен, биллинг капает).

---

## Путь B: смена линейки/локации (snapshot → новый сервер)

Нужен, только если решишь уйти с Regular на High Frequency/Performance (NVMe, быстрее
CPU) или переехать из Лондона, или если Change Plan не предложит нужный план.

1. Фаза 0 целиком (бэкапы, .env к себе).
2. Остановить сервисы (как в фазе 2) → сделать **финальный снапшот на остановленных
   сервисах** (100% консистентный).
3. Deploy new instance **from snapshot**: целевая линейка/план (диск нового плана
   должен быть ≥ 80 GB), та же или новая локация. Это полный клон диска — Windows,
   Postgres с данными, .env, сертификаты, MT5 — всё внутри, руками не переносится ничего.
4. Новый сервер поднялся → RDP → зайти (desktop-сессия!) → проверить локально
   `/health`, сервисы, MT5.
5. Cloudflare → DNS: A `@` и `www` → новый IP. Всё остальное (Email Routing, Origin
   cert, Stripe webhook, Google OAuth, cTrader redirect) привязано к домену, не к IP —
   не трогается.
6. Полная верификация (фаза 4).
7. Vultr Firewall Group, если была привязана к старому инстансу, — привязать к новому
   (сейчас, судя по всему, её нет: RDP/WinRM открыты в интернет — см. «После апгрейда»).
8. Старый сервер подержать выключенным 2–3 дня → destroy. WinRM-скрипты у меня
   (Claude) обновить на новый IP.

Про Windows-активацию беспокоиться не надо — лицензируется через Vultr (KMS),
на клоне переактивируется сама. Оплата Windows-лицензии на новом плане — в цене плана.

---

## Путь C: чистая установка + ручной перенос — НЕ нужен

Оставлен здесь только как справка «что вообще живёт на сервере» (см. приложение) —
пригодится как DR-документ. Не выбирай этот путь для апгрейда: путь A/B переносит всё
то же самое без единого шанса что-то забыть.

---

## Что НЕ зависит от сервера (не трогается ни в одном сценарии)

- Домен dnevnik.trade (Namecheap) и NS на Cloudflare; DNS, проксирование, Email Routing (info@ → Gmail)
- Cloudflare Origin Certificate — файлы лежат на диске сервера (C:\nginx\ssl), переезжают внутри снапшота; сам сертификат валиден до 2041 и к IP не привязан
- Stripe (ключи в .env, webhook на https://dnevnik.trade/api/billing/webhook — по домену)
- Google OAuth, cTrader OAuth — redirect'ы по домену
- Бэкапы в Google Drive (OAuth-токен в .env)
- Sentry, GitHub-репозиторий

## После апгрейда (рекомендации, не блокеры)

1. **Vultr Firewall** (бесплатно): создать группу — разрешить 80/443 всем, 3389 (RDP) и
   5985 (WinRM) только со своего IP — и привязать к инстансу. Давно висит как
   рекомендация: сейчас RDP и WinRM открыты всему интернету, а WinRM ходит по HTTP.
2. **Ярлык terminal64.exe в Startup-папку** рядом с backend.bat — чтобы MT5 поднимался
   при входе сам.
3. Подумать про **AutoAdminLogon** (автовход Administrator после ребута — тогда прод
   оживает без твоего участия). Минус: пароль хранится в реестре, а RDP сейчас открыт
   в интернет; делать только ПОСЛЕ пункта 1. Альтернатива — просто помнить правило
   «ребут → RDP-заход».
4. Опция **Vultr Automatic Backups** (+20% к цене инстанса) — образ всего диска по
   расписанию, дополняет наши pg_dump-в-Drive.
5. Билд фронта на проде — главный пожиратель RAM. Со временем можно собирать артефакт
   локально/в CI и заливать готовый standalone — уйдёт и даунтайм при деплое фронта.

---

## Приложение: полный инвентарь сервера (DR-справка)

Всё, что должно пережить любой переезд. При путях A/B переезжает автоматически (диск один и тот же / клон).

**Код и конфиги**
- C:\trading-journal — репозиторий (git origin: GitHub Krava2000/trading-journal, прод на af8a498) + untracked служебные dt_pull.bat, restart_backend.bat
- C:\trading-journal\backend\.env — **критично, невосстановимо**: ENCRYPTION_KEY (Fernet: без него зашифрованные брокерские креды всех юзеров в БД превращаются в мусор), SECRET_KEY (JWT), DATABASE_URL, Stripe (SECRET_KEY, WEBHOOK_SECRET, 3 price ID), SMTP_* + SMTP_FALLBACK_* (Resend + Gmail), GOOGLE_CLIENT_ID/SECRET/REDIRECT_URI, GDRIVE_OAUTH_* (3 ключа) + GDRIVE_FOLDER_ID/KEEP_DAYS/BACKUP_ENABLED, ANTHROPIC_API_KEY, SENTRY_DSN/ENVIRONMENT, CTRADER_* (5 ключей), CRYPTO_WALLET_ADDRESS, CRYPTO_NOTIFY_EMAIL, SUPPORT_NOTIFY_EMAIL, APP_URL, MT5_TERMINAL_PATH, PG_DUMP_PATH, ECONOMIC_CALENDAR_ENABLED, ACCESS_TOKEN_EXPIRE_MINUTES
- C:\trading-journal\frontend\.env.local — NEXT_PUBLIC_API_URL, NEXT_PUBLIC_GOOGLE_CLIENT_ID, NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY, NEXT_PUBLIC_CTRADER_ENABLED, NEXT_PUBLIC_GA_ID, CALENDAR_API_URL
- C:\nginx — nginx.conf + C:\nginx\ssl\dnevnik.trade.pem/.key (Cloudflare Origin cert)

**Данные**
- PostgreSQL 16: база trading_journal (данные в C:\Program Files\PostgreSQL\16\data), юзер postgres
- C:\trading-journal\backend\uploads — картинки сделок/журнала (291 файл, 52 MB)
- C:\backups — исторические дампы (pre_stamp.dump и т.п.)

**Рантайм и сервисы**
- Python 3.12 (C:\Users\Administrator\AppData\Local\Programs\Python\Python312) — ровно 3.12, MetaTrader5-пакет на 3.14 не работает; пакеты: requirements.txt + uvicorn[standard] + MetaTrader5
- Node.js v24 (C:\Program Files\nodejs); фронт крутится как standalone-билд
- NSSM (C:\nssm\win64\nssm.exe) + сервисы TradeLensFrontend (порт 3000), TradeLensNginx (80/443)
- Сервис postgresql-x64-16
- Startup-папка Administrator: backend.bat (uvicorn на 127.0.0.1:8000, перед стартом — alembic upgrade head)
- MT5: C:\Program Files\MetaTrader 5 + данные в C:\Users\Administrator\AppData\Roaming\MetaQuotes
- Windows Firewall: открыты 80, 443, 3389 (RDP), 5985 (WinRM)

**Особенности процесса**
- Backend и MT5 живут в интерактивной desktop-сессии (MT5 IPC не работает из session 0) → после ребута нужен RDP-вход
- Бэкенд-лог: backend\logs\app.log; фронт: frontend_stderr.log; nginx: C:\nginx\logs
