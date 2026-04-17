"""Tests for the per-user column-mapping import templates."""
from __future__ import annotations

import pytest

from backend.tests.conftest import TestSession


# ── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def other_user(client):
    """A second registered user, for isolation checks."""
    resp = client.post("/api/auth/register", json={
        "email": "intruder@test.com",
        "username": "intruder",
        "password": "secret123",
    })
    assert resp.status_code == 201
    # Return a *fresh* client so cookies don't cross-contaminate the primary one.
    from fastapi.testclient import TestClient
    from backend.main import app
    c2 = TestClient(app)
    c2.post("/api/auth/login", json={"username": "intruder", "password": "secret123"})
    return c2


_SAMPLE_MAPPING = {
    "symbol": "Symbol",
    "direction": "Side",
    "entry_price": "Buy Price",
    "lots": "Volume",
    "open_time": "Opened",
}
_SAMPLE_HEADERS = ["Symbol", "Side", "Buy Price", "Volume", "Opened", "Close", "PnL"]


# ── GET list ─────────────────────────────────────────────────────────────────

class TestListTemplates:
    def test_empty_when_user_has_none(self, client, auth_headers):
        r = client.get("/api/trades/import-templates", headers=auth_headers)
        assert r.status_code == 200
        assert r.json() == []

    def test_returns_user_owned(self, client, auth_headers):
        client.post("/api/trades/import-templates",
                    headers=auth_headers,
                    json={"name": "FTMO cTrader", "column_mapping": _SAMPLE_MAPPING,
                          "file_columns": _SAMPLE_HEADERS})
        r = client.get("/api/trades/import-templates", headers=auth_headers)
        assert r.status_code == 200
        body = r.json()
        assert len(body) == 1
        t = body[0]
        assert t["name"] == "FTMO cTrader"
        assert t["column_mapping"] == _SAMPLE_MAPPING
        assert t["file_columns"] == _SAMPLE_HEADERS

    def test_newest_first_ordering(self, client, auth_headers):
        for name in ("A", "B", "C"):
            client.post("/api/trades/import-templates",
                        headers=auth_headers,
                        json={"name": name, "column_mapping": _SAMPLE_MAPPING})
        names = [t["name"] for t in client.get("/api/trades/import-templates", headers=auth_headers).json()]
        assert names == ["C", "B", "A"]

    def test_not_visible_to_other_user(self, client, auth_headers, other_user):
        client.post("/api/trades/import-templates",
                    headers=auth_headers,
                    json={"name": "mine", "column_mapping": _SAMPLE_MAPPING})
        r = other_user.get("/api/trades/import-templates")
        assert r.status_code == 200
        assert r.json() == []


# ── POST create / upsert ─────────────────────────────────────────────────────

class TestCreateTemplate:
    def test_creates_with_201(self, client, auth_headers):
        r = client.post("/api/trades/import-templates",
                        headers=auth_headers,
                        json={"name": "t1", "column_mapping": _SAMPLE_MAPPING,
                              "file_columns": _SAMPLE_HEADERS})
        assert r.status_code == 201
        body = r.json()
        assert body["id"] > 0
        assert body["name"] == "t1"
        assert body["column_mapping"] == _SAMPLE_MAPPING
        assert body["file_columns"] == _SAMPLE_HEADERS

    def test_empty_name_rejected(self, client, auth_headers):
        r = client.post("/api/trades/import-templates",
                        headers=auth_headers,
                        json={"name": "   ", "column_mapping": _SAMPLE_MAPPING})
        # Pydantic min_length catches "   " after strip when we strip, but
        # min_length=1 only rejects "". The endpoint does a .strip() check too.
        assert r.status_code == 400

    def test_file_columns_optional(self, client, auth_headers):
        r = client.post("/api/trades/import-templates",
                        headers=auth_headers,
                        json={"name": "no-cols", "column_mapping": _SAMPLE_MAPPING})
        assert r.status_code == 201
        assert r.json()["file_columns"] is None

    def test_same_name_upserts_in_place(self, client, auth_headers):
        """Saving with the same name must update the existing row, not
        create a duplicate — the frontend relies on this for iterative
        template editing."""
        first = client.post("/api/trades/import-templates",
                            headers=auth_headers,
                            json={"name": "dup", "column_mapping": _SAMPLE_MAPPING,
                                  "file_columns": _SAMPLE_HEADERS}).json()
        new_mapping = {"symbol": "Other Header"}
        second = client.post("/api/trades/import-templates",
                             headers=auth_headers,
                             json={"name": "dup", "column_mapping": new_mapping,
                                   "file_columns": ["Other Header"]}).json()
        assert second["id"] == first["id"]
        assert second["column_mapping"] == new_mapping
        assert second["file_columns"] == ["Other Header"]
        # Only one row in list afterwards.
        all_rows = client.get("/api/trades/import-templates", headers=auth_headers).json()
        assert len(all_rows) == 1

    def test_same_name_different_users_both_allowed(self, client, auth_headers, other_user):
        """The (user_id, name) unique scope must not bleed between users."""
        r1 = client.post("/api/trades/import-templates",
                         headers=auth_headers,
                         json={"name": "shared-name", "column_mapping": _SAMPLE_MAPPING})
        r2 = other_user.post("/api/trades/import-templates",
                             json={"name": "shared-name", "column_mapping": _SAMPLE_MAPPING})
        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()["id"] != r2.json()["id"]


# ── DELETE ───────────────────────────────────────────────────────────────────

class TestDeleteTemplate:
    def test_deletes_own(self, client, auth_headers):
        created = client.post("/api/trades/import-templates",
                              headers=auth_headers,
                              json={"name": "del-me", "column_mapping": _SAMPLE_MAPPING}).json()
        r = client.delete(f"/api/trades/import-templates/{created['id']}", headers=auth_headers)
        assert r.status_code == 204
        assert client.get("/api/trades/import-templates", headers=auth_headers).json() == []

    def test_cannot_delete_other_users(self, client, auth_headers, other_user):
        """A user must not be able to delete templates they don't own —
        404 is deliberate (don't leak existence)."""
        mine = client.post("/api/trades/import-templates",
                           headers=auth_headers,
                           json={"name": "mine", "column_mapping": _SAMPLE_MAPPING}).json()
        r = other_user.delete(f"/api/trades/import-templates/{mine['id']}")
        assert r.status_code == 404
        # Mine must survive.
        assert len(client.get("/api/trades/import-templates", headers=auth_headers).json()) == 1

    def test_missing_template_returns_404(self, client, auth_headers):
        r = client.delete("/api/trades/import-templates/99999", headers=auth_headers)
        assert r.status_code == 404


# ── Auth ─────────────────────────────────────────────────────────────────────

class TestAuthRequired:
    def test_unauthenticated_list_rejected(self, client):
        r = client.get("/api/trades/import-templates")
        assert r.status_code in (401, 403)

    def test_unauthenticated_create_rejected(self, client):
        r = client.post("/api/trades/import-templates",
                        json={"name": "x", "column_mapping": _SAMPLE_MAPPING})
        assert r.status_code in (401, 403)
