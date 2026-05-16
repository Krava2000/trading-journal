import pytest

TRADE_PAYLOAD = {
    "symbol": "EURUSD",
    "direction": "buy",
    "entry_price": 1.1000,
    "exit_price": 1.1050,
    "lots": 0.1,
    "profit_loss": 50.0,
    "open_time": "2026-01-15T10:00:00",
    "close_time": "2026-01-15T12:00:00",
    "status": "closed",
}


@pytest.fixture
def trade(client, auth_headers, account):
    payload = {**TRADE_PAYLOAD, "account_id": account["id"]}
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    return resp.json()


def test_create_trade(client, auth_headers, account):
    payload = {**TRADE_PAYLOAD, "account_id": account["id"]}
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["symbol"] == "EURUSD"
    assert data["direction"] == "buy"
    assert data["profit_loss"] == 50.0
    assert data["confluences"] == []


def test_get_trades(client, auth_headers, trade):
    resp = client.get("/api/trades/", headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()) >= 1


def test_get_trades_filter_symbol(client, auth_headers, account):
    for symbol in ["EURUSD", "GBPUSD", "XAUUSD"]:
        client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": account["id"], "symbol": symbol}, headers=auth_headers)

    resp = client.get("/api/trades/?symbol=EUR", headers=auth_headers)
    data = resp.json()
    assert all("EUR" in t["symbol"] for t in data["items"])


