class TestJournalTemplatesCRUD:

    def test_list_templates_empty(self, client, auth_headers):
        resp = client.get("/api/journal/templates/list", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    def test_create_template(self, client, auth_headers):
        resp = client.post("/api/journal/templates", json={
            "name": "Morning plan",
            "content": "<h2>Plan</h2><ul><li>Gold</li></ul>",
        }, headers=auth_headers)
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Morning plan"
        assert data["content"] == "<h2>Plan</h2><ul><li>Gold</li></ul>"
        assert "id" in data

    def test_list_templates_returns_created(self, client, auth_headers):
        client.post("/api/journal/templates", json={"name": "T1", "content": "c1"}, headers=auth_headers)
        client.post("/api/journal/templates", json={"name": "T2", "content": "c2"}, headers=auth_headers)

        resp = client.get("/api/journal/templates/list", headers=auth_headers)
        assert resp.status_code == 200
        templates = resp.json()
        assert len(templates) == 2
        names = [t["name"] for t in templates]
        assert "T1" in names
        assert "T2" in names

    def test_update_template(self, client, auth_headers):
        resp = client.post("/api/journal/templates", json={"name": "Old", "content": "old"}, headers=auth_headers)
        tpl_id = resp.json()["id"]

        resp = client.put(f"/api/journal/templates/{tpl_id}", json={
            "name": "New name",
            "content": "new content",
        }, headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "New name"
        assert data["content"] == "new content"

    def test_delete_template(self, client, auth_headers):
        resp = client.post("/api/journal/templates", json={"name": "To delete", "content": "x"}, headers=auth_headers)
        tpl_id = resp.json()["id"]

        resp = client.delete(f"/api/journal/templates/{tpl_id}", headers=auth_headers)
        assert resp.status_code == 204

        templates = client.get("/api/journal/templates/list", headers=auth_headers).json()
        assert len(templates) == 0

    def test_delete_nonexistent_template(self, client, auth_headers):
        resp = client.delete("/api/journal/templates/99999", headers=auth_headers)
        assert resp.status_code == 204

    def test_update_nonexistent_template(self, client, auth_headers):
        resp = client.put("/api/journal/templates/99999", json={"name": "x", "content": "x"}, headers=auth_headers)
        assert resp.status_code == 404

    def test_max_10_templates(self, client, auth_headers):
        for i in range(10):
            resp = client.post("/api/journal/templates", json={"name": f"T{i}", "content": f"c{i}"}, headers=auth_headers)
            assert resp.status_code == 201

        resp = client.post("/api/journal/templates", json={"name": "T10", "content": "c10"}, headers=auth_headers)
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]


class TestJournalTemplatesIsolation:

    def _make_user2(self, client):
        from fastapi.testclient import TestClient
        from backend.main import app
        client2 = TestClient(app)
        client2.post("/api/auth/register", json={"email": "other@test.com", "username": "other", "password": "pass1234"})
        resp = client2.post("/api/auth/login", json={"username": "other", "password": "pass1234"})
        headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}
        return client2, headers2

    def test_user2_cannot_see_user1_templates(self, client, auth_headers):
        client.post("/api/journal/templates", json={"name": "Private", "content": "secret"}, headers=auth_headers)

        client2, headers2 = self._make_user2(client)
        templates = client2.get("/api/journal/templates/list", headers=headers2).json()
        assert len(templates) == 0

    def test_user2_cannot_update_user1_template(self, client, auth_headers):
        resp = client.post("/api/journal/templates", json={"name": "Mine", "content": "x"}, headers=auth_headers)
        tpl_id = resp.json()["id"]

        client2, headers2 = self._make_user2(client)
        resp = client2.put(f"/api/journal/templates/{tpl_id}", json={"name": "Hacked", "content": "y"}, headers=headers2)
        assert resp.status_code == 404

        # Original unchanged
        original = client.get("/api/journal/templates/list", headers=auth_headers).json()[0]
        assert original["name"] == "Mine"

    def test_user2_cannot_delete_user1_template(self, client, auth_headers):
        resp = client.post("/api/journal/templates", json={"name": "Mine", "content": "x"}, headers=auth_headers)
        tpl_id = resp.json()["id"]

        client2, headers2 = self._make_user2(client)
        client2.delete(f"/api/journal/templates/{tpl_id}", headers=headers2)

        # Still exists for user1
        templates = client.get("/api/journal/templates/list", headers=auth_headers).json()
        assert len(templates) == 1

    def test_unauthenticated_access_denied(self, client):
        resp = client.get("/api/journal/templates/list")
        assert resp.status_code in (401, 403)

        resp = client.post("/api/journal/templates", json={"name": "x", "content": "x"})
        assert resp.status_code in (401, 403)
