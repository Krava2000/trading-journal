"""Tests for setup checklist feature (confluence check items + trade setup checks)."""

import pytest


@pytest.fixture
def confluence(client, auth_headers):
    resp = client.post("/api/confluences/", json={
        "name": "FVG",
        "description": "Fair Value Gap",
        "color": "#8B5CF6",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


@pytest.fixture
def trade(client, auth_headers, account):
    resp = client.post("/api/trades/", json={
        "account_id": account["id"],
        "symbol": "EURUSD",
        "direction": "buy",
        "entry_price": 1.1000,
        "lots": 0.1,
        "open_time": "2026-04-10T10:00:00Z",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


# ── Check item CRUD ──────────────────────────────────────────────────────────

def test_add_check_item(client, auth_headers, confluence):
    resp = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Range > 50$",
        "order_index": 0,
    }, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Range > 50$"
    assert data["order_index"] == 0
    assert data["id"] > 0


def test_check_items_returned_with_confluence(client, auth_headers, confluence):
    client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Morning session only",
    }, headers=auth_headers)
    client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Not on Monday",
    }, headers=auth_headers)

    resp = client.get("/api/confluences/", headers=auth_headers)
    assert resp.status_code == 200
    confs = resp.json()
    fvg = next(c for c in confs if c["id"] == confluence["id"])
    assert len(fvg["check_items"]) == 2
    names = {item["name"] for item in fvg["check_items"]}
    assert names == {"Morning session only", "Not on Monday"}


def test_delete_check_item(client, auth_headers, confluence):
    resp = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "To delete",
    }, headers=auth_headers)
    item_id = resp.json()["id"]

    resp = client.delete(f"/api/confluences/checks/{item_id}", headers=auth_headers)
    assert resp.status_code == 204

    # Verify it's gone
    resp = client.get("/api/confluences/", headers=auth_headers)
    fvg = next(c for c in resp.json() if c["id"] == confluence["id"])
    assert len(fvg["check_items"]) == 0


def test_delete_confluence_cascades_check_items(client, auth_headers, confluence):
    """Deleting a confluence should cascade-delete its check items."""
    client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Will be cascaded",
    }, headers=auth_headers)

    resp = client.delete(f"/api/confluences/{confluence['id']}", headers=auth_headers)
    assert resp.status_code == 204

    # Verify check items are gone via direct DB query
    from backend.tests.conftest import TestSession
    from backend.models import ConfluenceCheckItem
    db = TestSession()
    remaining = db.query(ConfluenceCheckItem).filter(
        ConfluenceCheckItem.confluence_id == confluence["id"]
    ).count()
    db.close()
    assert remaining == 0


def test_add_check_item_wrong_confluence(client, auth_headers):
    """Adding a check item to a non-existent confluence returns 404."""
    resp = client.post("/api/confluences/99999/checks", json={
        "name": "Should fail",
    }, headers=auth_headers)
    assert resp.status_code == 404


# ── Trade setup checks ───────────────────────────────────────────────────────

def test_save_and_get_setup_checks(client, auth_headers, confluence, trade):
    # Create check items
    r1 = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Range > 50$",
    }, headers=auth_headers)
    r2 = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Morning session",
    }, headers=auth_headers)
    item1_id = r1.json()["id"]
    item2_id = r2.json()["id"]

    # Save checks for a trade
    resp = client.put(f"/api/confluences/setup-checks/{trade['id']}", json=[
        {"check_item_id": item1_id, "followed": True},
        {"check_item_id": item2_id, "followed": False},
    ], headers=auth_headers)
    assert resp.status_code == 200
    checks = resp.json()
    assert len(checks) == 2

    # Retrieve checks
    resp = client.get(f"/api/confluences/setup-checks/{trade['id']}", headers=auth_headers)
    assert resp.status_code == 200
    checks = resp.json()
    assert len(checks) == 2
    by_item = {c["check_item_id"]: c["followed"] for c in checks}
    assert by_item[item1_id] is True
    assert by_item[item2_id] is False


