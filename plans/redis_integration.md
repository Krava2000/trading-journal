# Redis integration plan

План внедрения Redis как общего слоя состояния для FastAPI + Next.js проекта
DnevnikTrade. Цель — убрать привязку к единственному процессу uvicorn и
подготовить почву для `--workers N` и последующего выделения отдельных
воркер-процессов (см. параллельный `plans/worker_split.md`).

## 1. Цель и не-цели

**Цель.** Вынести всё общее состояние из памяти одного процесса в Redis:
реестр WebSocket-соединений, счётчики попыток логина, хранилище OAuth-state
для cTrader, суточный счётчик демо-логинов, кэш курсов валют. После этого
backend можно запускать в нескольких процессах uvicorn на одной машине и —
позднее — разделить на несколько независимых сервисов (API, WebSocket,
фоновые синхронизаторы).

**Не-цели (v1).**
- Полноценный Redis Cluster / Sentinel. Одиночный экземпляр с AOF
  персистентностью более чем достаточен для нашей нагрузки.
- Очереди задач (Celery/RQ/Arq). Фоновые задачи сейчас в потоках; миграция
  в очередь — отдельный план.
- Кэш ORM-запросов. Добавим точечно только `/exchange-rates`.
- Pub/Sub как гарантированная доставка. Принимаем at-most-once — клиент
  всё равно перечитывает состояние из Postgres после WS-уведомления.

## 2. Что именно мигрируем

Ссылки на текущие файлы с in-memory состоянием:

| Подсистема | Текущий файл | Тип хранилища |
|---|---|---|
| WebSocket-реестр | `backend/ws_manager.py` (класс `ConnectionManager`) | `dict[int, list[WebSocket]]` под `asyncio.Lock` |
| Rate-limit логина/регистрации | `backend/routers/auth.py` (класс `RateLimiter`, строки 36–52) | `defaultdict(list)` с таймстемпами |
| Rate-limit писем | `backend/routers/auth.py` (`EmailRateLimiter`, 55–72) | `dict[str, float]` |
| OAuth state cTrader | `backend/ctrader_oauth.py` (`_StateStore`, строки 59–93) | `dict[str, _StateEntry]` под `threading.Lock` |
| Счётчик демо-логинов | `backend/demo_counter.py` | JSON-файл `backend/demo_counters.json` под `threading.Lock` |
| Кэш курсов валют | `backend/main.py` (строки 520–538) | модульная переменная `_rates_cache` |

## 3. Выбор хоста и клиента

### 3.1 Production на Windows VPS: Memurai vs WSL2 Redis vs Upstash

| Вариант | Плюсы | Минусы | Подходит? |
|---|---|---|---|
| **Memurai Developer** (бесплатная, Redis 7-совместимая для Windows) | Нативная служба Windows, ставится как MSI, автозапуск, AOF-персистентность, команды/протокол полностью совместимы с Redis 7 на уровне ключевых операций (INCR, EXPIRE, PSUBSCRIBE, SET NX EX, SETEX) | Сторонний форк — теоретически может отстать от апстрима; бесплатная редакция ограничена 32 ГБ данных (нам хватит с запасом) | **Да, основной вариант** |
| WSL2 + нативный Redis | Апстрим-код 1:1, официальные пакеты | WSL2 пожирает память (у нас уже лимит 2 ГБ в `~/.wslconfig`); нужен отдельный systemd-юнит/скрипт автозапуска при входе в Windows; трафик между Windows-процессом uvicorn и Redis в WSL2 идёт через `localhost:6379`, но через сетевой мост WSL2 (+latency) | Нет — лишняя сложность |
| Upstash (managed) | Ничего ставить не надо, HTTPS-доступ, бесплатный тариф 10k команд/сутки и 256 МБ | 10k команд/сутки — это только `INCR` на rate-limit за сутки при 7 активных пользователях (120 req/min × 1440 min = 172k). Платный план от $0.20 за 100k команд быстро догоняет стоимость VPS. Дополнительный сетевой hop до внешнего дата-центра = +20–50 мс на каждый вызов | Для dev-облака — ок; prod — нет |

**Решение.** Prod — Memurai Developer как служба Windows. Dev (docker compose) —
официальный `redis:7-alpine`. Код одинаковый, клиент один и тот же.

### 3.2 Python-клиент

Берём **`redis>=5.0`** (`pip install redis`), у которого встроенный
`redis.asyncio.Redis`. Не `aioredis` (давно депрекейтнут и влит в `redis-py`).
Никаких дополнительных зависимостей.

Добавить в `backend/requirements.txt`:
```
redis>=5.0.0
```

## 4. Конфигурация

### 4.1 `backend/config.py` — новый блок

```python
# ── Redis (shared-state cache + pub/sub) ──────────────────────────────
REDIS_ENABLED: bool = True
REDIS_URL: str = "redis://localhost:6379/0"
REDIS_PASSWORD: str = ""            # если пусто — без AUTH
REDIS_NAMESPACE: str = "dt"         # префикс ко всем ключам: dt:ws:user:123
REDIS_CONNECT_TIMEOUT_SECONDS: float = 2.0
REDIS_SOCKET_TIMEOUT_SECONDS: float = 2.0
# Пороги деградации
REDIS_FAIL_OPEN_RATELIMIT: bool = True   # см. раздел 7
```

