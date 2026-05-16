"""One-shot backfill for ``Subscription.current_period_start/end`` rows that
were left NULL by the pre-fix Stripe webhook. Run from the project root:

    python -m backend.scripts.backfill_stripe_periods --dry-run
    python -m backend.scripts.backfill_stripe_periods

Touches only rows with ``payment_source="stripe"`` AND
``current_period_end IS NULL``. Stripe-side calls are read-only
(``Subscription.list`` + ``Invoice.retrieve`` via the period helper). Writes
nothing but the two date columns; ``plan`` / ``status`` / ``manual_override``
are not touched. Idempotent — safe to re-run.
"""
import argparse
import logging
import sys
from datetime import datetime, timezone

import stripe

from ..config import settings
from ..database import SessionLocal
from ..models import Subscription, User
from ..routers.stripe_billing import _extract_subscription_period


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("backfill_stripe_periods")


def _pick_latest_stripe_sub(customer_id: str):
    """Return the most relevant Stripe Subscription for the customer, or None.

    Prefer ``status="active"`` so we don't accidentally overwrite an active
    period with the dates of an ``incomplete``/``scheduled`` subscription
    (these can be newer-by-``created`` than the live one after a retry or
    schedule). Fall back to the newest-overall — a cancelled sub still
    carries the period it ran out on, which is what admin wants to see for
    users whose subscription has ended.

    ``limit=10`` is safe because Stripe returns newest-first; ``max(created)``
    on the first page picks the right row for any realistic history.
    """
    active = stripe.Subscription.list(customer=customer_id, status="active", limit=1)
    if active.data:
        return active.data[0]
    subs = stripe.Subscription.list(customer=customer_id, limit=10)
    data = [s for s in (subs.data or []) if s.to_dict().get("status") not in ("incomplete", "incomplete_expired")]
    if not data:
        return None
    return max(data, key=lambda s: s.to_dict().get("created", 0))


def run(dry_run: bool) -> int:
    stripe.api_key = settings.STRIPE_SECRET_KEY
    if not stripe.api_key:
        logger.error("STRIPE_SECRET_KEY not configured — aborting")
        return 1

    db = SessionLocal()
    try:
        rows = (
            db.query(Subscription)
            .filter(
                Subscription.payment_source == "stripe",
                Subscription.current_period_end.is_(None),
                # Mirror the webhook's guard: admin-extended rows must not be
                # silently rewritten by whatever Stripe currently reports.
                # ``isnot(True)`` matches False and NULL alike — legacy rows
                # predating the column have NULL and should be backfilled.
                Subscription.manual_override.isnot(True),
            )
            .all()
        )
        logger.info("Candidates with NULL current_period_end: %d", len(rows))

        updated = 0
        skipped_no_customer = 0
        skipped_no_stripe_sub = 0
        skipped_no_dates = 0
        errors = 0

        for sub in rows:
            user = db.query(User).filter(User.id == sub.user_id).first()
            if not user:
                logger.warning("user_id=%s — user row missing, skip", sub.user_id)
                skipped_no_customer += 1
                continue
            if not user.stripe_customer_id:
                logger.info("user=%s (%s) — no stripe_customer_id, skip", user.id, user.username)
                skipped_no_customer += 1
                continue

            try:
                stripe_sub = _pick_latest_stripe_sub(user.stripe_customer_id)
            except Exception as e:
                logger.exception("user=%s (%s) — Stripe list failed: %s", user.id, user.username, e)
                errors += 1
                continue

            if not stripe_sub:
                logger.info("user=%s (%s) — no Stripe subscription found, skip", user.id, user.username)
                skipped_no_stripe_sub += 1
                continue

            sd = stripe_sub.to_dict()
            try:
                start_ts, end_ts = _extract_subscription_period(sd)
            except Exception as e:
                logger.exception("user=%s — period extract failed: %s", user.id, e)
                errors += 1
                continue

            if not start_ts and not end_ts:
                logger.warning(
                    "user=%s (%s) — Stripe sub %s yielded no dates (status=%s)",
                    user.id, user.username, sd.get("id"), sd.get("status"),
                )
                skipped_no_dates += 1
                continue

            start_dt = datetime.fromtimestamp(start_ts, tz=timezone.utc) if start_ts else None
            end_dt = datetime.fromtimestamp(end_ts, tz=timezone.utc) if end_ts else None

            action = "DRY-RUN " if dry_run else ""
            logger.info(
                "%suser=%s (%s) plan=%s status=%s -> start=%s end=%s",
                action, user.id, user.username, sub.plan, sub.status,
                start_dt.isoformat() if start_dt else "-",
                end_dt.isoformat() if end_dt else "-",
            )

            if not dry_run:
                if start_dt:
                    sub.current_period_start = start_dt
                if end_dt:
                    sub.current_period_end = end_dt
            updated += 1

        if not dry_run:
            db.commit()
            logger.info("Committed %d row update(s)", updated)
        else:
            logger.info("[DRY-RUN] would update %d row(s) — no commit", updated)

        logger.info(
            "Summary: updated=%d, skipped_no_customer=%d, skipped_no_stripe_sub=%d, "
            "skipped_no_dates=%d, errors=%d",
            updated, skipped_no_customer, skipped_no_stripe_sub, skipped_no_dates, errors,
        )
        return 0 if errors == 0 else 2
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Log intended changes without writing")
    args = parser.parse_args()
    return run(dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
