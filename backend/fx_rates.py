"""FX rates per 1 USD — shared by /api/exchange-rates, /trades/analytics and the
AI stats (moved out of main.py so the server-side conversion can use them).

Source: open.er-api.com (free, no key). The cache refreshes once it is older
than 24h, with at most one attempt per 5 min — without that cooldown every
request during a provider outage would open a fresh 5s outbound call. Only one
thread refreshes at a time; concurrent callers get the current cache instead of
queueing behind a slow provider. Until the provider has answered once since
start, FALLBACK_RATES are used (one entry per currencies.SUPPORTED code, so a
pickable currency always converts)."""
from __future__ import annotations

import logging
import os
import sys
import threading
import time

import httpx

from .currencies import STABLECOINS

logger = logging.getLogger(__name__)

PROVIDER_URL = "https://open.er-api.com/v6/latest/USD"
REFRESH_AFTER_S = 86400   # 24h
RETRY_COOLDOWN_S = 300    # 5 min

FALLBACK_RATES: dict[str, float] = {"USD": 1.0, "EUR": 0.92, "GBP": 0.78, "CNY": 7.2}

_rates: dict[str, float] = dict(FALLBACK_RATES)
_fetched_at = 0.0
_last_attempt = 0.0
_refresh_lock = threading.Lock()


def _fetch() -> dict[str, float] | None:
    """Every rate the provider returns, or None when it reports a failure."""
    with httpx.Client(timeout=5) as client:
        data = client.get(PROVIDER_URL).json()
    if data.get("result") != "success":
        return None
    return {
        str(code).upper(): float(value)
        for code, value in (data.get("rates") or {}).items()
        if isinstance(value, (int, float)) and value > 0
    }


def get_rates() -> dict[str, float]:
    """Current rates per 1 USD. Treat the returned dict as read-only."""
    global _rates, _fetched_at, _last_attempt
    now = time.time()
    if now - _fetched_at > REFRESH_AFTER_S and now - _last_attempt >= RETRY_COOLDOWN_S:
        if _refresh_lock.acquire(blocking=False):
            try:
                _last_attempt = now
                try:
                    fresh = _fetch()
                except Exception as exc:  # noqa: BLE001 — any failure keeps the cache
                    logger.warning("fx rates refresh failed: %s", exc)
                    fresh = None
                if fresh:
                    _rates = {**FALLBACK_RATES, **fresh, "USD": 1.0}
                    _fetched_at = now
            finally:
                _refresh_lock.release()
    return _rates


def _is_test_context() -> bool:
    return "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") is not None


def warm_up() -> None:
    """One background fetch at startup, so the first requests after a restart
    convert with live rates instead of FALLBACK_RATES. No-op under pytest."""
    if _is_test_context():
        return
    threading.Thread(target=get_rates, name="fx-rates-warmup", daemon=True).start()


def _rate(code: str | None, rates: dict[str, float]) -> float:
    c = (code or "USD").upper()
    if c in STABLECOINS:
        c = "USD"
    r = rates.get(c)
    if not r or r <= 0:
        if c != "USD":
            logger.debug("fx: no rate for %r, converting it as USD", code)
        return 1.0
    return float(r)


def factor(src: str | None, dst: str | None, rates: dict[str, float]) -> float:
    """Multiplier turning an amount in ``src`` into ``dst``. Stablecoins, unknown
    codes, None and "" convert as USD — the rule the frontend applies too."""
    return _rate(dst, rates) / _rate(src, rates)
