"""Per-user cumulative text-storage budget.

Caps the total bytes of user-written free text (trade notes, daily-note
content, journal-template content) to defend against TEXT-flooding abuse.
Per-row Pydantic ``max_length`` caps limit one row; this caps the SUM across
all of a user's rows. Enforced only on manual-entry endpoints — sync and
CSV/XLSX import are exempt (real broker data, not abuse).
"""
from fastapi import HTTPException
from sqlalchemy import func, cast, LargeBinary
from sqlalchemy.orm import Session

from .config import settings
from .models import Trade, DailyNote, JournalTemplate

# Computed at import. Tests monkeypatch this module attribute to a small value
# so they don't have to write 50 MB of text. Functions read it as a module
# global at call time, so monkeypatching backend.text_budget.TEXT_BUDGET_BYTES
# takes effect without re-importing.
TEXT_BUDGET_BYTES = settings.USER_TEXT_BUDGET_MB * 1024 * 1024

# Soft per-row cap for a single daily note / journal template (~256 KB). Kept
# separate from the Pydantic ``max_length`` (which stays high, as a pure
# request-body DoS guard) so that legacy rows already above this size aren't
# trapped: enforcement only fires on GROWTH, so an oversized historical entry
# can still be edited and shrunk.
PER_ROW_TEXT_CAP_BYTES = 262_144

# (model, text column) — the three user-written free-text sources we meter.
_SOURCES = (
    (Trade, Trade.notes),
    (DailyNote, DailyNote.content),
    (JournalTemplate, JournalTemplate.content),
)


def _len_expr(col, dialect_name: str):
    """Byte length of a text column. ``octet_length`` on Postgres; on SQLite
    (dev/tests) ``length()`` counts characters, so cast to BLOB first to get
    true UTF-8 bytes — matters for Cyrillic (2 bytes/char)."""
    if dialect_name == "postgresql":
        return func.octet_length(col)
    return func.length(cast(col, LargeBinary))


def current_text_bytes(db: Session, user_id: int) -> int:
    """Total bytes of all metered text the user currently owns."""
    dialect = db.get_bind().dialect.name
    total = 0
    for model, col in _SOURCES:
        val = (
            db.query(func.coalesce(func.sum(_len_expr(col, dialect)), 0))
            .filter(model.user_id == user_id)
            .scalar()
        )
        total += int(val or 0)
    return total


def text_bytes_by_user(db: Session) -> dict[int, int]:
    """Map user_id -> total metered text bytes, for the admin storage view."""
    dialect = db.get_bind().dialect.name
    out: dict[int, int] = {}
    for model, col in _SOURCES:
        rows = (
            db.query(model.user_id, func.coalesce(func.sum(_len_expr(col, dialect)), 0))
            .group_by(model.user_id)
            .all()
        )
        for uid, by in rows:
            if uid is None:
                continue
            out[uid] = out.get(uid, 0) + int(by or 0)
    return out


def enforce_row_text_cap(old_bytes: int, new_bytes: int) -> None:
    """Soft 256 KB cap on a single note/template. Enforced only on growth
    (``new_bytes > old_bytes``) so a legacy row already over the cap stays
    editable and shrinkable — mirrors enforce_text_budget's escape hatch."""
    if new_bytes <= old_bytes:
        return
    if new_bytes > PER_ROW_TEXT_CAP_BYTES:
        raise HTTPException(
            status_code=413,
            detail="This entry is too large (max 256 KB). Shorten it to continue.",
        )


def enforce_text_budget(db: Session, user_id: int, old_bytes: int, new_bytes: int) -> None:
    """Raise 413 if replacing ``old_bytes`` with ``new_bytes`` would push the
    user's total metered text over the budget. Shrinking or unchanged writes
    are always allowed, so a user already over budget can still trim content."""
    if new_bytes <= old_bytes:
        return
    projected = current_text_bytes(db, user_id) - old_bytes + new_bytes
    if projected > TEXT_BUDGET_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Text storage limit reached. Delete some notes or trade comments to continue.",
        )
