import logging
from datetime import datetime, timedelta, timezone

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import User, Subscription, PartnerCommission
from ..auth import get_current_user, check_not_demo, is_demo_user
from ..service_shutdown import ensure_purchases_enabled
from ..ws_manager import notify_user_sync
from ..email_service import send_email

# Hold-период для комиссии партнёра — после этого pending → approved.
# Совпадает со сроком, в течение которого Stripe принимает chargeback/dispute.
PARTNER_COMMISSION_HOLD_DAYS = 14

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])

stripe.api_key = settings.STRIPE_SECRET_KEY

PRICE_TO_PLAN = {
    settings.STRIPE_PRICE_PRO: "pro",
    settings.STRIPE_PRICE_PRO_PLUS_6: "pro",
    settings.STRIPE_PRICE_PRO_PLUS_12: "pro",
}

# Subscriptions funded outside Stripe (crypto payments, admin grants) are the
# source of truth for those users — Stripe-driven mutations (webhooks + sync)
# must never touch them. Single source of truth for that rule.
NON_STRIPE_SOURCES = ("crypto", "admin")


def _externally_managed(sub) -> bool:
    """True if the subscription was granted outside Stripe and must be immune to
    Stripe webhook / sync mutations."""
    return bool(sub and sub.payment_source in NON_STRIPE_SOURCES)


def _plan_for_status(stripe_status: str, price_plan: str) -> tuple[str, str]:
    """Map a Stripe subscription status to the (plan, local_status) we persist.

    Plan MUST be driven by status, not by the price alone: access gating reads
    ``Subscription.plan`` only (plan_utils.is_pro), so a cancelled/unpaid sub that
    kept ``plan="pro"`` would grant paid access to a non-paying user.

    ``active``/``trialing`` are fully entitled; ``past_due`` keeps access during
    Stripe's dunning grace period while it retries the charge. Every other status
    (``canceled``, ``unpaid``, ``incomplete``, ``incomplete_expired``, ``paused``)
    is non-paying → downgrade to free.
    """
    if stripe_status in ("active", "trialing"):
        return price_plan, "active"
    if stripe_status == "past_due":
        return price_plan, "past_due"
    return "free", "cancelled"


# Statuses under which a subscription still grants access (mirrors _plan_for_status:
# active/trialing are fully entitled, past_due keeps access during dunning grace).
_ENTITLED_STATUSES = ("active", "trialing", "past_due")


def _customer_entitlement(customer_id: str) -> tuple[str, str] | None:
    """Re-derive a customer's canonical ``(plan, status)`` from their LIVE Stripe
    subscription list, picking the best still-entitling subscription.

    A Stripe customer can hold MULTIPLE subscriptions (e.g. a user who re-subscribed
    with a new card while an old, failing one was still in dunning). A terminal event
    on ONE of them — ``customer.subscription.deleted`` or a cancelled/unpaid
    ``customer.subscription.updated`` — must NOT downgrade the whole customer while
    another subscription is still active and paid. The single per-user Subscription
    row keyed on customer_id alone can't tell the two apart, so on a downgrade we ask
    Stripe for the whole picture.

    Returns ``("pro", "active"|"past_due")`` when an entitled subscription remains,
    ``("free", "cancelled")`` when none does, or ``None`` if Stripe can't be queried
    (no key / API error) so the caller falls back to the single event's own mapping.
    active/trialing outranks past_due.
    """
    if not settings.STRIPE_SECRET_KEY or not customer_id:
        return None
    try:
        subs = stripe.Subscription.list(customer=customer_id, status="all", limit=100)
    except Exception as e:
        logger.warning("Failed to list subscriptions for entitlement re-derive (%s): %s", customer_id, e)
        return None
    best = None  # (rank, plan, status)
    # auto_paging_iter walks every page — status="all" counts canceled subs too, so
    # a heavy re-subscriber could exceed one 100-row page; don't miss a later entitled one.
    for s in subs.auto_paging_iter():
        sd = s.to_dict() if hasattr(s, "to_dict") else s
        status = sd.get("status", "")
        if status not in _ENTITLED_STATUSES:
            continue
        items = (sd.get("items") or {}).get("data") or []
        price_id = ((items[0].get("price") or {}) if items else {}).get("id")
        plan, local_status = _plan_for_status(status, PRICE_TO_PLAN.get(price_id, "pro"))
        rank = 1 if status in ("active", "trialing") else 0  # active/trialing > past_due
        if best is None or rank > best[0]:
            best = (rank, plan, local_status)
    if best is None:
        return "free", "cancelled"
    return best[1], best[2]