### 4.2 `.env.example`

```
REDIS_ENABLED=true
REDIS_URL=redis://localhost:6379/0
REDIS_PASSWORD=
REDIS_NAMESPACE=dt
```

### 4.3 `docker-compose.yml` — диф

```yaml
  redis:
    image: redis:7-alpine
    restart: unless-stopped
    command: >
      redis-server
      --appendonly yes
      --maxmemory 256mb
      --maxmemory-policy noeviction
      --requirepass ${REDIS_PASSWORD:-}
    volumes:
      - redisdata:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      retries: 5

  backend:
    depends_on:
      db:
        condition: service_healthy
      redis:
        condition: service_healthy
    environment:
      # ... существующее ...
      REDIS_URL: redis://redis:6379/0
      REDIS_PASSWORD: ${REDIS_PASSWORD:-}

volumes:
  pgdata:
  redisdata:
```

Порт 6379 наружу **не** пробрасываем — доступ только из сети compose.

## 5. Клиент-обёртка `backend/redis_client.py`

Синглтон, создаваемый в `lifespan`, с graceful degradation: если
`REDIS_ENABLED=false` или коннект упал — возвращаем no-op заглушку, и
каждый вызывающий код сам решает, что делать при `None`.

```python
"""Общий Redis-клиент. Создаётся в main.lifespan, закрывается на shutdown.

Контракт: если Redis недоступен, get_redis() возвращает None. Вызывающий
код обязан обработать этот случай (fail-open/fail-closed — по месту).
"""
from __future__ import annotations
import logging
from typing import Optional
import redis.asyncio as aioredis
from redis.asyncio import Redis
from .config import settings

logger = logging.getLogger(__name__)

_client: Optional[Redis] = None


def _build_client() -> Redis:
    return aioredis.from_url(
        settings.REDIS_URL,
        password=settings.REDIS_PASSWORD or None,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=settings.REDIS_CONNECT_TIMEOUT_SECONDS,
        socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
        health_check_interval=30,
        retry_on_timeout=True,
    )


async def startup() -> None:
    """Вызывается из main.lifespan. Не падает, если Redis недоступен."""
    global _client
    if not settings.REDIS_ENABLED:
        logger.info("redis: disabled via REDIS_ENABLED=false")
        return
    try:
        _client = _build_client()
        await _client.ping()
        logger.info("redis: connected to %s", settings.REDIS_URL)
    except Exception as e:
        logger.warning("redis: connect failed (%s) — continuing in degraded mode", e)
        _client = None


async def shutdown() -> None:
    global _client
    if _client is not None:
        try:
            await _client.close()
        finally:
            _client = None


def get_redis() -> Optional[Redis]:
    """FastAPI dependency / прямой вызов. None = Redis недоступен."""
    return _client


async def ping() -> bool:
    """Для /health/detailed (см. plans/observability.md)."""
    if _client is None:
        return False
    try:
        return await _client.ping()
    except Exception:
        return False


def key(*parts: str) -> str:
    """Собирает ключ с неймспейсом: key('ws','user','123') -> 'dt:ws:user:123'."""
    return ":".join((settings.REDIS_NAMESPACE, *parts))
```

Подключение в `main.py`:

```python
from . import redis_client

@asynccontextmanager
async def lifespan(app: FastAPI):
    await redis_client.startup()
    # ... существующие старты ...
    ws_subscriber_task = asyncio.create_task(ws_manager.start_subscriber())
    try:
        yield
    finally:
        ws_subscriber_task.cancel()
        await redis_client.shutdown()
```

## 6. Адресная модель ключей

| Ключ | Тип | TTL | Владелец |
|---|---|---|---|
| `dt:ws:user:{uid}` | pub/sub channel | — | `ws_manager` |
| `dt:ws:presence:{uid}` | SET of `worker_id` | обновляется каждые 60 с, TTL 120 с | `ws_manager` |
| `dt:rl:login:{ip}` | INT counter | 300 с | `routers/auth.py::RateLimiter` |
| `dt:rl:register:{ip}` | INT counter | 900 с | то же |
| `dt:rl:email:{email}` | INT counter | 300 с | `EmailRateLimiter` |
| `dt:rl:api:{uid}` | INT counter | 60 с | новый middleware |
| `dt:rl:sync:{account_id}` | STRING marker | 10 с | `routers/accounts.py::connect-*` (см. §8a) |
| `dt:ctrader:oauth:{state}` | STRING JSON `{user_id, created_at}` | 600 с | `ctrader_oauth.py` |
| `dt:demo:logins:{YYYY-MM-DD}` | INT counter | 172800 с (48 ч) | `demo_counter.py` |
| `dt:cache:fx:rates` | STRING JSON | 3600 с (`main.py::exchange_rates`) | |
| `dt:lock:ctrader:link:{uid}` | STRING (SET NX EX) | 10 с | `ctrader_oauth.link` |

