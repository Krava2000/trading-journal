import logging
from datetime import datetime, timezone

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import User, Subscription
from ..auth import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])

stripe.api_key = settings.STRIPE_SECRET_KEY

PRICE_TO_PLAN = {
    settings.STRIPE_PRICE_GOLD: "pro",
    settings.STRIPE_PRICE_MAX: "pro",
    settings.STRIPE_PRICE_PRO_PLUS_6: "pro",
    settings.STRIPE_PRICE_PRO_PLUS_12: "pro",
}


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
    plan = data.get("plan")
    if plan == "pro" or plan == "gold":
        price_id = settings.STRIPE_PRICE_GOLD
    elif plan == "pro_plus_6":
        price_id = settings.STRIPE_PRICE_PRO_PLUS_6
    elif plan == "pro_plus_12":
        price_id = settings.STRIPE_PRICE_PRO_PLUS_12
    elif plan == "max":
        price_id = settings.STRIPE_PRICE_MAX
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
    # Skip sync if no Stripe customer or manual override is set
    sub_db = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not user.stripe_customer_id or (sub_db and sub_db.manual_override):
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
        plan = PRICE_TO_PLAN.get(price_id, "gold")
        sub_db.plan = plan
        sub_db.status = "active"
        # Period from subscription or invoice lines
        start_ts = sd.get("current_period_start") or sd.get("start_date")
        end_ts = sd.get("current_period_end")
        if not end_ts:
            # Get period from latest invoice line items
            inv_id = sd.get("latest_invoice")
            if inv_id:
                try:
                    inv = stripe.Invoice.retrieve(inv_id)
                    lines = inv.to_dict().get("lines", {}).get("data", [])
                    if lines:
                        end_ts = lines[0].get("period", {}).get("end")
                        if not start_ts:
                            start_ts = lines[0].get("period", {}).get("start")
                except Exception:
                    pass
        if start_ts:
            sub_db.current_period_start = datetime.fromtimestamp(start_ts, tz=timezone.utc)
        if end_ts:
            sub_db.current_period_end = datetime.fromtimestamp(end_ts, tz=timezone.utc)
    else:
        all_subs = stripe.Subscription.list(customer=user.stripe_customer_id, limit=1)
        if all_subs.data and all_subs.data[0].to_dict().get("status") in ("past_due", "unpaid"):
            sub_db.status = "past_due"
        elif sub_db.plan != "free":
            sub_db.plan = "free"
            sub_db.status = "cancelled"

    db.commit()
    db.refresh(sub_db)
    return {"plan": sub_db.plan, "status": sub_db.status}


@router.post("/portal")
def create_portal(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Create a Stripe Customer Portal session for managing subscription."""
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

    event_type = event.type
    data = event.data.object

    if event_type == "checkout.session.completed":
        _handle_checkout_completed(data, db)
    elif event_type == "customer.subscription.updated":
        _handle_subscription_updated(data, db)
    elif event_type == "customer.subscription.deleted":
        _handle_subscription_deleted(data, db)
    elif event_type == "invoice.payment_failed":
        _handle_payment_failed(data, db)

    return JSONResponse({"ok": True})


def _find_user_by_customer(customer_id: str, db: Session) -> User | None:
    return db.query(User).filter(User.stripe_customer_id == customer_id).first()


def _handle_checkout_completed(session, db: Session):
    """Activate subscription after successful checkout."""
    customer_id = session.customer if hasattr(session, 'customer') else session.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        logger.warning("Checkout completed for unknown customer: %s", customer_id)
        return

    sub_id = session.subscription if hasattr(session, 'subscription') else session.get("subscription")
    if sub_id:
        stripe_sub = stripe.Subscription.retrieve(sub_id)
        sd = stripe_sub.to_dict()
        price_id = sd["items"]["data"][0]["price"]["id"]
        plan = PRICE_TO_PLAN.get(price_id, "gold")

        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        if not sub:
            sub = Subscription(user_id=user.id)
            db.add(sub)

        sub.plan = plan
        sub.status = "active"
        sub.payment_source = "stripe"
        if sd.get("current_period_start"):
            sub.current_period_start = datetime.fromtimestamp(sd["current_period_start"], tz=timezone.utc)
        if sd.get("current_period_end"):
            sub.current_period_end = datetime.fromtimestamp(sd["current_period_end"], tz=timezone.utc)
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
    plan = PRICE_TO_PLAN.get(price_id, "gold")
    status = sd.get("status", "active")

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not sub:
        sub = Subscription(user_id=user.id)
        db.add(sub)

    if sub.payment_source in ("crypto", "admin"):
        logger.info("Stripe subscription updated but payment_source=%s, skipping for user=%s", sub.payment_source, user.id)
        return

    sub.plan = plan
    sub.status = "active" if status == "active" else ("past_due" if status == "past_due" else "cancelled")
    sub.payment_source = "stripe"
    if sd.get("current_period_start"):
        sub.current_period_start = datetime.fromtimestamp(sd["current_period_start"], tz=timezone.utc)
    if sd.get("current_period_end"):
        sub.current_period_end = datetime.fromtimestamp(sd["current_period_end"], tz=timezone.utc)
    db.commit()
    logger.info("Subscription updated: user=%s plan=%s status=%s source=stripe", user.id, plan, status)


def _handle_subscription_deleted(stripe_sub, db: Session):
    """Downgrade to free when subscription is cancelled/expired."""
    sd = stripe_sub.to_dict() if hasattr(stripe_sub, 'to_dict') else stripe_sub
    customer_id = sd.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        return

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if sub:
        if sub.payment_source in ("crypto", "admin"):
            logger.info("Stripe subscription deleted but payment_source=%s, skipping downgrade for user=%s", sub.payment_source, user.id)
            return
        sub.plan = "free"
        sub.status = "cancelled"
        db.commit()
        logger.info("Subscription cancelled: user=%s -> free", user.id)


def _handle_payment_failed(invoice, db: Session):
    """Mark subscription as past_due on payment failure."""
    sd = invoice.to_dict() if hasattr(invoice, 'to_dict') else invoice
    customer_id = sd.get("customer")
    user = _find_user_by_customer(customer_id, db)
    if not user:
        return

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if sub:
        sub.status = "past_due"
        db.commit()
        logger.info("Payment failed: user=%s marked as past_due", user.id)
