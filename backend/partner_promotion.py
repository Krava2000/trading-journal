"""Partner commission promotion.

Раз в час переводит партнёрские комиссии из status='pending' в 'approved',
если их `approve_at` в прошлом (hold-период 14 дней истёк). Lazy-promotion
в `/partner/me` дублирует это для свежести UI, но фоновый воркер нужен,
чтобы партнёры, которые долго не заходят, не блокировали свой баланс.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from sqlalchemy import update

from .database import SessionLocal
from .models import PartnerCommission

logger = logging.getLogger(__name__)

_PROMOTION_INTERVAL_SECONDS = 3600  # раз в час


def promote_pending_commissions() -> int:
    """Один проход: pending → approved для всех записей с истёкшим hold."""
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        stmt = (
            update(PartnerCommission)
            .where(
                PartnerCommission.status == "pending",
                PartnerCommission.approve_at <= now,
            )
            .values(status="approved")
        )
        result = db.execute(stmt)
        db.commit()
        count = result.rowcount or 0
        if count:
            logger.info("Promoted %d partner commission(s) pending→approved", count)
        return count
    except Exception:
        logger.exception("Partner commission promotion sweep failed")
        db.rollback()
        return 0
    finally:
        db.close()


def start_promotion_thread(stop_event: threading.Event | None = None) -> threading.Thread:
    stop = stop_event or threading.Event()

    def _loop():
        try:
            promote_pending_commissions()
        except Exception:
            logger.exception("Startup partner promotion sweep failed")

        while not stop.is_set():
            if stop.wait(_PROMOTION_INTERVAL_SECONDS):
                break
            try:
                promote_pending_commissions()
            except Exception:
                logger.exception("Scheduled partner promotion sweep failed")

    t = threading.Thread(target=_loop, daemon=True, name="partner-promotion")
    t.start()
    return t
