"""Security fixes from the 2026-06-10 audit:

- #6: email-verify / password-reset JWTs carry a ``type`` claim and must NOT
  authenticate as full session tokens (REST or WebSocket).
- #7: the WebSocket auth path must honor password-change session invalidation,
  same as the REST path already does.
- #4: the Stripe checkout webhook must activate the right user via
  ``session.metadata.user_id`` when the customer_id isn't on any user row yet
  (duplicate-customer race), and reconcile the customer id onto the user.
"""
import sys
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from jose import jwt as _jose

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()

from backend.auth import create_access_token, decode_session_payload, get_user_from_token
from backend.config import settings
from backend.tests.conftest import TestSession


def _token_past_halflife(claims, lifetime_s=86400, age_s=46800):
    """Craft a token whose iat is far enough in the past that the sliding-session
    middleware considers it past half-life and eligible for refresh."""
    now = int(time.time())
    payload = {**claims, "iat": now - age_s, "exp": now - age_s + lifetime_s}
    return _jose.encode(payload, settings.SECRET_KEY, algorithm="HS256")


# ── #6: single source of truth for "is this a usable session token?" ──────────

def test_decode_session_payload_rejects_typed_tokens():
    """The shared gate rejects verify/reset tokens and accepts session tokens."""
    assert decode_session_payload(create_access_token({"sub": "x", "type": "verify"})) is None
    assert decode_session_payload(create_access_token({"sub": "x", "type": "reset"})) is None
    assert decode_session_payload("garbage.not.a.jwt") is None
    assert decode_session_payload(None) is None
    payload = decode_session_payload(create_access_token({"sub": "x"}))
    assert payload is not None and payload["sub"] == "x"


# ── #6: type-claim tokens rejected as session tokens ──────────────────────────

def test_verify_token_rejected_by_rest(client, registered_user):
    """A 24h email-verification token must not authenticate /api/auth/me."""
    token = create_access_token({"sub": "trader", "type": "verify"}, timedelta(hours=24))
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_reset_token_rejected_by_rest(client, registered_user):
    """A password-reset token must not authenticate /api/auth/me."""
    token = create_access_token({"sub": "trader", "type": "reset"}, timedelta(hours=1))
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_session_token_still_accepted_by_rest(client, auth_headers):
    """Regression guard: a normal session token (no type claim) still works."""
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200


def test_verify_token_rejected_by_ws_helper(registered_user, monkeypatch):
    """get_user_from_token (WebSocket path) must reject type-claim tokens."""
    monkeypatch.setattr("backend.database.SessionLocal", TestSession)
    token = create_access_token({"sub": "trader", "type": "verify"}, timedelta(hours=24))
    assert get_user_from_token(token) is None


# ── #7: WebSocket auth honors password-change invalidation ────────────────────

def test_ws_helper_rejects_token_issued_before_password_change(registered_user, monkeypatch):
    monkeypatch.setattr("backend.database.SessionLocal", TestSession)
    token = create_access_token({"sub": "trader"})  # iat = now
    db = TestSession()
    from backend.models import User
    user = db.query(User).filter(User.username == "trader").first()
    # Password changed AFTER the token was issued → token must be rejected.
    user.password_changed_at = datetime.now(timezone.utc) + timedelta(minutes=1)
    db.commit()
    db.close()
    assert get_user_from_token(token) is None


def test_ws_helper_accepts_valid_token(registered_user, monkeypatch):
    """Regression guard: a normal token with no password change authenticates."""
    monkeypatch.setattr("backend.database.SessionLocal", TestSession)
    token = create_access_token({"sub": "trader"})
    user = get_user_from_token(token)
    assert user is not None and user.username == "trader"


# ── #6: sliding-session middleware must not re-mint type-claim tokens ──────────

def test_sliding_middleware_does_not_refresh_verify_token(client, registered_user, monkeypatch):
    """A type=verify token in the cookie, past half-life, must NOT be re-minted
    into a clean session token by the sliding-session middleware."""
    monkeypatch.setattr("backend.database.SessionLocal", TestSession)
    client.cookies.set("access_token", _token_past_halflife({"sub": "trader", "type": "verify"}))
    resp = client.get("/health")
    assert "access_token=" not in resp.headers.get("set-cookie", "")


