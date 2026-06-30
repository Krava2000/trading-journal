"""POST /billing/sync must not clobber subscriptions granted outside Stripe.

Regression for the bug where a crypto- or admin-granted Pro user who still had a
stripe_customer_id (e.g. from an abandoned checkout) got silently downgraded to
free the moment the billing page auto-called /billing/sync.
"""
import sys
from datetime import datetime, timezone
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


def _updated_event_with_period(customer, status, start_dt, end_dt):
    """customer.subscription.updated payload carrying an advanced billing period
    on the subscription item. Stripe rolls current_period_* to the new cycle at
    the billing boundary and only then attempts the renewal charge, so a failed
    renewal arrives as past_due already carrying the new (unpaid) period."""
    return {
        "customer": customer,
        "status": status,
        "items": {"data": [{
            "price": {"id": "price_unknown"},
            "current_period_start": int(start_dt.timestamp()),
            "current_period_end": int(end_dt.timestamp()),
        }]},
    }


def _invoice_paid_event(
    customer,
    *,
    billing_reason="subscription_cycle",
    start_dt=None,
    end_dt=None,
    amount_paid=1500,
    price_id="price_unknown",
    proration=False,
    with_line=True,
    charge="ch_test",
):
    """A minimal invoice.paid payload. When ``with_line`` the invoice carries the
    paid cycle window on lines.data[0].period (the period THIS payment covers).
    ``billing_reason=None`` omits the field (mirrors legacy/partner payloads)."""
    ev = {"customer": customer, "amount_paid": amount_paid, "charge": charge}
    if billing_reason is not None:
        ev["billing_reason"] = billing_reason
    if with_line:
        period = {}
        if start_dt is not None:
            period["start"] = int(start_dt.timestamp())
        if end_dt is not None:
            period["end"] = int(end_dt.timestamp())
        ev["lines"] = {"data": [{
            "price": {"id": price_id},
            "period": period,
            "proration": proration,
        }]}
    return ev


def _sub_period_end(username="trader"):
    from backend.models import User, Subscription
    db = TestSession()
    user = db.query(User).filter(User.username == username).first()
    end = db.query(Subscription).filter(Subscription.user_id == user.id).first().current_period_end
    db.close()
    return end


