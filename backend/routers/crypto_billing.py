"""
Crypto (USDT TRC-20) payment endpoints.

User flow:
  1. GET  /crypto/info          → wallet address + amount
  2. POST /crypto/submit        → user submits TX hash
  3. GET  /crypto/my-payments   → user's payment history

Admin flow:
  4. GET  /crypto/admin/pending → list pending payments
  5. POST /crypto/admin/{id}/confirm → verify on-chain, activate subscription
  6. POST /crypto/admin/{id}/reject  → reject with note
"""

import re
import html as html_mod
import logging
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Body
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel

from ..database import get_db
from ..auth import get_current_user, require_admin, check_not_demo
from ..models import User, CryptoPayment, Subscription
from ..config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/crypto", tags=["crypto"])

ANNUAL_PRICE_USDT = 129.0
ANNUAL_DURATION_DAYS = 365

# ─── Validation ────────────────────────────────────────────────────────────

_TX_HASH_RE = re.compile(r"^[a-fA-F0-9]{64}$")


def _validate_tx_hash(tx_hash: str) -> str:
    tx_hash = tx_hash.strip()
    if not _TX_HASH_RE.match(tx_hash):
        raise HTTPException(status_code=400, detail="Invalid TX hash format (expected 64 hex characters)")
    return tx_hash


# ─── User endpoints ───────────────────────────────────────────────────────

@router.get("/info")
def crypto_info(user: User = Depends(get_current_user)):
    """Return wallet address and amount for USDT payment."""
    if not settings.CRYPTO_WALLET_ADDRESS:
        raise HTTPException(status_code=503, detail="Crypto payments not configured")
    return {
        "wallet_address": settings.CRYPTO_WALLET_ADDRESS,
        "amount": ANNUAL_PRICE_USDT,
        "currency": "USDT",
        "network": "TRC-20",
        "plan": "pro",
        "duration": "12 months",
    }


class SubmitTxRequest(BaseModel):
    tx_hash: str