Пространство `dt:` задаётся через `REDIS_NAMESPACE` — для dev можно сменить
на `dtdev:` и делить один Redis между dev и smoke-тестами без коллизий.

## 7. Миграция rate-limiter'ов (`backend/routers/auth.py`)

### 7.1 Текущий код (in-memory)

```python
class RateLimiter:
    def __init__(self, max_attempts=5, window_seconds=300):
        self.max_attempts = max_attempts
        self.window = window_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def is_limited(self, key: str) -> bool:
        now = time.time()
        self._attempts[key] = [t for t in self._attempts[key] if now - t < self.window]
        return len(self._attempts[key]) >= self.max_attempts

    def record(self, key: str):
        self._attempts[key].append(time.time())

login_limiter = RateLimiter(max_attempts=5, window_seconds=300)
register_limiter = RateLimiter(max_attempts=3, window_seconds=900)
```

### 7.2 Новый код

```python
# backend/rate_limit.py  (новый модуль — используется и из auth.py, и из middleware)
import logging
import time
from collections import defaultdict
from typing import Optional
from . import redis_client
from .config import settings

logger = logging.getLogger(__name__)

# Fallback на in-memory, если Redis недоступен. Мы принимаем, что при падении
# Redis потеряем синхронизацию между процессами — лучше, чем отказ в сервисе.
_memory: dict[str, list[float]] = defaultdict(list)


async def hit(bucket: str, ident: str, limit: int, window: int) -> bool:
    """Возвращает True, если запрос должен быть отклонён (лимит превышен)."""
    r = redis_client.get_redis()
    if r is None:
        return _hit_memory(bucket, ident, limit, window)
    key = redis_client.key("rl", bucket, ident)
    try:
        count = await r.incr(key)
        if count == 1:
            await r.expire(key, window)
        return count > limit
    except Exception as e:
        logger.warning("redis: rate_limit hit failed (%s) — fallback memory", e)
        return _hit_memory(bucket, ident, limit, window)


def _hit_memory(bucket: str, ident: str, limit: int, window: int) -> bool:
    now = time.time()
    k = f"{bucket}:{ident}"
    _memory[k] = [t for t in _memory[k] if now - t < window]
    _memory[k].append(now)
    return len(_memory[k]) > limit
```

Патч `routers/auth.py`:

```python
# было
if login_limiter.is_limited(ip):
    raise HTTPException(status_code=429, detail="Too many login attempts...")
login_limiter.record(ip)

# стало
from ..rate_limit import hit
if await hit("login", ip, limit=5, window=300):
    raise HTTPException(status_code=429, detail="Too many login attempts...")
```

То же для `/register` (bucket=`register`, limit=3, window=900) и для
`EmailRateLimiter` (bucket=`email`, limit=1, window=300).

### 7.3 Fail-open vs fail-closed — решение по каждой подсистеме

| Подсистема | Режим при падении Redis | Обоснование |
|---|---|---|
| **Login rate-limit** | Fail-open (разрешаем запрос) с переходом на in-memory fallback | Отказ логина при падении Redis = полный отказ сервиса. Брутфорс защищён и паролями bcrypt, и разными IP у реальных атак; in-memory fallback внутри одного процесса продолжает работать |
| **Register rate-limit** | Fail-open | То же |
| **Email rate-limit** | Fail-open | Последствия — лишнее письмо; приемлемо |
| **API rate-limit** (новый) | Fail-open | Блокировать всех — хуже, чем пропустить |
| **OAuth state cTrader** | **Fail-closed** (вернуть 503) | Без валидации state OAuth небезопасен — CSRF/replay. Пользователь просто повторит через 30 с |
| **Демо-счётчик** | Fail-silent (0 увеличение) | Аналитический показатель, не криплюсь из-за пропуска |
| **WS pub/sub** | Fail-silent | Клиент всё равно переполит через ручной refresh/reconnect |
| **FX rates** | Fail-open (fallback на дефолтный словарь) | Уже есть жёсткий дефолт `{USD:1, EUR:0.92, GBP:0.78}` |

**Эскалация для login:** если Redis недоступен дольше 30 с подряд, опционально
переключаемся на fail-closed и шлём алерт в Sentry. Реализация — счётчик
подряд идущих ошибок в `rate_limit.hit`; при `>= N` бросаем 503.
Эта логика помечена как v1.1 — в v1 оставляем чистый fail-open с WARN-логом.

## 8. Миграция `RateLimiter` для API (новый middleware)

Глобальный per-user лимит `120 req/min` на всё, что под `/api/*` с cookie:

