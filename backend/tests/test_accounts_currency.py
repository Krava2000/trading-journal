"""A manual account's current balance = deposit + its trades' P&L, each trade
converted into the ACCOUNT's currency (pinned rates: 1 USD = 7 CNY)."""
import pytest


def _acc(client, headers, name, currency, initial):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": initial, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00", **over,
    }
    assert client.post("/api/trades/", json=body, headers=headers).status_code == 201


def test_manual_balance_converts_foreign_currency_trades(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY", 7000.0)
    _trade(client, auth_headers, cny, 700.0)                   # in the account's CNY
    _trade(client, auth_headers, cny, 100.0, currency="USD")   # 100 USD = 700 CNY
    listed = {a["id"]: a for a in client.get("/api/accounts/", headers=auth_headers).json()}
    assert listed[cny]["current_balance"] == pytest.approx(8400.0)
    one = client.get(f"/api/accounts/{cny}", headers=auth_headers).json()
    assert one["current_balance"] == pytest.approx(8400.0)


def test_same_currency_balance_is_unchanged(client, auth_headers):
    usd = _acc(client, auth_headers, "Dollars", "USD", 1000.0)
    _trade(client, auth_headers, usd, 50.0)
    _trade(client, auth_headers, usd, -20.0, commission=-1.0)
    listed = {a["id"]: a for a in client.get("/api/accounts/", headers=auth_headers).json()}
    assert listed[usd]["current_balance"] == pytest.approx(1029.0)
