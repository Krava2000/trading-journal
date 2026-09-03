"""REQUIRE_EMAIL_VERIFICATION: a password account signs in only after the
address is confirmed; unverified empty accounts are purged after the TTL.

conftest switches the rule OFF for the rest of the suite; every test here
turns it back on explicitly.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from backend import unverified_cleanup
from backend.auth import create_access_token
from backend.config import settings
from backend.models import User, Account, DailyNote, Subscription, CryptoPayment, PartnerCommission
from backend.tests.conftest import TestSession
from backend.tests.test_auth import _patch_thread_isolated  # runs the mail thread synchronously


@pytest.fixture(autouse=True)
def _require_verification(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", True)


def _set_user(username: str, **fields) -> None:
    db = TestSession()
    try:
        u = db.query(User).filter(User.username == username).first()
        for k, v in fields.items():
            setattr(u, k, v)
        db.commit()
    finally:
        db.close()


def _verify_token(username: str) -> str:
    return create_access_token({"sub": username, "type": "verify"}, timedelta(hours=24))


# ─── login gate ──────────────────────────────────────────────────────────────

def test_unverified_user_cannot_log_in(client, registered_user):
    r = client.post("/api/auth/login", json=registered_user)
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "email_not_verified"
    assert not client.cookies.get("access_token")


def test_wrong_password_still_401_for_unverified_user(client, registered_user):
    """The verification gate sits AFTER the password check so it can't be used
    as a password oracle for unverified accounts."""
    r = client.post("/api/auth/login", json={**registered_user, "password": "wrong-pass"})
    assert r.status_code == 401


def test_verified_user_logs_in(client, registered_user):
    assert client.get(f"/api/auth/verify-email?token={_verify_token('trader')}").status_code == 200
    r = client.post("/api/auth/login", json=registered_user)
    assert r.status_code == 200, r.text
    assert client.cookies.get("access_token")


def test_existing_unverified_session_is_rejected(client, registered_user):
    """A session minted before the rule (or with the flag off) dies once the
    rule is on — verify, then the same account works again after login."""
    with patch.object(settings, "REQUIRE_EMAIL_VERIFICATION", False):
        assert client.post("/api/auth/login", json=registered_user).status_code == 200
    token = client.cookies.get("access_token")
    headers = {"Authorization": f"Bearer {token}"}
    r = client.get("/api/auth/me", headers=headers)
    assert r.status_code == 401
    assert r.json()["detail"] == "email_not_verified"


def test_admin_and_demo_are_exempt(client, registered_user):
    _set_user("trader", is_admin=True)
    assert client.post("/api/auth/login", json=registered_user).status_code == 200
    client.cookies.clear()
    r = client.post("/api/auth/demo")
    assert r.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_google_signin_is_unaffected(client, registered_user, monkeypatch):
    """Google-created / Google-verified accounts are verified by construction."""
    from backend.routers import auth as auth_router
    monkeypatch.setattr(auth_router.settings, "GOOGLE_CLIENT_ID", "fake-google-client")
    idinfo = {"email": "trader@test.com", "name": "T", "email_verified": True}
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=idinfo), \
         _patch_thread_isolated():
        r = client.post("/api/auth/google", json={"credential": "fake-id-token"})
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/me").status_code == 200


# ─── public resend ────────────────────────────────────────────────────────────

def test_resend_by_email_sends_for_unverified(client, registered_user):
    with patch("backend.routers.auth.send_verification_email") as send, _patch_thread_isolated():
        from backend.routers.auth import email_limiter
        email_limiter._last_sent.clear()  # registration already used the cooldown
        r = client.post("/api/auth/resend-verification", json={"email": "trader@test.com"})
        assert r.status_code == 200
        assert "access_token" not in r.text
    send.assert_called_once()
    assert send.call_args[0][0] == "trader@test.com"


def test_resend_by_username_and_unknown_are_indistinguishable(client, registered_user):
    from backend.routers.auth import email_limiter
    email_limiter._last_sent.clear()
    with patch("backend.routers.auth.send_verification_email") as send, _patch_thread_isolated():
        known = client.post("/api/auth/resend-verification", json={"username": "trader"})
        unknown = client.post("/api/auth/resend-verification", json={"username": "nobody-here"})
        by_email_unknown = client.post("/api/auth/resend-verification", json={"email": "ghost@test.com"})
    assert known.status_code == unknown.status_code == by_email_unknown.status_code == 200
    assert known.json() == unknown.json() == by_email_unknown.json()
    send.assert_called_once()  # only the real, unverified account got mail


def test_resend_skips_verified_accounts(client, registered_user):
    _set_user("trader", is_verified=True)
    from backend.routers.auth import email_limiter
    email_limiter._last_sent.clear()
    with patch("backend.routers.auth.send_verification_email") as send, _patch_thread_isolated():
        assert client.post("/api/auth/resend-verification", json={"email": "trader@test.com"}).status_code == 200
    send.assert_not_called()


def test_resend_is_rate_limited_per_ip(client, registered_user):
    from backend.rate_limit import resend_verification_limiter
    orig = resend_verification_limiter.max_attempts
    resend_verification_limiter.max_attempts = 2
    resend_verification_limiter._attempts.clear()
    try:
        ip = {"X-Forwarded-For": "198.51.100.77"}
        assert client.post("/api/auth/resend-verification", json={"email": "a@b.c"}, headers=ip).status_code == 200
        assert client.post("/api/auth/resend-verification", json={"email": "a@b.c"}, headers=ip).status_code == 200
        assert client.post("/api/auth/resend-verification", json={"email": "a@b.c"}, headers=ip).status_code == 429
    finally:
        resend_verification_limiter.max_attempts = orig
        resend_verification_limiter._attempts.clear()


# ─── cleanup daemon ───────────────────────────────────────────────────────────

def _make_user(db, username: str, *, days_old: int, verified: bool = False, admin: bool = False) -> User:
    u = User(
        username=username, email=f"{username}@test.com", hashed_password="x",
        is_verified=verified, is_admin=admin,
        created_at=datetime.now(timezone.utc) - timedelta(days=days_old),
    )
    db.add(u)
    db.flush()
    return u


def test_cleanup_purges_only_stale_empty_unverified_accounts():
    db = TestSession()
    try:
        stale_empty = _make_user(db, "stale_empty", days_old=45)
        fresh_empty = _make_user(db, "fresh_empty", days_old=3)
        stale_verified = _make_user(db, "stale_verified", days_old=45, verified=True)
        stale_admin = _make_user(db, "stale_admin", days_old=45, admin=True)
        stale_with_account = _make_user(db, "stale_acct", days_old=45)
        db.add(Account(user_id=stale_with_account.id, name="A", initial_balance=1.0))
        stale_with_note = _make_user(db, "stale_note", days_old=45)
        db.add(DailyNote(user_id=stale_with_note.id, date="2026-01-01", content="hi"))
        demo = _make_user(db, "demo", days_old=400)
        # Billing trail of any kind => never swept, even when otherwise empty.
        stale_stripe = _make_user(db, "stale_stripe", days_old=45)
        stale_stripe.stripe_customer_id = "cus_test_123"
        stale_pro = _make_user(db, "stale_pro", days_old=45)
        db.add(Subscription(user_id=stale_pro.id, plan="pro", status="active"))
        stale_paid_free = _make_user(db, "stale_paid_free", days_old=45)
        db.add(Subscription(user_id=stale_paid_free.id, plan="free", payment_source="stripe"))
        stale_crypto = _make_user(db, "stale_crypto", days_old=45)
        db.add(CryptoPayment(user_id=stale_crypto.id, amount=129.0, tx_hash="0xabc", status="pending"))
        stale_partner = _make_user(db, "stale_partner", days_old=45)
        stale_partner.is_partner = True
        stale_referred = _make_user(db, "stale_referred", days_old=45)
        db.add(PartnerCommission(
            partner_user_id=stale_verified.id, referral_user_id=stale_referred.id,
            stripe_charge_id="ch_test_1", amount_paid=100.0, commission_amount=10.0,
            commission_percent_snapshot=10.0, status="pending", approve_at=datetime.now(timezone.utc),
        ))
        # The auto-created free plan is NOT a billing trail: still purged.
        stale_free_plan = _make_user(db, "stale_free_plan", days_old=45)
        db.add(Subscription(user_id=stale_free_plan.id, plan="free", status="active"))
        db.commit()

        removed = unverified_cleanup.purge_stale_unverified(db, ttl_days=30)
        assert removed == 2

        left = {u.username for u in db.query(User).all()}
        assert "stale_empty" not in left
        assert "stale_free_plan" not in left
        for keep in ("fresh_empty", "stale_verified", "stale_admin", "stale_acct", "stale_note", "demo",
                     "stale_stripe", "stale_pro", "stale_paid_free", "stale_crypto", "stale_partner", "stale_referred"):
            assert keep in left, keep
    finally:
        db.close()


def test_cleanup_thread_is_noop_when_rule_off(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", False)
    assert unverified_cleanup.start_cleanup_thread() is None
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", True)
    monkeypatch.setattr(settings, "UNVERIFIED_ACCOUNT_TTL_DAYS", 0)
    assert unverified_cleanup.start_cleanup_thread() is None
