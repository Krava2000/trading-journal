from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime
from ..database import get_db
from ..models import Goal, Trade, Account, User
from ..auth import get_current_user, get_effective_user, check_not_demo

router = APIRouter(prefix="/goals", tags=["goals"])


class GoalIn(BaseModel):
    title: str = Field(max_length=200)
    period: str = Field(max_length=50)          # "2026-03" or "2026-W12"
    period_type: str = Field(max_length=50)     # "monthly" | "weekly"
    target_type: str = Field(max_length=50)     # "profit" | "winrate" | "trades" | "rr"
    target_value: float
    account_id: Optional[int] = None


class GoalOut(BaseModel):
    id: int
    title: str
    period: str
    period_type: str
    target_type: str
    target_value: float
    account_id: Optional[int]
    created_at: datetime
    # computed
    current_value: float = 0.0
    progress_pct: float = 0.0

    model_config = {"from_attributes": True}


def _compute_progress(goal: Goal, db: Session, user: User) -> tuple[float, float]:
    # When a goal is scoped to a single account, honour that account
    # regardless of is_backtest. Otherwise exclude backtest accounts so
    # simulated trades never contribute to real progress.
    acct_q = db.query(Account).filter(Account.user_id == user.id)
    if not goal.account_id:
        acct_q = acct_q.filter(Account.is_backtest.is_(False))
    account_ids = [a.id for a in acct_q.all()]

    q = db.query(Trade).filter(
        Trade.account_id.in_(account_ids),
        Trade.profit_loss.isnot(None),
    )
    if goal.account_id:
        q = q.filter(Trade.account_id == goal.account_id)

    # Filter by period
    if goal.period_type == "monthly":
        # period = "2026-03"
        q = q.filter(Trade.close_time.isnot(None))
        trades = [t for t in q.all() if t.close_time and t.close_time.strftime("%Y-%m") == goal.period]
    else:
        # weekly: period = "2026-W12"
        year, week = goal.period.split("-W")
        q = q.filter(Trade.close_time.isnot(None))
        trades = [
            t for t in q.all()
            if t.close_time and f"{t.close_time.year}-W{t.close_time.strftime('%W')}" == goal.period
        ]

    if not trades:
        return 0.0, 0.0

    def _net(t):
        return float(t.profit_loss) + float(t.commission or 0) + float(t.swap or 0)

    if goal.target_type == "profit":
        current = sum(_net(t) for t in trades)
    elif goal.target_type == "winrate":
        wins = sum(1 for t in trades if _net(t) > 0)
        current = (wins / len(trades)) * 100
    elif goal.target_type == "trades":
        current = float(len(trades))
    elif goal.target_type == "rr":
        rr_vals = []
        for t in trades:
            if t.stop_loss and t.exit_price:
                risk = abs(t.entry_price - t.stop_loss)
                reward = t.exit_price - t.entry_price if t.direction.value == "buy" else t.entry_price - t.exit_price
                if risk > 0:
                    rr_vals.append(reward / risk)
        current = sum(rr_vals) / len(rr_vals) if rr_vals else 0.0
    else:
        current = 0.0

    pct = min((current / goal.target_value) * 100, 100) if goal.target_value > 0 else 0.0
    return round(current, 2), round(pct, 1)


@router.get("/", response_model=List[GoalOut])
def list_goals(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    goals = db.query(Goal).filter(Goal.user_id == user.id).order_by(Goal.period.desc()).all()
    result = []
    for g in goals:
        current, pct = _compute_progress(g, db, user)
        out = GoalOut.model_validate(g)
        out.current_value = current
        out.progress_pct = pct
        result.append(out)
    return result


@router.post("/", response_model=GoalOut, status_code=201)
def create_goal(data: GoalIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    # Validate account_id belongs to this user
    if data.account_id is not None:
        owns = db.query(Account).filter(Account.id == data.account_id, Account.user_id == user.id).first()
        if not owns:
            raise HTTPException(403, "Account does not belong to you")
    goal = Goal(**data.model_dump(), user_id=user.id)
    db.add(goal)
    db.commit()
    db.refresh(goal)
    current, pct = _compute_progress(goal, db, user)
    out = GoalOut.model_validate(goal)
    out.current_value = current
    out.progress_pct = pct
    return out


@router.delete("/{goal_id}", status_code=204)
def delete_goal(goal_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    goal = db.query(Goal).filter(Goal.id == goal_id, Goal.user_id == user.id).first()
    if not goal:
        raise HTTPException(404, "Goal not found")
    db.delete(goal)
    db.commit()
