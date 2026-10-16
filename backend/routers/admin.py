import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import (
    User, Account, Trade, TradeImage, FeatureRequest, Subscription,
    SupportTicket, TicketMessage,
    PartnerCommission, PartnerPayout, UserActiveDay,
)
from ..schemas import (
    UserAdminOut, UserAdminUpdate, SubscriptionUpdate, TicketMessageCreate,
    PartnerPayoutAdminUpdate, PartnerPayoutAdminOut,
)
from ..auth import require_admin, DEMO_USERNAMES
from ..ws_manager import notify_user_sync
from .tickets import admin_unread_clause, is_admin_unread
from ..text_budget import text_bytes_by_user

logger = logging.getLogger(__name__)


_REFERRAL_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # без 0/O/1/I/L


def _generate_referral_code(db: Session, length: int = 8) -> str:
    """Сгенерировать уникальный реферальный код. До 5 ретраев при коллизии."""
    for _ in range(5):
        code = "".join(secrets.choice(_REFERRAL_ALPHABET) for _ in range(length))
        if not db.query(User).filter(User.referral_code == code).first():
            return code
    # Fallback: расширяем длину
    return "".join(secrets.choice(_REFERRAL_ALPHABET) for _ in range(length + 4))


def _is_demo_user(user: User) -> bool:
    return user.username in DEMO_USERNAMES

UPLOADS_DIR = Path(__file__).parent.parent / "uploads"
JOURNAL_DIR = UPLOADS_DIR / "journal"

