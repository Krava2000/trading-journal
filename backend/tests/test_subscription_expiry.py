"""Tests for the hourly subscription expiry daemon."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from backend.models import Subscription, User
from backend.tests.conftest import TestSession


@pytest.fixture
def patch_session():
    """Point the expiry module at the test SQLite session."""
    with patch("backend.subscription_expiry.SessionLocal", TestSession):
        yield


def _mk_user(db, username: str) -> User:
    user = User(email=f"{username}@t.com", username=username, hashed_password="x")
    db.add(user)
    db.flush()
    return user


def _mk_sub(db, user_id: int, plan: str, period_end, *, status="active", payment_source="stripe") -> Subscription:
    sub = Subscription(
        user_id=user_id,
        plan=plan,
        status=status,
        current_period_end=period_end,
        payment_source=payment_source,
    )
    db.add(sub)
    db.flush()
    return sub


def test_expires_past_pro_subscription(patch_session):
    from backend.subscription_expiry import expire_stale_subscriptions

    db = TestSession()
    user = _mk_user(db, "expired_pro")
    sub_id = _mk_sub(db, user.id, "pro", datetime.now(timezone.utc) - timedelta(hours=1)).id
    db.commit()
    db.close()

    count = expire_stale_subscriptions()
    assert count == 1

    db = TestSession()
    sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
    assert sub.plan == "free"
    assert sub.status == "expired"
    # payment_source must be preserved on expiry — wiping it to None drops the
    # crypto/admin Stripe-immunity guard and lets a stale Stripe webhook
    # reactivate (double-bill) the user. Only plan/status change.
    assert sub.payment_source == "stripe"
    db.close()


def test_expiry_preserves_crypto_payment_source(patch_session):
    """A crypto-funded sub that expires must keep payment_source="crypto" so the
    Stripe webhook immunity guard (_externally_managed) still holds."""
    from backend.subscription_expiry import expire_stale_subscriptions

    db = TestSession()
    user = _mk_user(db, "expired_crypto")
    sub_id = _mk_sub(
        db, user.id, "pro",
        datetime.now(timezone.utc) - timedelta(hours=1),
        payment_source="crypto",
    ).id
    db.commit()
    db.close()

    assert expire_stale_subscriptions() == 1

    db = TestSession()
    sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
    assert sub.plan == "free"
    assert sub.status == "expired"
    assert sub.payment_source == "crypto"
    db.close()


def test_leaves_free_plan_alone(patch_session):
    from backend.subscription_expiry import expire_stale_subscriptions

    db = TestSession()
    user = _mk_user(db, "free_user")
    sub_id = _mk_sub(
        db, user.id, "free",
        datetime.now(timezone.utc) - timedelta(days=10),
        status="active", payment_source=None,
    ).id
    db.commit()
    db.close()

    count = expire_stale_subscriptions()
    assert count == 0

    db = TestSession()
    sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
    assert sub.plan == "free"
    assert sub.status == "active"
    db.close()


def test_leaves_null_period_end_alone(patch_session):
    """Lifetime/admin-granted subs without a period_end must never expire."""
    from backend.subscription_expiry import expire_stale_subscriptions

    db = TestSession()
    user = _mk_user(db, "lifetime_pro")
    sub_id = _mk_sub(db, user.id, "pro", None, payment_source="admin").id
    db.commit()
    db.close()

    count = expire_stale_subscriptions()
    assert count == 0

    db = TestSession()
    sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
    assert sub.plan == "pro"
    assert sub.payment_source == "admin"
    db.close()


def test_leaves_future_period_end_alone(patch_session):
    from backend.subscription_expiry import expire_stale_subscriptions

    db = TestSession()
    user = _mk_user(db, "active_pro")
    sub_id = _mk_sub(db, user.id, "pro", datetime.now(timezone.utc) + timedelta(days=7)).id
    db.commit()
    db.close()

    count = expire_stale_subscriptions()
    assert count == 0

    db = TestSession()
    sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
    assert sub.plan == "pro"
    assert sub.status == "active"
    db.close()


def test_empty_db_does_not_crash(patch_session):
    from backend.subscription_expiry import expire_stale_subscriptions

    assert expire_stale_subscriptions() == 0


def test_expires_many_at_once(patch_session):
    """Batch sweep: one UPDATE handles all matching rows in a single call."""
    from backend.subscription_expiry import expire_stale_subscriptions

    db = TestSession()
    past = datetime.now(timezone.utc) - timedelta(days=1)
    future = datetime.now(timezone.utc) + timedelta(days=1)
    for i in range(5):
        u = _mk_user(db, f"stale{i}")
        _mk_sub(db, u.id, "pro", past)
    u_active = _mk_user(db, "still_active")
    _mk_sub(db, u_active.id, "pro", future)
    active_user_id = u_active.id
    db.commit()
    db.close()

    assert expire_stale_subscriptions() == 5

    db = TestSession()
    active = db.query(Subscription).filter(Subscription.user_id == active_user_id).first()
    assert active.plan == "pro"
    assert active.status == "active"
    db.close()
