import time

import pytest


def test_register_success(client):
    resp = client.post("/api/auth/register", json={
        "email": "new@test.com",
        "username": "newuser",
        "password": "pass1234",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["username"] == "newuser"
    assert data["email"] == "new@test.com"
    assert "id" in data


def test_register_duplicate_username(client):
    payload = {"email": "a@test.com", "username": "dup", "password": "pass1234"}
    client.post("/api/auth/register", json=payload)
    resp = client.post("/api/auth/register", json={**payload, "email": "b@test.com"})
    assert resp.status_code == 400


def test_register_duplicate_email(client):
    payload = {"email": "dup@test.com", "username": "user1", "password": "pass1234"}
    client.post("/api/auth/register", json=payload)
    resp = client.post("/api/auth/register", json={**payload, "username": "user2"})
    assert resp.status_code == 400


def test_login_success(client, registered_user):
    resp = client.post("/api/auth/login", json=registered_user)
    assert resp.status_code == 200
    # Session lives only in the httpOnly cookie — never echoed in the body.
    assert resp.cookies.get("access_token")
    assert "access_token" not in resp.json()


def test_login_wrong_password(client, registered_user):
    resp = client.post("/api/auth/login", json={**registered_user, "password": "wrong"})
    assert resp.status_code == 401


def test_get_me(client, auth_headers):
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["username"] == "trader"


def test_get_me_no_token(client):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


# ── cTrader token refresh on login ───────────────────────────────────────────
# These exercise `_refresh_ctrader_tokens_for_user` directly. The helper opens
# its own SessionLocal (the request session is closed by the time the worker
# thread runs in production), so we patch SessionLocal at the call site to
# point at the test sqlite engine.

import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from backend import ctrader_oauth
from backend.models import Account, User
from backend.routers import auth as auth_router

from .conftest import TestSession


@pytest.fixture(autouse=True)
def _reset_ctrader_locks():
    """Per-user refresh locks live in module-level state and survive across
    tests. Clear them between tests so a leaked lock from one test can't
    deadlock the next one."""
    auth_router._ctrader_refresh_locks.clear()
    yield


def _make_user_with_ctrader(
    refresh_token="rt_old",
    needs_reauth=False,
    is_active=True,
    expires_at=None,
    username="ct_user",
):
    """Create a user + cTrader account in the test DB, return their ids.
    Default `expires_at` is well past the debounce window, so the helper
    refreshes by default."""
    if expires_at is None:
        expires_at = datetime.now(timezone.utc) - timedelta(days=2)
    db = TestSession()
    try:
        user = User(
            email=f"{username}@test.com",
            username=username,
            hashed_password="x",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        acc = Account(
            user_id=user.id,
            name="cTrader test",
            initial_balance=10000.0,
            ctrader_account_id=12345,
            ctrader_access_token="at_old",
            ctrader_refresh_token=refresh_token,
            ctrader_token_expires_at=expires_at,
            ctrader_needs_reauth=needs_reauth,
            is_active=is_active,
        )
        db.add(acc)
        db.commit()
        db.refresh(acc)
        return user.id, acc.id
    finally:
        db.close()


def test_login_ctrader_refresh_rotates_tokens():
    user_id, acc_id = _make_user_with_ctrader(refresh_token="rt_old")
    new_bundle = ctrader_oauth.TokenBundle(
        access_token="at_new",
        refresh_token="rt_new",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token", return_value=new_bundle) as mock_refresh:
        auth_router._refresh_ctrader_tokens_for_user(user_id)

    mock_refresh.assert_called_once_with("rt_old")
    db = TestSession()
    try:
        acc = db.query(Account).get(acc_id)
        assert acc.ctrader_access_token == "at_new"
        assert acc.ctrader_refresh_token == "rt_new"
        assert acc.ctrader_needs_reauth is False
    finally:
        db.close()


def test_login_ctrader_refresh_marks_needs_reauth_on_failure():
    user_id, acc_id = _make_user_with_ctrader(refresh_token="rt_dead")
    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token",
                      side_effect=ctrader_oauth.NeedsReauthError("invalid_grant")):
        auth_router._refresh_ctrader_tokens_for_user(user_id)

    db = TestSession()
    try:
        acc = db.query(Account).get(acc_id)
        assert acc.ctrader_needs_reauth is True
        # Old tokens left in place — only the flag flips
        assert acc.ctrader_refresh_token == "rt_dead"
    finally:
        db.close()


def test_login_ctrader_refresh_skips_already_flagged_accounts():
    """Once an account is flagged needs_reauth, login refresh shouldn't keep
    poking Spotware on every login — the user has to reconnect via the UI."""
    user_id, _acc_id = _make_user_with_ctrader(needs_reauth=True)
    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token") as mock_refresh:
        auth_router._refresh_ctrader_tokens_for_user(user_id)
    mock_refresh.assert_not_called()


def test_login_ctrader_refresh_skips_inactive_accounts():
    user_id, _acc_id = _make_user_with_ctrader(is_active=False)
    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token") as mock_refresh:
        auth_router._refresh_ctrader_tokens_for_user(user_id)
    mock_refresh.assert_not_called()


def test_login_ctrader_refresh_skips_recently_refreshed_account():
    """Debounce — if expires_at is fresh (access token issued <22h ago), we
    should not call Spotware again. This caps refresh to ~once/day even if a
    user logs in every hour with a sliding cookie."""
    user_id, _acc_id = _make_user_with_ctrader(
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=45),
    )
    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token") as mock_refresh:
        auth_router._refresh_ctrader_tokens_for_user(user_id)
    mock_refresh.assert_not_called()


def test_login_ctrader_refresh_no_op_when_user_has_no_ctrader():
    """User without cTrader accounts → no network calls. This is the common
    case (most users on MT5/Binance/Bybit), so it has to be cheap."""
    db = TestSession()
    try:
        user = User(email="plain@test.com", username="plain_user", hashed_password="x")
        db.add(user)
        db.commit()
        db.refresh(user)
        user_id = user.id
    finally:
        db.close()

    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token") as mock_refresh:
        auth_router._refresh_ctrader_tokens_for_user(user_id)
    mock_refresh.assert_not_called()


def test_login_ctrader_refresh_continues_after_one_account_fails():
    """One account's refresh failure must not block the next account's refresh.
    The thread is fire-and-forget, but per-account isolation matters: a single
    revoked token shouldn't strand the user's other connected accounts."""
    db = TestSession()
    try:
        user = User(email="multi@test.com", username="multi_user", hashed_password="x")
        db.add(user)
        db.commit()
        db.refresh(user)
        user_id = user.id
        stale = datetime.now(timezone.utc) - timedelta(days=2)
        for i, rt in enumerate(("rt_dead", "rt_alive")):
            db.add(Account(
                user_id=user_id, name=f"acc-{rt}", initial_balance=1000.0,
                ctrader_account_id=10000 + i,
                ctrader_refresh_token=rt,
                ctrader_token_expires_at=stale,
            ))
        db.commit()
    finally:
        db.close()

    def fake_refresh(rt):
        if rt == "rt_dead":
            raise ctrader_oauth.NeedsReauthError("invalid_grant")
        return ctrader_oauth.TokenBundle(
            access_token="at_new", refresh_token="rt_alive_new",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )

    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token", side_effect=fake_refresh):
        auth_router._refresh_ctrader_tokens_for_user(user_id)

    db = TestSession()
    try:
        accs = db.query(Account).filter(Account.user_id == user_id).order_by(Account.id).all()
        dead, alive = accs[0], accs[1]
        assert dead.ctrader_needs_reauth is True
        assert alive.ctrader_needs_reauth is False
        assert alive.ctrader_refresh_token == "rt_alive_new"
    finally:
        db.close()


def test_concurrent_logins_refresh_only_once():
    """Two parallel logins for the same user must not both rotate the refresh
    token. The first one rotates and commits; the second acquires the lock,
    sees the now-fresh expires_at, and exits without calling Spotware. Without
    the lock-plus-debounce, the second thread would hit Spotware with the
    already-rotated RT and get NeedsReauthError, falsely flipping the flag."""
    user_id, acc_id = _make_user_with_ctrader(refresh_token="rt_v1")

    refresh_calls: list[str] = []
    refresh_lock = threading.Lock()

    def fake_refresh(rt):
        with refresh_lock:
            refresh_calls.append(rt)
        # Slow it down a bit so the second thread is guaranteed to be parked
        # waiting for the per-user lock when this returns.
        time.sleep(0.05)
        return ctrader_oauth.TokenBundle(
            access_token="at_v2", refresh_token="rt_v2",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )

    with patch.object(auth_router, "SessionLocal", TestSession), \
         patch.object(ctrader_oauth, "refresh_token", side_effect=fake_refresh):
        threads = [
            threading.Thread(target=auth_router._refresh_ctrader_tokens_for_user, args=(user_id,))
            for _ in range(2)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

    assert refresh_calls == ["rt_v1"], f"expected exactly one refresh, got {refresh_calls}"
    db = TestSession()
    try:
        acc = db.query(Account).get(acc_id)
        assert acc.ctrader_needs_reauth is False, "race must not falsely flag the account"
        assert acc.ctrader_refresh_token == "rt_v2"
    finally:
        db.close()


class _SyncThread:
    """Stub for threading.Thread that runs the target synchronously on .start().
    Lets wiring tests assert background-thread invocations without racing the
    real scheduler."""
    def __init__(self, target, args=(), daemon=False):
        self._target, self._args = target, args
    def start(self):
        self._target(*self._args)


def _patch_thread_isolated():
    """Replace `auth_router.threading` with a wrapper whose `.Thread` runs
    synchronously. Patches the module-local reference, NOT the global
    `threading` module — so other parts of the process keep the real Thread."""
    fake_threading = MagicMock(wraps=threading)
    fake_threading.Thread = _SyncThread
    return patch.object(auth_router, "threading", fake_threading)


def _user_id_by_username(username: str) -> int:
    db = TestSession()
    try:
        return db.query(User).filter(User.username == username).first().id
    finally:
        db.close()


def test_login_endpoint_starts_ctrader_refresh_thread(client, registered_user):
    """Wiring test — make sure /login actually fires the refresh helper for
    the just-authenticated user."""
    expected_user_id = _user_id_by_username(registered_user["username"])
    with patch.object(auth_router, "_refresh_ctrader_tokens_for_user") as mock_refresh, \
         _patch_thread_isolated():
        resp = client.post("/api/auth/login", json=registered_user)

    assert resp.status_code == 200
    mock_refresh.assert_called_once_with(expected_user_id)


def test_google_login_endpoint_starts_ctrader_refresh_thread(client, registered_user, monkeypatch):
    """Same wiring guarantee for /api/auth/google. The refresh helper must
    fire for users who sign in via Google OAuth too — they're the most likely
    cohort to leave their cTrader connection idle for weeks, since SSO users
    rarely think about credentials at all."""
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_ID", "fake-google-client")
    expected_user_id = _user_id_by_username(registered_user["username"])

    # The Google endpoint imports id_token lazily inside the handler, so we
    # patch the verifier at the import path it actually uses.
    fake_idinfo = {"email": "trader@test.com", "name": "Trader", "email_verified": True}
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=fake_idinfo), \
         patch.object(auth_router, "_refresh_ctrader_tokens_for_user") as mock_refresh, \
         _patch_thread_isolated():
        resp = client.post("/api/auth/google", json={"credential": "fake-id-token"})

    assert resp.status_code == 200, resp.text
    mock_refresh.assert_called_once_with(expected_user_id)


# ── Server-side Google OAuth redirect flow (ad-blocker-proof; no GIS SDK) ──────

def _config_google(monkeypatch, secret="fake-secret"):
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_ID", "fake-client-id")
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_SECRET", secret)
    monkeypatch.setattr(auth_router.settings, "GOOGLE_REDIRECT_URI",
                        "http://localhost:8000/api/auth/google/callback")


def test_google_start_redirects_to_google_and_sets_state(client, monkeypatch):
    from urllib.parse import urlparse, parse_qs
    _config_google(monkeypatch)
    client.cookies.clear()
    resp = client.get("/api/auth/google/start", follow_redirects=False)
    assert resp.status_code in (302, 307)
    loc = resp.headers["location"]
    assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth")
    qs = parse_qs(urlparse(loc).query)
    assert qs["client_id"] == ["fake-client-id"]
    assert qs["response_type"] == ["code"]
    assert qs["redirect_uri"] == ["http://localhost:8000/api/auth/google/callback"]
    assert "openid" in qs["scope"][0]
    # CSRF: the state in the URL must equal the value pinned in the cookie.
    state = qs["state"][0]
    assert client.cookies.get("g_oauth_state") == state


def test_google_start_not_configured_returns_503(client, monkeypatch):
    _config_google(monkeypatch, secret="")  # no client secret
    resp = client.get("/api/auth/google/start", follow_redirects=False)
    assert resp.status_code == 503


def _fake_token_response(id_token_value="fake-id-token"):
    m = MagicMock()
    m.json.return_value = {"id_token": id_token_value, "access_token": "ya29.x"}
    m.raise_for_status.return_value = None
    return m


def test_google_callback_creates_session_and_redirects(client, monkeypatch):
    _config_google(monkeypatch)
    client.cookies.clear()
    client.cookies.set("g_oauth_state", "state123")
    fake_idinfo = {"email": "gnew@test.com", "name": "G New", "email_verified": True}
    with patch("requests.post", return_value=_fake_token_response()), \
         patch("google.oauth2.id_token.verify_oauth2_token", return_value=fake_idinfo), \
         _patch_thread_isolated():
        resp = client.get(
            "/api/auth/google/callback",
            params={"code": "auth-code", "state": "state123"},
            follow_redirects=False,
        )
    assert resp.status_code in (302, 303, 307)
    assert resp.headers["location"].startswith(auth_router.settings.APP_URL)
    assert "/dashboard" in resp.headers["location"]
    # Auth cookie set → session established.
    assert client.cookies.get("access_token")
    # User auto-created.
    db = TestSession()
    try:
        assert db.query(User).filter(User.email == "gnew@test.com").first() is not None
    finally:
        db.close()


def test_google_callback_csrf_mismatch_redirects_to_login(client, monkeypatch):
    _config_google(monkeypatch)
    client.cookies.clear()
    client.cookies.set("g_oauth_state", "real-state")
    with patch("requests.post", return_value=_fake_token_response()) as mock_post, \
         patch("google.oauth2.id_token.verify_oauth2_token", return_value={"email": "x@test.com"}):
        resp = client.get(
            "/api/auth/google/callback",
            params={"code": "auth-code", "state": "FORGED-state"},
            follow_redirects=False,
        )
    assert resp.status_code in (302, 303, 307)
    assert "error" in resp.headers["location"]
    assert "/login" in resp.headers["location"]
    mock_post.assert_not_called()  # never exchange the code on a CSRF failure
    assert not client.cookies.get("access_token")


def test_google_callback_error_param_redirects_to_login(client, monkeypatch):
    _config_google(monkeypatch)
    client.cookies.clear()
    client.cookies.set("g_oauth_state", "state123")
    resp = client.get(
        "/api/auth/google/callback",
        params={"error": "access_denied", "state": "state123"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303, 307)
    assert "/login" in resp.headers["location"]
    assert not client.cookies.get("access_token")


def test_google_login_rejects_unverified_email(client, monkeypatch):
    """A Google id_token asserting email_verified=false must be rejected — else a
    Workspace/hosted-domain token could take over a password account by email."""
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_ID", "fake-google-client")
    idinfo = {"email": "victim@test.com", "name": "V", "email_verified": False}
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=idinfo), \
         _patch_thread_isolated():
        resp = client.post("/api/auth/google", json={"credential": "fake-id-token"})
    assert resp.status_code == 403, resp.text
    assert not client.cookies.get("access_token")
    db = TestSession()
    try:
        assert db.query(User).filter(User.email == "victim@test.com").first() is None
    finally:
        db.close()


def test_google_callback_rejects_unverified_email(client, monkeypatch):
    """Same gate on the redirect callback: an unverified email lands back on
    /login with no session and no account created."""
    _config_google(monkeypatch)
    client.cookies.clear()
    client.cookies.set("g_oauth_state", "state123")
    idinfo = {"email": "victim2@test.com", "name": "V2", "email_verified": False}
    with patch("requests.post", return_value=_fake_token_response()), \
         patch("google.oauth2.id_token.verify_oauth2_token", return_value=idinfo):
        resp = client.get(
            "/api/auth/google/callback",
            params={"code": "auth-code", "state": "state123"},
            follow_redirects=False,
        )
    assert resp.status_code in (302, 303, 307)
    assert "/login" in resp.headers["location"]
    assert "error" in resp.headers["location"]
    assert not client.cookies.get("access_token")
    db = TestSession()
    try:
        assert db.query(User).filter(User.email == "victim2@test.com").first() is None
    finally:
        db.close()
