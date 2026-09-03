import pytest


def _create_rule(client, headers, name="No FOMO", color="#EF4444", order_index=0, description=None):
    return client.post("/api/rules/", json={
        "name": name,
        "description": description,
        "color": color,
        "order_index": order_index,
    }, headers=headers)


class TestRulesCRUD:

    def test_create_rule(self, client, auth_headers):
        resp = _create_rule(client, auth_headers, name="Wait for confirmation", color="#22C55E", order_index=1, description="Don't enter early")
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Wait for confirmation"
        assert data["description"] == "Don't enter early"
        assert data["color"] == "#22C55E"
        assert data["order_index"] == 1
        assert "id" in data
        assert "created_at" in data

    def test_create_rule_defaults(self, client, auth_headers):
        resp = client.post("/api/rules/", json={"name": "Simple rule"}, headers=auth_headers)
        assert resp.status_code == 201
        data = resp.json()
        assert data["color"] == "#3B82F6"
        assert data["order_index"] == 0
        assert data["description"] is None

    def test_list_rules_ordered_by_order_index(self, client, auth_headers):
        _create_rule(client, auth_headers, name="Rule B", order_index=2)
        _create_rule(client, auth_headers, name="Rule A", order_index=1)

        resp = client.get("/api/rules/", headers=auth_headers)
        assert resp.status_code == 200
        rules = resp.json()
        assert len(rules) == 2
        assert rules[0]["name"] == "Rule A"
        assert rules[1]["name"] == "Rule B"

    def test_update_rule(self, client, auth_headers):
        rule_id = _create_rule(client, auth_headers, name="Old name").json()["id"]

        resp = client.patch(f"/api/rules/{rule_id}", json={
            "name": "New name",
            "color": "#000000",
            "order_index": 5,
        }, headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "New name"
        assert data["color"] == "#000000"
        assert data["order_index"] == 5

    def test_update_rule_clears_description(self, client, auth_headers):
        """Explicit null for description must wipe it. Pre-fix the PATCH
        used exclude_none and silently kept the old description."""
        rule_id = _create_rule(client, auth_headers, name="R", description="old desc").json()["id"]
        resp = client.patch(f"/api/rules/{rule_id}", json={
            "name": "R", "color": "#000", "order_index": 0, "description": None,
        }, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["description"] is None

    def test_update_nonexistent_rule(self, client, auth_headers):
        resp = client.patch("/api/rules/9999", json={"name": "x", "color": "#000", "order_index": 0}, headers=auth_headers)
        assert resp.status_code == 404

    def test_delete_rule(self, client, auth_headers):
        rule_id = _create_rule(client, auth_headers).json()["id"]

        resp = client.delete(f"/api/rules/{rule_id}", headers=auth_headers)
        assert resp.status_code == 204

        # Verify gone
        rules = client.get("/api/rules/", headers=auth_headers).json()
        assert len(rules) == 0

    def test_delete_nonexistent_rule(self, client, auth_headers):
        resp = client.delete("/api/rules/9999", headers=auth_headers)
        assert resp.status_code == 404

    def test_delete_rule_checked_on_trade(self, client, auth_headers, account):
        """Deleting a rule that's been checked on a trade must cascade-remove the
        trade_rule_checks rows rather than NULL the NOT-NULL rule_id (same class
        of bug as the confluence-delete IntegrityError crash)."""
        rule_id = _create_rule(client, auth_headers).json()["id"]
        trade = client.post("/api/trades/", json={
            "account_id": account["id"],
            "symbol": "EURUSD",
            "direction": "buy",
            "entry_price": 1.1000,
            "exit_price": 1.1050,
            "lots": 1.0,
            "profit_loss": 50.0,
            "status": "closed",
            "open_time": "2026-03-15T10:00:00",
            "close_time": "2026-03-15T14:00:00",
        }, headers=auth_headers).json()
        client.put(f"/api/rules/checks/{trade['id']}", json=[
            {"rule_id": rule_id, "followed": True},
        ], headers=auth_headers)

        resp = client.delete(f"/api/rules/{rule_id}", headers=auth_headers)
        assert resp.status_code == 204
        assert client.get(f"/api/rules/checks/{trade['id']}", headers=auth_headers).json() == []


class TestRuleChecks:

    @pytest.fixture
    def trade(self, client, auth_headers, account):
        resp = client.post("/api/trades/", json={
            "account_id": account["id"],
            "symbol": "EURUSD",
            "direction": "buy",
            "entry_price": 1.1000,
            "exit_price": 1.1050,
            "lots": 1.0,
            "profit_loss": 50.0,
            "status": "closed",
            "open_time": "2026-03-15T10:00:00",
            "close_time": "2026-03-15T14:00:00",
        }, headers=auth_headers)
        assert resp.status_code == 201
        return resp.json()

    def test_save_and_get_checks(self, client, auth_headers, trade):
        rule1 = _create_rule(client, auth_headers, name="Rule 1").json()
        rule2 = _create_rule(client, auth_headers, name="Rule 2").json()

        resp = client.put(f"/api/rules/checks/{trade['id']}", json=[
            {"rule_id": rule1["id"], "followed": True},
            {"rule_id": rule2["id"], "followed": False},
        ], headers=auth_headers)
        assert resp.status_code == 200
        checks = resp.json()
        assert len(checks) == 2

        # GET checks
        resp = client.get(f"/api/rules/checks/{trade['id']}", headers=auth_headers)
        assert resp.status_code == 200
        checks = resp.json()
        assert len(checks) == 2
        by_rule = {c["rule_id"]: c for c in checks}
        assert by_rule[rule1["id"]]["followed"] is True
        assert by_rule[rule2["id"]]["followed"] is False
        # Nested rule object
        assert by_rule[rule1["id"]]["rule"]["name"] == "Rule 1"

    def test_save_checks_replaces_previous(self, client, auth_headers, trade):
        rule = _create_rule(client, auth_headers, name="Rule").json()

        # First save
        client.put(f"/api/rules/checks/{trade['id']}", json=[
            {"rule_id": rule["id"], "followed": True},
        ], headers=auth_headers)

        # Second save — replaces
        resp = client.put(f"/api/rules/checks/{trade['id']}", json=[
            {"rule_id": rule["id"], "followed": False},
        ], headers=auth_headers)
        checks = resp.json()
        assert len(checks) == 1
        assert checks[0]["followed"] is False

    def test_checks_nonexistent_trade(self, client, auth_headers):
        resp = client.get("/api/rules/checks/9999", headers=auth_headers)
        assert resp.status_code == 404


class TestRuleIsolation:

    def test_user2_cannot_see_user1_rules(self, client, auth_headers):
        _create_rule(client, auth_headers, name="User1 Rule")

        # Register and login user2
        client.post("/api/auth/register", json={"email": "other@test.com", "username": "other", "password": "pass1234"})
        resp = client.post("/api/auth/login", json={"username": "other", "password": "pass1234"})
        headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}

        rules = client.get("/api/rules/", headers=headers2).json()
        assert len(rules) == 0

    def test_user2_cannot_update_user1_rule(self, client, auth_headers):
        rule_id = _create_rule(client, auth_headers, name="User1 Rule").json()["id"]

        client.post("/api/auth/register", json={"email": "other@test.com", "username": "other", "password": "pass1234"})
        resp = client.post("/api/auth/login", json={"username": "other", "password": "pass1234"})
        headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}

        resp = client.patch(f"/api/rules/{rule_id}", json={"name": "Hacked", "color": "#000", "order_index": 0}, headers=headers2)
        assert resp.status_code == 404

    def test_user2_cannot_delete_user1_rule(self, client, auth_headers):
        rule_id = _create_rule(client, auth_headers, name="User1 Rule").json()["id"]

        client.post("/api/auth/register", json={"email": "other@test.com", "username": "other", "password": "pass1234"})
        resp = client.post("/api/auth/login", json={"username": "other", "password": "pass1234"})
        headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}

        resp = client.delete(f"/api/rules/{rule_id}", headers=headers2)
        assert resp.status_code == 404
