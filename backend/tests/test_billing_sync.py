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


def _sync_list_side_effect(active_data, latest_status=None, price_id="price_unknown"):
    """side_effect for stripe.Subscription.list: returns ``active_data`` for the
    status="active" query and a single latest sub (of ``latest_status``) for the
    unfiltered query the /sync else-branch makes."""
    def _list(**kwargs):
        m = MagicMock()
        if kwargs.get("status") == "active":
            m.data = active_data
        elif latest_status is None:
            m.data = []
        else:
            latest = MagicMock()
            latest.to_dict.return_value = {
                "status": latest_status,
                "items": {"data": [{"price": {"id": price_id}}]},
            }
            m.data = [latest]
        return m
    return _list


def test_sync_unpaid_subscription_downgrades_to_free(client, auth_headers):
    """unpaid is terminal (Stripe exhausted retries) — /sync must drop plan to
    free, not leave it pro the way past_due (grace period) does."""
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        manual_override=False, stripe_customer_id="cus_sync_unpaid",
    )
    client.cookies.clear()
    with patch(
        "backend.routers.stripe_billing.stripe.Subscription.list",
        side_effect=_sync_list_side_effect(active_data=[], latest_status="unpaid"),
    ):
        resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == {"plan": "free", "status": "cancelled"}


def test_sync_past_due_subscription_keeps_pro(client, auth_headers):
    """Regression: past_due is the dunning grace period — /sync keeps pro access
    while Stripe retries the charge."""
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        manual_override=False, stripe_customer_id="cus_sync_pastdue",
    )
    client.cookies.clear()
    with patch(
        "backend.routers.stripe_billing.stripe.Subscription.list",
        side_effect=_sync_list_side_effect(active_data=[], latest_status="past_due"),
    ):
        resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == {"plan": "pro", "status": "past_due"}


def test_sync_terminal_sub_with_empty_items_does_not_crash(client, auth_headers):
    """Regression: the /sync else-branch must not index into items.data[0] — a
    terminal sub whose items list is empty/absent must downgrade cleanly, not
    500. (The old else-branch only read .get('status').)"""
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        manual_override=False, stripe_customer_id="cus_sync_noitems",
    )
    client.cookies.clear()

    def _list(**kwargs):
        m = MagicMock()
        if kwargs.get("status") == "active":
            m.data = []
        else:
            latest = MagicMock()
            latest.to_dict.return_value = {"status": "incomplete_expired", "items": {"data": []}}
            m.data = [latest]
        return m

    with patch("backend.routers.stripe_billing.stripe.Subscription.list", side_effect=_list):
        resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == {"plan": "free", "status": "cancelled"}


def _sub_status(username="trader"):
    from backend.models import User, Subscription
    db = TestSession()
    user = db.query(User).filter(User.username == username).first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    status = sub.status
    db.close()
    return status


def _sub_plan_status(username="trader"):
    from backend.models import User, Subscription
    db = TestSession()
    user = db.query(User).filter(User.username == username).first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    plan, status = sub.plan, sub.status
    db.close()
    return plan, status


def _updated_event(customer, status):
    """A minimal customer.subscription.updated payload. The price id is unknown
    to PRICE_TO_PLAN, so it resolves to the default "pro" — i.e. the price still
    says pro, and only the status should be able to downgrade it."""
    return {
        "customer": customer,
        "status": status,
        "items": {"data": [{"price": {"id": "price_unknown"}}]},
    }


# ── _handle_subscription_updated must drive plan from status ──────────────────
# A cancelled/unpaid Stripe subscription must NOT keep plan="pro": access gating
# reads plan only, so leaving it "pro" grants paid access to a non-paying user.

