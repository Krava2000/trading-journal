"""Service shutdown (2026-11-30): the guard that refuses new purchases.

Used by every endpoint that starts a NEW payment (Stripe checkout, crypto
submit). Anything that serves an existing payment — the webhook, the Stripe
portal, admin confirmation of an already-sent crypto transfer — stays open.
"""
from fastapi import HTTPException

from .config import settings

PURCHASES_DISABLED_DETAIL = "purchases_disabled"


def ensure_purchases_enabled() -> None:
    """403 ``purchases_disabled`` unless ``PURCHASES_ENABLED`` is on."""
    if not settings.PURCHASES_ENABLED:
        raise HTTPException(status_code=403, detail=PURCHASES_DISABLED_DETAIL)
