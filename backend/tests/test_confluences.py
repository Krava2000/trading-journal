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


def test_confluences_isolated_per_user(client, auth_headers, confluence):
    # Second user shouldn't see first user's confluences
    client.post("/api/auth/register", json={"email": "u2@test.com", "username": "user2", "password": "pass1234"})
    r = client.post("/api/auth/login", json={"username": "user2", "password": "pass1234"})
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}

    resp = client.get("/api/confluences/", headers=h2)
    assert resp.json() == []


def test_confluence_unauthorized(confluence):
    """Fresh client with no cookies/headers should get 401."""
    from fastapi.testclient import TestClient
    from backend.main import app
    fresh = TestClient(app)
    resp = fresh.get("/api/confluences/")
    assert resp.status_code == 401