def _as_utc(dt):
    """SQLite returns DateTime(timezone=True) as naive UTC — re-attach tz so the
    comparison against a tz-aware expected value is apples-to-apples."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# The user paid through this date; a failed renewal tries to roll the period to
# ADVANCED_END a full cycle later.
PAID_THROUGH = datetime(2026, 6, 16, 13, 38, tzinfo=timezone.utc)
ADVANCED_END = datetime(2026, 7, 16, 13, 38, tzinfo=timezone.utc)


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
    # No key → _customer_entitlement returns None offline → fall back to the event's
    # own terminal mapping (free). Keeps the test deterministic and network-free.
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", ""):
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
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", ""):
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
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", ""):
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


def test_subscription_updated_past_due_does_not_extend_period(registered_user):
    """A failed renewal must NOT push current_period_end to the new, unpaid
    period. Stripe rolls the period forward at the billing boundary and *then*
    charges; on failure the event arrives as past_due carrying that advanced
    period. Writing it would grant a free cycle — access is gated on plan +
    current_period_end, so the user would keep Pro until the wrongly-advanced
    date. The paid-through date must stay put until a charge actually succeeds.
    """
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_pastdue_period",
        current_period_end=PAID_THROUGH,
    )
    db = TestSession()
    _handle_subscription_updated(
        _updated_event_with_period("cus_upd_pastdue_period", "past_due", PAID_THROUGH, ADVANCED_END),
        db,
    )
    db.close()
    # Grace mapping is unchanged (plan stays pro/past_due) but the paid-through
    # date must NOT have advanced to the unpaid period.
    assert _sub_plan_status() == ("pro", "past_due")
    assert _as_utc(_sub_period_end()) == PAID_THROUGH


def test_subscription_updated_active_does_not_advance_period(registered_user):
    """PROVEN-BUG regression guard (forensic timeline, user_id=234): at a renewal
    boundary Stripe emits an ACTIVE customer.subscription.updated carrying the
    already-advanced period ~1h BEFORE it attempts (and fails) the charge. status==
    active is NOT proof of payment, so this event must NOT advance the paid-through
    date — only a confirmed invoice.paid may. The plan/status mapping is still kept
    for access gating; the period advance now lives in _handle_invoice_paid."""
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_active_noadv",
        current_period_end=PAID_THROUGH,
    )
    db = TestSession()
    _handle_subscription_updated(
        _updated_event_with_period("cus_upd_active_noadv", "active", PAID_THROUGH, ADVANCED_END),
        db,
    )
    db.close()
    assert _sub_plan_status() == ("pro", "active")
    assert _as_utc(_sub_period_end()) == PAID_THROUGH  # NOT advanced — unpaid renewal


# ── _handle_invoice_paid is the SOLE writer of the paid-through window ─────────
# Period advances ONLY on a confirmed paid cycle invoice, never on subscription
# status. These cover the proven renewal-failure timeline and its siblings.

def test_invoice_paid_subscription_cycle_advances_period(registered_user):
    """The successful-renewal path that REPLACES the deleted subscription.updated
    period write: a paid subscription_cycle invoice advances current_period_end to
    the cycle the invoice paid for."""
    from backend.routers.stripe_billing import _handle_invoice_paid
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_ip_cycle", current_period_end=PAID_THROUGH,
    )
    db = TestSession()
    _handle_invoice_paid(
        _invoice_paid_event("cus_ip_cycle", billing_reason="subscription_cycle",
                            start_dt=PAID_THROUGH, end_dt=ADVANCED_END, amount_paid=1500),
        db,
    )
    db.close()
    assert _sub_plan_status() == ("pro", "active")
    assert _as_utc(_sub_period_end()) == ADVANCED_END


def test_invoice_paid_zero_amount_coupon_advances_period(registered_user):
    """A 100%-coupon / $0 paid invoice still ENTITLES — advance the period even
    though amount_paid==0 (no commission, but access is granted)."""
    from backend.routers.stripe_billing import _handle_invoice_paid
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_ip_zero", current_period_end=PAID_THROUGH,
    )
    db = TestSession()
    _handle_invoice_paid(
        _invoice_paid_event("cus_ip_zero", billing_reason="subscription_cycle",
                            start_dt=PAID_THROUGH, end_dt=ADVANCED_END, amount_paid=0),
        db,
    )
    db.close()
    assert _as_utc(_sub_period_end()) == ADVANCED_END


def test_invoice_paid_redelivered_is_idempotent(registered_user):
    """A redelivered identical invoice.paid is a no-op via the monotonic guard."""
    from backend.routers.stripe_billing import _handle_invoice_paid
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_ip_idem", current_period_end=PAID_THROUGH,
    )
    ev = _invoice_paid_event("cus_ip_idem", billing_reason="subscription_cycle",
                            start_dt=PAID_THROUGH, end_dt=ADVANCED_END)
    db = TestSession()
    _handle_invoice_paid(ev, db)
    _handle_invoice_paid(ev, db)
    db.close()
    assert _as_utc(_sub_period_end()) == ADVANCED_END


def test_invoice_paid_stale_older_period_does_not_roll_back(registered_user):
    """An out-of-order paid invoice for an OLDER cycle must not move the
    paid-through date backward (monotonic forward-only)."""
    from backend.routers.stripe_billing import _handle_invoice_paid
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_ip_stale", current_period_end=ADVANCED_END,
    )
    db = TestSession()
    _handle_invoice_paid(
        _invoice_paid_event("cus_ip_stale", billing_reason="subscription_cycle",
                            start_dt=PAID_THROUGH.replace(month=5), end_dt=PAID_THROUGH),
        db,
    )
    db.close()
    assert _as_utc(_sub_period_end()) == ADVANCED_END


def test_invoice_paid_externally_managed_skips_period(registered_user):
    """crypto/admin grants are the source of truth — a Stripe invoice.paid must
    not touch their period."""
    from backend.routers.stripe_billing import _handle_invoice_paid
    _configure_trader_sub(
        plan="pro", status="active", payment_source="crypto",
        stripe_customer_id="cus_ip_crypto", current_period_end=PAID_THROUGH,
    )
    db = TestSession()
    _handle_invoice_paid(
        _invoice_paid_event("cus_ip_crypto", billing_reason="subscription_cycle",
                            start_dt=PAID_THROUGH, end_dt=ADVANCED_END),
        db,
    )
    db.close()
    assert _as_utc(_sub_period_end()) == PAID_THROUGH  # unchanged


def test_invoice_paid_self_heals_past_due_row(registered_user):
    """A successful dunning retry (invoice.paid) restores a row left past_due by
    the out-of-order updated event: status flips back to active and the period
    advances."""
    from backend.routers.stripe_billing import _handle_invoice_paid
    _configure_trader_sub(
        plan="pro", status="past_due", payment_source="stripe",
        stripe_customer_id="cus_ip_heal", current_period_end=PAID_THROUGH,
    )
    db = TestSession()
    _handle_invoice_paid(
        _invoice_paid_event("cus_ip_heal", billing_reason="subscription_cycle",
                            start_dt=PAID_THROUGH, end_dt=ADVANCED_END),
        db,
    )
    db.close()
    assert _sub_plan_status() == ("pro", "active")
    assert _as_utc(_sub_period_end()) == ADVANCED_END


def test_invoice_paid_manual_billing_reason_does_not_advance(registered_user):
    """A one-off 'manual' invoice is not a cycle roll — it must not advance the
    paid-through window even though it carries a line period."""
    from backend.routers.stripe_billing import _handle_invoice_paid
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_ip_manual", current_period_end=PAID_THROUGH,
    )
    db = TestSession()
    _handle_invoice_paid(
        _invoice_paid_event("cus_ip_manual", billing_reason="manual",
                            start_dt=PAID_THROUGH, end_dt=ADVANCED_END),
        db,
    )
    db.close()
    assert _as_utc(_sub_period_end()) == PAID_THROUGH  # unchanged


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


# ── Multi-subscription customer: a terminal event on ONE subscription must not ──
# downgrade a user who still has ANOTHER active subscription on the same Stripe
# customer. Forensic regression for user_id=188 (Sinebabkin): an OLD failing sub
# was canceled by Stripe (customer.subscription.deleted) while a NEWER, paid sub
# was still active — the handler downgraded the whole customer to free.

def _fake_remaining_sub(status="active", price_id="price_unknown", sub_id="sub_other"):
    """A fake Stripe Subscription for stripe.Subscription.list(status='all') —
    another subscription on the same customer that still entitles the user."""
    m = MagicMock()
    m.to_dict.return_value = {
        "id": sub_id,
        "status": status,
        "items": {"data": [{"price": {"id": price_id}}]},
    }
    return m


def _list_returning(*subs):
    """side_effect for stripe.Subscription.list — returns the given fake subs for
    any query (the entitlement re-derivation pages via auto_paging_iter)."""
    def _list(**kwargs):
        m = MagicMock()
        m.data = list(subs)
        m.auto_paging_iter.return_value = list(subs)
        return m
    return _list


def test_subscription_deleted_keeps_pro_when_another_sub_active(registered_user):
    """user_id=188 regression: customer has TWO subscriptions. Deleting the OLD
    one must NOT downgrade the user while the OTHER is still active and paid."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_multi",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_list_returning(_fake_remaining_sub(status="active"))):
        _handle_subscription_deleted({"customer": "cus_del_multi", "id": "sub_old"}, db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")


def test_subscription_deleted_keeps_pro_when_remaining_sub_past_due(registered_user):
    """Remaining entitlement may itself be past_due (dunning grace) — still keep
    pro, mapped to past_due, rather than dropping to free."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_pastdue",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_list_returning(_fake_remaining_sub(status="past_due"))):
        _handle_subscription_deleted({"customer": "cus_del_pastdue", "id": "sub_old"}, db)
    db.close()
    assert _sub_plan_status() == ("pro", "past_due")


def test_subscription_deleted_downgrades_when_no_other_sub(registered_user):
    """The guard is surgical: a genuine single-subscription cancellation (no other
    entitled sub remains) still downgrades to free."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_single",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_list_returning()):  # no subscriptions remain
        _handle_subscription_deleted({"customer": "cus_del_single", "id": "sub_only"}, db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


def test_subscription_deleted_skips_crypto_plan(registered_user):
    """Regression: an externally-managed (crypto) plan is immune to a Stripe
    subscription.deleted event."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="crypto",
        stripe_customer_id="cus_del_crypto",
    )
    db = TestSession()
    _handle_subscription_deleted({"customer": "cus_del_crypto", "id": "sub_x"}, db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")


def test_subscription_updated_terminal_keeps_pro_when_another_sub_active(registered_user):
    """A customer with two subscriptions: when the OLD one emits a terminal
    (incomplete_expired) customer.subscription.updated, the user keeps pro because
    the OTHER subscription is still active."""
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_multi",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_list_returning(_fake_remaining_sub(status="active"))):
        _handle_subscription_updated(_updated_event("cus_upd_multi", "incomplete_expired"), db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")


def test_subscription_deleted_active_outranks_past_due(registered_user):
    """When MORE THAN ONE entitled sub remains, the active one must win over a
    past_due one — exercises the rank tie-break (active/trialing > past_due).
    past_due is listed FIRST so a naive 'first-entitled-wins' impl would fail."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_rank",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_list_returning(
                   _fake_remaining_sub(status="past_due", sub_id="sub_pd"),
                   _fake_remaining_sub(status="active", sub_id="sub_new"))):
        _handle_subscription_deleted({"customer": "cus_del_rank", "id": "sub_old"}, db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")


def test_subscription_deleted_keeps_pro_with_canceled_sub_in_list(registered_user):
    """The realistic Stripe shape: the just-deleted sub still appears in
    list(status='all') as 'canceled' alongside the still-good active one. The
    non-entitled entry must be skipped, the active one selected → pro."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_mixed",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_list_returning(
                   _fake_remaining_sub(status="canceled", sub_id="sub_old"),
                   _fake_remaining_sub(status="active", sub_id="sub_new"))):
        _handle_subscription_deleted({"customer": "cus_del_mixed", "id": "sub_old"}, db)
    db.close()
    assert _sub_plan_status() == ("pro", "active")


def test_subscription_deleted_downgrades_when_only_non_entitled_remain(registered_user):
    """Proves the _ENTITLED_STATUSES filter (not just the empty-list path): when the
    only remaining subs are non-entitled (canceled + incomplete_expired), downgrade."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_dead",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_list_returning(
                   _fake_remaining_sub(status="canceled", sub_id="sub_a"),
                   _fake_remaining_sub(status="incomplete_expired", sub_id="sub_b"))):
        _handle_subscription_deleted({"customer": "cus_del_dead", "id": "sub_a"}, db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


# ── Stripe-unreachable fallback: _customer_entitlement returns None → the caller
# falls back to a safe DOWNGRADE (never fails open to keep Pro). Two unreachable
# paths: no API key configured, and the list call raising.

def test_subscription_deleted_downgrades_when_no_stripe_key(registered_user):
    """No STRIPE_SECRET_KEY → entitlement can't be re-derived → fall back to the
    safe downgrade, NOT fail-open."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_nokey",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", ""):
        _handle_subscription_deleted({"customer": "cus_del_nokey", "id": "sub_x"}, db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


def test_subscription_deleted_downgrades_when_stripe_errors(registered_user):
    """Stripe list raising → fall back to the safe downgrade, not fail-open."""
    from backend.routers.stripe_billing import _handle_subscription_deleted
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_del_err",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=Exception("stripe down")):
        _handle_subscription_deleted({"customer": "cus_del_err", "id": "sub_x"}, db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


def test_subscription_updated_terminal_downgrades_when_stripe_errors(registered_user):
    """A terminal subscription.updated with Stripe unreachable → fall back to the
    event's own mapping (free), not fail-open to pro."""
    from backend.routers.stripe_billing import _handle_subscription_updated
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_upd_err",
    )
    db = TestSession()
    with patch("backend.routers.stripe_billing.settings.STRIPE_SECRET_KEY", "sk_test_x"), \
         patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=Exception("stripe down")):
        _handle_subscription_updated(_updated_event("cus_upd_err", "canceled"), db)
    db.close()
    assert _sub_plan_status() == ("free", "cancelled")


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


