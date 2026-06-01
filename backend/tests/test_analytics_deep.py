"""
Comprehensive tests for the /trades/analytics endpoint.
"""

import pytest


def make_trade(account_id, symbol, direction, entry, exit_p, lots, pnl, open_t, close_t=None):
    return {
        "account_id": account_id,
        "symbol": symbol,
        "direction": direction,
        "entry_price": entry,
        "exit_price": exit_p,
        "lots": lots,
        "profit_loss": pnl,
        "status": "closed",
        "open_time": open_t,
        "close_time": close_t or open_t.replace("T10:", "T14:"),
    }


def _create_trades(client, auth_headers, trades):
    """Helper to POST multiple trades and assert 201 for each."""
    for t in trades:
        resp = client.post("/api/trades/", json=t, headers=auth_headers)
        assert resp.status_code == 201, f"Failed to create trade: {resp.text}"


# ---------------------------------------------------------------------------
# Empty analytics
# ---------------------------------------------------------------------------

def test_no_trades_returns_all_zeros(client, auth_headers, account):
    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_trades"] == 0
    assert data["winning_trades"] == 0
    assert data["losing_trades"] == 0
    assert data["win_rate"] == 0
    assert data["total_profit_loss"] == 0
    assert data["profit_factor"] == 0
    assert data["equity_curve"] == []
    assert data["by_symbol"] == []
    assert data["time_stats"]["by_hour"] == []
    assert data["time_stats"]["by_day"] == []


# ---------------------------------------------------------------------------
# Mixed trades — helper to seed 6 trades
# ---------------------------------------------------------------------------

@pytest.fixture()
def mixed_trades(client, auth_headers, account):
    """Create 6 mixed trades and return (client, auth_headers, account_id)."""
    aid = account["id"]
    trades = [
        make_trade(aid, "XAUUSD", "buy",  1900.0, 1920.0, 1.0,  200.0,  "2026-03-06T10:00:00"),
        make_trade(aid, "XAUUSD", "sell", 1920.0, 1910.0, 1.0,  100.0,  "2026-03-07T11:00:00"),
        make_trade(aid, "BTCUSD", "buy",  40000,  39500,  0.5, -250.0,  "2026-03-08T12:00:00"),
        make_trade(aid, "EURUSD", "buy",  1.0800, 1.0850, 2.0,  100.0,  "2026-03-09T09:00:00"),
        make_trade(aid, "EURUSD", "sell", 1.0850, 1.0900, 1.0, -50.0,   "2026-03-10T14:00:00"),
        make_trade(aid, "BTCUSD", "sell", 41000,  40500,  0.5,  500.0,  "2026-03-10T08:00:00"),
    ]
    _create_trades(client, auth_headers, trades)
    return client, auth_headers, aid


