"""build_fx_scope: per-request factors converting each trade into one currency
(pinned rates: 1 USD = 7 CNY)."""
import pytest
from sqlalchemy import func

from backend.analytics_helpers import NET_PNL, build_fx_scope
from backend.models import Trade
from backend.tests.conftest import TestSession


def _acc(client, headers, name, currency):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": 0, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl=100.0, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00", **over,
    }
    r = client.post("/api/trades/", json=body, headers=headers)
    assert r.status_code == 201, r.text


def _scope(ids, to):
    db = TestSession()
    try:
        return build_fx_scope(db, ids, to)
    finally:
        db.close()


def test_all_usd_scope_is_identity_and_keeps_plain_net_pnl(client, auth_headers):
    aid = _acc(client, auth_headers, "USD", "USD")
    _trade(client, auth_headers, aid)
    fx = _scope([aid], "USD")
    assert fx.is_identity
    assert fx.pnl is NET_PNL          # fast path: SQL identical to pre-conversion


def test_factors_follow_trade_then_account_currency(client, auth_headers):
    usd = _acc(client, auth_headers, "USD", "USD")
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny)                     # NULL → the account's CNY
    _trade(client, auth_headers, cny, currency="USD")     # explicit
    _trade(client, auth_headers, cny, currency="USDT")    # stablecoin
    fx = _scope([usd, cny], "USD")
    assert not fx.is_identity
    assert fx.currency == "USD"
    assert fx.account_factor(usd) == 1.0
    assert fx.account_factor(cny) == pytest.approx(1 / 7.0)
    assert fx.row_factor(None, cny) == pytest.approx(1 / 7.0)
    assert fx.row_factor("", cny) == pytest.approx(1 / 7.0)   # empty = the account's
    assert fx.row_factor("USD", cny) == 1.0
    assert fx.row_factor("USDT", cny) == 1.0
    assert fx.default == 1.0


def test_target_currency_scales_the_default(client, auth_headers):
    usd = _acc(client, auth_headers, "USD", "USD")
    fx = _scope([usd], "CNY")
    assert fx.account_factor(usd) == pytest.approx(7.0)
    assert fx.default == pytest.approx(7.0)


def test_empty_scope_is_identity():
    assert _scope([], "CNY").is_identity


def test_sql_factor_converts_inside_the_database(client, auth_headers):
    usd = _acc(client, auth_headers, "USD", "USD")
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, usd, 100.0)                  # 100 USD
    _trade(client, auth_headers, cny, 700.0)                  # 700 CNY = 100 USD
    _trade(client, auth_headers, cny, 100.0, currency="USD")  # 100 USD
    _trade(client, auth_headers, cny, 7.0, currency="")       # 7 CNY (account's) = 1 USD
    db = TestSession()
    try:
        fx = build_fx_scope(db, [usd, cny], "USD")
        total = db.query(func.sum(fx.pnl)).filter(Trade.account_id.in_([usd, cny])).scalar()
    finally:
        db.close()
    assert total == pytest.approx(301.0)
