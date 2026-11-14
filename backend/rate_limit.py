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


def _parse_trusted_proxies(raw: str) -> tuple[list, set[str]]:
    """``"127.0.0.1,::1,10.0.0.0/8"`` → (networks, literal names). Non-IP tokens
    (e.g. Starlette's TestClient peer ``"testclient"``) are kept as literals."""
    import ipaddress
    nets, literals = [], set()
    for tok in raw.split(","):
        tok = tok.strip()
        if not tok:
            continue
        try:
            nets.append(ipaddress.ip_network(tok, strict=False))
        except ValueError:
            literals.add(tok)
    return nets, literals


TRUSTED_PROXY_NETWORKS, TRUSTED_PROXY_LITERALS = _parse_trusted_proxies(settings.TRUSTED_PROXIES)
CLIENT_IP_HEADERS = [h.strip().lower() for h in settings.CLIENT_IP_HEADERS.split(",") if h.strip()]


def is_trusted_proxy(host: Optional[str]) -> bool:
    """True if ``host`` (a TCP peer or an X-Forwarded-For hop) is one of our own
    reverse proxies, whose forwarding headers may be believed."""
    if not host:
        return False
    if host in TRUSTED_PROXY_LITERALS:
        return True
    import ipaddress
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(ip in net for net in TRUSTED_PROXY_NETWORKS)


def client_ip(request) -> str:
    """Best-effort real client IP for an UNAUTHENTICATED request.

    Behind Cloudflare -> nginx -> uvicorn (bound to 127.0.0.1),
    ``request.client.host`` is always the proxy (127.0.0.1), so keying a per-IP
    limit on it collapses every visitor into one global bucket (5 bad logins
    would lock out the whole site). The forwarding headers carry the visitor —
    but a header is only as trustworthy as whoever set it, so:

    * headers are consulted ONLY when the TCP peer is a trusted proxy
      (``TRUSTED_PROXIES``); any other peer is keyed on its own socket address,
      whatever headers it sends;
    * headers are tried in ``CLIENT_IP_HEADERS`` order. Cloudflare rewrites
      ``CF-Connecting-IP`` on every proxied request, so it is preferred;
    * ``X-Forwarded-For`` is read right-to-left, skipping our own proxies — the
      leftmost entry is whatever the client chose to send and is never used
      unless nothing else remains.

    The origin still has to be reachable only through the proxy chain (firewall
    the box to Cloudflare's ranges, and have nginx set X-Real-IP/X-Forwarded-For
    from ``$remote_addr``); this function can't tell a Cloudflare edge from an
    attacker who found the origin IP and forged CF-Connecting-IP.
    """
    client = getattr(request, "client", None)
    peer = client.host if client and client.host else None
    if not peer:
        return "unknown"
    if not is_trusted_proxy(peer):
        return peer
    headers = request.headers
    for name in CLIENT_IP_HEADERS:
        raw = headers.get(name)
        if not raw or not raw.strip():
            continue
        if name == "x-forwarded-for":
            hops = [h.strip() for h in raw.split(",") if h.strip()]
            for hop in reversed(hops):
                if not is_trusted_proxy(hop):
                    return hop
            continue
        return raw.strip()
    return peer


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

# Unauthenticated resend of the verification email. The per-email cooldown
# (auth router) bounds mail to one address; this bounds one client's probing.
resend_verification_limiter = RateLimiter(max_attempts=10, window_seconds=900)

# GET /export/all builds a ZIP of the user's whole dataset (every trade, note
# and screenshot) — heavy disk + DB work per call. A user downloads it a couple
# of times; 10/hour still covers a few retries after a failed download.
data_export_limiter = RateLimiter(max_attempts=10, window_seconds=3600)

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
