"""Tests for the tags router (/tags/)."""


def test_create_tag(client, auth_headers):
    resp = client.post("/api/tags/", json={
        "name": "Breakout",
        "color": "#FF5733",
    }, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["id"] is not None
    assert data["name"] == "Breakout"
    assert data["color"] == "#FF5733"


def test_list_tags(client, auth_headers):
    client.post("/api/tags/", json={"name": "Tag1", "color": "#111"}, headers=auth_headers)
    client.post("/api/tags/", json={"name": "Tag2", "color": "#222"}, headers=auth_headers)

    resp = client.get("/api/tags/", headers=auth_headers)
    assert resp.status_code == 200
    tags = resp.json()
    assert len(tags) == 2
    names = {t["name"] for t in tags}
    assert names == {"Tag1", "Tag2"}


def test_delete_tag(client, auth_headers):
    resp = client.post("/api/tags/", json={"name": "ToDelete", "color": "#000"}, headers=auth_headers)
    tag_id = resp.json()["id"]

    resp = client.delete(f"/api/tags/{tag_id}", headers=auth_headers)
    assert resp.status_code == 204

    # Verify it's gone
    resp = client.get("/api/tags/", headers=auth_headers)
    assert all(t["id"] != tag_id for t in resp.json())


def test_delete_tag_linked_to_trade(client, auth_headers, account):
    """Deleting a tag attached to a trade must cascade-remove the trade_tags link
    rows rather than NULL the NOT-NULL tag_id (same class of bug as the confluence
    delete IntegrityError crash)."""
    tag_id = client.post("/api/tags/", json={"name": "Linked", "color": "#000"}, headers=auth_headers).json()["id"]
    trade = client.post("/api/trades/", json={
        "account_id": account["id"],
        "symbol": "EURUSD",
        "direction": "buy",
        "entry_price": 1.1000,
        "lots": 0.1,
        "open_time": "2026-03-01T10:00:00",
        "tag_ids": [tag_id],
    }, headers=auth_headers).json()
    assert len(trade["tags"]) == 1

    resp = client.delete(f"/api/tags/{tag_id}", headers=auth_headers)
    assert resp.status_code == 204

    assert all(t["id"] != tag_id for t in client.get("/api/tags/", headers=auth_headers).json())
    refreshed = client.get(f"/api/trades/{trade['id']}", headers=auth_headers).json()
    assert refreshed["tags"] == []


def test_duplicate_tag_name_fails(client, auth_headers):
    client.post("/api/tags/", json={"name": "Unique", "color": "#AAA"}, headers=auth_headers)
    resp = client.post("/api/tags/", json={"name": "Unique", "color": "#BBB"}, headers=auth_headers)
    assert resp.status_code == 400
    assert "already exists" in resp.json()["detail"]


def test_tag_with_trade(client, auth_headers, account):
    # Create a tag
    tag_resp = client.post("/api/tags/", json={
        "name": "Scalp",
        "color": "#00FF00",
    }, headers=auth_headers)
    assert tag_resp.status_code == 201
    tag_id = tag_resp.json()["id"]

    # Create a trade without tags first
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

    # Assign tag via update
    patch_resp = client.patch(f"/api/trades/{trade_id}", json={
        "tag_ids": [tag_id],
    }, headers=auth_headers)
    assert patch_resp.status_code == 200

    # Fetch the trade and verify tag is attached
    get_resp = client.get(f"/api/trades/{trade_id}", headers=auth_headers)
    assert get_resp.status_code == 200
    trade = get_resp.json()
    assert len(trade["tags"]) == 1
    assert trade["tags"][0]["id"] == tag_id
    assert trade["tags"][0]["name"] == "Scalp"


def test_create_trade_with_tag_ids(client, auth_headers, account):
    """Verify that POST /trades/ with tag_ids returns tags correctly."""
    tag_resp = client.post("/api/tags/", json={"name": "Momentum", "color": "#F00"}, headers=auth_headers)
    tag_id = tag_resp.json()["id"]

    resp = client.post("/api/trades/", json={
        "account_id": account["id"],
        "symbol": "EURUSD",
        "direction": "sell",
        "entry_price": 1.1,
        "lots": 0.1,
        "open_time": "2026-03-01T10:00:00",
        "tag_ids": [tag_id],
    }, headers=auth_headers)
    assert resp.status_code == 201
    trade = resp.json()
    assert len(trade["tags"]) == 1
    assert trade["tags"][0]["name"] == "Momentum"
    assert trade["tags"][0]["color"] == "#F00"


def test_delete_nonexistent_tag(client, auth_headers):
    resp = client.delete("/api/tags/99999", headers=auth_headers)
    assert resp.status_code == 404


def test_create_tag_default_color(client, auth_headers):
    resp = client.post("/api/tags/", json={"name": "NoColor"}, headers=auth_headers)
    assert resp.status_code == 201
    assert resp.json()["color"] == "#3B82F6"
