# API/Worker split — план разделения процесса

> ## 🗄 АРХИВ — план не актуален
>
> Исходный план исходил из того, что в проекте есть периодические брокерские
> sync-циклы (MT5/Bybit/Binance/cTrader каждые 5 мин), и их нужно вынести в
> отдельный процесс. После решения «все синки — on-demand от юзера»
> (см. [plans/on_demand_sync.md](on_demand_sync.md)) эта мотивация исчезла.
>
> Что осталось в фоне после on-demand перевода:
> - `db_backup` — 1 раз в сутки.
> - `gdrive_backup` — опционально, следом за db_backup.
> - `subscription_expiry` — 1 раз в час.
> - `demo_reseed` — 1 раз в сутки.
>
> Такая нагрузка не оправдывает отдельный процесс: суммарно это секунды CPU в
> сутки. Монолит-архитектура их тянет без заметной просадки и в обозримом
> будущем.
>
> План оставлен в репо как архив на случай, если проект вырастет радикально
> (например, появятся тяжёлые фоновые ML-джобы, стриминг котировок и т.п.).
> Тогда стоит вернуться и переписать с учётом новой реальности — trigger
> criteria из §1 становятся неактуальными, нужны будут новые.

---

Разделение единого FastAPI-процесса на два независимых: `api` (HTTP +
WebSocket) и `worker` (все фоновые потоки: синхронизация брокеров, бэкапы,
ресид демо, истечение подписок). Связь — через Postgres (данные) и Redis
(pub/sub + триггеры задач).

> **Приоритет: самый низкий** из четырёх планов (Redis, наблюдаемость,
> worker-split, AI-очередь). Реализуется только после появления симптомов
> из §1. До этого — монолит остаётся рабочим.

## 1. Когда вообще браться за эту работу (trigger criteria)

Срабатывает любой один:

1. **Пользователи.** Активных с подключёнными брокерскими счетами
   (`mt5_login` / `bybit_api_key` / `binance_api_key` /
   `ctrader_account_id` IS NOT NULL) больше **500**.
2. **CPU.** Циклы синхронизации стабильно >30 % CPU в пятиминутных окнах.
3. **Латентность.** p99 `/api/*` > 500 мс, коррелирует с окнами синка
   (метрика из `plans/observability.md`).
4. **Падения.** Зафиксирован случай, когда `mt5.initialize()` зависил и
   утянул HTTP-часть.

Пока ни один не сработал — **держим монолит**, явно.

## 2. Цели и не-цели

**Цель.** Два независимых процесса:

- `api` — FastAPI, stateless, `--workers N`, держит WS-соединения;
- `worker` — **один** экземпляр на систему, владеет MT5/Bybit/Binance/cTrader
  подключениями, бэкапами, ресидом, expiry-проверкой.

Данные — Postgres. Сигнализация — Redis (см.
`plans/redis_integration.md`).

**Не-цели v1.** Полная очередь задач (Celery/RQ); несколько worker-инстансов
(см. §8); кросс-машинный sync (см. §9 — MT5 привязан к одной VPS).

## 3. Предпосылки

1. **Redis в проде.** `plans/redis_integration.md` выполнен: `ws_manager`
   публикует в `ws:user:{uid}`, api подписан. Без этого split бессмысленен:
   пришлось бы изобретать второй транспорт только ради WS-уведомлений.
2. **Наблюдаемость.** `plans/observability.md` выполнен: Sentry, структурные
   логи с `process={api|worker}`, подробный health-check. Отладка двух
   процессов без этого — мучение.
3. **Ограничение MT5.** См. §9. Worker обязан жить в той же Windows
   desktop-сессии, что и MT5-терминал.

## 4. Архитектура

```
                  ┌───────────────────────────────────────────┐
                  │         Windows VPS, Session 1            │
                  │                                           │
  browser ──┐     │  ┌──────────┐  pub    ┌─────────┐         │
            │     │  │          │────────▶│         │         │
 WebSocket  ├────▶│  │   api    │         │  Redis  │         │
            │     │  │ (uvicorn │◀────────│ pub/sub │         │
   HTTP  ───┘     │  │ workers) │  sub    │         │         │
                  │  └────┬─────┘         └────┬────┘         │
                  │       │ SQL                │ sub          │
                  │       ▼                    ▼              │
                  │  ┌──────────┐        ┌──────────┐  TCP    │
                  │  │ Postgres │◀───────│  worker  │─────┐   │
                  │  └──────────┘        └─────┬────┘     ▼   │
                  │                            │       ┌─────┐│
                  │                            ▼       │ MT5 ││
                  │                     Bybit/Binance/ └─────┘│
                  │                     cTrader REST / TLS    │
                  └───────────────────────────────────────────┘
```

