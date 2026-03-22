from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime
from ..database import get_db
from ..models import DailyNote, User
from ..auth import get_current_user

router = APIRouter(prefix="/journal", tags=["journal"])


class DailyNoteIn(BaseModel):
    date: str          # "2026-03-18"
    content: str
    mood: Optional[int] = None   # 1-5


class DailyNoteOut(BaseModel):
    id: int
    date: str
    content: str
    mood: Optional[int]
    created_at: datetime
    updated_at: Optional[datetime]

    model_config = {"from_attributes": True}


@router.get("/", response_model=List[DailyNoteOut])
def list_notes(
    month: Optional[str] = None,   # "2026-03"
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = db.query(DailyNote).filter(DailyNote.user_id == user.id)
    if month:
        q = q.filter(DailyNote.date.startswith(month))
    return q.order_by(DailyNote.date.desc()).all()


@router.get("/{date}", response_model=DailyNoteOut)
def get_note(date: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()
    if not note:
        raise HTTPException(status_code=404, detail="Not found")
    return note


@router.put("/{date}", response_model=DailyNoteOut)
def upsert_note(date: str, data: DailyNoteIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()
    if note:
        note.content = data.content
        note.mood = data.mood
    else:
        note = DailyNote(user_id=user.id, date=date, content=data.content, mood=data.mood)
        db.add(note)
    db.commit()
    db.refresh(note)
    return note


@router.delete("/{date}", status_code=204)
def delete_note(date: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()
    if note:
        db.delete(note)
        db.commit()
