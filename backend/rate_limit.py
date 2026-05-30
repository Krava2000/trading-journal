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


class RateLimiter:
    """Sliding-window counter. ``max_attempts`` events allowed per
    ``window_seconds``; older entries are pruned lazily on each check."""

    def __init__(self, max_attempts: int, window_seconds: int):
        self.max_attempts = max_attempts
        self.window = window_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def is_limited(self, key: str) -> bool:
        now = time.time()
        self._attempts[key] = [t for t in self._attempts[key] if now - t < self.window]
        return len(self._attempts[key]) >= self.max_attempts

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
backup_import_limiter = RateLimiter(max_attempts=3, window_seconds=3600)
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


def enforce_rate_limit(limiter: RateLimiter, user_id: int) -> None:
    """Raise 429 with a ``Retry-After`` header if the user has exceeded the
    given limiter's quota; record the attempt otherwise. Single helper so
    callers don't repeat the same is_limited/record dance per endpoint."""
    key = f"u{user_id}"
    if limiter.is_limited(key):
        retry = limiter.retry_after(key) or 1
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests — slow down.",
            headers={"Retry-After": str(retry)},
        )
    limiter.record(key)
