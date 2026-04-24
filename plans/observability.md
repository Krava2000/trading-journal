# План внедрения наблюдаемости (Sentry + /health + структурированные JSON-логи)

Внедрение минимального, но достаточного слоя наблюдаемости для DnevnikTrade
(FastAPI + Next.js 16 на одном Windows VPS). Цель — получать уведомления о
боевых ошибках в течение 1–2 минут, иметь машиночитаемые логи, и внешний
пинг с алертом на почту, если сервис упал.

## 1. Цели и не-цели

**Цели (v1).**
- Централизованный сбор необработанных исключений на бэкенде и фронтенде
  через Sentry (free-тариф, 5k событий в месяц достаточно при текущем
  трафике).
- Endpoint `/health` для внешнего мониторинга (UptimeRobot, 1 запрос в 5 мин)
  и `/health/detailed` для админа (состояние фоновых потоков, возраст
  бэкапа, активные WebSocket-соединения).
- JSON-формат логов с контекстом пользователя и `request_id`, пригодный
  для последующей заливки в ELK/Loki/Grafana Cloud, если понадобится.
- Безопасная редакция секретов (API-ключи, JWT, пароли) — ни один токен не
  должен уехать в Sentry или в файл лога.

**Не-цели (v1).**
- Метрики Prometheus + Grafana (отдельный слой, планируется позже).
- Трейсинг OpenTelemetry (избыточно для одного uvicorn worker-а).
- APM для Next.js SSR (Sentry performance даёт достаточно данных).
- Автоматическая ротация через journald/Docker — у нас Windows-служба в
  desktop-сессии, `RotatingFileHandler` уже на месте и остаётся.

## 2. Предусловия

1. Зарегистрировать проект в Sentry (`sentry.io`, бесплатный developer plan):
   - один проект `dnevnik-backend` (платформа Python/FastAPI),
   - второй `dnevnik-frontend` (платформа Next.js).
2. Получить два DSN — приватные URL-ы формата
   `https://<key>@o<org>.ingest.sentry.io/<project>`.
3. На фронтенде нужен Sentry auth token для загрузки source maps при
   `next build` (Settings → Auth Tokens, scope `project:releases`).
4. UptimeRobot — бесплатный аккаунт, подтверждённая почта
   `info@dnevnik.trade` (Cloudflare Email Routing уже настроен — см.
   `reference_custom_email.md`).
5. Никаких изменений DNS/домена не требуется — `/health` выставляется по
   тому же адресу `https://dnevnik.trade/health`.

## 3. Изменения в конфигурации

### 3.1 `backend/config.py`

Добавить блок:
```python
# Observability
SENTRY_DSN: str = ""                 # пустая строка = Sentry выключен
SENTRY_ENVIRONMENT: str = "dev"      # "dev" | "staging" | "prod" | "test"
SENTRY_TRACES_SAMPLE_RATE: float = 0.1   # 10% запросов — хватает при низком трафике
SENTRY_PROFILES_SAMPLE_RATE: float = 0.0 # профилирование выключено по умолчанию
SENTRY_RELEASE: str = ""             # git sha, подставляется в CI
LOG_FORMAT: str = "plain"            # "plain" | "json"
LOG_LEVEL: str = "INFO"
```

### 3.2 `backend/.env.example`

```env
# Observability
SENTRY_DSN=
SENTRY_ENVIRONMENT=dev
SENTRY_TRACES_SAMPLE_RATE=0.1
SENTRY_PROFILES_SAMPLE_RATE=0.0
SENTRY_RELEASE=
LOG_FORMAT=plain
LOG_LEVEL=INFO
```

На проде (`C:\app\backend\.env` на Vultr) выставить:
```env
SENTRY_DSN=https://xxx@oYYY.ingest.sentry.io/ZZZ
SENTRY_ENVIRONMENT=prod
LOG_FORMAT=json
```

### 3.3 `frontend/.env.local` и `frontend/.env.production`

```env
NEXT_PUBLIC_SENTRY_DSN=
NEXT_PUBLIC_SENTRY_ENVIRONMENT=dev
SENTRY_AUTH_TOKEN=                   # только билд-тайм, не `NEXT_PUBLIC_`
SENTRY_ORG=dnevnik
SENTRY_PROJECT=dnevnik-frontend
```

`SENTRY_AUTH_TOKEN` пишется только в `.env.production` и в секреты GitHub
Actions — никогда не коммитится.

### 3.4 `backend/requirements.txt` — новые пакеты

```
sentry-sdk[fastapi]>=2.18.0
python-json-logger>=2.0.7
```

Обоснование выбора `python-json-logger` вместо ручного `logging.Formatter`:
пакет маленький (один файл), стабильный, умеет корректно сериализовать
исключения и `extra=`, поддерживает нестандартные поля через
`rename_fields`. Свой форматтер означает ручной обход `LogRecord.__dict__`,
экранирование и поддержку `exc_info` — это +60 строк и источник багов.

### 3.5 `frontend/package.json` — новые зависимости

```
"@sentry/nextjs": "^8.45.0"
```

## 4. Бэкенд: инициализация Sentry

