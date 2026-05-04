"""Tests for /health and /health/detailed."""
from unittest.mock import patch


def test_health_public_no_auth(client):
    """/health responds without auth, returns ok+db+uptime_s, db up."""
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["db"] == "up"
    assert isinstance(body["uptime_s"], int)
    assert body["uptime_s"] >= 0


def test_health_db_down_returns_ok_false(client):
    """If DB falls over, return 200 with ok:false — UptimeRobot keyword
    check on `"ok":true` flips into an alert."""
    from backend.routers import health
    with patch.object(health, "_db_alive", return_value=False):
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False
        assert body["db"] == "down"


def test_health_detailed_requires_auth(client):
    r = client.get("/health/detailed")
    assert r.status_code == 401


def test_health_detailed_forbids_non_admin(client, auth_headers):
    r = client.get("/health/detailed", headers=auth_headers)
    assert r.status_code == 403


def test_health_detailed_admin_returns_payload(client, admin_headers):
    r = client.get("/health/detailed", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    # Pin the sync-status shape so a future refactor that drops a field
    # is caught here, not by the admin dashboard going blank.
    required = {"state", "accounts_done", "accounts_total"}
    for name in ("mt5", "bybit", "binance", "ctrader"):
        s = body["sync"][name]
        missing = required - s.keys()
        assert not missing, f"sync.{name} missing keys: {missing}"
    assert isinstance(body["ws_connections"], int)
    assert "env" in body
