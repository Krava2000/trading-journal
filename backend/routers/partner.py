"""Partner router — кабинет партнёра.

Эндпоинты под /api/partner. Все требуют `is_partner=True` (демо-юзер
исключён). Реализует lazy-promotion статусов pending→approved при каждом
обращении партнёра — фоновый воркер дублирует это раз в час, но lazy
гарантирует свежесть UI.
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import User, Subscription, PartnerCommission, PartnerPayout
from ..schemas import (
    PartnerStatsOut, ReferralOut, PartnerCommissionOut,
    PartnerPayoutOut, PartnerPayoutCreate,
    PaginatedCommissionsOut, PaginatedReferralsOut,
)
from ..auth import get_current_user, DEMO_USERNAMES

router = APIRouter(prefix="/partner", tags=["partner"])


def _require_partner(user: User = Depends(get_current_user)) -> User:
    if user.username in DEMO_USERNAMES:
        raise HTTPException(status_code=403, detail="Demo user cannot use partner program")
    if not user.is_partner:
        raise HTTPException(status_code=403, detail="Not a partner")
    return user


def _mask_email(email: str) -> str:
    """j***@gmail.com — оставляем первый символ + домен."""
    if not email or "@" not in email:
        return "***"
    local, _, domain = email.partition("@")
    if not local:
        return f"***@{domain}"
    if len(local) == 1:
        return f"{local}***@{domain}"
    return f"{local[0]}***@{domain}"


def _promote_pending(db: Session, partner_id: int) -> None:
    """pending→approved для всех записей партнёра, у которых approve_at прошёл.

    Не коммитит — caller отвечает за commit. Это сохраняет invariant
    «один HTTP-запрос = одна DB-транзакция»."""
    now = datetime.now(timezone.utc)
    db.query(PartnerCommission).filter(
        PartnerCommission.partner_user_id == partner_id,
        PartnerCommission.status == "pending",
        PartnerCommission.approve_at <= now,
    ).update({PartnerCommission.status: "approved"}, synchronize_session=False)


def _balances(db: Session, partner_id: int) -> dict:
    """Возвращает суммы по статусам комиссий партнёра."""
    rows = (
        db.query(PartnerCommission.status, func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0))
        .filter(PartnerCommission.partner_user_id == partner_id)
        .group_by(PartnerCommission.status)
        .all()
    )
    by_status = {s: float(amt) for s, amt in rows}
    # available = approved без payout_id
    available = (
        db.query(func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0))
        .filter(
            PartnerCommission.partner_user_id == partner_id,
            PartnerCommission.status == "approved",
            PartnerCommission.payout_id.is_(None),
        )
        .scalar()
    ) or 0.0
    return {
        "pending": by_status.get("pending", 0.0),
        "approved": by_status.get("approved", 0.0),
        "paid": by_status.get("paid", 0.0),
        "cancelled": by_status.get("cancelled", 0.0),
        "available": float(available),
    }


@router.get("/me", response_model=PartnerStatsOut)
def partner_me(user: User = Depends(_require_partner), db: Session = Depends(get_db)):
    _promote_pending(db, user.id)
    db.commit()

    bal = _balances(db, user.id)
    total_earned = bal["approved"] + bal["paid"]  # cancelled и pending не считаем

    referrals_count = db.query(User).filter(User.referrer_id == user.id).count()
    paid_referrals_count = (
        db.query(User)
        .join(Subscription, Subscription.user_id == User.id)
        .filter(User.referrer_id == user.id, Subscription.plan != "free", Subscription.status == "active")
        .count()
    )

    referral_link = f"{settings.APP_URL}/?ref={user.referral_code}" if user.referral_code else None

    # Ближайшая дата перехода pending → approved
    next_approve_at = (
        db.query(func.min(PartnerCommission.approve_at))
        .filter(
            PartnerCommission.partner_user_id == user.id,
            PartnerCommission.status == "pending",
        )
        .scalar()
    )

    return PartnerStatsOut(
        referral_code=user.referral_code,
        referral_link=referral_link,
        commission_percent=user.commission_percent,
        total_earned=round(total_earned, 2),
        available=round(bal["available"], 2),
        pending_amount=round(bal["pending"], 2),
        paid_out=round(bal["paid"], 2),
        cancelled_amount=round(bal["cancelled"], 2),
        referrals_count=referrals_count,
        paid_referrals_count=paid_referrals_count,
        next_approve_at=next_approve_at,
    )


@router.get("/referrals", response_model=PaginatedReferralsOut)
def list_referrals(
    offset: int = 0,
    limit: int = 50,
    user: User = Depends(_require_partner),
    db: Session = Depends(get_db),
):
    limit = max(1, min(limit, 200))
    total = db.query(User).filter(User.referrer_id == user.id).count()
    referrals = (
        db.query(User)
        .filter(User.referrer_id == user.id)
        .order_by(User.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    sub_map = {
        s.user_id: s
        for s in db.query(Subscription).filter(Subscription.user_id.in_([r.id for r in referrals])).all()
    } if referrals else {}

    items: list[ReferralOut] = []
    for r in referrals:
        sub = sub_map.get(r.id)
        active = bool(sub and sub.plan != "free" and sub.status == "active")
        items.append(ReferralOut(
            id=r.id,
            masked_email=_mask_email(r.email),
            username=r.username,
            registered_at=r.created_at,
            has_active_subscription=active,
        ))
    return PaginatedReferralsOut(items=items, total=total, offset=offset, limit=limit)


@router.get("/commissions", response_model=PaginatedCommissionsOut)
def list_commissions(
    status: Optional[str] = None,
    offset: int = 0,
    limit: int = 50,
    user: User = Depends(_require_partner),
    db: Session = Depends(get_db),
):
    limit = max(1, min(limit, 200))
    query = db.query(PartnerCommission).filter(PartnerCommission.partner_user_id == user.id)
    if status:
        if status not in ("pending", "approved", "cancelled", "paid"):
            raise HTTPException(status_code=400, detail="Invalid status")
        query = query.filter(PartnerCommission.status == status)
    total = query.count()
    commissions = query.order_by(PartnerCommission.created_at.desc()).offset(offset).limit(limit).all()

    referral_ids = {c.referral_user_id for c in commissions}
    users_map = {u.id: u for u in db.query(User).filter(User.id.in_(referral_ids)).all()} if referral_ids else {}

    items: list[PartnerCommissionOut] = []
    for c in commissions:
        ref = users_map.get(c.referral_user_id)
        items.append(PartnerCommissionOut(
            id=c.id,
            referral_username=ref.username if ref else f"user#{c.referral_user_id}",
            amount_paid=c.amount_paid,
            commission_amount=c.commission_amount,
            commission_percent_snapshot=c.commission_percent_snapshot,
            payment_type=c.payment_type,
            status=c.status,
            created_at=c.created_at,
            approve_at=c.approve_at,
            refunded_at=c.refunded_at,
            paid_at=c.paid_at,
        ))
    return PaginatedCommissionsOut(items=items, total=total, offset=offset, limit=limit)


@router.get("/payouts", response_model=list[PartnerPayoutOut])
def list_payouts(user: User = Depends(_require_partner), db: Session = Depends(get_db)):
    payouts = (
        db.query(PartnerPayout)
        .filter(PartnerPayout.partner_user_id == user.id)
        .order_by(PartnerPayout.requested_at.desc())
        .all()
    )
    return payouts


@router.post("/payouts", response_model=PartnerPayoutOut)
def request_payout(
    data: PartnerPayoutCreate,
    user: User = Depends(_require_partner),
    db: Session = Depends(get_db),
):
    """Создать запрос на выплату. Lazy-promotion, проверки баланса.

    Защита от двойного pending (concurrent submit) — partial unique index
    `uq_one_pending_payout` на (partner_user_id) WHERE status='pending'.
    Проверка существующего pending остаётся как fast-path для понятной 400.
    """
    # Коммитим promotion отдельно — иначе при IntegrityError на insert
    # rollback откатит и promoted-комиссии в pending обратно.
    _promote_pending(db, user.id)
    db.commit()

    existing = (
        db.query(PartnerPayout)
        .filter(PartnerPayout.partner_user_id == user.id, PartnerPayout.status == "pending")
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="You already have a pending payout request")

    available = _balances(db, user.id)["available"]
    if data.amount > available + 0.01:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient balance: requested {data.amount:.2f}, available {available:.2f}",
        )

    payout = PartnerPayout(
        partner_user_id=user.id,
        amount=round(data.amount, 2),
        method=data.method,
        payout_details=data.payout_details.strip(),
    )
    db.add(payout)
    try:
        db.commit()
    except IntegrityError:
        # Race: другой одновременный запрос успел создать pending.
        # UNIQUE-индекс отбил — отвечаем тем же 400, что и fast-path.
        db.rollback()
        raise HTTPException(status_code=400, detail="You already have a pending payout request")
    db.refresh(payout)
    return payout


