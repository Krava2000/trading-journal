"""Regression tests for the 2026-09-03 security audit fixes
(docs/security-audit-2026-09-03.md). Each test pins one closed finding so a
refactor can't silently reopen it.
"""
from datetime import timedelta
from unittest.mock import patch

from backend import mt5_sync
from backend.auth import create_access_token
from backend.models import User, Tag
from backend.rate_limit import demo_login_limiter
from backend.tests.conftest import TestSession
from backend.tests.test_auth import _patch_thread_isolated
from backend.routers import auth as auth_router


def _user_by_username(username: str) -> User:
    db = TestSession()
    try:
        u = db.query(User).filter(User.username == username).first()
        db.expunge(u)
        return u
    finally:
        db.close()


def _set_user(username: str, **fields) -> None:
    db = TestSession()
    try:
        u = db.query(User).filter(User.username == username).first()
        for k, v in fields.items():
            setattr(u, k, v)
        db.commit()
    finally:
        db.close()


def _demo_session(client):
    r = client.post("/api/auth/demo")
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.cookies['access_token']}"}


# ─── #3: is_active enforced ──────────────────────────────────────────────────

def test_login_rejects_deactivated_user(client, registered_user):
    _set_user("trader", is_active=False)
    r = client.post("/api/auth/login", json=registered_user)
    assert r.status_code == 403, r.text
    assert not client.cookies.get("access_token")


def test_deactivated_user_session_is_rejected(client, auth_headers):
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 200
    _set_user("trader", is_active=False)
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 401


def test_admin_deactivation_kills_live_session(client, admin_headers, auth_headers):
    client.cookies.clear()
    uid = client.get("/api/admin/users?search=trader", headers=admin_headers).json()["items"][0]["id"]
    r = client.patch(f"/api/admin/users/{uid}", json={"is_active": False}, headers=admin_headers)
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 401
    # Re-enabling requires a fresh login; the old token stays dead.
    client.patch(f"/api/admin/users/{uid}", json={"is_active": True}, headers=admin_headers)
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 401
    r = client.post("/api/auth/login", json={"username": "trader", "password": "secret123"})
    assert r.status_code == 200


def test_google_login_rejects_deactivated_user(client, registered_user, monkeypatch):
    _set_user("trader", is_active=False, is_verified=True)
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_ID", "fake-google-client")
    idinfo = {"email": "trader@test.com", "name": "T", "email_verified": True}
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=idinfo), \
         _patch_thread_isolated():
        r = client.post("/api/auth/google", json={"credential": "fake-id-token"})
    assert r.status_code == 403, r.text
    assert not client.cookies.get("access_token")


# ─── #10: password-reset token is dead once the password changed ─────────────

def test_reset_token_cannot_be_replayed(client, registered_user):
    token = create_access_token({"sub": "trader", "type": "reset"}, timedelta(hours=1))
    r = client.post("/api/auth/reset-password", json={"token": token, "password": "newpass123"})
    assert r.status_code == 200, r.text
    # Second use of the same link must fail even though it hasn't expired.
    r = client.post("/api/auth/reset-password", json={"token": token, "password": "evilpass123"})
    assert r.status_code == 400, r.text
    assert client.post("/api/auth/login", json={"username": "trader", "password": "newpass123"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "trader", "password": "evilpass123"}).status_code == 401


# ─── #2: Google sign-in into a never-verified password account ───────────────

def test_google_login_into_unverified_account_rotates_password(client, registered_user, monkeypatch):
    """Attacker pre-registers victim@… with their own password (email never
    verified). When the real owner later signs in with Google, the stale
    password must stop working and the account becomes verified."""
    assert _user_by_username("trader").is_verified is False
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_ID", "fake-google-client")
    idinfo = {"email": "trader@test.com", "name": "T", "email_verified": True}
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=idinfo), \
         _patch_thread_isolated():
        r = client.post("/api/auth/google", json={"credential": "fake-id-token"})
    assert r.status_code == 200, r.text
    google_headers = {"Authorization": f"Bearer {r.cookies['access_token']}"}
    assert client.get("/api/auth/me", headers=google_headers).status_code == 200

    u = _user_by_username("trader")
    assert u.is_verified is True
    assert u.password_changed_at is not None
    # The pre-registered password no longer opens the account.
    r = client.post("/api/auth/login", json=registered_user)
    assert r.status_code == 401, r.text