def test_mixed_total_counts(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    assert data["total_trades"] == 6
    assert data["winning_trades"] == 4   # 200, 100, 100, 500
    assert data["losing_trades"] == 2    # -250, -50


def test_mixed_win_rate(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    # 4 / 6 * 100 = 66.67
    assert data["win_rate"] == pytest.approx(66.67, abs=0.01)


def test_mixed_profit_factor(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    # gross_profit = 200 + 100 + 100 + 500 = 900
    # gross_loss = 250 + 50 = 300  →  pf = 3.0
    assert data["profit_factor"] == pytest.approx(3.0, abs=0.01)


def test_all_wins_profit_factor_is_high_sentinel(client, auth_headers, account):
    """A strategy with only winning trades has zero gross loss; profit_factor must
    report the high sentinel (99.0, matching the combo/confluence convention), not
    0 — 0 is the worst possible value and renders a perfect account as failing."""
    aid = account["id"]
    trades = [
        make_trade(aid, "XAUUSD", "buy", 1900.0, 1920.0, 1.0, 200.0, "2026-03-06T10:00:00"),
        make_trade(aid, "EURUSD", "buy", 1.0800, 1.0850, 2.0, 100.0, "2026-03-09T09:00:00"),
    ]
    _create_trades(client, auth_headers, trades)
    data = client.get("/api/trades/analytics", headers=auth_headers).json()
    assert data["winning_trades"] == 2
    assert data["losing_trades"] == 0
    assert data["profit_factor"] == pytest.approx(99.0, abs=0.01)


def test_mixed_total_pnl(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    # 200 + 100 - 250 + 100 - 50 + 500 = 600
    assert data["total_profit_loss"] == pytest.approx(600.0, abs=0.01)


def test_mixed_best_and_worst(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    assert data["best_trade"] == pytest.approx(500.0, abs=0.01)
    assert data["worst_trade"] == pytest.approx(-250.0, abs=0.01)


def test_mixed_by_symbol(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    by_sym = {s["symbol"]: s["pl"] for s in data["by_symbol"]}
    assert "XAUUSD" in by_sym
    assert "BTCUSD" in by_sym
    assert "EURUSD" in by_sym
    assert by_sym["XAUUSD"] == pytest.approx(300.0, abs=0.01)   # 200 + 100
    assert by_sym["BTCUSD"] == pytest.approx(250.0, abs=0.01)   # -250 + 500
    assert by_sym["EURUSD"] == pytest.approx(50.0, abs=0.01)    # 100 - 50


def test_mixed_closed_pnls_populated(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    pnls = data["closed_pnls"]
    assert isinstance(pnls, list)
    assert len(pnls) == 6
    # Sum should match total_profit_loss to within rounding (trades close at
    # whole-dollar PnLs in this fixture).
    assert round(sum(pnls), 2) == round(data["total_profit_loss"], 2)


def test_mixed_pnl_heatmap_populated(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    heat = data["pnl_heatmap"]
    assert isinstance(heat, list)
    assert len(heat) >= 1
    cell = heat[0]
    assert set(cell.keys()) == {"day", "hour", "pnl", "count"}
    assert 0 <= cell["day"] <= 6
    assert 0 <= cell["hour"] <= 23
    total = sum(c["count"] for c in heat)
    assert total == 6  # every trade is placed in exactly one cell


def test_mixed_duration_perf_populated(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    perf = data["duration_perf"]
    assert isinstance(perf, list)
    assert len(perf) == 6
    for p in perf:
        assert set(p.keys()) == {"duration", "pnl", "win"}
        assert p["duration"] >= 1
        assert isinstance(p["win"], bool)


def test_mixed_equity_curve_populated(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    assert len(data["equity_curve"]) == 6
    # Last entry should sum to total P&L
    assert data["equity_curve"][-1]["equity"] == pytest.approx(600.0, abs=0.01)


def test_mixed_time_stats_populated(mixed_trades):
    client, headers, _ = mixed_trades
    data = client.get("/api/trades/analytics", headers=headers).json()
    assert len(data["time_stats"]["by_hour"]) > 0
    assert len(data["time_stats"]["by_day"]) > 0


# ---------------------------------------------------------------------------
# Symbol filter
# ---------------------------------------------------------------------------

def test_single_symbol_filter(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "XAUUSD", "buy", 1900, 1920, 1.0, 200.0, "2026-03-06T10:00:00"),
        make_trade(aid, "BTCUSD", "buy", 40000, 41000, 0.5, 500.0, "2026-03-07T10:00:00"),
        make_trade(aid, "EURUSD", "buy", 1.08, 1.09, 2.0, 200.0, "2026-03-08T10:00:00"),
    ])
    data = client.get("/api/trades/analytics?symbol=XAUUSD", headers=auth_headers).json()
    assert data["total_trades"] == 1
    assert data["total_profit_loss"] == pytest.approx(200.0, abs=0.01)
    assert len(data["by_symbol"]) == 1
    assert data["by_symbol"][0]["symbol"] == "XAUUSD"


def test_comma_separated_symbols(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "XAUUSD", "buy", 1900, 1920, 1.0, 200.0, "2026-03-06T10:00:00"),
        make_trade(aid, "BTCUSD", "buy", 40000, 41000, 0.5, 500.0, "2026-03-07T10:00:00"),
        make_trade(aid, "EURUSD", "buy", 1.08, 1.09, 2.0, 200.0, "2026-03-08T10:00:00"),
    ])
    data = client.get("/api/trades/analytics?symbol=XAUUSD,BTCUSD", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["total_profit_loss"] == pytest.approx(700.0, abs=0.01)
    symbols_returned = {s["symbol"] for s in data["by_symbol"]}
    assert symbols_returned == {"XAUUSD", "BTCUSD"}


# ---------------------------------------------------------------------------
# Date filter
# ---------------------------------------------------------------------------

def test_date_range_filter(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "XAUUSD", "buy", 1900, 1910, 1.0, 100.0, "2026-03-04T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1910, 1920, 1.0, 100.0, "2026-03-06T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1920, 1930, 1.0, 100.0, "2026-03-08T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1930, 1940, 1.0, 100.0, "2026-03-12T10:00:00"),
    ])
    data = client.get(
        "/api/trades/analytics?from_date=2026-03-05&to_date=2026-03-10",
        headers=auth_headers,
    ).json()
    # Only trades on 03-06 and 03-08 match
    assert data["total_trades"] == 2
    assert data["total_profit_loss"] == pytest.approx(200.0, abs=0.01)


def test_from_date_only(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "XAUUSD", "buy", 1900, 1910, 1.0, 100.0, "2026-03-04T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1910, 1920, 1.0, 100.0, "2026-03-06T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1920, 1930, 1.0, 100.0, "2026-03-08T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1930, 1940, 1.0, 100.0, "2026-03-12T10:00:00"),
    ])
    data = client.get(
        "/api/trades/analytics?from_date=2026-03-08",
        headers=auth_headers,
    ).json()
    # Trades on 03-08 and 03-12
    assert data["total_trades"] == 2


def test_to_date_only(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "XAUUSD", "buy", 1900, 1910, 1.0, 100.0, "2026-03-04T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1910, 1920, 1.0, 100.0, "2026-03-06T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1920, 1930, 1.0, 100.0, "2026-03-08T10:00:00"),
        make_trade(aid, "XAUUSD", "buy", 1930, 1940, 1.0, 100.0, "2026-03-12T10:00:00"),
    ])
    data = client.get(
        "/api/trades/analytics?to_date=2026-03-06",
        headers=auth_headers,
    ).json()
    # Trades on 03-04 and 03-06
    assert data["total_trades"] == 2


# ---------------------------------------------------------------------------
# Account filter
# ---------------------------------------------------------------------------

def test_account_filter(client, auth_headers, account):
    # Create a second account
    resp = client.post("/api/accounts/", json={
        "name": "Second Account",
        "initial_balance": 5000.0,
        "account_type": "demo",
        "currency": "USD",
    }, headers=auth_headers)
    account2 = resp.json()

    # Trades on account 1
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "XAUUSD", "buy", 1900, 1920, 1.0, 200.0, "2026-03-06T10:00:00"),
        make_trade(account["id"], "XAUUSD", "sell", 1920, 1910, 1.0, 100.0, "2026-03-07T10:00:00"),
    ])
    # Trade on account 2
    _create_trades(client, auth_headers, [
        make_trade(account2["id"], "BTCUSD", "buy", 40000, 41000, 0.5, 500.0, "2026-03-08T10:00:00"),
    ])

    # Filter by account 1
    data = client.get(
        f"/api/trades/analytics?account_id={account['id']}",
        headers=auth_headers,
    ).json()
    assert data["total_trades"] == 2
    assert data["total_profit_loss"] == pytest.approx(300.0, abs=0.01)

    # Filter by account 2
    data2 = client.get(
        f"/api/trades/analytics?account_id={account2['id']}",
        headers=auth_headers,
    ).json()
    assert data2["total_trades"] == 1
    assert data2["total_profit_loss"] == pytest.approx(500.0, abs=0.01)

    # No filter — all 3 trades
    data_all = client.get("/api/trades/analytics", headers=auth_headers).json()
    assert data_all["total_trades"] == 3


