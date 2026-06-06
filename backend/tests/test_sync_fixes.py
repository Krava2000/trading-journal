"""Regression tests for sync-engine correctness fixes.

Covers three audited bugs:
  1. MT5: concurrent ``sync_accounts_now`` calls must be serialized over the
     single shared terminal (no two ``_sync_one`` runs at once).
  2. MT5: ``_group_deals`` must aggregate partial closes / scale-ins instead of
     keeping a single fill per position.
  3. cTrader: a closing deal whose opening deal is outside the fetch window must
     recover the real ``open_time`` instead of falling back to ``close_time``.
"""
from __future__ import annotations

import sys
import threading
import time
import types
from datetime import datetime, timezone

import pytest

from backend.ctrader_client import DealRecord


# ── Fakes ───────────────────────────────────────────────────────────────────

def _fake_mt5_module():
    m = types.ModuleType("MetaTrader5")
    m.DEAL_TYPE_BUY = 0
    m.DEAL_TYPE_SELL = 1
    m.DEAL_ENTRY_IN = 0
    m.DEAL_ENTRY_OUT = 1
    m.shutdown = lambda: None
    return m


def _deal_obj(*, dtype, entry, position_id, price, volume, commission=0.0,
              profit=0.0, swap=0.0, time_s, symbol="EURUSD"):
    return types.SimpleNamespace(
        type=dtype, entry=entry, position_id=position_id, symbol=symbol,
        price=price, volume=volume, commission=commission, profit=profit,
        swap=swap, time=time_s,
    )


# ── Fix 1: MT5 terminal serialization ─────────────────────────────────────────

class TestMt5SyncSerialization:
    def test_concurrent_syncs_do_not_overlap(self, monkeypatch):
        """Two overlapping sync_accounts_now calls must never drive the single
        MT5 terminal at the same time — _sync_one runs are serialized."""
        from backend import mt5_sync

        monkeypatch.setitem(sys.modules, "MetaTrader5", _fake_mt5_module())

        account = types.SimpleNamespace(id=1, name="A", user_id=1)

        class _Query:
            def filter(self, *a, **k):
                return self

            def first(self):
                return account

        class _Session:
            def query(self, *a, **k):
                return _Query()

            def close(self):
                pass

        monkeypatch.setattr("backend.database.SessionLocal", _Session)
        monkeypatch.setattr(mt5_sync, "_notify", lambda *a, **k: None)

        state = {"active": 0, "max": 0}
        guard = threading.Lock()

        def fake_sync_one(mt5, db, acc, last_synced):
            with guard:
                state["active"] += 1
                state["max"] = max(state["max"], state["active"])
            time.sleep(0.05)
            with guard:
                state["active"] -= 1

        monkeypatch.setattr(mt5_sync, "_sync_one", fake_sync_one)

        t1 = threading.Thread(target=mt5_sync.sync_accounts_now, args=([1],))
        t2 = threading.Thread(target=mt5_sync.sync_accounts_now, args=([1],))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert state["max"] == 1, "two syncs drove the terminal concurrently"


# ── Fix 2: MT5 partial-close / scale-in aggregation ───────────────────────────

