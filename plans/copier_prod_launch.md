# Запуск трейд-копира на проде (dnevnik.trade)

Runbook по запуску демона копира на прод-сервере. Проверено вживую 2026-07-12
(FTMO-мастер → слейв, BTCUSD, копирование прошло с нулём ошибок, задержка ~77 мс).

## Главное, что надо помнить

1. **Демон живёт в интерактивной RDP-сессии.** MT5 IPC не работает из session 0,
   поэтому демон нельзя запускать по WinRM или как службу — только из RDP-сессии
   Administrator (там же, где backend.bat).
2. **После ЛЮБОГО ребута прода** копир (как и backend) не поднимется, пока не зайдёшь
   по RDP (AutoAdminLogon выключен).
3. **RAM.** На текущих 4 ГБ помещается только **1 мастер + 1 слейв** (демон = 3 python-
   процесса ≈ 350–450 МБ + по терминалу на счёт ≈ 250–400 МБ каждый). Для **1 мастер +
   4 слейва нужен апгрейд RAM до 16 ГБ** — см. `plans/vultr_ram_upgrade.md`. На 4 ГБ даже
   1+1 сидит на ~370 МБ свободных, впритык.
4. Копир общается с backend только через БД (таблицы `copier_*`) — backend НЕ трогаем,
   он держит сайт и админку `/admin/copier`.

Пути на проде:
- Python 3.12: `C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe`
- Репозиторий: `C:\trading-journal`
- Установленный MT5: `C:\Program Files\MetaTrader 5`
- Портативные копир-терминалы: `C:\mt5_copier\master`, `C:\mt5_copier\slave_1..N`

---

## A. Разовая настройка (делается один раз)

### A1. Код на проде
Убедись, что прод на актуальном коммите и backend перезапущен на нём (тогда таблицы
`copier_*` создались на старте — их создаёт `alembic upgrade head` / `create_all`):
```powershell
git -C C:\trading-journal pull
# перезапусти backend (restart_backend.bat или как обычно), чтобы применились миграции
# проверка: должно вернуть 401 (роутер смонтирован, таблицы есть):
try { Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/admin/copier/status -TimeoutSec 5 }
catch { "copier API: $($_.Exception.Response.StatusCode.value__)  (401 = ок)" }
```

### A2. Портативные терминалы (по одному на счёт)
Копируем установленный MT5 в отдельную папку на каждый счёт (мастер + N слейвов):
```powershell
New-Item -ItemType Directory -Force C:\mt5_copier | Out-Null
robocopy "C:\Program Files\MetaTrader 5" "C:\mt5_copier\master"  /E /R:1 /W:1 /MT:16 /NFL /NDL /NJH /NJS
robocopy "C:\Program Files\MetaTrader 5" "C:\mt5_copier\slave_1" /E /R:1 /W:1 /MT:16 /NFL /NDL /NJH /NJS
# ...slave_2, slave_3, slave_4 — по числу слейвов
Test-Path C:\mt5_copier\master\terminal64.exe, C:\mt5_copier\slave_1\terminal64.exe   # ждём True
```
(robocopy пишет коды 0–7 как «успех» — ненулевой exit это нормально, смотри на `True`.)

### A3. Настройка счетов в админке
`https://dnevnik.trade/admin/copier` (залогинься админом):
- **Master → Configure/Edit**: Terminal path `C:\mt5_copier\master\terminal64.exe`,
  Login/Server, **investor-пароль** (копир мастер только читает — investor безопаснее).
- **Slaves → Add slave** (на каждый слейв): Terminal path `C:\mt5_copier\slave_N\terminal64.exe`,
  Login/Server/торговый пароль, Risk % (100 = 1:1), Deviation 20.
- Тумблеры пока НЕ включай.

Гарды при вводе: нельзя дать слейву те же login+server, что у мастера или другого слейва,
и нельзя два одинаковых terminal path — админка отклонит (защита от двойного объёма на
один счёт). Все счета должны быть **hedging** (не netting) — netting-слейв копир торговать
откажется.

---

## B. Каждый запуск

### B1. (только на 4 ГБ) Освободить RAM
Гасим юзерский синк-терминал, чтобы освободить ~300 МБ на время работы копира:
```powershell
Stop-Process -Name terminal64 -Force -ErrorAction SilentlyContinue
```
На время работы копира ручные MT5-синки юзеров не сработают (терминал сам переподнимется
при следующем синке). На 16 ГБ этот шаг не нужен.

