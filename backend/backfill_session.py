"""One-off backfill: recompute ``Trade.session`` in each trade's ACCOUNT
timezone.

``session`` was historically bucketed from the raw UTC hour, so rows on non-UTC
accounts were mislabelled (e.g. an 08:00-local trade on a UTC+9 account stored
"evening" instead of "morning"). The write paths now compute it TZ-aware; this
script fixes the rows written before that change.

Run once after deploying the fix (idempotent — recompute is deterministic, and
only rows whose value actually changes are written):

    python -m backend.backfill_session
"""
from __future__ import annotations

from .database import SessionLocal
from .models import Trade, Account
from .sync_common import calc_session


def backfill(db) -> tuple[int, int]:
    """Recompute session for every trade with an open_time, in its account's
    timezone. Returns (checked, updated)."""
    tz_by_account = dict(db.query(Account.id, Account.timezone).all())
    checked = updated = 0
    for trade in db.query(Trade).filter(Trade.open_time.isnot(None)).yield_per(500):
        checked += 1
        tz = tz_by_account.get(trade.account_id) or "UTC"
        new_session = calc_session(trade.open_time, tz)
        if new_session != trade.session:
            trade.session = new_session
            updated += 1
    db.commit()
    return checked, updated


if __name__ == "__main__":
    db = SessionLocal()
    try:
        checked, updated = backfill(db)
        print(f"session backfill: checked {checked} trades, updated {updated}")
    finally:
        db.close()
