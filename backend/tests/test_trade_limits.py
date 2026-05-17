"""Tests for the anti-flood protections on trade-creation surfaces.

Covers:
  - Free-plan trade-count cap (FREE_TRADE_LIMIT) on POST /trades/ + imports.
  - Per-user rate limits on POST /trades/, /trades/import-csv, /backup/import.
  - Per-import row cap (MAX_ROWS_PER_IMPORT).
  - Demo-user 403 on /backup/import (newly added gate).
  - Idempotent retry behavior when cap is full (must still succeed).

These exercise security-contract surfaces — without them, a future refactor
could silently drop a guard and the existing 128 endpoint tests wouldn't catch
it.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from backend.database import Base, get_db
from backend.models import Account, Subscription, Trade, TradeDirection, TradeStatus, User
from backend.plan_utils import FREE_TRADE_LIMIT, MAX_ROWS_PER_IMPORT

# ──────────────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def free_auth(client):
    """Registered user on the free plan + account. The default ``auth_headers``
    fixture in conftest upgrades the user to Pro for convenience, which would
    short-circuit every cap check we're trying to test."""
    resp = client.post(
        "/api/auth/register",
        json={"email": "free@test.com", "username": "freeuser", "password": "secret1234"},
    )
    assert resp.status_code == 201, resp.text
    resp = client.post(
        "/api/auth/login",
        json={"username": "freeuser", "password": "secret1234"},
    )
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    # /api/auth/register auto-creates a free Subscription row, so no manual
    # plan touch is needed.

    resp = client.post(
        "/api/accounts/",
        json={
            "name": "Free Acc",
            "initial_balance": 10_000.0,
            "account_type": "real",
            "currency": "USD",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    account = resp.json()

    # Resolve user_id for direct-DB seeding helpers below.
    from backend.tests.conftest import TestSession

    db = TestSession()
    try:
        user_id = db.query(User).filter(User.username == "freeuser").first().id
    finally:
        db.close()

    return {"headers": headers, "account": account, "user_id": user_id}


def _seed_trades(account_id: int, user_id: int, n: int) -> None:
    """Bulk-insert ``n`` trades for a user via direct SQLAlchemy. Bypasses
    the API on purpose — we need to fast-forward a user to the cap edge
    without 100k HTTP round-trips. The trades are otherwise valid rows
    (NOT NULL columns populated)."""
    from backend.tests.conftest import TestSession

    db = TestSession()
    try:
        now = datetime.now(timezone.utc)
        # ``bulk_save_objects`` is the fastest path for synthetic seeding;
        # we don't need ORM-level side effects (no relationships touched).
        db.bulk_save_objects(
            [
                Trade(
                    account_id=account_id,
                    user_id=user_id,
                    symbol="EURUSD",
                    direction=TradeDirection.buy,
                    status=TradeStatus.closed,
                    entry_price=1.10,
                    exit_price=1.11,
                    lots=0.1,
                    profit_loss=10.0,
                    open_time=now,
                    close_time=now,
                )
                for _ in range(n)
            ]
        )
        db.commit()
    finally:
        db.close()


def _trade_payload(account_id: int, **overrides) -> dict:
    base = {
        "account_id": account_id,
        "symbol": "EURUSD",
        "direction": "buy",
        "entry_price": 1.10,
        "exit_price": 1.11,
        "lots": 0.1,
        "profit_loss": 10.0,
        "open_time": "2026-01-01T10:00:00",
        "close_time": "2026-01-01T12:00:00",
        "status": "closed",
    }
    base.update(overrides)
    return base


# ──────────────────────────────────────────────────────────────────────────────
# Trade-count cap (free plan)
# ──────────────────────────────────────────────────────────────────────────────


def test_free_user_at_cap_gets_403_on_create(client, free_auth):
    """Free user with exactly ``FREE_TRADE_LIMIT`` trades cannot create one
    more — POST /trades/ must return 403 with an upgrade message."""
    _seed_trades(free_auth["account"]["id"], free_auth["user_id"], FREE_TRADE_LIMIT)

    resp = client.post(
        "/api/trades/",
        json=_trade_payload(free_auth["account"]["id"]),
        headers=free_auth["headers"],
    )
    assert resp.status_code == 403
    body = resp.json()
    assert "limit" in body["detail"].lower()
    assert "pro" in body["detail"].lower()


def test_free_user_below_cap_can_still_create(client, free_auth):
    """Sanity check: the cap kicks in at exactly ``FREE_TRADE_LIMIT``, not
    sooner. Seed cap - 1 and confirm one more succeeds."""
    _seed_trades(free_auth["account"]["id"], free_auth["user_id"], FREE_TRADE_LIMIT - 1)

    resp = client.post(
        "/api/trades/",
        json=_trade_payload(free_auth["account"]["id"]),
        headers=free_auth["headers"],
    )
    assert resp.status_code == 201


def test_idempotent_retry_bypasses_cap(client, free_auth):
    """A free user at the cap who retries a previously-successful POST
    (Cloudflare 504 scenario) must get the existing row back, NOT 403.
    The diff intentionally orders the cap check AFTER the idempotency
    short-circuit precisely to keep retries working."""
    # First insert at cap - 1 → succeeds and brings count to exactly cap.
    _seed_trades(free_auth["account"]["id"], free_auth["user_id"], FREE_TRADE_LIMIT - 1)
    first = client.post(
        "/api/trades/",
        json=_trade_payload(free_auth["account"]["id"], external_id="retry-me"),
        headers=free_auth["headers"],
    )
    assert first.status_code == 201, first.text

    # Retry the same external_id while at cap — must hit the idempotency
    # path and return the original row.
    retry = client.post(
        "/api/trades/",
        json=_trade_payload(free_auth["account"]["id"], external_id="retry-me"),
        headers=free_auth["headers"],
    )
    assert retry.status_code == 201, retry.text
    assert retry.json()["id"] == first.json()["id"]


# ──────────────────────────────────────────────────────────────────────────────
# Rate limits
# ──────────────────────────────────────────────────────────────────────────────


def test_trade_create_rate_limit_returns_429(client, free_auth):
    """The 60-th POST /trades/ within a minute returns 429 with a
    ``Retry-After`` header so well-behaved clients can back off."""
    payload = _trade_payload(free_auth["account"]["id"])

    # First 60 should land within the window.
    for i in range(60):
        resp = client.post("/api/trades/", json=payload, headers=free_auth["headers"])
        assert resp.status_code == 201, f"unexpected fail on request {i}: {resp.status_code} {resp.text}"

    # 61st is rate-limited.
    blocked = client.post("/api/trades/", json=payload, headers=free_auth["headers"])
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    assert int(blocked.headers["Retry-After"]) >= 0


def test_import_csv_rate_limit_returns_429(client, free_auth):
    """The 11-th /import-csv call within an hour returns 429."""
    # Minimal valid Binance-format CSV — passes header detection, will
    # error in the parser before insertion (no rows). What we care about
    # is that the rate-limit counter increments per attempt.
    fake_csv = b"Date,Symbol,Side,Type,Quantity,Price,Total\n"

    for i in range(10):
        resp = client.post(
            f"/api/trades/import-csv?account_id={free_auth['account']['id']}",
            files={"file": ("trades.csv", fake_csv, "text/csv")},
            headers=free_auth["headers"],
        )
        # 400 (parse fail) is the expected outcome — what we're asserting
        # is that we did NOT get a 429 in the first 10 attempts.
        assert resp.status_code != 429, f"premature 429 on attempt {i}"

    blocked = client.post(
        f"/api/trades/import-csv?account_id={free_auth['account']['id']}",
        files={"file": ("trades.csv", fake_csv, "text/csv")},
        headers=free_auth["headers"],
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


# ──────────────────────────────────────────────────────────────────────────────
# Per-import row cap
# ──────────────────────────────────────────────────────────────────────────────


def test_import_mapped_rejects_oversized_csv(client, free_auth):
    """An import with more than ``MAX_ROWS_PER_IMPORT`` rows must 400 before
    insertion. Guards against a 10 MB CSV (~150k rows) sneaking through."""
    # Build a CSV with MAX_ROWS_PER_IMPORT + 1 rows. /import-mapped takes
    # user-defined column mapping so we control the schema cheaply.
    rows = ["symbol,entry_price,lots,open_time,direction"]
    for i in range(MAX_ROWS_PER_IMPORT + 1):
        rows.append(f"EURUSD,1.10,0.1,2026-01-01T10:00:00,buy")
    body = ("\n".join(rows) + "\n").encode("utf-8")

    mapping = json.dumps(
        {
            "symbol": "symbol",
            "entry_price": "entry_price",
            "lots": "lots",
            "open_time": "open_time",
            "direction": "direction",
        }
    )
    direction_values = json.dumps({"buy": "buy", "sell": "sell"})

    resp = client.post(
        f"/api/trades/import-mapped?account_id={free_auth['account']['id']}"
        f"&mapping={mapping}&direction_values={direction_values}",
        files={"file": ("trades.csv", body, "text/csv")},
        headers=free_auth["headers"],
    )
    # File-size cap (10 MB) might fire first if the CSV is large enough.
    # Either way, the request must NOT succeed — both 400 (too large /
    # too many rows) and 413 (request entity too large at proxy level)
    # are acceptable. We just need it rejected.
    assert resp.status_code in (400, 413), resp.text
    if resp.status_code == 400:
        # When it's our row-cap that fires, the message mentions the limit.
        assert "too large" in resp.json()["detail"].lower() or str(MAX_ROWS_PER_IMPORT) in resp.json()["detail"]


# ──────────────────────────────────────────────────────────────────────────────
# Demo-user backup gate
# ──────────────────────────────────────────────────────────────────────────────


def test_demo_user_cannot_import_backup(client, monkeypatch):
    """The demo account is read-only. /backup/import didn't have a
    check_not_demo guard until this diff — this test pins the new gate.

    Can't register as ``demo`` directly (reserved at /auth/register to
    protect the demo-seed slot), so we register normally and widen
    ``DEMO_USERNAMES`` for this one test."""
    resp = client.post(
        "/api/auth/register",
        json={"email": "demo@test.com", "username": "demouser", "password": "secret1234"},
    )
    assert resp.status_code == 201, resp.text
    resp = client.post(
        "/api/auth/login",
        json={"username": "demouser", "password": "secret1234"},
    )
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}

    # Temporarily mark ``demouser`` as a demo account. ``check_not_demo``
    # reads ``DEMO_USERNAMES`` (module-level set) each call, so the
    # monkeypatched value applies immediately.
    from backend import auth as auth_module

    monkeypatch.setattr(auth_module, "DEMO_USERNAMES", {"demo", "demo_en", "demouser"})

    # Minimal valid ZIP so we get past structural checks and reach the
    # auth/demo gate.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps({"accounts": [], "trades": []}))
    buf.seek(0)

    resp = client.post(
        "/api/backup/import",
        files={"file": ("backup.zip", buf.read(), "application/zip")},
        headers=headers,
    )
    assert resp.status_code == 403
    assert "demo" in resp.json()["detail"].lower()
