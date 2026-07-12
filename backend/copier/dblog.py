"""DB-side effects shared by all copier processes: action log, heartbeats,
and the (deliberately empty) admin-notification hook."""
import logging
from datetime import datetime, timezone

from ..models import CopierLog, CopierStatus

logger = logging.getLogger(__name__)


def log_event(db, event: str, *, master_ticket=None, slave_id=None, symbol=None,
              action=None, request=None, retcode=None, error=None,
              latency_ms=None, clamped=False) -> None:
    try:
        db.add(CopierLog(event=event, master_ticket=master_ticket, slave_id=slave_id,
                         symbol=symbol, action=action, request=request,
                         retcode=retcode, error=error, latency_ms=latency_ms,
                         clamped=clamped))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("copier_log insert failed (%s)", event)


def beat(db, component: str, state: str = "ok", detail: str | None = None) -> None:
    try:
        row = db.query(CopierStatus).filter_by(component=component).first()
        if row is None:
            row = CopierStatus(component=component)
            db.add(row)
        row.state = state
        row.detail = detail
        row.last_beat = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("heartbeat failed (%s)", component)


def notify_admin(event: str, detail: str) -> None:
    """Future notification channel (email/Telegram/...) plugs in HERE.
    Intentionally a no-op for now — all visibility lives in the admin page
    (status cards, copy log, needs-mapping / orphans / missed lists)."""
    logger.warning("notify_admin [%s]: %s", event, detail)