**Распределение ответственности.**

| Обязанность | api | worker |
|---|:-:|:-:|
| HTTP `/api/*`, WebSocket, JWT, sliding session | ✓ |   |
| Миграции схемы при старте | ✓ |   |
| Приём ручных sync-триггеров → publish в Redis | ✓ |   |
| Подписка `ws:user:{uid}` и доставка в сокет | ✓ |   |
| MT5 / Bybit / Binance / cTrader sync loops |   | ✓ |
| `db_backup` (pg_dump + uploads) + `gdrive_backup` |   | ✓ |
| `subscription_expiry`, `demo_reseed` |   | ✓ |
| Публикация WS-уведомлений по окончании синка |   | ✓ |

**Демоны по файлам (все переезжают в worker):** `backend/mt5_sync.py`,
`backend/bybit_sync.py`, `backend/binance_sync.py`,
`backend/ctrader_sync.py`, `backend/db_backup.py` (включая
`gdrive_backup.py` через `_mirror_to_gdrive_safe`),
`backend/subscription_expiry.py`, `backend/demo_reseed.py`.

## 5. Точка входа — новый `backend/worker.py`

Автономный скрипт. `FastAPI`/`uvicorn` не импортирует. Запускается как
`python -m backend.worker`.

```python
# backend/worker.py
"""Worker-процесс DnevnikTrade: все фоновые демоны живут здесь."""
from __future__ import annotations
import logging, signal, sys, threading, time

from .config import settings
from .logging_config import setup_logging
from . import (mt5_sync, bybit_sync, binance_sync, ctrader_sync,
               db_backup, subscription_expiry, demo_reseed)
from .worker_leader import acquire_leader, release_leader, refresh_leader
from .worker_redis import subscribe_sync_requests
from .worker_health import start_health_server

setup_logging()
logger = logging.getLogger("worker")

_shutdown = threading.Event()
_SHUTDOWN_GRACE = 30


def _install_signal_handlers() -> None:
    def _h(signum, frame):
        logger.info("worker: signal %s, shutting down", signum)
        _shutdown.set()
    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, _h)
            except (ValueError, OSError):
                pass


def _start_daemons() -> list[threading.Thread]:
    threads: list[threading.Thread] = []
    # set_loop(None): в worker нет asyncio loop. _notify пойдёт через Redis
    # (ws_manager после redis_integration публикует в Redis).
    for mod in (mt5_sync, bybit_sync, binance_sync, ctrader_sync):
        if hasattr(mod, "set_loop"):
            try: mod.set_loop(None)
            except Exception: logger.exception("set_loop failed")
    for mod in (mt5_sync, bybit_sync, binance_sync, ctrader_sync):
        t = mod.start_sync_loop(stop_event=_shutdown)
        if t: threads.append(t)
    t = db_backup.start_backup_thread(stop_event=_shutdown)
    if t: threads.append(t)
    threads.append(subscription_expiry.start_expiry_thread(stop_event=_shutdown))
    threads.append(demo_reseed.start_demo_reseed_thread(stop_event=_shutdown))
    return threads


def main() -> int:
    _install_signal_handlers()
    if not acquire_leader(timeout_seconds=60):
        logger.error("worker: could not acquire leader, exiting")
        return 1
    logger.info("worker: leader acquired, starting daemons")
    threads = _start_daemons()
    threads.append(subscribe_sync_requests(_shutdown))
    start_health_server(settings.WORKER_HEALTH_PORT, _shutdown)
    logger.info("worker: ready (%d threads)", len(threads))
    try:
        while not _shutdown.is_set():
            refresh_leader()
            _shutdown.wait(timeout=10)
    finally:
        deadline = time.monotonic() + _SHUTDOWN_GRACE
        for t in threads:
            t.join(timeout=max(0.1, deadline - time.monotonic()))
        release_leader()
        logger.info("worker: bye")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

**Обязательная предварительная правка sync-модулей.** `mt5_sync`,
`bybit_sync`, `binance_sync` должны принимать `start_sync_loop(stop_event)`
и выходить из `while not stop.is_set()`. В `ctrader_sync.py` это уже есть,
в `db_backup`, `subscription_expiry`, `demo_reseed` — тоже. Mt5/Bybit/Binance
— надо добавить (тривиально).

## 6. Очистка `main.py`

```python
# backend/main.py
@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    if settings.WORKER_SPLIT_ENABLED:
        # Демоны живут в backend/worker.py. В api — только Redis-подписчик
        # ws:user:* (из plans/redis_integration.md).
        from . import ws_redis_subscriber
        ws_redis_subscriber.start(loop)
    else:
        # Rollback-путь — монолит как сейчас.
        from . import (mt5_sync, bybit_sync, binance_sync, ctrader_sync,
                       db_backup, subscription_expiry, demo_reseed)
        mt5_sync.set_loop(loop); bybit_sync.set_loop(loop)
        ctrader_sync.set_loop(loop)
        mt5_sync.start_sync_loop(); bybit_sync.start_sync_loop()
        binance_sync.start_sync_loop(); ctrader_sync.start_sync_loop()
        db_backup.start_backup_thread()
        subscription_expiry.start_expiry_thread()
        demo_reseed.start_demo_reseed_thread()
    yield
