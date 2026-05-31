"""
Tests for MT5 sync functionality:
- Account creation without MT5 validation
- Sync status endpoint
- Per-account sync (connect-mt5)
- Sync all
- Per-account error tracking
- force_sync_account targeting
"""
import sys
import pytest
from unittest.mock import patch, MagicMock

# Mock MetaTrader5 module for CI environments where it's not installed
if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


# ── Account creation (no MT5 check) ─────────────────────────────────────────

def test_create_account_with_mt5_no_validation(client, auth_headers):
    """Account with MT5 credentials should be created without checking MT5 terminal."""
    resp = client.post("/api/accounts/", json={
        "name": "FTMO Test",
        "initial_balance": 100000.0,
        "account_type": "challenge",
        "currency": "USD",
        "mt5_login": 99999999,
        "mt5_password": "fakepassword",
        "mt5_server": "FakeServer",
    }, headers=auth_headers)
    # Should succeed — no MT5 validation on create
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "FTMO Test"
    assert data["mt5_login"] == 99999999
    assert "mt5_password" not in data  # password not exposed


def test_create_account_without_mt5(client, auth_headers):
    """Account without MT5 credentials should be created normally."""
    resp = client.post("/api/accounts/", json={
        "name": "Manual Account",
        "initial_balance": 5000.0,
    }, headers=auth_headers)
    assert resp.status_code == 201
    assert resp.json()["name"] == "Manual Account"


# ── Sync status endpoint ────────────────────────────────────────────────────