def test_save_empty_clears_checks(client, auth_headers, confluence, trade):
    """Saving an empty array should clear all existing checks."""
    r1 = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Item",
    }, headers=auth_headers)
    item_id = r1.json()["id"]

    # Save one check
    client.put(f"/api/confluences/setup-checks/{trade['id']}", json=[
        {"check_item_id": item_id, "followed": True},
    ], headers=auth_headers)

    # Save empty array — should clear
    resp = client.put(f"/api/confluences/setup-checks/{trade['id']}", json=[], headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == []

    # Verify cleared
    resp = client.get(f"/api/confluences/setup-checks/{trade['id']}", headers=auth_headers)
    assert resp.json() == []


def test_save_replaces_previous_checks(client, auth_headers, confluence, trade):
    """PUT replaces all previous checks, not appends."""
    r1 = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Item A",
    }, headers=auth_headers)
    r2 = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Item B",
    }, headers=auth_headers)
    id_a = r1.json()["id"]
    id_b = r2.json()["id"]

    # Save item A
    client.put(f"/api/confluences/setup-checks/{trade['id']}", json=[
        {"check_item_id": id_a, "followed": True},
    ], headers=auth_headers)

    # Replace with item B
    client.put(f"/api/confluences/setup-checks/{trade['id']}", json=[
        {"check_item_id": id_b, "followed": False},
    ], headers=auth_headers)

    resp = client.get(f"/api/confluences/setup-checks/{trade['id']}", headers=auth_headers)
    checks = resp.json()
    assert len(checks) == 1
    assert checks[0]["check_item_id"] == id_b
    assert checks[0]["followed"] is False


def test_delete_trade_cascades_setup_checks(client, auth_headers, confluence, trade):
    """Deleting a trade should cascade-delete its setup checks."""
    r1 = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Item",
    }, headers=auth_headers)
    item_id = r1.json()["id"]

    client.put(f"/api/confluences/setup-checks/{trade['id']}", json=[
        {"check_item_id": item_id, "followed": True},
    ], headers=auth_headers)

    # Delete the trade
    client.delete(f"/api/trades/{trade['id']}", headers=auth_headers)

    # Verify setup checks are gone via direct DB query
    from backend.tests.conftest import TestSession
    from backend.models import TradeSetupCheck
    db = TestSession()
    remaining = db.query(TradeSetupCheck).filter(
        TradeSetupCheck.trade_id == trade["id"]
    ).count()
    db.close()
    assert remaining == 0


def test_delete_check_item_cascades_trade_checks(client, auth_headers, confluence, trade):
    """Deleting a check item should cascade-delete all trade checks referencing it."""
    r1 = client.post(f"/api/confluences/{confluence['id']}/checks", json={
        "name": "Will be deleted",
    }, headers=auth_headers)
    item_id = r1.json()["id"]

    client.put(f"/api/confluences/setup-checks/{trade['id']}", json=[
        {"check_item_id": item_id, "followed": True},
    ], headers=auth_headers)

    # Delete the check item
    client.delete(f"/api/confluences/checks/{item_id}", headers=auth_headers)

    # Verify trade setup checks for this item are gone
    resp = client.get(f"/api/confluences/setup-checks/{trade['id']}", headers=auth_headers)
    assert resp.json() == []


def test_setup_check_wrong_trade(client, auth_headers, confluence):
    """Saving checks for a non-existent trade returns 404."""
    resp = client.put("/api/confluences/setup-checks/99999", json=[], headers=auth_headers)
    assert resp.status_code == 404


# ── Edit / reorder ───────────────────────────────────────────────────────────

