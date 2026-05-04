"""Health endpoints for monitoring.

/health           — public, used by UptimeRobot. Returns {ok, db, uptime_s}.
/health/detailed  — admin-only, full picture for ops triage.

NB: After the on-demand-sync migration sync.* "idle" is normal, NOT a
failure. UptimeRobot must monitor only /health, never /health/detailed.
"""
import time

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .. import binance_sync, bybit_sync, ctrader_sync, mt5_sync
from ..auth import require_admin
from ..config import settings
from ..database import get_db
from ..ws_manager import manager

router = APIRouter(tags=["health"])

_STARTED_AT = time.time()


def _db_alive(db: Session) -> bool:
    """Cheap probe — pulled out so tests can patch it."""
    try:
        db.execute(text("SELECT 1")).scalar()
        return True
    except SQLAlchemyError:
        return False


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """Public probe for UptimeRobot. No auth, no PII, no version.

    UptimeRobot keyword-checks `"ok":true` so a DB outage flips
    `ok` → `false` (HTTP still 200) and triggers an alert.
    """
    alive = _db_alive(db)
    return {
        "ok": alive,
        "db": "up" if alive else "down",
        "uptime_s": int(time.time() - _STARTED_AT),
    }


@router.get("/health/detailed")
def health_detailed(_: object = Depends(require_admin), db: Session = Depends(get_db)):
    """Admin-only diagnostic. Sync state, WS connections, env."""
    return {
        "ok": _db_alive(db),
        "sync": {
            "mt5":     mt5_sync.get_status(),
            "bybit":   bybit_sync.get_status(),
            "binance": binance_sync.get_status(),
            "ctrader": ctrader_sync.get_status(),
        },
        "ws_connections": manager.active_count(),
        "env": settings.SENTRY_ENVIRONMENT,
    }