# ---------------------------------------------------------------------------
# Long / Short breakdown
# ---------------------------------------------------------------------------

def test_long_short_breakdown(client, auth_headers, account):
    trades = [
        # Longs (buy): 2 wins, 1 loss
        make_trade(account["id"], "XAUUSD", "buy", 1900, 1920, 1.0,  200.0,  "2026-03-06T10:00:00"),
        make_trade(account["id"], "XAUUSD", "buy", 1920, 1930, 1.0,  100.0,  "2026-03-07T10:00:00"),
        make_trade(account["id"], "XAUUSD", "buy", 1930, 1910, 1.0, -200.0,  "2026-03-08T10:00:00"),
        # Shorts (sell): 1 win, 2 losses
        make_trade(account["id"], "XAUUSD", "sell", 1920, 1910, 1.0,  100.0,  "2026-03-09T10:00:00"),
        make_trade(account["id"], "XAUUSD", "sell", 1910, 1920, 1.0, -100.0,  "2026-03-10T10:00:00"),
        make_trade(account["id"], "XAUUSD", "sell", 1930, 1940, 1.0, -100.0,  "2026-03-11T10:00:00"),
    ]
    _create_trades(client, auth_headers, trades)

    data = client.get("/api/trades/analytics", headers=auth_headers).json()
    ls = data["long_short"]

    # Long: 2 wins / 3 total = 66.7%
    assert ls["long_win_rate"] == pytest.approx(66.7, abs=0.1)
    # Long PnL: 200 + 100 - 200 = 100
    assert ls["long_pnl"] == pytest.approx(100.0, abs=0.01)

    # Short: 1 win / 3 total = 33.3%
    assert ls["short_win_rate"] == pytest.approx(33.3, abs=0.1)
    # Short PnL: 100 - 100 - 100 = -100
    assert ls["short_pnl"] == pytest.approx(-100.0, abs=0.01)


