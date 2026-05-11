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


def require_pro(db: Session, user_id: int, *, feature: str = "feature") -> None:
    """Raise 403 if the user is not on a Pro+ tier. Used to gate premium
    endpoints (simulator, backtest, …)."""
    if not is_pro(get_user_plan(db, user_id)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{feature} requires a Pro plan",
        )
