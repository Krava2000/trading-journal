"""
SL/TP preservation on re-sync — MT5, Bybit, Binance, cTrader.

When a user manually edits stop_loss or take_profit on an existing trade
(via the journal UI), a subsequent sync that re-emits the same broker ID
must NOT overwrite those fields. Close-related fields (status, exit_price,
close_time, profit_loss, commission, swap) still must update, because that
is factual broker data the user does not hand-edit.

Regression guard for the bug where post-restart full re-syncs (365 days
for MT5, 180 for Bybit/Binance) wiped every manual SL/TP edit across the
user's entire history.
"""
import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock

# Mock MetaTrader5 for CI.
if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()

from backend.models import Trade, TradeDirection, TradeStatus
from backend.tests.conftest import TestSession


# ── MT5 ────────────────────────────────────────────────────────────────────

def test_mt5_upsert_preserves_user_sl_tp_and_still_updates_close(client, auth_headers):
    from backend import mt5_sync

    resp = client.post("/api/accounts/", json={
        "name": "MT5 SL preserve",
        "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    db = TestSession()

    # First sync — broker returns SL=100, TP=120, status=open (not yet closed).
    first = [{
        "symbol": "EURUSD",
        "direction": "buy",
        "status": "open",
        "entry_price": 110.0,
        "exit_price": None,
        "stop_loss": 100.0,
        "take_profit": 120.0,
        "lots": 1.0,
        "profit_loss": None,
        "commission": -1.0,
        "swap": 0.0,
        "open_time": datetime(2026, 4, 1, 10, tzinfo=timezone.utc),
        "close_time": None,
        "mt5_ticket": 111111,
    }]
    mt5_sync._upload_trades(db, acc_id, first)

    # User opens the journal and manually fixes SL (e.g. they moved SL in
    # terminal mid-trade and want the journal RR to reflect the original).
    db.query(Trade).filter(Trade.mt5_ticket == 111111).update({
        "stop_loss": 105.0,
        "take_profit": 125.0,
    })
    db.commit()

    # Second sync — same ticket, trade is now closed. Broker's SL/TP still
    # reads the original 100/120.
    second = [{
        "symbol": "EURUSD",
        "direction": "buy",
        "status": "closed",
        "entry_price": 110.0,
        "exit_price": 118.0,
        "stop_loss": 100.0,
        "take_profit": 120.0,
        "lots": 1.0,
        "profit_loss": 80.0,
        "commission": -2.0,
        "swap": 0.5,
        "open_time": datetime(2026, 4, 1, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 1, 14, tzinfo=timezone.utc),
        "mt5_ticket": 111111,
    }]
    mt5_sync._upload_trades(db, acc_id, second)

    trade = db.query(Trade).filter(Trade.mt5_ticket == 111111).first()
    # User's manual edit survives.
    assert trade.stop_loss == 105.0
    assert trade.take_profit == 125.0
    # Close-related fields still updated from the sync.
    assert trade.status == TradeStatus.closed
    assert trade.exit_price == 118.0
    assert trade.profit_loss == 80.0
    assert trade.close_time is not None
    db.close()


def test_mt5_first_insert_writes_broker_sl_tp(client, auth_headers):
    """On INSERT (no conflict), broker SL/TP are still written."""
    from backend import mt5_sync

    resp = client.post("/api/accounts/", json={
        "name": "MT5 first insert",
        "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    db = TestSession()
    trades = [{
        "symbol": "EURUSD",
        "direction": "sell",
        "status": "closed",
        "entry_price": 110.0,
        "exit_price": 108.0,
        "stop_loss": 112.0,
        "take_profit": 105.0,
        "lots": 0.5,
        "profit_loss": 100.0,
        "commission": -1.0,
        "swap": 0.0,
        "open_time": datetime(2026, 4, 2, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 2, 11, tzinfo=timezone.utc),
        "mt5_ticket": 222222,
    }]
    mt5_sync._upload_trades(db, acc_id, trades)

    trade = db.query(Trade).filter(Trade.mt5_ticket == 222222).first()
    assert trade.stop_loss == 112.0
    assert trade.take_profit == 105.0
    db.close()


# ── Bybit ──────────────────────────────────────────────────────────────────

def test_bybit_upsert_preserves_user_sl_tp_and_still_updates_close(client, auth_headers):
    from backend import bybit_sync

    resp = client.post("/api/accounts/", json={
        "name": "Bybit SL preserve",
        "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    db = TestSession()
    first = [{
        "symbol": "BTCUSDT",
        "direction": "buy",
        "status": "closed",
        "entry_price": 60000.0,
        "exit_price": 60500.0,
        "stop_loss": 58000.0,
        "take_profit": 62000.0,
        "lots": 0.1,
        "profit_loss": 50.0,
        "commission": -0.5,
        "swap": 0.0,
        "open_time": datetime(2026, 4, 3, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 3, 11, tzinfo=timezone.utc),
        "bybit_order_id": "BYBIT-ORD-1",
    }]
    bybit_sync._upload_bybit_trades(db, acc_id, first)

    db.query(Trade).filter(Trade.bybit_order_id == "BYBIT-ORD-1").update({
        "stop_loss": 59000.0,
        "take_profit": 63000.0,
    })
    db.commit()

    # Broker re-emits original SL/TP plus a post-close commission correction.
    second = [{
        "symbol": "BTCUSDT",
        "direction": "buy",
        "status": "closed",
        "entry_price": 60000.0,
        "exit_price": 60500.0,
        "stop_loss": 58000.0,
        "take_profit": 62000.0,
        "lots": 0.1,
        "profit_loss": 50.0,
        "commission": -0.75,   # corrected
        "swap": 0.0,
        "open_time": datetime(2026, 4, 3, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 3, 11, tzinfo=timezone.utc),
        "bybit_order_id": "BYBIT-ORD-1",
    }]
    bybit_sync._upload_bybit_trades(db, acc_id, second)

    trade = db.query(Trade).filter(Trade.bybit_order_id == "BYBIT-ORD-1").first()
    assert trade.stop_loss == 59000.0
    assert trade.take_profit == 63000.0
    assert trade.commission == -0.75  # commission still updates
    db.close()


# ── Binance ────────────────────────────────────────────────────────────────

def test_binance_upsert_preserves_user_sl_tp_and_still_updates_close(client, auth_headers):
    from backend.binance_sync import _upload_trades

    resp = client.post("/api/accounts/", json={
        "name": "Binance SL preserve",
        "initial_balance": 10000.0,
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    db = TestSession()
    first = [{
        "symbol": "ETHUSDT",
        "direction": "sell",
        "status": "closed",
        "entry_price": 3000.0,
        "exit_price": 2950.0,
        "stop_loss": 3100.0,
        "take_profit": 2900.0,
        "lots": 2.0,
        "profit_loss": 100.0,
        "commission": -1.0,
        "swap": 0.0,
        "open_time": datetime(2026, 4, 4, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 4, 11, tzinfo=timezone.utc),
        "binance_trade_id": "BNC-T-1",
    }]
    _upload_trades(db, acc_id, first)

    db.query(Trade).filter(Trade.binance_trade_id == "BNC-T-1").update({
        "stop_loss": 3050.0,
        "take_profit": 2850.0,
    })
    db.commit()

    # Re-sync with a corrected profit_loss (Binance income settlement).
    second = [{
        "symbol": "ETHUSDT",
        "direction": "sell",
        "status": "closed",
        "entry_price": 3000.0,
        "exit_price": 2950.0,
        "stop_loss": 3100.0,
        "take_profit": 2900.0,
        "lots": 2.0,
        "profit_loss": 98.5,
        "commission": -1.5,
        "swap": 0.0,
        "open_time": datetime(2026, 4, 4, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 4, 11, tzinfo=timezone.utc),
        "binance_trade_id": "BNC-T-1",
    }]
    _upload_trades(db, acc_id, second)

    trade = db.query(Trade).filter(Trade.binance_trade_id == "BNC-T-1").first()
    assert trade.stop_loss == 3050.0
    assert trade.take_profit == 2850.0
    assert trade.profit_loss == 98.5  # broker correction applied
    assert trade.commission == -1.5
    db.close()


# ── cTrader ────────────────────────────────────────────────────────────────

def test_ctrader_upsert_preserves_user_sl_tp_and_still_updates_close(client, auth_headers):
    from backend import ctrader_sync
    from backend.models import Account

    resp = client.post("/api/accounts/", json={
        "name": "cTrader SL preserve", "initial_balance": 10000.0,
        "account_type": "real", "currency": "USD",
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    db = TestSession()
    user_id = db.query(Account.user_id).filter(Account.id == acc_id).scalar()

    first = [{
        "account_id": acc_id,
        "user_id": user_id,
        "symbol": "EURUSD",
        "direction": TradeDirection.buy,
        "status": TradeStatus.closed,
        "entry_price": 1.10,
        "exit_price": 1.11,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "lots": 1.0,
        "profit_loss": 100.0,
        "commission": -1.0,
        "swap": 0.0,
        "open_time": datetime(2026, 4, 5, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 5, 11, tzinfo=timezone.utc),
        "currency": "USD",
        "source": "sync",
        "ctrader_deal_id": "CT-D-1",
    }]
    ctrader_sync._upload_trades(db, acc_id, user_id, [dict(first[0])])

    db.query(Trade).filter(Trade.ctrader_deal_id == "CT-D-1").update({
        "stop_loss": 1.095,
        "take_profit": 1.125,
    })
    db.commit()

    # Re-sync same deal — broker SL/TP unchanged, but exit_price refined.
    second = dict(first[0])
    second["exit_price"] = 1.1105
    second["profit_loss"] = 105.0
    ctrader_sync._upload_trades(db, acc_id, user_id, [second])

    trade = db.query(Trade).filter(Trade.ctrader_deal_id == "CT-D-1").first()
    assert trade.stop_loss == 1.095
    assert trade.take_profit == 1.125
    assert trade.exit_price == 1.1105
    assert trade.profit_loss == 105.0
    db.close()


def test_ctrader_cancelled_upsert_preserves_user_sl_tp(client, auth_headers):
    """Cancelled-order upsert must also preserve user's SL/TP edits."""
    from backend import ctrader_sync
    from backend.models import Account

    resp = client.post("/api/accounts/", json={
        "name": "cTrader cancelled SL", "initial_balance": 10000.0,
        "account_type": "real", "currency": "USD",
    }, headers=auth_headers)
    acc_id = resp.json()["id"]

    db = TestSession()
    user_id = db.query(Account.user_id).filter(Account.id == acc_id).scalar()

    first = [{
        "account_id": acc_id,
        "user_id": user_id,
        "symbol": "EURUSD",
        "direction": TradeDirection.buy,
        "status": TradeStatus.cancelled,
        "entry_price": 1.10,
        "exit_price": None,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "lots": 1.0,
        "profit_loss": 0.0,
        "commission": 0.0,
        "swap": 0.0,
        "open_time": datetime(2026, 4, 6, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 6, 10, tzinfo=timezone.utc),
        "currency": "USD",
        "source": "sync",
        "ctrader_order_id": "CT-O-1",
    }]
    ctrader_sync._upload_cancelled_trades(db, acc_id, user_id, [dict(first[0])])

    db.query(Trade).filter(Trade.ctrader_order_id == "CT-O-1").update({
        "stop_loss": 1.088,
        "take_profit": 1.125,
    })
    db.commit()

    ctrader_sync._upload_cancelled_trades(db, acc_id, user_id, [dict(first[0])])

    trade = db.query(Trade).filter(Trade.ctrader_order_id == "CT-O-1").first()
    assert trade.stop_loss == 1.088
    assert trade.take_profit == 1.125
    db.close()
