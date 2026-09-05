"""Tests for cTrader sync engine (backend/ctrader_sync.py).

Focused on the deterministic pieces: deal-to-trade grouping and composite
per-user dedup. The Twisted-backed `CTraderClient` is mocked wholesale —
smoke testing against the real cTrader Open API lives outside CI (see
plans/ctrader_integration.md §9 Manual smoke).
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from backend import ctrader_sync
from backend.ctrader_client import DealRecord
from backend.tests.conftest import TestSession


# ── Deal factory ──────────────────────────────────────────────────────────────

def _deal(
    *, deal_id: str, position_id: str, order_id: str = "o",
    symbol_id: int = 1, trade_side: str = "SELL",
    volume: int = 10_000, filled_volume: int = 10_000,
    execution_price: float = 101.0, commission: float = -200.0,  # -2.00 in account ccy
    gross_profit: float = 10000.0,                               # 100.00 profit
    swap: float = 0.0, balance_after: float = 110000.0,
    created_ms: int = 1_700_000_000_000,
    entry_price: float | None = 100.0, closed_lots: int | None = 10_000,
    money_digits: int = 2, close_money_digits: int | None = None,
) -> DealRecord:
    return DealRecord(
        deal_id=deal_id,
        position_id=position_id,
        order_id=order_id,
        symbol_id=symbol_id,
        trade_side=trade_side,
        volume=volume,
        filled_volume=filled_volume,
        execution_price=execution_price,
        commission=commission,
        gross_profit=gross_profit,
        swap=swap,
        balance_after=balance_after,
        created_timestamp_ms=created_ms,
        close_position_entry_price=entry_price,
        close_position_lots=closed_lots,
        money_digits=money_digits,
        close_money_digits=close_money_digits if close_money_digits is not None else money_digits,
    )


# ── Grouping ──────────────────────────────────────────────────────────────────

class TestGroupDealsIntoTrades:
    def test_simple_closed_position(self):
        """One opening + one closing deal → one Trade, direction inverted from
        the closing-side, entry from closePositionDetail, exit from the close."""
        deals = [
            _deal(deal_id="d1", position_id="p1", trade_side="BUY",
                  created_ms=1_700_000_000_000,
                  entry_price=None, closed_lots=None),                 # open
            _deal(deal_id="d2", position_id="p1", trade_side="SELL",
                  created_ms=1_700_003_600_000,                         # +1h
                  entry_price=100.0, execution_price=101.0,
                  gross_profit=10000.0, commission=-100.0),             # close
        ]
        symbols = {1: "EURUSD"}
        rows = ctrader_sync._group_deals_into_trades(
            deals, symbols, account_id=10, user_id=7, currency="USD"
        )
        assert len(rows) == 1
        r = rows[0]
        assert r["ctrader_deal_id"] == "d2"            # closing deal drives the ID
        assert r["symbol"] == "EURUSD"
        # Closing SELL deal closes a BUY position → Trade.direction = buy
        assert r["direction"].value == "buy"
        assert r["entry_price"] == 100.0
        assert r["exit_price"] == 101.0
        assert r["lots"] == pytest.approx(100.0)        # 10000/100
        assert r["profit_loss"] == pytest.approx(100.0) # 10000 cents → $100
        assert r["commission"] == pytest.approx(-1.0)   # -100 cents
        assert r["open_time"] == datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)
        assert r["close_time"] > r["open_time"]
        assert r["source"] == "sync"
        assert r["user_id"] == 7
        assert r["account_id"] == 10

    def test_money_digits_helper_present_zero_not_coerced(self):
        """moneyDigits=0 (JPY/HUF/KRW whole-unit accounts) is a legitimate value;
        it must NOT be coerced to the default 2, or P&L is divided by 100 instead
        of 1 (100x too small)."""
        from backend.ctrader_client import _money_digits

        class _Present:
            moneyDigits = 0
            def HasField(self, name): return True
        assert _money_digits(_Present(), 2) == 0

    def test_money_digits_helper_unset_uses_default(self):
        from backend.ctrader_client import _money_digits

        class _Unset:
            moneyDigits = 0           # proto3 scalar reads 0 when unset
            def HasField(self, name): return False
        assert _money_digits(_Unset(), 2) == 2

    def test_money_digits_helper_no_presence_trusts_value(self):
        """Objects without HasField (test fakes / non-proto) trust the value."""
        from backend.ctrader_client import _money_digits

        class _Plain:
            moneyDigits = 3
        assert _money_digits(_Plain(), 2) == 3

    def test_money_digits_helper_absent_attr_default(self):
        from backend.ctrader_client import _money_digits

        class _Empty:
            pass
        assert _money_digits(_Empty(), 2) == 2

    def test_money_digits_scales_monetary_values(self):
        """ProtoOADeal/closePositionDetail.moneyDigits is the monetary exponent;
        the engine must divide by 10**moneyDigits, not a hardcoded /100, or
        accounts whose moneyDigits != 2 get wrong P&L/commission/swap."""
        deals = [
            _deal(deal_id="o", position_id="p", trade_side="BUY",
                  entry_price=None, closed_lots=None),
            _deal(deal_id="c", position_id="p", trade_side="SELL",
                  entry_price=100.0, execution_price=101.0,
                  gross_profit=10000, commission=-300, swap=200,
                  money_digits=3, close_money_digits=3),  # divide by 10^3
        ]
        rows = ctrader_sync._group_deals_into_trades(
            deals, {1: "EURUSD"}, account_id=1, user_id=1, currency="USD"
        )
        r = rows[0]
        assert r["profit_loss"] == pytest.approx(10.0)   # 10000 / 10^3
        assert r["commission"] == pytest.approx(-0.3)    # -300 / 10^3
        assert r["swap"] == pytest.approx(0.2)           # 200 / 10^3

    def test_close_of_short_position_produces_sell_direction(self):
        deals = [
            _deal(deal_id="o", position_id="p2", trade_side="SELL",
                  entry_price=None, closed_lots=None),
            _deal(deal_id="c", position_id="p2", trade_side="BUY",
                  entry_price=100.0, execution_price=99.0),
        ]
        rows = ctrader_sync._group_deals_into_trades(
            deals, {1: "BTCUSD"}, account_id=1, user_id=1, currency="USD"
        )
        # Closing BUY deal closes a SELL position → Trade.direction = sell
        assert rows[0]["direction"].value == "sell"

    def test_partial_close_creates_two_trades_same_position(self):
        """Each closing deal of a position gets its own Trade row. Two
        separate ctrader_deal_id values so the composite unique doesn't
        collapse them."""
        deals = [
            _deal(deal_id="o", position_id="p", trade_side="BUY",
                  volume=20_000, entry_price=None, closed_lots=None,
                  created_ms=1_700_000_000_000),
            _deal(deal_id="c1", position_id="p", trade_side="SELL",
                  entry_price=100.0, closed_lots=8_000,
                  created_ms=1_700_000_100_000),
            _deal(deal_id="c2", position_id="p", trade_side="SELL",
                  entry_price=100.0, closed_lots=12_000,
                  created_ms=1_700_000_200_000),
        ]
        rows = ctrader_sync._group_deals_into_trades(
            deals, {1: "EURUSD"}, account_id=1, user_id=1, currency="USD"
        )
        assert len(rows) == 2
        ids = {r["ctrader_deal_id"] for r in rows}
        assert ids == {"c1", "c2"}
        # Each slice uses its own closedVolume
        lots_by_id = {r["ctrader_deal_id"]: r["lots"] for r in rows}
        assert lots_by_id["c1"] == pytest.approx(80.0)
        assert lots_by_id["c2"] == pytest.approx(120.0)
        # Both share the same open_time (from the opening deal)
        assert rows[0]["open_time"] == rows[1]["open_time"]

    def test_symbol_fallback_when_not_in_cache(self):
        """Unknown symbolId should fall back to a readable placeholder rather
        than exploding."""
        deals = [
            _deal(deal_id="o", position_id="x", symbol_id=99,
                  entry_price=None, closed_lots=None),
            _deal(deal_id="c", position_id="x", symbol_id=99),
        ]
        rows = ctrader_sync._group_deals_into_trades(
            deals, symbols={}, account_id=1, user_id=1, currency="USD"
        )
        assert rows[0]["symbol"] == "symbol#99"

    def test_opening_only_deals_yield_no_trades(self):
        """A position that's still open has no closing deal — nothing to
        write to the DB yet."""
        deals = [_deal(deal_id="o", position_id="p", entry_price=None, closed_lots=None)]
        rows = ctrader_sync._group_deals_into_trades(
            deals, {1: "EURUSD"}, account_id=1, user_id=1, currency="USD"
        )
        assert rows == []


# ── Upload / dedup ────────────────────────────────────────────────────────────

class TestUploadTrades:
    def test_reimport_same_deals_produces_zero_new(self, client, auth_headers):
        """Same deal synced twice must not duplicate — composite (user_id,
        ctrader_deal_id) upsert handles it. Using the real test DB so the
        constraint actually kicks in."""
        # Register user via fixture, create an account
        resp = client.post("/api/accounts/", json={
            "name": "cT", "initial_balance": 1000, "account_type": "real", "currency": "USD",
        }, headers=auth_headers)
        acc_id = resp.json()["id"]

        db = TestSession()
        from backend.models import Account
        user_id = db.query(Account.user_id).filter(Account.id == acc_id).scalar()

        row = {
            "account_id": acc_id,
            "user_id": user_id,
            "symbol": "EURUSD",
            "direction": __import__("backend.models", fromlist=["TradeDirection"]).TradeDirection.buy,
            "status": __import__("backend.models", fromlist=["TradeStatus"]).TradeStatus.closed,
            "entry_price": 1.10, "exit_price": 1.11, "lots": 1.0,
            "profit_loss": 100.0, "commission": 0.0, "swap": 0.0,
            "open_time": datetime(2026, 3, 10, 10, tzinfo=timezone.utc),
            "close_time": datetime(2026, 3, 10, 12, tzinfo=timezone.utc),
            "currency": "USD", "source": "sync",
            "ctrader_deal_id": "D-123",
        }
        n1 = ctrader_sync._upload_trades(db, acc_id, user_id, [dict(row)])
        n2 = ctrader_sync._upload_trades(db, acc_id, user_id, [dict(row)])
        assert n1 == 1
        assert n2 == 0
        from backend.models import Trade
        assert db.query(Trade).filter(Trade.account_id == acc_id).count() == 1
        db.close()

    def test_different_users_can_share_deal_id(self, client):
        """Composite unique is (user_id, ctrader_deal_id) — two different
        users may legitimately have trades with the same broker-assigned
        deal id."""
        from fastapi.testclient import TestClient
        from backend.main import app
        from backend.models import User, Subscription, Account, TradeDirection, TradeStatus, Trade

        def _setup(name, email):
            c = TestClient(app)
            c.post("/api/auth/register", json={"email": email, "username": name, "password": "secret123"})
            tok = c.post("/api/auth/login", json={"username": name, "password": "secret123"}).cookies["access_token"]
            h = {"Authorization": f"Bearer {tok}"}
            db = TestSession()
            uid = db.query(User.id).filter(User.username == name).scalar()
            sub = db.query(Subscription).filter(Subscription.user_id == uid).first()
            if sub:
                sub.plan = "pro"
            else:
                db.add(Subscription(user_id=uid, plan="pro", status="active"))
            db.commit(); db.close()
            acc = c.post("/api/accounts/", json={
                "name": name, "initial_balance": 1000, "account_type": "real", "currency": "USD",
            }, headers=h).json()
            return acc

        acc1 = _setup("alice", "a@t.com")
        acc2 = _setup("bob", "b@t.com")

        db = TestSession()
        uid1 = db.query(Account.user_id).filter(Account.id == acc1["id"]).scalar()
        uid2 = db.query(Account.user_id).filter(Account.id == acc2["id"]).scalar()
        assert uid1 != uid2

        shared = {
            "symbol": "BTCUSDT", "direction": TradeDirection.buy, "status": TradeStatus.closed,
            "entry_price": 70000.0, "exit_price": 71000.0, "lots": 0.1,
            "profit_loss": 100.0, "commission": 0.0, "swap": 0.0,
            "open_time": datetime(2026, 3, 10, 10, tzinfo=timezone.utc),
            "close_time": datetime(2026, 3, 10, 12, tzinfo=timezone.utc),
            "currency": "USD", "source": "sync",
            "ctrader_deal_id": "SHARED-1",
        }
        n1 = ctrader_sync._upload_trades(db, acc1["id"], uid1,
                                          [{**shared, "account_id": acc1["id"], "user_id": uid1}])
        n2 = ctrader_sync._upload_trades(db, acc2["id"], uid2,
                                          [{**shared, "account_id": acc2["id"], "user_id": uid2}])
        assert n1 == 1 and n2 == 1
        assert db.query(Trade).count() == 2
        db.close()


# ── Active-accounts filter ────────────────────────────────────────────────────

class TestActiveAccounts:
    def test_filters_out_non_ctrader_and_inactive(self, client, auth_headers):
        """Only accounts with ctrader_account_id + ctrader_refresh_token +
        is_active should show up in the sync iteration."""
        # Plain non-cTrader account — shouldn't match
        client.post("/api/accounts/", json={
            "name": "MT5", "initial_balance": 1000, "account_type": "real", "currency": "USD",
        }, headers=auth_headers)

        db = TestSession()
        from backend.models import User, Account
        user = db.query(User).filter(User.username == "trader").first()
        # A proper cTrader account + a disabled cTrader account
        db.add(Account(
            user_id=user.id, name="ct-ok", initial_balance=1, currency="USD",
            ctrader_account_id=111, ctrader_refresh_token="enc",
            is_active=True,
        ))
        db.add(Account(
            user_id=user.id, name="ct-off", initial_balance=1, currency="USD",
            ctrader_account_id=222, ctrader_refresh_token="enc",
            is_active=False,
        ))
        db.commit()

        active = ctrader_sync._active_accounts(db)
        assert len(active) == 1
        assert active[0].name == "ct-ok"
        db.close()


# ── Spotware rejections in _sync_one ─────────────────────────────────────────

class TestSyncOneSpotwareRejection:
    def _account(self, db, ctid: int):
        from backend.models import User, Account
        user = db.query(User).filter(User.username == "trader").first()
        acc = Account(
            user_id=user.id, name=f"ct-{ctid}", initial_balance=1, currency="USD",
            ctrader_account_id=ctid, ctrader_refresh_token="enc", is_active=True,
        )
        db.add(acc)
        db.commit()
        return acc

    def _client_raising(self, monkeypatch, exc):
        from backend import ctrader_client

        class RaisingClient:
            def __init__(self, **kwargs):
                pass

            def __enter__(self):
                raise exc

            def __exit__(self, *args):
                return False

        monkeypatch.setattr(ctrader_client, "CTraderClient", RaisingClient)
        monkeypatch.setattr("backend.ctrader_oauth.refresh_if_needed", lambda db, account: "tok")

    def test_dead_grant_flags_needs_reauth(self, client, auth_headers, monkeypatch):
        from backend.ctrader_client import CTraderApiError
        db = TestSession()
        try:
            acc = self._account(db, 3001)
            self._client_raising(monkeypatch, CTraderApiError("CH_ACCESS_TOKEN_INVALID", "Access token is invalid"))
            assert ctrader_sync._sync_one(db, acc) == 0
            db.refresh(acc)
            assert acc.ctrader_needs_reauth is True
        finally:
            db.close()

    def test_transient_spotware_error_does_not_flag(self, client, auth_headers, monkeypatch):
        from backend.ctrader_client import CTraderApiError
        db = TestSession()
        try:
            acc = self._account(db, 3002)
            self._client_raising(monkeypatch, CTraderApiError("TIMEOUT_ERROR", "Request timed out"))
            assert ctrader_sync._sync_one(db, acc) == 0
            db.refresh(acc)
            assert acc.ctrader_needs_reauth is False
        finally:
            db.close()
