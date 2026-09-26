"""The trades list filters and sorts by P&L converted into the display currency
(pinned rates: 1 USD = 7 CNY)."""


def _acc(client, headers, name, currency):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": 0, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl):
    r = client.post("/api/trades/", json={
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00",
    }, headers=headers)
    assert r.status_code == 201, r.text


def _seed(client, headers):
    _trade(client, headers, _acc(client, headers, "Dollars", "USD"), 200.0)   # 200 USD
    _trade(client, headers, _acc(client, headers, "Yuan", "CNY"), 700.0)      # 100 USD


def test_pnl_sort_orders_by_converted_value(client, auth_headers):
    _seed(client, auth_headers)
    for cur in ("USD", "CNY"):
        items = client.get("/api/trades/", params={
            "sort_by": "profit_loss", "sort_dir": "desc", "currency": cur,
        }, headers=auth_headers).json()["items"]
        assert [t["profit_loss"] for t in items] == [200.0, 700.0], cur   # raw order would be 700, 200


def test_pnl_filter_compares_converted_value(client, auth_headers):
    _seed(client, auth_headers)
    body = client.get("/api/trades/", params={"min_pnl": 150, "currency": "USD"}, headers=auth_headers).json()
    assert body["total"] == 1
    assert body["items"][0]["profit_loss"] == 200.0
    assert body["pnl_filter_excluded_count"] == 1


def test_list_rejects_an_unsupported_currency(client, auth_headers):
    assert client.get("/api/trades/", params={"currency": "XYZ"}, headers=auth_headers).status_code == 422
