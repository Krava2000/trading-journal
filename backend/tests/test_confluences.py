import pytest


@pytest.fixture
def confluence(client, auth_headers):
    resp = client.post("/api/confluences/", json={
        "name": "Fibonacci 61.8%",
        "description": "Golden ratio retracement",
        "color": "#F59E0B",
    }, headers=auth_headers)
    return resp.json()


def test_create_confluence(client, auth_headers):
    resp = client.post("/api/confluences/", json={"name": "Key Level", "color": "#3B82F6"}, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Key Level"
    assert data["color"] == "#3B82F6"
    assert data["description"] is None


def test_get_confluences(client, auth_headers, confluence):
    resp = client.get("/api/confluences/", headers=auth_headers)
    assert resp.status_code == 200
    assert any(c["name"] == "Fibonacci 61.8%" for c in resp.json())


def test_get_confluences_empty(client, auth_headers):
    resp = client.get("/api/confluences/", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == []


def test_update_confluence(client, auth_headers, confluence):
    resp = client.patch(f"/api/confluences/{confluence['id']}", json={"name": "Updated Name", "color": "#EF4444"}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["name"] == "Updated Name"
    assert resp.json()["color"] == "#EF4444"


def test_update_confluence_clears_description(client, auth_headers, confluence):
    """Explicit null wipes description. Pre-fix the PATCH used exclude_none
    and kept the old value."""
    assert confluence["description"] == "Golden ratio retracement"
    resp = client.patch(f"/api/confluences/{confluence['id']}", json={"description": None}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["description"] is None


def test_delete_confluence(client, auth_headers, confluence):
    resp = client.delete(f"/api/confluences/{confluence['id']}", headers=auth_headers)
    assert resp.status_code == 204

    resp = client.get("/api/confluences/", headers=auth_headers)
    assert not any(c["id"] == confluence["id"] for c in resp.json())


def test_delete_confluence_linked_to_trade(client, auth_headers, account, confluence):
    """Deleting a confluence that is attached to a trade must cascade-remove the
    trade_confluences link rows. Pre-fix the un-cascaded ``trade_links``
    relationship tried to NULL the NOT-NULL ``confluence_id`` and raised an
    IntegrityError (NotNullViolation) — regression for the prod Sentry crash."""
    trade = client.post("/api/trades/", json={
        "symbol": "EURUSD",
        "direction": "buy",
        "entry_price": 1.1000,
        "exit_price": 1.1050,
        "lots": 0.1,
        "profit_loss": 50.0,
        "open_time": "2026-01-15T10:00:00",
        "close_time": "2026-01-15T12:00:00",
        "status": "closed",
        "account_id": account["id"],
        "confluence_ids": [confluence["id"]],
    }, headers=auth_headers).json()
    assert len(trade["confluences"]) == 1

    resp = client.delete(f"/api/confluences/{confluence['id']}", headers=auth_headers)
    assert resp.status_code == 204

    # Confluence gone, and the trade no longer carries the dangling link.
    assert not any(c["id"] == confluence["id"] for c in client.get("/api/confluences/", headers=auth_headers).json())
    refreshed = client.get(f"/api/trades/{trade['id']}", headers=auth_headers).json()
    assert refreshed["confluences"] == []


def test_confluences_isolated_per_user(client, auth_headers, confluence):
    # Second user shouldn't see first user's confluences
    client.post("/api/auth/register", json={"email": "u2@test.com", "username": "user2", "password": "pass1234"})
    r = client.post("/api/auth/login", json={"username": "user2", "password": "pass1234"})
    h2 = {"Authorization": f"Bearer {r.cookies['access_token']}"}

    resp = client.get("/api/confluences/", headers=h2)
    assert resp.json() == []


def test_confluence_unauthorized(confluence):
    """Fresh client with no cookies/headers should get 401."""
    from fastapi.testclient import TestClient
    from backend.main import app
    fresh = TestClient(app)
    resp = fresh.get("/api/confluences/")
    assert resp.status_code == 401
