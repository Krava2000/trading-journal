"""
Tests for Binance sync functionality:
- Account creation with Binance credentials
- Connect-binance endpoint
- Binance sync in sync-all
- SL/TP order matching logic
- Trade upload with SL/TP fields
- Futures trade fetching and grouping
"""
import sys
import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone, timedelta

# Mock MetaTrader5 for CI
if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def _window_user_trades(fills):
    """Build a futures_account_trades side_effect that honours the real API
    contract the sync relies on: a chunk fetch by startTime/endTime, then
    fromId pagination (ascending by id, max 1000 per page)."""
    ordered = sorted(fills, key=lambda f: (f["time"], f.get("id", 0)))

    def _mock(**kw):
        if "fromId" in kw:
            sel = [f for f in ordered if f.get("id", 0) >= kw["fromId"]]
        else:
            st = kw.get("startTime", 0)
            et = kw.get("endTime", float("inf"))
            sel = [f for f in ordered if st <= f["time"] <= et]
        return sel[:1000]

    return _mock


# ── Net-position segment reconstruction (pure) ────────────────────────────

def _f(t, side, qty, _id=0):
    return {"time": t, "side": side, "qty": qty, "id": _id}


def test_reconstruct_segments_simple_round_trip():
    from backend.binance_sync import _reconstruct_segments
    segs = _reconstruct_segments([_f(10, "BUY", 1.0, 1), _f(20, "SELL", 1.0, 2)])
    assert segs == [{"open_ms": 10, "close_ms": 20}]


def test_reconstruct_segments_scale_in_and_out_is_one_position():
    from backend.binance_sync import _reconstruct_segments
    segs = _reconstruct_segments([
        _f(10, "BUY", 1.0, 1), _f(15, "BUY", 1.0, 2),
        _f(20, "SELL", 1.0, 3), _f(25, "SELL", 1.0, 4),
    ])
    assert segs == [{"open_ms": 10, "close_ms": 25}]


def test_reconstruct_segments_two_sequential_positions():
    from backend.binance_sync import _reconstruct_segments
    segs = _reconstruct_segments([
        _f(10, "BUY", 1.0, 1), _f(20, "SELL", 1.0, 2),
        _f(30, "BUY", 1.0, 3), _f(40, "SELL", 1.0, 4),
    ])
    assert segs == [{"open_ms": 10, "close_ms": 20}, {"open_ms": 30, "close_ms": 40}]


def test_reconstruct_segments_reversal_closes_then_opens():
    from backend.binance_sync import _reconstruct_segments
    # long 1 opened @10, then SELL 2 @20 closes the long and opens a short 1.
    segs = _reconstruct_segments([_f(10, "BUY", 1.0, 1), _f(20, "SELL", 2.0, 2)])
    assert segs == [{"open_ms": 10, "close_ms": 20}]  # short stays open → no second close


def test_reconstruct_segments_dangling_close_yields_no_segment():
    from backend.binance_sync import _reconstruct_segments
    # A closing fill for a position opened before the swept window → can't pair.
    segs = _reconstruct_segments([_f(20, "SELL", 1.0, 1)])
    assert segs == []


def test_reconstruct_segments_sorts_by_time():
    from backend.binance_sync import _reconstruct_segments
    segs = _reconstruct_segments([_f(20, "SELL", 1.0, 2), _f(10, "BUY", 1.0, 1)])
    assert segs == [{"open_ms": 10, "close_ms": 20}]


# ── Account creation with Binance credentials ─────────────────────────────

