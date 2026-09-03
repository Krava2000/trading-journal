"""Shared in-memory rate limiters for write-heavy endpoints.

Lives in its own module (rather than ``routers/auth.py``, which holds the
login/register limiters) so cross-router endpoints — trades, backup, etc. —
can import without dragging in auth-router state.

Limits are deliberately conservative: a normal user manually adding trades
or importing the occasional broker statement will never see a 429. A script
trying to flood the DB will hit the wall within a couple of requests.

In-memory only: process-restart resets every counter, and a multi-process
deployment has per-worker counters (so the effective ceiling is N×worker_count).
This is acceptable here — the cap is "stop a single client from hammering
us", not "guarantee at most N writes globally". A future move to Redis is
trivial because the API surface (``is_limited`` / ``record``) stays the same.
"""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Optional

from fastapi import HTTPException, status

from .config import settings


def client_ip(request) -> str:
    """Best-effort real client IP for an UNAUTHENTICATED request.

    Behind Cloudflare -> nginx -> uvicorn (bound to 127.0.0.1),
    ``request.client.host`` is always the proxy (127.0.0.1), so keying a per-IP
    limit on it collapses every visitor into one global bucket (5 bad logins
    would lock out the whole site). Cloudflare sets ``CF-Connecting-IP`` to the
    true visitor and nginx forwards request headers upstream, so trust it first,
    then the standard forwarding headers, then the socket peer.

    Trusting these headers is safe ONLY because uvicorn binds loopback and is not
    directly reachable — a public client cannot set them past the proxy. Do not
    expose uvicorn publicly without a trusted proxy in front.
    """
    headers = request.headers
    cf = headers.get("cf-connecting-ip")
    if cf and cf.strip():
        return cf.strip()
    xff = headers.get("x-forwarded-for")
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    xri = headers.get("x-real-ip")
    if xri and xri.strip():
        return xri.strip()
    client = getattr(request, "client", None)
    return client.host if client and client.host else "unknown"


class RateLimiter:
    """Sliding-window counter. ``max_attempts`` events allowed per
    ``window_seconds``; older entries are pruned lazily on each check."""

    def __init__(self, max_attempts: int, window_seconds: int):
        self.max_attempts = max_attempts
        self.window = window_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def is_limited(self, key: str) -> bool:
        now = time.time()
        # Prune old attempts; drop the bucket entirely when empty so the dict
        # can't grow without bound from one-off keys. defaultdict recreates it
        # on the next record().
        kept = [t for t in self._attempts[key] if now - t < self.window]
        if kept:
            self._attempts[key] = kept
        else:
            self._attempts.pop(key, None)
        return len(kept) >= self.max_attempts

    def record(self, key: str) -> None:
        self._attempts[key].append(time.time())

    def retry_after(self, key: str) -> Optional[int]:
        """Seconds until the oldest attempt falls out of the window. None
        if not currently limited. Used to populate the ``Retry-After``
        header so well-behaved clients can back off intelligently."""
        attempts = self._attempts.get(key, [])
        if len(attempts) < self.max_attempts:
            return None
        oldest = min(attempts)
        return max(0, int(self.window - (time.time() - oldest)))


# Caps tuned to be invisible to normal users:
#   - A heavy manual journaling session might add ~20 trades in an hour;
#     60/min is 60× headroom.
#   - Importers are batch operations — even a power user reconciling
#     multiple broker statements rarely runs more than a handful per hour.
trade_create_limiter = RateLimiter(max_attempts=60, window_seconds=60)
trade_import_limiter = RateLimiter(max_attempts=10, window_seconds=3600)
# Image uploads (trade screenshots + journal images). Generous for a heavy
# journaling session that pastes many screenshots, but stops an upload flood
# that would fill the disk or hammer the synchronous PIL decode path.
image_upload_limiter = RateLimiter(max_attempts=60, window_seconds=300)

# Expensive read paths: /trades/analytics (recomputes over the full closed-trade
# set every call) and large-page_size /trades/ bulk fetches. Normal paginated
# browsing (small page_size) is NOT gated by this — only the heavy fetches that
# a tight scripted loop could use to saturate DB/CPU. Keyed on the real
# requester (not the mentor-viewed student) with the shared demo account exempt.
# 200/min is deliberately generous: the analytics page alone fires ~4 heavy
# requests per load (analytics + several page_size=5000 trade pulls), all
# client-cached by TanStack Query, so even aggressive filter-switching stays
# well under the cap while a scripted loop is still bounded.
heavy_read_limiter = RateLimiter(max_attempts=200, window_seconds=60)

# Global per-user backstop across ALL endpoints (incl. those without a dedicated
# limiter). Enforced once per request by GlobalRateLimitMiddleware (main.py).
# Deliberately generous (default 600/min ~= 10 req/s sustained for a full minute)
# so it's invisible to real usage — a dashboard load + cache-invalidation burst
# stays well under it — and only a scripted flood trips it. Tunable via env.
global_user_limiter = RateLimiter(max_attempts=settings.RATE_LIMIT_PER_MIN, window_seconds=60)

# Public, unauthenticated economic-calendar reads — bound per IP.
economic_calendar_limiter = RateLimiter(max_attempts=120, window_seconds=60)

# POST /trades/preview-csv parses a whole (up to 10 MB) CSV/XLSX in memory
# without writing anything, so it had no limiter at all — an anonymous demo
# session could loop it to burn CPU/RAM. 30/hour is far above what column
# mapping needs (one preview per chosen file).
preview_limiter = RateLimiter(max_attempts=30, window_seconds=3600)

# Feature requests are free-text rows that only an admin reads; a handful per
# day is plenty for a real user and stops a script from flooding the table.
feature_request_limiter = RateLimiter(max_attempts=5, window_seconds=86400)

# POST /auth/demo mints a full session for anyone. Per-IP so one visitor
# can't hammer the seed/counter path; generous for a classroom behind one NAT.
demo_login_limiter = RateLimiter(max_attempts=20, window_seconds=300)


def rate_limit_key(user, request) -> str:
    """Limiter key for an authenticated request.

    Normally the user id. The shared demo identity is the exception: every
    public-demo visitor authenticates as the same user, so a per-user key would
    let visitors 429 each other — but exempting it entirely (the old behavior)
    turned /auth/demo into a limit-free anonymous channel. Key demo traffic per
    client IP instead: visitors stay independent, one abusive visitor is bounded.
    """
    from .auth import is_demo_user  # local import: auth imports models/config, never this module

    if is_demo_user(user):
        return f"ip:{client_ip(request)}"
    return f"u{user.id}"


def enforce_rate_limit_key(limiter: RateLimiter, key: str) -> None:
    """Raise 429 with a ``Retry-After`` header if ``key`` has exceeded the given
    limiter's quota; record the attempt otherwise."""
    if limiter.is_limited(key):
        retry = limiter.retry_after(key) or 1
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests — slow down.",
            headers={"Retry-After": str(retry)},
        )
    limiter.record(key)


def enforce_rate_limit(limiter: RateLimiter, user_id: int) -> None:
    """Per-user variant of :func:`enforce_rate_limit_key`. Single helper so
    callers don't repeat the same is_limited/record dance per endpoint."""
    enforce_rate_limit_key(limiter, f"u{user_id}")