def test_subscription_updated_canceled_downgrades_to_free(registered_user):
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_canceled",
    )
    db = TestSession()
    _handle_subscription_updated(_updated_event("cus_upd_canceled", "canceled"), db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


def test_subscription_updated_unpaid_downgrades_to_free(registered_user):
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_unpaid",
    )
    db = TestSession()
    _handle_subscription_updated(_updated_event("cus_upd_unpaid", "unpaid"), db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


def test_subscription_updated_incomplete_expired_downgrades_to_free(registered_user):
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_incexp",
    )
    db = TestSession()
    _handle_subscription_updated(_updated_event("cus_upd_incexp", "incomplete_expired"), db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


def test_subscription_updated_active_keeps_pro(registered_user):
    """Regression: a genuinely active subscription must still grant pro."""
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_active",
    )
    db = TestSession()
    _handle_subscription_updated(_updated_event("cus_upd_active", "active"), db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")


def test_subscription_updated_past_due_keeps_pro(registered_user):
    """past_due is the dunning grace period — access is retained while Stripe
    retries the charge, so the plan stays pro (status reflects past_due)."""
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_pastdue",
    )
    db = TestSession()
    _handle_subscription_updated(_updated_event("cus_upd_pastdue", "past_due"), db)
    db.close()
    assert _sub_plan_status() == ("pro", "past_due")


def test_subscription_updated_skips_crypto_plan(registered_user):
    """Regression: externally-managed (crypto) plans are immune to Stripe webhooks
    even when the event carries a cancelled status."""
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="crypto",
        stripe_customer_id="cus_upd_crypto",
    )
    db = TestSession()
    _handle_subscription_updated(_updated_event("cus_upd_crypto", "canceled"), db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")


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


# ── checkout.session.completed must not clobber crypto/admin grants ───────────

def _checkout_session(customer, sub_id="sub_chk"):
    return {"customer": customer, "subscription": sub_id}


def _fake_stripe_sub(price_id="price_unknown"):
    m = MagicMock()
    m.to_dict.return_value = {
        "items": {"data": [{"price": {"id": price_id}}]},
        "status": "active",
    }
    return m


def _sub_payment_source(username="trader"):
    from backend.models import User, Subscription
    db = TestSession()
    user = db.query(User).filter(User.username == username).first()
    ps = db.query(Subscription).filter(Subscription.user_id == user.id).first().payment_source
    db.close()
    return ps


def test_checkout_completed_skips_crypto_plan(registered_user):
    """A stale / out-of-order Stripe checkout must not overwrite a crypto grant
    (the crypto/admin source is the single source of truth, like the siblings)."""
    from backend.routers import stripe_billing
    _configure_trader_sub(
        plan="pro", status="active", payment_source="crypto",
        stripe_customer_id="cus_chk_crypto",
    )
    db = TestSession()
    with patch.object(stripe_billing.stripe.Subscription, "retrieve", return_value=_fake_stripe_sub()):
        stripe_billing._handle_checkout_completed(_checkout_session("cus_chk_crypto"), db)
    db.close()
    assert _sub_payment_source() == "crypto"
    assert _sub_plan_status() == ("pro", "active")


def test_checkout_completed_skips_admin_plan(registered_user):
    from backend.routers import stripe_billing
    _configure_trader_sub(
        plan="pro", status="active", payment_source="admin",
        stripe_customer_id="cus_chk_admin",
    )
    db = TestSession()
    with patch.object(stripe_billing.stripe.Subscription, "retrieve", return_value=_fake_stripe_sub()):
        stripe_billing._handle_checkout_completed(_checkout_session("cus_chk_admin"), db)
    db.close()
    assert _sub_payment_source() == "admin"


def test_checkout_completed_activates_normal_user(registered_user):
    """The guard is surgical: a normal (non-crypto/admin) checkout still activates pro."""
    from backend.routers import stripe_billing
    _configure_trader_sub(
        plan="free", status="cancelled", payment_source="stripe",
        stripe_customer_id="cus_chk_normal",
    )
    db = TestSession()
    with patch.object(stripe_billing.stripe.Subscription, "retrieve", return_value=_fake_stripe_sub()):
        stripe_billing._handle_checkout_completed(_checkout_session("cus_chk_normal"), db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")
    assert _sub_payment_source() == "stripe"
