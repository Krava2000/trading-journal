"""Plan/subscription helpers shared across routers.

Centralizes the "fetch a user's plan" lookup and the premium-tier check.
The pattern ``sub.plan if sub else "free"`` was duplicated in ~10 places.
Currently only two tiers exist: ``free`` and ``pro``. ``PRO_PLANS`` is a
tuple (rather than a single constant) so adding a new paid tier later is
a one-line change without touching every call site.
"""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

PLAN_FREE = "free"
# Every tier above free. Add new paid tiers here — every plan check across
# the codebase reads from this set.
PRO_PLANS: tuple[str, ...] = ("pro",)


def get_user_plan(db: Session, user_id: int) -> str:
    """Return the user's plan name, falling back to ``"free"`` when no
    Subscription row exists. Single source of truth for plan resolution."""
    # Local import to avoid circular import with models -> database -> ...
    from .models import Subscription
    sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
    return sub.plan if sub else PLAN_FREE


def is_pro(plan: str) -> bool:
    """True if the plan grants premium features."""
    return plan in PRO_PLANS


def account_limit(plan: str) -> int:
    """Account-count cap by plan. Free = 1, paid tiers = effectively
    unlimited (999)."""
    return 999 if plan in PRO_PLANS else 1


# Hard cap on total trades a free-tier account can hold. Without this, a
# single authenticated free user can flood the trades table via POST /trades/
# or CSV import (no per-request limit, no row cap on parsed CSVs). 10k is
# the plan boundary — sufficient for ~2 years of active manual or moderate
# imported usage; heavy users hit it and convert. Pro tiers pay for
# unlimited capacity, hence the high sentinel.
FREE_TRADE_LIMIT = 10_000
PRO_TRADE_LIMIT = 10**9  # effectively unlimited


def trade_limit(plan: str) -> int:
    """Total-trade cap by plan. Enforced on manual create + bulk import to
    prevent DB flooding from free-tier accounts."""
    return PRO_TRADE_LIMIT if plan in PRO_PLANS else FREE_TRADE_LIMIT


def enforce_trade_limit(
    db: Session,
    user_id: int,
    *,
    adding: int = 1,
) -> None:
    """Raise 403 if creating ``adding`` more trades would exceed the user's
    plan cap. Uses a COUNT query on ``trades(user_id, …)`` — cheap thanks
    to ``ix_trades_user_close``. Callers should invoke BEFORE inserting,
    not after, so we never half-write a batch."""
    from .models import Trade
    plan = get_user_plan(db, user_id)
    cap = trade_limit(plan)
    if cap >= PRO_TRADE_LIMIT:
        return  # paid tier — skip the count query entirely
    current = db.query(Trade).filter(Trade.user_id == user_id).count()
    if current + adding > cap:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Trade limit reached for the free plan ({cap}). "
                f"Upgrade to Pro for unlimited trades."
            ),
        )


# Max screenshots stored per trade. Enforced as "how many more may be added"
# against the current count (upload endpoint) and as a hard ceiling on inserts
# during backup restore, so neither path can fill the disk with images. Trades
# that already hold more (created before this cap) keep their existing images.
MAX_IMAGES_PER_TRADE = 3


# Hard cap on rows parsed from a single import file (CSV / XLSX / backup ZIP).
# Acts as a belt-and-suspenders guard alongside the per-endpoint file-size
# limits: a 10 MB CSV can already hold 150k+ rows. Applies to everyone —
# even paid tiers shouldn't insert hundreds of thousands of rows in one
# request, since the underlying transaction holds a write lock the whole time.
MAX_ROWS_PER_IMPORT = 50_000


def enforce_import_limits(
    db: Session,
    user_id: int,
    parsed_count: int,
) -> None:
    """Combined guard for bulk imports: rejects oversized files (400) and
    free-plan over-cap users (403). Call once per import path, after the
    parser has produced its trade list but BEFORE any inserts/commits."""
    if parsed_count > MAX_ROWS_PER_IMPORT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Import too large (max {MAX_ROWS_PER_IMPORT} trades per file)",
        )
    enforce_trade_limit(db, user_id, adding=parsed_count)


def require_pro(db: Session, user_id: int, *, feature: str = "feature") -> None:
    """Raise 403 if the user is not on a Pro+ tier. Used to gate premium
    endpoints (simulator, backtest, …)."""
    if not is_pro(get_user_plan(db, user_id)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{feature} requires a Pro plan",
        )
