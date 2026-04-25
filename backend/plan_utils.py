"""Plan/subscription helpers shared across routers.

Centralizes the "fetch a user's plan" lookup and the premium-tier check.
The pattern ``sub.plan if sub else "free"`` was duplicated in ~10 places;
the account-limit ladder (``999 if plan in ("pro","gold","max") else 1``)
was repeated 5 times in routers/accounts.py alone. Keeping the canonical
plan names and the premium-tier set here prevents drift if a new tier is
introduced.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

PLAN_FREE = "free"
# Every tier above free. Add new paid tiers here — every plan check across
# the codebase reads from this set.
PRO_PLANS: tuple[str, ...] = ("pro", "gold", "max")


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
    """Account-count cap by plan. Free = 1, premium tiers = effectively
    unlimited (999)."""
    return 999 if plan in PRO_PLANS else 1
