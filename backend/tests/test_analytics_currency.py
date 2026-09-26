"""/trades/analytics converts every money field into the display currency per
trade BEFORE aggregating (spec 2026-09-26-multi-currency-cny-design.md).
Pinned rates (conftest): 1 USD = 7 CNY = 0.9 EUR."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.models import User
from backend.tests.conftest import TestSession


def _acc(client, headers, name, currency, initial=0.0):
    r = client.post("/api/accounts/", json={
        "name": name, "initial_balance": initial, "account_type": "real", "currency": currency,
    }, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade_body(aid, pnl, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00",
    }
    body.update(over)
    return body


def _trade(client, headers, aid, pnl, **over):
    r = client.post("/api/trades/", json=_trade_body(aid, pnl, **over), headers=headers)
    assert r.status_code == 201, r.text


def _analytics(client, headers, **params):
    r = client.get("/api/trades/analytics", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _actor(username, email, *, is_admin=False):
    """A fresh TestClient logged in (cookie) as a brand-new user."""
    from backend.routers.auth import login_limiter, register_limiter
    register_limiter._attempts.clear()
    login_limiter._attempts.clear()
    c = TestClient(app)
    c.cookies.clear()
    assert c.post("/api/auth/register", json={"email": email, "username": username, "password": "secret123"}).status_code == 201
    assert c.post("/api/auth/login", json={"username": username, "password": "secret123"}).status_code == 200
    db = TestSession()
    try:
        user = db.query(User).filter(User.username == username).first()
        uid = user.id
        if is_admin:
            user.is_admin = True
            db.commit()
    finally:
        db.close()
    return c, uid


def test_single_cny_account_in_cny_and_in_usd(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 700.0)
    _trade(client, auth_headers, cny, -140.0)

    a = _analytics(client, auth_headers, currency="CNY")
    assert a["currency"] == "CNY"
    assert a["total_profit_loss"] == pytest.approx(560.0)

    a = _analytics(client, auth_headers, currency="USD")
    assert a["currency"] == "USD"
    assert a["total_profit_loss"] == pytest.approx(80.0)
    assert a["avg_profit"] == pytest.approx(100.0)
    assert a["avg_loss"] == pytest.approx(-20.0)
    assert a["best_trade"] == pytest.approx(100.0)
    assert a["worst_trade"] == pytest.approx(-20.0)
    assert a["win_rate"] == pytest.approx(50.0)          # counts don't depend on currency


def test_mixed_usd_and_cny_accounts_are_exact(client, auth_headers):
    usd = _acc(client, auth_headers, "Dollars", "USD", initial=1000.0)
    cny = _acc(client, auth_headers, "Yuan", "CNY", initial=7000.0)
    _trade(client, auth_headers, usd, 100.0)
    _trade(client, auth_headers, cny, 700.0)

    a = _analytics(client, auth_headers, currency="USD")
    assert a["total_profit_loss"] == pytest.approx(200.0)
    assert a["by_symbol"] == [{"symbol": "EURUSD", "pl": pytest.approx(200.0)}]
    assert a["equity_curve"][-1]["equity"] == pytest.approx(200.0)
    assert sorted(a["closed_pnls"]) == [pytest.approx(100.0), pytest.approx(100.0)]
    assert sum(d["pnl"] for d in a["daily_pnl"]) == pytest.approx(200.0)
    assert a["initial_balance"] == pytest.approx(2000.0)    # 1000 USD + 7000 CNY

    a = _analytics(client, auth_headers, currency="CNY")
    assert a["total_profit_loss"] == pytest.approx(1400.0)
    assert a["initial_balance"] == pytest.approx(14000.0)


def test_explicit_trade_currency_beats_the_account(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 100.0, currency="USD")
    assert _analytics(client, auth_headers, currency="CNY")["total_profit_loss"] == pytest.approx(700.0)


def test_usdt_trade_converts_as_usd(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 100.0, currency="USDT")
    assert _analytics(client, auth_headers, currency="USD")["total_profit_loss"] == pytest.approx(100.0)


def test_pnl_filters_compare_in_the_display_currency(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 700.0)    # = 100 USD
    _trade(client, auth_headers, cny, 70.0)     # = 10 USD — raw 70 would pass min_pnl=50
    a = _analytics(client, auth_headers, currency="USD", min_pnl=50)
    assert a["total_trades"] == 1
    assert a["total_profit_loss"] == pytest.approx(100.0)
    assert a["pnl_filter_excluded_count"] == 1


def test_default_is_the_requesters_base_currency(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 700.0)
    a = _analytics(client, auth_headers)
    assert a["currency"] == "USD"
    assert a["total_profit_loss"] == pytest.approx(100.0)
    assert client.patch("/api/auth/me", json={"base_currency": "CNY"}, headers=auth_headers).status_code == 200
    a = _analytics(client, auth_headers)
    assert a["currency"] == "CNY"
    assert a["total_profit_loss"] == pytest.approx(700.0)


def test_unsupported_currency_is_422(client, auth_headers):
    r = client.get("/api/trades/analytics", params={"currency": "XYZ"}, headers=auth_headers)
    assert r.status_code == 422


def test_empty_result_still_names_the_currency(client, auth_headers):
    _acc(client, auth_headers, "Yuan", "CNY")
    a = _analytics(client, auth_headers, currency="CNY")
    assert a["total_trades"] == 0
    assert a["currency"] == "CNY"


def test_all_usd_numbers_unchanged(client, auth_headers, account):
    _trade(client, auth_headers, account["id"], 100.0)
    _trade(client, auth_headers, account["id"], -40.0,
           open_time="2026-03-07T10:00:00", close_time="2026-03-07T12:00:00")
    assert _analytics(client, auth_headers) == _analytics(client, auth_headers, currency="USD")


def test_a_viewer_reads_someone_elses_data_in_their_own_currency():
    trader, trader_id = _actor("trader", "trader@test.com")
    admin, _ = _actor("admin", "admin@test.com", is_admin=True)
    acc = trader.post("/api/accounts/", json={"name": "T", "initial_balance": 0, "currency": "USD"}).json()["id"]
    assert trader.post("/api/trades/", json=_trade_body(acc, 90.0)).status_code == 201
    assert admin.patch("/api/auth/me", json={"base_currency": "EUR"}).status_code == 200

    a = admin.get(f"/api/trades/analytics?student_id={trader_id}").json()
    assert a["currency"] == "EUR"
    assert a["total_profit_loss"] == pytest.approx(81.0)