### B2. Поднять и залогинить портативные терминалы
```powershell
Start-Process "C:\mt5_copier\master\terminal64.exe"  -ArgumentList "/portable"
Start-Process "C:\mt5_copier\slave_1\terminal64.exe" -ArgumentList "/portable"
# ...остальные слейвы
```
В каждом: **File → Login to Trade Account**, впиши server/login/пароль (если сервер новый —
впиши руками, MT5 подтянет через дата-центр; после первого логина сервер запомнится в
портативных данных). На **каждом слейве включи кнопку Algo Trading** (зелёная) — без неё
`order_send` вернёт 10027. На мастере Algo не нужен.

### B3. Запустить демон
```powershell
cd C:\trading-journal
$env:COPIER_ENABLED='true'
& 'C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe' -m backend.copier
```
Запускается в foreground (видно логи), в этом же окне. Терминалы уже залогинены → демон
прицепится к ним быстро. `COPIER_ENABLED` ставится только на эту сессию — `.env` не трогаем.
Оставь окно с логами открытым.

### B4. Включить копирование
В `/admin/copier` включи тумблеры: «Copier enabled» (мастер) + «Enabled» на каждом слейве.
Демон подхватит за ~3 сек (в логе watcher уйдёт в `ok`).

### B5. Проверить, что всё прицепилось
Во **втором** окне PowerShell:
```powershell
cd C:\trading-journal
& 'C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe' -c "from backend.database import SessionLocal; from backend.models import CopierStatus as S; db=SessionLocal(); [print('[',x.component,']',x.state,'|',x.detail) for x in db.query(S).all()]; db.close()"
```
Ждём: `watcher ok {connected:true, ...}`, каждый `slave_N ok {connected:true, ...}`,
`supervisor ok`. Если слейв в `error netting_not_supported` — счёт netting, копир его не
торгует.

---

## C. Мониторинг во время работы

RAM (на 4 ГБ держи в поле зрения — при проседании ниже ~150 МБ гаси демон):
```powershell
"Available MB: {0}" -f [math]::Round((Get-Counter '\Memory\Available MBytes').CounterSamples[0].CookedValue)
```
Лог копий и карта позиций:
```powershell
cd C:\trading-journal
& 'C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe' -c "from backend.database import SessionLocal; from backend.models import CopierLog as L, CopierPositionMap as M; db=SessionLocal(); [print(r.event, r.symbol,'mt=',r.master_ticket,'slave=',r.slave_id,'rc=',r.retcode,'lat=',r.latency_ms,'err=',r.error) for r in db.query(L).order_by(L.id.desc()).limit(20).all()[::-1]]; print('--- map ---'); [print(x.master_ticket,'->',x.slave_ticket,x.kind,x.state,x.symbol,x.master_volume,'->',x.slave_volume) for x in db.query(M).filter(M.state!='closed').all()]; db.close()"
```
Всё это видно и в самой админке `/admin/copier` (статус-карточки, журнал копий).

---

## D. Остановка / тир-даун

1. В окне демона — **Ctrl+C**.
2. В `/admin/copier` выключи все тумблеры (чтоб при случайном рестарте демона ничего не
   вооружилось).
3. Прибрать копир-терминалы и вернуть юзерский синк-терминал:
```powershell
Get-Process terminal64 -ErrorAction SilentlyContinue | Where-Object { $_.Path -like 'C:\mt5_copier\*' } | Stop-Process -Force
Start-Process "C:\Program Files\MetaTrader 5\terminal64.exe"    # вернуть прод-MT5-синк
```
4. Открытые позиции/отложки на счетах копир после остановки уже не синхронит — при нужде
   закрой руками (или закрой их на мастере ДО остановки, пока копир ещё включён — уедет
   на слейвы автоматически).

---

## E. Постоянный автозапуск (опционально, после апгрейда RAM)

Чтобы копир поднимался вместе с backend при RDP-входе:
1. В `C:\trading-journal\backend\.env` добавить строку `COPIER_ENABLED=true`.
2. Положить ярлык на `C:\trading-journal\copier.bat` в Startup-папку Administrator
   (рядом с backend.bat). В `copier.bat` выставить `COPIER_PYTHON` на прод-Python 3.12,
   либо запускать явным путём.
3. Портативные терминалы всё равно надо один раз залогинить руками после ребута (server +
   Algo Trading), пока это не автоматизировано.

Помни: после ребута всё равно нужен RDP-заход — без интерактивной сессии ни backend, ни
копир, ни MT5 не работают.

---

## F. Раскатка на боевые счета (не «всё сразу»)

1. **Observe**: демон запущен, слейвы выключены — пару дней смотришь поток событий в
   журнале копий против реальной торговли на мастере.
2. **Демо-слейв**: один демо-счёт как слейв на неделю, малый risk %.
3. **Боевые слейвы по одному**, малый risk % сначала.

---

## G. Апгрейд существующего прод-копира до каскадной (tree) модели

