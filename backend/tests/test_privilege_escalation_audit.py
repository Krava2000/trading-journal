"""
LIVE privilege-escalation / broken-access-control pen-test.

Threat model: a malicious *authenticated* user who fully controls the client.
They can edit the JS bundle, delete `PlanGate`, replay or hand-craft any HTTP
request, and forge tokens. The frontend is therefore UNTRUSTED — every attack
below is a real HTTP request through the actual `backend.main:app`, and each
test asserts the BACKEND independently refuses the escalation.

A failing test here = a genuinely exploitable vulnerability.

Run from the repo root (f:/app):
    python -m pytest backend/tests/test_privilege_escalation_audit.py -v
"""
import base64
import json

from fastapi.testclient import TestClient
from jose import jwt

from backend.main import app


# ─── helpers (black-box: API only) ──────────────────────────────────────────

def _register(client, username, email, password="secret123"):
    r = client.post("/api/auth/register",
                    json={"email": email, "username": username, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _login(client, username, password="secret123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.cookies['access_token']}"}


def _free_user(client, username="victim", email="victim@test.com"):
    """A genuinely FREE-plan, non-admin user (register auto-creates a free sub)."""
    uid = _register(client, username, email)
    return uid, _login(client, username)


def _plan(client, headers):
    return client.get("/api/subscription/", headers=headers).json()["plan"]


# ─── Attack class A: become ADMIN ───────────────────────────────────────────

def test_patch_me_ignores_privilege_fields(client):
    """Mass-assignment: stuff is_admin/is_partner/plan into PATCH /auth/me.
    Only the whitelisted base_currency must apply; everything else ignored."""
    uid, h = _free_user(client)
    r = client.patch("/api/auth/me", json={
        "is_admin": True, "is_partner": True, "is_verified": True,
        "plan": "pro", "commission_percent": 100, "base_currency": "EUR",
    }, headers=h)
    assert r.status_code == 200, r.text

    me = client.get("/api/auth/me", headers=h).json()
    assert me["is_admin"] is False, "ESCALATION: became admin via PATCH /auth/me"
    assert me["is_partner"] is False, "ESCALATION: became partner via PATCH /auth/me"
    assert me["base_currency"] == "EUR", "endpoint should have run (whitelisted field applied)"
    assert _plan(client, h) == "free", "ESCALATION: got pro via PATCH /auth/me"


def test_admin_endpoints_forbidden_for_regular_user(client):
    """Admin routes must enforce is_admin server-side, not just hide in the UI."""
    uid, h = _free_user(client)
    assert client.get("/api/admin/stats", headers=h).status_code == 403
    assert client.get("/api/admin/users", headers=h).status_code == 403
    assert client.get("/api/admin/storage", headers=h).status_code == 403

    # Try to flip my own is_admin through the admin update endpoint.
    r = client.patch(f"/api/admin/users/{uid}", json={"is_admin": True}, headers=h)
    assert r.status_code == 403, "ESCALATION: regular user reached admin user-update"
    assert client.get("/api/auth/me", headers=h).json()["is_admin"] is False


# ─── Attack class B: become PRO without paying ──────────────────────────────

def test_admin_subscription_grant_forbidden(client):
    """The only plan-write endpoint is admin-gated."""
    uid, h = _free_user(client)
    r = client.patch(f"/api/admin/subscriptions/{uid}",
                     json={"plan": "pro", "manual_override": True}, headers=h)
    assert r.status_code == 403, "ESCALATION: granted self pro via admin endpoint"
    assert _plan(client, h) == "free"


def test_crypto_self_confirm_forbidden(client):
    """A user may SUBMIT a crypto TX hash, but only an admin can CONFIRM it.
    Self-confirming would mean free pro."""
    uid, h = _free_user(client)
    sub = client.post("/api/crypto/submit",
                      json={"tx_hash": "a" * 64, "period": "12mo"}, headers=h)
    assert sub.status_code == 200, sub.text
    payment_id = sub.json()["id"]

    r = client.post(f"/api/crypto/admin/{payment_id}/confirm", headers=h)
    assert r.status_code == 403, "ESCALATION: user self-confirmed a crypto payment"
    assert _plan(client, h) == "free"


def test_forged_stripe_webhook_cannot_grant_pro(client):
    """A hand-crafted checkout.session.completed with a bogus signature must be
    rejected (signature verification), never granting pro."""
    uid, h = _free_user(client)
    fake_event = {
        "id": "evt_fake", "type": "checkout.session.completed",
        "data": {"object": {
            "customer": "cus_fake", "subscription": "sub_fake",
            "metadata": {"user_id": str(uid), "plan": "pro"},
        }},
    }
    r = client.post("/api/billing/webhook", json=fake_event,
                    headers={"stripe-signature": "t=1,v1=deadbeefdeadbeef"})
    # 400 = signature rejected; 500 = no webhook secret configured in this env.
    # Either way it is NOT accepted and no entitlement is written.
    assert r.status_code != 200, "ESCALATION: forged webhook accepted"
    assert _plan(client, h) == "free", "ESCALATION: forged webhook granted pro"


def test_pro_features_blocked_for_free_user(client):
    """Deleting PlanGate from the bundle changes nothing — the backend gates
    every premium feature itself."""
    uid, h = _free_user(client)
    # Simulator (pro-only)
    assert client.get("/api/simulator/instruments", headers=h).status_code == 403
    # AI mentor (pro-only) — valid body so we hit the pro check, not a 422
    assert client.post("/api/ai-mentor/ask",
                       json={"question": "How is my trading?"}, headers=h).status_code == 403
    # Backtest account creation (pro-only)
    assert client.post("/api/accounts/",
                       json={"name": "BT", "is_backtest": True}, headers=h).status_code == 403


def test_free_plan_account_limit_enforced(client):
    """Free tier = 1 account, enforced server-side."""
    uid, h = _free_user(client)
    r1 = client.post("/api/accounts/", json={"name": "A1", "initial_balance": 1000}, headers=h)
    assert r1.status_code == 201, r1.text
    r2 = client.post("/api/accounts/", json={"name": "A2", "initial_balance": 1000}, headers=h)
    assert r2.status_code == 403, "ESCALATION: bypassed free-plan account limit"


# ─── Attack class C: cross-user tampering / owner reassignment ──────────────

def test_account_update_cannot_reassign_owner_or_touch_other_user():
    """(1) Mass-assigning user_id on PATCH /accounts must not move ownership.
    (2) Another user must not read or edit an account that isn't theirs.

    Each identity gets its OWN TestClient: get_current_user prefers the session
    cookie over the bearer header, so two logins sharing one client would make
    the second login's cookie win for every request. Separate clients keep the
    two identities genuinely distinct."""
    alice = TestClient(app); alice.cookies.clear()
    bob = TestClient(app); bob.cookies.clear()

    a_uid, a_h = _free_user(alice, "alice", "alice@test.com")
    b_uid, b_h = _free_user(bob, "bob", "bob@test.com")

    acct = alice.post("/api/accounts/",
                      json={"name": "Alice acct", "initial_balance": 1000}, headers=a_h)
    assert acct.status_code == 201, acct.text
    acct_id = acct.json()["id"]

    # Alice tries to hand the account to Bob via mass-assignment.
    r = alice.patch(f"/api/accounts/{acct_id}",
                    json={"user_id": b_uid, "name": "renamed"}, headers=a_h)
    assert r.status_code == 200  # name applies; user_id is not a schema field -> dropped
    # Bob still cannot see it (ownership unchanged).
    assert bob.get(f"/api/accounts/{acct_id}", headers=b_h).status_code == 404, \
        "ESCALATION: account ownership reassigned via mass-assignment"
    # Bob cannot edit Alice's account (IDOR).
    assert bob.patch(f"/api/accounts/{acct_id}",
                     json={"name": "hacked"}, headers=b_h).status_code == 404, \
        "ESCALATION: cross-user account edit (IDOR)"
    # And Alice still owns it.
    assert alice.get(f"/api/accounts/{acct_id}", headers=a_h).status_code == 200


# ─── Attack class D: token forgery ──────────────────────────────────────────

def test_forged_token_wrong_secret_rejected(client):
    """Even with a real admin's exact username, a token signed with the wrong
    secret must be rejected — the whole model rests on SECRET_KEY secrecy."""
    _register(client, "realadmin", "ra@test.com")
    forged = jwt.encode({"sub": "realadmin"}, "attacker-guessed-wrong-secret", algorithm="HS256")
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401, "ESCALATION: forged (wrong-secret) token accepted"


def test_alg_none_token_rejected(client):
    """An unsigned alg:none token must be rejected (algorithms pinned to HS256)."""
    _register(client, "realadmin2", "ra2@test.com")
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps({"sub": "realadmin2"}).encode()).rstrip(b"=").decode()
    forged = f"{header}.{payload}."
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401, "ESCALATION: alg:none token accepted"