def _extract_subscription_period(sd: dict) -> tuple[int | None, int | None]:
    """Return (start_ts, end_ts) unix timestamps for a Stripe Subscription dict.

    Stripe API ``2025-04-30.basil`` moved ``current_period_start`` /
    ``current_period_end`` off the top-level Subscription onto each
    SubscriptionItem. The pinned SDK default is ``2026-03-25.dahlia``, so the
    top-level fields are gone — we must read from ``items.data[0]``. Top-level
    is kept as a fallback for legacy API versions; ``start_date`` covers the
    start ts as last resort, ``latest_invoice`` covers the end ts.
    """
    start_ts = None
    end_ts = None
    items = (sd.get("items") or {}).get("data") or []
    if items:
        first = items[0] or {}
        start_ts = first.get("current_period_start")
        end_ts = first.get("current_period_end")
    if not start_ts:
        start_ts = sd.get("current_period_start") or sd.get("start_date")
    if not end_ts:
        end_ts = sd.get("current_period_end")
    if not end_ts:
        inv_id = sd.get("latest_invoice")
        if inv_id:
            try:
                inv = stripe.Invoice.retrieve(inv_id)
                lines = inv.to_dict().get("lines", {}).get("data", [])
                if lines:
                    period = lines[0].get("period", {}) or {}
                    end_ts = period.get("end")
                    if not start_ts:
                        start_ts = period.get("start")
            except Exception as e:
                logger.warning("Failed to retrieve invoice %s for period fallback: %s", inv_id, e)
    return start_ts, end_ts


# Stripe billing_reason values that represent a subscription cycle roll whose
# PAID invoice legitimately advances the paid-through window.
_PERIOD_ADVANCE_REASONS = ("subscription_create", "subscription_cycle", "subscription_update")


def _invoice_line_period(sd: dict) -> tuple[int | None, int | None, str | None]:
    """Read the paid cycle window ``(start_ts, end_ts, price_id)`` from an invoice
    payload's ``lines.data[].period``.

    Prefers the recurring subscription charge line over a proration credit line:
    among lines carrying a ``period.end``, a non-proration line always outranks a
    proration line, and within the same proration class the latest ``period.end``
    wins. This keeps a proration credit (a partial/old window) on a plan-change
    invoice from setting a wrong paid-through, while still picking the full new
    cycle on a normal renewal. ``price.id`` (legacy: ``plan.id``) is returned so the
    caller can map the entitlement tier.
    """
    lines = (sd.get("lines") or {}).get("data") or []
    best_rank = None
    best_line = None
    best_period = None
    for ln in lines:
        if not isinstance(ln, dict):
            continue
        period = ln.get("period") or {}
        end = period.get("end")
        if not end:
            continue
        rank = (0 if ln.get("proration") else 1, end)
        if best_rank is None or rank > best_rank:
            best_rank, best_line, best_period = rank, ln, period
    if best_line is None:
        return None, None, None
    price = best_line.get("price") or best_line.get("plan") or {}
    price_id = price.get("id") if isinstance(price, dict) else None
    return best_period.get("start"), best_period.get("end"), price_id


def _subscription_period_fallback(sd: dict, price_id: str | None) -> tuple[int | None, int | None, str | None]:
    """When an invoice carries no usable line period, resolve the subscription it
    belongs to and read the period from there. Handles both the legacy top-level
    ``subscription`` and the 2026-03-25.dahlia ``parent.subscription_details``
    shape. Returns ``(start_ts, end_ts, price_id)``; any may be None on failure."""
    sub_id = sd.get("subscription")
    if not sub_id:
        parent = sd.get("parent") or {}
        details = parent.get("subscription_details") or {}
        sub_id = details.get("subscription")
    if not sub_id:
        return None, None, price_id
    try:
        rsd = stripe.Subscription.retrieve(sub_id).to_dict()
    except Exception as e:
        logger.warning("invoice.paid: subscription period fallback failed for %s: %s", sub_id, e)
        return None, None, price_id
    start_ts, end_ts = _extract_subscription_period(rsd)
    if not price_id:
        items = (rsd.get("items") or {}).get("data") or []
        if items:
            price_id = ((items[0].get("price") or {}) or {}).get("id")
    return start_ts, end_ts, price_id