@pytest.fixture
def other_client(client):
    """A second user on its own client, so cookies don't cross-contaminate."""
    resp = client.post("/api/auth/register", json={
        "email": "intruder@test.com",
        "username": "intruder",
        "password": "secret123",
    })
    assert resp.status_code == 201
    from fastapi.testclient import TestClient
    from backend.main import app
    c2 = TestClient(app)
    c2.post("/api/auth/login", json={"username": "intruder", "password": "secret123"})
    return c2


def _add(client, auth_headers, confluence_id, name, **extra):
    resp = client.post(f"/api/confluences/{confluence_id}/checks",
                       json={"name": name, **extra}, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


def _items(client, auth_headers, confluence_id):
    confs = client.get("/api/confluences/", headers=auth_headers).json()
    return next(c for c in confs if c["id"] == confluence_id)["check_items"]


def test_rename_check_item_keeps_position(client, auth_headers, confluence):
    """PATCH with only `name` must not reset order_index to 0."""
    _add(client, auth_headers, confluence["id"], "A", order_index=0)
    _add(client, auth_headers, confluence["id"], "B", order_index=1)
    c = _add(client, auth_headers, confluence["id"], "C", order_index=2)

    resp = client.patch(f"/api/confluences/checks/{c['id']}",
                        json={"name": "  C renamed  "}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["name"] == "C renamed"
    assert resp.json()["order_index"] == 2
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["A", "B", "C renamed"]


def test_rename_check_item_rejects_blank_name(client, auth_headers, confluence):
    item = _add(client, auth_headers, confluence["id"], "Keep me")
    resp = client.patch(f"/api/confluences/checks/{item['id']}",
                        json={"name": "   "}, headers=auth_headers)
    assert resp.status_code == 422
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["Keep me"]


def test_add_without_order_index_appends_to_end(client, auth_headers, confluence):
    a = _add(client, auth_headers, confluence["id"], "A")
    _add(client, auth_headers, confluence["id"], "B")
    _add(client, auth_headers, confluence["id"], "C")
    client.delete(f"/api/confluences/checks/{a['id']}", headers=auth_headers)

    d = _add(client, auth_headers, confluence["id"], "D")
    assert d["order_index"] == 3
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["B", "C", "D"]


def test_reorder_check_items(client, auth_headers, confluence):
    a = _add(client, auth_headers, confluence["id"], "A")
    b = _add(client, auth_headers, confluence["id"], "B")
    c = _add(client, auth_headers, confluence["id"], "C")

    resp = client.put(f"/api/confluences/{confluence['id']}/checks/order",
                      json={"item_ids": [c["id"], a["id"], b["id"]]}, headers=auth_headers)
    assert resp.status_code == 200
    assert [(i["name"], i["order_index"]) for i in resp.json()] == [("C", 0), ("A", 1), ("B", 2)]
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["C", "A", "B"]


@pytest.mark.parametrize("shape", ["missing", "extra", "duplicate", "foreign"])
def test_reorder_rejects_bad_id_set(client, auth_headers, confluence, shape):
    a = _add(client, auth_headers, confluence["id"], "A")
    b = _add(client, auth_headers, confluence["id"], "B")
    other = client.post("/api/confluences/", json={"name": "Other", "color": "#10B981"},
                        headers=auth_headers).json()
    foreign = _add(client, auth_headers, other["id"], "X")
    ids = {
        "missing": [a["id"]],
        "extra": [a["id"], b["id"], 999999],
        "duplicate": [a["id"], a["id"]],
        "foreign": [a["id"], foreign["id"]],
    }[shape]

    resp = client.put(f"/api/confluences/{confluence['id']}/checks/order",
                      json={"item_ids": ids}, headers=auth_headers)
    assert resp.status_code == 400
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["A", "B"]


def test_reorder_other_users_confluence_404(client, auth_headers, confluence, other_client):
    a = _add(client, auth_headers, confluence["id"], "A")
    resp = other_client.put(f"/api/confluences/{confluence['id']}/checks/order",
                            json={"item_ids": [a["id"]]})
    assert resp.status_code == 404