# ── POST /billing/sync is a user-triggerable sibling of the webhook bug ────────
# During the ~1h renewal finalization window the live sub is status=active with
# the period already rolled but the cycle invoice unpaid. /sync must gate the
# period write on the latest_invoice actually being PAID.

def _sync_active_sub(price_id="price_unknown", start_dt=None, end_dt=None, latest_invoice="in_x"):
    s = MagicMock()
    item = {"price": {"id": price_id}}
    if start_dt is not None:
        item["current_period_start"] = int(start_dt.timestamp())
    if end_dt is not None:
        item["current_period_end"] = int(end_dt.timestamp())
    s.to_dict.return_value = {"items": {"data": [item]}, "latest_invoice": latest_invoice}
    return s


def _sync_list_only_active(active):
    def _list(**kw):
        m = MagicMock()
        m.data = [active] if kw.get("status") == "active" else []
        return m
    return _list


def test_sync_active_unpaid_invoice_does_not_advance_period(client, auth_headers):
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_sync_unpaidinv", current_period_end=PAID_THROUGH,
    )
    client.cookies.clear()
    active = _sync_active_sub(start_dt=PAID_THROUGH, end_dt=ADVANCED_END, latest_invoice="in_unpaid")
    inv = MagicMock()
    inv.to_dict.return_value = {"status": "open", "amount_paid": 0, "lines": {"data": []}}
    with patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_sync_list_only_active(active)), \
         patch("backend.routers.stripe_billing.stripe.Invoice.retrieve", return_value=inv):
        resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["plan"] == "pro"  # still entitled (active) during the window
    assert _as_utc(_sub_period_end()) == PAID_THROUGH  # but paid-through NOT advanced


def test_sync_active_paid_invoice_advances_period(client, auth_headers):
    _configure_trader_sub(
        plan="pro", status="active", payment_source="stripe",
        stripe_customer_id="cus_sync_paidinv", current_period_end=PAID_THROUGH,
    )
    client.cookies.clear()
    active = _sync_active_sub(start_dt=PAID_THROUGH, end_dt=ADVANCED_END, latest_invoice="in_paid")
    inv = MagicMock()
    inv.to_dict.return_value = {
        "status": "paid", "amount_paid": 1500,
        "lines": {"data": [{"price": {"id": "price_unknown"},
            "period": {"start": int(PAID_THROUGH.timestamp()), "end": int(ADVANCED_END.timestamp())}}]},
    }
    with patch("backend.routers.stripe_billing.stripe.Subscription.list",
               side_effect=_sync_list_only_active(active)), \
         patch("backend.routers.stripe_billing.stripe.Invoice.retrieve", return_value=inv):
        resp = client.post("/api/billing/sync", headers=auth_headers)
    assert resp.status_code == 200
    assert _as_utc(_sub_period_end()) == ADVANCED_END  # advanced from the PAID invoice line