### 4.1 Новый файл `backend/observability.py`

Вся инициализация Sentry собрана здесь, чтобы `main.py` не разбух.

```python
"""Sentry init + request-id/user-id contextvars + PII scrubbing."""
from __future__ import annotations

import logging
import os
from contextvars import ContextVar
from typing import Any, Optional

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

from .config import settings

logger = logging.getLogger(__name__)

# ── контекстные переменные, доступны во всех логгерах и sentry scope ──────
request_id_ctx: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
user_id_ctx: ContextVar[Optional[int]] = ContextVar("user_id", default=None)
component_ctx: ContextVar[Optional[str]] = ContextVar("component", default=None)

# ── список путей, тела которых полностью вырезаются из Sentry ─────────────
_SCRUB_REQUEST_BODY_PATHS = {
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/reset-password",
    "/api/auth/forgot-password",
    "/api/auth/change-password",
    "/api/billing/webhook",
    "/api/accounts",                        # POST сюда содержит API-ключи бирж
    "/api/accounts/ctrader/link",
    "/api/accounts/ctrader/callback",
}

# ── заголовки, которые редактируются во всех событиях ─────────────────────
_SCRUB_HEADERS = {
    "authorization",
    "cookie",
    "set-cookie",
    "stripe-signature",
    "x-api-key",
}

# ── ключи в данных, которые всегда маскируются ────────────────────────────
_SCRUB_KEYS = {
    "password", "new_password", "old_password",
    "hashed_password",
    "mt5_password",
    "bybit_api_key", "bybit_api_secret",
    "binance_api_key", "binance_api_secret",
    "ctrader_access_token", "ctrader_refresh_token",
    "access_token", "refresh_token",
    "secret", "client_secret",
    "api_key", "apikey",
    "token",                        # покрывает любые *_token поля
}


def _scrub(obj: Any) -> Any:
    """Рекурсивная маскировка значений по имени ключа."""
    if isinstance(obj, dict):
        return {
            k: ("[Filtered]" if any(s in k.lower() for s in _SCRUB_KEYS) else _scrub(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


def _before_send(event: dict, hint: dict) -> Optional[dict]:
    # 1. Путь запроса — если это чувствительный эндпоинт, режем тело целиком.
    req = event.get("request") or {}
    url = req.get("url", "")
    path = url.split("?", 1)[0].rsplit("/", 1)
    # совпадение по суффиксу — простой и надёжный способ
    if any(url.endswith(p) or p in url for p in _SCRUB_REQUEST_BODY_PATHS):
        if "data" in req:
            req["data"] = "[Filtered]"

    # 2. Заголовки.
    headers = req.get("headers") or {}
    for h in list(headers.keys()):
        if h.lower() in _SCRUB_HEADERS:
            headers[h] = "[Filtered]"

    # 3. Рекурсивная чистка data/extra/tags.
    if isinstance(req.get("data"), (dict, list)):
        req["data"] = _scrub(req["data"])
    if "extra" in event:
        event["extra"] = _scrub(event["extra"])

    # 4. Игнорируем ожидаемые 401 — это просто «нет куки», не ошибка.
    exc_info = hint.get("exc_info")
    if exc_info:
        from fastapi import HTTPException
        exc = exc_info[1]
        if isinstance(exc, HTTPException) and exc.status_code in (401, 403, 404):
            return None

    return event


def init_sentry() -> None:
    if not settings.SENTRY_DSN:
        logger.info("Sentry DSN пуст — трекер отключён")
        return
    if settings.SENTRY_ENVIRONMENT == "test" or os.getenv("PYTEST_CURRENT_TEST"):
        logger.info("Sentry пропущен — режим test")
        return

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.SENTRY_ENVIRONMENT,
        release=settings.SENTRY_RELEASE or None,
        integrations=[
            FastApiIntegration(transaction_style="endpoint"),
            SqlalchemyIntegration(),
            LoggingIntegration(
                level=logging.INFO,         # breadcrumbs: все INFO+
                event_level=logging.ERROR,  # события: только ERROR+
            ),
        ],
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        profiles_sample_rate=settings.SENTRY_PROFILES_SAMPLE_RATE,
        send_default_pii=False,             # мы явно добавим user.id в scope
        before_send=_before_send,
        attach_stacktrace=True,
        max_breadcrumbs=50,
    )
    logger.info("Sentry инициализирован, env=%s", settings.SENTRY_ENVIRONMENT)


def set_sentry_user(user_id: int, username: Optional[str] = None) -> None:
    """Вызывается из get_current_user после успешной аутентификации."""
    sentry_sdk.set_user({"id": str(user_id), "username": username})
    user_id_ctx.set(user_id)


def set_sentry_component(component: str) -> None:
    """Тег для фоновых потоков: mt5_sync, bybit_sync, binance_sync, ctrader_sync,
    db_backup, stripe_webhook."""
    sentry_sdk.set_tag("component", component)
    component_ctx.set(component)
```

### 4.2 Где вызывается `init_sentry()` в `main.py`

