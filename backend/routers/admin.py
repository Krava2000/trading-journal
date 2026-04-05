from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, Account, Trade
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
