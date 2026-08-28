"""Tests for admin panel functionality."""
import sys
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def test_user_has_is_admin_field(client, auth_headers):
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "is_admin" in data
    assert data["is_admin"] is False


def test_non_admin_cannot_access_admin_endpoint(client, auth_headers):
    resp = client.get("/api/admin/stats", headers=auth_headers)
    assert resp.status_code == 403


def test_admin_can_access_admin_endpoint(client, admin_headers):
    resp = client.get("/api/admin/stats", headers=admin_headers)
    assert resp.status_code == 200


def test_admin_stats_structure(client, admin_headers):
    resp = client.get("/api/admin/stats", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "total_users" in data
    assert "verified_users" in data
    assert "users_by_plan" in data
    assert "total_accounts" in data
    assert "total_trades" in data
    assert "new_users_today" in data
    assert "new_users_this_week" in data
    assert "new_users_this_month" in data
    assert data["total_users"] >= 1


def test_admin_stats_unauthenticated(client):
    resp = client.get("/api/admin/stats")
    assert resp.status_code in (401, 403)


def test_admin_list_users(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data
    assert data["total"] >= 2


def test_admin_list_users_search(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users?search=trader", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["username"] == "trader"


def test_admin_get_user_detail(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users?search=trader", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]
    resp = client.get(f"/api/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["username"] == "trader"
    assert "accounts" in data
    assert "trade_count" in data


def test_admin_update_user(client, admin_headers, auth_headers):
    client.cookies.clear()
    resp = client.get("/api/admin/users?search=trader", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]
    resp = client.patch(f"/api/admin/users/{user_id}", json={"is_verified": True}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["is_verified"] is True


def test_admin_delete_user(client, admin_headers):
    client.post("/api/auth/register", json={"email": "delete@test.com", "username": "deleteme", "password": "pass1234"})
    resp = client.get("/api/admin/users?search=deleteme", headers=admin_headers)
    user_id = resp.json()["items"][0]["id"]
    resp = client.delete(f"/api/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 204
    resp = client.get(f"/api/admin/users/{user_id}", headers=admin_headers)
    assert resp.status_code == 404


def test_admin_cannot_delete_self(client, admin_headers):
    resp = client.get("/api/auth/me", headers=admin_headers)
    admin_id = resp.json()["id"]
    resp = client.delete(f"/api/admin/users/{admin_id}", headers=admin_headers)
    assert resp.status_code == 400


def test_non_admin_cannot_list_users(client, auth_headers):
    resp = client.get("/api/admin/users", headers=auth_headers)
    assert resp.status_code == 403


def test_feature_request_saved_to_db(client, auth_headers, admin_headers):
    from unittest.mock import patch
    with patch("backend.email_service.send_feature_request", return_value=True):
        client.post("/api/auth/feature-request", json={
            "title": "Dark mode",
            "description": "Please add dark mode",
        }, headers=auth_headers)

    resp = client.get("/api/admin/feature-requests", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1
    assert data[0]["title"] == "Dark mode"
    assert data[0]["status"] == "new"


def test_admin_update_feature_request_status(client, auth_headers, admin_headers):
    from unittest.mock import patch
    with patch("backend.email_service.send_feature_request", return_value=True):
        client.post("/api/auth/feature-request", json={
            "title": "Test feature",
            "description": "Test",
        }, headers=auth_headers)

    resp = client.get("/api/admin/feature-requests", headers=admin_headers)
    fr_id = resp.json()[0]["id"]

    resp = client.patch(f"/api/admin/feature-requests/{fr_id}", json={"status": "planned"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "planned"


# ── User sort ────────────────────────────────────────────────────────────────
#
# The admin list endpoint accepts `sort` (whitelisted column) and `sort_dir`
# (asc/desc). NULLs always go last so a user who never authed doesn't outrank
# someone who did, in either direction. Unknown values fall back to defaults
# rather than 500 — the param surface is admin-only but still client-controlled.

def _seed_users_with_activity(client):
    """Insert three users directly with distinct created_at and last_activity_at
    so sort ordering is observable. Bypasses the register endpoint to dodge the
    rate limiter — we don't need auth flow here, just rows. Created with
    increasing timestamps (alpha oldest, charlie newest) so created_at sort
    has a deterministic answer; last_activity_at stamps are chosen
    independently so the two sort modes diverge."""
    from datetime import datetime, timedelta, timezone
    from backend.tests.conftest import TestSession
    from backend.models import User
    from backend.auth import hash_password

    db = TestSession()
    try:
        now = datetime.now(timezone.utc)
        seeds = [
            # name,    created_at offset,        last_activity_at
            ("alpha",   timedelta(days=3),       now - timedelta(hours=1)),  # oldest, recent activity
            ("bravo",   timedelta(days=2),       None),                       # never logged in
            ("charlie", timedelta(days=1),       now - timedelta(days=1)),    # newest, day-old activity
        ]
        for name, age, activity in seeds:
            u = User(
                username=name,
                email=f"{name}@test.com",
                hashed_password=hash_password("pass1234"),
                is_verified=False,
            )
            u.created_at = now - age
            u.last_activity_at = activity
            db.add(u)
        db.commit()
    finally:
        db.close()


def _usernames_in_order(items: list[dict], among: set[str]) -> list[str]:
    """Project response to just usernames we care about, preserving order."""
    return [it["username"] for it in items if it["username"] in among]


def test_sort_last_activity_desc_puts_null_last(client, admin_headers):
    _seed_users_with_activity(client)
    resp = client.get("/api/admin/users?sort=last_activity_at&sort_dir=desc&page_size=20", headers=admin_headers)
    assert resp.status_code == 200
    order = _usernames_in_order(resp.json()["items"], {"alpha", "bravo", "charlie"})
    # admin (now) > alpha (1h) > trader (12h) > charlie (1d) > bravo (NULL last)
    assert order == ["alpha", "charlie", "bravo"]


def test_sort_last_activity_asc_still_puts_null_last(client, admin_headers):
    """NULLs go last regardless of direction — a user who never logged in
    shouldn't show up first when the admin sorts ascending."""
    _seed_users_with_activity(client)
    resp = client.get("/api/admin/users?sort=last_activity_at&sort_dir=asc&page_size=20", headers=admin_headers)
    assert resp.status_code == 200
    order = _usernames_in_order(resp.json()["items"], {"alpha", "bravo", "charlie"})
    # charlie (1d ago, oldest non-null) > alpha (1h, recent) > bravo (NULL last)
    assert order == ["charlie", "alpha", "bravo"]


def test_sort_unknown_column_falls_back_to_created_at(client, admin_headers):
    """Crafted bad param must not 500 — silent fallback to default sort."""
    _seed_users_with_activity(client)
    resp = client.get("/api/admin/users?sort=password&sort_dir=desc&page_size=20", headers=admin_headers)
    assert resp.status_code == 200
    # Default ordering is created_at desc — the three seeded users were created
    # alpha → bravo → charlie, so desc puts charlie first among them
    order = _usernames_in_order(resp.json()["items"], {"alpha", "bravo", "charlie"})
    assert order == ["charlie", "bravo", "alpha"]


def test_sort_dir_anything_other_than_asc_is_desc(client, admin_headers):
    """`sort_dir=DESC` (uppercase) or empty falls through to desc — quietly
    forgiving but consistent. Whatever the policy, lock the behavior in a test
    so it doesn't drift."""
    _seed_users_with_activity(client)
    for bogus in ["DESC", "descending", "", "down"]:
        resp = client.get(f"/api/admin/users?sort=created_at&sort_dir={bogus}&page_size=20", headers=admin_headers)
        assert resp.status_code == 200, f"sort_dir={bogus!r}"
        order = _usernames_in_order(resp.json()["items"], {"alpha", "bravo", "charlie"})
        assert order == ["charlie", "bravo", "alpha"], f"sort_dir={bogus!r}"


def test_sort_created_at_asc_reverses_default(client, admin_headers):
    _seed_users_with_activity(client)
    resp = client.get("/api/admin/users?sort=created_at&sort_dir=asc&page_size=20", headers=admin_headers)
    assert resp.status_code == 200
    order = _usernames_in_order(resp.json()["items"], {"alpha", "bravo", "charlie"})
    assert order == ["alpha", "bravo", "charlie"]


# ── Active days counter ─────────────────────────────────────────────────────
#
# UserActiveDay records one row per (user, UTC date) the user touched any
# authenticated endpoint. The admin user list exposes a `active_days` count
# and a `sort=active_days` ordering.

def test_active_day_recorded_on_first_authenticated_call(client, auth_headers):
    """First auth-protected request creates today's UserActiveDay row."""
    from backend.tests.conftest import TestSession
    from backend.models import User, UserActiveDay

    # auth_headers fixture already exercised /api/auth/login + a DB write,
    # but the day-row is created on the next authenticated request (login
    # itself sets last_activity_at). One hit to /api/auth/me is enough.
    client.cookies.clear()
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200

    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "trader").first()
        rows = db.query(UserActiveDay).filter(UserActiveDay.user_id == user.id).count()
        assert rows == 1, f"expected exactly one active-day row, got {rows}"
    finally:
        db.close()


def test_active_day_not_double_counted_same_day(client, auth_headers):
    """Repeated requests within the same UTC day must not add extra rows.
    The 60s activity-stamp throttle gates the write, and the unique
    `(user_id, date)` index is the belt to that suspenders."""
    from backend.tests.conftest import TestSession
    from backend.models import User, UserActiveDay

    client.cookies.clear()
    for _ in range(5):
        client.get("/api/auth/me", headers=auth_headers)

    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "trader").first()
        rows = db.query(UserActiveDay).filter(UserActiveDay.user_id == user.id).count()
        assert rows == 1, f"five requests should yield one row, got {rows}"
    finally:
        db.close()


def _seed_users_with_active_days(client):
    """Insert three users and N distinct UserActiveDay rows each (alpha=3,
    bravo=1, charlie=0). Skips the auth flow entirely — we're testing the
    aggregation/sort, not the write path."""
    from datetime import date, timedelta
    from backend.tests.conftest import TestSession
    from backend.models import User, UserActiveDay
    from backend.auth import hash_password

    db = TestSession()
    try:
        today = date.today()
        seeds = [("alpha", 3), ("bravo", 1), ("charlie", 0)]
        for name, day_count in seeds:
            u = User(
                username=name,
                email=f"{name}@test.com",
                hashed_password=hash_password("pass1234"),
                is_verified=False,
            )
            db.add(u)
            db.flush()
            for i in range(day_count):
                db.add(UserActiveDay(user_id=u.id, date=today - timedelta(days=i)))
        db.commit()
    finally:
        db.close()


def test_admin_response_includes_active_days_count(client, admin_headers):
    _seed_users_with_active_days(client)
    resp = client.get("/api/admin/users?search=alpha", headers=admin_headers)
    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["username"] == "alpha"
    assert item["active_days"] == 3

    resp = client.get("/api/admin/users?search=charlie", headers=admin_headers)
    item = resp.json()["items"][0]
    assert item["username"] == "charlie"
    assert item["active_days"] == 0


def test_sort_active_days_desc_orders_highest_first(client, admin_headers):
    _seed_users_with_active_days(client)
    resp = client.get("/api/admin/users?sort=active_days&sort_dir=desc&page_size=20", headers=admin_headers)
    assert resp.status_code == 200
    order = _usernames_in_order(resp.json()["items"], {"alpha", "bravo", "charlie"})
    # alpha (3) > bravo (1) > charlie (0, NULL from outer join → nullslast)
    assert order == ["alpha", "bravo", "charlie"]


def test_sort_active_days_asc_keeps_zero_users_last(client, admin_headers):
    """Project convention: NULLs always go last, matching last_activity_at."""
    _seed_users_with_active_days(client)
    resp = client.get("/api/admin/users?sort=active_days&sort_dir=asc&page_size=20", headers=admin_headers)
    assert resp.status_code == 200
    order = _usernames_in_order(resp.json()["items"], {"alpha", "bravo", "charlie"})
    # bravo (1) > alpha (3), then charlie (0) last
    assert order == ["bravo", "alpha", "charlie"]


# ── Active users series (dashboard chart) ───────────────────────────────────
#
# /admin/stats/active-users powers the "Active users — last N days" chart.
# The metric is DISTINCT users seen online per UTC day — one UserActiveDay
# row per (user, day), written on any authenticated request — NOT users
# whose trades happened to be created/updated that day. Demo accounts are
# excluded: they're shared logins, and the reseed daemon touches their
# trades on a schedule the user never sees.

def test_active_users_series_counts_daily_visitors_not_trade_activity(client, admin_headers):
    """alpha online two days, bravo one day, demo one day (excluded),
    charlie has a trade created yesterday but never visited (not counted).
    All seeded rows sit strictly in the past: the admin's own request to
    the stats endpoint writes admin's UserActiveDay row for *today*, so
    today's count is not deterministic enough to assert against."""
    from datetime import date, datetime, timedelta, timezone
    from backend.tests.conftest import TestSession
    from backend.models import (
        User, UserActiveDay, Account, Trade, TradeDirection, TradeStatus,
    )
    from backend.auth import hash_password

    today = date.today()
    yesterday = today - timedelta(days=1)
    two_days_ago = today - timedelta(days=2)

    db = TestSession()
    try:
        users = {}
        for name in ("alpha", "bravo", "charlie", "demo"):
            u = User(
                username=name,
                email=f"{name}@test.com",
                hashed_password=hash_password("pass1234"),
                is_verified=False,
            )
            db.add(u)
            db.flush()
            users[name] = u

        db.add_all([
            UserActiveDay(user_id=users["alpha"].id, date=yesterday),
            UserActiveDay(user_id=users["alpha"].id, date=two_days_ago),
            UserActiveDay(user_id=users["bravo"].id, date=yesterday),
            UserActiveDay(user_id=users["demo"].id, date=yesterday),
        ])

        acc = Account(user_id=users["charlie"].id, name="A", initial_balance=10000.0)
        db.add(acc)
        db.flush()
        db.add(Trade(
            account_id=acc.id, user_id=users["charlie"].id, symbol="EURUSD",
            direction=TradeDirection.buy, status=TradeStatus.closed,
            entry_price=1.1, lots=0.1,
            open_time=datetime.now(timezone.utc) - timedelta(days=1),
            created_at=datetime.now(timezone.utc) - timedelta(days=1),
        ))
        db.commit()
    finally:
        db.close()

    resp = client.get("/api/admin/stats/active-users?days=4", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["days"] == 4
    series = data["series"]
    assert len(series) == 4

    # Dense consecutive x-axis ending today.
    start = today - timedelta(days=3)
    assert [p["date"] for p in series] == [
        (start + timedelta(days=i)).isoformat() for i in range(4)
    ]

    by_date = {p["date"]: p["count"] for p in series}
    assert by_date[two_days_ago.isoformat()] == 1  # alpha
    assert by_date[yesterday.isoformat()] == 2     # alpha + bravo; demo excluded, charlie's trade irrelevant
    assert by_date[start.isoformat()] == 0         # gap day filled with 0


# ── Payment source sort ─────────────────────────────────────────────────────
#
# The admin list exposes the Subscription.payment_source per user (the "Source"
# column: stripe / crypto / admin) and a `sort=source` ordering. This sort is
# NOT alphabetical — it ranks by whether the user actually paid: paying sources
# (stripe, crypto) on top, then admin-granted pro, then free/no-source. The
# default desc click surfaces paying users first; asc inverts the whole order.

def _seed_users_with_payment_source(client):
    """Insert four users covering all payment_source states: two paying
    (stripe, crypto), one admin-granted, one free (NULL). Exercises the
    `sort=source` ranking without touching Stripe/crypto billing."""
    from backend.tests.conftest import TestSession
    from backend.models import User, Subscription
    from backend.auth import hash_password

    db = TestSession()
    try:
        # name,    payment_source
        seeds = [
            ("alpha",   "stripe"),  # paid
            ("bravo",   "crypto"),  # paid
            ("charlie", "admin"),   # manually granted — not a payment
            ("delta",   None),      # free / no payment source
        ]
        for name, source in seeds:
            u = User(
                username=name,
                email=f"{name}@test.com",
                hashed_password=hash_password("pass1234"),
                is_verified=False,
            )
            db.add(u)
            db.flush()
            db.add(Subscription(user_id=u.id, plan="free", status="active", payment_source=source))
        db.commit()
    finally:
        db.close()


_SOURCE_NAMES = {"alpha", "bravo", "charlie", "delta"}


def test_sort_source_desc_puts_paying_users_first(client, admin_headers):
    """Default (desc) click: stripe + crypto on top, then admin, then free."""
    _seed_users_with_payment_source(client)
    resp = client.get("/api/admin/users?sort=source&sort_dir=desc&page_size=50", headers=admin_headers)
    assert resp.status_code == 200
    order = _usernames_in_order(resp.json()["items"], _SOURCE_NAMES)
    # stripe (alpha) > crypto (bravo) > admin (charlie) > NULL (delta)
    assert order == ["alpha", "bravo", "charlie", "delta"]
    # core requirement: both paying users rank ahead of both non-paying ones
    assert set(order[:2]) == {"alpha", "bravo"}


def test_sort_source_asc_inverts_to_free_first(client, admin_headers):
    """asc inverts the ranking — free/no-source first, paying users last."""
    _seed_users_with_payment_source(client)
    resp = client.get("/api/admin/users?sort=source&sort_dir=asc&page_size=50", headers=admin_headers)
    assert resp.status_code == 200
    order = _usernames_in_order(resp.json()["items"], _SOURCE_NAMES)
    # free (delta) > admin (charlie) > crypto (bravo) > stripe (alpha)
    assert order == ["delta", "charlie", "bravo", "alpha"]


def test_sort_source_same_bucket_paginates_deterministically(client, admin_headers):
    """Users sharing one payment_source bucket must page without overlap or
    gaps. The CASE rank is identical for all of them, so the only thing keeping
    pagination stable is the unique User.id tiebreak — assert it actually
    orders within the bucket (newest id first) instead of shuffling. Guards the
    tiebreak the desc/asc tests above can't, since those seed distinct buckets."""
    from backend.tests.conftest import TestSession
    from backend.models import User, Subscription
    from backend.auth import hash_password

    db = TestSession()
    try:
        for i in range(5):
            u = User(
                username=f"payer{i}",
                email=f"payer{i}@test.com",
                hashed_password=hash_password("pass1234"),
                is_verified=False,
            )
            db.add(u)
            db.flush()  # assign id before the Subscription FK
            db.add(Subscription(user_id=u.id, plan="pro", status="active", payment_source="stripe"))
        db.commit()
    finally:
        db.close()

    # All five share the top (stripe) bucket. Page through 2 at a time and
    # collect them across pages: each must appear exactly once, in id-desc order.
    payers = {f"payer{i}" for i in range(5)}
    seen: list[str] = []
    for page in (1, 2, 3):
        resp = client.get(
            f"/api/admin/users?sort=source&sort_dir=desc&page={page}&page_size=2",
            headers=admin_headers,
        )
        assert resp.status_code == 200
        seen += _usernames_in_order(resp.json()["items"], payers)

    # No repeats, no skips, and deterministic order driven by the id tiebreak.
    assert seen == ["payer4", "payer3", "payer2", "payer1", "payer0"]
