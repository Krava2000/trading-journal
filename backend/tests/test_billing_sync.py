"""POST /billing/sync must not clobber subscriptions granted outside Stripe.

Regression for the bug where a crypto- or admin-granted Pro user who still had a
stripe_customer_id (e.g. from an abandoned checkout) got silently downgraded to
free the moment the billing page auto-called /billing/sync.
"""
import sys
from unittest.mock import MagicMock, patch

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()

from backend.tests.conftest import TestSession


def _configure_trader_sub(**fields):
    """Set fields on trader's User (stripe_customer_id) / Subscription."""
    from backend.models import User, Subscription
    db = TestSession()
    user = db.query(User).filter(User.username == "trader").first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not sub:
        sub = Subscription(user_id=user.id)
        db.add(sub)
    for key, val in fields.items():
        if key == "stripe_customer_id":
            user.stripe_customer_id = val
        else:
            setattr(sub, key, val)
    db.commit()
    db.close()


def test_sync_does_not_downgrade_crypto_plan(client, auth_headers):
    _configure_trader_sub(
        plan="pro", status="active", payment_source="crypto",
        manual_override=False, stripe_customer_id="cus_crypto",
    )
    client.cookies.clear()
    resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["plan"] == "pro"


def test_sync_does_not_downgrade_admin_plan(client, auth_headers):
    _configure_trader_sub(
        plan="pro", status="active", payment_source="admin",
        manual_override=False, stripe_customer_id="cus_admin",
    )
    client.cookies.clear()
    resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["plan"] == "pro"


def test_sync_still_downgrades_stale_stripe_plan(client, auth_headers):
    """The guard is surgical: a genuine Stripe-sourced plan with no active Stripe
    subscription still downgrades to free."""
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        manual_override=False, stripe_customer_id="cus_stripe",
    )
    client.cookies.clear()
    empty = MagicMock()
    empty.data = []
    with patch("backend.routers.stripe_billing.stripe.Subscription.list", return_value=empty):
        resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["plan"] == "free"


def _sub_status(username="trader"):
    from backend.models import User, Subscription
    db = TestSession()
    user = db.query(User).filter(User.username == username).first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    status = sub.status
    db.close()
    return status


def test_payment_failed_skips_crypto_plan(registered_user):
    """invoice.payment_failed must NOT mark a crypto-granted plan past_due."""
    from backend.routers.stripe_billing import _handle_payment_failed
    _configure_trader_sub(
        plan="pro", status="active", payment_source="crypto",
        stripe_customer_id="cus_pf_crypto",
    )
    db = TestSession()
    _handle_payment_failed({"customer": "cus_pf_crypto"}, db)
    db.close()
    assert _sub_status() == "active"


def test_payment_failed_skips_admin_plan(registered_user):
    """invoice.payment_failed must NOT mark an admin-granted plan past_due."""
    from backend.routers.stripe_billing import _handle_payment_failed
    _configure_trader_sub(
        plan="pro", status="active", payment_source="admin",
        stripe_customer_id="cus_pf_admin",
    )
    db = TestSession()
    _handle_payment_failed({"customer": "cus_pf_admin"}, db)
    db.close()
    assert _sub_status() == "active"


def test_payment_failed_marks_stripe_plan_past_due(registered_user):
    """The guard is surgical: a genuine Stripe plan is still flagged past_due."""
    from backend.routers.stripe_billing import _handle_payment_failed
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_pf_stripe",
    )
    db = TestSession()
    _handle_payment_failed({"customer": "cus_pf_stripe"}, db)
    db.close()
    assert _sub_status() == "past_due"