def _advance_period_monotonic(sub, start_ts: int | None, end_ts: int | None) -> bool:
    """Move ``sub.current_period_end`` FORWARD only — never backward.

    Idempotent and race-safe: a redelivered or out-of-order older invoice (whose
    ``end_ts`` is at/behind the stored paid-through) is a no-op. Returns True iff
    the period advanced. SQLite returns ``DateTime(timezone=True)`` as naive UTC, so
    the stored value is re-attached to UTC before the comparison.
    """
    if not end_ts:
        return False
    new_end = datetime.fromtimestamp(end_ts, tz=timezone.utc)
    existing = sub.current_period_end
    if existing is not None and existing.tzinfo is None:
        existing = existing.replace(tzinfo=timezone.utc)
    if existing is not None and new_end <= existing:
        return False
    sub.current_period_end = new_end
    if start_ts:
        sub.current_period_start = datetime.fromtimestamp(start_ts, tz=timezone.utc)
    return True


def _get_or_create_customer(user: User, db: Session) -> str:
    """Get or create a Stripe customer for the user."""
    if user.stripe_customer_id:
        return user.stripe_customer_id
    customer = stripe.Customer.create(
        email=user.email,
        name=user.username,
        metadata={"user_id": str(user.id)},
    )
    user.stripe_customer_id = customer.id
    db.commit()
    return customer.id


