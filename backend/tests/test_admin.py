"""Tests for admin panel functionality."""
import sys
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def test_user_has_is_admin_field(client, auth_headers):
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "is_admin" in data
    assert data["is_admin"] is False


def test_non_admin_cannot_access_admin_endpoint(client, auth_headers):
    resp = client.get("/api/admin/stats", headers=auth_headers)
    assert resp.status_code == 403


def test_admin_can_access_admin_endpoint(client, admin_headers):
    resp = client.get("/api/admin/stats", headers=admin_headers)
    assert resp.status_code == 200


def test_admin_stats_structure(client, admin_headers):
    resp = client.get("/api/admin/stats", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "total_users" in data
    assert "verified_users" in data
    assert "users_by_plan" in data
    assert "total_accounts" in data
    assert "total_trades" in data
    assert "new_users_today" in data
    assert "new_users_this_week" in data
    assert "new_users_this_month" in data
    assert data["total_users"] >= 1


def test_admin_stats_unauthenticated(client):
    resp = client.get("/api/admin/stats")
    assert resp.status_code in (401, 403)


def test_admin_list_users(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data
    assert data["total"] >= 2


def test_admin_list_users_search(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users?search=trader", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["username"] == "trader"


def test_admin_get_user_detail(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users?search=trader", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]
    resp = client.get(f"/api/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["username"] == "trader"
    assert "accounts" in data
    assert "trade_count" in data


def test_admin_update_user(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users?search=trader", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]
    resp = client.patch(f"/api/admin/users/{user_id}", json={"is_verified": True}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["is_verified"] is True


def test_admin_delete_user(client, admin_headers):
    client.post("/api/auth/register", json={"email": "delete@test.com", "username": "deleteme", "password": "pass1234"})
    resp = client.get("/api/admin/users?search=deleteme", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]
    resp = client.delete(f"/api/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 204
    resp = client.get(f"/api/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 404


def test_admin_cannot_delete_self(client, admin_headers):
    resp = client.get("/api/auth/me", headers=admin_headers)
    admin_id = resp.json()["id"]
    resp = client.delete(f"/api/admin/users/{admin_id}", headers=admin_headers)
    assert resp.status_code == 400


def test_non_admin_cannot_list_users(client, auth_headers):
    resp = client.get("/api/admin/users", headers=auth_headers)
    assert resp.status_code == 403


def test_feature_request_saved_to_db(client, auth_headers, admin_headers):
    from unittest.mock import patch
    with patch("backend.email_service.send_feature_request", return_value=True):
        client.post("/api/auth/feature-request", json={
            "title": "Dark mode",
            "description": "Please add dark mode",
        }, headers=auth_headers)

    resp = client.get("/api/admin/feature-requests", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1
    assert data[0]["title"] == "Dark mode"
    assert data[0]["status"] == "new"


def test_admin_update_feature_request_status(client, auth_headers, admin_headers):
    from unittest.mock import patch
    with patch("backend.email_service.send_feature_request", return_value=True):
        client.post("/api/auth/feature-request", json={
            "title": "Test feature",
            "description": "Test",
        }, headers=auth_headers)

    resp = client.get("/api/admin/feature-requests", headers=admin_headers)
    fr_id = resp.json()[0]["id"]

    resp = client.patch(f"/api/admin/feature-requests/{fr_id}", json={"status": "planned"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "planned"