```python
# backend/middleware/api_rate_limit.py
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request
from fastapi.responses import JSONResponse
from ..rate_limit import hit
from ..auth import COOKIE_NAME, _decode_token

class ApiRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        uid = self._uid(request) or f"ip:{request.client.host}"
        if await hit("api", str(uid), limit=120, window=60):
            return JSONResponse({"detail": "Too many requests"}, status_code=429)
        return await call_next(request)

    @staticmethod
    def _uid(request: Request):
        tok = request.cookies.get(COOKIE_NAME)
        if not tok:
            return None
        return _decode_token(tok)
```

Подключение — после `CORSMiddleware` и `SlidingSessionMiddleware` в `main.py`.

## 8a. Throttle ручного синка аккаунта

После перевода брокерских синков на on-demand
(см. [plans/on_demand_sync.md](on_demand_sync.md)) юзер жмёт
«Синхронизировать» сам. Без защиты повторный клик или двойной тап
дёрнет брокерский API дважды за секунду — рискуем получить 429 от Bybit
/ Binance, а MT5-терминал не любит параллельные логины в один аккаунт.

Ключ: `dt:rl:sync:{account_id}`. TTL 10 с. Marker-строка (любое значение).

```python
# в backend/routers/accounts.py — хелпер один на все 4 connect-* и /sync-all
async def _claim_sync_slot(redis, account_id: int) -> bool:
    """SET NX EX — возвращает True, если слот занят этим запросом."""
    if redis is None:
        return True  # fallback без Redis: дросель выключен, полагаемся на sync_status
    ok = await redis.set(f"dt:rl:sync:{account_id}", "1", ex=10, nx=True)
    return bool(ok)
```

В каждом `/api/accounts/{account_id}/connect-*` перед запуском Thread:
```python
if not await _claim_sync_slot(redis, account_id):
    raise HTTPException(status_code=429, detail="Подождите 10 секунд — синк этого аккаунта уже запущен")
```

В `/sync-all` — `_claim_sync_slot` вызывается для каждого `account_id`,
клиент-сайд получает HTTPException с массивом throttled-аккаунтов в теле
(либо отфильтровывает их и синкает остальные — выбрать один вариант при
реализации).

Fail-mode: **fail-open**. Если Redis недоступен, throttle пропускает
все клики. Допустимо: защитный in-memory fallback через `sync_status`
(§4.1 плана on_demand_sync) уже защищает от параллельного синка одного
аккаунта двумя запросами одновременно — этого минимума хватит.

## 9. Миграция OAuth state cTrader (`backend/ctrader_oauth.py`)

### 9.1 Текущий код

`_StateStore` хранит `dict[str, _StateEntry]` под `threading.Lock`, TTL 10 мин,
`consume` атомарно удаляет и возвращает `user_id`.

### 9.2 Новый код

```python
# заменяем _StateStore на две функции поверх Redis

import json, time, secrets
from . import redis_client
from .config import settings

_STATE_TTL_SECONDS = 10 * 60


async def issue_state(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    r = redis_client.get_redis()
    if r is None:
        raise OAuthError("State store unavailable")   # fail-closed
    key = redis_client.key("ctrader", "oauth", token)
    payload = json.dumps({"user_id": user_id, "created_at": time.time()})
    # NX гарантирует отсутствие коллизий и защищает от переиспользования state
    ok = await r.set(key, payload, ex=_STATE_TTL_SECONDS, nx=True)
    if not ok:
        raise OAuthError("State collision — retry")
    return token


async def consume_state(token: str) -> int | None:
    """Атомарно читает и удаляет ключ. Pipeline с GETDEL (Redis 6.2+)."""
    r = redis_client.get_redis()
    if r is None:
        return None
    key = redis_client.key("ctrader", "oauth", token)
    try:
        raw = await r.getdel(key)
    except Exception:
        return None
    if raw is None:
        return None
    try:
        entry = json.loads(raw)
    except ValueError:
        return None
    # TTL уже гарантирован Redis, но на всякий случай
    if time.time() - float(entry["created_at"]) > _STATE_TTL_SECONDS:
        return None
    return int(entry["user_id"])
```

Вызывающий код `routers/ctrader_oauth.py` меняет `issue_state` / `consume_state`
на `await issue_state` / `await consume_state` (обе функции становятся async —
эндпоинты уже async, так что правок чуть-чуть).

Также вводим короткую блокировку для финального шага линковки, чтобы
два одновременных клика не создали два одинаковых `Account`:

```python
async def with_link_lock(user_id: int):
    r = redis_client.get_redis()
    if r is None:
        return True  # fail-open: одиночный процесс защищён транзакцией БД
    key = redis_client.key("lock", "ctrader", "link", str(user_id))
    return await r.set(key, "1", ex=10, nx=True)
```

## 10. Миграция демо-счётчика (`backend/demo_counter.py`)

JSON-файл выкидываем целиком, оставляем API совместимое.

