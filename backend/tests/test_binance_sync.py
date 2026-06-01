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
    headers2 = {"Authorization": f"Bearer {resp.json()['access_token']}"}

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

    # Mock userTrades — return data only once, then empty
    call_count = {"trades": 0}
    def mock_user_trades(**kw):
        call_count["trades"] += 1
        if call_count["trades"] == 1:
            return [{
                "symbol": "BTCUSDT", "realizedPnl": "500.0", "time": ts_close,
                "price": "70000.0", "qty": "1.0", "side": "SELL",
            }]
        return []
    mock_client.futures_account_trades.side_effect = mock_user_trades

    # Mock orders — return data only once, then empty
    call_count["orders"] = 0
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

    calls = {"t": 0}
    def mock_user_trades(**kw):
        calls["t"] += 1
        if calls["t"] == 1:
            return [{
                "symbol": "DOGEUSDT", "realizedPnl": "76.6", "time": ts_close,
                "price": "0.08000", "qty": "10000.0", "side": "SELL",
            }]
        return []
    mock_client.futures_account_trades.side_effect = mock_user_trades
    mock_client.futures_get_all_orders.return_value = []

    trades = _fetch_futures_trades(mock_client, date_from)

    assert len(trades) == 1
    t = trades[0]
    assert t["exit_price"] == 0.08000
    # entry = 0.08 - 76.6/10000 = 0.07234 — must NOT be rounded to 0.07
    assert t["entry_price"] == pytest.approx(0.07234, abs=1e-6)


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

    mock_client.futures_account_trades.return_value = [
        {
            "symbol": "ETHUSDT",
            "realizedPnl": "-100.0",
            "time": ts_close,
            "price": "2000.0",
            "qty": "5.0",
            "side": "BUY",  # Closing buy = was short
        }
    ]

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