# ---------------------------------------------------------------------------
# Net P&L (commission/swap) — regression for the abs()-fees bug
# ---------------------------------------------------------------------------

def test_analytics_subtracts_commission_and_swap(client, auth_headers, account):
    """Every aggregate must reflect commission + swap. Locks down the abs()
    regression where Bybit/Binance fees were stored positive and analytics
    summed gross profit_loss without subtracting fees."""
    aid = account["id"]
    # Two trades that flip win→loss when fees are applied.
    #   gross  +10, commission  -3, swap  -2   →  net +5  (still a win)
    #   gross  +10, commission  -8, swap  -5   →  net -3  (FLIPS to loss)
    #   gross  -20, commission  -2, swap   0   →  net -22 (still a loss)
    trades = [
        {**make_trade(aid, "EURUSD", "buy",  1.10, 1.11, 1.0,  10.0, "2026-04-01T10:00:00"),
         "commission": -3.0, "swap": -2.0},
        {**make_trade(aid, "EURUSD", "buy",  1.10, 1.11, 1.0,  10.0, "2026-04-02T10:00:00"),
         "commission": -8.0, "swap": -5.0},
        {**make_trade(aid, "EURUSD", "sell", 1.10, 1.12, 1.0, -20.0, "2026-04-03T10:00:00"),
         "commission": -2.0, "swap":  0.0},
    ]
    _create_trades(client, auth_headers, trades)

    data = client.get("/api/trades/analytics", headers=auth_headers).json()

    # Net totals: (10-3-2) + (10-8-5) + (-20-2-0) = 5 + (-3) + (-22) = -20
    assert data["total_profit_loss"] == pytest.approx(-20.0, abs=0.01)
    # Win/loss classification uses NET, so trade #2 is a loss (gross +10, net -3)
    assert data["winning_trades"] == 1
    assert data["losing_trades"] == 2
    # Best = 5 (net), not 10 (gross). Worst = -22 (net), not -20 (gross).
    assert data["best_trade"] == pytest.approx(5.0, abs=0.01)
    assert data["worst_trade"] == pytest.approx(-22.0, abs=0.01)
    # Equity curve final point is the net total
    assert data["equity_curve"][-1]["equity"] == pytest.approx(-20.0, abs=0.01)


def test_trade_out_exposes_net_pnl(client, auth_headers, account):
    """TradeOut.net_pnl must equal profit_loss + commission + swap."""
    aid = account["id"]
    payload = {**make_trade(aid, "BTCUSD", "buy", 30000, 31000, 0.1, 100.0,
                             "2026-04-04T10:00:00"),
               "commission": -7.5, "swap": -2.5}
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert resp.status_code == 201
    body = resp.json()
    assert body["profit_loss"] == pytest.approx(100.0)
    assert body["net_pnl"] == pytest.approx(90.0)


def test_net_pnl_null_for_open_trade(client, auth_headers, account):
    """net_pnl must be None when profit_loss is None (open trade)."""
    aid = account["id"]
    payload = {
        "account_id": aid,
        "symbol": "EURUSD",
        "direction": "buy",
        "entry_price": 1.10,
        "lots": 1.0,
        "status": "open",
        "open_time": "2026-04-05T10:00:00",
        "commission": -1.0,
    }
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert resp.status_code == 201
    assert resp.json()["net_pnl"] is None


# ---------------------------------------------------------------------------
# Break-even threshold filter
# ---------------------------------------------------------------------------

def test_breakeven_threshold_zero_is_noop(client, auth_headers, account):
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "buy", 1.10, 1.11, 1, 3.0,  "2026-01-02T10:00:00"),
        make_trade(account["id"], "EURUSD", "buy", 1.10, 1.09, 1, -4.0, "2026-01-03T10:00:00"),
        make_trade(account["id"], "EURUSD", "buy", 1.10, 1.20, 1, 100.0, "2026-01-04T10:00:00"),
    ])
    baseline = client.get("/api/trades/analytics", headers=auth_headers).json()
    with_zero = client.get("/api/trades/analytics?breakeven_threshold=0", headers=auth_headers).json()
    assert baseline["total_trades"] == with_zero["total_trades"] == 3
    assert baseline["win_rate"] == with_zero["win_rate"]
    assert with_zero["pnl_filter_excluded_count"] == 0