def test_google_login_into_verified_account_keeps_password(client, registered_user, monkeypatch):
    _set_user("trader", is_verified=True)
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_ID", "fake-google-client")
    idinfo = {"email": "trader@test.com", "name": "T", "email_verified": True}
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=idinfo), \
         _patch_thread_isolated():
        r = client.post("/api/auth/google", json={"credential": "fake-id-token"})
    assert r.status_code == 200, r.text
    assert client.post("/api/auth/login", json=registered_user).status_code == 200


# ─── #4: the shared demo identity is no longer a limit-free write channel ───

def test_demo_cannot_change_settings_or_spam(client):
    demo = _demo_session(client)
    assert client.patch("/api/auth/me", json={"base_currency": "EUR"}, headers=demo).status_code == 403
    assert client.post("/api/auth/feature-request", json={"title": "x", "description": "y"}, headers=demo).status_code == 403
    assert client.post("/api/tags/", json={"name": "spam"}, headers=demo).status_code == 403
    assert client.post("/api/billing/checkout", json={"plan": "pro"}, headers=demo).status_code == 403
    assert client.post("/api/billing/portal", headers=demo).status_code == 403
    # /billing/sync is called by the billing page on load — must not error for demo.
    r = client.post("/api/billing/sync", headers=demo)
    assert r.status_code == 200
    assert r.json()["plan"] in ("free", "pro")


def test_demo_login_rate_limited_per_ip(client):
    orig = demo_login_limiter.max_attempts
    demo_login_limiter.max_attempts = 2
    demo_login_limiter._attempts.clear()
    try:
        ip_a = {"X-Forwarded-For": "203.0.113.10"}
        ip_b = {"X-Forwarded-For": "203.0.113.11"}
        assert client.post("/api/auth/demo", headers=ip_a).status_code == 200
        assert client.post("/api/auth/demo", headers=ip_a).status_code == 200
        assert client.post("/api/auth/demo", headers=ip_a).status_code == 429
        # Another visitor is unaffected.
        assert client.post("/api/auth/demo", headers=ip_b).status_code == 200
    finally:
        demo_login_limiter.max_attempts = orig
        demo_login_limiter._attempts.clear()


def test_heavy_reads_for_demo_are_rate_limited(client):
    from backend.rate_limit import heavy_read_limiter
    demo = _demo_session(client)
    orig = heavy_read_limiter.max_attempts
    heavy_read_limiter.max_attempts = 1
    heavy_read_limiter._attempts.clear()
    try:
        assert client.get("/api/trades/analytics", headers=demo).status_code == 200
        assert client.get("/api/trades/analytics", headers=demo).status_code == 429
    finally:
        heavy_read_limiter.max_attempts = orig
        heavy_read_limiter._attempts.clear()


def test_preview_csv_is_rate_limited(client, auth_headers):
    from backend.rate_limit import preview_limiter
    orig = preview_limiter.max_attempts
    preview_limiter.max_attempts = 1
    preview_limiter._attempts.clear()
    try:
        files = {"file": ("t.csv", b"a,b,c\n1,2,3\n", "text/csv")}
        assert client.post("/api/trades/preview-csv", files=files, headers=auth_headers).status_code == 200
        files = {"file": ("t.csv", b"a,b,c\n1,2,3\n", "text/csv")}
        assert client.post("/api/trades/preview-csv", files=files, headers=auth_headers).status_code == 429
    finally:
        preview_limiter.max_attempts = orig
        preview_limiter._attempts.clear()


# ─── #16: cookie-less POSTs reject cross-site form submissions ───────────────