def test_sliding_middleware_refreshes_session_token(client, registered_user, monkeypatch):
    """Regression guard: a normal session token past half-life IS refreshed."""
    monkeypatch.setattr("backend.database.SessionLocal", TestSession)
    client.cookies.set("access_token", _token_past_halflife({"sub": "trader"}, lifetime_s=3600, age_s=2400))
    resp = client.get("/health")
    assert "access_token=" in resp.headers.get("set-cookie", "")


# ── #6: cTrader OAuth callback must reject type-claim cookie tokens ───────────

def test_ctrader_callback_rejects_verify_token_cookie(client, registered_user, monkeypatch):
    """A leaked verify token in the cookie must NOT authenticate the cTrader
    OAuth callback (4th token-consuming entrypoint, same #6 hole)."""
    # _require_enabled() needs all three set, else it 503s before the auth step
    # (CI has no .env, so client_id/secret are empty there — make the test hermetic).
    monkeypatch.setattr(settings, "CTRADER_ENABLED", True)
    monkeypatch.setattr(settings, "CTRADER_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(settings, "CTRADER_CLIENT_SECRET", "test-client-secret")
    token = create_access_token({"sub": "trader", "type": "verify"}, timedelta(hours=24))
    client.cookies.set("access_token", token)
    resp = client.get("/api/accounts/ctrader/callback?code=abc")
    # Auth must fail → "No active session" page, never reaching token exchange.
    assert "No active session" in resp.text


# ── #4: Stripe checkout webhook falls back to metadata.user_id ────────────────

def _fake_subscription(price_id="price_test", status="active"):
    sub = MagicMock()
    sub.to_dict.return_value = {
        "items": {"data": [{
            "price": {"id": price_id},
            "current_period_start": 1700000000,
            "current_period_end": 1702592000,
        }]},
        "status": status,
    }
    return sub


def test_checkout_completed_falls_back_to_metadata_user_id(registered_user):
    """Webhook activates the right user via metadata.user_id when the customer
    id matches no user row, and reconciles the id onto the user."""
    from backend.models import User, Subscription
    from backend.routers.stripe_billing import _handle_checkout_completed

    db = TestSession()
    user = db.query(User).filter(User.username == "trader").first()
    user.stripe_customer_id = None  # no user matches the webhook's customer
    db.commit()
    uid = user.id
    db.close()

    session = {"customer": "cus_orphan", "subscription": "sub_123",
               "metadata": {"user_id": str(uid)}}
    db2 = TestSession()
    with patch("backend.routers.stripe_billing.stripe.Subscription.retrieve",
               return_value=_fake_subscription()):
        _handle_checkout_completed(session, db2)
    db2.close()

    db3 = TestSession()
    sub = db3.query(Subscription).filter(Subscription.user_id == uid).first()
    refreshed = db3.query(User).filter(User.id == uid).first()
    db3.close()
    assert sub is not None and sub.plan == "pro" and sub.status == "active"
    assert refreshed.stripe_customer_id == "cus_orphan"  # reconciled


def test_checkout_reconciliation_persists_without_subscription(registered_user):
    """Reconciled customer id must be committed even when the session carries no
    subscription — otherwise the next webhook misses the user again forever."""
    from backend.models import User
    from backend.routers.stripe_billing import _handle_checkout_completed

    db = TestSession()
    user = db.query(User).filter(User.username == "trader").first()
    user.stripe_customer_id = None
    db.commit()
    uid = user.id
    db.close()

    session = {"customer": "cus_nosub", "subscription": None,
               "metadata": {"user_id": str(uid)}}
    db2 = TestSession()
    _handle_checkout_completed(session, db2)
    db2.close()

    db3 = TestSession()
    refreshed = db3.query(User).filter(User.id == uid).first()
    db3.close()
    assert refreshed.stripe_customer_id == "cus_nosub"  # persisted across sessions


def test_checkout_completed_unknown_user_is_noop(registered_user):
    """Regression guard: a webhook with neither a known customer nor a valid
    metadata user_id does nothing (no crash, no stray subscription)."""
    from backend.models import Subscription
    from backend.routers.stripe_billing import _handle_checkout_completed

    session = {"customer": "cus_nobody", "subscription": "sub_x",
               "metadata": {"user_id": "999999"}}
    db = TestSession()
    before = db.query(Subscription).count()
    with patch("backend.routers.stripe_billing.stripe.Subscription.retrieve",
               return_value=_fake_subscription()):
        _handle_checkout_completed(session, db)
    after = db.query(Subscription).count()
    db.close()
    assert before == after