class TestMt5GroupDeals:
    def setup_method(self):
        # _group_deals does `import MetaTrader5 as mt5` internally.
        sys.modules["MetaTrader5"] = _fake_mt5_module()

    def teardown_method(self):
        sys.modules.pop("MetaTrader5", None)

    def test_single_open_single_close_unchanged(self):
        from backend import mt5_sync

        deals = [
            _deal_obj(dtype=0, entry=0, position_id=3, price=100.0, volume=1.0,
                      commission=-1.0, time_s=1000),
            _deal_obj(dtype=1, entry=1, position_id=3, price=105.0, volume=1.0,
                      commission=-1.0, profit=50.0, swap=-0.25, time_s=2000),
        ]
        new_trades, close_updates = mt5_sync._group_deals(deals)
        assert close_updates == []
        assert len(new_trades) == 1
        t = new_trades[0]
        assert t["status"] == "closed"
        assert t["direction"] == "buy"
        assert t["entry_price"] == pytest.approx(100.0)
        assert t["exit_price"] == pytest.approx(105.0)
        assert t["lots"] == pytest.approx(1.0)
        assert t["profit_loss"] == pytest.approx(50.0)
        assert t["commission"] == pytest.approx(-2.0)
        assert t["swap"] == pytest.approx(-0.25)

    def test_partial_close_sums_fills(self):
        """Open 2 lots, close 1 at +100 then 1 at +150 → one trade with the
        full P&L, volume, commission and swap, not just the last fill."""
        from backend import mt5_sync

        deals = [
            _deal_obj(dtype=0, entry=0, position_id=1, price=100.0, volume=2.0,
                      commission=-2.0, time_s=1000),
            _deal_obj(dtype=1, entry=1, position_id=1, price=101.0, volume=1.0,
                      commission=-1.0, profit=100.0, swap=-0.5, time_s=2000),
            _deal_obj(dtype=1, entry=1, position_id=1, price=102.0, volume=1.0,
                      commission=-1.0, profit=150.0, swap=-0.5, time_s=3000),
        ]
        new_trades, _ = mt5_sync._group_deals(deals)
        assert len(new_trades) == 1
        t = new_trades[0]
        assert t["status"] == "closed"
        assert t["lots"] == pytest.approx(2.0)
        assert t["profit_loss"] == pytest.approx(250.0)
        assert t["commission"] == pytest.approx(-4.0)       # -2 open + -1 + -1
        assert t["swap"] == pytest.approx(-1.0)             # -0.5 + -0.5
        assert t["exit_price"] == pytest.approx(101.5)      # vwap (101+102)/2
        assert t["close_time"] == datetime.fromtimestamp(3000, tz=timezone.utc)
        assert t["open_time"] == datetime.fromtimestamp(1000, tz=timezone.utc)

    def test_scale_in_uses_volume_weighted_entry(self):
        """Two entries (1 lot @100, 1 lot @110), closed together → entry VWAP
        105, total volume 2, summed commission."""
        from backend import mt5_sync

        deals = [
            _deal_obj(dtype=0, entry=0, position_id=2, price=100.0, volume=1.0,
                      commission=-1.0, time_s=1000),
            _deal_obj(dtype=0, entry=0, position_id=2, price=110.0, volume=1.0,
                      commission=-1.0, time_s=1500),
            _deal_obj(dtype=1, entry=1, position_id=2, price=120.0, volume=2.0,
                      commission=-2.0, profit=300.0, swap=-1.0, time_s=2000),
        ]
        new_trades, _ = mt5_sync._group_deals(deals)
        assert len(new_trades) == 1
        t = new_trades[0]
        assert t["lots"] == pytest.approx(2.0)
        assert t["entry_price"] == pytest.approx(105.0)
        assert t["exit_price"] == pytest.approx(120.0)
        assert t["profit_loss"] == pytest.approx(300.0)
        assert t["commission"] == pytest.approx(-4.0)
        assert t["status"] == "closed"

    def test_partial_still_open_marked_open(self):
        """Closes that don't cover the opened volume → position still open;
        no realized P&L / exit yet (recovered when fully closed later)."""
        from backend import mt5_sync

        deals = [
            _deal_obj(dtype=0, entry=0, position_id=4, price=100.0, volume=2.0,
                      commission=-2.0, time_s=1000),
            _deal_obj(dtype=1, entry=1, position_id=4, price=101.0, volume=1.0,
                      commission=-1.0, profit=100.0, time_s=2000),
        ]
        new_trades, _ = mt5_sync._group_deals(deals)
        assert len(new_trades) == 1
        t = new_trades[0]
        assert t["status"] == "open"
        assert t["profit_loss"] is None
        assert t["exit_price"] is None
        assert t["close_time"] is None
        assert t["lots"] == pytest.approx(2.0)

    def test_close_only_position_sums_into_close_update(self):
        """Position with only ENTRY_OUT deals in the window aggregates into one
        close_update with summed P&L/commission/swap."""
        from backend import mt5_sync

        deals = [
            _deal_obj(dtype=1, entry=1, position_id=9, price=101.0, volume=1.0,
                      commission=-1.0, profit=100.0, swap=-0.5, time_s=2000),
            _deal_obj(dtype=1, entry=1, position_id=9, price=103.0, volume=1.0,
                      commission=-1.0, profit=150.0, swap=-0.5, time_s=3000),
        ]
        new_trades, close_updates = mt5_sync._group_deals(deals)
        assert new_trades == []
        assert len(close_updates) == 1
        u = close_updates[0]
        assert u["mt5_ticket"] == 9
        assert u["profit_loss"] == pytest.approx(250.0)
        assert u["commission_extra"] == pytest.approx(-2.0)
        assert u["swap"] == pytest.approx(-1.0)
        assert u["exit_price"] == pytest.approx(102.0)  # vwap
        assert u["close_time"] == datetime.fromtimestamp(3000, tz=timezone.utc)


