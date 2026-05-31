"""_ensure_mt5_ready: post-login account-identity guard.

login() can report success without actually switching to the requested
account (stale attach / broker hiccup). Without an identity check the sync
would fetch and cross-attribute another account's deals. These tests mock the
injected ``mt5`` module object (the function takes it as a parameter).
"""
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from backend.mt5_sync import _ensure_mt5_ready, _verify_account


def _mt5_mock(account_login):
    m = MagicMock()
    m.initialize.return_value = True
    m.terminal_info.return_value = SimpleNamespace(connected=True)
    m.login.return_value = True
    m.account_info.return_value = SimpleNamespace(login=account_login)
    m.last_error.return_value = (0, "ok")
    return m


def test_verify_account_matches():
    m = MagicMock()
    m.account_info.return_value = SimpleNamespace(login=12345)
    assert _verify_account(m, 12345, "acc") is True


def test_verify_account_mismatch():
    m = MagicMock()
    m.account_info.return_value = SimpleNamespace(login=99999)
    assert _verify_account(m, 12345, "acc") is False


def test_verify_account_none():
    m = MagicMock()
    m.account_info.return_value = None
    assert _verify_account(m, 12345, "acc") is False


def test_ensure_ready_happy_path_attempt1():
    # Terminal up + connected, login OK, account matches → ready on attempt 1.
    m = _mt5_mock(account_login=12345)
    assert _ensure_mt5_ready(m, 12345, "pw", "Broker-Server", "acc") is True
    m.account_info.assert_called()  # identity was verified


@patch("backend.mt5_sync._kill_mt5")
@patch("time.sleep", lambda *_a, **_k: None)
def test_ensure_ready_blocks_wrong_account(_kill):
    # login() always reports success but the terminal is on the WRONG account.
    # Attempt 1's guard fails → restart → attempt 2's guard fails too → False.
    m = _mt5_mock(account_login=99999)  # never the requested 12345
    assert _ensure_mt5_ready(m, 12345, "pw", "Broker-Server", "acc") is False