**Крайне важно.** `sentry_sdk.init` обязан выполниться **до** создания
`FastAPI(...)` и регистрации middleware — только тогда `FastApiIntegration`
подхватывает стек и оборачивает обработчики. В текущем `main.py`
(см. строки 14–15 в `f:\app\backend\main.py`):

```python
from .logging_config import setup_logging
from .routers import auth, accounts, ...
setup_logging()
```

После строки 15 (`setup_logging()`) добавить одну строку:

```python
from .observability import init_sentry
init_sentry()
```

Поскольку миграции выполняются между `setup_logging()` и
`app = FastAPI(...)` (строки 41–386), это нормально — Sentry в момент
миграций уже активен и зафиксирует миграционную аварию, если она случится.

### 4.3 Контекст пользователя через `get_current_user`

В `backend/auth.py`, в конце функции `get_current_user` (после строки 110,
перед `return user`):

```python
from .observability import set_sentry_user
set_sentry_user(user.id, user.username)
```

Это даёт Sentry поля `user.id` и `user.username` в каждом событии,
возникшем после аутентификации, и одновременно заполняет contextvar
для JSON-логов.

### 4.4 Теги для sync-потоков и обёртка главного цикла

Каждый фоновой поток (`mt5_sync`, `bybit_sync`, `binance_sync`,
`ctrader_sync`, `db_backup`) должен:
1. Установить тег `component` в самом начале цикла.
2. Обернуть тело одного прохода в `try/except` с `sentry_sdk.capture_exception`
   и re-raise, чтобы цикл продолжал работать, но Sentry увидел корневую
   ошибку.

Шаблон для `mt5_sync.py::_run_cycle` (и аналогично в остальных):

```python
from .observability import set_sentry_component
import sentry_sdk

def _run_cycle():
    set_sentry_component("mt5_sync")
    while not _stop_event.is_set():
        try:
            _sync_all_accounts()
        except Exception as exc:
            logger.exception("mt5_sync cycle failed")
            sentry_sdk.capture_exception(exc)
            # не падаем — даём потоку пережить сбой и попробовать через 30 с
        _stop_event.wait(CYCLE_INTERVAL)
```

Без этой обёртки Python-поток, получивший необработанное исключение,
умирает молча, и Sentry видит только то, что главный цикл перестал
логировать — это хуже чем явный capture.

### 4.5 Значения sample rate — обоснование

| Параметр | Значение | Почему |
|---|---|---|
| `traces_sample_rate` | 0.1 | 10% трасс. При среднем 5–20 req/s (сейчас на проде хорошо если 1 req/s) даёт ~10k транзакций в месяц, укладывается в бесплатный план. |
| `profiles_sample_rate` | 0.0 | Профайлер платный на Sentry и не нужен при одном воркере. Оставляем нулём — его можно поднять точечно через `sentry_sdk.profiler.start_profiler()` при диагностике. |
| `max_breadcrumbs` | 50 | По умолчанию 100; уменьшаем, чтобы события были компактнее и не утекали большие request/response пары. |

## 5. Бэкенд: структурированные JSON-логи

### 5.1 Переписать `backend/logging_config.py`

```python
"""Centralized logging: JSON в проде, plain в dev, RotatingFileHandler
(10 МБ × 5 файлов)."""
import logging
import logging.handlers
from pathlib import Path

from pythonjsonlogger import jsonlogger

from .config import settings
from .observability import request_id_ctx, user_id_ctx, component_ctx

LOGS_DIR = Path(__file__).parent / "logs"


class ContextFilter(logging.Filter):
    """Подмешиваем request_id / user_id / component в каждую запись."""
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get() or "-"
        record.user_id = user_id_ctx.get() or "-"
        record.component = component_ctx.get() or record.name
        return True


def _json_formatter() -> logging.Formatter:
    return jsonlogger.JsonFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s "
            "%(request_id)s %(user_id)s %(component)s",
        rename_fields={"asctime": "ts", "levelname": "level", "name": "logger",
                       "message": "msg"},
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )


def _plain_formatter() -> logging.Formatter:
    return logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | "
        "req=%(request_id)s user=%(user_id)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def setup_logging() -> None:
    LOGS_DIR.mkdir(exist_ok=True)
    fmt = _json_formatter() if settings.LOG_FORMAT == "json" else _plain_formatter()

    file_handler = logging.handlers.RotatingFileHandler(
        LOGS_DIR / "app.log",
        maxBytes=10 * 1024 * 1024,     # 10 МБ
        backupCount=5,                  # итого 50 МБ
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    file_handler.addFilter(ContextFilter())

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)
    console_handler.addFilter(ContextFilter())

    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    # убираем возможные дубли от предыдущего setup_logging()
    root.handlers.clear()
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
```

Почему `RotatingFileHandler` на Windows VPS, а не сторонний сборщик:
боевой бэкенд запускается как Windows-служба в desktop-сессии (см.
`reference_server_python.md`), journald и Docker-логов у нас нет. Переход
на централизованное хранилище (Grafana Loki, Sentry spans) — отдельная
задача. Компромисс: 50 МБ на диске, ручной просмотр через RDP/tail-эквивалент
в PowerShell, но зато ноль зависимости от внешних сервисов для ретроспективы.

