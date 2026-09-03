"""Purge stale never-verified accounts.

With REQUIRE_EMAIL_VERIFICATION a password account that never confirmed its
address cannot sign in, so after ``UNVERIFIED_ACCOUNT_TTL_DAYS`` an EMPTY one
(no trading accounts, notes, templates or tickets) is just a parked email:
it blocks the real owner from registering and is the raw material of the
pre-hijacking attack the verification rule exists to stop. A daily sweep
deletes them through the same ``purge_user`` path the admin/self-delete use.

Accounts that hold any data are never touched here — those are for the admin
to look at (they predate the rule, or the owner asked for help). Neither is
anything with a billing trail (a Stripe customer, a non-free or paid-for
subscription, a crypto payment, partner commissions on either side): money
changed hands, so a human decides, never a sweep.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import exists

from .config import settings
from .database import SessionLocal
from .models import (
    Account, CryptoPayment, DailyNote, JournalTemplate, PartnerCommission, Subscription, SupportTicket, User,
)

logger = logging.getLogger(__name__)

_SWEEP_INTERVAL_SECONDS = 24 * 3600
_STARTUP_DELAY_SECONDS = 120  # let the app finish booting before the first sweep

# Seeded identities are never mailed a verification link.
_PROTECTED_USERNAMES = {"demo", "demo_en"}


def stale_unverified_users(db, ttl_days: int, now: datetime | None = None) -> list[User]:
    """Never-verified, non-admin, non-demo, non-partner users older than
    ``ttl_days`` that own no data and have no billing trail. Pure query — no
    side effects."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=ttl_days)
    q = (
        db.query(User)
        .filter(
            User.is_verified.is_(False),
            User.is_admin.is_(False),
            User.username.notin_(_PROTECTED_USERNAMES),
            User.created_at.isnot(None),
            User.created_at < cutoff,
            User.stripe_customer_id.is_(None),
            User.is_partner.is_(False),
            ~exists().where(Account.user_id == User.id),
            ~exists().where(DailyNote.user_id == User.id),
            ~exists().where(JournalTemplate.user_id == User.id),
            ~exists().where(SupportTicket.user_id == User.id),
            # The auto-created free plan is not data; anything else is billing.
            ~exists().where(
                (Subscription.user_id == User.id)
                & ((Subscription.plan != "free") | Subscription.payment_source.isnot(None))
            ),
            ~exists().where(CryptoPayment.user_id == User.id),
            ~exists().where(PartnerCommission.partner_user_id == User.id),
            ~exists().where(PartnerCommission.referral_user_id == User.id),
        )
    )
    return q.all()


def purge_stale_unverified(db, ttl_days: int | None = None, now: datetime | None = None) -> int:
    """Delete every stale unverified account. Commits. Returns the count."""
    from .user_deletion import purge_user

    ttl = settings.UNVERIFIED_ACCOUNT_TTL_DAYS if ttl_days is None else ttl_days
    victims = stale_unverified_users(db, ttl, now)
    for user in victims:
        logger.info("Purging never-verified empty account user_id=%s (older than %d days)", user.id, ttl)
        purge_user(db, user)
    if victims:
        db.commit()
    return len(victims)


def run_sweep() -> int:
    db = SessionLocal()
    try:
        return purge_stale_unverified(db)
    except Exception:
        logger.exception("Unverified-account sweep failed")
        db.rollback()
        return 0
    finally:
        db.close()


def start_cleanup_thread(stop_event: threading.Event | None = None) -> threading.Thread | None:
    """Daily daemon. No-op when verification isn't enforced (dev boxes) or the
    TTL is disabled (<= 0)."""
    if not settings.REQUIRE_EMAIL_VERIFICATION or settings.UNVERIFIED_ACCOUNT_TTL_DAYS <= 0:
        logger.info("Unverified-account cleanup disabled")
        return None
    stop = stop_event or threading.Event()

    def _loop():
        if stop.wait(_STARTUP_DELAY_SECONDS):
            return
        while not stop.is_set():
            n = run_sweep()
            if n:
                logger.info("Unverified-account sweep removed %d account(s)", n)
            if stop.wait(_SWEEP_INTERVAL_SECONDS):
                break

    t = threading.Thread(target=_loop, daemon=True, name="unverified-cleanup")
    t.start()
    return t