```

Миграции (`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`) остаются **в api**: в
deploy-скрипте api всегда стартует первым, worker — после. Worker DDL не
трогает.

`backend/config.py`:

```python
WORKER_SPLIT_ENABLED: bool = False            # feature flag
WORKER_LEADER_TTL_SECONDS: int = 30
WORKER_LEADER_REFRESH_SECONDS: int = 10
WORKER_HEALTH_PORT: int = 8001
PROCESS_ROLE: str = "api"                     # переопределяется в worker.env
```

## 7. Ручные sync-триггеры: api → worker через Redis pub/sub

**Сейчас** (`backend/routers/accounts.py`) — прямые вызовы функций в том же
процессе:

```python
threading.Thread(target=binance_sync.sync_accounts_now, args=(ids, 30), daemon=True).start()
threading.Thread(target=bybit_sync.sync_accounts_now,   args=(ids, 30), daemon=True).start()
mt5_sync.force_sync()
```

После split — публикация события в Redis канал `sync:request`.

**Формат сообщения.**

```json
{ "type": "sync", "broker": "mt5|bybit|binance|ctrader|all",
  "account_id": 123, "user_id": 17, "days": 30, "job_id": "4f2c9e..." }
```

`account_id=null` — все счета пользователя для данного брокера.

**Новый модуль `backend/sync_pubsub.py` (api-сторона).**

```python
import json, uuid, time, logging
from typing import Optional
from .redis_client import get_redis      # из redis_integration

logger = logging.getLogger(__name__)

def publish_sync(broker: str, user_id: int,
                 account_id: Optional[int] = None, days: int = 30) -> str:
    r = get_redis()
    job_id = uuid.uuid4().hex
    payload = {"type": "sync", "broker": broker, "account_id": account_id,
               "user_id": user_id, "days": days, "job_id": job_id,
               "enqueued_at": time.time()}
    r.hset(f"job:{job_id}", mapping={"status": "queued", "user_id": user_id,
                                     "broker": broker,
                                     "account_id": account_id or 0})
    r.expire(f"job:{job_id}", 3600)
    r.publish("sync:request", json.dumps(payload))
    logger.info("published sync job=%s broker=%s user=%s acc=%s",
                job_id, broker, user_id, account_id)
    return job_id
```

**Правка роутеров.** В `accounts.py` каждый ручной триггер:

```python
if settings.WORKER_SPLIT_ENABLED:
    from ..sync_pubsub import publish_sync
    job_id = publish_sync("binance", user_id=current_user.id,
                          account_id=account_id, days=30)
    return Response(status_code=202, content=json.dumps({"job_id": job_id}),
                    media_type="application/json")
else:
    threading.Thread(target=binance_sync.sync_accounts_now,
                     args=([account_id], 30), daemon=True).start()
