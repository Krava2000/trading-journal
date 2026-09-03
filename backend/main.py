import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, InterfaceError
from .database import engine
from . import models
from .config import settings
from .logging_config import setup_logging
from .observability import init_sentry
from .routers import auth, accounts, trades, tags, confluences, ws, trading, journal, rules, admin, subscription, tickets, stripe_billing, mentor, partner, copier
import re

setup_logging()
# Sentry must initialize before FastAPI() so FastApiIntegration can wrap
# request handlers.
init_sentry()

logger = logging.getLogger(__name__)

UPLOADS_DIR = Path(__file__).parent / "uploads"
UPLOADS_DIR.mkdir(exist_ok=True)


def _wait_for_db(eng, attempts: int = 8, base_delay: float = 1.0, max_delay: float = 8.0) -> None:
    """Block until the DB answers a trivial query, retrying with exponential
    backoff. A transient outage at boot (DB container still starting, a brief
    network blip) is retried instead of crashing the process at import. Raises
    the last OperationalError if the DB never becomes reachable."""
    for i in range(attempts):
        try:
            with eng.connect() as c:
                c.execute(text("SELECT 1"))
            return
        except (OperationalError, InterfaceError) as e:
            if i == attempts - 1:
                logger.critical("Database unreachable after %d attempts: %s", attempts, e)
                raise
            delay = min(max_delay, base_delay * (2 ** i))
            logger.warning("Database not ready (attempt %d/%d); retrying in %.1fs", i + 1, attempts, delay)
            time.sleep(delay)


# Wait for the DB at import so a transient boot-time outage retries instead
# of crashing the process (alembic в backend.bat уже отработал к этому моменту).
_wait_for_db(engine)

# Схему управляет Alembic: прод применяет `alembic upgrade head` в backend.bat
# перед стартом uvicorn (см. CLAUDE.md, раздел Database migrations). Флаг ниже —
# для локалки/одноразовых окружений; тесты его не требуют, conftest.py делает
# собственный create_all на своём движке.
if os.getenv("DB_AUTO_CREATE") == "1":
    models.Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from . import mt5_sync, bybit_sync, db_backup, ctrader_sync, subscription_expiry, demo_reseed, partner_promotion, historical_refresh, economic_calendar_refresh, unverified_cleanup
    from .ws_manager import set_main_loop
    loop = asyncio.get_running_loop()
    set_main_loop(loop)
    mt5_sync.set_loop(loop)
    bybit_sync.set_loop(loop)
    ctrader_sync.set_loop(loop)
    db_backup.start_backup_thread()
    ctrader_sync.start_sync_loop()
    subscription_expiry.start_expiry_thread()
    demo_reseed.start_demo_reseed_thread()
    partner_promotion.start_promotion_thread()
    historical_refresh.start_refresh_thread()
    economic_calendar_refresh.start_refresh_thread()
    unverified_cleanup.start_cleanup_thread()
    yield


app = FastAPI(title="DnevnikTrade API", version="1.0.0", lifespan=lifespan)

# ── Global per-user rate-limit backstop ──────────────────────────────────────
# Catch-all so a single authenticated client can't flood ANY endpoint (including
# those without a dedicated limiter); the strict per-endpoint limiters still apply
# on top. Only requests carrying a valid session token are counted — anonymous
# traffic (health checks, login/register, WS upgrades) passes through and stays
# bounded by the auth IP-limiters. Registered BEFORE CORS (below) so CORS wraps the
# 429 and the browser can read it. Decode is JWT-only (no DB hit on the hot path).
# In-memory + per-worker, same as the other limiters (see rate_limit.py).
from starlette.middleware.base import BaseHTTPMiddleware as _RLBaseMiddleware
from starlette.responses import JSONResponse as _RLJSONResponse
from backend.auth import COOKIE_NAME as _RL_COOKIE, decode_session_payload as _rl_decode, DEMO_USERNAMES as _RL_DEMO
from backend.rate_limit import global_user_limiter as _rl_limiter, client_ip as _rl_client_ip


class GlobalRateLimitMiddleware(_RLBaseMiddleware):
    async def dispatch(self, request, call_next):
        token = request.cookies.get(_RL_COOKIE)
        if not token:
            authz = request.headers.get("authorization", "")
            if authz[:7].lower() == "bearer ":
                token = authz[7:].strip()
        payload = _rl_decode(token) if token else None
        if payload:
            sub = payload["sub"]
            # The shared demo identity is keyed per client IP rather than per sub:
            # all public-demo visitors authenticate as the same sub, so a per-user
            # key would let them 429 each other — but exempting demo entirely (the
            # old behavior) made /auth/demo a limit-free anonymous channel. Same
            # rule as rate_limit.rate_limit_key for the per-endpoint limiters.
            key = f"g:demo:{_rl_client_ip(request)}" if sub in _RL_DEMO else f"g:{sub}"
            if _rl_limiter.is_limited(key):
                retry = _rl_limiter.retry_after(key) or 1
                return _RLJSONResponse(
                    {"detail": "Too many requests — slow down."},
                    status_code=429,
                    headers={"Retry-After": str(retry)},
                )
            _rl_limiter.record(key)
        return await call_next(request)