# ── Fix 3: cTrader open_time recovery ─────────────────────────────────────────

def _ct_deal(*, deal_id, position_id, trade_side, created_ms,
             entry_price=None, execution_price=101.0, closed_lots=None,
             symbol_id=1):
    return DealRecord(
        deal_id=deal_id, position_id=position_id, order_id="o",
        symbol_id=symbol_id, trade_side=trade_side, volume=10_000,
        filled_volume=10_000, execution_price=execution_price,
        commission=-100.0, gross_profit=10_000.0, swap=0.0,
        balance_after=110_000.0, created_timestamp_ms=created_ms,
        close_position_entry_price=entry_price, close_position_lots=closed_lots,
    )


class TestCtraderOpenTimeRecovery:
    def setup_method(self):
        from backend import ctrader_sync
        ctrader_sync._OPEN_TIMES.clear()
        ctrader_sync._LAST_SYNC.clear()

    def teardown_method(self):
        from backend import ctrader_sync
        ctrader_sync._OPEN_TIMES.clear()
        ctrader_sync._LAST_SYNC.clear()

    def test_close_without_open_uses_known_open_time(self):
        from backend import ctrader_sync

        open_ms = 1_700_000_000_000
        close_ms = 1_700_003_600_000  # +1h
        close = _ct_deal(deal_id="c", position_id="pX", trade_side="SELL",
                         created_ms=close_ms, entry_price=100.0)

        rows = ctrader_sync._group_deals_into_trades(
            [close], {1: "EURUSD"}, account_id=1, user_id=1, currency="USD",
            known_open_times={"pX": open_ms},
        )
        assert len(rows) == 1
        assert rows[0]["open_time"] == datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc)
        assert rows[0]["close_time"] == datetime.fromtimestamp(close_ms / 1000, tz=timezone.utc)
        assert rows[0]["open_time"] < rows[0]["close_time"]

    def test_sync_one_remembers_open_time_across_cycles(self, monkeypatch):
        """Cycle 1 sees only the opening deal (position still open, no trade
        written). Cycle 2 sees only the closing deal — its open_time must come
        from cycle 1, not collapse to close_time."""
        from backend import ctrader_sync
        import backend.ctrader_client as cc

        open_ms = 1_700_000_000_000
        close_ms = 1_700_086_400_000  # +1 day

        scripts = [
            [_ct_deal(deal_id="o", position_id="pY", trade_side="BUY",
                      created_ms=open_ms, entry_price=None, closed_lots=None)],
            [_ct_deal(deal_id="c", position_id="pY", trade_side="SELL",
                      created_ms=close_ms, entry_price=100.0, closed_lots=10_000)],
        ]
        idx = {"i": 0}

        class _FakeClient:
            def __init__(self, **kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def list_symbols(self):
                return {1: "EURUSD"}

            def list_deals(self, frm, to):
                d = scripts[idx["i"]]
                idx["i"] += 1
                return d

            def list_orders(self, frm, to):
                return []

            def sl_tp_map_from_orders(self, orders):
                return {}

            def symbol_details(self, ids):
                return {1: {"lotSize": 100}}

            def account_info(self):
                return {"balance": 1000.0}

        monkeypatch.setattr(cc, "CTraderClient", _FakeClient)
        monkeypatch.setattr(ctrader_sync.ctrader_oauth, "refresh_if_needed",
                            lambda db, acc: "token")
        monkeypatch.setattr(ctrader_sync, "_notify", lambda *a, **k: None)

        captured: list[dict] = []

        def fake_upload(db, account_id, user_id, rows):
            captured.extend(rows)
            return len(rows)

        monkeypatch.setattr(ctrader_sync, "_upload_trades", fake_upload)

        account = types.SimpleNamespace(
            id=1, user_id=1, ctrader_account_id=123, ctrader_is_live=False,
            ctrader_needs_reauth=False, currency="USD", current_balance=0.0,
            timezone="UTC",
        )
        db = types.SimpleNamespace(commit=lambda: None)

        ctrader_sync._sync_one(db, account)   # cycle 1 — open only, no trade
        assert captured == []
        ctrader_sync._sync_one(db, account)   # cycle 2 — close only

        assert len(captured) == 1
        assert captured[0]["open_time"] == datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc)
        assert captured[0]["close_time"] == datetime.fromtimestamp(close_ms / 1000, tz=timezone.utc)

    def test_open_times_scoped_per_account(self, monkeypatch):
        """cTrader position_ids are per-account, not global. Account A's open
        for position "p1" must NOT be reused as account B's open_time for B's
        own (unrelated) position that happens to share the id "p1"."""
        from backend import ctrader_sync
        import backend.ctrader_client as cc

        a_open_ms = 1_700_000_000_000
        b_close_ms = 1_700_500_000_000
        scripts = [
            [_ct_deal(deal_id="oA", position_id="p1", trade_side="BUY",
                      created_ms=a_open_ms, entry_price=None, closed_lots=None)],
            [_ct_deal(deal_id="cB", position_id="p1", trade_side="SELL",
                      created_ms=b_close_ms, entry_price=100.0, closed_lots=10_000)],
        ]
        idx = {"i": 0}

        class _FakeClient:
            def __init__(self, **kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def list_symbols(self):
                return {1: "EURUSD"}

            def list_deals(self, frm, to):
                d = scripts[idx["i"]]
                idx["i"] += 1
                return d

            def list_orders(self, frm, to):
                return []

            def sl_tp_map_from_orders(self, orders):
                return {}

            def symbol_details(self, ids):
                return {1: {"lotSize": 100}}

            def account_info(self):
                return {"balance": 1000.0}

        monkeypatch.setattr(cc, "CTraderClient", _FakeClient)
        monkeypatch.setattr(ctrader_sync.ctrader_oauth, "refresh_if_needed",
                            lambda db, acc: "token")
        monkeypatch.setattr(ctrader_sync, "_notify", lambda *a, **k: None)

        captured: list[dict] = []
        monkeypatch.setattr(ctrader_sync, "_upload_trades",
                            lambda db, aid, uid, rows: captured.extend(rows) or len(rows))

        db = types.SimpleNamespace(commit=lambda: None)
        acc_a = types.SimpleNamespace(id=1, user_id=1, ctrader_account_id=11,
                                      ctrader_is_live=False, ctrader_needs_reauth=False,
                                      currency="USD", current_balance=0.0, timezone="UTC")
        acc_b = types.SimpleNamespace(id=2, user_id=2, ctrader_account_id=22,
                                      ctrader_is_live=False, ctrader_needs_reauth=False,
                                      currency="USD", current_balance=0.0, timezone="UTC")

        ctrader_sync._sync_one(db, acc_a)   # records A's open for p1
        ctrader_sync._sync_one(db, acc_b)   # closes B's p1 — must not see A's open

        assert len(captured) == 1
        # B has no remembered open for its own p1 → falls back to its close time,
        # NOT account A's open timestamp.
        assert captured[0]["open_time"] == datetime.fromtimestamp(b_close_ms / 1000, tz=timezone.utc)


# ── Fix 2b: _backfill_close_data must respect partial-still-open positions ─────

class TestMt5BackfillCloseData:
    def _open_trade(self, db, account_id, user_id, *, ticket, lots, commission):
        from backend.models import Trade, TradeDirection, TradeStatus
        t = Trade(
            account_id=account_id, user_id=user_id, symbol="EURUSD",
            direction=TradeDirection.buy, status=TradeStatus.open,
            entry_price=100.0, exit_price=None, lots=lots,
            profit_loss=None, commission=commission, swap=0.0,
            open_time=datetime(2026, 3, 10, 9, tzinfo=timezone.utc),
            close_time=None, currency="USD", source="sync", mt5_ticket=ticket,
        )
        db.add(t)
        db.commit()
        return t.id

    def _make_account(self, client, auth_headers):
        from backend.tests.conftest import TestSession
        from backend.models import Account
        resp = client.post("/api/accounts/", json={
            "name": "MT5", "initial_balance": 1000, "account_type": "real", "currency": "USD",
        }, headers=auth_headers)
        acc_id = resp.json()["id"]
        db = TestSession()
        user_id = db.query(Account.user_id).filter(Account.id == acc_id).scalar()
        return acc_id, user_id, db

    def test_does_not_close_partial_still_open_position(self, client, auth_headers):
        """A 2-lot open position with only a 1-lot closing deal in history must
        stay open — backfill must not present it as a closed 2-lot trade."""
        from backend import mt5_sync
        from backend.models import Trade, TradeStatus

        acc_id, user_id, db = self._make_account(client, auth_headers)
        self._open_trade(db, acc_id, user_id, ticket=5001, lots=2.0, commission=-2.0)

        fake = _fake_mt5_module()
        fake.history_deals_get = lambda a, b: [
            _deal_obj(dtype=1, entry=1, position_id=5001, price=101.0, volume=1.0,
                      commission=-1.0, profit=100.0, time_s=1000),
        ]
        mt5_sync._backfill_close_data(fake, db, acc_id, "MT5")

        t = db.query(Trade).filter(Trade.mt5_ticket == 5001).first()
        assert t.status == TradeStatus.open
        assert t.profit_loss is None
        db.close()

    def test_closes_and_sums_when_fills_cover_volume(self, client, auth_headers):
        """A 2-lot open position whose closing deals (1 + 1 lot) cover the
        volume is closed with summed P&L / commission, not a single fill."""
        from backend import mt5_sync
        from backend.models import Trade, TradeStatus

        acc_id, user_id, db = self._make_account(client, auth_headers)
        self._open_trade(db, acc_id, user_id, ticket=5002, lots=2.0, commission=-2.0)

        fake = _fake_mt5_module()
        fake.history_deals_get = lambda a, b: [
            _deal_obj(dtype=1, entry=1, position_id=5002, price=101.0, volume=1.0,
                      commission=-1.0, profit=100.0, swap=-0.5, time_s=1000),
            _deal_obj(dtype=1, entry=1, position_id=5002, price=103.0, volume=1.0,
                      commission=-1.0, profit=150.0, swap=-0.5, time_s=2000),
        ]
        mt5_sync._backfill_close_data(fake, db, acc_id, "MT5")

        t = db.query(Trade).filter(Trade.mt5_ticket == 5002).first()
        assert t.status == TradeStatus.closed
        assert t.profit_loss == pytest.approx(250.0)
        assert t.commission == pytest.approx(-4.0)   # -2 open + -1 + -1
        assert t.swap == pytest.approx(-1.0)
        assert t.exit_price == pytest.approx(102.0)  # vwap
        db.close()
