"""Admin read-only "View data" access (admin bypass in get_effective_user).

An admin may view any user's data via ?student_id= without a MentorConnection.
The access is read-only by construction: get_effective_user feeds only GET
endpoints, so an admin can never write to another user's data through it.

Each actor gets its OWN TestClient. get_current_user prefers the httpOnly
cookie over the Bearer header (auth.py), and TestClient persists cookies, so a
single shared client would let the last login's cookie bleed across actors.
Separate clients keep each request unambiguously authenticated as one user.
"""
from fastapi.testclient import TestClient

from backend.main import app
from backend.models import User
from backend.tests.conftest import TestSession

TRADE_PAYLOAD = {
    "symbol": "EURUSD",
    "direction": "buy",
    "entry_price": 1.1000,
    "exit_price": 1.1050,
    "lots": 0.1,
    "profit_loss": 50.0,
    "open_time": "2026-01-15T10:00:00",
    "close_time": "2026-01-15T12:00:00",
    "status": "closed",
}
ACCOUNT_PAYLOAD = {
    "name": "Test Account",
    "initial_balance": 10000.0,
    "account_type": "real",
    "currency": "USD",
}


def _user_id(username: str) -> int:
    db = TestSession()
    try:
        return db.query(User).filter(User.username == username).first().id
    finally:
        db.close()


def _actor(username: str, email: str, password: str = "secret123", *, is_admin: bool = False):
    """Return a fresh TestClient logged in (via cookie) as a brand-new user."""
    # Clear the auth limiters first — a test may spin up several actors from the
    # same TestClient IP and would otherwise trip the per-IP register/login cap.
    from backend.routers.auth import login_limiter, register_limiter
    register_limiter._attempts.clear()
    login_limiter._attempts.clear()
    c = TestClient(app)
    c.cookies.clear()
    r = c.post("/api/auth/register", json={"email": email, "username": username, "password": password})
    assert r.status_code == 201, r.text
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    uid = _user_id(username)
    if is_admin:
        db = TestSession()
        try:
            db.query(User).filter(User.id == uid).update({"is_admin": True})
            db.commit()
        finally:
            db.close()
    return c, uid


def test_admin_can_read_user_data_via_student_id():
    trader, trader_id = _actor("trader", "trader@test.com")
    admin, _ = _actor("admin", "admin@test.com", "admin1234", is_admin=True)

    acc = trader.post("/api/accounts/", json=ACCOUNT_PAYLOAD).json()
    assert trader.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": acc["id"]}).status_code == 201

    # admin reads the trader's accounts
    r = admin.get(f"/api/accounts/?student_id={trader_id}")
    assert r.status_code == 200, r.text
    assert any(a["id"] == acc["id"] for a in r.json())

    # admin reads the trader's trades
    r = admin.get(f"/api/trades/?student_id={trader_id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] >= 1
    assert any(t["symbol"] == "EURUSD" for t in body["items"])


def test_non_admin_non_mentor_cannot_view():
    trader, trader_id = _actor("trader", "trader@test.com")
    bob, _ = _actor("bob", "bob@test.com")  # ordinary user, no mentor link, not admin

    r = bob.get(f"/api/accounts/?student_id={trader_id}")
    assert r.status_code == 403


def test_admin_view_is_read_only():
    """Admin viewing must never be able to write to the viewed user's data."""
    trader, trader_id = _actor("trader", "trader@test.com")
    admin, _ = _actor("admin", "admin@test.com", "admin1234", is_admin=True)

    acc = trader.post("/api/accounts/", json=ACCOUNT_PAYLOAD).json()
    base_total = trader.get("/api/trades/").json()["total"]

    # admin tries to create a trade on the trader's account (even passing student_id).
    # POST resolves the requester via get_current_user (the admin), who does NOT
    # own the account → _check_account 404s. Nothing is written under the trader.
    r = admin.post(
        f"/api/trades/?student_id={trader_id}",
        json={**TRADE_PAYLOAD, "account_id": acc["id"]},
    )
    assert r.status_code == 404, r.text

    assert trader.get("/api/trades/").json()["total"] == base_total


def test_two_admins_view_independently():
    """Two admins viewing different (or the same) users must not interfere.

    Viewing state is per-client (frontend store) and resolved per-request on the
    backend via the student_id query param against the requesting admin — there
    is no shared server-side "who is viewing whom" state. This interleaves two
    admin clients to prove each only ever sees the user it asked for.
    """
    sx, sx_id = _actor("studentx", "sx@test.com")
    sy, sy_id = _actor("studenty", "sy@test.com")
    a1, _ = _actor("admin1", "a1@test.com", "admin1234", is_admin=True)
    a2, _ = _actor("admin2", "a2@test.com", "admin1234", is_admin=True)

    ax = sx.post("/api/accounts/", json={**ACCOUNT_PAYLOAD, "name": "AcctX"}).json()
    sx.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": ax["id"], "symbol": "EURUSD"})
    ay = sy.post("/api/accounts/", json={**ACCOUNT_PAYLOAD, "name": "AcctY"}).json()
    sy.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": ay["id"], "symbol": "GBPJPY"})

    # admin1 views X while admin2 views Y — interleaved, each sees only its target
    assert [a["name"] for a in a1.get(f"/api/accounts/?student_id={sx_id}").json()] == ["AcctX"]
    assert [a["name"] for a in a2.get(f"/api/accounts/?student_id={sy_id}").json()] == ["AcctY"]
    assert {t["symbol"] for t in a1.get(f"/api/trades/?student_id={sx_id}").json()["items"]} == {"EURUSD"}
    assert {t["symbol"] for t in a2.get(f"/api/trades/?student_id={sy_id}").json()["items"]} == {"GBPJPY"}

    # both admins view the SAME user X — both correctly get X's data, no bleed
    assert {t["symbol"] for t in a1.get(f"/api/trades/?student_id={sx_id}").json()["items"]} == {"EURUSD"}
    assert {t["symbol"] for t in a2.get(f"/api/trades/?student_id={sx_id}").json()["items"]} == {"EURUSD"}
