"""db_utils.upsert / insert_ignore with heterogeneous multi-row key sets.

SQLAlchemy's multi-row INSERT...VALUES takes its column list from the FIRST
row dict. Without normalization, a later row missing one of those keys crashes
with CompileError when the column has no default — the 2026-08-05 prod
Binance-sync crash ("INSERT value for column trades.notes is explicitly
rendered as a boundparameter in the VALUES clause") — and a key absent from
the first row is silently DROPPED for every later row that does carry it.
"""
from datetime import datetime, timezone

from backend.db_utils import upsert, insert_ignore, get_account_user_id
from backend.models import Trade, TradeDirection, TradeStatus
from backend.tests.conftest import TestSession


def _mk_account(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "DbUtils Acc", "initial_balance": 1000.0,
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()["id"]


def _row(acc_id, user_id, trade_id, **extra):
    ts = datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc)
    row = {
        "account_id": acc_id,
        "user_id": user_id,
        "symbol": "BTCUSDT",
        "direction": TradeDirection.buy,
        "status": TradeStatus.closed,
        "entry_price": 100.0,
        "exit_price": 110.0,
        "lots": 1.0,
        "profit_loss": 10.0,
        "commission": 0.0,
        "swap": 0.0,
        "open_time": ts,
        "close_time": ts,
        "binance_trade_id": trade_id,
    }
    row.update(extra)
    return row


def test_upsert_first_row_extra_key_no_crash(client, auth_headers):
    """Prod repro: first row carries `notes` (a needs_review trade sorted
    oldest-first), a later row doesn't → must insert both, not CompileError."""
    acc_id = _mk_account(client, auth_headers)
    db = TestSession()
    user_id = get_account_user_id(db, acc_id)

    rows = [
        _row(acc_id, user_id, "het_1", notes="[Auto-sync] Direction unknown - please verify"),
        _row(acc_id, user_id, "het_2"),
    ]
    upsert(db, Trade, rows, ["user_id", "binance_trade_id"], ["profit_loss"])
    db.commit()

    t1 = db.query(Trade).filter(Trade.binance_trade_id == "het_1").first()
    t2 = db.query(Trade).filter(Trade.binance_trade_id == "het_2").first()
    assert t1 is not None and t1.notes == "[Auto-sync] Direction unknown - please verify"
    assert t2 is not None and t2.notes is None
    db.close()


def test_upsert_later_row_extra_key_not_dropped(client, auth_headers):
    """A key only later rows carry must be inserted, not silently dropped
    (the column list would otherwise come from the first row alone)."""
    acc_id = _mk_account(client, auth_headers)
    db = TestSession()
    user_id = get_account_user_id(db, acc_id)

    rows = [
        _row(acc_id, user_id, "het_3"),
        _row(acc_id, user_id, "het_4", notes="keep me"),
    ]
    upsert(db, Trade, rows, ["user_id", "binance_trade_id"], ["profit_loss"])
    db.commit()

    t4 = db.query(Trade).filter(Trade.binance_trade_id == "het_4").first()
    assert t4 is not None and t4.notes == "keep me"
    db.close()


def test_upsert_missing_defaulted_key_still_gets_default(client, auth_headers):
    """Columns WITH a default keep SQLAlchemy's per-row default handling:
    a row missing `commission` (default=0.0) gets 0.0, not NULL."""
    acc_id = _mk_account(client, auth_headers)
    db = TestSession()
    user_id = get_account_user_id(db, acc_id)

    full = _row(acc_id, user_id, "def_1", notes="n1")
    partial = _row(acc_id, user_id, "def_2")
    del partial["commission"]
    upsert(db, Trade, [full, partial], ["user_id", "binance_trade_id"], ["profit_loss"])
    db.commit()

    t2 = db.query(Trade).filter(Trade.binance_trade_id == "def_2").first()
    assert t2 is not None and t2.commission == 0.0
    db.close()


def test_insert_ignore_mixed_keys(client, auth_headers):
    """insert_ignore shares the same multi-VALUES compile path — same guard."""
    acc_id = _mk_account(client, auth_headers)
    db = TestSession()
    user_id = get_account_user_id(db, acc_id)

    rows = [
        _row(acc_id, user_id, "ig_1", notes="first has notes"),
        _row(acc_id, user_id, "ig_2"),
    ]
    inserted = insert_ignore(db, Trade, rows, ["user_id", "binance_trade_id"])
    db.commit()
    assert inserted == 2
    db.close()


def test_upsert_uniform_rows_conflict_update_unchanged(client, auth_headers):
    """Sanity: normalization must not disturb the normal uniform-key path,
    including the on-conflict update of update_fields."""
    acc_id = _mk_account(client, auth_headers)
    db = TestSession()
    user_id = get_account_user_id(db, acc_id)

    upsert(db, Trade, [_row(acc_id, user_id, "uni_1")],
           ["user_id", "binance_trade_id"], ["profit_loss"])
    db.commit()
    upsert(db, Trade, [_row(acc_id, user_id, "uni_1", profit_loss=99.0)],
           ["user_id", "binance_trade_id"], ["profit_loss"])
    db.commit()

    t = db.query(Trade).filter(Trade.binance_trade_id == "uni_1").first()
    assert t.profit_loss == 99.0
    db.close()
