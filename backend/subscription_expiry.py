"""Automatic subscription expiration.

Started from main.lifespan as a background thread. Every hour (plus one
catch-up pass on startup), downgrades any Subscription whose
``current_period_end`` has passed to ``plan="free"``, mirroring the
inline auto-expire in the GET /subscription/ handler.

Why a daemon rather than expiring lazily on the subscription endpoint:
plan-gated endpoints (e.g. account creation) read ``sub.plan`` directly
without touching the subscription route, so an expired pro user who
never opens the subscription page would keep their pro privileges. The
daemon makes the DB state authoritative within at most one hour.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from sqlalchemy import update

from .database import SessionLocal
from .models import Subscription

logger = logging.getLogger(__name__)

_EXPIRY_INTERVAL_SECONDS = 3600  # run once per hour


def expire_stale_subscriptions() -> int:
    """One sweep: downgrade all non-free subs whose period_end is in the past.

    Single UPDATE statement — atomic, no per-row Python loop. Returns the
    number of rows affected.
    """
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        stmt = (
            update(Subscription)
            .where(
                Subscription.plan != "free",
                Subscription.current_period_end.isnot(None),
                Subscription.current_period_end < now,
            )
            # Preserve payment_source: wiping it drops the crypto/admin
            # Stripe-immunity guard (_externally_managed), letting a stale Stripe
            # webhook reactivate (double-bill) the user. Only plan/status change.
            .values(plan="free", status="expired")
        )
        result = db.execute(stmt)
        db.commit()
        count = result.rowcount or 0
        if count:
            logger.info("Expired %d stale subscription(s)", count)
        return count
    except Exception:
        logger.exception("Subscription expiry sweep failed")
        db.rollback()
        return 0
    finally:
        db.close()


def start_expiry_thread(stop_event: threading.Event | None = None) -> threading.Thread:
    """Start the hourly expiry daemon. Runs an immediate catch-up pass so a
    long downtime doesn't leave stale pro plans active until the next tick.
    """
    stop = stop_event or threading.Event()

    def _loop():
        try:
            expire_stale_subscriptions()
        except Exception:
            logger.exception("Startup expiry sweep failed")

        while not stop.is_set():
            if stop.wait(_EXPIRY_INTERVAL_SECONDS):
                break
            try:
                expire_stale_subscriptions()
            except Exception:
                logger.exception("Scheduled expiry sweep failed")

    t = threading.Thread(target=_loop, daemon=True, name="subscription-expiry")
    t.start()
    return t
