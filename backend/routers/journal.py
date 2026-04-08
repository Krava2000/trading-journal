from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime
from pathlib import Path
import uuid
from ..database import get_db
from ..models import DailyNote, User
from ..auth import get_current_user, get_effective_user, check_not_demo

router = APIRouter(prefix="/journal", tags=["journal"])

UPLOADS_DIR = Path(__file__).parent.parent / "uploads" / "journal"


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
    user: User = Depends(get_effective_user),
):
    q = db.query(DailyNote).filter(DailyNote.user_id == user.id)
    if month:
        q = q.filter(DailyNote.date.startswith(month))
    return q.order_by(DailyNote.date.desc()).all()


@router.get("/latest-date")
def latest_note_date(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    """Return the date string of the most recent journal entry, or null."""
    note = db.query(DailyNote.date).filter(DailyNote.user_id == user.id).order_by(DailyNote.date.desc()).first()
    return {"date": note[0] if note else None}


@router.get("/{date}", response_model=DailyNoteOut)
def get_note(date: str, db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()
    if not note:
        raise HTTPException(status_code=404, detail="Not found")
    return note


@router.put("/{date}", response_model=DailyNoteOut)
def upsert_note(date: str, data: DailyNoteIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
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
    check_not_demo(user)
    note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()
    if note:
        db.delete(note)
        db.commit()


@router.post("/upload-image")
async def upload_journal_image(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    check_not_demo(user)
    from ..config import settings
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only images allowed")
    data = await file.read()
    if len(data) > max_bytes:
        raise HTTPException(status_code=400, detail=f"File too large (max {settings.MAX_UPLOAD_SIZE_MB}MB)")
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    ext = Path(file.filename or "img.png").suffix or ".png"
    if ext.lower() not in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
        ext = ".png"
    name = f"journal_{user.id}_{uuid.uuid4().hex}{ext}"
    path = UPLOADS_DIR / name
    path.write_bytes(data)
    return JSONResponse({"url": f"/uploads/journal/{name}"})