### 5.2 HTTP middleware для `request_id` и access-лога

Новый файл `backend/middleware/request_logging.py`:

```python
import time
import uuid
import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from ..observability import request_id_ctx, user_id_ctx

logger = logging.getLogger("http")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        token_req = request_id_ctx.set(rid)
        token_user = user_id_ctx.set(None)     # сбрасываем перед обработкой

        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["x-request-id"] = rid
            return response
        finally:
            dur_ms = int((time.perf_counter() - start) * 1000)
            logger.info(
                "http",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "duration_ms": dur_ms,
                },
            )
            request_id_ctx.reset(token_req)
            user_id_ctx.reset(token_user)
```

Подключить в `main.py` сразу после `SlidingSessionMiddleware`:
```python
from .middleware.request_logging import RequestLoggingMiddleware
app.add_middleware(RequestLoggingMiddleware)
```

Middleware в Starlette исполняются в обратном порядке добавления, поэтому
`RequestLoggingMiddleware` должен быть добавлен **последним**, чтобы
обернуть всё остальное и получить финальный статус.

### 5.3 Обновить существующие логгеры в sync-потоках

`logger.info("sync done", extra={"component": "mt5_sync", "new": n})` —
благодаря `ContextFilter` и JSON-форматтеру это уедет строкой вида:
```json
{"ts":"2026-04-24T10:00:00+0000","level":"INFO","logger":"mt5_sync",
 "msg":"sync done","request_id":"-","user_id":"-","component":"mt5_sync","new":3}
```

## 6. Endpoint `/health` и `/health/detailed`

### 6.1 Новый файл `backend/routers/health.py`

```python
"""Health endpoints. /health — публичный, /health/detailed — админ."""
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..config import settings
from ..database import get_db
from .. import mt5_sync, bybit_sync, binance_sync, ctrader_sync
from ..ws_manager import manager

router = APIRouter(tags=["health"])

_STARTED_AT = time.time()


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """Публичный: БД up/down + uptime. Без авторизации, без PII."""
    db_status = "up"
    try:
        db.execute(text("SELECT 1")).scalar()
    except Exception:
        db_status = "down"
    return {
        "ok": db_status == "up",
        "db": db_status,
        "uptime_s": int(time.time() - _STARTED_AT),
    }


@router.get("/health/detailed")
def health_detailed(_: object = Depends(require_admin), db: Session = Depends(get_db)):
    """Админ-only: состояние sync-потоков, возраст бэкапа, WS-соединения."""
    backup_dir = Path(settings.BACKUP_DIR) if settings.BACKUP_DIR else None
    backup_info = _latest_backup_info(backup_dir) if backup_dir else None

    return {
        "ok": True,
        "sync": {
            "mt5":     mt5_sync.get_status(),
            "bybit":   bybit_sync.get_status(),
            "binance": _binance_status(),       # см. 6.2
            "ctrader": ctrader_sync.get_status(),
        },
        "backup": backup_info,
        "ws_connections": manager.active_count(),  # см. 6.3
        "redis": {"status": "not_configured"},     # placeholder; см. 6.4
        "env": settings.SENTRY_ENVIRONMENT,
    }


def _latest_backup_info(backup_dir: Path) -> dict:
    if not backup_dir.exists():
        return {"latest": None, "age_hours": None, "count": 0}
    files = sorted(backup_dir.glob("*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return {"latest": None, "age_hours": None, "count": 0}
    latest = files[0]
    age_s = time.time() - latest.stat().st_mtime
    return {
        "latest": latest.name,
        "age_hours": round(age_s / 3600, 1),
        "count": len(files),
        "size_mb": round(latest.stat().st_size / 1024 / 1024, 1),
    }


def _binance_status() -> dict:
    """У binance_sync.py нет get_status() — см. раздел 6.2 ниже."""
    try:
        return binance_sync.get_status()
    except AttributeError:
        return {"state": "unknown", "note": "get_status() not implemented"}
```

Подключить в `main.py`:
```python
from .routers import health
app.include_router(health.router)   # без /api — для UptimeRobot-а короткий путь
```

### 6.2 Семантика поля `sync` после перевода синков на on-demand

⚠ После применения [plans/on_demand_sync.md](on_demand_sync.md) брокерские
синки больше не крутятся в фоне. Поле `sync.*` в `/health/detailed` перестаёт
быть heartbeat'ом демона и становится «идёт ли сейчас ручной синк,
запущенный юзером». Стационарное состояние — `state: "idle"` у всех четырёх
движков; это не признак поломки. Мониторинг **не должен** алертить на `idle`.

На что имеет смысл смотреть:
- `state: "syncing"` дольше 10 минут — похоже, синк завис.
- `error` не пустой — последний ручной синк упал.
- `accounts_done < accounts_total` после `state: "idle"` — синк прервался.

«Когда юзер последний раз синхронизировал аккаунт» — это уже не про
`/health/detailed`, это про колонку `Account.last_synced_at` (см. §3.5 плана
on_demand_sync). Добавится отдельно, после Alembic.

### 6.3 Проверка: что возвращают `get_status()` у sync-потоков

