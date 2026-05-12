"""Tests for the historical_refresh daemon's gating logic.

We don't drive a full cycle (that would hit Dukascopy). The valuable test
is the cheap precondition: ``_any_backtest_account_exists`` returns False
on an empty DB and True after one is created.
"""
from backend.tests.conftest import TestSession
from backend import historical_refresh as hr


def test_no_backtest_accounts_returns_false(client):
    # ``client`` fixture brings up the test DB + dependency override but
    # doesn't create any accounts. The check should be False.
    assert hr._any_backtest_account_exists(session_factory=TestSession) is False


def test_one_backtest_account_returns_true(client, auth_headers):
    """After creating a backtest account, the check flips to True."""
    resp = client.post("/api/accounts/", json={
        "name": "BT", "initial_balance": 1000.0, "is_backtest": True,
    }, headers=auth_headers)
    assert resp.status_code == 201
    assert hr._any_backtest_account_exists(session_factory=TestSession) is True


def test_real_accounts_only_returns_false(client, auth_headers):
    """A regular (non-backtest) account doesn't trigger the daemon."""
    resp = client.post("/api/accounts/", json={
        "name": "Real", "initial_balance": 1000.0, "is_backtest": False,
    }, headers=auth_headers)
    assert resp.status_code == 201
    assert hr._any_backtest_account_exists(session_factory=TestSession) is False