@router.post("/submit")
def submit_payment(
    body: SubmitTxRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """User submits a TX hash after sending USDT."""
    check_not_demo(user)

    tx_hash = _validate_tx_hash(body.tx_hash)

    # Rate limit: max 3 submissions per hour
    one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    recent = db.query(CryptoPayment).filter(
        CryptoPayment.user_id == user.id,
        CryptoPayment.created_at >= one_hour_ago,
    ).count()
    if recent >= 3:
        raise HTTPException(status_code=429, detail="Too many submissions. Try again later.")

    # Check duplicate TX hash
    existing = db.query(CryptoPayment).filter(CryptoPayment.tx_hash == tx_hash).first()
    if existing:
        raise HTTPException(status_code=409, detail="This TX hash has already been submitted")

    payment = CryptoPayment(
        user_id=user.id,
        amount=ANNUAL_PRICE_USDT,
        currency="USDT",
        network="TRC-20",
        tx_hash=tx_hash,
        plan="pro",
        plan_duration_days=ANNUAL_DURATION_DAYS,
    )
    db.add(payment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This TX hash has already been submitted")
    db.refresh(payment)

    # Send email notification to admin
    _notify_admin(user, payment)

    return {"id": payment.id, "status": "pending"}


@router.get("/my-payments")
def my_payments(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """User's crypto payment history."""
    payments = db.query(CryptoPayment).filter(
        CryptoPayment.user_id == user.id
    ).order_by(CryptoPayment.created_at.desc()).all()
    return [
        {
            "id": p.id,
            "amount": p.amount,
            "currency": p.currency,
            "tx_hash": p.tx_hash,
            "status": p.status,
            "admin_note": p.admin_note if p.status == "rejected" else None,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "confirmed_at": p.confirmed_at.isoformat() if p.confirmed_at else None,
        }
        for p in payments
    ]


# ─── Admin endpoints ──────────────────────────────────────────────────────

@router.get("/admin/pending")
def admin_pending(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all pending crypto payments."""
    payments = db.query(CryptoPayment).filter(
        CryptoPayment.status == "pending"
    ).order_by(CryptoPayment.created_at.asc()).all()
    return [
        {
            "id": p.id,
            "user_id": p.user_id,
            "username": p.user.username if p.user else None,
            "email": p.user.email if p.user else None,
            "amount": p.amount,
            "currency": p.currency,
            "network": p.network,
            "tx_hash": p.tx_hash,
            "plan": p.plan,
            "plan_duration_days": p.plan_duration_days,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in payments
    ]


@router.post("/admin/{payment_id}/confirm")
def admin_confirm(
    payment_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin confirms payment → activate subscription."""
    payment = db.query(CryptoPayment).filter(CryptoPayment.id == payment_id).first()
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status != "pending":
        raise HTTPException(status_code=400, detail=f"Payment is already {payment.status}")

    now = datetime.now(timezone.utc)
    payment.status = "confirmed"
    payment.confirmed_at = now

    # Activate subscription
    sub = db.query(Subscription).filter(Subscription.user_id == payment.user_id).first()
    if not sub:
        sub = Subscription(user_id=payment.user_id)
        db.add(sub)

    # Extend from existing period_end if still active (don't lose remaining days)
    base = now
    if sub.current_period_end:
        existing_end = sub.current_period_end
        if existing_end.tzinfo is None:
            existing_end = existing_end.replace(tzinfo=timezone.utc)
        if existing_end > now:
            base = existing_end

    sub.plan = payment.plan
    sub.status = "active"
    sub.current_period_start = now
    sub.current_period_end = base + timedelta(days=payment.plan_duration_days)
    sub.payment_source = "crypto"

    # Commit plan activation FIRST — so if Stripe cancel fails, plan is still active
    db.commit()

    # Cancel active Stripe subscription if exists (prevent double billing)
    stripe_cancelled = False
    user = db.query(User).filter(User.id == payment.user_id).first()
    if user and user.stripe_customer_id:
        stripe_cancelled = _cancel_stripe_subscription(user.stripe_customer_id)
    logger.info("Crypto payment %d confirmed for user %d — %s plan until %s (stripe_cancelled=%s)",
                payment.id, payment.user_id, sub.plan, sub.current_period_end, stripe_cancelled)

    # Notify user via email
    if user:
        _notify_user_confirmed(user, sub, stripe_cancelled)

    # Начислить комиссию партнёру (если у юзера есть referrer)
    if user and user.referrer_id:
        try:
            from .stripe_billing import award_partner_commission
            award_partner_commission(
                db,
                referral_user=user,
                amount_paid_usd=float(payment.amount),
                charge_id=f"crypto:{payment.id}",
                payment_type="crypto",
            )
        except Exception as e:
            logger.warning("Partner commission award failed for crypto payment %s: %s", payment.id, e)

    return {
        "status": "confirmed",
        "plan": sub.plan,
        "until": sub.current_period_end.isoformat(),
        "stripe_cancelled": stripe_cancelled,
    }


class RejectRequest(BaseModel):
    note: str = ""


@router.post("/admin/{payment_id}/reject")
def admin_reject(
    payment_id: int,
    body: RejectRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin rejects payment."""
    payment = db.query(CryptoPayment).filter(CryptoPayment.id == payment_id).first()
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status != "pending":
        raise HTTPException(status_code=400, detail=f"Payment is already {payment.status}")

    payment.status = "rejected"
    payment.admin_note = body.note or None
    db.commit()
    return {"status": "rejected"}


# ─── Email notification ───────────────────────────────────────────────────

def _notify_admin(user: User, payment: CryptoPayment):
    """Send email to admin about new pending crypto payment."""
    notify_email = settings.CRYPTO_NOTIFY_EMAIL
    if not notify_email or not settings.SMTP_EMAIL or not settings.SMTP_PASSWORD:
        logger.warning("Crypto payment notification skipped — SMTP or CRYPTO_NOTIFY_EMAIL not configured")
        return

    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart

    safe_name = html_mod.escape(user.username)
    safe_email = html_mod.escape(user.email)
    subject = f"New USDT payment — @{user.username} ({payment.amount} USDT)"
    html = f"""
    <div style="font-family:sans-serif;max-width:500px;margin:0 auto;padding:20px">
      <h2 style="color:#8b5cf6">New Crypto Payment</h2>
      <table style="width:100%;border-collapse:collapse">
        <tr><td style="padding:6px 0;color:#888">User</td><td style="padding:6px 0"><strong>@{safe_name}</strong> ({safe_email})</td></tr>
        <tr><td style="padding:6px 0;color:#888">Amount</td><td style="padding:6px 0"><strong>{payment.amount} {payment.currency}</strong> ({payment.network})</td></tr>
        <tr><td style="padding:6px 0;color:#888">TX Hash</td><td style="padding:6px 0;word-break:break-all"><code>{payment.tx_hash}</code></td></tr>
        <tr><td style="padding:6px 0;color:#888">Plan</td><td style="padding:6px 0">{payment.plan} ({payment.plan_duration_days} days)</td></tr>
      </table>
      <p style="margin-top:16px">
        <a href="https://tronscan.org/#/transaction/{payment.tx_hash}"
           style="display:inline-block;padding:10px 20px;background:#8b5cf6;color:#fff;text-decoration:none;border-radius:8px">
          Verify on TRONSCAN
        </a>
      </p>
      <p style="color:#888;font-size:12px;margin-top:16px">Confirm or reject in DnevnikTrade Admin Panel.</p>
    </div>
    """

    try:
        # From header uses SMTP_FROM (info@dnevnik.trade) if set; Gmail
        # SMTP_EMAIL is just the login used for auth.
        from_addr = settings.SMTP_FROM or settings.SMTP_EMAIL
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"DnevnikTrade <{from_addr}>"
        msg["To"] = notify_email
        msg.attach(MIMEText(html, "html"))

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
            server.starttls()
            server.login(settings.SMTP_EMAIL, settings.SMTP_PASSWORD)
            server.sendmail(from_addr, notify_email, msg.as_string())
        logger.info("Crypto payment notification sent to %s", notify_email)
    except Exception as e:
        logger.warning("Failed to send crypto payment notification: %s", e)


def _cancel_stripe_subscription(customer_id: str) -> bool:
    """Cancel all active Stripe subscriptions for a customer."""
    if not settings.STRIPE_SECRET_KEY:
        return False
    try:
        import stripe
        stripe.api_key = settings.STRIPE_SECRET_KEY
        subs = stripe.Subscription.list(customer=customer_id, status="active", limit=10)
        cancelled = False
        for s in subs.get("data", []):
            stripe.Subscription.cancel(s["id"])
            logger.info("Cancelled Stripe subscription %s for customer %s", s["id"], customer_id)
            cancelled = True
        return cancelled
    except Exception as e:
        logger.warning("Failed to cancel Stripe subscription for %s: %s", customer_id, e)
        return False


def _notify_user_confirmed(user: User, sub: Subscription, stripe_cancelled: bool):
    """Send email to user confirming their crypto payment was approved."""
    if not settings.SMTP_EMAIL or not settings.SMTP_PASSWORD:
        return

    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart

    end_date = sub.current_period_end.strftime("%d.%m.%Y") if sub.current_period_end else "—"
    stripe_note = ""
    if stripe_cancelled:
        stripe_note = """
        <tr><td colspan="2" style="padding:12px 0;color:#f59e0b;font-size:13px">
          ⚠️ Your previous Stripe subscription has been automatically cancelled to avoid double billing.
        </td></tr>"""

    html = f"""
    <div style="font-family:sans-serif;max-width:500px;margin:0 auto;padding:20px">
      <h2 style="color:#22c55e">✓ Payment Confirmed</h2>
      <p>Hi @{html_mod.escape(user.username)}, your USDT payment has been verified and your plan is now active!</p>
      <table style="width:100%;border-collapse:collapse">
        <tr><td style="padding:6px 0;color:#888">Plan</td><td style="padding:6px 0"><strong>{sub.plan.upper()}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#888">Active until</td><td style="padding:6px 0"><strong>{end_date}</strong></td></tr>
        {stripe_note}
      </table>
      <p style="margin-top:16px;color:#888;font-size:12px">Thank you for your support!</p>
    </div>
    """

    try:
        # From header uses SMTP_FROM (info@dnevnik.trade) if set; Gmail
        # SMTP_EMAIL is just the login used for auth.
        from_addr = settings.SMTP_FROM or settings.SMTP_EMAIL
        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"Payment confirmed — {sub.plan.upper()} until {end_date}"
        msg["From"] = f"DnevnikTrade <{from_addr}>"
        msg["To"] = user.email
        msg.attach(MIMEText(html, "html"))

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
            server.starttls()
            server.login(settings.SMTP_EMAIL, settings.SMTP_PASSWORD)
            server.sendmail(from_addr, user.email, msg.as_string())
        logger.info("Confirmation email sent to %s", user.email)
    except Exception as e:
        logger.warning("Failed to send confirmation email to %s: %s", user.email, e)