app.add_middleware(GlobalRateLimitMiddleware)


class SecurityHeadersMiddleware(_RLBaseMiddleware):
    """Baseline response hardening for the API origin. The Next frontend sets
    its own headers (next.config.ts) but /api/* and /api/uploads/* are served by
    this process — a browser must never sniff an uploaded file or a JSON body
    into something executable."""
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response


app.add_middleware(SecurityHeadersMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Sliding session: refresh cookie if token past half its lifetime
from starlette.middleware.base import BaseHTTPMiddleware
from backend.auth import COOKIE_NAME, _decode_token, create_access_token
from jose import jwt as _jwt
from datetime import datetime, timezone

def _sliding_refresh_allowed(payload: dict) -> bool:
    """Guard the sliding-session refresh against resurrecting a killed session.

    A password change/reset stamps ``User.password_changed_at`` and get_current_user
    rejects any token issued before it. Without this check the middleware would
    mint a fresh token (iat=now) from the rejected one, which then *passes* that
    check — undoing the invalidation. Re-validate against the DB here, normalizing
    SQLite's naive datetimes before comparing.
    """
    sub = payload.get("sub")
    iat = payload.get("iat")
    if not sub or not iat:
        return False
    # Never re-mint a non-session token (email-verify / password-reset carry a
    # `type` claim) into a clean session cookie — that would bypass the
    # type-claim rejection in get_current_user.
    if payload.get("type"):
        return False
    from .database import SessionLocal
    from .models import User
    from .auth import token_invalidated_by_password_change
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == sub).first()
        # A deactivated or unverified account must not have its session silently extended.
        from .auth import is_verification_satisfied
        if user is None or not user.is_active or not is_verification_satisfied(user):
            return False
        # Same rule get_current_user enforces — shared helper so they never drift.
        return not token_invalidated_by_password_change(user, iat)
    finally:
        db.close()


class SlidingSessionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        token = request.cookies.get(COOKIE_NAME)
        if token:
            try:
                # A handler that already set/cleared the auth cookie (login,
                # logout) is authoritative — re-issuing here would resurrect a
                # just-deleted session (logout) or clobber a freshly minted one.
                if any(c.startswith(f"{COOKIE_NAME}=") for c in response.headers.getlist("set-cookie")):
                    return response
                payload = _jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
                exp = payload.get("exp", 0)
                iat = payload.get("iat", exp - settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
                now = datetime.now(timezone.utc).timestamp()
                half = (exp - iat) / 2
                # Refresh if past half lifetime — but never re-mint a token that a
                # password change has already invalidated. The validity check does
                # a blocking DB query, so run it off the event loop (this
                # middleware wraps EVERY request on the single worker).
                if now > iat + half and await run_in_threadpool(_sliding_refresh_allowed, payload):
                    new_token = create_access_token({"sub": payload["sub"]})
                    response.set_cookie(
                        key=COOKIE_NAME, value=new_token,
                        httponly=True, secure=settings.APP_URL.startswith("https"), samesite="lax",
                        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, path="/",
                    )
            except Exception:
                pass
        return response

app.add_middleware(SlidingSessionMiddleware)

# Global exception handler — log unhandled errors
from fastapi.responses import JSONResponse

# Translate image-processing failures (invalid/corrupt/oversized uploads, incl.
# decompression bombs) into a clean 400 in one place, so upload endpoints don't
# each repeat the same try/except.
from .image_utils import ImageProcessingError

@app.exception_handler(ImageProcessingError)
async def image_processing_error_handler(request: Request, exc: ImageProcessingError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error: {request.method} {request.url.path} — {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})

from fastapi import APIRouter as _APIRouter
api_router = _APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(accounts.router)
api_router.include_router(trades.router)
api_router.include_router(tags.router)
api_router.include_router(confluences.router)
api_router.include_router(trading.router)
api_router.include_router(journal.router)
api_router.include_router(rules.router)
api_router.include_router(admin.router)
api_router.include_router(copier.router)
api_router.include_router(subscription.router)
api_router.include_router(tickets.router)
api_router.include_router(stripe_billing.router)
from .routers import crypto_billing
api_router.include_router(crypto_billing.router)
api_router.include_router(mentor.router)
api_router.include_router(partner.router)
from .routers import ai_analysis, ai_mentor
api_router.include_router(ai_analysis.router)
api_router.include_router(ai_mentor.router)
from .routers import emotions
api_router.include_router(emotions.router)
from .routers import ctrader_oauth as ctrader_oauth_router
api_router.include_router(ctrader_oauth_router.router)
from .routers import simulator
api_router.include_router(simulator.router)
from .routers import economic_calendar
api_router.include_router(economic_calendar.router)
app.include_router(api_router)

# WebSocket and internal routes stay at root (no /api prefix)
app.include_router(ws.router)

# /health endpoints — root-mounted so UptimeRobot can hit
# https://dnevnik.trade/health without rewrites.
from .routers import health as health_router
app.include_router(health_router.router)

# Serve uploaded files through an authenticated, ownership-checked endpoint
# (not StaticFiles). A logged-in user may only read a file belonging to data
# they are allowed to see: their own, an admin's read-only diagnostics, or a
# mentor connected to the owner — the same access set as auth.get_effective_user.
# A high-entropy UUID filename is defense-in-depth, never the access control.
from fastapi.responses import FileResponse
from .auth import get_current_user as _get_user
from .database import get_db as _get_db

# Journal images are named uploads/journal/journal_{user_id}_{uuid}.ext — the
# trailing underscore keeps the prefix unambiguous (journal_1_ ≠ journal_11_).
_JOURNAL_OWNER_RE = re.compile(r"^journal_(\d+)_")


def _can_view_user_data(db, viewer: models.User, owner_id: int) -> bool:
    """Owner, any admin (read-only diagnostics), or a mentor connected to the
    owner — mirrors auth.get_effective_user's access rule."""
    if owner_id == viewer.id or viewer.is_admin:
        return True
    return db.query(models.MentorConnection).filter(
        models.MentorConnection.mentor_user_id == viewer.id,
        models.MentorConnection.student_user_id == owner_id,
    ).first() is not None


def _may_read_upload(db, viewer: models.User, file_path: str) -> bool:
    """Authorize a read of uploads/<file_path>. Unknown/orphan files are denied."""
    rel = file_path.replace("\\", "/")
    if rel.startswith("journal/"):
        name = rel[len("journal/"):]
        if name.startswith("demo_"):
            return True  # shipped demo-seed asset shown on the public /demo page
        m = _JOURNAL_OWNER_RE.match(name)
        if not m:
            return False
        return _can_view_user_data(db, viewer, int(m.group(1)))
    # Trade screenshot: a flat filename tracked as a TradeImage row. Resolve the
    # owner through Account.user_id (authoritative; Trade.user_id is a nullable
    # denormalized copy).
    row = (
        db.query(models.Account.user_id)
        .select_from(models.TradeImage)
        .join(models.Trade, models.Trade.id == models.TradeImage.trade_id)
        .join(models.Account, models.Account.id == models.Trade.account_id)
        .filter(models.TradeImage.file_path == file_path)
        .first()
    )
    if row is None:
        return False
    return _can_view_user_data(db, viewer, row[0])


@app.get("/api/uploads/{file_path:path}")
def serve_upload(
    file_path: str,
    user: models.User = Depends(_get_user),
    db = Depends(_get_db),
):
    # Resolve and confine to UPLOADS_DIR — blocks path traversal that escapes it.
    uploads_root = UPLOADS_DIR.resolve()
    safe_path = (uploads_root / file_path).resolve()
    if not safe_path.is_relative_to(uploads_root):
        raise HTTPException(status_code=400, detail="Invalid path")

    # Authorize on the NORMALIZED relative path that will actually be served, not
    # the raw request string. A `..` segment that stays inside uploads/ (e.g.
    # journal/demo_x/../../1_abc.png) must not be classified differently from the
    # file it resolves to — otherwise the demo_/journal_ rules could be tricked
    # into serving someone else's file. 404 (not 403) on denial so we never
    # confirm the existence of another user's file.
    rel = safe_path.relative_to(uploads_root).as_posix()
    if not _may_read_upload(db, user, rel):
        raise HTTPException(status_code=404, detail="File not found")

    if not safe_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    # Upload filenames are immutable UUIDs, so the bytes at a path never change.
    # Let the browser cache aggressively — repeat views of a journal/trade image
    # then hit zero requests (and zero ownership DB queries) instead of
    # re-fetching through Python's threadpool every render. `private` because the
    # file is per-user authorized and must not land in a shared/CDN cache.
    return FileResponse(
        safe_path,
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )

@app.get("/")
def root():
    return {"message": "DnevnikTrade API is running"}

# ── Exchange rates (cached 24h) ──────────────────────────────────────────────
import time as _time

_rates_cache: dict = {"rates": {"USD": 1, "EUR": 0.92, "GBP": 0.78}, "ts": 0, "last_attempt": 0}

# Don't hammer the upstream when it's down: after a failed/successful attempt,
# wait at least this long before trying again. Without it, every request during
# an upstream outage opens a fresh 5s outbound call (useCurrency feeds every
# dashboard page), stalling them all behind a dead endpoint.
_RATES_RETRY_COOLDOWN = 300  # 5 min

@app.get("/api/exchange-rates")
async def exchange_rates():
    now = _time.time()
    stale = now - _rates_cache["ts"] > 86400  # 24h
    recently_tried = now - _rates_cache["last_attempt"] < _RATES_RETRY_COOLDOWN
    if stale and not recently_tried:
        _rates_cache["last_attempt"] = now
        try:
            import httpx
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get("https://open.er-api.com/v6/latest/USD")
                data = resp.json()
                if data.get("result") == "success":
                    r = data["rates"]
                    _rates_cache["rates"] = {
                        "USD": 1,
                        "EUR": r.get("EUR", 0.92),
                        "GBP": r.get("GBP", 0.78),
                    }
                    _rates_cache["ts"] = now
        except Exception:
            pass  # use cached/fallback rates; cooldown prevents a retry storm
    return _rates_cache["rates"]
