import io
import json
import zipfile
import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.database import Base, get_db
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

SQLITE_URL = "sqlite:///./test_trading.db"
engine = create_engine(SQLITE_URL, connect_args={"check_same_thread": False})
TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    c = TestClient(app)
    c.cookies.clear()
    return c


@pytest.fixture
def auth_headers(client):
    client.post("/api/auth/register", json={
        "email": "backup@test.com", "username": "backupuser", "password": "secret1234",
    })
    resp = client.post("/api/auth/login", json={"username": "backupuser", "password": "secret1234"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def account(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "Backup Account", "initial_balance": 5000.0,
        "account_type": "real", "currency": "USD",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


@pytest.fixture
def trade(client, auth_headers, account):
    resp = client.post("/api/trades/", json={
        "account_id": account["id"], "symbol": "XAUUSD", "direction": "buy",
        "entry_price": 2000.0, "exit_price": 2050.0, "lots": 1.0,
        "profit_loss": 500.0, "status": "closed",
        "open_time": "2026-03-10T10:00:00",
        "close_time": "2026-03-10T14:00:00",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


@pytest.fixture
def confluence(client, auth_headers):
    resp = client.post("/api/confluences/", json={
        "name": "Key Level", "color": "#ff0000",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


@pytest.fixture
def rule(client, auth_headers):
    resp = client.post("/api/rules/", json={
        "name": "No revenge trades", "color": "#00ff00",
    }, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


# ── Export Tests ───────────────────────────────────────────────────────────────

class TestExport:
    def test_export_returns_zip(self, client, auth_headers, account, trade):
        resp = client.get("/api/backup/export", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/zip"
        assert "attachment" in resp.headers.get("content-disposition", "")

    def test_export_contains_data_json(self, client, auth_headers, account, trade):
        resp = client.get("/api/backup/export", headers=auth_headers)
        zf = zipfile.ZipFile(io.BytesIO(resp.content))
        assert "data.json" in zf.namelist()
        data = json.loads(zf.read("data.json"))
        assert data["version"] == 1
        assert len(data["accounts"]) == 1
        assert len(data["trades"]) == 1
        assert data["trades"][0]["symbol"] == "XAUUSD"

    def test_export_excludes_passwords(self, client, auth_headers, account):
        resp = client.get("/api/backup/export", headers=auth_headers)
        data = json.loads(zipfile.ZipFile(io.BytesIO(resp.content)).read("data.json"))
        acc = data["accounts"][0]
        assert "mt5_password" not in acc
        assert "bybit_api_key" not in acc
        assert "bybit_api_secret" not in acc

    def test_export_includes_confluences(self, client, auth_headers, account, trade, confluence):
        # Assign confluence to trade
        client.patch(f"/api/trades/{trade['id']}", json={
            "confluence_ids": [confluence["id"]],
        }, headers=auth_headers)
        resp = client.get("/api/backup/export", headers=auth_headers)
        data = json.loads(zipfile.ZipFile(io.BytesIO(resp.content)).read("data.json"))
        assert len(data["confluences"]) == 1
        assert len(data["trade_confluences"]) == 1

    def test_export_includes_rules_and_checks(self, client, auth_headers, account, trade, rule):
        # Save rule check
        client.put(f"/api/rules/checks/{trade['id']}", json=[
            {"rule_id": rule["id"], "followed": True},
        ], headers=auth_headers)
        resp = client.get("/api/backup/export", headers=auth_headers)
        data = json.loads(zipfile.ZipFile(io.BytesIO(resp.content)).read("data.json"))
        assert len(data["rules"]) == 1
        assert len(data["trade_rule_checks"]) == 1

    def test_export_empty_user(self, client, auth_headers):
        resp = client.get("/api/backup/export", headers=auth_headers)
        assert resp.status_code == 200
        data = json.loads(zipfile.ZipFile(io.BytesIO(resp.content)).read("data.json"))
        assert data["accounts"] == []
        assert data["trades"] == []

    def test_export_requires_auth(self, client):
        resp = client.get("/api/backup/export")
        assert resp.status_code == 401


# ── Import Tests ──────────────────────────────────────────────────────────────

class TestImport:
    def _make_zip(self, data):
        """Create a ZIP with data.json from a dict."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("data.json", json.dumps(data))
        buf.seek(0)
        return buf

    def test_import_creates_data(self, client, auth_headers):
        data = {
            "version": 1,
            "accounts": [{"id": 1, "name": "Imported", "initial_balance": 1000, "account_type": "demo", "currency": "USD"}],
            "trades": [{
                "id": 1, "account_id": 1, "symbol": "EURUSD", "direction": "sell",
                "entry_price": 1.1, "exit_price": 1.05, "lots": 0.5,
                "profit_loss": 250.0, "status": "closed",
                "open_time": "2026-02-01T09:00:00",
                "close_time": "2026-02-01T12:00:00",
            }],
            "tags": [], "trade_tags": [], "confluences": [], "trade_confluences": [],
            "rules": [], "trade_rule_checks": [], "goals": [], "daily_notes": [],
            "trade_images": [],
        }
        zf = self._make_zip(data)
        resp = client.post("/api/backup/import", files={"file": ("backup.zip", zf, "application/zip")}, headers=auth_headers)
        assert resp.status_code == 200
        summary = resp.json()
        assert summary["accounts"] == 1
        assert summary["trades"] == 1

    def test_import_skips_duplicate_accounts(self, client, auth_headers, account):
        data = {
            "version": 1,
            "accounts": [{"id": 99, "name": "Backup Account", "initial_balance": 5000, "account_type": "real", "currency": "USD"}],
            "trades": [], "tags": [], "trade_tags": [], "confluences": [], "trade_confluences": [],
            "rules": [], "trade_rule_checks": [], "goals": [], "daily_notes": [], "trade_images": [],
        }
        resp = client.post("/api/backup/import", files={"file": ("backup.zip", self._make_zip(data), "application/zip")}, headers=auth_headers)
        assert resp.json()["accounts"] == 0  # skipped

    def test_import_skips_duplicate_trades(self, client, auth_headers, account, trade):
        data = {
            "version": 1,
            "accounts": [{"id": account["id"], "name": "Backup Account", "initial_balance": 5000, "account_type": "real", "currency": "USD"}],
            "trades": [{
                "id": trade["id"], "account_id": account["id"], "symbol": "XAUUSD", "direction": "buy",
                "entry_price": 2000.0, "exit_price": 2050.0, "lots": 1.0,
                "profit_loss": 500.0, "status": "closed",
                "open_time": "2026-03-10T10:00:00",
                "close_time": "2026-03-10T14:00:00",
            }],
            "tags": [], "trade_tags": [], "confluences": [], "trade_confluences": [],
            "rules": [], "trade_rule_checks": [], "goals": [], "daily_notes": [], "trade_images": [],
        }
        resp = client.post("/api/backup/import", files={"file": ("backup.zip", self._make_zip(data), "application/zip")}, headers=auth_headers)
        assert resp.json()["trades"] == 0  # skipped, already exists

    def test_import_skips_duplicate_rules(self, client, auth_headers, rule):
        data = {
            "version": 1,
            "accounts": [], "trades": [], "tags": [], "trade_tags": [],
            "confluences": [], "trade_confluences": [],
            "rules": [{"id": 1, "name": "No revenge trades", "color": "#00ff00"}],
            "trade_rule_checks": [], "goals": [], "daily_notes": [], "trade_images": [],
        }
        resp = client.post("/api/backup/import", files={"file": ("backup.zip", self._make_zip(data), "application/zip")}, headers=auth_headers)
        assert resp.json()["rules"] == 0  # skipped

    def test_import_skips_duplicate_goals(self, client, auth_headers):
        # Create a goal first
        client.post("/api/goals/", json={
            "title": "March profit", "period": "2026-03", "period_type": "monthly",
            "target_type": "profit", "target_value": 1000,
        }, headers=auth_headers)
        data = {
            "version": 1,
            "accounts": [], "trades": [], "tags": [], "trade_tags": [],
            "confluences": [], "trade_confluences": [],
            "rules": [], "trade_rule_checks": [],
            "goals": [{"id": 1, "title": "March profit", "period": "2026-03", "period_type": "monthly", "target_type": "profit", "target_value": 1000}],
            "daily_notes": [], "trade_images": [],
        }
        resp = client.post("/api/backup/import", files={"file": ("backup.zip", self._make_zip(data), "application/zip")}, headers=auth_headers)
        assert resp.json()["goals"] == 0  # skipped

    def test_import_skips_duplicate_confluences(self, client, auth_headers, confluence):
        data = {
            "version": 1,
            "accounts": [], "trades": [], "tags": [], "trade_tags": [],
            "confluences": [{"id": 1, "name": "Key Level", "color": "#ff0000"}],
            "trade_confluences": [],
            "rules": [], "trade_rule_checks": [], "goals": [], "daily_notes": [], "trade_images": [],
        }
        resp = client.post("/api/backup/import", files={"file": ("backup.zip", self._make_zip(data), "application/zip")}, headers=auth_headers)
        assert resp.json()["confluences"] == 0

    def test_import_roundtrip(self, client, auth_headers, account, trade, confluence, rule):
        """Export then import on a fresh user — data should match."""
        # Assign confluence + rule check
        client.patch(f"/api/trades/{trade['id']}", json={"confluence_ids": [confluence["id"]]}, headers=auth_headers)
        client.put(f"/api/rules/checks/{trade['id']}", json=[{"rule_id": rule["id"], "followed": True}], headers=auth_headers)

        # Export
        export_resp = client.get("/api/backup/export", headers=auth_headers)
        assert export_resp.status_code == 200

        # Create second user
        from fastapi.testclient import TestClient
        client2 = TestClient(app)
        client2.post("/api/auth/register", json={"email": "user2@test.com", "username": "user2", "password": "secret1234"})
        resp2 = client2.post("/api/auth/login", json={"username": "user2", "password": "secret1234"})
        headers2 = {"Authorization": f"Bearer {resp2.json()['access_token']}"}

        # Import into second user
        import_resp = client2.post("/api/backup/import",
            files={"file": ("backup.zip", io.BytesIO(export_resp.content), "application/zip")},
            headers=headers2,
        )
        assert import_resp.status_code == 200
        summary = import_resp.json()
        assert summary["accounts"] == 1
        assert summary["trades"] == 1
        assert summary["confluences"] == 1
        assert summary["rules"] == 1
        assert summary["trade_confluences"] == 1
        assert summary["trade_rule_checks"] == 1

    def test_import_rejects_non_zip(self, client, auth_headers):
        resp = client.post("/api/backup/import",
            files={"file": ("data.txt", io.BytesIO(b"hello"), "text/plain")},
            headers=auth_headers,
        )
        assert resp.status_code == 400

    def test_import_requires_auth(self, client):
        resp = client.post("/api/backup/import", files={"file": ("backup.zip", io.BytesIO(b""), "application/zip")})
        assert resp.status_code == 401

    def test_double_import_no_duplicates(self, client, auth_headers):
        """Importing the same backup twice should not create duplicates."""
        data = {
            "version": 1,
            "accounts": [{"id": 1, "name": "Test", "initial_balance": 1000, "account_type": "demo", "currency": "USD"}],
            "trades": [{
                "id": 1, "account_id": 1, "symbol": "BTCUSD", "direction": "buy",
                "entry_price": 50000, "lots": 0.1, "status": "closed",
                "profit_loss": 100, "open_time": "2026-01-15T10:00:00",
            }],
            "tags": [{"id": 1, "name": "Scalp", "color": "#aaa"}],
            "trade_tags": [{"trade_id": 1, "tag_id": 1}],
            "confluences": [{"id": 1, "name": "Support", "color": "#bbb"}],
            "trade_confluences": [{"trade_id": 1, "confluence_id": 1}],
            "rules": [{"id": 1, "name": "Be patient", "color": "#ccc"}],
            "trade_rule_checks": [{"trade_id": 1, "rule_id": 1, "followed": True}],
            "goals": [{"id": 1, "title": "Profit", "period": "2026-01", "period_type": "monthly", "target_type": "profit", "target_value": 500}],
            "daily_notes": [{"date": "2026-01-15", "content": "Good day", "mood": 4}],
            "trade_images": [],
        }
        zf = self._make_zip(data)

        # First import
        resp1 = client.post("/api/backup/import", files={"file": ("backup.zip", zf, "application/zip")}, headers=auth_headers)
        assert resp1.status_code == 200
        s1 = resp1.json()
        assert s1["trades"] == 1
        assert s1["goals"] == 1

        # Second import — should skip everything
        zf2 = self._make_zip(data)
        resp2 = client.post("/api/backup/import", files={"file": ("backup.zip", zf2, "application/zip")}, headers=auth_headers)
        assert resp2.status_code == 200
        s2 = resp2.json()
        assert s2["accounts"] == 0
        assert s2["trades"] == 0
        assert s2["tags"] == 0
        assert s2["confluences"] == 0
        assert s2["rules"] == 0
        assert s2["goals"] == 0
        assert s2["daily_notes"] == 0
        assert s2["trade_tags"] == 0
        assert s2["trade_confluences"] == 0
        assert s2["trade_rule_checks"] == 0