Актуально, когда на проде уже развёрнут плоский копир по разделу A (1 мастер +
N слейвов) и его нужно перевести на модель «дерево счетов» — self-referential
`CopierNode`(`parent_id`) + singleton `CopierControl` (глобальный рубильник),
см. `docs/superpowers/specs/2026-07-12-copier-cascade-multimaster-design.md`.

Миграция — **одна** Alembic-ревизия `c15cade00001`
(`down_revision='baebae2cc222'`): создаёт `copier_nodes`/`copier_control`,
переименовывает колонки и **репойнтит FK** дочерних таблиц
(`copier_symbol_map`, `copier_position_map`, `copier_log`) с `copier_slaves`
на `copier_nodes`, и вызывает идемпотентный `migrate_to_nodes` (переносит
данные из `copier_master`+`copier_slaves` в `copier_nodes`+`copier_control`).
Легаси-таблицы `copier_master`/`copier_slaves` на один релиз остаются на
месте (откат — только из бэкапа, `downgrade()` в ревизии намеренно не
реализован — `raise NotImplementedError`).

**ВАЖНО (структурный DDL живёт ТОЛЬКО в Alembic-ревизии):** отдельный скрипт
`python -m backend.copier.migrate_nodes` переносит **только данные**
(безопасно перезапускать — no-op, если `copier_nodes` уже заполнена или
легаси-таблиц нет вовсе). Он **не создаёт таблицы и не переименовывает/
репойнтит колонки**. Одного `migrate_nodes` **недостаточно**: без применения
самой ревизии `copier_position_map.node_id` останется FK на `copier_slaves`,
и первая же вставка от нового узла дерева (созданного в админке после
миграции) упадёт по внешнему ключу. Руками накатывать DDL из ревизии тоже
нельзя (`alembic upgrade head` и только он) — см. предупреждение про
`stamp head` в `plans/alembic_migrations.md` Task 8, та же логика.

### G1. Подготовка
1. Останови демон копира (Ctrl+C в его окне). Если заодно переконфигурируешь
   терминалы — убедись, что под `C:\mt5_copier\` не осталось процессов:
   ```powershell
   Get-Process terminal64 -ErrorAction SilentlyContinue | Where-Object { $_.Path -like 'C:\mt5_copier\*' }
   ```
2. Бэкап БД:
   ```powershell
   & "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" -Fc -U postgres trading_journal -f C:\trading-journal\backups\pre_cascade.dump
   ```
3. Код и зависимости:
   ```powershell
   cd C:\trading-journal
   git pull
   C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m pip install -r backend\requirements.txt
   ```
   (новых зависимостей не ожидается — `COPIER_ENABLED` и весь MT5-стек не менялись.)

### G2. Применить миграцию
Проверь текущую ревизию БД:
```powershell
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini current
```
- **Если вывод — `baebae2cc222`** (ожидаемый случай: изначальный плоский копир
  уже был выкачен на этот прод через `alembic upgrade head`, живой тест был
  2026-07-12 — см. шапку этого файла): просто апгрейдь —
  ```powershell
  C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini upgrade head
  ```
  Применит `c15cade00001` целиком: структура + данные (`migrate_to_nodes`
  вызывается изнутри ревизии) — одной транзакцией на Postgres.
- **Если вывод пустой** (таблицы `alembic_version` вовсе нет — этот конкретный
  бокс ещё не переведён на Alembic, копир-таблицы на нём от `create_all`):
  сначала застампи БАЗОВОЙ для копира ревизией (**не `stamp head`** — та же
  ловушка, что в `plans/alembic_migrations.md` Task 8: `stamp head` пометил бы
  и саму `c15cade00001` применённой, не выполнив её DDL, и прод навсегда
  разошёлся бы со схемой), затем апгрейдь:
  ```powershell
  C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini stamp baebae2cc222
  C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m alembic -c backend\alembic.ini upgrade head
  ```
  `stamp baebae2cc222` только помечает ревизию применённой (без DDL) —
  корректно ровно потому, что легаси-механизм уже держит схему в паритете с
  этой ревизией. Идущий следом `upgrade head` применит именно дельту
  `c15cade00001`.
  **В обоих случаях — не `python -m backend.copier.migrate_nodes` в одиночку**
  (см. предупреждение выше — это только данные, без DDL узел не заведётся).

### G3. Проверить (psql)
```powershell
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -d trading_journal
```
```sql
\d copier_position_map
-- ожидаем: FK node_id -> copier_nodes(id), НЕ copier_slaves

SELECT nextval(pg_get_serial_sequence('copier_nodes','id'));
-- ожидаем: больше MAX(id) в copier_nodes (миграция подтягивает
-- последовательность через setval; если нет — первый узел, созданный из
-- админки, столкнётся по PK, перезапусти setval руками)