@router.post("/checkout")
def create_checkout(data: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Create a Stripe Checkout session for subscription."""
    ensure_purchases_enabled()  # service is shutting down — no new subscriptions
    check_not_demo(user)  # never create a Stripe customer for the shared demo identity
    plan = data.get("plan")
    if plan == "pro":
        price_id = settings.STRIPE_PRICE_PRO
    elif plan == "pro_plus_6":
        price_id = settings.STRIPE_PRICE_PRO_PLUS_6
    elif plan == "pro_plus_12":
        price_id = settings.STRIPE_PRICE_PRO_PLUS_12
    else:
        raise HTTPException(status_code=400, detail="Invalid plan")

    if not price_id:
        raise HTTPException(status_code=500, detail="Stripe price not configured")

    customer_id = _get_or_create_customer(user, db)

    session = stripe.checkout.Session.create(
        customer=customer_id,
        mode="subscription",
        line_items=[{"price": price_id, "quantity": 1}],
        success_url=f"{settings.APP_URL}/dashboard?payment=success",
        cancel_url=f"{settings.APP_URL}/dashboard?payment=cancelled",
        metadata={"user_id": str(user.id), "plan": plan},
    )
    return {"url": session.url}


@router.post("/sync")
def sync_subscription(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Check Stripe for active subscriptions and sync to DB."""
    # Skip sync if there's no Stripe customer, a manual override is set, or the
    # plan was granted through a non-Stripe channel. Crypto/admin grants are the
    # source of truth for those users — letting a Stripe sync run (e.g. when a
    # stripe_customer_id lingers from an abandoned checkout) would otherwise
    # silently downgrade a legitimately-paid Pro to free. This mirrors the
    # payment_source guard already used in the webhook handlers.
    sub_db = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    # The billing page calls this on load, so the demo identity gets a quiet
    # no-op (its plan as-is) rather than a 403 toast.
    if is_demo_user(user) or not user.stripe_customer_id or (sub_db and sub_db.manual_override) or _externally_managed(sub_db):
        return {"plan": sub_db.plan if sub_db else "free", "status": sub_db.status if sub_db else "active"}

    subs = stripe.Subscription.list(customer=user.stripe_customer_id, status="active", limit=1)
    sub_db = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not sub_db:
        sub_db = Subscription(user_id=user.id)
        db.add(sub_db)

    if subs.data:
        s = subs.data[0]
        sd = s.to_dict()
        price_id = sd["items"]["data"][0]["price"]["id"]
        plan = PRICE_TO_PLAN.get(price_id, "pro")
        sub_db.plan = plan
        sub_db.status = "active"
        # Advance paid-through ONLY from a PAID cycle invoice — never from the live
        # subscription item, which already carries the advanced period during the
        # ~1h renewal finalization window before the charge is attempted (the
        # user-triggerable form of the webhook bug). Mirror _handle_invoice_paid:
        # read the period from the paid invoice line, monotonic forward-only.
        inv_id = sd.get("latest_invoice")
        inv_dict = None
        if inv_id:
            try:
                inv_dict = stripe.Invoice.retrieve(inv_id).to_dict()
            except Exception as e:
                logger.warning("sync: failed to retrieve latest_invoice %s: %s", inv_id, e)
        if inv_dict and inv_dict.get("status") == "paid" and (inv_dict.get("amount_paid") or 0) > 0:
            start_ts, end_ts, _ = _invoice_line_period(inv_dict)
            _advance_period_monotonic(sub_db, start_ts, end_ts)
    else:
        all_subs = stripe.Subscription.list(customer=user.stripe_customer_id, limit=1)
        if all_subs.data:
            latest_status = all_subs.data[0].to_dict().get("status", "")
            # Drive plan from status: past_due keeps the existing plan (grace
            # period), but a terminal status (unpaid/canceled/incomplete_expired/
            # paused) must downgrade to free — leaving plan="pro" grants unpaid
            # access. Pass the current plan as the entitlement: no need to index
            # into the Stripe items array (which may be empty/absent here).
            sub_db.plan, sub_db.status = _plan_for_status(latest_status, sub_db.plan)
        elif sub_db.plan != "free":
            sub_db.plan = "free"
            sub_db.status = "cancelled"

    db.commit()
    db.refresh(sub_db)
    return {"plan": sub_db.plan, "status": sub_db.status}


@router.post("/portal")
def create_portal(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Create a Stripe Customer Portal session for managing subscription."""
    check_not_demo(user)
    if not user.stripe_customer_id:
        raise HTTPException(status_code=400, detail="No billing account found")

    session = stripe.billing_portal.Session.create(
        customer=user.stripe_customer_id,
        return_url=f"{settings.APP_URL}/dashboard",
    )
    return {"url": session.url}


@router.get("/invoices")
def list_invoices(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """List user's invoices from Stripe."""
    if not user.stripe_customer_id:
        return []

    invoices = stripe.Invoice.list(customer=user.stripe_customer_id, limit=50)
    return [{
        "id": inv.id,
        "number": inv.number,
        "status": inv.status,
        "amount": inv.amount_paid / 100,
        "currency": inv.currency.upper(),
        "created": datetime.fromtimestamp(inv.created, tz=timezone.utc).isoformat(),
        "period_start": datetime.fromtimestamp(inv.period_start, tz=timezone.utc).isoformat() if inv.period_start else None,
        "period_end": datetime.fromtimestamp(inv.period_end, tz=timezone.utc).isoformat() if inv.period_end else None,
        "pdf_url": inv.invoice_pdf,
        "hosted_url": inv.hosted_invoice_url,
    } for inv in invoices.data]


@router.post("/webhook")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    """Handle Stripe webhook events."""
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")

    if not settings.STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=500, detail="Webhook secret not configured")
    try:
        event = stripe.Webhook.construct_event(payload, sig, settings.STRIPE_WEBHOOK_SECRET)
    except (stripe.error.SignatureVerificationError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid signature")

    # Handlers do blocking Stripe REST round-trips + DB work. The single uvicorn
    # worker runs this async endpoint on the event loop, so dispatch off-loop to
    # the threadpool — otherwise a slow Stripe call (or a renewal batch) freezes
    # every other request and WS ping until it returns.
    await run_in_threadpool(_dispatch_webhook_event, event.type, event.data.object, db)
    return JSONResponse({"ok": True})


def _dispatch_webhook_event(event_type: str, data, db: Session) -> None:
    if event_type == "checkout.session.completed":
        _handle_checkout_completed(data, db)
    elif event_type == "customer.subscription.updated":
        _handle_subscription_updated(data, db)
    elif event_type == "customer.subscription.deleted":
        _handle_subscription_deleted(data, db)
    elif event_type == "invoice.payment_failed":
        _handle_payment_failed(data, db)
    elif event_type == "invoice.paid":
        # Покрывает первый платёж и каждое продление подписки. Используется
        # для начисления партнёрской комиссии (lifetime, со всех платежей).
        _handle_invoice_paid(data, db)
    elif event_type == "charge.refunded":
        _handle_charge_refunded(data, db)


def _find_user_by_customer(customer_id: str, db: Session) -> User | None:
    return db.query(User).filter(User.stripe_customer_id == customer_id).first()


def _handle_checkout_completed(session, db: Session):
    """Activate subscription after successful checkout."""
    customer_id = session.customer if hasattr(session, 'customer') else session.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        # Duplicate-customer race: the checkout can reference a Stripe customer
        # not yet on any user row (e.g. a second customer was created). Fall back
        # to the user_id we stamped into session.metadata at checkout creation,
        # and reconcile the customer id onto the user so future lookups hit.
        meta = session.metadata if hasattr(session, 'metadata') else session.get("metadata")
        meta_uid = (meta or {}).get("user_id")
        if meta_uid and str(meta_uid).isdigit():
            user = db.query(User).filter(User.id == int(meta_uid)).first()
        if user and customer_id and not user.stripe_customer_id:
            user.stripe_customer_id = customer_id
            # Commit the reconciliation immediately: the only other commit lives
            # inside the `if sub_id:` block below and is skipped for sessions
            # without a subscription or for externally-managed subs (early
            # return), which would otherwise lose the id and re-trigger this
            # fallback on every future webhook.
            db.commit()
    if not user:
        logger.warning("Checkout completed for unknown customer: %s", customer_id)
        return

    sub_id = session.subscription if hasattr(session, 'subscription') else session.get("subscription")
    if sub_id:
        stripe_sub = stripe.Subscription.retrieve(sub_id)
        sd = stripe_sub.to_dict()
        price_id = sd["items"]["data"][0]["price"]["id"]
        plan = PRICE_TO_PLAN.get(price_id, "pro")

        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        if not sub:
            sub = Subscription(user_id=user.id)
            db.add(sub)

        # Crypto/admin grants are the source of truth — a stale or out-of-order
        # Stripe checkout must not silently overwrite them (matches the other
        # webhook handlers).
        if _externally_managed(sub):
            logger.info("Checkout completed but payment_source=%s, skipping for user=%s", sub.payment_source, user.id)
            return

        sub.plan = plan
        sub.status = "active"
        sub.payment_source = "stripe"
        start_ts, end_ts = _extract_subscription_period(sd)
        if start_ts:
            sub.current_period_start = datetime.fromtimestamp(start_ts, tz=timezone.utc)
        if end_ts:
            sub.current_period_end = datetime.fromtimestamp(end_ts, tz=timezone.utc)
        db.commit()
        logger.info("Subscription activated: user=%s plan=%s source=stripe", user.id, plan)


def _handle_subscription_updated(stripe_sub, db: Session):
    """Update subscription on changes (upgrade/downgrade/renewal)."""
    customer_id = stripe_sub.customer if hasattr(stripe_sub, 'customer') else stripe_sub.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        return

    sd = stripe_sub.to_dict() if hasattr(stripe_sub, 'to_dict') else stripe_sub
    price_id = sd["items"]["data"][0]["price"]["id"]
    plan = PRICE_TO_PLAN.get(price_id, "pro")
    status = sd.get("status", "active")

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not sub:
        sub = Subscription(user_id=user.id)
        db.add(sub)

    if _externally_managed(sub):
        logger.info("Stripe subscription updated but payment_source=%s, skipping for user=%s", sub.payment_source, user.id)
        return

    mapped_plan, mapped_status = _plan_for_status(status, plan)
    if mapped_plan == "free":
        # This subscription went terminal — but a multi-subscription customer may
        # still hold another subscription that entitles them. Re-derive from the
        # live list; only downgrade if nothing entitled remains. (Stripe-unreachable
        # → None → fall back to this event's own mapping.)
        mapped_plan, mapped_status = _customer_entitlement(customer_id) or (mapped_plan, mapped_status)
    sub.plan, sub.status = mapped_plan, mapped_status
    sub.payment_source = "stripe"
    # NOTE: this handler deliberately does NOT touch current_period_*. The
    # paid-through window is advanced EXCLUSIVELY by _handle_invoice_paid (proof of
    # payment). At a renewal boundary Stripe rolls the period forward and emits an
    # ACTIVE customer.subscription.updated ~1h BEFORE it attempts (and may fail) the
    # charge — so status==active is NOT proof the cycle invoice was paid. Writing the
    # period here on that active event was the bug that granted a free month on a
    # failed renewal (forensically confirmed). past_due keeps plan=pro for the dunning
    # grace, bounded by the last paid-through; a successful retry's invoice.paid
    # re-advances it.
    db.commit()
    # Log the PERSISTED values, not the event's raw plan/status: when the re-derive
    # above overrides a terminal event (kept pro via another sub), the raw status would
    # contradict the row — and these logs are the forensic source of truth.
    logger.info("Subscription updated: user=%s plan=%s status=%s source=stripe", user.id, sub.plan, sub.status)


def _handle_subscription_deleted(stripe_sub, db: Session):
    """Downgrade to free when subscription is cancelled/expired."""
    sd = stripe_sub.to_dict() if hasattr(stripe_sub, 'to_dict') else stripe_sub
    customer_id = sd.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        return

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if sub:
        if _externally_managed(sub):
            logger.info("Stripe subscription deleted but payment_source=%s, skipping downgrade for user=%s", sub.payment_source, user.id)
            return
        # A Stripe customer can hold multiple subscriptions. Deleting ONE must not
        # downgrade the user while another still entitles them (forensic regression,
        # user_id=188: an old failing sub was canceled while a newer paid sub stayed
        # active). Re-derive entitlement from the customer's live list; only drop to
        # free when nothing entitled remains. Stripe-unreachable → None → downgrade.
        sub.plan, sub.status = _customer_entitlement(customer_id) or ("free", "cancelled")
        db.commit()
        logger.info("Subscription deleted: user=%s -> plan=%s status=%s", user.id, sub.plan, sub.status)


def _handle_payment_failed(invoice, db: Session):
    """Mark subscription as past_due on payment failure."""
    sd = invoice.to_dict() if hasattr(invoice, 'to_dict') else invoice
    customer_id = sd.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        return

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if sub:
        if _externally_managed(sub):
            logger.info("Stripe payment failed but payment_source=%s, skipping for user=%s", sub.payment_source, user.id)
            return
        sub.status = "past_due"
        db.commit()
        logger.info("Payment failed: user=%s marked as past_due", user.id)


# ─── Партнёрская комиссия ────────────────────────────────────────────────────

def award_partner_commission(
    db: Session,
    referral_user: User,
    amount_paid_usd: float,
    charge_id: str,
    payment_type: str = "stripe",
) -> PartnerCommission | None:
    """Начислить комиссию рефереру за платёж реферала.

    Возвращает созданную запись или None если: реферер не задан, реферер не
    партнёр, charge_id уже использовался (дедуп), сумма ≤ 0.

    Безопасно вызывать как из Stripe webhook (`charge_id = invoice.charge`),
    так и из крипто-биллинга (`charge_id = f"crypto:{cp.id}"`).
    """
    if not referral_user or not referral_user.referrer_id:
        return None
    if amount_paid_usd <= 0:
        return None
    if not charge_id:
        logger.warning("award_partner_commission: missing charge_id, user=%s", referral_user.id)
        return None

    partner = db.query(User).filter(User.id == referral_user.referrer_id).first()
    if not partner or not partner.is_partner or not partner.is_active:
        return None

    # Дедуп — UNIQUE на stripe_charge_id всё равно защищает, но проверка
    # отдельным запросом даёт более понятную трассу.
    existing = db.query(PartnerCommission).filter(
        PartnerCommission.stripe_charge_id == charge_id
    ).first()
    if existing:
        logger.info("Partner commission already exists for charge=%s", charge_id)
        return existing

    pct = float(partner.commission_percent or 0.0)
    commission = round(amount_paid_usd * pct / 100.0, 2)
    now = datetime.now(timezone.utc)

    record = PartnerCommission(
        partner_user_id=partner.id,
        referral_user_id=referral_user.id,
        stripe_charge_id=charge_id,
        payment_type=payment_type,
        amount_paid=round(amount_paid_usd, 2),
        commission_amount=commission,
        commission_percent_snapshot=pct,
        status="pending",
        approve_at=now + timedelta(days=PARTNER_COMMISSION_HOLD_DAYS),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    logger.info(
        "Partner commission awarded: partner=%s referral=%s amount=%.2f commission=%.2f charge=%s",
        partner.id, referral_user.id, amount_paid_usd, commission, charge_id,
    )
    notify_user_sync(partner.id, {"type": "update", "resource": "partner"})
    return record


def _resolve_charge_id(invoice_dict: dict) -> str | None:
    """Достать реальный charge.id из invoice payload.

    В новых Stripe API `invoice.charge` deprecated, но `invoice.payment_intent`
    есть всегда для подписок. Если в payload только PI, разворачиваем его в
    charge.id через retrieve — это критично для корректной работы
    `charge.refunded` (которая всегда приходит с charge.id, не payment_intent).
    """
    direct = invoice_dict.get("charge")
    if direct:
        return str(direct)
    pi = invoice_dict.get("payment_intent")
    if not pi:
        return None
    try:
        intent = stripe.PaymentIntent.retrieve(pi)
        latest = getattr(intent, "latest_charge", None) or intent.to_dict().get("latest_charge")
        if latest:
            return str(latest)
    except Exception as e:
        logger.warning("Failed to resolve charge for payment_intent=%s: %s", pi, e)
    return None


def _advance_paid_through(sd: dict, user: User, sub, db: Session) -> None:
    """Advance the paid-through window from a CONFIRMED paid cycle invoice.

    The single source of truth for ``current_period_*``: only a paid invoice (this
    handler fires after Stripe collected the charge) moves the date, and only
    forward. ``sub`` may be None — the first paid invoice can arrive before
    ``checkout.session.completed`` — so a row is created lazily once a real period
    is resolved. A $0 (100%-coupon) invoice still advances (it entitles); commission
    is handled separately by the caller.
    """
    billing_reason = sd.get("billing_reason")
    start_ts, end_ts, price_id = _invoice_line_period(sd)
    if not end_ts:
        start_ts, end_ts, price_id = _subscription_period_fallback(sd, price_id)

    # billing_reason gate: only a subscription cycle roll advances paid-through. A
    # present-but-unrecognized reason (e.g. one-off 'manual') must NOT advance — log
    # it so a legit-but-unhandled reason surfaces instead of silently under-granting.
    # An absent reason is allowed only when a period was actually resolved (defensive
    # for older/partial payloads, e.g. legacy commission-only invoices).
    if billing_reason is not None and billing_reason not in _PERIOD_ADVANCE_REASONS:
        if end_ts:
            logger.warning(
                "invoice.paid NOT advancing paid-through: unrecognized billing_reason=%s user=%s",
                billing_reason, user.id,
            )
        return
    if not end_ts:
        if billing_reason in _PERIOD_ADVANCE_REASONS:
            logger.warning(
                "invoice.paid: paid %s invoice with no resolvable period for user=%s",
                billing_reason, user.id,
            )
        return

    if sub is None:
        sub = Subscription(user_id=user.id)
        db.add(sub)
    if _advance_period_monotonic(sub, start_ts, end_ts):
        # Confirmed payment → (re)assert entitlement. Self-heals a row left past_due
        # (or expired) by an out-of-order updated event after a recovered charge.
        sub.plan = PRICE_TO_PLAN.get(price_id, "pro")
        sub.status = "active"
        sub.payment_source = "stripe"
        db.commit()
        logger.info(
            "Paid-through advanced: user=%s plan=%s end=%s source=stripe",
            user.id, sub.plan, sub.current_period_end,
        )


def _handle_invoice_paid(invoice, db: Session):
    """Confirmed-payment handler (first payment + every renewal). Two phases:
    (A) advance the paid-through window for ALL stripe-sourced users — this is where
    Pro access is actually granted/extended; (B) award the partner commission for
    referred users. Entitlement (A) commits first so it persists even if the
    commission path (B) raises."""
    sd = invoice.to_dict() if hasattr(invoice, 'to_dict') else invoice
    customer_id = sd.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        return

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    # crypto/admin grants are the source of truth — a Stripe invoice must touch
    # neither their paid-through nor (they bill out-of-band) their commission.
    if _externally_managed(sub):
        logger.info("invoice.paid but payment_source=%s, skipping for user=%s", sub.payment_source, user.id)
        return

    # ── Phase A: entitlement (all users) ──
    _advance_paid_through(sd, user, sub, db)

    # ── Phase B: partner commission (referred users, real money only) ──
    if not user.referrer_id:
        return  # без реферера комиссии нет
    amount_cents = sd.get("amount_paid") or 0
    if not amount_cents or amount_cents <= 0:
        # 100% coupon / proration zero — entitlement already advanced above; no commission.
        logger.debug("invoice.paid commission skipped: amount_paid=%s for user=%s", amount_cents, user.id)
        return
    charge_id = _resolve_charge_id(sd)
    if not charge_id:
        # Иногда invoice без charge (proration ровно в 0); пропускаем
        logger.debug("invoice.paid without resolvable charge for user=%s", user.id)
        return
    award_partner_commission(
        db,
        referral_user=user,
        amount_paid_usd=float(amount_cents) / 100.0,
        charge_id=charge_id,
        payment_type="stripe",
    )


def _notify_admin_refund_on_paid(record: "PartnerCommission", charge_id: str) -> None:
    """Email админу когда refund прилетел на уже выплаченную комиссию.

    Это редкий, но важный случай: партнёру уже отправлены деньги, а реферал
    получил возврат. Бизнес-решение — рефанд из своего кармана или удержание
    из следующей выплаты — принимает админ вручную.
    """
    notify_email = settings.CRYPTO_NOTIFY_EMAIL
    if not notify_email:
        logger.warning(
            "Refund-on-paid notification skipped — CRYPTO_NOTIFY_EMAIL not configured "
            "(commission_id=%s charge=%s)", record.id, charge_id
        )
        return

    subject = f"[ACTION REQUIRED] Refund on paid partner commission #{record.id}"
    html = f"""
    <div style="font-family:sans-serif;max-width:500px;margin:0 auto;padding:20px">
      <h2 style="color:#dc2626">Refund on already-paid partner commission</h2>
      <p>Stripe sent <code>charge.refunded</code> for a charge whose partner commission
      has already been marked as paid out.</p>
      <table style="width:100%;border-collapse:collapse">
        <tr><td style="padding:6px 0;color:#888">Commission ID</td><td style="padding:6px 0"><strong>#{record.id}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#888">Partner user_id</td><td style="padding:6px 0">{record.partner_user_id}</td></tr>
        <tr><td style="padding:6px 0;color:#888">Referral user_id</td><td style="padding:6px 0">{record.referral_user_id}</td></tr>
        <tr><td style="padding:6px 0;color:#888">Charge</td><td style="padding:6px 0;word-break:break-all"><code>{charge_id}</code></td></tr>
        <tr><td style="padding:6px 0;color:#888">Amount paid (USD)</td><td style="padding:6px 0">${record.amount_paid:.2f}</td></tr>
        <tr><td style="padding:6px 0;color:#888">Commission paid (USD)</td><td style="padding:6px 0"><strong>${record.commission_amount:.2f}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#888">Payout ID</td><td style="padding:6px 0">{record.payout_id or '—'}</td></tr>
      </table>
      <p style="color:#888;font-size:12px;margin-top:16px">
        Manual reconciliation required: deduct from next payout or absorb the loss.
      </p>
    </div>
    """

    send_email(notify_email, subject, html)


def _handle_charge_refunded(charge, db: Session):
    """Отменить комиссию партнёра при возврате платежа."""
    sd = charge.to_dict() if hasattr(charge, 'to_dict') else charge
    charge_id = sd.get("id")
    if not charge_id:
        return

    cid = str(charge_id)
    # Match the original commission AND any split remainders. update_payout splits
    # a boundary commission into a new approved row keyed "<charge>:split:<payout>"
    # (possibly nested on re-splits); a refund must cancel every still-unpaid piece
    # or the partner keeps withdrawable commission on a refunded charge. Escape LIKE
    # metacharacters in the charge id so "_" in "ch_..." stays literal.
    like_prefix = cid.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    candidates = db.query(PartnerCommission).filter(
        or_(
            PartnerCommission.stripe_charge_id == cid,
            PartnerCommission.stripe_charge_id.like(like_prefix + ":split:%", escape="\\"),
        )
    ).all()
    # SQL LIKE is case-INSENSITIVE on SQLite (case-sensitive on Postgres). Re-filter
    # in Python (case-sensitive) so a refund never claws back a remainder belonging
    # to a different charge that differs only in letter case.
    records = [
        r for r in candidates
        if r.stripe_charge_id == cid or r.stripe_charge_id.startswith(cid + ":split:")
    ]
    if not records:
        return

    now = datetime.now(timezone.utc)
    cancelled_any = False
    for record in records:
        if record.status in ("pending", "approved"):
            record.status = "cancelled"
            record.refunded_at = now
            cancelled_any = True
            logger.info("Partner commission cancelled (refund): id=%s charge=%s", record.id, record.stripe_charge_id)
        elif record.status == "paid":
            # Уже выплачено — баланс не трогаем, но шлём admin alert для ручной сверки.
            logger.warning(
                "Refund for already-paid commission: id=%s charge=%s — manual reconciliation needed",
                record.id, record.stripe_charge_id,
            )
            _notify_admin_refund_on_paid(record, cid)
    if cancelled_any:
        db.commit()
        notify_user_sync(records[0].partner_user_id, {"type": "update", "resource": "partner"})
