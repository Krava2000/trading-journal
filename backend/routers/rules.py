from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime
from ..database import get_db
from ..models import Rule, TradeRuleCheck, Trade, Account, User
from ..auth import get_current_user, get_effective_user, check_not_demo

router = APIRouter(prefix="/rules", tags=["rules"])


# ── Schemas ────────────────────────────────────────────────────────────────────

class RuleIn(BaseModel):
    name: str = Field(max_length=200)
    description: Optional[str] = Field(None, max_length=5_000)
    color: str = Field("#3B82F6", max_length=32)
    order_index: int = 0


class RuleOut(BaseModel):
    id: int
    name: str
    description: Optional[str]
    color: str
    order_index: int
    created_at: datetime

    model_config = {"from_attributes": True}


class RuleCheckIn(BaseModel):
    rule_id: int
    followed: bool


class RuleCheckOut(BaseModel):
    id: int
    trade_id: int
    rule_id: int
    followed: bool
    rule: RuleOut

    model_config = {"from_attributes": True}


# ── Rules CRUD ─────────────────────────────────────────────────────────────────

@router.get("/", response_model=List[RuleOut])
def list_rules(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    return db.query(Rule).filter(Rule.user_id == user.id).order_by(Rule.order_index, Rule.id).all()


@router.post("/", response_model=RuleOut, status_code=201)
def create_rule(data: RuleIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    rule = Rule(**data.model_dump(), user_id=user.id)
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


@router.patch("/{rule_id}", response_model=RuleOut)
def update_rule(rule_id: int, data: RuleIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    rule = db.query(Rule).filter(Rule.id == rule_id, Rule.user_id == user.id).first()
    if not rule:
        raise HTTPException(404, "Rule not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    rule = db.query(Rule).filter(Rule.id == rule_id, Rule.user_id == user.id).first()
    if not rule:
        raise HTTPException(404, "Rule not found")
    db.delete(rule)
    db.commit()


# ── Trade rule checks ──────────────────────────────────────────────────────────

def _verify_trade(trade_id: int, user: User, db: Session) -> Trade:
    account_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).all()]
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(account_ids)).first()
    if not trade:
        raise HTTPException(404, "Trade not found")
    return trade


class RuleCheckBulkItem(BaseModel):
    trade_id: int
    rule_id: int
    followed: bool
    model_config = {"from_attributes": True}


@router.get("/all-checks", response_model=List[RuleCheckBulkItem])
def get_all_rule_checks(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    account_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).all()]
    if not account_ids:
        return []
    trade_ids_q = db.query(Trade.id).filter(Trade.account_id.in_(account_ids))
    return db.query(TradeRuleCheck).filter(TradeRuleCheck.trade_id.in_(trade_ids_q)).all()


@router.get("/checks/{trade_id}", response_model=List[RuleCheckOut])
def get_trade_checks(trade_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _verify_trade(trade_id, user, db)
    from sqlalchemy.orm import joinedload
    return db.query(TradeRuleCheck).options(joinedload(TradeRuleCheck.rule)).filter(
        TradeRuleCheck.trade_id == trade_id
    ).all()


@router.put("/checks/{trade_id}", response_model=List[RuleCheckOut])
def save_trade_checks(
    trade_id: int,
    checks: List[RuleCheckIn],
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    check_not_demo(user)
    _verify_trade(trade_id, user, db)
    # Validate all rule_ids belong to this user
    rule_ids = [c.rule_id for c in checks]
    if rule_ids:
        from ..models import Rule
        owned_count = db.query(Rule).filter(Rule.id.in_(rule_ids), Rule.user_id == user.id).count()
        if owned_count != len(set(rule_ids)):
            raise HTTPException(status_code=403, detail="One or more rules do not belong to you")
    db.query(TradeRuleCheck).filter(TradeRuleCheck.trade_id == trade_id).delete()
    saved = []
    for c in checks:
        check = TradeRuleCheck(trade_id=trade_id, rule_id=c.rule_id, followed=c.followed)
        db.add(check)
        db.flush()
        saved.append(check)
    db.commit()
    from sqlalchemy.orm import joinedload
    return db.query(TradeRuleCheck).options(joinedload(TradeRuleCheck.rule)).filter(
        TradeRuleCheck.trade_id == trade_id
    ).all()
