import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, InterfaceError
from .database import engine
from . import models
from .config import settings
from .logging_config import setup_logging
from .observability import init_sentry
from .routers import auth, accounts, trades, tags, confluences, ws, trading, journal, rules, admin, subscription, tickets, stripe_billing, mentor, partner
import re

setup_logging()
# Sentry must initialize before FastAPI() so FastApiIntegration can wrap
# request handlers, and before the migration block so migration crashes
# are captured.
init_sentry()

# ── SQL Identifier Validation ─────────────────────────────────────────────────
# Prevent potential SQL injection in migration DDL statements by validating
# that column/table/index names contain only safe characters.
_SAFE_SQL_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$", re.IGNORECASE)
_SAFE_SQL_COLS = re.compile(r"^[a-z_][a-z0-9_, ]*$", re.IGNORECASE)

def _validate_identifier(name: str) -> str:
    """Validate SQL identifier (table/column/index name)."""
    if not _SAFE_SQL_IDENTIFIER.match(name):
        raise ValueError(f"Invalid SQL identifier: {name}")
    return name

def _validate_col_list(cols: str) -> str:
    """Validate comma-separated column list for index creation."""
    if not _SAFE_SQL_COLS.match(cols):
        raise ValueError(f"Invalid column list: {cols}")
    return cols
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


# Wait for the DB before any DDL so a transient boot-time outage retries
# instead of crashing the import.
_wait_for_db(engine)

# Создаём все таблицы в БД при старте
models.Base.metadata.create_all(bind=engine)

is_postgres = engine.dialect.name == "postgresql"

# PostgreSQL-only: добавляем значение enum если не существует
if is_postgres:
    try:
        # AUTOCOMMIT: ALTER TYPE ... ADD VALUE cannot run inside a transaction block.
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("ALTER TYPE tradestatus ADD VALUE IF NOT EXISTS 'cancelled'"))
            conn.commit()
    except Exception:
        pass