```

Аналогично для `/sync-all`, `/connect-mt5`, `/connect-bybit`,
`/connect-binance`. cTrader уже имеет свой force-sync, правится точно так
же.

**Подписчик (worker-сторона) — `backend/worker_redis.py`.**

```python
import json, logging, threading
from sqlalchemy.orm import Session
from .database import SessionLocal
from .models import Account
from .redis_client import get_redis
from .accounts_util import broker_of

logger = logging.getLogger(__name__)

def _dispatch(msg: dict) -> None:
    broker, aid, uid = msg["broker"], msg.get("account_id"), msg["user_id"]
    job_id = msg["job_id"]
    r = get_redis()
    r.hset(f"job:{job_id}", "status", "running")
    db: Session = SessionLocal()
    try:
        q = db.query(Account).filter(Account.user_id == uid)
        if aid: q = q.filter(Account.id == aid)
        accounts = q.all()
        from . import mt5_sync, bybit_sync, binance_sync, ctrader_sync
        dispatch = {
            "mt5":     (mt5_sync._sync_one,     {}),
            "bybit":   (bybit_sync._sync_one,   {"last_synced": {}, "days": 30}),
            "binance": (binance_sync._sync_one, {"last_synced": {}, "days": 30}),
            "ctrader": (ctrader_sync._sync_one, {}),
        }
        total = 0
        for acc in accounts:
            b = broker_of(acc)
            if broker != "all" and b != broker: continue
            fn, kw = dispatch[b]
            try: total += fn(db, acc, **kw)
            except Exception: logger.exception("sync failed acc=%s", acc.id)
        r.hset(f"job:{job_id}", mapping={"status": "done", "new_trades": total})
    finally:
        db.close()

def subscribe_sync_requests(stop: threading.Event) -> threading.Thread:
    def _loop():
        pubsub = get_redis().pubsub()
        pubsub.subscribe("sync:request")
        for msg in pubsub.listen():
            if stop.is_set(): break
            if msg.get("type") != "message": continue
            try: _dispatch(json.loads(msg["data"]))
            except Exception: logger.exception("bad msg: %s", msg)
    t = threading.Thread(target=_loop, name="sync-sub", daemon=True); t.start()
    return t
```

**Опрос статуса.** Эндпоинт `GET /api/sync/jobs/{job_id}` читает
`HGET job:{id}`. Возвращает `{status, new_trades}`. v1 фронт не опрашивает
(полагается на WS-уведомление по окончании синка); эндпоинт — задел на v2.

## 8. Leader election: один worker на систему

**Проблема.** Криво написанный deploy может запустить два worker
одновременно. Композитные UNIQUE `(user_id, mt5_ticket)` и т. п. спасают
от дублей в БД, но дополнительный API-трафик к брокерам может пробить
rate-limit.

**Подход.** Redis-ключ `worker:leader = {hostname}:{pid}`, ставится через
`SET NX EX <TTL>`, обновляется каждые 10 секунд. Если `SET NX` не прошёл —
ждём и пробуем снова.

```python
# backend/worker_leader.py
import os, socket, logging, time
from .config import settings
from .redis_client import get_redis

logger = logging.getLogger(__name__)
_KEY = "worker:leader"
_OWNER = f"{socket.gethostname()}:{os.getpid()}"

def acquire_leader(timeout_seconds: int = 60) -> bool:
    r = get_redis()
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        ok = r.set(_KEY, _OWNER, nx=True,
                   ex=settings.WORKER_LEADER_TTL_SECONDS)
        if ok:
            logger.info("leader: %s", _OWNER); return True
        logger.info("leader busy (%s), retry 5s", r.get(_KEY))
        time.sleep(5)
    return False

_REFRESH_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('expire', KEYS[1], ARGV[2])
else return 0 end
"""
_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else return 0 end
"""

def refresh_leader() -> None:
    try:
        get_redis().eval(_REFRESH_LUA, 1, _KEY,
                         _OWNER, str(settings.WORKER_LEADER_TTL_SECONDS))
    except Exception: logger.exception("refresh failed")

def release_leader() -> None:
    try: get_redis().eval(_RELEASE_LUA, 1, _KEY, _OWNER)
    except Exception: logger.exception("release failed")