def test_get_single_trade(client, auth_headers, trade):
    resp = client.get(f"/api/trades/{trade['id']}", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["id"] == trade["id"]


def test_update_trade(client, auth_headers, trade):
    resp = client.patch(f"/api/trades/{trade['id']}", json={"notes": "Good trade", "profit_loss": 75.0}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["notes"] == "Good trade"
    assert resp.json()["profit_loss"] == 75.0


def test_update_trade_clears_nullable_field(client, auth_headers, trade):
    """Regression: sending null for a nullable field (notes/emotion/setup/…)
    must clear it on the server. Pre-fix the PATCH handler used
    exclude_none, silently dropping the null and keeping the old value."""
    # Seed a value first
    r = client.patch(f"/api/trades/{trade['id']}", json={"notes": "seed", "emotion": "calm"}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["notes"] == "seed"
    assert r.json()["emotion"] == "calm"

    # Clear via explicit null
    r = client.patch(f"/api/trades/{trade['id']}", json={"notes": None, "emotion": None}, headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["notes"] is None
    assert body["emotion"] is None

    # And a reload confirms the DB, not just the response
    r = client.get(f"/api/trades/{trade['id']}", headers=auth_headers)
    assert r.json()["notes"] is None
    assert r.json()["emotion"] is None


def test_update_trade_omitted_field_is_preserved(client, auth_headers, trade):
    """Fields NOT included in the PATCH body must stay untouched —
    exclude_unset only strips what the client omitted, not what it nulled."""
    client.patch(f"/api/trades/{trade['id']}", json={"notes": "keep me"}, headers=auth_headers)
    # Second patch does not mention notes at all
    r = client.patch(f"/api/trades/{trade['id']}", json={"profit_loss": 42.0}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["notes"] == "keep me"
    assert r.json()["profit_loss"] == 42.0


def test_delete_trade(client, auth_headers, trade):
    resp = client.delete(f"/api/trades/{trade['id']}", headers=auth_headers)
    assert resp.status_code == 204
    resp = client.get(f"/api/trades/{trade['id']}", headers=auth_headers)
    assert resp.status_code == 404


def test_trade_not_accessible_by_other_user(client, account, trade):
    # Register second user
    client.post("/api/auth/register", json={"email": "other@test.com", "username": "other", "password": "pass1234"})
    resp2 = client.post("/api/auth/login", json={"username": "other", "password": "pass1234"})
    headers2 = {"Authorization": f"Bearer {resp2.json()['access_token']}"}

    resp = client.get(f"/api/trades/{trade['id']}", headers=headers2)
    assert resp.status_code == 404


def test_analytics_empty(client, auth_headers):
    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["total_trades"] == 0


def test_analytics_with_trades(client, auth_headers, account):
    for pl in [100.0, -50.0, 200.0]:
        client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": account["id"], "profit_loss": pl}, headers=auth_headers)

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    data = resp.json()
    assert data["total_trades"] == 3
    assert data["winning_trades"] == 2
    assert data["losing_trades"] == 1
    assert data["total_profit_loss"] == 250.0


def test_create_trade_with_confluences(client, auth_headers, account):
    # Create confluence first
    c = client.post("/api/confluences/", json={"name": "Fibo 61.8", "color": "#3B82F6"}, headers=auth_headers).json()

    payload = {**TRADE_PAYLOAD, "account_id": account["id"], "confluence_ids": [c["id"]]}
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert len(data["confluences"]) == 1
    assert data["confluences"][0]["name"] == "Fibo 61.8"


def test_update_trade_confluences(client, auth_headers, account, trade):
    c1 = client.post("/api/confluences/", json={"name": "Key Level", "color": "#EF4444"}, headers=auth_headers).json()
    c2 = client.post("/api/confluences/", json={"name": "Trend", "color": "#10B981"}, headers=auth_headers).json()

    resp = client.patch(f"/api/trades/{trade['id']}", json={"confluence_ids": [c1["id"], c2["id"]]}, headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()["confluences"]) == 2

    # Remove all confluences
    resp = client.patch(f"/api/trades/{trade['id']}", json={"confluence_ids": []}, headers=auth_headers)
    assert len(resp.json()["confluences"]) == 0


# ---------------------------------------------------------------------------
# PnL filter (breakeven_threshold, min_pnl, max_pnl)
# ---------------------------------------------------------------------------

def _post_trade(client, auth_headers, account_id, symbol, pnl, status="closed", open_time="2026-01-02T10:00:00"):
    payload = {
        "account_id": account_id,
        "symbol": symbol,
        "direction": "buy",
        "entry_price": 1.10,
        "exit_price": 1.11 if pnl is None or pnl >= 0 else 1.09,
        "lots": 1.0,
        "profit_loss": pnl,
        "status": status,
        "open_time": open_time,
        "close_time": "2026-01-02T11:00:00" if status == "closed" else None,
    }
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert resp.status_code == 201, f"Failed to create trade: {resp.text}"
    return resp.json()


def test_pnl_filter_off_is_noop(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,  open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -4.0, open_time="2026-01-03T10:00:00")
    baseline = client.get("/api/trades/", headers=auth_headers).json()
    with_zero = client.get("/api/trades/?breakeven_threshold=0", headers=auth_headers).json()
    assert baseline["total"] == with_zero["total"] == 2
    assert with_zero["pnl_filter_excluded_count"] == 0


def test_pnl_filter_breakeven_band(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,   open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -4.0,  open_time="2026-01-03T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", 10.0,  open_time="2026-01-04T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -20.0, open_time="2026-01-05T10:00:00")
    data = client.get("/api/trades/?breakeven_threshold=5", headers=auth_headers).json()
    assert data["total"] == 2
    assert data["pnl_filter_excluded_count"] == 2
    pnls = sorted(t["profit_loss"] for t in data["items"])
    assert pnls == [-20.0, 10.0]


def test_pnl_filter_min_pnl_min_winner(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 5.0,   open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", 15.0,  open_time="2026-01-03T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -20.0, open_time="2026-01-04T10:00:00")
    data = client.get("/api/trades/?min_pnl=10", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["items"][0]["profit_loss"] == 15.0


def test_pnl_filter_max_pnl_max_loser(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 50.0,  open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -5.0,  open_time="2026-01-03T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -15.0, open_time="2026-01-04T10:00:00")
    data = client.get("/api/trades/?max_pnl=-10", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["items"][0]["profit_loss"] == -15.0


def test_pnl_filter_range(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,   open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", 10.0,  open_time="2026-01-03T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", 100.0, open_time="2026-01-04T10:00:00")
    data = client.get("/api/trades/?min_pnl=5&max_pnl=50", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["items"][0]["profit_loss"] == 10.0


def test_pnl_filter_boundary_inclusive(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 5.0,   open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -5.0,  open_time="2026-01-03T10:00:00")
    be = client.get("/api/trades/?breakeven_threshold=5", headers=auth_headers).json()
    assert be["total"] == 2
    mw = client.get("/api/trades/?min_pnl=5", headers=auth_headers).json()
    assert mw["total"] == 1 and mw["items"][0]["profit_loss"] == 5.0


def test_pnl_filter_negative_threshold_clamped(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,  open_time="2026-01-02T10:00:00")
    data = client.get("/api/trades/?breakeven_threshold=-10", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 0


def test_pnl_filter_does_not_touch_open_trades(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 2.0,  open_time="2026-01-02T10:00:00")
    open_payload = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy",
        "entry_price": 1.10, "lots": 1.0, "status": "open",
        "open_time": "2026-01-03T10:00:00",
    }
    resp = client.post("/api/trades/", json=open_payload, headers=auth_headers)
    assert resp.status_code == 201
    data = client.get("/api/trades/?breakeven_threshold=5", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 1
    assert data["items"][0]["status"] == "open"


# ---------------------------------------------------------------------------
# Multi-account scope (account_id accepts CSV)
# ---------------------------------------------------------------------------

def test_get_trades_csv_account_filter(client, auth_headers, account):
    aid = account["id"]
    resp = client.post(
        "/api/accounts/",
        json={"name": "Second", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    aid2 = resp.json()["id"]
    resp = client.post(
        "/api/accounts/",
        json={"name": "Third", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    aid3 = resp.json()["id"]

    for acc in (aid, aid2, aid3):
        client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": acc, "symbol": f"SYM{acc}"}, headers=auth_headers)

    single = client.get(f"/api/trades/?account_id={aid}", headers=auth_headers).json()
    assert single["total"] == 1

    csv_two = client.get(f"/api/trades/?account_id={aid},{aid2}", headers=auth_headers).json()
    assert csv_two["total"] == 2
    returned_aids = {t["account_id"] for t in csv_two["items"]}
    assert returned_aids == {aid, aid2}

    all_trades = client.get("/api/trades/", headers=auth_headers).json()
    assert all_trades["total"] == 3


def test_get_trades_csv_silently_ignores_unowned_ids(client, auth_headers, account):
    aid = account["id"]
    client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": aid}, headers=auth_headers)
    data = client.get(f"/api/trades/?account_id={aid},99999", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["items"][0]["account_id"] == aid


def test_get_trades_csv_malformed_falls_back_to_all(client, auth_headers, account):
    aid = account["id"]
    client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": aid}, headers=auth_headers)
    data = client.get("/api/trades/?account_id=abc,xyz", headers=auth_headers).json()
    assert data["total"] == 1
