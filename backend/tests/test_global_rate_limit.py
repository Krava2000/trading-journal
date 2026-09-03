"""Global per-user rate-limit backstop (GlobalRateLimitMiddleware).

The middleware caps how many requests a single authenticated session can make
across ALL endpoints, on top of the strict per-endpoint limiters. It must:
  1. 429 an authenticated client once it exceeds the per-user ceiling;
  2. NOT touch anonymous traffic (those are bounded by the auth IP-limiters).

We shrink ``max_attempts`` for the test instead of firing 600 real requests.
"""
from backend.rate_limit import global_user_limiter


def test_global_limit_429s_authenticated_user(client, auth_headers):
    orig = global_user_limiter.max_attempts
    global_user_limiter.max_attempts = 5
    global_user_limiter._attempts.clear()
    try:
        # Up to the ceiling: authenticated requests pass.
        for _ in range(5):
            r = client.get("/api/accounts/", headers=auth_headers)
            assert r.status_code == 200, r.text
        # One past the ceiling: the backstop trips with a Retry-After.
        r = client.get("/api/accounts/", headers=auth_headers)
        assert r.status_code == 429
        assert r.headers.get("Retry-After")
    finally:
        global_user_limiter.max_attempts = orig
        global_user_limiter._attempts.clear()


def test_global_limit_ignores_anonymous(client):
    """No session token -> the backstop never counts the request (the route's
    own auth returns 401), so anonymous callers can't be 429'd by it."""
    orig = global_user_limiter.max_attempts
    global_user_limiter.max_attempts = 3
    global_user_limiter._attempts.clear()
    try:
        for _ in range(6):
            r = client.get("/api/accounts/")  # unauthenticated
            assert r.status_code == 401  # 401, never 429 from the global backstop
    finally:
        global_user_limiter.max_attempts = orig
        global_user_limiter._attempts.clear()


def test_global_limit_keys_shared_demo_per_ip(client):
    """All public-demo visitors authenticate as the SAME token sub, so a per-sub
    key would let concurrent visitors 429 each other. The demo identity is
    therefore keyed per client IP: visitors on different IPs never share a
    bucket, but ONE visitor is still bounded (the demo login is not a
    limit-free anonymous channel)."""
    orig = global_user_limiter.max_attempts
    global_user_limiter.max_attempts = 3
    global_user_limiter._attempts.clear()
    try:
        ip_a = {"X-Forwarded-For": "198.51.100.1"}
        ip_b = {"X-Forwarded-For": "198.51.100.2"}
        assert client.post("/api/auth/demo", headers=ip_a).status_code == 200  # sets demo session
        codes = [client.get("/api/accounts/", headers=ip_a).status_code for _ in range(6)]
        assert 429 in codes, codes
        # A visitor on another IP is unaffected by the first one's flood.
        assert client.get("/api/accounts/", headers=ip_b).status_code == 200
    finally:
        global_user_limiter.max_attempts = orig
        global_user_limiter._attempts.clear()