```python
"""Daily demo-login counter, backed by Redis INCR.

Fallback: если Redis недоступен — возвращаем 0 (не критичный показатель).
"""
from datetime import datetime, timezone
from . import redis_client

_RETENTION_SECONDS = 48 * 3600   # храним ровно сегодня + вчера


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


async def bump() -> int:
    r = redis_client.get_redis()
    if r is None:
        return 0
    key = redis_client.key("demo", "logins", _today())
    try:
        count = await r.incr(key)
        if count == 1:
            await r.expire(key, _RETENTION_SECONDS)
        return int(count)
    except Exception:
        return 0


async def today_count() -> int:
    r = redis_client.get_redis()
    if r is None:
        return 0
    key = redis_client.key("demo", "logins", _today())
    try:
        val = await r.get(key)
        return int(val) if val else 0
    except Exception:
        return 0
```

Патчи:
- `routers/auth.py` строка 223–224 — `demo_counter.bump()` → `await demo_counter.bump()`.
- `routers/admin.py` строка 68 — `demo_counter.today_count()` → `await demo_counter.today_count()`
  (эндпоинт переводится в `async def`).
- Файл `backend/demo_counters.json` можно оставить на одну деплой-итерацию
  (после фазы 2 — удалить; безопасно, потому что ключ переживает рестарт в Redis).

## 11. WebSocket pub/sub миграция

Самая рискованная часть — ломаем соглашение «одна копия состояния на процесс».

### 11.1 Цели и гарантии

- `ws_manager.notify_user(uid, payload)` публикует JSON в `dt:ws:user:{uid}`.
- Каждый процесс (worker) держит **одну** корутину-подписчика на
  `dt:ws:user:*` (PSUBSCRIBE) и, получив сообщение, доставляет его только тем
  сокетам, которые физически открыты в этом процессе.
- Оптимизация: перед `PUBLISH` проверяем `dt:ws:presence:{uid}` — если там
  пусто, никто не подключён, пропускаем публикацию (экономит трафик pub/sub).
- Гарантии доставки — at-most-once. Клиент после WS-сообщения всегда
  идёт в REST за актуальными данными (TanStack Query invalidate + refetch),
  поэтому потеря одного сообщения приводит максимум к задержке обновления,
  а не к расхождению состояния.

### 11.2 Новый `backend/ws_manager.py`

```python
import asyncio
import json
import logging
import os
import uuid
from fastapi import WebSocket
from . import redis_client

logger = logging.getLogger(__name__)

# Уникальный идентификатор воркера (pid + рандом) — чтобы различать процессы
# в SET presence. Сохраняется на время жизни процесса.
WORKER_ID = f"{os.getpid()}:{uuid.uuid4().hex[:6]}"

_CHANNEL_PATTERN = "*"        # резолвится через redis_client.key
_PRESENCE_TTL = 120           # обновляется каждые 60 с из _heartbeat


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[int, list[WebSocket]] = {}
        self._lock = asyncio.Lock()

    # ---- локальные сокеты ----
    async def connect(self, user_id: int, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.setdefault(user_id, []).append(ws)
        await self._presence_add(user_id)

    async def disconnect(self, user_id: int, ws: WebSocket) -> None:
        async with self._lock:
            conns = self._connections.get(user_id, [])
            if ws in conns:
                conns.remove(ws)
            empty = not conns
            if empty:
                self._connections.pop(user_id, None)
        if empty:
            await self._presence_remove(user_id)

    # ---- публикация (вызывается кем угодно в любом процессе) ----
    async def notify_user(self, user_id: int, payload: dict) -> None:
        r = redis_client.get_redis()
        if r is None:
            # fallback: шлём только локально
            await self._local_deliver(user_id, payload)
            return
        # опционально: проверить presence, чтобы не паблишить в пустоту
        presence_key = redis_client.key("ws", "presence", str(user_id))
        try:
            has = await r.scard(presence_key)
            if has == 0:
                return
            channel = redis_client.key("ws", "user", str(user_id))
            await r.publish(channel, json.dumps(payload))
        except Exception as e:
            logger.warning("redis: publish failed (%s) — fallback local", e)
            await self._local_deliver(user_id, payload)

    async def broadcast_all(self, payload: dict) -> None:
        # Редкий путь (используется только на shutdown уведомлениях).
        # Ходим по всем user_id в presence SET-ах — но PSUBSCRIBE справляется
        # дешевле; оставляем broadcast_all как локальную рассылку только.
        async with self._lock:
            uids = list(self._connections)
        for uid in uids:
            await self._local_deliver(uid, payload)

    # ---- внутреннее ----
    async def _local_deliver(self, user_id: int, payload: dict) -> None:
        async with self._lock:
            conns = list(self._connections.get(user_id, []))
        dead = []
        for ws in conns:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.get(user_id, []).remove(ws) if ws in self._connections.get(user_id, []) else None

    async def _presence_add(self, user_id: int) -> None:
        r = redis_client.get_redis()
        if r is None:
            return
        key = redis_client.key("ws", "presence", str(user_id))
        try:
            await r.sadd(key, WORKER_ID)
            await r.expire(key, _PRESENCE_TTL)
        except Exception:
            pass

    async def _presence_remove(self, user_id: int) -> None:
        r = redis_client.get_redis()
        if r is None:
            return
        key = redis_client.key("ws", "presence", str(user_id))
        try:
            await r.srem(key, WORKER_ID)
        except Exception:
            pass

    # ---- подписчик (одна корутина на процесс) ----
    async def start_subscriber(self) -> None:
        """Слушает pub/sub и раздаёт локальным сокетам."""
        r = redis_client.get_redis()
        if r is None:
            return
        pattern = redis_client.key("ws", "user", _CHANNEL_PATTERN)
        while True:
            try:
                pubsub = r.pubsub()
                await pubsub.psubscribe(pattern)
                async for msg in pubsub.listen():
                    if msg.get("type") != "pmessage":
                        continue
                    channel = msg["channel"]
                    # последний сегмент = user_id
                    uid = int(channel.rsplit(":", 1)[-1])
                    try:
                        payload = json.loads(msg["data"])
                    except Exception:
                        continue
                    await self._local_deliver(uid, payload)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("redis: pubsub reconnect in 2s (%s)", e)
                await asyncio.sleep(2)


manager = ConnectionManager()
```

