import re
import json as _json
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, Path as PathParam
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime
from pathlib import Path
import uuid
from ..database import get_db
from sqlalchemy import func
from ..models import DailyNote, JournalTemplate, User
from ..auth import get_current_user, get_effective_user, check_not_demo
from ..rate_limit import image_upload_limiter, enforce_rate_limit
from ..text_budget import enforce_text_budget, enforce_row_text_cap

router = APIRouter(prefix="/journal", tags=["journal"])

UPLOADS_DIR = Path(__file__).parent.parent / "uploads" / "journal"

_TAG_RE = re.compile(r"#([a-zA-Zа-яА-ЯёЁ0-9_]+)")

# Notes are keyed by calendar day and listed by "YYYY-MM" prefix; anything else
# in the path would become an arbitrary row key (and never match a month).
_DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
_MONTH_PATTERN = r"^\d{4}-\d{2}$"


def _extract_tags(html_content: str) -> list[str]:
    """Extract unique hashtags from HTML content, stripping HTML tags first."""
    text = re.sub(r"<[^>]+>", " ", html_content)
    tags = _TAG_RE.findall(text)
    seen: set[str] = set()
    result: list[str] = []
    for tag in tags:
        t = tag.lower()
        if t not in seen:
            seen.add(t)
            result.append(t)
    return result


def _note_dict(note: DailyNote) -> dict:
    return {
        "id": note.id,
        "date": note.date,
        "content": note.content,
        "mood": note.mood,
        "tags": _json.loads(note.tags) if note.tags else [],
        "created_at": note.created_at.isoformat() if note.created_at else None,
        "updated_at": note.updated_at.isoformat() if note.updated_at else None,
    }


class DailyNoteIn(BaseModel):
    date: str = Field(max_length=20)          # "2026-03-18"
    # High cap = pure request-body DoS guard. The real ~256 KB per-row limit is
    # enforced as a soft, growth-only check (enforce_row_text_cap) so legacy
    # notes above 256 KB stay editable.
    content: str = Field(max_length=1_000_000)
    mood: Optional[int] = None   # 1-5


# ── CRUD ──────────────────────────────────────────────────────────────────────

@router.get("/")
def list_notes(
    month: Optional[str] = Query(None, pattern=_MONTH_PATTERN),   # "2026-03"
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
):
    q = db.query(DailyNote).filter(DailyNote.user_id == user.id)
    if month:
        q = q.filter(DailyNote.date.startswith(month))
    return [_note_dict(n) for n in q.order_by(DailyNote.date.desc()).all()]