Проверено чтением исходников:

| Модуль | `get_status()` | Поля |
|---|---|---|
| `mt5_sync.py` | есть (стр. 60) | `state`, `current_account`, `accounts_done`, `accounts_total`, `error`, `account_errors` |
| `bybit_sync.py` | есть (стр. 48) | `state`, `current_account`, `accounts_done`, `accounts_total`, `error` |
| `ctrader_sync.py` | есть (стр. 62) | `state`, `current_account`, `accounts_done`, `accounts_total`, `error` |
| `binance_sync.py` | **нет** | — |

**Нужно добавить** в `backend/binance_sync.py` по образцу соседей:
```python
_status_lock = threading.Lock()
sync_status: dict = {
    "state": "idle", "current_account": None,
    "accounts_done": 0, "accounts_total": 0, "error": None,
}

def _update_status(**kwargs):
    with _status_lock:
        sync_status.update(kwargs)

def get_status() -> dict:
    with _status_lock:
        return dict(sync_status)
```
И расставить вызовы `_update_status(state="syncing", ...)` по аналогии с
`bybit_sync.py::_run_cycle`. Это минимальное расширение, и без него
`/health/detailed` либо падает, либо отдаёт `"not_implemented"` — оба
варианта плохи.

### 6.4 `ws_manager.active_count()`

В `backend/ws_manager.py` добавить метод:
```python
def active_count(self) -> int:
    """Сумма активных сокетов по всем user_id. Блокировку не берём —
    допускаем небольшой race для не-критичной метрики."""
    return sum(len(v) for v in self._connections.values())
```

### 6.5 Redis placeholder

В проекте ещё нет Redis. Поле `redis` в `/health/detailed` возвращает
`{"status": "not_configured"}`. Когда появится Redis (см. будущий
`plans/redis_integration.md`), заменить на реальный `PING` с таймаутом 500 мс.
До тех пор не ломаемся и явно сигнализируем «ещё не готов».

### 6.6 Соображения безопасности для `/health`

- `/health` отдаёт только `ok`, `db` up/down и uptime в секундах — этого
  достаточно UptimeRobot-у и недостаточно злоумышленнику.
- Версия приложения **не** включается в публичный ответ (иначе CVE-скан
  по версии FastAPI).
- `/health/detailed` защищён `require_admin` — отвалится 401/403 без
  админской сессии.
- Оба endpoint-а **вне** префикса `/api`, чтобы UptimeRobot мог бить по
  корню `https://dnevnik.trade/health` без Next.js rewrites.

## 7. Фронтенд: Sentry в Next.js

### 7.1 Установка

```bash
cd frontend
npx @sentry/wizard@latest -i nextjs
# либо вручную: npm i @sentry/nextjs
```

Wizard создаёт:
- `sentry.client.config.ts`
- `sentry.server.config.ts`
- `sentry.edge.config.ts`
- `instrumentation.ts` (Next.js 16 App Router entrypoint)
- обновляет `next.config.ts` — оборачивает в `withSentryConfig`.

### 7.2 `sentry.client.config.ts` — ключевые опции

```ts
import * as Sentry from "@sentry/nextjs";

Sentry.init({
  dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
  environment: process.env.NEXT_PUBLIC_SENTRY_ENVIRONMENT,
  enabled: !!process.env.NEXT_PUBLIC_SENTRY_DSN,
  tracesSampleRate: 0.1,
  replaysSessionSampleRate: 0,      // Replays выключены — стоят денег
  replaysOnErrorSampleRate: 0,
  ignoreErrors: [
    // Редиректы на /login при 401 мы делаем руками в api.ts, это не ошибка
    "Request failed with status code 401",
    // Отменённые NextRouter-переходы
    "Cancel rendering route",
    "NEXT_REDIRECT",
    "NEXT_NOT_FOUND",
    // Фрагменты ошибок расширений браузера
    "ResizeObserver loop",
    "Non-Error promise rejection captured",
  ],
  beforeSend(event) {
    // Удаляем cookie-заголовки если вдруг попали
    if (event.request?.headers) {
      delete (event.request.headers as Record<string, string>).cookie;
      delete (event.request.headers as Record<string, string>).authorization;
    }
    return event;
  },
});
```

### 7.3 `sentry.server.config.ts` и `sentry.edge.config.ts`

Аналогично, но без `replays*`. Для SSR важно `dsn` тот же, `environment`
читается из того же env-а. Next.js билд должен видеть `SENTRY_AUTH_TOKEN`,
`SENTRY_ORG`, `SENTRY_PROJECT` — иначе source maps не загрузятся и стектрейс
останется минифицированным.

### 7.4 Связывание frontend ↔ backend через `X-Request-ID`

В `frontend/lib/api.ts` добавить генерацию `X-Request-ID` для исходящих
запросов (чтобы одну и ту же операцию было видно на обоих концах):

```ts
import { v4 as uuid } from "uuid";  // либо crypto.randomUUID() — доступно в modern браузерах

api.interceptors.request.use((config) => {
  config.headers = config.headers ?? {};
  (config.headers as Record<string, string>)["X-Request-ID"] =
    crypto.randomUUID().replace(/-/g, "").slice(0, 16);
  return config;
});
```