# Добавляем колонки если не существуют
_account_cols = [
    ("current_equity", "FLOAT"),
    ("mt5_login", "INTEGER"),
    ("mt5_password", "VARCHAR"),
    ("mt5_server", "VARCHAR"),
    ("bybit_api_key", "VARCHAR"),
    ("bybit_api_secret", "VARCHAR"),
    ("bybit_testnet", "BOOLEAN DEFAULT FALSE"),
    ("binance_api_key", "VARCHAR"),
    ("binance_api_secret", "VARCHAR"),
    ("binance_testnet", "BOOLEAN DEFAULT FALSE"),
    # cTrader Open API (OAuth) — tokens are Fernet-encrypted before storage.
    ("ctrader_account_id", "BIGINT"),
    ("ctrader_access_token", "VARCHAR"),
    ("ctrader_refresh_token", "VARCHAR"),
    ("ctrader_token_expires_at", "TIMESTAMPTZ"),
    ("ctrader_broker_name", "VARCHAR"),
    ("ctrader_needs_reauth", "BOOLEAN DEFAULT FALSE"),
    ("ctrader_is_live", "BOOLEAN DEFAULT FALSE"),
    ("is_backtest", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("timezone", "VARCHAR NOT NULL DEFAULT 'UTC'"),
]
_trade_cols = [
    ("bybit_order_id", "VARCHAR"),
    ("binance_trade_id", "VARCHAR"),
    ("execution_score", "INTEGER"),
    ("timeframe", "VARCHAR"),
    ("entry_quality", "VARCHAR"),
    ("exit_reason", "VARCHAR"),
    ("market_context", "VARCHAR"),
    ("session", "VARCHAR"),
    ("classification", "VARCHAR"),
    ("status_class", "VARCHAR"),
    ("source", "VARCHAR"),
    ("mfe", "FLOAT"),
    ("currency", "VARCHAR"),
    ("quik_trade_num", "VARCHAR"),
    ("ctrader_deal_id", "VARCHAR"),
    ("ctrader_order_id", "VARCHAR"),
    ("mt4_ticket", "BIGINT"),
    # Denormalized user_id for per-user dedup scope + external_id for
    # manual-mapping imports from unsupported brokers.
    ("user_id", "INTEGER"),
    ("external_id", "VARCHAR"),
    # "Missed" tracking — subtype of cancelled trades.
    ("is_missed", "BOOLEAN DEFAULT FALSE"),
    ("missed_distance", "VARCHAR"),
    ("missed_entry_zone", "VARCHAR"),
    ("missed_outcome", "VARCHAR"),
]

# AUTOCOMMIT so each DDL/backfill statement commits independently — one failure
# (e.g. a UNIQUE index on dirty legacy data) is then caught per-statement and
# never aborts the rest of the batch (the old single-transaction form left the
# connection poisoned on PostgreSQL, silently skipping every later migration).
with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
    for col, col_type in _account_cols:
        try:
            _validate_identifier(col)
            if is_postgres:
                conn.execute(text(f"ALTER TABLE accounts ADD COLUMN IF NOT EXISTS {col} {col_type}"))
            else:
                conn.execute(text(f"ALTER TABLE accounts ADD COLUMN {col} {col_type}"))
        except Exception as e:
            if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
                logger.warning("Migration accounts.%s failed: %s", col, e)
    for col, col_type in _trade_cols:
        try:
            _validate_identifier(col)
            if is_postgres:
                conn.execute(text(f"ALTER TABLE trades ADD COLUMN IF NOT EXISTS {col} {col_type}"))
            else:
                conn.execute(text(f"ALTER TABLE trades ADD COLUMN {col} {col_type}"))
        except Exception as e:
            if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
                logger.warning("Migration trades.%s failed: %s", col, e)
    # SQLite: добавляем уникальный индекс отдельно (не поддерживает UNIQUE в ADD COLUMN)
    if not is_postgres:
        try:
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_trades_bybit_order_id ON trades(bybit_order_id)"))
        except Exception as e:
            if "already exists" not in str(e).lower():
                logger.warning("Index ix_trades_bybit_order_id failed: %s", e)
        try:
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_trades_quik_trade_num ON trades(quik_trade_num)"))
        except Exception as e:
            if "already exists" not in str(e).lower():
                logger.warning("Index ix_trades_quik_trade_num failed: %s", e)
    # Tags: add user_id column + migrate existing tags to first user
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE tags ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)"))
        else:
            conn.execute(text("ALTER TABLE tags ADD COLUMN user_id INTEGER REFERENCES users(id)"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration tags.user_id failed: %s", e)
    # Users: add is_verified column
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_verified BOOLEAN DEFAULT FALSE"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN is_verified BOOLEAN DEFAULT FALSE"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.is_verified failed: %s", e)
    # Users: add is_admin column
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin BOOLEAN DEFAULT FALSE"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN is_admin BOOLEAN DEFAULT FALSE"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.is_admin failed: %s", e)
    # support_tickets.user_read_at
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE support_tickets ADD COLUMN IF NOT EXISTS user_read_at TIMESTAMPTZ"))
        else:
            conn.execute(text("ALTER TABLE support_tickets ADD COLUMN user_read_at TIMESTAMP"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration support_tickets.user_read_at failed: %s", e)
    # subscriptions.manual_override
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS manual_override BOOLEAN DEFAULT FALSE"))
        else:
            conn.execute(text("ALTER TABLE subscriptions ADD COLUMN manual_override BOOLEAN DEFAULT FALSE"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration subscriptions.manual_override failed: %s", e)
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS payment_source VARCHAR"))
        else:
            conn.execute(text("ALTER TABLE subscriptions ADD COLUMN payment_source VARCHAR"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration subscriptions.payment_source failed: %s", e)
    # users.stripe_customer_id
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS stripe_customer_id VARCHAR UNIQUE"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN stripe_customer_id VARCHAR UNIQUE"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.stripe_customer_id failed: %s", e)
    # support_tickets.category
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE support_tickets ADD COLUMN IF NOT EXISTS category VARCHAR DEFAULT 'support'"))
        else:
            conn.execute(text("ALTER TABLE support_tickets ADD COLUMN category VARCHAR DEFAULT 'support'"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration support_tickets.category failed: %s", e)
    # users.password_changed_at
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN password_changed_at TIMESTAMP"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.password_changed_at failed: %s", e)
    # users.base_currency
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS base_currency VARCHAR DEFAULT 'USD'"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN base_currency VARCHAR DEFAULT 'USD'"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.base_currency failed: %s", e)
    # users.has_viewed_tutorial
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS has_viewed_tutorial BOOLEAN DEFAULT FALSE"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN has_viewed_tutorial BOOLEAN DEFAULT FALSE"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.has_viewed_tutorial failed: %s", e)
    # ai_analyses.analysis_type
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE ai_analyses ADD COLUMN IF NOT EXISTS analysis_type VARCHAR DEFAULT 'stats'"))
        else:
            conn.execute(text("ALTER TABLE ai_analyses ADD COLUMN analysis_type VARCHAR DEFAULT 'stats'"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration ai_analyses.analysis_type failed: %s", e)
    # users.last_login_at — stamped on successful /auth/login, shown in admin
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN last_login_at TIMESTAMP"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.last_login_at failed: %s", e)
    # users.last_activity_at — stamped by get_current_user on every authed
    # request (throttled to at most once per 60s). Shown in admin instead of
    # last_login_at so the dashboard reflects real engagement.
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_activity_at TIMESTAMPTZ"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN last_activity_at TIMESTAMP"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration users.last_activity_at failed: %s", e)
    # ai_mentor_messages.is_visible
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE ai_mentor_messages ADD COLUMN IF NOT EXISTS is_visible BOOLEAN DEFAULT TRUE"))
        else:
            conn.execute(text("ALTER TABLE ai_mentor_messages ADD COLUMN is_visible BOOLEAN DEFAULT TRUE"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration ai_mentor_messages.is_visible failed: %s", e)
    # Partner program: extend users table
    _user_partner_cols = [
        ("is_partner", "BOOLEAN DEFAULT FALSE"),
        ("referral_code", "VARCHAR(16)"),
        ("referrer_id", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
        ("commission_percent", "FLOAT DEFAULT 30.0"),
    ]
    for col, col_type in _user_partner_cols:
        try:
            _validate_identifier(col)
            if is_postgres:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {col} {col_type}"))
            else:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {col} {col_type}"))
        except Exception as e:
            if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
                logger.warning("Migration users.%s failed: %s", col, e)
    try:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_referral_code ON users(referral_code)"))
    except Exception as e:
        if "already exists" not in str(e).lower():
            logger.warning("Index ix_users_referral_code failed: %s", e)
    try:
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_referrer_id ON users(referrer_id)"))
    except Exception as e:
        if "already exists" not in str(e).lower():
            logger.warning("Index ix_users_referrer_id failed: %s", e)
    # Бэкфилл legacy NULL значений (для юзеров, существовавших до миграции —
    # ALTER ... DEFAULT не трогает существующие строки в старых версиях PG).
    try:
        conn.execute(text("UPDATE users SET commission_percent = 30.0 WHERE commission_percent IS NULL"))
        conn.execute(text("UPDATE users SET is_partner = FALSE WHERE is_partner IS NULL"))
    except Exception as e:
        logger.warning("Backfill users partner cols failed: %s", e)
    # Гарантия одного pending payout одновременно (защита от race condition).
    # Postgres: partial index. SQLite: эмулируем (работает только для exists pending).
    try:
        if is_postgres:
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_one_pending_payout "
                "ON partner_payouts(partner_user_id) WHERE status='pending'"
            ))
        else:
            # SQLite поддерживает partial indexes начиная с 3.8
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_one_pending_payout "
                "ON partner_payouts(partner_user_id) WHERE status='pending'"
            ))
    except Exception as e:
        logger.warning("Index uq_one_pending_payout failed: %s", e)
    # daily_notes.tags
    try:
        if is_postgres:
            conn.execute(text("ALTER TABLE daily_notes ADD COLUMN IF NOT EXISTS tags TEXT"))
        else:
            conn.execute(text("ALTER TABLE daily_notes ADD COLUMN tags TEXT"))
    except Exception as e:
        if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
            logger.warning("Migration daily_notes.tags failed: %s", e)
    # Assign orphan tags to first user
    try:
        conn.execute(text(
            "UPDATE tags SET user_id = (SELECT id FROM users ORDER BY id LIMIT 1) WHERE user_id IS NULL"
        ))
    except Exception:
        pass
    # mt5_ticket: INTEGER → BIGINT (Bybit MT5 ticket numbers exceed int32 range)
    if is_postgres:
        try:
            conn.execute(text("ALTER TABLE trades ALTER COLUMN mt5_ticket TYPE BIGINT"))
        except Exception:
            pass

    # ── Per-user dedup migration ──────────────────────────────────────────────
    # Backfill trades.user_id from accounts.user_id, drop the old global
    # UNIQUE constraints on exchange ID columns (they would reject legitimate
    # cross-user trades that happen to share a broker ticket), and replace
    # them with (user_id, <id>) composites. NULL values remain distinct in
    # both Postgres and SQLite so un-synced rows don't collide.
    try:
        conn.execute(text(
            "UPDATE trades SET user_id = (SELECT user_id FROM accounts WHERE accounts.id = trades.account_id) "
            "WHERE user_id IS NULL"
        ))
    except Exception as e:
        logger.warning("Backfill trades.user_id failed: %s", e)

    if is_postgres:
        # Drop legacy global uniques (both auto-named column constraints and
        # the explicit indexes created in earlier migration passes).
        for name in (
            "trades_mt5_ticket_key",
            "trades_bybit_order_id_key",
            "trades_binance_trade_id_key",
            "trades_quik_trade_num_key",
        ):
            try:
                conn.execute(text(f"ALTER TABLE trades DROP CONSTRAINT IF EXISTS {name}"))
            except Exception as e:
                logger.warning("Drop constraint %s failed: %s", name, e)
        for idx in (
            "uq_trades_binance_trade_id",
            "ix_trades_bybit_order_id",
            "ix_trades_quik_trade_num",
        ):
            try:
                conn.execute(text(f"DROP INDEX IF EXISTS {idx}"))
            except Exception as e:
                logger.warning("Drop index %s failed: %s", idx, e)
    else:
        # SQLite: drop the legacy unique indexes created in the old branch above.
        for idx in ("ix_trades_bybit_order_id", "ix_trades_quik_trade_num"):
            try:
                conn.execute(text(f"DROP INDEX IF EXISTS {idx}"))
            except Exception:
                pass

    # ── Commission sign normalization ─────────────────────────────────────
    # Bybit/Binance sync used to abs() fees, storing them as positive values.
    # Net PnL = profit_loss + commission + swap relies on commission/swap being
    # signed (negative for cost), so flip sign on rows where commission is
    # currently positive. Scope:
    #   - bybit_order_id / binance_trade_id NOT NULL → Bybit/Binance sync rows
    #     and their CSV imports (CSV paths tag the same dedup column).
    #   - quik_trade_num NOT NULL → QUIK CSV imports (also abs()'d previously).
    # MT5/cTrader/manual rows (no exchange dedup id) are left alone; their
    # commission is already correctly signed by the broker/user.
    try:
        # Cheap existence check first so post-migration boots skip the UPDATE
        # scan entirely (no rows match once the legacy abs()'d values are
        # flipped — but the planner would still walk the table without this).
        needs_fix = conn.execute(text(
            "SELECT 1 FROM trades "
            "WHERE commission > 0 AND ("
            "  bybit_order_id IS NOT NULL"
            "  OR binance_trade_id IS NOT NULL"
            "  OR quik_trade_num IS NOT NULL"
            ") LIMIT 1"
        )).first()
        if needs_fix:
            conn.execute(text(
                "UPDATE trades SET commission = -commission "
                "WHERE commission > 0 AND ("
                "  bybit_order_id IS NOT NULL"
                "  OR binance_trade_id IS NOT NULL"
                "  OR quik_trade_num IS NOT NULL"
                ")"
            ))
    except Exception as e:
        logger.warning("Commission sign normalization failed: %s", e)

    # New composite uniques (same DDL on both dialects).
    for name, cols in [
        ("uq_trades_user_mt5_ticket",       "user_id, mt5_ticket"),
        ("uq_trades_user_mt4_ticket",       "user_id, mt4_ticket"),
        ("uq_trades_user_bybit_order_id",   "user_id, bybit_order_id"),
        ("uq_trades_user_binance_trade_id", "user_id, binance_trade_id"),
        ("uq_trades_user_quik_trade_num",   "user_id, quik_trade_num"),
        ("uq_trades_user_ctrader_deal_id",  "user_id, ctrader_deal_id"),
        ("uq_trades_user_ctrader_order_id", "user_id, ctrader_order_id"),
        ("uq_trades_user_external_id",      "user_id, external_id"),
    ]:
        try:
            conn.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON trades({cols})"))
        except Exception as e:
            logger.warning("Create unique index %s failed: %s", name, e)

    conn.commit()

# Добавляем индексы если не существуют (для существующих БД)
_indexes = [
    ("ix_accounts_user_id",        "accounts",         "user_id"),
    ("ix_trades_account_id",       "trades",           "account_id"),
    ("ix_trades_open_time",        "trades",           "open_time"),
    ("ix_trades_symbol",           "trades",           "symbol"),
    ("ix_trades_status",           "trades",           "status"),
    ("ix_trade_tags_trade_id",     "trade_tags",       "trade_id"),
    ("ix_trade_tags_tag_id",       "trade_tags",       "tag_id"),
    ("ix_trade_confluences_trade_id",    "trade_confluences",  "trade_id"),
    ("ix_trade_confluences_confluence_id", "trade_confluences", "confluence_id"),
    ("ix_trade_images_trade_id",   "trade_images",     "trade_id"),
    ("ix_trade_images_file_path",  "trade_images",     "file_path"),
    ("ix_trade_rule_checks_trade_id", "trade_rule_checks", "trade_id"),
    ("ix_trade_rule_checks_rule_id",  "trade_rule_checks", "rule_id"),
    ("ix_daily_notes_user_id",     "daily_notes",      "user_id"),
    ("ix_daily_notes_date",        "daily_notes",      "date"),
    ("ix_rules_user_id",           "rules",            "user_id"),
    ("ix_trades_close_time",       "trades",           "close_time"),
    ("ix_trades_account_close",    "trades",           "account_id, close_time"),
    ("ix_trades_account_status_pl","trades",           "account_id, status, profit_loss"),
    # Covers user-scoped analytics (equity, by_symbol, streaks) and fuzzy
    # dedup (user_id + close_time range + symbol filter in Python).
    ("ix_trades_user_close",       "trades",           "user_id, close_time"),
    ("ix_trades_user_symbol_close","trades",           "user_id, symbol, close_time"),
]
with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
    for idx_name, table, col in _indexes:
        try:
            if is_postgres:
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table}({col})"))
            else:
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table}({col})"))
        except Exception as e:
            if "already exists" not in str(e).lower():
                logger.warning("Index %s failed: %s", idx_name, e)
    conn.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from . import mt5_sync, bybit_sync, db_backup, ctrader_sync, subscription_expiry, demo_reseed, partner_promotion, historical_refresh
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
    yield


app = FastAPI(title="DnevnikTrade API", version="1.0.0", lifespan=lifespan)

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
    from .database import SessionLocal
    from .models import User
    from .auth import token_invalidated_by_password_change
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == sub).first()
        if user is None:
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
                # password change has already invalidated.
                if now > iat + half and _sliding_refresh_allowed(payload):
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
    return FileResponse(safe_path)

@app.get("/")
def root():
    return {"message": "DnevnikTrade API is running"}

# ── Exchange rates (cached 24h) ──────────────────────────────────────────────
import time as _time

_rates_cache: dict = {"rates": {"USD": 1, "EUR": 0.92, "GBP": 0.78}, "ts": 0}

@app.get("/api/exchange-rates")
async def exchange_rates():
    now = _time.time()
    if now - _rates_cache["ts"] > 86400:  # 24h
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
            pass  # use cached/fallback rates
    return _rates_cache["rates"]