_storage_cache: dict | None = None
_storage_cache_time: float = 0
STORAGE_CACHE_TTL = 300  # 5 minutes

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats/active-users")
def get_active_users_series(
    days: int = 14,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Daily unique users online over the last ``days`` days.

    "Active" = the user touched any authenticated endpoint that UTC day —
    one `UserActiveDay` row per (user, day), written by `get_current_user`.
    Demo accounts are excluded: shared logins, and the reseed daemon touches
    their data on a schedule no real user sees. Missing days are filled with
    0 so the frontend chart has a dense x-axis.
    """
    days = max(1, min(days, 60))
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=days - 1)

    # count(id) per date == distinct users that day: the unique
    # (user_id, date) index guarantees one row per user per day.
    rows = (
        db.query(UserActiveDay.date, func.count(UserActiveDay.id))
        .join(User, User.id == UserActiveDay.user_id)
        .filter(
            UserActiveDay.date >= start,
            UserActiveDay.date <= end,
            User.username.notin_(DEMO_USERNAMES),
        )
        .group_by(UserActiveDay.date)
        .all()
    )
    by_date = {d.isoformat(): int(c) for d, c in rows}
    series = [
        {"date": (start + timedelta(days=i)).isoformat(),
         "count": by_date.get((start + timedelta(days=i)).isoformat(), 0)}
        for i in range(days)
    ]
    return {"series": series, "days": days}


@router.get("/stats/demo-logins-today")
def demo_logins_today(admin: User = Depends(require_admin)):
    """Count of successful /auth/demo hits since 00:00 UTC today.
    Backed by backend/demo_counters.json so it survives restarts."""
    from .. import demo_counter
    return {"count": demo_counter.today_count()}


@router.get("/stats")
def get_stats(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = now - timedelta(days=7)
    month_ago = now - timedelta(days=30)

    total_users = db.query(User).count()
    verified_users = db.query(User).filter(User.is_verified == True).count()
    active_7d = db.query(User).filter(User.created_at >= week_ago).count()
    active_30d = db.query(User).filter(User.created_at >= month_ago).count()
    total_accounts = db.query(Account).count()
    total_trades = db.query(Trade).count()
    open_tickets = db.query(SupportTicket).filter(SupportTicket.status.in_(["open", "in_progress"])).count()
    total_tickets = db.query(SupportTicket).count()
    new_today = db.query(User).filter(User.created_at >= today_start).count()
    new_week = db.query(User).filter(User.created_at >= week_ago).count()
    new_month = db.query(User).filter(User.created_at >= month_ago).count()

    return {
        "total_users": total_users,
        "verified_users": verified_users,
        "active_last_7d": active_7d,
        "active_last_30d": active_30d,
        "users_by_plan": {
            "free": total_users - db.query(Subscription).filter(Subscription.plan == "pro").count(),
            "pro": db.query(Subscription).filter(Subscription.plan == "pro").count(),
        },
        "total_accounts": total_accounts,
        "total_trades": total_trades,
        "new_users_today": new_today,
        "new_users_this_week": new_week,
        "new_users_this_month": new_month,
        "open_tickets": open_tickets,
        "total_tickets": total_tickets,
    }


_SORTABLE_USER_COLUMNS = {
    "created_at": User.created_at,
    "last_activity_at": User.last_activity_at,
}


@router.get("/users")
def list_users(
    page: int = 1,
    page_size: int = 20,
    search: str = "",
    sort: str = "created_at",
    sort_dir: str = "desc",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(User)
    if search:
        query = query.filter(
            (User.username.ilike(f"%{search}%")) |
            (User.email.ilike(f"%{search}%"))
        )
    total = query.count()
    # Sort column is whitelisted; unknown values fall back to created_at so a
    # bad query string can't 500 the admin page. NULLs go last regardless of
    # direction — a user who never logged in shouldn't outrank one who did.
    if sort == "active_days":
        # Sortable via an outer-joined COUNT subquery so paging stays correct
        # across users with zero recorded days (they show NULL from the join
        # and sort last via nullslast).
        active_days_subq = (
            db.query(
                UserActiveDay.user_id.label("uid"),
                func.count(UserActiveDay.id).label("cnt"),
            ).group_by(UserActiveDay.user_id).subquery()
        )
        query = query.outerjoin(active_days_subq, active_days_subq.c.uid == User.id)
        sort_col = active_days_subq.c.cnt
    elif sort == "source":
        # payment_source lives on Subscription, which is unique per user
        # (models.py), so a plain outer join can't multiply rows — no subquery.
        query = query.outerjoin(Subscription, Subscription.user_id == User.id)
        src = Subscription.payment_source
        # Rank by "did the user actually pay us": paying sources (stripe, crypto)
        # rank highest so the default desc click surfaces paying users first;
        # admin-granted pro and free/no-source users fall below (asc inverts it).
        # A new paying source must be added here, else it ranks as free. NULL / no
        # subscription falls through to else_ → bucket 1, never a SQL NULL, so the
        # shared nullslast() below is a no-op for this branch (intended).
        sort_col = case(
            (src == "stripe", 4),
            (src == "crypto", 3),
            (src == "admin", 2),
            else_=1,  # NULL / no subscription / unknown source → lowest
        )
    else:
        sort_col = _SORTABLE_USER_COLUMNS.get(sort, User.created_at)
    order = sort_col.desc() if sort_dir != "asc" else sort_col.asc()
    # A unique final tiebreak (User.id) keeps pagination deterministic for every
    # sort: low-cardinality keys — active_days counts, the ~4 source buckets —
    # otherwise let rows tied within a bucket shuffle between page fetches, so a
    # row could repeat on two pages or be skipped entirely.
    users = (
        query.order_by(order.nullslast(), User.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    if not users:
        return {"items": [], "total": total, "page": page, "pages": 0}

    # Batch fetch to avoid N+1 queries (was: 3 queries per user in loop)
    user_ids = [u.id for u in users]

    # All accounts for these users in one query. Ordered so each user's
    # platform badges render in a stable order across refreshes.
    all_accounts = db.query(Account).filter(Account.user_id.in_(user_ids)).order_by(Account.id.asc()).all()
    accounts_by_user: dict[int, list] = {uid: [] for uid in user_ids}
    for a in all_accounts:
        accounts_by_user[a.user_id].append(a)

    # Trade counts per user in one query
    trade_counts = (
        db.query(Account.user_id, func.count(Trade.id))
        .join(Trade, Trade.account_id == Account.id)
        .filter(Account.user_id.in_(user_ids))
        .group_by(Account.user_id)
        .all()
    )
    trade_count_by_user = {uid: cnt for uid, cnt in trade_counts}

    # All subscriptions for these users in one query
    all_subs = db.query(Subscription).filter(Subscription.user_id.in_(user_ids)).all()
    sub_by_user = {s.user_id: s for s in all_subs}

    # Distinct active-day counts per user. Zero for users who haven't hit any
    # authenticated endpoint since the feature rolled out.
    active_day_counts = (
        db.query(UserActiveDay.user_id, func.count(UserActiveDay.id))
        .filter(UserActiveDay.user_id.in_(user_ids))
        .group_by(UserActiveDay.user_id)
        .all()
    )
    active_days_by_user = {uid: cnt for uid, cnt in active_day_counts}

    items = []
    for u in users:
        accs = accounts_by_user.get(u.id, [])
        trade_count = trade_count_by_user.get(u.id, 0)
        sub = sub_by_user.get(u.id)
        d = UserAdminOut.model_validate(u).model_dump()
        d["account_count"] = len(accs)
        # Platform breakdown so the admin table can show badges rather than
        # just a bare count. Detection mirrors the rules used in the regular
        # accounts UI (keys present → connected to that platform).
        platforms = []
        for a in accs:
            if a.is_backtest:
                # Backtest is a workspace mode, not a broker — surface it
                # as its own badge so the admin doesn't think the user has
                # a "manual" account when it's actually a replay session.
                platforms.append("backtest")
            elif a.mt5_login:
                platforms.append("mt5")
            elif a.binance_api_key:
                platforms.append("binance")
            elif a.bybit_api_key:
                platforms.append("bybit")
            elif a.ctrader_account_id:
                platforms.append("ctrader")
            else:
                platforms.append("manual")
        d["account_platforms"] = platforms
        d["trade_count"] = trade_count
        d["active_days"] = active_days_by_user.get(u.id, 0)
        d["plan"] = sub.plan if sub else "free"
        d["plan_start"] = sub.current_period_start.isoformat() if sub and sub.current_period_start else None
        d["plan_end"] = sub.current_period_end.isoformat() if sub and sub.current_period_end else None
        d["manual_override"] = sub.manual_override if sub else False
        d["payment_source"] = sub.payment_source if sub else None
        items.append(d)

    return {
        "items": items,
        "total": total,
        "page": page,
        "pages": (total + page_size - 1) // page_size,
    }


@router.get("/users/{user_id}")
def get_user(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    accounts = db.query(Account).filter(Account.user_id == user.id).all()
    # Refresh manual/backtest balances from trade P&L (sync accounts already
    # have current_balance kept up to date by their sync engines).
    from .accounts import _recompute_manual_balance
    for acc in accounts:
        _recompute_manual_balance(db, acc)
    trade_count = db.query(Trade).join(Account).filter(Account.user_id == user.id).count()

    result = UserAdminOut.model_validate(user)
    result.trade_count = trade_count
    result.account_count = len(accounts)

    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()

    payload = {
        **result.model_dump(),
        "accounts": [{"id": a.id, "name": a.name, "account_type": a.account_type, "is_backtest": a.is_backtest, "initial_balance": a.initial_balance, "current_balance": a.current_balance, "trade_count": len(a.trades)} for a in accounts],
        "subscription": {"plan": sub.plan, "status": sub.status} if sub else {"plan": "free", "status": "active"},
    }

    if user.is_partner:
        referrals_count = db.query(User).filter(User.referrer_id == user.id).count()
        total_earned = db.query(func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0)).filter(
            PartnerCommission.partner_user_id == user.id,
            PartnerCommission.status.in_(("approved", "paid")),
        ).scalar() or 0.0
        payload["partner"] = {
            "referral_code": user.referral_code,
            "referral_link": f"{settings.APP_URL}/?ref={user.referral_code}" if user.referral_code else None,
            "commission_percent": user.commission_percent,
            "referrals_count": referrals_count,
            "total_earned": float(total_earned),
        }
    return payload


@router.patch("/users/{user_id}")
def update_user(user_id: int, data: UserAdminUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    updates = data.model_dump(exclude_unset=True)

    # Защита от выдачи партнёрки/админки демо-юзеру: демо-сессию получает любой
    # посетитель, так что is_admin на нём = админка для всего интернета.
    if _is_demo_user(user):
        if updates.get("is_partner") is True:
            raise HTTPException(status_code=400, detail="Cannot make demo user a partner")
        if updates.get("is_admin") is True:
            raise HTTPException(status_code=400, detail="Cannot make demo user an admin")

    was_partner = user.is_partner
    was_active = user.is_active
    for field, value in updates.items():
        setattr(user, field, value)

    # Deactivation must take effect immediately: get_current_user rejects
    # inactive users, and stamping password_changed_at kills every token minted
    # before this moment even after a later re-activation (fresh login required).
    if was_active and updates.get("is_active") is False:
        user.password_changed_at = datetime.now(timezone.utc)

    # Сгенерировать referral_code при первом включении партнёрства
    if user.is_partner and not user.referral_code:
        user.referral_code = _generate_referral_code(db)

    db.commit()
    db.refresh(user)

    # Если is_partner поменялся — фронт должен перечитать /auth/me
    if "is_partner" in updates and updates["is_partner"] != was_partner:
        notify_user_sync(user.id, {"type": "update", "resource": "auth"})

    return UserAdminOut.model_validate(user)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    from .. import upload_cleanup
    from ..user_deletion import purge_user
    user_id = user.id
    trade_image_files = purge_user(db, user)
    db.commit()
    upload_cleanup.remove_files(trade_image_files)
    upload_cleanup.purge_user_journal_images(user_id)


@router.get("/feature-requests")
def list_feature_requests(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    frs = db.query(FeatureRequest).order_by(FeatureRequest.created_at.desc()).all()
    return [{
        "id": fr.id,
        "user_id": fr.user_id,
        "username": fr.user.username if fr.user else None,
        "title": fr.title,
        "description": fr.description,
        "status": fr.status,
        "created_at": fr.created_at.isoformat() if fr.created_at else None,
    } for fr in frs]


@router.patch("/feature-requests/{fr_id}")
def update_feature_request(fr_id: int, data: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    fr = db.query(FeatureRequest).filter(FeatureRequest.id == fr_id).first()
    if not fr:
        raise HTTPException(status_code=404, detail="Not found")
    if "status" in data:
        fr.status = data["status"]
    db.commit()
    db.refresh(fr)
    return {"id": fr.id, "title": fr.title, "status": fr.status}


@router.delete("/feature-requests/{fr_id}", status_code=204)
def delete_feature_request(fr_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    fr = db.query(FeatureRequest).filter(FeatureRequest.id == fr_id).first()
    if not fr:
        raise HTTPException(status_code=404, detail="Not found")
    db.delete(fr)
    db.commit()


@router.get("/subscriptions")
def list_subscriptions(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    subs = db.query(Subscription).all()
    return [{
        "id": s.id,
        "user_id": s.user_id,
        "username": s.user.username if s.user else None,
        "email": s.user.email if s.user else None,
        "plan": s.plan,
        "status": s.status,
        "current_period_end": s.current_period_end.isoformat() if s.current_period_end else None,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    } for s in subs]


@router.patch("/subscriptions/{user_id}")
def update_subscription(user_id: int, data: SubscriptionUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
    if not sub:
        # Create subscription if missing
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        sub = Subscription(user_id=user_id, plan="free", status="active")
        db.add(sub)
        db.commit()
        db.refresh(sub)

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(sub, field, value)
    sub.payment_source = "admin"
    db.commit()
    db.refresh(sub)
    return {
        "id": sub.id,
        "user_id": sub.user_id,
        "plan": sub.plan,
        "status": sub.status,
    }


# ─── Partner payouts (Admin) ────────────────────────────────────────────────

@router.get("/payouts", response_model=list[PartnerPayoutAdminOut])
def list_payouts(
    status: str = "",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Запросы партнёров на вывод. status пуст = все, иначе фильтр по статусу."""
    query = db.query(PartnerPayout).order_by(PartnerPayout.requested_at.desc())
    if status:
        if status not in ("pending", "paid", "rejected"):
            raise HTTPException(status_code=400, detail="Invalid status filter")
        query = query.filter(PartnerPayout.status == status)
    payouts = query.all()
    user_ids = {p.partner_user_id for p in payouts}
    users_map = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    result: list[PartnerPayoutAdminOut] = []
    for p in payouts:
        u = users_map.get(p.partner_user_id)
        result.append(PartnerPayoutAdminOut(
            id=p.id,
            partner_user_id=p.partner_user_id,
            partner_username=u.username if u else "",
            partner_email=u.email if u else "",
            amount=p.amount,
            method=p.method,
            payout_details=p.payout_details,
            status=p.status,
            requested_at=p.requested_at,
            processed_at=p.processed_at,
            admin_note=p.admin_note,
        ))
    return result


@router.patch("/payouts/{payout_id}")
def update_payout(
    payout_id: int,
    data: PartnerPayoutAdminUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Пометить запрос как paid (списать соответствующую сумму с approved
    комиссий) или rejected.

    `with_for_update()` сериализует concurrent клики Mark Paid: второй вызов
    дождётся коммита первого и увидит уже не-pending статус → 400. Без этого
    в REPEATABLE READ изоляции возможно двойное списание комиссий.
    SQLite игнорирует FOR UPDATE — там single-writer защищён сам по себе.
    """
    payout = (
        db.query(PartnerPayout)
        .filter(PartnerPayout.id == payout_id)
        .with_for_update()
        .first()
    )
    if not payout:
        raise HTTPException(status_code=404, detail="Payout not found")
    if payout.status != "pending":
        raise HTTPException(status_code=400, detail=f"Payout already {payout.status}")

    if data.status == "rejected":
        payout.status = "rejected"
        payout.admin_note = data.admin_note
        payout.processed_at = datetime.now(timezone.utc)
        db.commit()
        notify_user_sync(payout.partner_user_id, {"type": "update", "resource": "partner"})
        return {"id": payout.id, "status": payout.status}

    # status == "paid": списываем approved-комиссии ровно на payout.amount.
    # Целые комиссии берём FIFO, пока очередная не превысит цель; такую граничную
    # комиссию СПЛИТим (платим остаток до цели, переплату оставляем approved-
    # комиссией). Раньше граничная комиссия списывалась целиком — переплата сверх
    # суммы выплаты молча сгорала, партнёр терял заработанное.
    target = round(payout.amount, 2)
    tolerance = 0.01
    eps = tolerance / 2
    approved = (
        db.query(PartnerCommission)
        .filter(
            PartnerCommission.partner_user_id == payout.partner_user_id,
            PartnerCommission.status == "approved",
            PartnerCommission.payout_id.is_(None),
        )
        .order_by(PartnerCommission.created_at.asc())
        .all()
    )
    available = round(sum(c.commission_amount for c in approved), 2)
    if available + tolerance < target:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient approved balance: {available:.2f} < {target:.2f}",
        )

    now = datetime.now(timezone.utc)
    accumulated = 0.0
    covered = 0
    for c in approved:
        remaining = round(target - accumulated, 2)
        if remaining <= eps:
            break
        if c.commission_amount <= remaining + eps:
            # целая комиссия укладывается в остаток выплаты
            c.status = "paid"
            c.paid_at = now
            c.payout_id = payout.id
            accumulated += c.commission_amount
            covered += 1
        else:
            # граничная комиссия превышает остаток — сплитим: платим `remaining`,
            # переплату оставляем новой approved-комиссией для следующей выплаты.
            portion = round(remaining, 2)
            overshoot = round(c.commission_amount - portion, 2)
            db.add(PartnerCommission(
                partner_user_id=c.partner_user_id,
                referral_user_id=c.referral_user_id,
                stripe_charge_id=f"{c.stripe_charge_id}:split:{payout.id}",
                payment_type=c.payment_type,
                amount_paid=c.amount_paid,
                commission_amount=overshoot,
                commission_percent_snapshot=c.commission_percent_snapshot,
                status="approved",
                created_at=c.created_at,
                approve_at=c.approve_at,
            ))
            c.commission_amount = portion
            c.status = "paid"
            c.paid_at = now
            c.payout_id = payout.id
            accumulated += portion
            covered += 1
            break

    payout.status = "paid"
    payout.processed_at = now
    payout.admin_note = data.admin_note
    db.commit()
    notify_user_sync(payout.partner_user_id, {"type": "update", "resource": "partner"})
    return {"id": payout.id, "status": payout.status, "covered_commissions": covered}


# ─── Support Tickets (Admin) ────────────────────────────────────────────────

@router.get("/tickets")
def list_tickets(
    status: str = "",
    category: str = "",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(SupportTicket).order_by(SupportTicket.created_at.desc())
    if status:
        query = query.filter(SupportTicket.status == status)
    if category:
        query = query.filter(SupportTicket.category == category)
    tickets = query.all()
    result = []
    for t in tickets:
        msgs = t.messages
        result.append({
            "id": t.id,
            "user_id": t.user_id,
            "username": t.user.username if t.user else None,
            "subject": t.subject,
            "category": t.category or "support",
            "status": t.status,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            "message_count": len(msgs),
            "last_message": msgs[-1].body[:100] if msgs else None,
            "unread": is_admin_unread(t),
        })
    return result


@router.get("/tickets/unread-count")
def tickets_unread_count(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Tickets with a user message no admin has seen yet, per category.
    Declared before /tickets/{ticket_id} so the path isn't parsed as an id."""
    rows = (
        db.query(SupportTicket.category, func.count(SupportTicket.id))
        .filter(admin_unread_clause())
        .group_by(SupportTicket.category)
        .all()
    )
    counts = {"support": 0, "feature": 0}
    for category, n in rows:
        key = category or "support"
        counts[key] = counts.get(key, 0) + n
    return {**counts, "total": sum(counts.values())}


@router.get("/tickets/{ticket_id}")
def get_ticket_detail(ticket_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    ticket.admin_read_at = datetime.now(timezone.utc)
    db.commit()
    return {
        "id": ticket.id,
        "user_id": ticket.user_id,
        "username": ticket.user.username if ticket.user else None,
        "subject": ticket.subject,
        "category": ticket.category or "support",
        "status": ticket.status,
        "created_at": ticket.created_at.isoformat() if ticket.created_at else None,
        "updated_at": ticket.updated_at.isoformat() if ticket.updated_at else None,
        "messages": [{
            "id": m.id,
            "ticket_id": m.ticket_id,
            "sender": m.sender,
            "sender_name": m.sender_name,
            "body": m.body,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        } for m in ticket.messages],
    }


@router.post("/tickets/{ticket_id}/reply")
def admin_reply(ticket_id: int, data: TicketMessageCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")

    msg = TicketMessage(
        ticket_id=ticket.id,
        sender="admin",
        sender_name=admin.username,
        body=data.body,
    )
    db.add(msg)
    ticket.admin_read_at = datetime.now(timezone.utc)
    if ticket.status == "open":
        ticket.status = "in_progress"
    db.commit()
    db.refresh(ticket)
    return {
        "id": ticket.id,
        "status": ticket.status,
        "message_id": msg.id,
    }


@router.post("/tickets/{ticket_id}/notify-user")
def notify_user_of_reply(
    ticket_id: int,
    lang: str = "ru",
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Email the ticket owner that we've replied. Admin-triggered (not
    automatic on every reply) so batched answers don't spam the user.

    ``lang`` is the language for the email body — passed as a query param
    from the admin UI dropdown. Defaults to Russian for backwards-compat
    with older clients that don't send it.
    """
    from .tickets import notify_user_ticket_reply
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if not ticket.user or not ticket.user.email:
        raise HTTPException(status_code=400, detail="Ticket owner has no email on file")
    notify_user_ticket_reply(ticket.user, ticket, settings.APP_URL, lang=lang)
    return {"ok": True, "notified": ticket.user.email, "lang": lang}


@router.patch("/tickets/{ticket_id}/status")
def update_ticket_status(ticket_id: int, data: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    new_status = data.get("status")
    if new_status not in ("open", "in_progress", "resolved", "closed"):
        raise HTTPException(status_code=400, detail="Invalid status")
    ticket.status = new_status
    db.commit()
    return {"id": ticket.id, "status": ticket.status}


@router.delete("/tickets/{ticket_id}", status_code=204)
def delete_ticket(ticket_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    db.delete(ticket)
    db.commit()


# ─── Storage ────────────────────────────────────────────────────────────────

def _get_file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _calc_storage(db: Session) -> dict:
    global _storage_cache, _storage_cache_time
    if _storage_cache and time.time() - _storage_cache_time < STORAGE_CACHE_TTL:
        return _storage_cache

    # Trade images per user
    rows = (
        db.query(User.id, User.username, User.email, TradeImage.file_path)
        .join(Account, Account.user_id == User.id)
        .join(Trade, Trade.account_id == Account.id)
        .join(TradeImage, TradeImage.trade_id == Trade.id)
        .all()
    )

    user_map: dict[int, dict] = {}
    for uid, username, email, fp in rows:
        if uid not in user_map:
            user_map[uid] = {"user_id": uid, "username": username, "email": email,
                             "trade_images_bytes": 0, "trade_images_count": 0}
        size = _get_file_size(UPLOADS_DIR / fp)
        user_map[uid]["trade_images_bytes"] += size
        user_map[uid]["trade_images_count"] += 1

    # Include users with no images
    all_users = db.query(User.id, User.username, User.email).all()
    user_info = {}
    for uid, username, email in all_users:
        user_info[uid] = (username, email)
        if uid not in user_map:
            user_map[uid] = {"user_id": uid, "username": username, "email": email,
                             "trade_images_bytes": 0, "trade_images_count": 0}

    # Journal images per user (filename format: journal_{user_id}_{uuid}.ext)
    journal_total = 0
    journal_count = 0
    journal_by_user: dict[int, dict] = {}
    journal_untracked_bytes = 0
    journal_untracked_count = 0
    if JOURNAL_DIR.exists():
        for f in JOURNAL_DIR.iterdir():
            if not f.is_file():
                continue
            size = _get_file_size(f)
            journal_total += size
            journal_count += 1
            # Parse user_id from filename: journal_{user_id}_{uuid}.ext
            parts = f.name.split("_", 2)
            if len(parts) >= 2 and parts[0] == "journal" and parts[1].isdigit():
                uid = int(parts[1])
                if uid not in journal_by_user:
                    journal_by_user[uid] = {"bytes": 0, "count": 0}
                journal_by_user[uid]["bytes"] += size
                journal_by_user[uid]["count"] += 1
            else:
                journal_untracked_bytes += size
                journal_untracked_count += 1

    # Merge journal data into user_map
    for uid, jdata in journal_by_user.items():
        if uid in user_map:
            user_map[uid]["journal_images_bytes"] = jdata["bytes"]
            user_map[uid]["journal_images_count"] = jdata["count"]

    # Per-user free-text bytes (trade notes + daily notes + journal templates)
    text_map = text_bytes_by_user(db)
    text_total = 0
    for uid, u in user_map.items():
        tb = text_map.get(uid, 0)
        u["text_bytes"] = tb
        text_total += tb

    for u in user_map.values():
        u.setdefault("journal_images_bytes", 0)
        u.setdefault("journal_images_count", 0)
        u.setdefault("text_bytes", 0)
        u["trade_images_mb"] = round(u["trade_images_bytes"] / (1024 * 1024), 2)
        u["journal_images_mb"] = round(u["journal_images_bytes"] / (1024 * 1024), 2)
        u["text_mb"] = round(u["text_bytes"] / (1024 * 1024), 2)
        u["total_bytes"] = u["trade_images_bytes"] + u["journal_images_bytes"] + u["text_bytes"]
        u["total_mb"] = round(u["total_bytes"] / (1024 * 1024), 2)

    users = sorted(user_map.values(), key=lambda u: u["total_bytes"], reverse=True)

    result = {
        "users": users,
        "journal_total_bytes": journal_total,
        "journal_total_mb": round(journal_total / (1024 * 1024), 2),
        "journal_count": journal_count,
        "journal_untracked_bytes": journal_untracked_bytes,
        "journal_untracked_count": journal_untracked_count,
        "text_total_bytes": text_total,
        "text_total_mb": round(text_total / (1024 * 1024), 2),
        "text_budget_mb": settings.USER_TEXT_BUDGET_MB,
    }
    _storage_cache = result
    _storage_cache_time = time.time()
    return result


@router.get("/storage")
def get_storage(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _calc_storage(db)