### 11.3 Жизненный цикл в `lifespan`

```python
ws_task = asyncio.create_task(manager.start_subscriber())
# heartbeat для presence TTL
async def _heartbeat():
    while True:
        await asyncio.sleep(60)
        async with manager._lock:
            uids = list(manager._connections)
        for uid in uids:
            await manager._presence_add(uid)
hb_task = asyncio.create_task(_heartbeat())
yield
ws_task.cancel(); hb_task.cancel()
```

### 11.4 `/internal/notify` — изменений **нет**, он просто вызывает
`manager.notify_user`, который теперь сам паблишит в Redis.

## 12. Миграция кэша курсов валют

`backend/main.py` строки 517–540 — перенесём в Redis с тем же TTL:

```python
CACHE_KEY = "cache:fx:rates"
CACHE_TTL = 3600  # 1 час (раньше было 24 ч — спокойно можно 1 ч)

@app.get("/api/exchange-rates")
async def exchange_rates():
    r = redis_client.get_redis()
    if r is not None:
        try:
            cached = await r.get(redis_client.key(CACHE_KEY))
            if cached:
                return json.loads(cached)
        except Exception:
            pass
    # фетч upstream
    rates = {"USD": 1, "EUR": 0.92, "GBP": 0.78}
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5) as c:
            resp = await c.get("https://open.er-api.com/v6/latest/USD")
            data = resp.json()
            if data.get("result") == "success":
                rr = data["rates"]
                rates = {"USD": 1, "EUR": rr.get("EUR", 0.92), "GBP": rr.get("GBP", 0.78)}
    except Exception:
        pass
    payload = {"rates": rates}
    if r is not None:
        try:
            await r.set(redis_client.key(CACHE_KEY), json.dumps(payload), ex=CACHE_TTL)
        except Exception:
            pass
    return payload
```

Глобальный `_rates_cache` dict удаляется.

## 13. Стратегия миграции (zero-downtime-ish)

Каждая фаза — отдельный деплой. Между фазами — минимум 24 часа на
наблюдение. Откат — правка одного флага в `.env`.

| Фаза | Что деплоим | Флаги для включения | Откат |
|---|---|---|---|
| **0** | Код клиента-обёртки + `redis_client.startup` + новые модули `rate_limit.py`, `demo_counter.py`-новый. Старые in-memory объекты остаются. Подсистемы продолжают работать по-старому. | — | — |
| **1** | Поднять Redis-контейнер / Memurai на prod. Включить `REDIS_ENABLED=true`, но **никто** ещё не читает/пишет — проверяем `/health/detailed` → `redis.ok=true` | `REDIS_ENABLED=true` | `REDIS_ENABLED=false` |
| **2** | Перевести демо-счётчик | мёрж PR + деплой | Откат PR |
| **3** | Перевести rate-limiter логина/регистрации/писем + API middleware | то же | Откат PR |
| **4** | Перевести cTrader OAuth state (+ link lock) | то же | Откат PR |
| **5** | WebSocket pub/sub. Деплой «по очереди»: сначала без `--workers N` (проверяем, что процесс работает корректно сам с собой через Redis), потом `--workers 2` на 24 часа мониторинга, потом 4 | то же | Откат PR + `--workers 1` |

Состояние старых in-memory хранилищ при деплое **всегда** теряется (рестарт
процесса), так что миграция данных не нужна: счётчики начинают с нуля.

## 14. Безопасность

- Порт 6379 **никогда** не торчит в интернет: в compose — только внутренняя
  сеть, на VPS Memurai слушает `127.0.0.1:6379` + опционально `requirepass`.
- `REDIS_PASSWORD` в `.env`, не в репозитории.
- PII в Redis не храним: нет e-mail, паролей, JWT в открытом виде. В state
  лежит только `user_id` (числовой) + таймстемп. Rate-limit — по IP/uid.
- Namespace `dt:` предотвращает коллизии с другими приложениями, если
  Redis будет делиться.
