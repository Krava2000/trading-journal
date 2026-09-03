"""Tests for the accounts router (/accounts/)."""


def test_create_account(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "My Account",
        "initial_balance": 5000.0,
        "account_type": "demo",
        "currency": "EUR",
    }, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["id"] is not None
    assert data["name"] == "My Account"
    assert data["initial_balance"] == 5000.0
    assert data["account_type"] == "demo"
    assert data["currency"] == "EUR"
    assert data["is_active"] is True


def test_list_accounts(client, auth_headers):
    client.post("/api/accounts/", json={
        "name": "Account A",
        "initial_balance": 1000.0,
    }, headers=auth_headers)
    client.post("/api/accounts/", json={
        "name": "Account B",
        "initial_balance": 2000.0,
    }, headers=auth_headers)

    resp = client.get("/api/accounts/", headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 2


def test_list_accounts_stable_ascending_order(client, auth_headers):
    """Accounts must come back in stable creation (id) order so the dashboard
    cards don't reshuffle after a sync UPDATEs a row.

    NOTE: the reshuffle only reproduces on Postgres (unordered seq-scan order
    shifts after an UPDATE). SQLite returns insertion order regardless, so this
    can't *fail* pre-fix here — it guards the ORDER BY contract on every backend
    so a regression that drops or flips it is caught.
    """
    ids = []
    for name in ("A", "B", "C", "D"):
        r = client.post("/api/accounts/", json={"name": name, "initial_balance": 1000.0}, headers=auth_headers)
        ids.append(r.json()["id"])

    first = [a["id"] for a in client.get("/api/accounts/", headers=auth_headers).json()]
    assert first == sorted(ids)  # ascending creation order

    # Touch an early account the way a sync would (balance update), then re-list
    # — the order must be identical, not reshuffled.
    client.patch(f"/api/accounts/{ids[0]}", json={"current_balance": 9999.0}, headers=auth_headers)
    second = [a["id"] for a in client.get("/api/accounts/", headers=auth_headers).json()]
    assert second == first


def test_get_single_account(client, auth_headers, account):
    resp = client.get(f"/api/accounts/{account['id']}", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == account["id"]
    assert data["name"] == "Test Account"
    assert data["initial_balance"] == 10000.0


def test_update_account(client, auth_headers, account):
    resp = client.patch(f"/api/accounts/{account['id']}", json={
        "name": "Renamed Account",
        "current_balance": 12000.0,
    }, headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Renamed Account"
    assert data["current_balance"] == 12000.0


def test_delete_account(client, auth_headers, account):
    resp = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers)
    assert resp.status_code == 204

    resp = client.get(f"/api/accounts/{account['id']}", headers=auth_headers)
    assert resp.status_code == 404


def test_delete_account_cascades_trades(client, auth_headers, account):
    # Create a trade on this account
    trade_resp = client.post("/api/trades/", json={
        "account_id": account["id"],
        "symbol": "XAUUSD",
        "direction": "buy",
        "entry_price": 2000.0,
        "lots": 1.0,
        "open_time": "2026-03-01T10:00:00",
    }, headers=auth_headers)
    assert trade_resp.status_code == 201
    trade_id = trade_resp.json()["id"]

    # Delete the account
    resp = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers)
    assert resp.status_code == 204

    # Trade should be gone too
    resp = client.get(f"/api/trades/{trade_id}", headers=auth_headers)
    assert resp.status_code == 404


def test_delete_account_with_trades_and_children_cascades(client, auth_headers, account):
    """Regression test: deleting an account with trades that have related
    rows (confluences, rule checks) must cascade through ALL dependents.
    Previously raw SQL DELETE bypassed ORM cascade and failed in production
    (where SQLite enforces foreign_keys=ON). Tests verify children are gone.
    """
    from backend.tests.conftest import TestSession
    from backend.models import Trade, TradeConfluence, TradeRuleCheck

    # Create a confluence and a rule
    conf_resp = client.post("/api/confluences/", json={"name": "FVG", "color": "#3B82F6"}, headers=auth_headers)
    assert conf_resp.status_code in (200, 201)
    conf_id = conf_resp.json()["id"]

    rule_resp = client.post("/api/rules/", json={"name": "Wait for confirmation", "color": "#3B82F6"}, headers=auth_headers)
    assert rule_resp.status_code in (200, 201)
    rule_id = rule_resp.json()["id"]

    # Create a trade with a confluence
    trade_resp = client.post("/api/trades/", json={
        "account_id": account["id"],
        "symbol": "XAUUSD",
        "direction": "buy",
        "entry_price": 2000.0,
        "exit_price": 2010.0,
        "lots": 1.0,
        "profit_loss": 100.0,
        "open_time": "2026-03-01T10:00:00",
        "confluence_ids": [conf_id],
    }, headers=auth_headers)
    assert trade_resp.status_code == 201
    trade_id = trade_resp.json()["id"]

    # Add a rule check for this trade
    rc_resp = client.put(
        f"/api/rules/checks/{trade_id}",
        json=[{"rule_id": rule_id, "followed": True}],
        headers=auth_headers,
    )
    assert rc_resp.status_code in (200, 201)

    # Verify child rows exist before deletion
    db = TestSession()
    try:
        assert db.query(Trade).filter(Trade.id == trade_id).count() == 1
        assert db.query(TradeConfluence).filter(TradeConfluence.trade_id == trade_id).count() == 1
        assert db.query(TradeRuleCheck).filter(TradeRuleCheck.trade_id == trade_id).count() == 1
    finally:
        db.close()

    # Delete the account
    resp = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers)
    assert resp.status_code == 204, f"Delete failed: {resp.status_code} {resp.text}"

    # ALL children must be gone — this catches raw-SQL DELETE that doesn't cascade
    db = TestSession()
    try:
        assert db.query(Trade).filter(Trade.id == trade_id).count() == 0, "Trade not cascaded"
        assert db.query(TradeConfluence).filter(TradeConfluence.trade_id == trade_id).count() == 0, "TradeConfluence not cascaded"
        assert db.query(TradeRuleCheck).filter(TradeRuleCheck.trade_id == trade_id).count() == 0, "TradeRuleCheck not cascaded"
    finally:
        db.close()


