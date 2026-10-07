from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator
from ..database import get_db
from ..models import Confluence, ConfluenceCheckItem, TradeSetupCheck, Trade, Account, User
from ..schemas import ConfluenceCreate, ConfluenceUpdate, ConfluenceOut, CheckItemOut
from ..auth import get_current_user, get_effective_user, check_not_demo

router = APIRouter(prefix="/confluences", tags=["confluences"])


# ── Confluence CRUD ────────────────────────────────────────────────────────────

@router.get("/", response_model=List[ConfluenceOut])
def get_confluences(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    return (
        db.query(Confluence)
        .options(joinedload(Confluence.check_items))
        .filter(Confluence.user_id == user.id)
        .order_by(Confluence.name)
        .all()
    )


@router.post("/", response_model=ConfluenceOut, status_code=201)
def create_confluence(data: ConfluenceCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = Confluence(**data.model_dump(), user_id=user.id)
    db.add(confluence)
    db.commit()
    db.refresh(confluence)
    return confluence


@router.patch("/{confluence_id}", response_model=ConfluenceOut)
def update_confluence(confluence_id: int, data: ConfluenceUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(status_code=404, detail="Confluence not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(confluence, field, value)
    db.commit()
    db.refresh(confluence)
    return confluence


@router.delete("/{confluence_id}", status_code=204)
def delete_confluence(confluence_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(status_code=404, detail="Confluence not found")
    db.delete(confluence)
    db.commit()


# ── Checklist items per confluence ─────────────────────────────────────────────

class CheckItemIn(BaseModel):
    name: str = Field(max_length=200)
    # None = append after the last item (server computes max + 1).
    order_index: Optional[int] = None


class CheckItemUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    order_index: Optional[int] = None

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class CheckItemOrderIn(BaseModel):
    item_ids: List[int] = Field(max_length=500)


@router.post("/{confluence_id}/checks", response_model=CheckItemOut, status_code=201)
def add_check_item(confluence_id: int, data: CheckItemIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(404, "Confluence not found")
    order_index = data.order_index
    if order_index is None:
        last = (
            db.query(func.max(ConfluenceCheckItem.order_index))
            .filter(ConfluenceCheckItem.confluence_id == confluence_id)
            .scalar()
        )
        order_index = 0 if last is None else last + 1
    item = ConfluenceCheckItem(confluence_id=confluence_id, name=data.name, order_index=order_index)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.patch("/checks/{item_id}", response_model=CheckItemOut)
def update_check_item(item_id: int, data: CheckItemUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    item = (
        db.query(ConfluenceCheckItem)
        .join(Confluence)
        .filter(ConfluenceCheckItem.id == item_id, Confluence.user_id == user.id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Check item not found")
    # Partial: a rename must not reset the item's position (and an explicit
    # null must not write NULL into a NOT NULL name).
    for field, value in data.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return item


@router.put("/{confluence_id}/checks/order", response_model=List[CheckItemOut])
def reorder_check_items(confluence_id: int, data: CheckItemOrderIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(404, "Confluence not found")
    items = {item.id: item for item in confluence.check_items}
    # Equal length + equal set == every item exactly once (a duplicate would
    # shrink the set below the list length).
    if len(data.item_ids) != len(items) or set(data.item_ids) != set(items):
        raise HTTPException(400, "item_ids must list every check item of this confluence exactly once")
    for position, item_id in enumerate(data.item_ids):
        items[item_id].order_index = position
    db.commit()
    return [items[item_id] for item_id in data.item_ids]


@router.delete("/checks/{item_id}", status_code=204)
def delete_check_item(item_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    item = (
        db.query(ConfluenceCheckItem)
        .join(Confluence)
        .filter(ConfluenceCheckItem.id == item_id, Confluence.user_id == user.id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Check item not found")
    db.delete(item)
    db.commit()


# ── Trade setup checks (save/get per trade) ───────────────────────────────────

class SetupCheckIn(BaseModel):
    check_item_id: int
    followed: bool


class SetupCheckOut(BaseModel):
    trade_id: int
    check_item_id: int
    followed: bool
    model_config = {"from_attributes": True}


def _verify_trade(trade_id: int, user: User, db: Session) -> Trade:
    account_ids = [a.id for a in db.query(Account).filter(Account.user_id == user.id).all()]
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.account_id.in_(account_ids)).first()
    if not trade:
        raise HTTPException(404, "Trade not found")
    return trade


@router.get("/setup-checks/{trade_id}", response_model=List[SetupCheckOut])
def get_setup_checks(trade_id: int, db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    _verify_trade(trade_id, user, db)
    return db.query(TradeSetupCheck).filter(TradeSetupCheck.trade_id == trade_id).all()


@router.put("/setup-checks/{trade_id}", response_model=List[SetupCheckOut])
def save_setup_checks(trade_id: int, checks: List[SetupCheckIn], db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    _verify_trade(trade_id, user, db)
    # Validate all check_item_ids belong to user's confluences
    if checks:
        item_ids = [c.check_item_id for c in checks]
        owned = (
            db.query(ConfluenceCheckItem.id)
            .join(Confluence)
            .filter(ConfluenceCheckItem.id.in_(item_ids), Confluence.user_id == user.id)
            .count()
        )
        if owned != len(set(item_ids)):
            raise HTTPException(403, "One or more check items do not belong to you")
    db.query(TradeSetupCheck).filter(TradeSetupCheck.trade_id == trade_id).delete()
    for c in checks:
        db.add(TradeSetupCheck(trade_id=trade_id, check_item_id=c.check_item_id, followed=c.followed))
    db.commit()
    return db.query(TradeSetupCheck).filter(TradeSetupCheck.trade_id == trade_id).all()