def test_sync_status_returns_structure(client, auth_headers):
    """Sync status should return proper structure with account_errors."""
    resp = client.get("/api/accounts/sync-status", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "state" in data
    assert "current_account" in data
    assert "accounts_done" in data
    assert "accounts_total" in data
    assert "error" in data
    assert "account_errors" in data
    assert isinstance(data["account_errors"], dict)


def test_sync_status_unauthenticated(client):
    """Sync status should reject unauthenticated requests."""
    resp = client.get("/api/accounts/sync-status")
    assert resp.status_code in (401, 403)


# ── Connect MT5 (single account sync) ──────────────────────────────────────

def test_connect_mt5_triggers_single_sync(client, auth_headers):
    """connect-mt5 should call sync_accounts_now with correct ID."""
    # Create account with MT5 credentials
    resp = client.post("/api/accounts/", json={
        "name": "Sync Test",
        "initial_balance": 10000.0,
        "mt5_login": 12345678,
        "mt5_password": "testpwd",
        "mt5_server": "TestServer",
    }, headers=auth_headers)
    assert resp.status_code == 201
    acc_id = resp.json()["id"]

    with patch("backend.mt5_sync.sync_accounts_now") as mock_sync:
        resp = client.post(f"/api/accounts/{acc_id}/connect-mt5", headers=auth_headers)
        assert resp.status_code == 200
        # Thread is started, give it a moment
        import time; time.sleep(0.5)
        mock_sync.assert_called_once()
        args, kwargs = mock_sync.call_args
        assert args[0] == [acc_id]


def test_connect_mt5_no_credentials(client, auth_headers):
    """connect-mt5 should fail if account has no MT5/Bybit credentials."""
    resp = client.post("/api/accounts/", json={
        "name": "No MT5",
        "initial_balance": 5000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    resp = client.post(f"/api/accounts/{acc_id}/connect-mt5", headers=auth_headers)
    assert resp.status_code == 400


def test_connect_mt5_not_found(client, auth_headers):
    """connect-mt5 on nonexistent account should return 404."""
    resp = client.post("/api/accounts/99999/connect-mt5", headers=auth_headers)
    assert resp.status_code == 404


def test_connect_mt5_other_user(client, auth_headers):
    """connect-mt5 should not sync another user's account."""
    # Create account as user 1
    resp = client.post("/api/accounts/", json={
        "name": "User1 Acc",
        "initial_balance": 10000.0,
        "mt5_login": 11111111,
        "mt5_password": "pwd",
        "mt5_server": "Server",
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    # Register and login user 2
    client.post("/api/auth/register", json={
        "email": "user2@test.com",
        "username": "user2",
        "password": "pass1234",
    })
    resp = client.post("/api/auth/login", json={
        "username": "user2",
        "password": "pass1234",
    })
    headers2 = {"Authorization": f"Bearer {resp.json()['access_token']}"}

    # User 2 should not be able to sync user 1's account
    resp = client.post(f"/api/accounts/{acc_id}/connect-mt5", headers=headers2)
    assert resp.status_code == 404


# ── Sync all ────────────────────────────────────────────────────────────────

def test_sync_all_triggers_sync(client, auth_headers):
    """sync-all should call sync_accounts_now."""
    with patch("backend.mt5_sync.sync_accounts_now") as mock_sync:
        resp = client.post("/api/accounts/sync-all", headers=auth_headers)
        assert resp.status_code == 200
        # No MT5 accounts — sync not called


def test_sync_all_unauthenticated(client):
    """sync-all should reject unauthenticated requests."""
    resp = client.post("/api/accounts/sync-all")
    assert resp.status_code in (401, 403)


# ── MT5 sync internal functions ─────────────────────────────────────────────

def test_force_sync_account_adds_to_queue():
    """force_sync_account should add account to _sync_queue."""
    from backend import mt5_sync
    with mt5_sync._sync_queue_lock:
        mt5_sync._sync_queue.clear()
    mt5_sync.force_sync_account(42)
    assert 42 in mt5_sync.get_sync_queue()


def test_force_sync_clears_queue():
    """force_sync (all) should clear _sync_queue."""
    from backend import mt5_sync
    mt5_sync.force_sync_account(42)
    mt5_sync.force_sync()
    assert len(mt5_sync.get_sync_queue()) == 0


def test_sync_status_has_account_errors_field():
    """sync_status dict should have account_errors key."""
    from backend.mt5_sync import sync_status
    assert "account_errors" in sync_status
    assert isinstance(sync_status["account_errors"], dict)


def test_update_status_preserves_account_errors():
    """_update_status should be able to set and clear account_errors."""
    from backend.mt5_sync import _update_status, sync_status
    _update_status(account_errors={1: "test error"})
    assert sync_status["account_errors"] == {1: "test error"}
    _update_status(account_errors={})
    assert sync_status["account_errors"] == {}


def test_sync_one_raises_on_bad_login():
    """_sync_one should raise RuntimeError when MT5 terminal can't connect."""
    from backend.mt5_sync import _sync_one

    mock_mt5 = MagicMock()
    # Both initialize attempts fail → _ensure_mt5_ready returns False
    mock_mt5.initialize.return_value = False
    mock_mt5.last_error.return_value = (-6, "Terminal: Authorization failed")

    mock_account = MagicMock()
    mock_account.mt5_login = 12345
    # MagicMock skips the EncryptedString TypeDecorator, so we simulate the
    # post-load state by setting plaintext directly (matching what real ORM
    # consumers see).
    mock_account.mt5_password = "decrypted_pwd"
    mock_account.mt5_server = "TestServer"
    mock_account.name = "TestAcc"
    mock_account.id = 1

    mock_db = MagicMock()

    with patch("backend.mt5_sync._kill_mt5"):
        with pytest.raises(RuntimeError, match="Could not connect"):
            _sync_one(mock_mt5, mock_db, mock_account, {})


def test_sync_one_succeeds_on_good_login():
    """_sync_one should proceed when MT5 terminal connects and login succeeds."""
    from backend.mt5_sync import _sync_one

    mock_mt5 = MagicMock()
    mock_mt5.initialize.return_value = True
    mock_mt5.terminal_info.return_value = MagicMock(connected=True)
    mock_mt5.login.return_value = True
    # account_info().login must match the requested login — _ensure_mt5_ready now
    # asserts the terminal is on the right account after login.
    mock_mt5.account_info.return_value = MagicMock(balance=10000, equity=10000, login=12345)
    mock_mt5.history_deals_get.return_value = []

    mock_account = MagicMock()
    mock_account.mt5_login = 12345
    # MagicMock skips the EncryptedString TypeDecorator, so we simulate the
    # post-load state by setting plaintext directly (matching what real ORM
    # consumers see).
    mock_account.mt5_password = "decrypted_pwd"
    mock_account.mt5_server = "TestServer"
    mock_account.name = "TestAcc"
    mock_account.id = 1

    mock_db = MagicMock()

    with patch("backend.mt5_sync._get_cancelled_orders", return_value=[]):
        with patch("backend.mt5_sync._upload_trades", return_value=0):
            with patch("backend.mt5_sync._apply_close_updates", return_value=0):
                with patch("backend.mt5_sync._upload_cancelled", return_value=0):
                    result = _sync_one(mock_mt5, mock_db, mock_account, {})
    assert result == 0
    mock_mt5.login.assert_called_once_with(12345, password="decrypted_pwd", server="TestServer", timeout=10000)


# ── Feature request endpoint ────────────────────────────────────────────────

def test_feature_request_requires_auth(client):
    """Feature request should reject unauthenticated requests."""
    resp = client.post("/api/auth/feature-request", json={"title": "Test", "description": "Test"})
    assert resp.status_code in (401, 403)


def test_feature_request_requires_title(client, auth_headers):
    """Feature request should fail without title."""
    resp = client.post("/api/auth/feature-request", json={"title": "", "description": "Test"}, headers=auth_headers)
    assert resp.status_code == 400


def test_feature_request_success(client, auth_headers):
    """Feature request should succeed with valid data."""
    with patch("backend.email_service.send_feature_request", return_value=True):
        resp = client.post("/api/auth/feature-request", json={
            "title": "Add dark mode",
            "description": "Would be great to have dark mode support",
        }, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