def test_create_account_with_binance(client, auth_headers):
    """Account with Binance API credentials should be created, keys encrypted."""
    resp = client.post("/api/accounts/", json={
        "name": "Binance Futures",
        "initial_balance": 10000.0,
        "binance_api_key": "test_api_key_1234567890",
        "binance_api_secret": "test_secret_key_1234567890",
        "binance_testnet": False,
    }, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Binance Futures"
    # API key should be masked (first 4 + **** + last 4)
    assert data["binance_api_key"].startswith("test")
    assert "****" in data["binance_api_key"]
    # Secret should not be exposed
    assert "binance_api_secret" not in data


def test_create_account_binance_testnet(client, auth_headers):
    """Binance testnet flag should be stored correctly."""
    resp = client.post("/api/accounts/", json={
        "name": "Binance Testnet",
        "initial_balance": 5000.0,
        "binance_api_key": "testnet_key_12345678",
        "binance_api_secret": "testnet_secret_12345678",
        "binance_testnet": True,
    }, headers=auth_headers)
    assert resp.status_code == 201
    assert resp.json()["binance_testnet"] is True


# ── Connect-binance endpoint ──────────────────────────────────────────────

def test_connect_binance_triggers_sync(client, auth_headers):
    """connect-binance should start a background sync thread."""
    resp = client.post("/api/accounts/", json={
        "name": "Binance Sync Test",
        "initial_balance": 10000.0,
        "binance_api_key": "api_key_for_sync_test",
        "binance_api_secret": "api_secret_for_sync_test",
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    with patch("backend.binance_sync.sync_accounts_now") as mock_sync:
        resp = client.post(f"/api/accounts/{acc_id}/connect-binance?days=30", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        import time; time.sleep(0.5)
        mock_sync.assert_called_once_with([acc_id], 30)


def test_connect_binance_no_credentials(client, auth_headers):
    """connect-binance should fail if account has no Binance credentials."""
    resp = client.post("/api/accounts/", json={
        "name": "No Binance",
        "initial_balance": 5000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    resp = client.post(f"/api/accounts/{acc_id}/connect-binance", headers=auth_headers)
    assert resp.status_code == 400


def test_connect_binance_not_found(client, auth_headers):
    """connect-binance on nonexistent account should return 404."""
    resp = client.post("/api/accounts/99999/connect-binance", headers=auth_headers)
    assert resp.status_code == 404


def test_connect_binance_other_user(client, auth_headers):
    """connect-binance should not sync another user's account."""
    resp = client.post("/api/accounts/", json={
        "name": "User1 Binance",
        "initial_balance": 10000.0,
        "binance_api_key": "user1_key_12345678",
        "binance_api_secret": "user1_secret_12345678",
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    # Register and login user 2
    client.post("/api/auth/register", json={
        "email": "binance_user2@test.com",
        "username": "binance_user2",
        "password": "pass1234",
    })
    resp = client.post("/api/auth/login", json={
        "username": "binance_user2",
        "password": "pass1234",
    })
    headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}

    resp = client.post(f"/api/accounts/{acc_id}/connect-binance", headers=headers2)
    assert resp.status_code == 404


def test_connect_binance_days_clamped(client, auth_headers):
    """Days parameter should be clamped to 7-735 range."""
    resp = client.post("/api/accounts/", json={
        "name": "Binance Clamp",
        "initial_balance": 10000.0,
        "binance_api_key": "clamp_key_1234567890",
        "binance_api_secret": "clamp_secret_1234567890",
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    with patch("backend.binance_sync.sync_accounts_now") as mock_sync:
        # days=1 should be clamped to 7
        resp = client.post(f"/api/accounts/{acc_id}/connect-binance?days=1", headers=auth_headers)
        assert resp.status_code == 200
        import time; time.sleep(0.5)
        mock_sync.assert_called_once_with([acc_id], 7)

    with patch("backend.binance_sync.sync_accounts_now") as mock_sync:
        # days=9999 should be clamped to 735
        resp = client.post(f"/api/accounts/{acc_id}/connect-binance?days=9999", headers=auth_headers)
        assert resp.status_code == 200
        import time; time.sleep(0.5)
        mock_sync.assert_called_once_with([acc_id], 735)


# ── Sync-all includes Binance ─────────────────────────────────────────────

def test_sync_all_includes_binance(client, auth_headers):
    """sync-all with a Binance account should return success and trigger sync."""
    resp = client.post("/api/accounts/", json={
        "name": "Binance SyncAll",
        "initial_balance": 10000.0,
        "binance_api_key": "syncall_key_12345678",
        "binance_api_secret": "syncall_secret_12345678",
    }, headers=auth_headers)
    assert resp.status_code == 201

    # Verify the Binance account is queryable with non-null keys
    from backend.tests.conftest import TestSession
    from backend.models import Account
    db = TestSession()
    accs = db.query(Account).filter(
        Account.binance_api_key.isnot(None),
        Account.binance_api_secret.isnot(None),
        Account.is_active == True,
    ).all()
    assert len(accs) >= 1, "Binance account should be in DB with encrypted keys"
    db.close()

    # Sync-all should succeed (binance sync runs in background thread)
    with patch("backend.binance_sync.sync_accounts_now"):
        resp = client.post("/api/accounts/sync-all", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["ok"] is True


# ── SL/TP matching logic ─────────────────────────────────────────────────

def test_match_sl_tp_empty_orders():
    """No orders -> no SL/TP."""
    from backend.binance_sync import _match_sl_tp
    sl, tp = _match_sl_tp("BTCUSDT", 1700000000000, "buy", [])
    assert sl is None
    assert tp is None


def test_match_sl_tp_long_trade():
    """Long trade should match SELL-side SL/TP orders."""
    from backend.binance_sync import _match_sl_tp
    orders = [
        {"type": "STOP_MARKET", "stopPrice": 60000.0, "side": "SELL", "time": 1700000000000, "matched": False},
        {"type": "TAKE_PROFIT_MARKET", "stopPrice": 80000.0, "side": "SELL", "time": 1700000000000, "matched": False},
    ]
    sl, tp = _match_sl_tp("BTCUSDT", 1700000060000, "buy", orders)
    assert sl == 60000.0
    assert tp == 80000.0
    assert orders[0]["matched"] is True
    assert orders[1]["matched"] is True


def test_match_sl_tp_short_trade():
    """Short trade should match BUY-side SL/TP orders."""
    from backend.binance_sync import _match_sl_tp
    orders = [
        {"type": "STOP_MARKET", "stopPrice": 80000.0, "side": "BUY", "time": 1700000000000, "matched": False},
        {"type": "TAKE_PROFIT_MARKET", "stopPrice": 60000.0, "side": "BUY", "time": 1700000000000, "matched": False},
    ]
    sl, tp = _match_sl_tp("BTCUSDT", 1700000060000, "sell", orders)
    assert sl == 80000.0
    assert tp == 60000.0


def test_match_sl_tp_wrong_side_ignored():
    """Orders with wrong side should not match."""
    from backend.binance_sync import _match_sl_tp
    orders = [
        # BUY-side orders should NOT match a long (buy) trade
        {"type": "STOP_MARKET", "stopPrice": 60000.0, "side": "BUY", "time": 1700000000000, "matched": False},
        {"type": "TAKE_PROFIT_MARKET", "stopPrice": 80000.0, "side": "BUY", "time": 1700000000000, "matched": False},
    ]
    sl, tp = _match_sl_tp("BTCUSDT", 1700000060000, "buy", orders)
    assert sl is None
    assert tp is None


def test_match_sl_tp_future_orders_ignored():
    """Orders created after trade close should not match."""
    from backend.binance_sync import _match_sl_tp
    orders = [
        # Created 2 minutes after close
        {"type": "STOP_MARKET", "stopPrice": 60000.0, "side": "SELL", "time": 1700000180000, "matched": False},
    ]
    sl, tp = _match_sl_tp("BTCUSDT", 1700000000000, "buy", orders)
    assert sl is None


def test_match_sl_tp_already_matched_skipped():
    """Already matched orders should not be reused."""
    from backend.binance_sync import _match_sl_tp
    orders = [
        {"type": "STOP_MARKET", "stopPrice": 60000.0, "side": "SELL", "time": 1700000000000, "matched": True},
        {"type": "STOP_MARKET", "stopPrice": 65000.0, "side": "SELL", "time": 1700000010000, "matched": False},
    ]
    sl, tp = _match_sl_tp("BTCUSDT", 1700000060000, "buy", orders)
    assert sl == 65000.0  # Second one matched (first was already used)


def test_match_sl_tp_picks_most_recent():
    """Should pick the most recent unmatched order (closest to trade close)."""
    from backend.binance_sync import _match_sl_tp
    orders = [
        {"type": "STOP_MARKET", "stopPrice": 58000.0, "side": "SELL", "time": 1700000000000, "matched": False},
        {"type": "STOP_MARKET", "stopPrice": 60000.0, "side": "SELL", "time": 1700000030000, "matched": False},
    ]
    sl, tp = _match_sl_tp("BTCUSDT", 1700000060000, "buy", orders)
    assert sl == 60000.0  # Most recent one


# ── Upload trades with SL/TP ─────────────────────────────────────────────

def test_upload_trades_includes_sl_tp(client, auth_headers):
    """_upload_trades should store stop_loss and take_profit."""
    resp = client.post("/api/accounts/", json={
        "name": "Upload SL/TP Test",
        "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    from backend.binance_sync import _upload_trades
    from backend.tests.conftest import TestSession

    db = TestSession()
    trades = [{
        "symbol": "BTCUSDT",
        "direction": "buy",
        "status": "closed",
        "entry_price": 65000.0,
        "exit_price": 66000.0,
        "lots": 1.0,
        "profit_loss": 1000.0,
        "commission": 10.0,
        "swap": 0.0,
        "stop_loss": 63000.0,
        "take_profit": 68000.0,
        "open_time": datetime(2026, 3, 15, tzinfo=timezone.utc),
        "close_time": datetime(2026, 3, 15, tzinfo=timezone.utc),
        "binance_trade_id": "f_inc_test_sl_tp_1",
    }]
    new_count = _upload_trades(db, acc_id, trades)
    assert new_count == 1

    # Verify SL/TP stored
    from backend.models import Trade
    trade = db.query(Trade).filter(Trade.binance_trade_id == "f_inc_test_sl_tp_1").first()
    assert trade is not None
    assert trade.stop_loss == 63000.0
    assert trade.take_profit == 68000.0
    db.close()


def test_upload_trades_upsert_preserves_sl_tp(client, auth_headers):
    """Upsert must NOT overwrite SL/TP on re-sync — user's manual edits in
    the journal win over whatever the broker later re-emits. Regression
    guard for the full-resync wipe on backend restart.
    """
    resp = client.post("/api/accounts/", json={
        "name": "Upsert SL/TP Test",
        "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    from backend.binance_sync import _upload_trades
    from backend.tests.conftest import TestSession

    db = TestSession()

    # First insert — broker SL/TP written on INSERT.
    trades = [{
        "symbol": "BTCUSDT",
        "direction": "sell",
        "status": "closed",
        "entry_price": 70000.0,
        "exit_price": 69000.0,
        "lots": 0.5,
        "profit_loss": 500.0,
        "commission": 5.0,
        "swap": 0.0,
        "stop_loss": 72000.0,
        "take_profit": 67000.0,
        "open_time": datetime(2026, 3, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 3, 10, tzinfo=timezone.utc),
        "binance_trade_id": "f_inc_upsert_test_1",
    }]
    _upload_trades(db, acc_id, trades)

    # User fixes SL/TP in the journal.
    from backend.models import Trade
    db.query(Trade).filter(Trade.binance_trade_id == "f_inc_upsert_test_1").update({
        "stop_loss": 71500.0,
        "take_profit": 66500.0,
    })
    db.commit()

    # Broker re-emits original SL/TP on a later sync — must not clobber.
    _upload_trades(db, acc_id, trades)

    trade = db.query(Trade).filter(Trade.binance_trade_id == "f_inc_upsert_test_1").first()
    assert trade.stop_loss == 71500.0
    assert trade.take_profit == 66500.0
    db.close()


def test_upload_trades_no_sl_tp(client, auth_headers):
    """Trades without SL/TP should have None values."""
    from backend.binance_sync import _upload_trades
    from backend.tests.conftest import TestSession
    from backend.models import Trade

    # FK enforcement (PRAGMA foreign_keys=ON in conftest) requires a real
    # account; can't hand a literal ``1`` to _upload_trades any more.
    resp = client.post("/api/accounts/", json={
        "name": "No SL/TP Test",
        "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    db = TestSession()
    trades = [{
        "symbol": "ETHUSDT",
        "direction": "buy",
        "status": "closed",
        "entry_price": 2000.0,
        "exit_price": 2100.0,
        "lots": 5.0,
        "profit_loss": 500.0,
        "commission": 2.0,
        "swap": 0.0,
        "open_time": datetime(2026, 2, 1, tzinfo=timezone.utc),
        "close_time": datetime(2026, 2, 1, tzinfo=timezone.utc),
        "binance_trade_id": "f_inc_no_sl_tp_1",
    }]
    _upload_trades(db, acc_id, trades)

    trade = db.query(Trade).filter(Trade.binance_trade_id == "f_inc_no_sl_tp_1").first()
    assert trade is not None
    assert trade.stop_loss is None
    assert trade.take_profit is None
    db.close()


# ── Fetch futures trades (mocked Binance client) ─────────────────────────

def test_fetch_futures_trades_builds_trades():
    """_fetch_futures_trades should build trades from income + userTrades + orders."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    # Use a date very close to now so only 1 chunk is needed
    ts_close = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    date_from = datetime.now(timezone.utc) - timedelta(days=1)

    # Mock income history
    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "BTCUSDT", "income": "500.0", "time": ts_close, "tranId": "1001"},
        ],
        "COMMISSION": [
            {"symbol": "BTCUSDT", "income": "-10.0", "time": ts_close},
        ],
    }.get(kw.get("incomeType"), [])

    # Single closing fill (was long). No opening fill → open_time falls back to close.
    mock_client.futures_account_trades.side_effect = _window_user_trades([{
        "symbol": "BTCUSDT", "realizedPnl": "500.0", "time": ts_close,
        "price": "70000.0", "qty": "1.0", "side": "SELL", "id": 1,
    }])

    # Mock orders — return data only once, then empty
    call_count = {"orders": 0}
    def mock_orders(**kw):
        call_count["orders"] += 1
        if call_count["orders"] == 1:
            return [
                {"origType": "STOP_MARKET", "type": "STOP_MARKET", "stopPrice": "65000.0",
                 "side": "SELL", "time": ts_close - 60000, "status": "CANCELED"},
                {"origType": "TAKE_PROFIT_MARKET", "type": "TAKE_PROFIT_MARKET", "stopPrice": "75000.0",
                 "side": "SELL", "time": ts_close - 60000, "status": "CANCELED"},
            ]
        return []
    mock_client.futures_get_all_orders.side_effect = mock_orders

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1
    t = trades[0]
    assert t["symbol"] == "BTCUSDT"
    assert t["direction"] == "buy"  # Closing SELL means was long
    assert t["profit_loss"] == 500.0
    assert t["exit_price"] == 70000.0
    assert t["lots"] == 1.0
    assert t["stop_loss"] == 65000.0
    assert t["take_profit"] == 75000.0


def test_fetch_futures_trades_subdollar_entry_precision():
    """Sub-dollar instruments (DOGE/XRP/SHIB...) must not have entry_price rounded
    to 2 decimals — that destroys the price. Reconstructed entry must keep full
    precision, matching the un-rounded exit_price."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    ts_close = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    date_from = datetime.now(timezone.utc) - timedelta(days=1)

    # Long DOGE: bought ~0.07234, sold 0.08000, qty 10000 → pnl = 0.00766*10000 = 76.6
    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "DOGEUSDT", "income": "76.6", "time": ts_close, "tranId": "3001"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    mock_client.futures_account_trades.side_effect = _window_user_trades([{
        "symbol": "DOGEUSDT", "realizedPnl": "76.6", "time": ts_close,
        "price": "0.08000", "qty": "10000.0", "side": "SELL", "id": 1,
    }])
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1
    t = trades[0]
    assert t["exit_price"] == 0.08000
    # entry = 0.08 - 76.6/10000 = 0.07234 — must NOT be rounded to 0.07
    assert t["entry_price"] == pytest.approx(0.07234, abs=1e-6)


def test_fetch_futures_trades_reconstructs_open_time():
    """open_time must come from the opening fill (realizedPnl==0), NOT equal the
    close time. Regression for the API sync writing open_time == close_time on
    every Binance trade (income-based reconstruction only saw closing fills)."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    now = datetime.now(timezone.utc)
    ts_open = int((now - timedelta(hours=5)).timestamp() * 1000)
    ts_close = int((now - timedelta(hours=1)).timestamp() * 1000)
    date_from = now - timedelta(days=1)

    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "BTCUSDT", "income": "500.0", "time": ts_close, "tranId": "9001"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    # Window-aware mock: Binance returns only fills within [startTime, endTime].
    # The opening fill carries realizedPnl == 0 (no income entry exists for it).
    open_fill = {"symbol": "BTCUSDT", "realizedPnl": "0", "time": ts_open,
                 "price": "69000.0", "qty": "1.0", "side": "BUY"}
    close_fill = {"symbol": "BTCUSDT", "realizedPnl": "500.0", "time": ts_close,
                  "price": "70000.0", "qty": "1.0", "side": "SELL"}
    all_fills = [open_fill, close_fill]

    mock_client.futures_account_trades.side_effect = _window_user_trades(all_fills)
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1
    t = trades[0]
    assert t["direction"] == "buy"  # closing SELL → was long
    assert t["open_time"] == datetime.fromtimestamp(ts_open / 1000, tz=timezone.utc)
    assert t["close_time"] == datetime.fromtimestamp(ts_close / 1000, tz=timezone.utc)
    assert t["open_time"] != t["close_time"]


def test_fetch_futures_trades_open_time_before_income_window():
    """The opening fill can predate the income window (a position opened before
    last_synced and closed after). The userTrades fetch must look back far enough
    to still recover the real entry time — incremental sync is the common path."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    now = datetime.now(timezone.utc)
    ts_open = int((now - timedelta(days=10)).timestamp() * 1000)   # before income window
    ts_close = int((now - timedelta(hours=2)).timestamp() * 1000)
    date_from = now - timedelta(days=1)                            # narrow incremental window

    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "ETHUSDT", "income": "300.0", "time": ts_close, "tranId": "9002"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    open_fill = {"symbol": "ETHUSDT", "realizedPnl": "0", "time": ts_open,
                 "price": "2400.0", "qty": "3.0", "side": "BUY"}
    close_fill = {"symbol": "ETHUSDT", "realizedPnl": "300.0", "time": ts_close,
                  "price": "2500.0", "qty": "3.0", "side": "SELL"}
    all_fills = [open_fill, close_fill]

    mock_client.futures_account_trades.side_effect = _window_user_trades(all_fills)
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1
    t = trades[0]
    assert t["open_time"] == datetime.fromtimestamp(ts_open / 1000, tz=timezone.utc)
    assert t["close_time"] == datetime.fromtimestamp(ts_close / 1000, tz=timezone.utc)


def test_fetch_futures_trades_breakeven_close_does_not_pollute():
    """A breakeven close (realizedPnl==0) must NOT be mistaken for an opening fill
    and steal a later opposite-direction trade's entry time. Net-position pairs
    each entry with its own exit, so the short's open_time is its real entry."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    now = datetime.now(timezone.utc)
    t_open_long = int((now - timedelta(hours=9)).timestamp() * 1000)
    t_be_close = int((now - timedelta(hours=7)).timestamp() * 1000)   # breakeven, no income
    t_open_short = int((now - timedelta(hours=5)).timestamp() * 1000)
    t_close_short = int((now - timedelta(hours=1)).timestamp() * 1000)  # the only income
    date_from = now - timedelta(days=1)

    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "BTCUSDT", "income": "300.0", "time": t_close_short, "tranId": "7001"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    fills = [
        {"symbol": "BTCUSDT", "realizedPnl": "0", "time": t_open_long, "price": "70000", "qty": "1.0", "side": "BUY", "id": 1},
        {"symbol": "BTCUSDT", "realizedPnl": "0", "time": t_be_close, "price": "70000", "qty": "1.0", "side": "SELL", "id": 2},   # breakeven close
        {"symbol": "BTCUSDT", "realizedPnl": "0", "time": t_open_short, "price": "71000", "qty": "1.0", "side": "SELL", "id": 3},
        {"symbol": "BTCUSDT", "realizedPnl": "300.0", "time": t_close_short, "price": "70700", "qty": "1.0", "side": "BUY", "id": 4},
    ]
    mock_client.futures_account_trades.side_effect = _window_user_trades(fills)
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1
    t = trades[0]
    assert t["direction"] == "sell"  # closing BUY → was short
    assert t["open_time"] == datetime.fromtimestamp(t_open_short / 1000, tz=timezone.utc)
    assert t["close_time"] == datetime.fromtimestamp(t_close_short / 1000, tz=timezone.utc)


def test_fetch_futures_trades_prior_position_does_not_pollute():
    """An opening fill from a position that CLOSED before the income window must
    not be reused as a later in-window trade's entry (the FIFO-matching bug)."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    now = datetime.now(timezone.utc)
    a_open = int((now - timedelta(days=40)).timestamp() * 1000)
    a_close = int((now - timedelta(days=35)).timestamp() * 1000)   # before income window
    b_open = int((now - timedelta(hours=6)).timestamp() * 1000)
    b_close = int((now - timedelta(hours=1)).timestamp() * 1000)   # in income window
    date_from = now - timedelta(days=7)                            # income window: last 7d

    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "BTCUSDT", "income": "200.0", "time": b_close, "tranId": "8001"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    fills = [
        {"symbol": "BTCUSDT", "realizedPnl": "0", "time": a_open, "price": "60000", "qty": "1.0", "side": "BUY", "id": 1},
        {"symbol": "BTCUSDT", "realizedPnl": "150.0", "time": a_close, "price": "60150", "qty": "1.0", "side": "SELL", "id": 2},
        {"symbol": "BTCUSDT", "realizedPnl": "0", "time": b_open, "price": "70000", "qty": "1.0", "side": "BUY", "id": 3},
        {"symbol": "BTCUSDT", "realizedPnl": "200.0", "time": b_close, "price": "70200", "qty": "1.0", "side": "SELL", "id": 4},
    ]
    mock_client.futures_account_trades.side_effect = _window_user_trades(fills)
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1  # only B's close is in the income window
    t = trades[0]
    assert t["open_time"] == datetime.fromtimestamp(b_open / 1000, tz=timezone.utc)   # NOT a_open
    assert t["close_time"] == datetime.fromtimestamp(b_close / 1000, tz=timezone.utc)


def test_fetch_futures_trades_paginates_user_trades():
    """A chunk with >1000 fills must be paginated by fromId, not truncated — else
    the real entry/exit (pushed past the first 1000) is lost."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    now = datetime.now(timezone.utc)
    base = int((now - timedelta(hours=12)).timestamp() * 1000)
    t_open = base
    t_close = int((now - timedelta(hours=1)).timestamp() * 1000)
    date_from = now - timedelta(days=1)

    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "BTCUSDT", "income": "100.0", "time": t_close, "tranId": "p001"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    # 1200 net-zero scalp fills BEFORE the real trade → real entry/exit land on page 2.
    fills = []
    tid = 1
    for i in range(600):
        ts = base - (700 - i) * 1000
        fills.append({"symbol": "BTCUSDT", "realizedPnl": "0", "time": ts, "price": "50000", "qty": "1.0", "side": "BUY", "id": tid}); tid += 1
        fills.append({"symbol": "BTCUSDT", "realizedPnl": "1.0", "time": ts + 1, "price": "50001", "qty": "1.0", "side": "SELL", "id": tid}); tid += 1
    fills.append({"symbol": "BTCUSDT", "realizedPnl": "0", "time": t_open, "price": "60000", "qty": "2.0", "side": "BUY", "id": tid}); tid += 1
    fills.append({"symbol": "BTCUSDT", "realizedPnl": "100.0", "time": t_close, "price": "60050", "qty": "2.0", "side": "SELL", "id": tid}); tid += 1

    mock_client.futures_account_trades.side_effect = _window_user_trades(fills)
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1  # only the real trade has an income entry
    t = trades[0]
    assert t["lots"] == 2.0
    assert t["open_time"] == datetime.fromtimestamp(t_open / 1000, tz=timezone.utc)
    assert t["close_time"] == datetime.fromtimestamp(t_close / 1000, tz=timezone.utc)


def test_backfill_open_times_fixes_only_broken_rows(client, auth_headers):
    """_backfill_open_times corrects rows stored with open_time == close_time and
    leaves correct rows / manual edits (open_time != close_time) untouched."""
    resp = client.post("/api/accounts/", json={
        "name": "Backfill Test", "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    from backend.binance_sync import _upload_trades, _backfill_open_times
    from backend.tests.conftest import TestSession
    from backend.models import Trade

    db = TestSession()
    close = datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)

    # Broken row: open == close (how the old sync stored it).
    _upload_trades(db, acc_id, [{
        "symbol": "BTCUSDT", "direction": "buy", "status": "closed", "entry_price": 100.0,
        "exit_price": 110.0, "lots": 1.0, "profit_loss": 10.0, "commission": 0.0, "swap": 0.0,
        "open_time": close, "close_time": close, "binance_trade_id": "f_inc_bf1",
    }])
    # Correct/edited row: open != close — must be preserved.
    good_open = datetime(2026, 3, 9, 12, 0, tzinfo=timezone.utc)
    _upload_trades(db, acc_id, [{
        "symbol": "ETHUSDT", "direction": "buy", "status": "closed", "entry_price": 100.0,
        "exit_price": 110.0, "lots": 1.0, "profit_loss": 10.0, "commission": 0.0, "swap": 0.0,
        "open_time": good_open, "close_time": close, "binance_trade_id": "f_inc_bf2",
    }])

    real_open = datetime(2026, 3, 10, 9, 0, tzinfo=timezone.utc)
    reconstructed = [
        {"binance_trade_id": "f_inc_bf1", "open_time": real_open, "close_time": close},
        {"binance_trade_id": "f_inc_bf2", "open_time": datetime(2026, 3, 1, tzinfo=timezone.utc), "close_time": close},
    ]
    fixed = _backfill_open_times(db, acc_id, reconstructed)
    assert fixed == 1  # only the broken row

    t1 = db.query(Trade).filter(Trade.binance_trade_id == "f_inc_bf1").first()
    t2 = db.query(Trade).filter(Trade.binance_trade_id == "f_inc_bf2").first()
    assert t1.open_time.replace(tzinfo=None) == real_open.replace(tzinfo=None)   # fixed
    assert t2.open_time.replace(tzinfo=None) == good_open.replace(tzinfo=None)   # untouched
    db.close()


def test_notify_dispatches_via_main_loop_without_running_loop():
    """_notify runs in a worker thread with no running asyncio loop; it must
    dispatch through ws_manager.notify_user_sync (the persisted main loop), not
    silently drop the cache-invalidation message via asyncio.get_running_loop()."""
    from backend import binance_sync
    with patch("backend.ws_manager.notify_user_sync") as mock_notify:
        binance_sync._notify(42, "all")
    mock_notify.assert_called_once_with(42, {"type": "update", "resource": "all"})


def test_fetch_futures_trades_no_sl_tp():
    """Trades without SL/TP orders should have None values."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    ts_close = int(datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)

    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "ETHUSDT", "income": "-100.0", "time": ts_close, "tranId": "2001"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    close_fill = {
        "symbol": "ETHUSDT",
        "realizedPnl": "-100.0",
        "time": ts_close,
        "price": "2000.0",
        "qty": "5.0",
        "side": "BUY",  # Closing buy = was short
        "id": 1,
    }
    mock_client.futures_account_trades.side_effect = _window_user_trades([close_fill])

    # No SL/TP orders
    mock_client.futures_get_all_orders.return_value = [
        {"origType": "MARKET", "type": "MARKET", "stopPrice": "0", "side": "SELL", "time": ts_close - 120000, "status": "FILLED"},
    ]

    trades = _fetch_futures_trades(mock_client, datetime(2026, 3, 1, tzinfo=timezone.utc))

    assert len(trades) == 1
    assert trades[0]["stop_loss"] is None
    assert trades[0]["take_profit"] is None
    assert trades[0]["direction"] == "sell"  # Closing BUY = was short


def test_fetch_futures_trades_filters_small_pnl():
    """Trades with abs(PnL) < 0.01 should be filtered out (funding fee noise)."""
    from backend.binance_sync import _fetch_futures_trades

    mock_client = MagicMock()
    ts_close = int(datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)

    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "BTCUSDT", "income": "0.005", "time": ts_close, "tranId": "3001"},  # below $0.01 threshold
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])

    mock_client.futures_account_trades.return_value = []
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, datetime(2026, 3, 1, tzinfo=timezone.utc))
    assert len(trades) == 0


# ── Mixed-keys upsert (prod CompileError regression) ─────────────────────

def test_upload_trades_mixed_notes_rows(client, auth_headers):
    """Prod crash 2026-08-05: a needs_review trade (notes set) sorted first
    plus a normal trade (no notes key) crashed the whole upsert with
    CompileError('INSERT value for column trades.notes is explicitly
    rendered as a boundparameter...'). Mixed rows must upload fine."""
    resp = client.post("/api/accounts/", json={
        "name": "Mixed Notes Test", "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    from backend.binance_sync import _upload_trades
    from backend.tests.conftest import TestSession
    from backend.models import Trade

    base = {
        "symbol": "BTCUSDT", "direction": "buy", "status": "closed",
        "entry_price": 0.0, "exit_price": 0.0, "lots": 0.0,
        "profit_loss": 50.0, "commission": 0.0, "swap": 0.0,
        "open_time": datetime(2026, 8, 1, tzinfo=timezone.utc),
        "close_time": datetime(2026, 8, 1, tzinfo=timezone.utc),
    }
    trades = [
        {**base, "binance_trade_id": "f_inc_mixed_1",
         "notes": "[Auto-sync] Direction unknown - please verify"},
        {**base, "binance_trade_id": "f_inc_mixed_2"},
    ]

    db = TestSession()
    new_count = _upload_trades(db, acc_id, trades)
    assert new_count == 2

    t1 = db.query(Trade).filter(Trade.binance_trade_id == "f_inc_mixed_1").first()
    t2 = db.query(Trade).filter(Trade.binance_trade_id == "f_inc_mixed_2").first()
    assert t1.notes == "[Auto-sync] Direction unknown - please verify"
    assert t2.notes is None
    db.close()


# ── Rate-limit / IP-ban handling (-1003) ─────────────────────────────────

_BAN_MSG = ("Way too many requests; IP(45.77.88.42) banned until {until}. "
            "Please use the websocket for live updates to avoid bans.")


def _exc_1003(until_ms=None, msg=None):
    import json as _json
    from binance.exceptions import BinanceAPIException

    class _Resp:
        text = ""
        status_code = 418

    if msg is None:
        msg = _BAN_MSG.format(until=until_ms)
    return BinanceAPIException(_Resp(), 418, _json.dumps({"code": -1003, "msg": msg}))


def _future_ms(minutes=5):
    return int((datetime.now(timezone.utc) + timedelta(minutes=minutes)).timestamp() * 1000)


@pytest.fixture(autouse=True)
def _reset_binance_rate_limit():
    from backend import binance_sync
    setattr(binance_sync, "_ban_until_ms", 0)
    yield
    setattr(binance_sync, "_ban_until_ms", 0)


def test_record_rate_limit_parses_ban_until():
    from backend import binance_sync
    until = _future_ms()
    assert binance_sync._record_rate_limit(_exc_1003(until)) is True
    assert binance_sync._rate_limit_active_until() == until


def test_record_rate_limit_without_timestamp_backs_off():
    """A plain 429 -1003 ('Too much request weight used', no ban timestamp)
    must still start a short cooldown — hammering after a 429 escalates to
    an IP ban."""
    from backend import binance_sync
    exc = _exc_1003(msg="Too much request weight used; current limit is 2400")
    assert binance_sync._record_rate_limit(exc) is True
    assert binance_sync._rate_limit_active_until() > 0


def test_record_rate_limit_ignores_other_codes():
    from backend import binance_sync
    from backend.tests.test_safe_errors_wiring import _binance_exc
    assert binance_sync._record_rate_limit(_binance_exc(-2015, "bad key")) is False
    assert binance_sync._rate_limit_active_until() == 0


def test_record_rate_limit_expired_ban_does_not_gate():
    """A ban timestamp in the past must not lock syncs out forever."""
    from backend import binance_sync
    past = int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp() * 1000)
    binance_sync._record_rate_limit(_exc_1003(past))
    assert binance_sync._rate_limit_active_until() == 0
    binance_sync._check_rate_limit_gate()  # must not raise


def test_fetch_futures_trades_rate_limit_aborts_and_gates():
    """-1003 on the first income call must abort the fetch with a typed error
    (not be swallowed into a silent 0-trade 'success') and start the global
    cooldown so the next fetch fails fast WITHOUT touching the API."""
    from backend import binance_sync
    from backend.binance_sync import _fetch_futures_trades

    date_from = datetime.now(timezone.utc) - timedelta(days=1)
    mock_client = MagicMock()
    mock_client.futures_income_history.side_effect = _exc_1003(_future_ms())

    with pytest.raises(binance_sync.BinanceRateLimitError):
        _fetch_futures_trades(mock_client, date_from)

    fresh = MagicMock()
    with pytest.raises(binance_sync.BinanceRateLimitError):
        _fetch_futures_trades(fresh, date_from)
    fresh.futures_income_history.assert_not_called()


def test_fetch_futures_trades_rate_limit_in_user_trades_aborts():
    """-1003 inside the per-symbol userTrades chunk loop must abort the whole
    fetch — the old warn-and-continue kept firing requests while banned,
    which extends the ban."""
    from backend import binance_sync
    from backend.binance_sync import _fetch_futures_trades

    ts_close = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    date_from = datetime.now(timezone.utc) - timedelta(days=1)

    mock_client = MagicMock()
    mock_client.futures_income_history.side_effect = lambda **kw: {
        "REALIZED_PNL": [
            {"symbol": "BTCUSDT", "income": "500.0", "time": ts_close, "tranId": "rl01"},
        ],
        "COMMISSION": [],
    }.get(kw.get("incomeType"), [])
    mock_client.futures_account_trades.side_effect = _exc_1003(_future_ms())
    mock_client.futures_get_all_orders.return_value = []

    with pytest.raises(binance_sync.BinanceRateLimitError):
        _fetch_futures_trades(mock_client, date_from)
    assert binance_sync._rate_limit_active_until() > 0


def test_sync_one_fails_fast_while_banned():
    """While the IP ban is active, _sync_one must raise immediately — before
    creating a client or firing a single request (requests during a ban
    extend it, and the ban is shared by every account on this server)."""
    from backend import binance_sync
    binance_sync._record_rate_limit(_exc_1003(_future_ms()))

    acc = MagicMock()
    acc.name = "banned-acc"
    acc.id = 7
    with pytest.raises(binance_sync.BinanceRateLimitError):
        binance_sync._sync_one(MagicMock(), acc, {}, days=30)


def test_sync_accounts_now_rate_limited_sets_error_and_stops():
    """A rate-limit abort must surface as a safe error dict in sync status
    (state=error, code=binance_rate_limited, no IP leak) and skip the
    remaining accounts — the ban is per-IP, not per-account."""
    from backend import binance_sync

    acc = MagicMock()
    acc.name = "acc1"
    acc.user_id = 1

    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = acc

    calls = {"n": 0}

    def _boom(*a, **kw):
        calls["n"] += 1
        raise binance_sync.BinanceRateLimitError(_future_ms())

    with patch("backend.database.SessionLocal", return_value=db), \
         patch.object(binance_sync, "_sync_one", side_effect=_boom), \
         patch.object(binance_sync, "_notify"):
        binance_sync.sync_accounts_now([1, 2], days=30)

    status = binance_sync.get_status()
    assert status["state"] == "error"
    assert status["error"]["code"] == "binance_rate_limited"
    assert "45.77.88.42" not in str(status["error"])
    assert calls["n"] == 1  # second account skipped — same IP, same ban


# ── Encryption of Binance fields ──────────────────────────────────────────

def test_binance_keys_encrypted_in_db(client, auth_headers):
    """Binance API key and secret should be encrypted at the DB layer.

    With the EncryptedString TypeDecorator, ORM access returns plaintext —
    we have to drop to raw SQL to inspect what's actually stored on disk.
    """
    resp = client.post("/api/accounts/", json={
        "name": "Encryption Test",
        "initial_balance": 10000.0,
        "binance_api_key": "plaintext_api_key_1234",
        "binance_api_secret": "plaintext_secret_key_1234",
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    from sqlalchemy import text
    from backend.tests.conftest import TestSession
    from backend.models import Account
    db = TestSession()

    # Raw SQL bypasses TypeDecorator → we see ciphertext
    raw = db.execute(
        text("SELECT binance_api_key, binance_api_secret FROM accounts WHERE id = :id"),
        {"id": acc_id},
    ).first()
    assert raw.binance_api_key != "plaintext_api_key_1234"
    assert raw.binance_api_secret != "plaintext_secret_key_1234"
    assert raw.binance_api_key.startswith("gAAAAA")
    assert raw.binance_api_secret.startswith("gAAAAA")

    # ORM access returns plaintext via EncryptedString.process_result_value
    acc = db.query(Account).filter(Account.id == acc_id).first()
    assert acc.binance_api_key == "plaintext_api_key_1234"
    assert acc.binance_api_secret == "plaintext_secret_key_1234"
    db.close()


# ── API key masking ───────────────────────────────────────────────────────

def test_binance_key_masked_in_response(client, auth_headers):
    """GET /accounts/ should return masked Binance API key."""
    client.post("/api/accounts/", json={
        "name": "Mask Test",
        "initial_balance": 10000.0,
        "binance_api_key": "abcd_real_key_wxyz",
        "binance_api_secret": "secret_value_here_1234",
    }, headers=auth_headers)

    resp = client.get("/api/accounts/", headers=auth_headers)
    assert resp.status_code == 200
    accounts = resp.json()
    binance_acc = [a for a in accounts if a["name"] == "Mask Test"][0]
    key = binance_acc["binance_api_key"]
    # Should be first4 + **** + last4
    assert key.startswith("abcd")
    assert key.endswith("wxyz")
    assert "****" in key


# ---------------------------------------------------------------------------
# Balance update: implied starting capital on first sync
# ---------------------------------------------------------------------------

def _binance_trade(bid, pnl, commission=0.0):
    return {
        "symbol": "BTCUSDT",
        "direction": "buy",
        "status": "closed",
        "entry_price": 65000.0,
        "exit_price": 66000.0,
        "lots": 1.0,
        "profit_loss": pnl,
        "commission": commission,
        "swap": 0.0,
        "open_time": datetime(2026, 3, 15, tzinfo=timezone.utc),
        "close_time": datetime(2026, 3, 15, tzinfo=timezone.utc),
        "binance_trade_id": bid,
    }


def test_apply_balance_sets_implied_initial_balance_when_unset(client, auth_headers):
    """Binance has no deposit ledger we read, so on the first sync the
    starting capital is implied: wallet balance minus the net P&L of the
    synced closed trades. Otherwise the account sits at initial_balance=0
    and its P&L pulls the drawdown curve with no capital behind it."""
    resp = client.post("/api/accounts/", json={
        "name": "Binance implied", "initial_balance": 0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    from backend.binance_sync import _apply_balance, _upload_trades
    from backend.models import Account
    from backend.tests.conftest import TestSession

    db = TestSession()
    _upload_trades(db, acc_id, [
        _binance_trade("f_inc_implied_1", 1000.0, commission=-10.0),   # net +990
        _binance_trade("f_inc_implied_2", -200.0),                     # net -200
    ])
    _apply_balance(db, acc_id, "Binance implied", {
        "totalWalletBalance": "5790.0", "totalMarginBalance": "5800.0",
    })
    acc = db.query(Account).filter(Account.id == acc_id).first()
    assert acc.current_balance == pytest.approx(5790.0)
    assert acc.current_equity == pytest.approx(5800.0)
    assert acc.initial_balance == pytest.approx(5000.0)   # 5790 - (990 - 200)
    db.close()


def test_apply_balance_keeps_an_existing_initial_balance(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "Binance set", "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    from backend.binance_sync import _apply_balance
    from backend.models import Account
    from backend.tests.conftest import TestSession

    db = TestSession()
    _apply_balance(db, acc_id, "Binance set", {"totalWalletBalance": "5790.0"})
    acc = db.query(Account).filter(Account.id == acc_id).first()
    assert acc.initial_balance == pytest.approx(10000.0)
    assert acc.current_balance == pytest.approx(5790.0)
    db.close()
