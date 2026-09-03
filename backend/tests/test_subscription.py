"""Tests for subscription system."""
import sys
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def test_get_subscription_auto_creates_free(client):
    """Getting subscription should auto-create free plan for new user."""
    client.post("/api/auth/register", json={
        "email": "freesub@test.com",
        "username": "freesubuser",
        "password": "pass1234",
    })
    resp = client.post("/api/auth/login", json={"username": "freesubuser", "password": "pass1234"})
    token = resp.cookies["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.get("/api/subscription/", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["plan"] == "free"
    assert data["status"] == "active"


def test_subscription_created_on_register(client):
    """Registration should create a free subscription."""
    client.post("/api/auth/register", json={
        "email": "newsub@test.com",
        "username": "newsub",
        "password": "pass1234",
    })
    resp = client.post("/api/auth/login", json={"username": "newsub", "password": "pass1234"})
    token = resp.cookies["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    client.cookies.clear()

    resp = client.get("/api/subscription/", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["plan"] == "free"


def test_admin_change_plan(client, admin_headers):
    """Admin should be able to change user's plan."""
    # Register a trader user
    client.post("/api/auth/register", json={
        "email": "trader2@test.com",
        "username": "trader2",
        "password": "secret123",
    })
    resp = client.post("/api/auth/login", json={"username": "trader2", "password": "secret123"})
    trader_token = resp.cookies["access_token"]
    trader_headers = {"Authorization": f"Bearer {trader_token}"}

    # Clear cookies so admin_headers Authorization header works
    client.cookies.clear()

    # Get trader user ID
    resp = client.get("/api/admin/users?search=trader2", headers=admin_headers)
    assert resp.status_code == 200, f"Admin users search failed: {resp.json()}"
    user_id = resp.json()["items"][0]["id"]

    # Change to pro
    resp = client.patch(f"/api/admin/subscriptions/{user_id}", json={"plan": "pro"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["plan"] == "pro"

    # Verify user sees pro (clear cookies again to use trader token)
    client.cookies.clear()
    resp = client.get("/api/subscription/", headers=trader_headers)
    assert resp.json()["plan"] == "pro"


def test_admin_change_plan_back_to_free(client, admin_headers):
    """Admin should be able to set plan back to free."""
    # Register a trader user
    client.post("/api/auth/register", json={
        "email": "trader3@test.com",
        "username": "trader3",
        "password": "secret123",
    })
    client.cookies.clear()

    resp = client.get("/api/admin/users?search=trader3", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]

    # Set to pro then back to free
    client.patch(f"/api/admin/subscriptions/{user_id}", json={"plan": "pro"}, headers=admin_headers)
    resp = client.patch(f"/api/admin/subscriptions/{user_id}", json={"plan": "free"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["plan"] == "free"


def test_non_admin_cannot_change_plan(client, auth_headers):
    """Regular user should not be able to change plans."""
    client.cookies.clear()
    resp = client.patch("/api/admin/subscriptions/1", json={"plan": "pro"}, headers=auth_headers)
    assert resp.status_code == 403


def test_admin_list_subscriptions(client, admin_headers):
    """Admin should see all subscriptions."""
    client.cookies.clear()
    resp = client.get("/api/admin/subscriptions", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)


def test_subscription_unauthenticated(client):
    """Unauthenticated request should be rejected."""
    resp = client.get("/api/subscription/")
    assert resp.status_code in (401, 403)


def test_admin_stats_shows_plan_counts(client, admin_headers):
    """Admin stats should show correct plan counts."""
    client.cookies.clear()
    resp = client.get("/api/admin/stats", headers=admin_headers)
    data = resp.json()
    assert "users_by_plan" in data
    assert "free" in data["users_by_plan"]
    assert "pro" in data["users_by_plan"]