SELECT id, parent_id, name FROM copier_nodes;
-- ожидаем: root (parent_id IS NULL, бывший мастер) + бывшие слейвы как дети

SELECT armed FROM copier_control;
-- ожидаем: false (глобальный рубильник разоружён миграцией нарочно)
```

### G4. Перезапуск и включение
1. Перезапусти backend; открой `/admin/copier` — рендерится дерево
   мигрированных узлов, демон — DOWN, пока не запущен.
2. Запусти демон (`copier.bat`, как в разделе B3). Дождись, пока узлы
   позеленеют (`node_<id> ok`).
3. Миграция сохраняет прежние флаги `enabled` (root — от старого мастера,
   каждый ребёнок — от своего старого слейва), но **глобальный рубильник
   выключен**, так что ничего не копируется, пока ты явно его не включишь.
   Проверь в админке, что нужные узлы `enabled`, затем включи глобальный
   **Arm**. Копирование требует ОБОИХ условий разом — armed и per-node
   enabled.

### G5. Проверка root (read-only, рекомендация)
Root-узел (бывший мастер) РЕКОМЕНДУЕТСЯ держать под **investor**-паролем, но это
дисциплина, а не жёсткий блок: у корня нет executor-половины (он только читает
свой терминал через watcher-половину), поэтому копир **никогда** не отправляет
ордер на корень, каким бы паролем тот ни подключился. Если демон пишет в лог
совет `root terminal reports trade-capable` — это НЕ стоп: проба смотрит
`account_info().trade_allowed` (флаг уровня счёта, у торгуемого демо-счёта = true
даже под investor-логином), поэтому она может ложно срабатывать; узел при этом
продолжает работать. Для чистоты можно перевести корень на investor-пароль.

---

## H. Чек-лист живого теста каскада на локальном стенде (F:\mt5_copier)

Ручной прогон на портативных терминалах локального стенда — этот раздел
описывает шаги для оператора, сам тест здесь не выполнялся (нужен живой MT5).
После прогона результаты (прошло/не прошло по каждому пункту, дата, коммит)
записать в память `project_copier_local_test.md`.

Собери 3-уровневую цепочку A→B→C:
- **A** — root, investor-пароль, руками не торгуем (только источник).
- **B** — ребёнок A И родитель C (trade-пароль) — типичный «промежуточный» узел.
- **C** — лист, ребёнок B (trade-пароль).

Демон запущен, глобальный рубильник вооружён (Arm), все три узла `enabled`.

1. **Каскад вниз.** Открой сделку на A → должна появиться на B (~0.3 с), затем
   на C (~0.6 с) — латентность аддитивна по уровням. Стоит прогнать не только
   open, но и остальные виды событий тем же путём (modify SL/TP, partial
   close, полное закрытие, pending-ордер) — по спеке все они каскадируются
   одинаково.
2. **Изоляция вбок/вверх.** Вручную поменяй SL на B → должно докатиться до C,
   и НЕ должно появиться/измениться на A.
3. **Risk % и `clamped`.** Выстави разный `risk_pct` на рёбрах A→B и B→C,
   открой на A сделку достаточного объёма → объём на C должен быть
   произведением обоих risk_pct от фактического (snapped) объёма B, а не от
   номинала A (компаундинг считается от каждого реального хопа, не от
   идеальной цепочки — так и задумано). Если объём на каком-то хопе меньше
   `volume_min` брокера — в журнале копий и в `/admin/copier` должен
   всплыть флаг `clamped=true`.
4. **Флаш очереди при рестарте узла (I7).** Останови процесс узла B, не
   трогая A/C. Пока B лежит — закрой сделку на A. Подними B обратно →
   зеркальная позиция, открытая на B ДО остановки, ОСТАЁТСЯ открытой: её
   close-событие пришло в очередь B, пока та не читалась, и было отброшено
   флашем очереди при старте (а не переиграно) — это осознанный trade-off
   I7, а не баг («призрачная» позиция на B — ожидаемый результат этого
   теста, не отсутствие позиции). Лечение — глобально **Disarm**, затем
   **Arm**: при повторном Arm родитель A делает свежий reconcile своих
   прямых детей, видит, что родительский тикет для этой позиции у него уже
   закрыт/отсутствует, и помечает строку B как `orphan` — закрывается
   руками через панель orphans в `/admin/copier`.
5. **Disarm/Arm.** Выключи глобальный рубильник → новые действия на A никак
   не докатываются до B/C (уже открытые позиции остаются нетронутыми — не
   закрываются сами). Включи обратно (Arm) → копирование новых событий
   возобновляется без реплея пропущенного за время disarm (backfill'а нет —
   это ожидаемо).