Бэкенд уже читает `x-request-id` в `RequestLoggingMiddleware` (раздел 5.2).
В Sentry-фронт `X-Request-ID` попадёт автоматически как часть `request`
контекста.

### 7.5 Layout — ничего менять не нужно

`frontend/app/layout.tsx` не требует правок: `@sentry/nextjs` прописывается
через `instrumentation.ts` и `next.config.ts`, без импортов в layout-е.
Sentry-скрипт инжектится в `<head>` автоматически.

### 7.6 Source maps

`next.config.ts` с `withSentryConfig`:
```ts
export default withSentryConfig(nextConfig, {
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  authToken: process.env.SENTRY_AUTH_TOKEN,
  silent: true,
  widenClientFileUpload: true,
  disableLogger: true,             // убирает Sentry-console-логи из билда
});
```

В CI-пайплайне (GitHub Actions) выставляется `SENTRY_AUTH_TOKEN` секретом,
билд `next build` автоматом пушит source maps и удаляет их с клиента
(стандартный флаг wizard-а).

## 8. Внешний мониторинг — UptimeRobot

### 8.1 Настройка

1. Зайти на `uptimerobot.com`, создать аккаунт (почта `info@dnevnik.trade`).
2. Подтвердить почту (Cloudflare Email Routing → Gmail, см.
   `reference_custom_email.md`).
3. Add New Monitor:
   - Type: **HTTPS**
   - URL: `https://dnevnik.trade/health`
   - Monitoring Interval: **5 minutes** (лимит free-тарифа)
   - Monitor Timeout: 30 s
   - HTTP Method: GET
   - Keyword Monitoring (optional): искать `"ok":true` в теле — отлавливает
     случай, когда сервис отвечает 200, но `db` упал.
4. Alert Contacts: email `info@dnevnik.trade`, можно добавить Telegram-бота
   позже.
5. Включить Public Status Page для `status.dnevnik.trade` (опционально,
   поддомен настраивается в Cloudflare как CNAME на `stats.uptimerobot.com`).

### 8.2 Альтернатива — Cloudflare Health Checks

Доступна только на **Pro-тарифе Cloudflare** ($20/мес), не на free. Если
перейдём на Pro ради других фич (WAF, image resizing), стоит включить —
health checks имеют интервал 1 минута и гранулярный geo-пинг. Пока
UptimeRobot бесплатно и достаточно.

## 9. Секреты — исчерпывающий чеклист

Никогда не должны попасть в Sentry, в лог-файлы или в ответ `/health`:

| Источник | Поле | Меры |
|---|---|---|
| `users` | `hashed_password`, `stripe_customer_id` | никогда не логируем, не попадает в `TradeOut`-подобные схемы |
| `accounts` | `mt5_password` | Fernet-шифрованно в БД, `_SCRUB_KEYS` |
| `accounts` | `bybit_api_key`, `bybit_api_secret` | то же |
| `accounts` | `binance_api_key`, `binance_api_secret` | то же |
| `accounts` | `ctrader_access_token`, `ctrader_refresh_token` | то же |
| cookies | `access_token` (JWT) | `_SCRUB_HEADERS` режет `cookie` и `set-cookie` |
| headers | `authorization`, `stripe-signature`, `x-api-key` | `_SCRUB_HEADERS` |
| request body | `/auth/login`, `/auth/register`, `/auth/reset-password`, `/auth/change-password`, `/auth/forgot-password`, `/billing/webhook`, `/accounts`, `/accounts/ctrader/link`, `/accounts/ctrader/callback` | `_SCRUB_REQUEST_BODY_PATHS` обнуляет `data` |
| error messages | Stripe error с `invoice_id` | нет PII, оставляем; но `customer_email` из Stripe webhook — режется |

**Проверка на code review:** любой новый endpoint, принимающий токен или
пароль, обязан попасть в `_SCRUB_REQUEST_BODY_PATHS`.

## 10. Поведение в dev и в тестах

- При `SENTRY_DSN=""` `init_sentry()` печатает одну строку и выходит — в
  dev никто не страдает от спама.
- При `SENTRY_ENVIRONMENT=test` или при обнаружении `PYTEST_CURRENT_TEST`
  в окружении инициализация пропускается — pytest никогда не кидает
  события в прод Sentry, даже если DSN случайно засетили.
- `LOG_FORMAT=plain` (default) — в dev человекочитаемо; на проде
  `LOG_FORMAT=json`.
- Юнит-тест `backend/tests/test_observability.py` проверяет:
  - `_scrub({"password": "x"}) == {"password": "[Filtered]"}`;
  - `_before_send` режет тело `/api/auth/login`;
  - `_before_send` возвращает `None` для 401 `HTTPException`;
  - `init_sentry()` при пустом DSN ничего не ломает.

## 11. План отката (rollback) по подсистемам

