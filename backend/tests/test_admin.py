"""Tests for admin panel functionality."""
import sys
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def test_user_has_is_admin_field(client, auth_headers):
    resp = client.get("/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "is_admin" in data
    assert data["is_admin"] is False


def test_non_admin_cannot_access_admin_endpoint(client, auth_headers):
    resp = client.get("/admin/stats", headers=auth_headers)
    assert resp.status_code == 403


def test_admin_can_access_admin_endpoint(client, admin_headers):
    resp = client.get("/admin/stats", headers=admin_headers)
    assert resp.status_code == 200


def test_admin_stats_structure(client, admin_headers):
    resp = client.get("/admin/stats", headers=admin_headers)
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
    resp = client.get("/admin/stats")
    assert resp.status_code in (401, 403)
