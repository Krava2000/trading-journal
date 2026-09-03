class TestJournalCRUD:

    def test_create_note(self, client, auth_headers):
        resp = client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "Test note",
            "mood": 4,
        }, headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["date"] == "2026-03-18"
        assert data["content"] == "Test note"
        assert data["mood"] == 4
        assert "id" in data
        assert "created_at" in data

    def test_get_note(self, client, auth_headers):
        client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "My note",
            "mood": 3,
        }, headers=auth_headers)

        resp = client.get("/api/journal/2026-03-18", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["content"] == "My note"
        assert data["mood"] == 3

    def test_get_nonexistent_note(self, client, auth_headers):
        resp = client.get("/api/journal/2099-01-01", headers=auth_headers)
        assert resp.status_code == 404

    def test_list_notes_by_month(self, client, auth_headers):
        client.put("/api/journal/2026-03-10", json={
            "date": "2026-03-10",
            "content": "Note 1",
            "mood": 3,
        }, headers=auth_headers)
        client.put("/api/journal/2026-03-20", json={
            "date": "2026-03-20",
            "content": "Note 2",
            "mood": 5,
        }, headers=auth_headers)
        client.put("/api/journal/2026-04-01", json={
            "date": "2026-04-01",
            "content": "April note",
            "mood": 2,
        }, headers=auth_headers)

        resp = client.get("/api/journal/", params={"month": "2026-03"}, headers=auth_headers)
        assert resp.status_code == 200
        notes = resp.json()
        assert len(notes) == 2
        dates = [n["date"] for n in notes]
        assert "2026-03-10" in dates
        assert "2026-03-20" in dates
        assert "2026-04-01" not in dates

    def test_list_notes_ordered_desc(self, client, auth_headers):
        client.put("/api/journal/2026-03-05", json={"date": "2026-03-05", "content": "Early", "mood": 1}, headers=auth_headers)
        client.put("/api/journal/2026-03-25", json={"date": "2026-03-25", "content": "Late", "mood": 5}, headers=auth_headers)

        resp = client.get("/api/journal/", params={"month": "2026-03"}, headers=auth_headers)
        notes = resp.json()
        assert notes[0]["date"] == "2026-03-25"
        assert notes[1]["date"] == "2026-03-05"

    def test_update_existing_note(self, client, auth_headers):
        client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "Original",
            "mood": 3,
        }, headers=auth_headers)

        resp = client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "Updated content",
            "mood": 5,
        }, headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["content"] == "Updated content"
        assert data["mood"] == 5

        # Verify only one note exists for that date
        notes = client.get("/api/journal/", params={"month": "2026-03"}, headers=auth_headers).json()
        assert len(notes) == 1

    def test_delete_note(self, client, auth_headers):
        client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "To delete",
            "mood": 2,
        }, headers=auth_headers)

        resp = client.delete("/api/journal/2026-03-18", headers=auth_headers)
        assert resp.status_code == 204

        resp = client.get("/api/journal/2026-03-18", headers=auth_headers)
        assert resp.status_code == 404

    def test_delete_nonexistent_note_no_error(self, client, auth_headers):
        # The router deletes if found, no error if not found
        resp = client.delete("/api/journal/2099-01-01", headers=auth_headers)
        assert resp.status_code == 204

    def test_create_note_without_mood(self, client, auth_headers):
        resp = client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "No mood today",
        }, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["mood"] is None


class TestJournalIsolation:

    def _make_user2(self, client):
        """Create user2 with a SEPARATE client to avoid cookie contamination."""
        from fastapi.testclient import TestClient
        from backend.main import app
        client2 = TestClient(app)
        client2.post("/api/auth/register", json={"email": "other@test.com", "username": "other", "password": "pass1234"})
        resp = client2.post("/api/auth/login", json={"username": "other", "password": "pass1234"})
        headers2 = {"Authorization": f"Bearer {resp.cookies['access_token']}"}
        return client2, headers2

    def test_user2_cannot_see_user1_notes(self, client, auth_headers):
        client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "Private note",
            "mood": 4,
        }, headers=auth_headers)

        client2, headers2 = self._make_user2(client)

        resp = client2.get("/api/journal/2026-03-18", headers=headers2)
        assert resp.status_code == 404

        notes = client2.get("/api/journal/", params={"month": "2026-03"}, headers=headers2).json()
        assert len(notes) == 0

    def test_user2_cannot_update_user1_note(self, client, auth_headers):
        client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "User1 note",
            "mood": 4,
        }, headers=auth_headers)

        client2, headers2 = self._make_user2(client)

        # User2 PUT creates a separate note, doesn't overwrite user1's
        client2.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "User2 note",
            "mood": 1,
        }, headers=headers2)

        # User1's note unchanged
        resp = client.get("/api/journal/2026-03-18", headers=auth_headers)
        assert resp.json()["content"] == "User1 note"

    def test_user2_delete_does_not_affect_user1(self, client, auth_headers):
        client.put("/api/journal/2026-03-18", json={
            "date": "2026-03-18",
            "content": "User1 note",
            "mood": 4,
        }, headers=auth_headers)

        client2, headers2 = self._make_user2(client)
        client2.delete("/api/journal/2026-03-18", headers=headers2)

        # User1's note still exists
        resp = client.get("/api/journal/2026-03-18", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["content"] == "User1 note"


def test_journal_oversize_image_rejected(client, auth_headers, monkeypatch):
    """Journal image upload rejects an oversize file with 400 — guarded from
    file.size before the whole body is read into memory."""
    from backend.config import settings as cfg
    monkeypatch.setattr(cfg, "MAX_UPLOAD_SIZE_MB", 1)
    big = b"\x89PNG\r\n" + b"0" * 1_300_000  # ~1.3 MB > 1 MB cap
    r = client.post(
        "/api/journal/upload-image",
        files={"file": ("big.png", big, "image/png")},
        headers=auth_headers,
    )
    assert r.status_code == 400
    assert "too large" in r.json()["detail"].lower()