| Что ломается | Симптом | Откат |
|---|---|---|
| Sentry шлёт 100% событий, лимит исчерпан | письмо от Sentry «quota exceeded» | в `.env` выставить `SENTRY_DSN=""`, перезапустить backend; разобраться с `traces_sample_rate` |
| `before_send` режет нужную диагностику | события в Sentry пустые | временно закомментировать вызов `_scrub` в `_before_send`, проверить в staging |
| `python-json-logger` ломает форматирование | лог-файлы с битыми JSON-строками | `LOG_FORMAT=plain` в `.env`, рестарт — переход на старый текстовый формат без потери данных |
| `RequestLoggingMiddleware` добавляет латентность | p50 запроса +10 мс и более | временно убрать `app.add_middleware(RequestLoggingMiddleware)` из `main.py`; `RotatingFileHandler` на сетевом диске может тормозить — переехать на локальный |
| `/health/detailed` утекает данные | CVE-отчёт / жалоба | endpoint уже защищён `require_admin`; если нужна совсем жёсткая изоляция — вынести в отдельный router за `/api/admin/health` |
| Sentry wizard сломал `next build` | билд падает на Sentry plugin | убрать `withSentryConfig` из `next.config.ts`, выставить `NEXT_PUBLIC_SENTRY_DSN=""` — Sentry выключится без необходимости откатывать код |

Каждый откат — одна переменная окружения или одна закомментированная
строка, коммиты не нужны.

## 12. Проверочные команды

После деплоя выполнить в таком порядке:

```bash
# 1. публичный health
curl -i https://dnevnik.trade/health
# ожидаем: HTTP 200, {"ok":true,"db":"up","uptime_s":N}

# 2. что X-Request-ID возвращается
curl -i https://dnevnik.trade/health | findstr /I "x-request-id"
# ожидаем заголовок X-Request-ID: <hex16>

# 3. детальный health без авторизации
curl -i https://dnevnik.trade/health/detailed
# ожидаем: 401

# 4. с админ-куки
curl -i -H "Cookie: access_token=<admin jwt>" https://dnevnik.trade/health/detailed
# ожидаем: 200 + JSON со всеми полями

# 5. лог-файл — строка в JSON
type C:\app\backend\logs\app.log | findstr "health"
# ожидаем: каждая строка — валидный JSON с ts, level, request_id

# 6. тест события в Sentry из dev-only endpoint
# см. раздел 13.3
```

## 13. Стратегия тестирования

### 13.1 Pytest (CI)

В `backend/conftest.py` добавить фикстуру:
```python
import os, pytest
@pytest.fixture(autouse=True)
def _no_sentry(monkeypatch):
    monkeypatch.setenv("SENTRY_ENVIRONMENT", "test")
    monkeypatch.setenv("SENTRY_DSN", "")
```
`init_sentry()` видит `SENTRY_ENVIRONMENT=test` и не-делает ничего.
Все существующие тесты не тронуты.

Новый `backend/tests/test_health.py`:
- `test_health_public_no_auth` — GET `/health` без куки → 200 + `ok:true`.
- `test_health_detailed_requires_admin` — без куки → 401; с user-куки → 403;
  с admin-куки → 200.
- `test_health_db_down` — замокать `db.execute` так, чтобы рейзило — ждём
  `{"ok":false, "db":"down"}`.

Новый `backend/tests/test_observability.py`:
- `test_scrub_nested` — `_scrub({"a":{"mt5_password":"x"}})` → `[Filtered]`.
- `test_before_send_strips_login_body` — имитируем `event` с
  `request.url="/api/auth/login"` и `data={"password":"p"}` → `data == "[Filtered]"`.
- `test_before_send_drops_401` — `HTTPException(401)` → `None`.
- `test_request_id_middleware_sets_header` — через `TestClient`, проверить
  `response.headers["x-request-id"]`.

### 13.2 Локальный smoke Sentry

В dev временно добавить endpoint (потом удалить):
```python
@app.get("/api/_debug/sentry-test")
def _sentry_test():
    import sentry_sdk
    sentry_sdk.capture_message("manual test from dev", level="error")
    raise RuntimeError("intentional for Sentry")
```
Вызвать из браузера с dev-DSN (в отдельном Sentry-проекте `dnevnik-dev`),
убедиться что событие пришло, потом удалить коммитом.

### 13.3 Тест фронта

- Временно в любой компонент добавить `throw new Error("sentry test")`,
  открыть страницу, убедиться что ошибка попала в Sentry с читабельным
  стектрейсом (проверка source maps).
- Убрать.

## 14. Оценка трудозатрат

| Этап | Время (ч) |
|---|---|
| Регистрация Sentry, получение DSN, обновление `.env.example` | 0.5 |
| `backend/observability.py` + правки `main.py` + тег в sync-потоках | 2.0 |
| `get_current_user` → `set_sentry_user` | 0.25 |
| Переписать `backend/logging_config.py` на JSON + `ContextFilter` | 1.5 |
| `RequestLoggingMiddleware` + подключение | 1.0 |
| `backend/routers/health.py` + `require_admin` + active_count | 1.5 |
| Добавить `get_status()` в `binance_sync.py` | 1.0 |
| Фронт: `@sentry/nextjs` wizard, edit конфигов, X-Request-ID | 1.5 |
| Юнит-тесты (`test_health.py`, `test_observability.py`) | 2.0 |
| Локальный smoke (Sentry backend + frontend + health + JSON log) | 1.0 |
| UptimeRobot setup + keyword monitor | 0.5 |
| Деплой на прод, проверочные curl-ы, первое настоящее событие | 1.0 |
| Документация (`CLAUDE.md` раздел про observability) | 0.75 |
| **Итого** | **~14 часов (~2 дня чистого времени)** |