```

**Belt-and-suspenders.** Помимо Redis-лока:

- **Windows Task Scheduler** — задача `DnevnikTrade-Worker` с настройкой
  *If the task is already running — Do not start a new instance*.
- **Docker Compose** — в документации запретить `--scale worker=N>1`.

## 9. Критический раздел: MT5 + Windows desktop session

Это **самое жёсткое** ограничение всего плана. MT5 Terminal — GUI-приложение
для Windows, по-настоящему работающее только в интерактивной сессии:

- `mt5.initialize()` использует named-pipe/IPC, который не проходит
  границу `Session 0 ↔ Session 1`.
- NSSM-сервисы живут в Session 0 → `IPC timeout` на `mt5.login()`.
  В памяти проекта (`reference_server_python.md`) это уже зафиксировано.

**Следствие.** `python -m backend.worker` обязан стартовать в той же
пользовательской сессии (`Administrator`, RDP login), где работает MT5.

### Вариант A — v1, оба процесса в desktop session (рекомендация)

- `api`: `uvicorn backend.main:app --workers 2` через `Startup\backend-api.bat`.
- `worker`: `python -m backend.worker` через `Startup\backend-worker.bat`.
- Оба под `Administrator`, Session 1.
- Плюс: минимальная разница с текущим монолитом, MT5 работает.
- Минус: если Administrator разлогинится — оба умирают. Регрессии нет
  (текущий монолит ведёт себя так же).

### Вариант B — v2+, api как Windows Service, worker в desktop

- `api` через NSSM в Session 0, MT5 не зовёт (всё — в worker).
- `worker` — по-прежнему в desktop session.
- Плюс: api работает даже без залогиненной RDP-сессии (регистрация,
  биллинг, выгрузка бэкапов — доступны).
- Минус: после ребута api стартует раньше worker → sync-триггеры,
  опубликованные до старта worker, теряются (pub/sub не персистится,
  см. §15).

Стартуем с **A**. К **B** переходим только если окажется, что простой
trade-списка при разлогине критичен.

### Docker — сразу оговорка

MT5 в Docker не поднимется (ни в Linux-контейнере, ни в типичной
Windows-containers конфигурации). Полный Docker-деплой на проде **не цель
этого проекта**. Docker — для dev/CI. Документируем в `CLAUDE.md`.

## 10. cTrader Twisted reactor в worker

`ctrader_client.py` прячет Twisted-реактор за sync-фасадом. Перенос
тривиален: reactor — singleton на процесс, не на ОС. Новый процесс =
новый reactor.

**Smoke-проверка.**

1. Холодный старт worker.
2. Три подряд `publish_sync("ctrader", ...)` с интервалом 10 с.
3. В логах нет `ReactorAlreadyRunning`, reactor переиспользуется.
4. `SIGTERM` worker — graceful за ≤30 с.

Страховка — Task Scheduler `-ExecutionTimeLimit`/kill-after на случай
подвисших deferred'ов.

## 11. Изменения деплоя

### 11.1 docker-compose.yml

Новый сервис `worker`, тот же образ что и `backend`, другая `command`.
Общие именованные volumes для `uploads` (пишет api, читает worker для
uploads-бэкапа) и `backups` (пишет worker).

```yaml
services:
  db: { image: postgres:16-alpine, ... }       # как было
  redis:
    image: redis:7-alpine
    restart: unless-stopped
    healthcheck: { test: ["CMD", "redis-cli", "ping"], interval: 5s, retries: 5 }

  backend:
    build: { context: ./backend }
    command: ["python", "-m", "uvicorn", "backend.main:app",
              "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
    depends_on: { db: { condition: service_healthy },
                  redis: { condition: service_healthy } }
    environment:
      DATABASE_URL: postgresql://postgres:${DB_PASSWORD}@db:5432/trading_journal
      REDIS_URL: redis://redis:6379/0
      WORKER_SPLIT_ENABLED: "true"
      PROCESS_ROLE: api
      SECRET_KEY: ${SECRET_KEY}
      ENCRYPTION_KEY: ${ENCRYPTION_KEY}
    volumes: [ "uploads:/app/backend/uploads" ]
    ports: [ "8000:8000" ]

  worker:
    build: { context: ./backend }
    command: ["python", "-m", "backend.worker"]
    depends_on: { db: { condition: service_healthy },
                  redis: { condition: service_healthy } }
    environment:
      DATABASE_URL: postgresql://postgres:${DB_PASSWORD}@db:5432/trading_journal
      REDIS_URL: redis://redis:6379/0
      WORKER_SPLIT_ENABLED: "true"
      PROCESS_ROLE: worker
      BACKUP_ENABLED: "true"
      BACKUP_DIR: /app/backend/backups
      ENCRYPTION_KEY: ${ENCRYPTION_KEY}
    volumes:
      - uploads:/app/backend/uploads
      - backups:/app/backend/backups
    deploy: { replicas: 1 }
    ports: [ "8001:8001" ]

  frontend: { ... }       # как было

volumes: { pgdata: {}, uploads: {}, backups: {} }
```

### 11.2 Windows VPS — две Task Scheduler задачи

Обе: пользователь `Administrator`, Session 1, `Run only when user is
logged on = yes`, `Do not start a new instance`.

**`DnevnikTrade-API`**
- Trigger: `At log on of Administrator`, delay **30 s**.
- Program:
  `C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe`
  — args: `-m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers 2`
  — start in: `C:\app`.
- If fails — restart every 1 min, 5 tries.

**`DnevnikTrade-Worker`**
- Trigger: `At log on of Administrator`, delay **90 s** (api должен
  успеть прогнать миграции).
- Program: тот же `python.exe`, args `-m backend.worker`, start in `C:\app`.
- If fails — restart every 1 min, 5 tries.

Существующие `TradeLensFrontend`/`TradeLensNginx` (NSSM, Session 0)
остаются — им MT5 не нужен.

### 11.3 Деплой-скрипт (`deploy.ps1`)

```powershell
# deploy.ps1 — выполнять на VPS от Administrator
$ErrorActionPreference = "Stop"
Set-Location C:\app

Write-Host "[1/6] git pull"
git pull --ff-only

Write-Host "[2/6] pip install"
& "C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe" `
    -m pip install -r backend\requirements.txt

Write-Host "[3/6] stop worker (drain)"
Stop-ScheduledTask -TaskName "DnevnikTrade-Worker"
Start-Sleep 35        # > WORKER_LEADER_TTL, чтобы lock истёк

Write-Host "[4/6] stop api"
Stop-ScheduledTask -TaskName "DnevnikTrade-API"
Start-Sleep 3

Write-Host "[5/6] start api, ждём готовность"
Start-ScheduledTask -TaskName "DnevnikTrade-API"
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
    try {
        if ((Invoke-WebRequest "http://127.0.0.1:8000/" -TimeoutSec 3).StatusCode -eq 200) {
            Write-Host "api ready"; break
        }
    } catch { Start-Sleep 2 }
}

Write-Host "[6/6] start worker, проверяем /health"
Start-ScheduledTask -TaskName "DnevnikTrade-Worker"
Start-Sleep 15
if ((Invoke-WebRequest "http://127.0.0.1:8001/health" -TimeoutSec 3).StatusCode -ne 200) {
    throw "worker health check failed"
}
Write-Host "deploy OK"
```

**Команды верификации после деплоя.**

```powershell
# worker поднялся и стал лидером
Select-String -Path C:\app\logs\worker.log -Pattern "worker: ready","leader: "

# api знает об этом
curl.exe http://127.0.0.1:8000/api/health/detailed

# worker health
curl.exe http://127.0.0.1:8001/health
```

## 12. Обратная совместимость и откат

Откат — **флагом**, не reverse-commit'ом:

1. В `backend/.env`: `WORKER_SPLIT_ENABLED=false`.
2. `Stop-ScheduledTask DnevnikTrade-Worker`.
3. Restart api — `lifespan.else`-ветка сама поднимет все демоны как
   раньше.

Код `worker.py`/`worker_leader.py`/`worker_redis.py`/`sync_pubsub.py`
остаётся в репозитории «про запас» ещё 2–4 недели после успешной
раскатки. Потом — удалить ветку `else` и флаг, почистить мёртвый код.

## 13. Стратегия тестирования

### Локально (docker compose)
```bash
cp .env.example .env   # WORKER_SPLIT_ENABLED=true, REDIS_URL=redis://redis:6379/0
docker compose up -d db redis
docker compose up backend worker
```
- В `worker`-логах строки `worker: leader acquired`, `worker: ready`.
- В `backend`-логах — только Redis-подписчик, без sync-тредов.
- `curl -X POST http://localhost:8000/api/accounts/1/sync-mt5` → 202 с
  `job_id`; в worker-логах `published sync job=... broker=mt5`.

### Integration-тест (`backend/tests/test_worker_split.py`)
```python
import os, subprocess, time, redis, pytest

@pytest.fixture
def worker_proc():
    proc = subprocess.Popen(["python", "-m", "backend.worker"],
        env={**os.environ, "WORKER_SPLIT_ENABLED": "true",
             "REDIS_URL": "redis://localhost:6379/9"})
    r = redis.from_url("redis://localhost:6379/9")
    for _ in range(30):
        if r.get("worker:leader"): break
        time.sleep(0.5)
    yield proc
    proc.terminate(); proc.wait(timeout=40)

def test_publish_round_trip(worker_proc, api_client, db): ...
```

Проверяется: round-trip publish→dispatch, переход HASH
queued→running→done, корректный graceful shutdown.

### Chaos
- Убить worker в середине синка Bybit. Через >30 с запустить новый —
  он успешно берёт leader-ключ (старый TTL истёк).
- Остановить Redis. API отдаёт обычные запросы, `publish_sync` падает
  в лог. После `docker start redis` — worker должен авто-переподписаться
  (redis-py делает reconnect в `pubsub.listen()`). Убедиться руками.

### Load
- k6 `/api/trades/?page=1&page_size=50` 100 rps, параллельно —
  `/sync-all` каждые 30 с. До split: p99 скачет в окнах синка.
  После split: стабильно.

## 14. Наблюдаемость

См. `plans/observability.md`. Добавления специфичные для split:

**Sentry tags.** `sentry_sdk.set_tag("process", settings.PROCESS_ROLE)`
в `setup_logging()`. Переменная различна в Task Scheduler задачах и
docker-compose сервисах → `process=api` vs `process=worker`.

**Worker /health на порту 8001** — отдельный модуль
`backend/worker_health.py` поднимает `http.server.HTTPServer` в своём
потоке, единственный эндпоинт `/health` возвращает `{ok, uptime, leader}`.

**Heartbeat.** Worker каждые 30 с: `SET worker:heartbeat <ts> EX 120`.
В api `/api/health/detailed`:

```json
{ "api": "ok", "db": "ok", "redis": "ok",
  "worker_last_heartbeat_age_seconds": 12,
  "worker_leader": "vps-01:2356" }
```

`age_seconds > 120` → алерт (Sentry / Telegram).

## 15. Риски и открытые вопросы

1. **Auto-logon Administrator.** После планового ребута Windows VPS
   desktop session не создаётся сама — требуется RDP-логин. Решение:
   `netplwiz` → auto-login `Administrator`. Обновить
   `reference_deploy.md`.
2. **Двойной notify при смене лидера.** Если старый worker ещё жив,
   но TTL истёк, возможна короткая одновременность. Композитный
   UNIQUE `(user_id, mt5_ticket)` и т. п. гарантируют, что двойной
   insert отвалится, а не задвоит данные. Приемлемо.
3. **db_backup пропуск ночи.** Worker выключен в 00:00 — `_loop()` на
   ближайшем старте смотрит `_latest_backup_mtime`; если >23 ч —
   немедленный catch-up. Уже реализовано в `db_backup.py`; проверить
   на smoke после split.
4. **Общий диск.** Api пишет `uploads/`, worker снимает uploads-бэкап.
   Гонка «файл открыт api, worker копирует» — `make_uploads_backup`
   ошибку на конкретный файл логирует и продолжает (не бросает).
   Следующий цикл — успешный.
5. **Потеря pub/sub при падении Redis.** Pub/sub не персистится.
   Событие, опубликованное в недоступный Redis, теряется навсегда.
   Для ручных sync-триггеров это ок (пользователь нажмёт ещё раз).
   Периодические циклы в worker независимы от Redis.
   Документируем честно: «sync requests are fire-and-forget, not
   persistent».
6. **uvicorn `--workers N` на Windows.** Работает через
   `multiprocessing.spawn`, init-код (миграции) запускается N раз
   параллельно. `ALTER TABLE IF NOT EXISTS` идемпотентен, логи будут
   шуметь. Если мешает — `--workers 1` + несколько ScheduledTask'ов
   на разных портах + nginx upstream.

## 16. Оценка трудозатрат

| Этап | Часы |
|---|---:|
| `backend/worker.py` (entry + signals + shutdown) | 4 |
| Извлечение демонов из `main.py` + feature-flag | 3 |
| `sync_pubsub.py` + правки роутеров (api→worker) | 6 |
| `worker_leader.py` + `worker_redis.py` + `worker_health.py` | 4 |
| Windows VPS: две Task Scheduler задачи + `deploy.ps1` | 3 |
| Правка `docker-compose.yml` + volumes + healthcheck | 2 |
| Тесты: unit + integration (subprocess) + chaos | 6 |
| Smoke + раскатка + 48 ч мониторинга | 4 |
| **Итого** | **≈ 32 часа (≈ 4 рабочих дня)** |

## 17. Файловый перечень (deliverables)

**Новые файлы:**

- `backend/worker.py` — точка входа.
- `backend/worker_leader.py` — leader election.
- `backend/worker_redis.py` — подписчик `sync:request`.
- `backend/worker_health.py` — /health на 8001.
- `backend/sync_pubsub.py` — `publish_sync(...)` для api.
- `backend/accounts_util.py` — `broker_of(account)` хелпер.
- `backend/tests/test_worker_split.py` — integration через `subprocess.Popen`.
- `backend/tests/test_worker_leader.py` — unit на lock.
- `backend/tests/test_sync_pubsub.py` — round-trip через fakeredis.
- `deploy.ps1` — деплой-скрипт Windows VPS.
- `plans/worker_split.md` — этот документ.

**Правки существующих:**

- `backend/config.py` — новые ключи (`WORKER_SPLIT_ENABLED` и т. п.).
- `backend/main.py` — `lifespan` с двумя ветками.
- `backend/routers/accounts.py` — `/sync-all`, `/connect-*` через
  `publish_sync` при флаге; возвращают 202 + `job_id`.
- `backend/mt5_sync.py`, `bybit_sync.py`, `binance_sync.py` —
  `start_sync_loop(stop_event=None)`, `while not stop.is_set()`.
- `backend/ctrader_sync.py` — уже поддерживает stop_event, без правок.
- `docker-compose.yml` — см. §11.1.
- `backend/.env.example` — новые ключи.
- `CLAUDE.md` — раздел «Processes»: api vs worker, Redis, leader,
  MT5 desktop-session ограничение.
- `C:\Users\Krava\.claude\projects\f--app\memory\reference_deploy.md` —
  обновить деплой-чеклист.

## 18. Чеклист перед исполнением

- [ ] Хотя бы один trigger из §1 реально сработал.
- [ ] Redis-интеграция в проде, `ws_manager` идёт через Redis.
- [ ] Sentry + структурные логи с `process`-тегом.
- [ ] `WORKER_SPLIT_ENABLED` добавлен в конфиг как `false` по умолчанию.
- [ ] `worker.py`, `worker_leader.py`, `worker_redis.py`,
      `worker_health.py` написаны, покрыты unit-тестами.
- [ ] `start_sync_loop(stop_event=)` добавлен в mt5/bybit/binance.
- [ ] `publish_sync` вызывается из всех ручных эндпоинтов `accounts.py`
      под условием `settings.WORKER_SPLIT_ENABLED`.
- [ ] Монолитная ветка в `main.lifespan` оставлена как rollback.
- [ ] Integration-тест `test_worker_split.py` зелёный в CI.
- [ ] `docker compose up worker` — `/health` на 8001 возвращает 200.
- [ ] Windows VPS: две Task Scheduler задачи созданы; ребут сервера →
      оба процесса поднимаются за 2 минуты.
- [ ] `deploy.ps1` выполнен в тихое окно (ночь МСК).
- [ ] `WORKER_SPLIT_ENABLED=true` включён в проде.
- [ ] 48 ч наблюдения: p99, CPU, Sentry, heartbeat — зелёное.
- [ ] Через 2–4 недели: удалить ветку `else` + флаг, почистить код.

---

**Ещё раз, в конце: пока ни один trigger из §1 не срабатывает, этот
план не запускается. Монолит — допустимое состояние до первых >500
активных брокерских пользователей или видимой деградации латентности.**