@router.get("/latest-date")
def latest_note_date(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    note = db.query(DailyNote.date).filter(DailyNote.user_id == user.id).order_by(DailyNote.date.desc()).first()
    return {"date": note[0] if note else None}


@router.get("/tags")
def list_all_tags(db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    rows = (
        db.query(DailyNote.tags)
        .filter(DailyNote.user_id == user.id, DailyNote.tags.isnot(None))
        .all()
    )
    seen: set[str] = set()
    for (raw,) in rows:
        try:
            for tag in _json.loads(raw) or []:
                if isinstance(tag, str):
                    seen.add(tag)
        except (ValueError, TypeError):
            continue
    return sorted(seen)


@router.get("/search")
def search_journal(
    q: str = Query(..., min_length=1, max_length=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
):
    base = db.query(DailyNote).filter(DailyNote.user_id == user.id)

    if q.startswith("#"):
        tag = q[1:].lower().strip()
        if not tag:
            return []
        # Pre-filter in SQL on the JSON tags string (stored as a lowercase JSON
        # array) so we don't load every tagged note into Python — but return ALL
        # matches (no LIMIT), preserving the original behavior. Escape LIKE
        # metacharacters in the tag so e.g. `_` is a literal, not a single-char
        # wildcard; the exact membership check below is still the source of truth.
        like_tag = tag.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        candidates = (
            base.filter(
                DailyNote.tags.isnot(None),
                func.lower(DailyNote.tags).like(f'%"{like_tag}"%', escape="\\"),
            )
            .order_by(DailyNote.date.desc())
            .all()
        )
        return [
            _search_result(n)
            for n in candidates
            if tag in (_json.loads(n.tags) if n.tags else [])
        ]
    else:
        term = f"%{q.lower()}%"
        results = (
            base.filter(
                func.lower(DailyNote.content).like(term)
                | (DailyNote.tags.isnot(None) & func.lower(DailyNote.tags).like(term))
            )
            .order_by(DailyNote.date.desc())
            .limit(50)
            .all()
        )
        return [_search_result(n) for n in results]


def _search_result(note: DailyNote) -> dict:
    text = re.sub(r"<[^>]+>", " ", note.content or "").strip()
    preview = text[:150] + "..." if len(text) > 150 else text
    tags = _json.loads(note.tags) if note.tags else []
    return {"date": note.date, "preview": preview, "tags": tags}


@router.get("/{date}")
def get_note(date: str = PathParam(..., pattern=_DATE_PATTERN), db: Session = Depends(get_db), user: User = Depends(get_effective_user)):
    note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()
    if not note:
        raise HTTPException(status_code=404, detail="Not found")
    return _note_dict(note)


@router.put("/{date}")
def upsert_note(data: DailyNoteIn, date: str = PathParam(..., pattern=_DATE_PATTERN), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    tags = _extract_tags(data.content)
    tags_json = _json.dumps(tags, ensure_ascii=False) if tags else None

    note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()
    old_bytes = len((note.content or "").encode("utf-8")) if note else 0
    new_bytes = len(data.content.encode("utf-8"))
    enforce_row_text_cap(old_bytes, new_bytes)
    enforce_text_budget(db, user.id, old_bytes, new_bytes)
    if note:
        note.content = data.content
        note.mood = data.mood
        note.tags = tags_json
    else:
        note = DailyNote(user_id=user.id, date=date, content=data.content, mood=data.mood, tags=tags_json)
        db.add(note)
    db.commit()
    db.refresh(note)
    return _note_dict(note)


@router.delete("/{date}", status_code=204)
def delete_note(date: str = PathParam(..., pattern=_DATE_PATTERN), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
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
    enforce_rate_limit(image_upload_limiter, user.id)
    from ..config import settings
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only images allowed")
    # Reject oversize uploads before reading the whole part into memory;
    # the len(data) check stays as a fallback when .size isn't populated.
    if file.size is not None and file.size > max_bytes:
        raise HTTPException(status_code=400, detail=f"File too large (max {settings.MAX_UPLOAD_SIZE_MB}MB)")
    data = await file.read()
    if len(data) > max_bytes:
        raise HTTPException(status_code=400, detail=f"File too large (max {settings.MAX_UPLOAD_SIZE_MB}MB)")
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    from ..image_utils import compress_image
    data, ext = compress_image(data)  # ImageProcessingError → 400 via app handler
    name = f"journal_{user.id}_{uuid.uuid4().hex}{ext}"
    path = UPLOADS_DIR / name
    path.write_bytes(data)
    return JSONResponse({"url": f"/uploads/journal/{name}"})


# ── Journal Templates ────────────────────────────────────────────────────────

class TemplateIn(BaseModel):
    name: str = Field(max_length=200)
    content: str = Field(max_length=1_000_000)  # DoS guard; soft 256 KB via enforce_row_text_cap

class TemplateOut(BaseModel):
    id: int
    name: str
    content: str
    model_config = {"from_attributes": True}


@router.get("/templates/list", response_model=List[TemplateOut])
def list_templates(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.query(JournalTemplate).filter(JournalTemplate.user_id == user.id).order_by(JournalTemplate.created_at).all()


@router.post("/templates", response_model=TemplateOut, status_code=201)
def create_template(data: TemplateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    count = db.query(JournalTemplate).filter(JournalTemplate.user_id == user.id).count()
    if count >= 10:
        raise HTTPException(status_code=400, detail="Maximum 10 templates")
    new_bytes = len(data.content.encode("utf-8"))
    enforce_row_text_cap(0, new_bytes)
    enforce_text_budget(db, user.id, 0, new_bytes)
    tpl = JournalTemplate(user_id=user.id, name=data.name, content=data.content)
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


@router.put("/templates/{template_id}", response_model=TemplateOut)
def update_template(template_id: int, data: TemplateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    tpl = db.query(JournalTemplate).filter(JournalTemplate.id == template_id, JournalTemplate.user_id == user.id).first()
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    old_bytes = len((tpl.content or "").encode("utf-8"))
    new_bytes = len(data.content.encode("utf-8"))
    enforce_row_text_cap(old_bytes, new_bytes)
    enforce_text_budget(db, user.id, old_bytes, new_bytes)
    tpl.name = data.name
    tpl.content = data.content
    db.commit()
    db.refresh(tpl)
    return tpl


@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    tpl = db.query(JournalTemplate).filter(JournalTemplate.id == template_id, JournalTemplate.user_id == user.id).first()
    if tpl:
        db.delete(tpl)
        db.commit()
