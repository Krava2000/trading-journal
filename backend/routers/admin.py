from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, Account, Trade, FeatureRequest
from ..schemas import UserAdminOut, UserAdminUpdate
from ..auth import require_admin

router = APIRouter(prefix="/admin", tags=["admin"])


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
    new_today = db.query(User).filter(User.created_at >= today_start).count()
    new_week = db.query(User).filter(User.created_at >= week_ago).count()
    new_month = db.query(User).filter(User.created_at >= month_ago).count()

    return {
        "total_users": total_users,
        "verified_users": verified_users,
        "active_last_7d": active_7d,
        "active_last_30d": active_30d,
        "users_by_plan": {"free": total_users, "gold": 0, "max": 0},
        "total_accounts": total_accounts,
        "total_trades": total_trades,
        "new_users_today": new_today,
        "new_users_this_week": new_week,
        "new_users_this_month": new_month,
    }


@router.get("/users")
def list_users(
    page: int = 1,
    page_size: int = 20,
    search: str = "",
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
    users = query.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()

    items = []
    for u in users:
        acc_count = db.query(Account).filter(Account.user_id == u.id).count()
        trade_count = db.query(Trade).join(Account).filter(Account.user_id == u.id).count()
        item = UserAdminOut.model_validate(u)
        item.account_count = acc_count
        item.trade_count = trade_count
        items.append(item)

    return {
        "items": [i.model_dump() for i in items],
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
    trade_count = db.query(Trade).join(Account).filter(Account.user_id == user.id).count()

    result = UserAdminOut.model_validate(user)
    result.trade_count = trade_count
    result.account_count = len(accounts)

    return {
        **result.model_dump(),
        "accounts": [{"id": a.id, "name": a.name, "account_type": a.account_type, "initial_balance": a.initial_balance, "current_balance": a.current_balance, "trade_count": len(a.trades)} for a in accounts],
    }


@router.patch("/users/{user_id}")
def update_user(user_id: int, data: UserAdminUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    for field, value in data.model_dump(exclude_none=True).items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return UserAdminOut.model_validate(user)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    accounts = db.query(Account).filter(Account.user_id == user.id).all()
    for acc in accounts:
        db.delete(acc)
    db.delete(user)
    db.commit()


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