def test_breakeven_threshold_excludes_small_trades(client, auth_headers, account):
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "buy",  1.10, 1.11, 1,   3.0, "2026-01-02T10:00:00"),  # excluded
        make_trade(account["id"], "EURUSD", "buy",  1.10, 1.09, 1,  -4.0, "2026-01-03T10:00:00"),  # excluded
        make_trade(account["id"], "EURUSD", "buy",  1.10, 1.20, 1,  10.0, "2026-01-04T10:00:00"),  # win
        make_trade(account["id"], "EURUSD", "sell", 1.10, 1.15, 1, -20.0, "2026-01-05T10:00:00"),  # loss
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=5", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["winning_trades"] == 1
    assert data["losing_trades"] == 1
    assert data["win_rate"] == 50.0
    assert data["pnl_filter_excluded_count"] == 2
    assert data["total_profit_loss"] == -10.0


def test_breakeven_threshold_propagates_to_downstream_aggregates(client, auth_headers, account):
    """The single pnl_filter condition must propagate to by_symbol and time_stats too."""
    aid = account["id"]
    _create_trades(client, auth_headers, [
        # Two EURUSD trades, both noise — should leave EURUSD with 0 trades in by_symbol
        make_trade(aid, "EURUSD", "buy",  1.10, 1.101, 1,   2.0, "2026-01-02T10:00:00"),
        make_trade(aid, "EURUSD", "buy",  1.10, 1.099, 1,  -3.0, "2026-01-03T11:00:00"),
        # Two BTCUSD trades, both real — should be the only symbol left
        make_trade(aid, "BTCUSD", "buy", 40000, 41000, 0.5,  500.0, "2026-01-04T10:00:00"),
        make_trade(aid, "BTCUSD", "sell", 41000, 40500, 0.5, 250.0, "2026-01-05T11:00:00"),
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=10", headers=auth_headers).json()
    # by_symbol must not include EURUSD
    symbols = {row["symbol"]: row for row in (data["by_symbol"] or [])}
    assert set(symbols.keys()) == {"BTCUSD"}, f"EURUSD leaked into by_symbol: {symbols}"
    assert symbols["BTCUSD"]["pl"] == 750.0
    # time_stats.by_hour must reflect only the 2 BTCUSD trades, not 4
    hour_trades_total = sum(h["trades"] for h in (data["time_stats"]["by_hour"] or []))
    assert hour_trades_total == 2


def test_breakeven_threshold_empty_after_filter(client, auth_headers, account):
    """All trades fall inside the band → empty branch still returns excluded count."""
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "buy", 1.10, 1.101, 1,  2.0, "2026-01-02T10:00:00"),
        make_trade(account["id"], "EURUSD", "buy", 1.10, 1.099, 1, -3.0, "2026-01-03T10:00:00"),
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=100", headers=auth_headers).json()
    assert data["total_trades"] == 0
    assert data["winning_trades"] == 0
    assert data["losing_trades"] == 0
    assert data["pnl_filter_excluded_count"] == 2


def test_breakeven_threshold_boundary_value_included(client, auth_headers, account):
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "buy",  1.10, 1.11, 1,  5.0,  "2026-01-02T10:00:00"),  # exactly +5 → kept
        make_trade(account["id"], "EURUSD", "sell", 1.10, 1.15, 1, -5.0,  "2026-01-03T10:00:00"),  # exactly -5 → kept
        make_trade(account["id"], "EURUSD", "buy",  1.10, 1.11, 1,  4.99, "2026-01-04T10:00:00"),  # excluded
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=5", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["pnl_filter_excluded_count"] == 1


def test_breakeven_threshold_negative_treated_as_disabled(client, auth_headers, account):
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "buy", 1.10, 1.11, 1, 3.0,  "2026-01-02T10:00:00"),
        make_trade(account["id"], "EURUSD", "buy", 1.10, 1.09, 1, -4.0, "2026-01-03T10:00:00"),
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=-10", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["pnl_filter_excluded_count"] == 0


# ---------------------------------------------------------------------------
# PnL filter — new modes (min_pnl, max_pnl, range)
# ---------------------------------------------------------------------------

