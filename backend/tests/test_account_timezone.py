"""Tests for the per-account IANA timezone feature.

Covers: Account schema (default + create + invalid + update), TradeOut
denormalization of account_timezone, and analytics bucketing in account-TZ.
"""


# ── Account schema ───────────────────────────────────────────────────────────


def test_account_default_timezone_is_utc(client, auth_headers):
    """Accounts created without `timezone` get the 'UTC' default."""
    resp = client.post("/api/accounts/", json={
        "name": "No TZ",
        "initial_balance": 1000.0,
    }, headers=auth_headers)
    assert resp.status_code == 201
    assert resp.json()["timezone"] == "UTC"


def test_account_create_with_iana_timezone(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "Athens",
        "initial_balance": 1000.0,
        "timezone": "Europe/Athens",
    }, headers=auth_headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["timezone"] == "Europe/Athens"
    # Round-trip via list endpoint
    listed = client.get("/api/accounts/", headers=auth_headers).json()
    assert any(a["timezone"] == "Europe/Athens" for a in listed)


def test_account_create_invalid_timezone_rejected(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "Bad TZ",
        "initial_balance": 1000.0,
        "timezone": "Nope/Notreal",
    }, headers=auth_headers)
    assert resp.status_code == 422


def test_account_update_timezone(client, auth_headers, account):
    """PATCH /accounts/{id} updates timezone."""
    resp = client.patch(
        f"/api/accounts/{account['id']}",
        json={"timezone": "Asia/Tokyo"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["timezone"] == "Asia/Tokyo"


def test_account_update_invalid_timezone_rejected(client, auth_headers, account):
    resp = client.patch(
        f"/api/accounts/{account['id']}",
        json={"timezone": "Bogus/Zone"},
        headers=auth_headers,
    )
    assert resp.status_code == 422


# ── TradeOut denormalization ─────────────────────────────────────────────────


def test_trade_out_carries_account_timezone(client, auth_headers):
    """TradeOut embeds `account_timezone` so the frontend can format
    timestamps without a join."""
    acc = client.post("/api/accounts/", json={
        "name": "Athens Trades",
        "initial_balance": 5000.0,
        "timezone": "Europe/Athens",
    }, headers=auth_headers).json()

    trade = {
        "account_id": acc["id"],
        "symbol": "EURUSD",
        "direction": "buy",
        "entry_price": 1.10,
        "exit_price": 1.12,
        "lots": 1.0,
        "profit_loss": 200.0,
        "status": "closed",
        "open_time": "2026-05-17T10:00:00Z",
        "close_time": "2026-05-17T14:00:00Z",
    }
    resp = client.post("/api/trades/", json=trade, headers=auth_headers)
    assert resp.status_code == 201, resp.text
    out = resp.json()
    assert out["account_timezone"] == "Europe/Athens"

    # GET /trades/{id} also includes it
    single = client.get(f"/api/trades/{out['id']}", headers=auth_headers).json()
    assert single["account_timezone"] == "Europe/Athens"

    # List endpoint includes it on items
    listed = client.get("/api/trades/", headers=auth_headers).json()
    assert listed["items"][0]["account_timezone"] == "Europe/Athens"


# ── Analytics TZ-aware bucketing ─────────────────────────────────────────────


def test_analytics_buckets_by_hour_in_account_tz(client, auth_headers):
    """A trade opened at 02:30 UTC for a NY account (UTC-4 in May DST = EDT)
    should bucket into hour=22 (the previous wall-clock day), not 2.
    Same applies to by_day: the trade falls on the preceding weekday in NY."""
    acc = client.post("/api/accounts/", json={
        "name": "NY",
        "initial_balance": 1000.0,
        "timezone": "America/New_York",
    }, headers=auth_headers).json()
    # 2026-05-17 (Sun) at 02:30 UTC → 2026-05-16 (Sat) at 22:30 EDT
    client.post("/api/trades/", json={
        "account_id": acc["id"],
        "symbol": "EURUSD",
        "direction": "buy",
        "entry_price": 1.10,
        "exit_price": 1.11,
        "lots": 1.0,
        "profit_loss": 100.0,
        "status": "closed",
        "open_time": "2026-05-17T02:30:00Z",
        "close_time": "2026-05-17T03:00:00Z",
    }, headers=auth_headers)

    data = client.get("/api/trades/analytics", headers=auth_headers).json()
    hours = [b["hour"] for b in data["time_stats"]["by_hour"]]
    assert "22:00" in hours, f"expected 22:00 in by_hour buckets, got {hours}"
    assert "2:00" not in hours

    # Saturday in NY (day_idx Sun=0..Sat=6 → Sat=6); not Sunday (0).
    day_indices = [b["day_idx"] for b in data["time_stats"]["by_day"]]
    assert 6 in day_indices, f"expected Saturday (idx 6), got {day_indices}"
    assert 0 not in day_indices


def test_analytics_buckets_per_account_tz_multiaccount(client, auth_headers):
    """Two accounts in different timezones, one trade in each at the same
    UTC instant — each trade buckets into its own account's local hour."""
    acc_athens = client.post("/api/accounts/", json={
        "name": "Athens",
        "initial_balance": 1000.0,
        "timezone": "Europe/Athens",
    }, headers=auth_headers).json()
    acc_tokyo = client.post("/api/accounts/", json={
        "name": "Tokyo",
        "initial_balance": 1000.0,
        "timezone": "Asia/Tokyo",
    }, headers=auth_headers).json()

    # 2026-05-18 (Mon) 06:00 UTC → 09:00 Athens (EEST UTC+3) and 15:00 Tokyo (JST UTC+9)
    for acc_id in (acc_athens["id"], acc_tokyo["id"]):
        client.post("/api/trades/", json={
            "account_id": acc_id,
            "symbol": "EURUSD",
            "direction": "buy",
            "entry_price": 1.10,
            "exit_price": 1.11,
            "lots": 1.0,
            "profit_loss": 50.0,
            "status": "closed",
            "open_time": "2026-05-18T06:00:00Z",
            "close_time": "2026-05-18T07:00:00Z",
        }, headers=auth_headers)

    data = client.get("/api/trades/analytics", headers=auth_headers).json()
    hours = {b["hour"]: b["trades"] for b in data["time_stats"]["by_hour"]}
    assert hours.get("9:00") == 1, f"expected Athens bucket at 9:00 with 1 trade, got {hours}"
    assert hours.get("15:00") == 1, f"expected Tokyo bucket at 15:00 with 1 trade, got {hours}"


# ── session bucketing in account TZ ──────────────────────────────────────────


def test_update_trade_reassign_account_rebuckets_session(client, auth_headers):
    """Moving a trade to an account in a different TZ recomputes its session
    bucket in the NEW account's timezone (not just when open_time changes)."""
    utc = client.post("/api/accounts/", json={
        "name": "UTC sess", "initial_balance": 1000.0, "timezone": "UTC",
    }, headers=auth_headers).json()
    tokyo = client.post("/api/accounts/", json={
        "name": "JP sess", "initial_balance": 1000.0, "timezone": "Asia/Tokyo",
    }, headers=auth_headers).json()

    # 23:00 UTC on the UTC account → "evening"
    created = client.post("/api/trades/", json={
        "account_id": utc["id"], "symbol": "EURUSD", "direction": "buy",
        "entry_price": 1.1, "exit_price": 1.2, "lots": 1.0, "profit_loss": 10.0,
        "status": "closed", "open_time": "2026-01-15T23:00:00Z",
        "close_time": "2026-01-16T00:00:00Z",
    }, headers=auth_headers)
    assert created.status_code == 201, created.text
    tid = created.json()["id"]
    assert created.json()["session"] == "evening"

    # Reassign to Tokyo (UTC+9): 23:00 UTC → 08:00 JST → "morning"
    patched = client.patch(f"/api/trades/{tid}",
                           json={"account_id": tokyo["id"]}, headers=auth_headers)
    assert patched.status_code == 200, patched.text
    assert patched.json()["session"] == "morning"


def test_binance_sync_buckets_session_in_account_tz(client, auth_headers):
    """A sync engine's _upload_trades must wire get_account_timezone so a
    non-UTC account's trade buckets in local time — regression guard against
    the acct_tz argument being dropped (which would silently revert to UTC)."""
    from datetime import datetime, timezone
    from backend import binance_sync
    from backend.models import User, Account, Trade
    from backend.tests.conftest import TestSession

    db = TestSession()
    user = db.query(User).filter(User.username == "trader").first()
    tokyo = Account(user_id=user.id, name="JP-sync", initial_balance=1000.0,
                    currency="USD", timezone="Asia/Tokyo")
    db.add(tokyo)
    db.commit()
    acc_id = tokyo.id

    binance_sync._upload_trades(db, acc_id, [{
        "binance_trade_id": "bt-tz-morning",
        "symbol": "BTCUSDT", "direction": "buy", "status": "closed",
        "entry_price": 100.0, "exit_price": 110.0, "lots": 1.0,
        "profit_loss": 10.0, "commission": 0.0, "swap": 0.0,
        "open_time": datetime(2026, 1, 15, 23, 0, tzinfo=timezone.utc),  # 08:00 JST
        "close_time": datetime(2026, 1, 16, 0, 0, tzinfo=timezone.utc),
    }])
    db.close()

    db = TestSession()
    t = db.query(Trade).filter(Trade.binance_trade_id == "bt-tz-morning").first()
    sess = t.session
    db.close()
    assert sess == "morning", f"23:00 UTC = 08:00 Tokyo → morning, got {sess}"