- ACL (опционально, Redis 6+): создать пользователя `dnevniktrade` с правами
  только на ключи `dt:*`:
  ```
  ACL SETUSER dnevniktrade on >PASSWORD ~dt:* +@all -@dangerous
  ```
  Не делаем в v1, но оставляем задел.

## 15. Тестирование

### 15.1 Инфраструктура

- Локально: `docker compose up redis` (или `make redis-dev`).
- Для CI — сервис-контейнер в GitHub Actions:
  ```yaml
  services:
    redis:
      image: redis:7-alpine
      ports: ["6379:6379"]
      options: >-
        --health-cmd "redis-cli ping" --health-interval 5s
        --health-timeout 3s --health-retries 5
  ```

### 15.2 Pytest-фикстура

```python
# backend/tests/conftest.py
import pytest_asyncio
import redis.asyncio as aioredis

@pytest_asyncio.fixture
async def redis_client_fixture():
    r = aioredis.from_url("redis://localhost:6379/15", decode_responses=True)
    await r.flushdb()
    yield r
    await r.flushdb()
    await r.close()
```

### 15.3 Unit-тесты (новые)

- `backend/tests/test_rate_limit.py`
  - лимит срабатывает на N+1 запросе.
  - счётчик сбрасывается после окна (манипуляция TTL через `PEXPIRE 1`).
  - fail-open при отсутствующем Redis: `hit()` не бросает, возвращает False.
- `backend/tests/test_ctrader_oauth_state.py` — переписать существующий
  `test_state_consumed_only_once` / `test_state_ttl_expiry` на Redis-бэкенд.
- `backend/tests/test_ws_pubsub.py`
  - два `ConnectionManager` на разных worker_id: `connect` в одном,
    `notify_user` в другом → сообщение приезжает в первый.
  - если никто не подключён, `publish` не вызывается (проверяем mock на `scard`).
- `backend/tests/test_demo_counter_redis.py` — bump/read, TTL выставляется
  только при первом `INCR`.

### 15.4 Multi-worker smoke

После фазы 5 запускаем локально:
```
uvicorn --workers 2 backend.main:app
```
- Открыть два браузера, логин в каждом.
- Прогнать вручную `POST /internal/notify` — убедиться, что сообщение
  долетает до клиентов, подключённых к разным воркерам.
- Закрыть один WS → `scard dt:ws:presence:{uid}` уменьшается на 1.
- Убить один воркер (kill -9) → оставшийся продолжает обслуживать своих
  пользователей; presence TTL в 120 с очистит мёртвые записи.

## 16. Observability

Кросс-ссылка: `plans/observability.md`.

- В `/health/detailed` добавить поле `redis`: `{ok: bool, latency_ms: int}`.
- На старте `main.lifespan` логируем `redis: connected` / `redis: degraded`.
- Sentry: тег `component=redis` на исключениях. В `before_send` отфильтровать
  `ConnectionRefusedError` / `TimeoutError` с текстом про `6379`, чтобы не
  засорять Issues при рестартах Redis.
- Прометей-метрики (опционально, позже):
  `redis_ops_total{op="incr",status="ok|fail"}`, `redis_pubsub_messages_total`.

## 17. Риски и открытые вопросы

- **Fail-open rate-limit.** Теоретически атакующий может положить Redis и
  начать брутфорс. Митигация: Memurai как служба Windows перезапускается
  автоматически; плюс эскалация на fail-closed при > 30 с даунтайма
  (запланировано на v1.1).
- **Pub/Sub без персистентности.** Сообщения, опубликованные в момент
  рестарта Redis, теряются. Для нашего use-case (invalidate TanStack Query)
  приемлемо — клиент реконнектится и всё равно перетянет данные.
- **Memurai параметры.** Проверить, что `PSUBSCRIBE`, `GETDEL`, `SET ... NX EX`,
  `SCARD`, `SADD`, `INCR`, `EXPIRE` — все реализованы в текущей бесплатной
  редакции Memurai. На момент проверки (апрель 2026) — да, все команды
  Redis 7.2-совместимы. Держать в уме на будущих обновлениях.
- **Upstash free tier.** 10k команд/сутки. Уже при 7 активных пользователях
  один только rate-limit middleware съест квоту. Вывод: Upstash — только для
  dev облака (запасной сценарий), prod — self-hosted Memurai.
- **Backup Redis.** AOF-файл в `/data` на Docker-volume. Ничего
  критичного не хранится (всё эфемерное), но полезно включить в
  существующий `db_backup` daemon скрип `redis-cli save` раз в сутки —
  запланировано отдельно, v1 пропускает.
- **Подключение pydantic-settings к новым полям.** `Settings` в `config.py`
  подхватит их из `.env` автоматически — ничего не нужно делать.
- **Async демо-counter, async admin-эндпоинт.** Переход `def → async def`
  требует аккуратности в `routers/admin.py`: проверить, что других синхронных
  вызовов `demo_counter` не осталось (`grep demo_counter` даёт только 3
  места — безопасно).

## 18. Оценка трудозатрат

