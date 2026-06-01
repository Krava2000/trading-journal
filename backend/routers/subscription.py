from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User, Subscription
from ..auth import get_current_user, get_effective_user
from ..schemas import SubscriptionOut

router = APIRouter(prefix="/subscription", tags=["subscription"])


@router.get("/", response_model=SubscriptionOut)
def get_my_subscription(user: User = Depends(get_effective_user), db: Session = Depends(get_db)):
    from datetime import datetime, timezone
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not sub:
        sub = Subscription(user_id=user.id, plan="free", status="active")
        db.add(sub)
        db.commit()
        db.refresh(sub)
    # Auto-expire: if plan is paid and period_end is in the past → revert to free
    if sub.plan != "free" and sub.current_period_end:
        end = sub.current_period_end
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        if end < datetime.now(timezone.utc):
            sub.plan = "free"
            sub.status = "expired"
            # Preserve payment_source — see subscription_expiry.expire_stale_subscriptions:
            # wiping it lets a stale Stripe webhook reactivate a crypto/admin user.
            db.commit()
            db.refresh(sub)
    return sub
