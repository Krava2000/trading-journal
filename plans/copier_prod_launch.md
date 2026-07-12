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
