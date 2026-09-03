class TestEmotionsCRUD:

    def test_list_empty(self, client, auth_headers):
        resp = client.get("/api/emotions/", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    def test_create(self, client, auth_headers):
        resp = client.post("/api/emotions/", json={"name": "Euphoria"}, headers=auth_headers)
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Euphoria"
        assert "id" in data

    def test_list_returns_created(self, client, auth_headers):
        client.post("/api/emotions/", json={"name": "FOMO"}, headers=auth_headers)
        client.post("/api/emotions/", json={"name": "Tilt"}, headers=auth_headers)

        resp = client.get("/api/emotions/", headers=auth_headers)
        names = [e["name"] for e in resp.json()]
        assert "FOMO" in names
        assert "Tilt" in names

    def test_duplicate_rejected(self, client, auth_headers):
        client.post("/api/emotions/", json={"name": "FOMO"}, headers=auth_headers)
        resp = client.post("/api/emotions/", json={"name": "FOMO"}, headers=auth_headers)
        assert resp.status_code == 400
        assert "already exists" in resp.json()["detail"]

    def test_empty_name_rejected(self, client, auth_headers):
        resp = client.post("/api/emotions/", json={"name": "  "}, headers=auth_headers)
        assert resp.status_code == 400

    def test_delete(self, client, auth_headers):
        resp = client.post("/api/emotions/", json={"name": "ToDelete"}, headers=auth_headers)
        emo_id = resp.json()["id"]

        resp = client.delete(f"/api/emotions/{emo_id}", headers=auth_headers)
        assert resp.status_code == 204

        emotions = client.get("/api/emotions/", headers=auth_headers).json()
        assert len(emotions) == 0

    def test_delete_nonexistent(self, client, auth_headers):
        resp = client.delete("/api/emotions/99999", headers=auth_headers)
        assert resp.status_code == 404

    def test_max_20(self, client, auth_headers):
        for i in range(20):
            resp = client.post("/api/emotions/", json={"name": f"E{i}"}, headers=auth_headers)
            assert resp.status_code == 201

        resp = client.post("/api/emotions/", json={"name": "E20"}, headers=auth_headers)
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]


class TestEmotionsIsolation:

    def _make_user2(self, client):
        from fastapi.testclient import TestClient
        from backend.main import app
        client2 = TestClient(app)
        client2.post("/api/auth/register", json={"email": "other@test.com", "username": "other", "password": "pass1234"})
        resp = client2.post("/api/auth/login", json={"username": "other", "password": "pass1234"})
        headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}
        return client2, headers2

    def test_user2_cannot_see_user1_emotions(self, client, auth_headers):
        client.post("/api/emotions/", json={"name": "Private"}, headers=auth_headers)

        client2, headers2 = self._make_user2(client)
        emotions = client2.get("/api/emotions/", headers=headers2).json()
        assert len(emotions) == 0

    def test_user2_cannot_delete_user1_emotion(self, client, auth_headers):
        resp = client.post("/api/emotions/", json={"name": "Mine"}, headers=auth_headers)
        emo_id = resp.json()["id"]

        client2, headers2 = self._make_user2(client)
        resp = client2.delete(f"/api/emotions/{emo_id}", headers=headers2)
        assert resp.status_code == 404

        # Still exists for user1
        emotions = client.get("/api/emotions/", headers=auth_headers).json()
        assert len(emotions) == 1

    def test_unauthenticated_denied(self, client):
        resp = client.get("/api/emotions/")
        assert resp.status_code in (401, 403)
