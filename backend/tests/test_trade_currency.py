"""A trade's P&L currency as the API reports it: its own currency when set,
else its account's (the NULL-means-"same as the account" rule of Trade.currency)."""
from backend.models import Trade
from backend.tests.conftest import TestSession

TRADE = {
    "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10, "exit_price": 1.11,
    "lots": 1.0, "profit_loss": 700.0, "status": "closed",
    "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00",
}


def _cny_account(client, headers):
    r = client.post("/api/accounts/", json={"name": "Yuan", "initial_balance": 0, "currency": "CNY"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_null_trade_currency_reports_the_account_currency(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    r = client.post("/api/trades/", json={**TRADE, "account_id": aid}, headers=auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["currency"] == "CNY"
    assert body["account_currency"] == "CNY"
    db = TestSession()
    try:  # resolved on read only — the row keeps NULL ("same as the account")
        assert db.get(Trade, body["id"]).currency is None
    finally:
        db.close()


def test_explicit_trade_currency_wins(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    r = client.post("/api/trades/", json={**TRADE, "account_id": aid, "currency": "USD"}, headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["currency"] == "USD"
    assert r.json()["account_currency"] == "CNY"


def test_empty_trade_currency_counts_as_the_accounts(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    r = client.post("/api/trades/", json={**TRADE, "account_id": aid, "currency": ""}, headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["currency"] == "CNY"


def test_list_and_detail_report_the_effective_currency(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    tid = client.post("/api/trades/", json={**TRADE, "account_id": aid}, headers=auth_headers).json()["id"]
    items = client.get("/api/trades/", headers=auth_headers).json()["items"]
    assert [t["currency"] for t in items] == ["CNY"]
    assert client.get(f"/api/trades/{tid}", headers=auth_headers).json()["currency"] == "CNY"