## 15. Deliverables (файл-за-файлом)

- `backend/requirements.txt` — `sentry-sdk[fastapi]`, `python-json-logger`.
- `backend/config.py` — блок `Observability`.
- `backend/.env.example` — новые переменные.
- `backend/observability.py` — **новый**: `init_sentry`, `_before_send`,
  contextvars, хелперы `set_sentry_user`/`set_sentry_component`.
- `backend/logging_config.py` — переписан на `ContextFilter` + JSON/plain.
- `backend/middleware/__init__.py` — **новый** (пустой, для пакета).
- `backend/middleware/request_logging.py` — **новый**.
- `backend/main.py` — `init_sentry()` после `setup_logging()`,
  `app.add_middleware(RequestLoggingMiddleware)`,
  `app.include_router(health.router)`.
- `backend/auth.py` — `set_sentry_user(user.id, user.username)` в
  `get_current_user`.
- `backend/mt5_sync.py`, `bybit_sync.py`, `binance_sync.py`,
  `ctrader_sync.py` — `set_sentry_component(...)` + `try/capture_exception`
  в главных циклах.
- `backend/binance_sync.py` — добавить `_status_lock`, `sync_status`,
  `_update_status`, `get_status` по образцу `bybit_sync.py`.
- `backend/ws_manager.py` — метод `active_count()`.
- `backend/routers/health.py` — **новый**: `/health`, `/health/detailed`.
- `backend/tests/test_observability.py` — **новый**.
- `backend/tests/test_health.py` — **новый**.
- `backend/conftest.py` — фикстура `_no_sentry` (если файла ещё нет —
  создать; иначе дописать).
- `frontend/package.json` — `@sentry/nextjs`.
- `frontend/sentry.client.config.ts`, `sentry.server.config.ts`,
  `sentry.edge.config.ts` — **новые** (wizard).
- `frontend/instrumentation.ts` — **новый** (wizard).
- `frontend/next.config.ts` — обёртка `withSentryConfig`.
- `frontend/.env.local`, `frontend/.env.production` — DSN, auth-token.
- `frontend/lib/api.ts` — `X-Request-ID` interceptor.
- `CLAUDE.md` — новый раздел «Observability» (кратко: где Sentry, где
  /health, как читать JSON-логи, как UptimeRobot настроен).

## 16. Ready-to-execute checklist

- [ ] Создать два проекта в Sentry (`dnevnik-backend`, `dnevnik-frontend`), получить DSN
- [ ] Создать Sentry auth token со scope `project:releases`, занести в GitHub Secrets
- [ ] Добавить `sentry-sdk[fastapi]` и `python-json-logger` в `requirements.txt`
- [ ] Добавить переменные в `backend/config.py` и `backend/.env.example`
- [ ] Создать `backend/observability.py` с `init_sentry` и `_before_send`
- [ ] Вызвать `init_sentry()` в `main.py` сразу после `setup_logging()`
- [ ] Добавить `set_sentry_user` в `get_current_user` (backend/auth.py)
- [ ] В каждом sync-модуле: `set_sentry_component` + `try/capture_exception` в главном цикле
- [ ] Добавить `get_status()` в `binance_sync.py`
- [ ] Добавить `active_count()` в `ws_manager.py`
- [ ] Переписать `backend/logging_config.py` под JSON/plain + `ContextFilter`
- [ ] Создать `backend/middleware/request_logging.py`, подключить в `main.py`
- [ ] Создать `backend/routers/health.py`, включить в `app.include_router`
- [ ] Написать тесты: `test_observability.py`, `test_health.py`
- [ ] Настроить `conftest.py` так, чтобы Sentry не включался в pytest
- [ ] `npm i @sentry/nextjs` + прогнать wizard
- [ ] Заполнить `frontend/.env.production` (DSN, ORG, PROJECT, AUTH_TOKEN)
- [ ] `frontend/lib/api.ts` — добавить `X-Request-ID` interceptor
- [ ] Локальный smoke: /health → 200, /health/detailed → 403/200, JSON-лог в `backend/logs/app.log`
- [ ] Dev smoke: кинуть исключение из debug-endpoint, убедиться что прилетело в Sentry
- [ ] Dev smoke: кинуть ошибку во фронте, проверить читаемый стектрейс (source maps)
- [ ] Задеплоить на прод, повторить проверочные curl-ы из раздела 12
- [ ] Настроить UptimeRobot monitor на `https://dnevnik.trade/health` + keyword `"ok":true`
- [ ] Обновить `CLAUDE.md` разделом «Observability»
- [ ] Через сутки проверить: событий в Sentry не больше 50, квота не в риске, алерт из UptimeRobot пришёл при искусственном стопе