def test_min_pnl_excludes_losers_and_small_winners(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "EURUSD", "buy",  1.10, 1.11, 1,   5.0, "2026-01-02T10:00:00"),  # excluded (small win)
        make_trade(aid, "EURUSD", "buy",  1.10, 1.20, 1,  15.0, "2026-01-03T10:00:00"),  # kept
        make_trade(aid, "EURUSD", "sell", 1.10, 1.15, 1, -20.0, "2026-01-04T10:00:00"),  # excluded (loser)
    ])
    data = client.get("/api/trades/analytics?min_pnl=10", headers=auth_headers).json()
    assert data["total_trades"] == 1
    assert data["winning_trades"] == 1
    assert data["losing_trades"] == 0
    assert data["pnl_filter_excluded_count"] == 2
    assert data["total_profit_loss"] == 15.0


def test_max_pnl_excludes_winners_and_small_losers(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "EURUSD", "buy",  1.10, 1.20, 1,  50.0, "2026-01-02T10:00:00"),  # excluded (winner)
        make_trade(aid, "EURUSD", "sell", 1.10, 1.11, 1,  -5.0, "2026-01-03T10:00:00"),  # excluded (small loss)
        make_trade(aid, "EURUSD", "sell", 1.10, 1.15, 1, -15.0, "2026-01-04T10:00:00"),  # kept
    ])
    data = client.get("/api/trades/analytics?max_pnl=-10", headers=auth_headers).json()
    assert data["total_trades"] == 1
    assert data["winning_trades"] == 0
    assert data["losing_trades"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["total_profit_loss"] == -15.0


def test_pnl_range_keeps_trades_in_window(client, auth_headers, account):
    aid = account["id"]
    _create_trades(client, auth_headers, [
        make_trade(aid, "EURUSD", "buy",  1.10, 1.11, 1,   3.0, "2026-01-02T10:00:00"),  # excluded (below)
        make_trade(aid, "EURUSD", "buy",  1.10, 1.15, 1,  10.0, "2026-01-03T10:00:00"),  # kept
        make_trade(aid, "EURUSD", "buy",  1.10, 1.20, 1, 100.0, "2026-01-04T10:00:00"),  # excluded (above)
    ])
    data = client.get("/api/trades/analytics?min_pnl=5&max_pnl=50", headers=auth_headers).json()
    assert data["total_trades"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["total_profit_loss"] == 10.0


def test_min_pnl_propagates_to_downstream_aggregates(client, auth_headers, account):
    """min_pnl=10 should filter by_symbol the same way it filters headline stats."""
    aid = account["id"]
    _create_trades(client, auth_headers, [
        # EURUSD: both trades below threshold → symbol should disappear
        make_trade(aid, "EURUSD", "buy", 1.10, 1.101, 1,  2.0, "2026-01-02T10:00:00"),
        make_trade(aid, "EURUSD", "buy", 1.10, 1.099, 1, -3.0, "2026-01-03T10:00:00"),
        # BTCUSD: both above threshold → should remain
        make_trade(aid, "BTCUSD", "buy",  40000, 41000, 0.5, 500.0, "2026-01-04T10:00:00"),
        make_trade(aid, "BTCUSD", "sell", 41000, 40500, 0.5, 250.0, "2026-01-05T10:00:00"),
    ])
    data = client.get("/api/trades/analytics?min_pnl=10", headers=auth_headers).json()
    symbols = {row["symbol"]: row for row in (data["by_symbol"] or [])}
    assert set(symbols.keys()) == {"BTCUSD"}, f"EURUSD leaked into by_symbol: {symbols}"
    assert symbols["BTCUSD"]["pl"] == 750.0


def test_analytics_csv_account_scope(client, auth_headers, account):
    """analytics?account_id=A,B aggregates over both accounts only."""
    aid = account["id"]
    resp = client.post(
        "/api/accounts/",
        json={"name": "Second", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    aid2 = resp.json()["id"]
    resp = client.post(
        "/api/accounts/",
        json={"name": "Third", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    aid3 = resp.json()["id"]

    _create_trades(client, auth_headers, [
        make_trade(aid,  "EURUSD", "buy", 1.10, 1.20, 1, 100.0, "2026-01-02T10:00:00"),
        make_trade(aid2, "EURUSD", "buy", 1.10, 1.20, 1,  50.0, "2026-01-03T10:00:00"),
        make_trade(aid3, "EURUSD", "buy", 1.10, 1.20, 1, 999.0, "2026-01-04T10:00:00"),
    ])

    data = client.get(f"/api/trades/analytics?account_id={aid},{aid2}", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["total_profit_loss"] == 150.0