def test_account_isolation_between_users(client, registered_user):
    # Login as user 1
    resp = client.post("/api/auth/login", json=registered_user)
    headers1 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}

    # Create an account as user 1
    resp = client.post("/api/accounts/", json={
        "name": "User1 Account",
        "initial_balance": 10000.0,
    }, headers=headers1)
    assert resp.status_code == 201
    acct_id = resp.json()["id"]

    # Register and login a second user
    client.post("/api/auth/register", json={
        "email": "other@test.com",
        "username": "other",
        "password": "pass1234",
    })
    resp = client.post("/api/auth/login", json={
        "username": "other",
        "password": "pass1234",
    })
    headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}

    # User 2 should not see user 1's accounts
    resp = client.get("/api/accounts/", headers=headers2)
    assert resp.status_code == 200
    assert len(resp.json()) == 0

    # User 2 cannot access user 1's account directly
    resp = client.get(f"/api/accounts/{acct_id}", headers=headers2)
    assert resp.status_code == 404

    # User 2 cannot update user 1's account
    resp = client.patch(f"/api/accounts/{acct_id}", json={
        "name": "Hacked",
    }, headers=headers2)
    assert resp.status_code == 404

    # User 2 cannot delete user 1's account
    resp = client.delete(f"/api/accounts/{acct_id}", headers=headers2)
    assert resp.status_code == 404


def test_create_account_with_mt5_fields_password_not_returned(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "MT5 Account",
        "initial_balance": 5000.0,
        "mt5_login": 12345678,
        "mt5_password": "supersecret",
        "mt5_server": "ICMarkets-Demo",
    }, headers=auth_headers)
    # MT5 credential validation may fail in test env (no MT5 terminal),
    # so this may return 400. If it returns 201, password must not be exposed.
    if resp.status_code == 201:
        data = resp.json()
        assert data["mt5_login"] == 12345678
        assert data["mt5_server"] == "ICMarkets-Demo"
        # mt5_password is intentionally excluded from AccountOut
        assert "mt5_password" not in data
    else:
        # MT5 validation failed — that's expected without a running terminal
        assert resp.status_code == 400


def test_bybit_api_key_masking(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "Bybit Account",
        "initial_balance": 1000.0,
        "bybit_api_key": "abcd1234efgh5678",
        "bybit_api_secret": "secretvalue12345",
    }, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    # Key should be masked: first 4 + **** + last 4
    assert data["bybit_api_key"] == "abcd****5678"
    # Secret is not returned in AccountOut
    assert "bybit_api_secret" not in data


def test_get_account_not_found(client, auth_headers):
    resp = client.get("/api/accounts/99999", headers=auth_headers)
    assert resp.status_code == 404


def test_unauthenticated_access_rejected(client):
    resp = client.get("/api/accounts/")
    assert resp.status_code in (401, 403)
