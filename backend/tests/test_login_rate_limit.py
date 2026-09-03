"""Login / registration rate limiting.

Two properties this guards:
1. The limiter keys on the REAL client IP recovered from proxy headers
   (Cloudflare/nginx), not ``request.client.host`` — otherwise behind the
   reverse proxy every request looks like 127.0.0.1 and the per-IP limit
   collapses into one global throttle (5 bad logins lock out the whole site).
2. Failed logins are ALSO throttled per-account, so a distributed brute-force
   of one account (many IPs) is caught; a successful login clears that counter.
"""
from starlette.datastructures import Headers

from backend.rate_limit import client_ip


class _Req:
    """Minimal stand-in for a starlette Request for client_ip unit tests."""

    def __init__(self, headers=None, host="127.0.0.1"):
        # Default peer is loopback = nginx, i.e. a trusted proxy whose headers count.
        self.headers = Headers(headers or {})
        self.client = type("C", (), {"host": host})() if host else None


# ── client_ip header precedence (peer = trusted proxy) ───────────────────────


def test_client_ip_prefers_cf_connecting_ip():
    r = _Req({"cf-connecting-ip": "1.2.3.4", "x-forwarded-for": "5.6.7.8", "x-real-ip": "9.9.9.9"})
    assert client_ip(r) == "1.2.3.4"


def test_client_ip_xff_takes_rightmost_untrusted_hop():
    """nginx appends $remote_addr on the RIGHT ($proxy_add_x_forwarded_for); the
    leftmost entry is whatever the client sent and must never win."""
    r = _Req({"x-forwarded-for": "6.6.6.6, 203.0.113.9, 127.0.0.1"})
    assert client_ip(r) == "203.0.113.9"


def test_client_ip_xff_skips_all_trusted_proxies():
    from backend import rate_limit
    import ipaddress
    rate_limit.TRUSTED_PROXY_NETWORKS.append(ipaddress.ip_network("10.0.0.0/8"))
    try:
        r = _Req({"x-forwarded-for": "1.2.3.4, 10.0.0.1, 127.0.0.1"})
        assert client_ip(r) == "1.2.3.4"
    finally:
        rate_limit.TRUSTED_PROXY_NETWORKS.pop()


def test_client_ip_prefers_xff_over_x_real_ip():
    r = _Req({"x-forwarded-for": "1.2.3.4", "x-real-ip": "9.9.9.9"})
    assert client_ip(r) == "1.2.3.4"


def test_client_ip_uses_x_real_ip_next():
    r = _Req({"x-real-ip": "1.2.3.4"})
    assert client_ip(r) == "1.2.3.4"


def test_client_ip_falls_back_to_socket_peer():
    r = _Req({}, host="203.0.113.7")
    assert client_ip(r) == "203.0.113.7"


def test_client_ip_ignores_headers_from_untrusted_peer():
    """A client that reaches uvicorn without going through our proxy can send
    any header it likes — none of them may move it into another IP's bucket."""
    r = _Req({"cf-connecting-ip": "1.2.3.4", "x-forwarded-for": "5.6.7.8", "x-real-ip": "9.9.9.9"},
             host="203.0.113.50")
    assert client_ip(r) == "203.0.113.50"


def test_trusted_proxy_accepts_cidr_and_literal():
    from backend.rate_limit import is_trusted_proxy
    assert is_trusted_proxy("127.0.0.1")
    assert is_trusted_proxy("::1")
    assert is_trusted_proxy("testclient")  # registered by conftest
    assert not is_trusted_proxy("8.8.8.8")
    assert not is_trusted_proxy("not-an-ip")
    assert not is_trusted_proxy(None)


def test_client_ip_unknown_when_no_peer():
    r = _Req({}, host=None)
    assert client_ip(r) == "unknown"


# ── integration: per-IP is not global, per-account across IPs ─────────────────


def _login(client, username, password, ip):
    return client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"CF-Connecting-IP": ip},
    )


def test_per_ip_limit_is_not_global(client, registered_user):
    """One IP burning its login budget must not lock out a different IP."""
    # Vary the username so the per-account throttle doesn't trip first.
    for i in range(6):
        _login(client, f"ghost{i}", "wrong", "1.1.1.1")
    assert _login(client, "ghost-x", "wrong", "1.1.1.1").status_code == 429

    # A different IP still has its own budget (was a global throttle before).
    assert _login(client, "trader", "secret123", "2.2.2.2").status_code == 200


def test_per_account_limit_across_ips(client, registered_user):
    """Distributed brute-force of one account (each attempt a fresh IP) is
    throttled by the per-account counter even though no single IP is hot."""
    for i in range(11):
        _login(client, "trader", "wrong", f"10.0.0.{i}")
    assert _login(client, "trader", "wrong", "8.8.8.8").status_code == 429


def test_successful_login_clears_account_counter(client, registered_user):
    """A success resets the per-account failure counter."""
    for i in range(9):
        assert _login(client, "trader", "wrong", f"172.16.0.{i}").status_code == 401
    assert _login(client, "trader", "secret123", "172.16.0.99").status_code == 200
    # Counter cleared — a fresh batch of failures isn't immediately 429.
    for i in range(3):
        assert _login(client, "trader", "wrong", f"192.168.1.{i}").status_code == 401