def test_demo_login_rejects_cross_site_origin(client):
    r = client.post("/api/auth/demo", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert not client.cookies.get("access_token")
    r = client.post("/api/auth/demo", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 200


def test_logout_rejects_cross_site_origin(client, auth_headers):
    r = client.post("/api/auth/logout", headers={**auth_headers, "Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/auth/logout", headers={**auth_headers, "Origin": "http://localhost:3000"})
    assert r.status_code == 200


# ─── #13: admin cannot turn the shared demo identity into an admin ──────────

def test_admin_cannot_promote_demo_user(client, admin_headers):
    client.post("/api/auth/demo")
    client.cookies.clear()
    uid = client.get("/api/admin/users?search=demo", headers=admin_headers).json()["items"][0]["id"]
    r = client.patch(f"/api/admin/users/{uid}", json={"is_admin": True}, headers=admin_headers)
    assert r.status_code == 400, r.text
    assert _user_by_username("demo").is_admin is False


# ─── #9: sync status shows only the requester's own accounts/errors ─────────

def test_sync_status_hides_other_users_details(client, auth_headers):
    from backend import bybit_sync, binance_sync, ctrader_sync

    me = _user_by_username("trader")
    # The status dicts are process-global and other test modules leave them in
    # whatever state their last sync ended in — pin every engine to a known
    # idle state so the assertions below only see what this test sets.
    idle = {"state": "idle", "error": None, "current_account": None,
            "accounts_done": 0, "accounts_total": 0, "user_id": None}
    originals = {m: dict(m.sync_status) for m in (mt5_sync, bybit_sync, binance_sync)}
    try:
        for m in (bybit_sync, binance_sync):
            m.sync_status.clear()
            m.sync_status.update(idle)
        mt5_sync.sync_status.clear()
        mt5_sync.sync_status.update({
            **idle, "state": "syncing", "user_id": me.id + 1000,
            "current_account": "Someone else's FTMO", "accounts_total": 1,
            "error": {"code": "mt5_auth_failed", "message": "nope"},
            "account_errors": {424242: {"code": "mt5_auth_failed", "message": "nope"}},
        })
        with patch.object(ctrader_sync, "get_status", return_value=dict(idle)):
            data = client.get("/api/accounts/sync-status", headers=auth_headers).json()
            assert data["current_account"] is None
            assert data["account_errors"] == {}
            assert data["error"] is None
            assert data["state"] == "syncing"  # the shared terminal IS busy

            mt5_sync.sync_status.update({"user_id": me.id})
            data = client.get("/api/accounts/sync-status", headers=auth_headers).json()
            assert data["current_account"] == "Someone else's FTMO"
            assert data["error"]["code"] == "mt5_auth_failed"
            # account_errors are additionally filtered to accounts the requester owns
            assert data["account_errors"] == {}
    finally:
        for m, orig in originals.items():
            m.sync_status.clear()
            m.sync_status.update(orig)


# ─── #12: legacy global tags are not deletable by arbitrary users ───────────

def test_global_tag_cannot_be_deleted_by_user(client, auth_headers):
    db = TestSession()
    try:
        tag = Tag(name="legacy-global", color="#000", user_id=None)
        db.add(tag)
        db.commit()
        tag_id = tag.id
    finally:
        db.close()
    assert client.delete(f"/api/tags/{tag_id}", headers=auth_headers).status_code == 404
    db = TestSession()
    try:
        assert db.query(Tag).filter(Tag.id == tag_id).first() is not None
    finally:
        db.close()


# ─── #20 / #26: input validation ─────────────────────────────────────────────

def test_journal_date_path_validated(client, auth_headers):
    r = client.put("/api/journal/not-a-date", json={"date": "x", "content": "hi", "mood": 3}, headers=auth_headers)
    assert r.status_code == 422
    assert client.get("/api/journal/../../etc", headers=auth_headers).status_code in (404, 422)
    assert client.get("/api/journal/", params={"month": "2026-3"}, headers=auth_headers).status_code == 422
    assert client.get("/api/journal/", params={"month": "2026-03"}, headers=auth_headers).status_code == 200


def test_import_query_params_bounded(client, auth_headers):
    acc = client.post("/api/accounts/", json={"name": "Imp", "initial_balance": 1.0}, headers=auth_headers).json()["id"]
    files = {"file": ("t.csv", b"a,b,c\n", "text/csv")}
    r = client.post(f"/api/trades/import-csv?account_id={acc}&tz_offset=99", files=files, headers=auth_headers)
    assert r.status_code == 422
    files = {"file": ("t.csv", b"a,b,c\n", "text/csv")}
    r = client.post(f"/api/trades/import-csv?account_id={acc}&currency={'X' * 40}", files=files, headers=auth_headers)
    assert r.status_code == 422


# ─── #15 / #11: response hardening ───────────────────────────────────────────

def test_api_responses_carry_nosniff(client):
    r = client.get("/health")
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_ctrader_callback_posts_to_app_origin_only():
    from backend.routers.ctrader_oauth import _callback_html
    from backend.config import settings
    html = _callback_html({"ok": True})
    assert "'*'" not in html
    assert settings.APP_URL.rstrip("/") in html


# ─── #17: the JWT is never echoed in a response body ─────────────────────────

def test_session_token_only_in_cookie(client, registered_user):
    r = client.post("/api/auth/login", json=registered_user)
    assert r.status_code == 200
    assert r.cookies.get("access_token")
    assert "access_token" not in r.text
    client.cookies.clear()
    r = client.post("/api/auth/demo")
    assert r.status_code == 200
    assert "access_token" not in r.text
    assert r.cookies.get("access_token")


# ─── #14: the unauthenticated internal notify route is gone ─────────────────

def test_internal_notify_route_removed(client):
    r = client.post("/internal/notify", json={"user_id": 1}, headers={"x-internal-key": "anything"})
    assert r.status_code in (404, 405)
