"""Per-user cumulative text-storage budget: byte counting + enforcement."""
from datetime import datetime

import pytest
from fastapi import HTTPException

from backend.tests.conftest import TestSession
from backend.models import User, Account, Trade, DailyNote, JournalTemplate
from backend.text_budget import current_text_bytes, enforce_text_budget


def _mk_user(db, username):
    u = User(email=f"{username}@t.com", username=username, hashed_password="x")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _mk_account(db, user_id):
    acc = Account(user_id=user_id, name="A", initial_balance=1000.0)
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return acc


def test_current_text_bytes_sums_all_sources():
    db = TestSession()
    try:
        u = _mk_user(db, "sumsrc")
        acc = _mk_account(db, u.id)
        db.add(Trade(account_id=acc.id, user_id=u.id, symbol="EURUSD",
                     direction="buy", entry_price=1.0, lots=0.1,
                     open_time=datetime(2026, 1, 15, 10, 0, 0), notes="x" * 100))
        db.add(DailyNote(user_id=u.id, date="2026-01-01", content="y" * 50))
        db.add(JournalTemplate(user_id=u.id, name="t", content="z" * 30))
        db.commit()
        assert current_text_bytes(db, u.id) == 180
    finally:
        db.close()


def test_current_text_bytes_counts_utf8_bytes_not_chars():
    db = TestSession()
    try:
        u = _mk_user(db, "cyr")
        # each Cyrillic 'д' is 2 bytes in UTF-8 → 10 chars == 20 bytes
        db.add(DailyNote(user_id=u.id, date="2026-01-02", content="д" * 10))
        db.commit()
        assert current_text_bytes(db, u.id) == 20
    finally:
        db.close()


def test_current_text_bytes_is_per_user():
    db = TestSession()
    try:
        a = _mk_user(db, "owner")
        b = _mk_user(db, "other")
        db.add(DailyNote(user_id=b.id, date="2026-01-03", content="x" * 999))
        db.commit()
        assert current_text_bytes(db, a.id) == 0
    finally:
        db.close()


def test_enforce_allows_within_budget(monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    db = TestSession()
    try:
        u = _mk_user(db, "within")
        enforce_text_budget(db, u.id, old_bytes=0, new_bytes=500)  # no raise
    finally:
        db.close()


def test_enforce_blocks_over_budget(monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    db = TestSession()
    try:
        u = _mk_user(db, "over")
        with pytest.raises(HTTPException) as ei:
            enforce_text_budget(db, u.id, old_bytes=0, new_bytes=1500)
        assert ei.value.status_code == 413
    finally:
        db.close()


def test_enforce_allows_shrink_even_when_already_over(monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    db = TestSession()
    try:
        u = _mk_user(db, "shrink")
        db.add(DailyNote(user_id=u.id, date="2026-01-04", content="x" * 2000))
        db.commit()
        # already 2000 bytes (> 1000 budget); editing down to 1500 must pass
        enforce_text_budget(db, u.id, old_bytes=2000, new_bytes=1500)  # no raise
    finally:
        db.close()


def test_journal_upsert_blocked_over_budget(client, auth_headers, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 100)
    r = client.put(
        "/api/journal/2026-04-01",
        json={"date": "2026-04-01", "content": "x" * 200, "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code == 413


def test_journal_upsert_within_budget_ok(client, auth_headers, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    r = client.put(
        "/api/journal/2026-04-02",
        json={"date": "2026-04-02", "content": "<p>hi</p>", "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code in (200, 201)


def test_template_create_blocked_over_budget(client, auth_headers, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 50)
    r = client.post(
        "/api/journal/templates",
        json={"name": "T", "content": "x" * 100},
        headers=auth_headers,
    )
    assert r.status_code == 413


_TRADE = {
    "symbol": "EURUSD", "direction": "buy", "entry_price": 1.1, "exit_price": 1.2,
    "lots": 0.1, "profit_loss": 10.0, "open_time": "2026-01-15T10:00:00",
    "close_time": "2026-01-15T12:00:00", "status": "closed",
}


def test_trade_create_blocked_over_budget(client, auth_headers, account, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 50)
    payload = {**_TRADE, "account_id": account["id"], "notes": "x" * 100}
    r = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert r.status_code == 413


def test_trade_create_within_budget_ok(client, auth_headers, account, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 10_000)
    payload = {**_TRADE, "account_id": account["id"], "notes": "small note"}
    r = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert r.status_code == 201


def test_trade_update_notes_blocked_over_budget(client, auth_headers, account, monkeypatch):
    tid = client.post(
        "/api/trades/",
        json={**_TRADE, "account_id": account["id"], "notes": "start"},
        headers=auth_headers,
    ).json()["id"]
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 50)
    r = client.patch(f"/api/trades/{tid}", json={"notes": "x" * 200}, headers=auth_headers)
    assert r.status_code == 413


def test_admin_storage_includes_text(client, auth_headers, account, admin_headers, monkeypatch):
    # The shared TestClient keeps cookies; admin logs in last, so its session
    # cookie would override the Bearer headers. Clear cookies so each request
    # authenticates as the user named by its Authorization header.
    client.cookies.clear()
    client.put(
        "/api/journal/2026-05-01",
        json={"date": "2026-05-01", "content": "<p>hello world</p>", "mood": 3},
        headers=auth_headers,
    )
    client.post(
        "/api/trades/",
        json={**_TRADE, "account_id": account["id"], "notes": "a trade note"},
        headers=auth_headers,
    )
    # Bust the module-level storage cache so we read fresh numbers.
    monkeypatch.setattr("backend.routers.admin._storage_cache", None)
    monkeypatch.setattr("backend.routers.admin._storage_cache_time", 0)

    r = client.get("/api/admin/storage", headers=admin_headers)
    assert r.status_code == 200
    data = r.json()
    assert data["text_total_bytes"] > 0
    assert "text_total_mb" in data
    assert data["text_budget_mb"] == 50
    trader = next(u for u in data["users"] if u["email"] == "trader@test.com")
    assert trader["text_bytes"] > 0
    assert "text_mb" in trader


# ── Soft per-row cap (256 KB), growth-only so legacy rows aren't trapped ──────

def test_row_cap_blocks_new_oversize():
    from backend.text_budget import enforce_row_text_cap
    with pytest.raises(HTTPException) as ei:
        enforce_row_text_cap(0, 300_000)
    assert ei.value.status_code == 413


def test_row_cap_allows_within():
    from backend.text_budget import enforce_row_text_cap
    enforce_row_text_cap(0, 1000)  # no raise


def test_row_cap_allows_shrink_of_legacy_oversize():
    from backend.text_budget import enforce_row_text_cap
    # legacy row 500 KB edited down to 400 KB (still > cap) must be allowed
    enforce_row_text_cap(500_000, 400_000)  # no raise


def test_journal_legacy_oversize_note_can_shrink(client, auth_headers):
    # Simulate a note created under the old 1 MB cap, now > 256 KB.
    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "trader").first()
        db.add(DailyNote(user_id=user.id, date="2026-06-01", content="x" * 300_000))
        db.commit()
    finally:
        db.close()
    # Editing it DOWN (still > 256 KB) is allowed; growing it is blocked.
    ok = client.put("/api/journal/2026-06-01",
                    json={"date": "2026-06-01", "content": "x" * 280_000, "mood": 3},
                    headers=auth_headers)
    assert ok.status_code in (200, 201)
    grow = client.put("/api/journal/2026-06-01",
                       json={"date": "2026-06-01", "content": "x" * 320_000, "mood": 3},
                       headers=auth_headers)
    assert grow.status_code == 413
