"""Drawdown base in /trades/analytics.

The drawdown % is peak-to-trough of (deposited capital + cumulative net P&L).
The capital side must follow the same account scope as the trades, and an
account's deposit must only enter the base once that account actually starts
trading — otherwise a 200k account funded in September dilutes January's
drawdown five-fold.
"""

import pytest

from .test_analytics_deep import _create_trades, make_trade


def _dd_series(client, auth_headers, query=""):
    data = client.get(f"/api/trades/analytics{query}", headers=auth_headers).json()
    return data, [p["dd"] for p in data["streaks"]["drawdown_series"]]


def test_backtest_deposit_is_not_in_the_all_accounts_base(client, auth_headers, account):
    """Global scope excludes backtest trades, so it must exclude backtest
    deposits too: a 90k backtest account must not turn a 10% loss into 1%."""
    resp = client.post("/api/accounts/", json={
        "name": "BT", "initial_balance": 90000.0, "is_backtest": True,
    }, headers=auth_headers)
    assert resp.status_code in (200, 201), resp.text

    _create_trades(client, auth_headers, [
        make_trade(account["id"], "XAUUSD", "buy", 1900, 1890, 1.0, -1000.0, "2026-03-06T10:00:00"),
    ])

    data, dd = _dd_series(client, auth_headers)
    assert data["streaks"]["max_drawdown_pct"] == pytest.approx(10.0)
    assert dd == [10.0]
    assert data["initial_balance"] == pytest.approx(10000.0)


def test_account_deposit_enters_base_at_its_first_trade(client, auth_headers, account):
    """Account A (10k) loses 1k → 10% drawdown. Account B (40k) starts
    trading later: from then on the same 1k hole is 900/50k after B's +100,
    but the earlier point must stay at 10%, not be re-based to 2%."""
    resp = client.post("/api/accounts/", json={
        "name": "Second", "initial_balance": 40000.0, "currency": "USD",
    }, headers=auth_headers)
    second = resp.json()

    _create_trades(client, auth_headers, [
        make_trade(account["id"], "XAUUSD", "buy", 1900, 1890, 1.0, -1000.0, "2026-03-01T10:00:00"),
        make_trade(second["id"], "XAUUSD", "buy", 1900, 1901, 1.0, 100.0, "2026-03-02T10:00:00"),
    ])

    data, dd = _dd_series(client, auth_headers)
    assert dd == [10.0, 1.8]
    assert data["streaks"]["max_drawdown_pct"] == pytest.approx(10.0)
    assert data["initial_balance"] == pytest.approx(50000.0)


def test_no_deposit_means_no_percent_drawdown(client, auth_headers):
    """With no deposit on any in-scope account there is nothing to divide by.
    The old formula fell back to the cumulative-P&L peak and reported a 50 USD
    dip after a 100 USD win as a 50% drawdown."""
    resp = client.post("/api/accounts/", json={
        "name": "No deposit", "initial_balance": 0,
    }, headers=auth_headers)
    acc = resp.json()

    _create_trades(client, auth_headers, [
        make_trade(acc["id"], "BTCUSDT", "buy", 100, 101, 1.0, 100.0, "2026-03-01T10:00:00"),
        make_trade(acc["id"], "BTCUSDT", "buy", 100, 99, 1.0, -50.0, "2026-03-02T10:00:00"),
    ])

    data, dd = _dd_series(client, auth_headers, f"?account_id={acc['id']}")
    assert dd == [0, 0]
    assert data["streaks"]["max_drawdown_pct"] == 0