| Шаг | Часы |
|---|---|
| `redis_client.py` + конфиг + `.env.example` + docker-compose правки | 2 |
| `rate_limit.py` + миграция auth limiters + API middleware | 3 |
| Миграция cTrader OAuth state | 1.5 |
| Миграция демо-счётчика + удаление JSON-файла | 1 |
| Кэш курсов валют | 0.5 |
| `ws_manager.py` + подписчик + presence + heartbeat | 4 |
| Unit-тесты (rate-limit, state, pubsub, counter) | 3 |
| Multi-worker smoke + настройка Memurai на prod | 2 |
| Обновление `CLAUDE.md`, `plans/*`, деплой-раннбук | 1 |
| Ревью / багфикс-буфер | 3 |
| **Итого** | **~21 ч (≈3 рабочих дня)** |

## 19. Файл-за-файлом (deliverables)

### Новые файлы
- `backend/redis_client.py` — клиент-обёртка (код в §5).
- `backend/rate_limit.py` — общий `hit()` для всех лимитеров (§7.2).
- `backend/middleware/api_rate_limit.py` — per-user API-лимит (§8).
- `backend/middleware/__init__.py` — пустой, если папки не было.
- `backend/tests/test_rate_limit.py`
- `backend/tests/test_ws_pubsub.py`
- `backend/tests/test_demo_counter_redis.py`

### Правки
- `backend/config.py` — блок Redis (§4.1).
- `backend/main.py` — импорт `redis_client`, `ws_task` / `hb_task` в `lifespan`,
  регистрация `ApiRateLimitMiddleware`, перенос `/api/exchange-rates` на
  Redis, удаление глобального `_rates_cache`.
- `backend/ws_manager.py` — полностью переписан (§11.2).
- `backend/routers/ws.py` — изменений минимум; `notify_user` уже инкапсулирует
  Redis-публикацию.
- `backend/routers/auth.py` — удалить классы `RateLimiter` / `EmailRateLimiter`,
  заменить на `await hit(...)`; `demo_counter.bump()` → `await`.
- `backend/routers/admin.py` — `demo_logins_today` становится `async def`,
  `await demo_counter.today_count()`.
- `backend/ctrader_oauth.py` — `_StateStore` удалён, новые `issue_state` /
  `consume_state` — async (§9.2). Вместе с ними обновить `routers/ctrader_oauth.py`
  на `await`.
- `backend/demo_counter.py` — переписан под Redis (§10).
- `backend/tests/test_ctrader_oauth.py` — адаптировать под Redis-фикстуру.
- `backend/requirements.txt` — `redis>=5.0.0`.
- `docker-compose.yml` — сервис `redis` + volume + depends_on (§4.3).
- `.env.example` — переменные (§4.2).
- `CLAUDE.md` — раздел «Stack» добавляет Redis; новый подраздел
  «Shared-state layer (Redis)» с описанием ключей, pub/sub, fail-open политики.

### Удаляется
- `backend/demo_counters.json` — после фазы 2 (safe-to-delete).

## 20. Готовый чек-лист (вставить в TodoWrite при старте)

- [ ] `pip install redis>=5.0.0` + дописать в `requirements.txt`
- [ ] Дописать блок Redis в `backend/config.py`, `.env.example`
- [ ] Сервис `redis:7-alpine` в `docker-compose.yml` + volume + healthcheck
- [ ] Поднять Memurai Developer на prod VPS, включить автостарт-службу,
      прогнать `redis-cli ping`
- [ ] Создать `backend/redis_client.py`, подключить `startup/shutdown` в
      `main.lifespan`
- [ ] `/health/detailed` → `redis.ok` (см. plans/observability.md)
- [ ] `backend/rate_limit.py` + миграция `login_limiter`, `register_limiter`,
      `email_limiter` в `routers/auth.py`
- [ ] `ApiRateLimitMiddleware` + регистрация в `main.py`
- [ ] Миграция `ctrader_oauth._StateStore` → Redis, async I/O
- [ ] Миграция `demo_counter` → Redis, перевести вызовы на `await`
- [ ] Перенос `/api/exchange-rates` на Redis-кэш
- [ ] Переписать `ws_manager.ConnectionManager` с pub/sub + presence
- [ ] Подписчик-корутина и heartbeat в `main.lifespan`
- [ ] Unit-тесты (rate-limit, oauth state, pubsub, demo counter)
- [ ] Fixture в `conftest.py` с `flushdb()` на DB 15
- [ ] Smoke-тест `uvicorn --workers 2` + проверка доставки через разные
      воркеры
- [ ] Фаза 2 деплой — переключить демо-счётчик (первое боевое включение
      Redis на prod)
- [ ] Фаза 3 деплой — rate-limit на Redis
- [ ] Фаза 4 деплой — OAuth state на Redis
- [ ] Фаза 5 деплой — WS pub/sub; затем `--workers 2` на 24 часа мониторинга
- [ ] Удалить `backend/demo_counters.json` и связанный file-I/O код
- [ ] Обновить `CLAUDE.md` разделами Redis
- [ ] Отметить `redis_integration` как done в `project_status.md`
