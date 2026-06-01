"""Filesystem cleanup for user-uploaded files when their owning DB rows go away.

DB cascades (ORM ``cascade="all, delete-orphan"`` / FK ``ON DELETE CASCADE``) only
drop rows — the files on disk are left orphaned. Every deletion path that removes an
object holding uploads must also unlink the files. This module is the single place
that knows where files live and how to map rows → paths.

Ordering contract: collect the paths BEFORE the rows are deleted (they are queried
here), commit the DB change, THEN unlink. A rolled-back transaction therefore never
loses files, and a failed unlink (logged, never raised) only leaves an orphan — it
never corrupts data.

Scope:
  * Trade screenshots live flat in ``uploads/`` and are tracked as ``TradeImage``
    rows (``file_path`` = the bare filename). Cleaned whenever their trade is deleted.
  * Journal images live in ``uploads/journal/`` as ``journal_{user_id}_{uuid}.{ext}``
    and are referenced only inside ``DailyNote`` / ``JournalTemplate`` HTML — there is
    no DB row to drive cleanup. They are user-scoped, not account-scoped, so they are
    removed by owner filename-prefix only when the whole user account is deleted.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Trade, TradeImage

logger = logging.getLogger(__name__)

UPLOADS_DIR = Path(__file__).parent / "uploads"
JOURNAL_DIR = UPLOADS_DIR / "journal"


def _safe_unlink(path: Path) -> bool:
    """Unlink a file, ignoring a missing file and swallowing+logging any error."""
    try:
        if path.is_file():
            path.unlink()
            return True
    except OSError as e:
        logger.warning("upload cleanup: failed to delete %s: %s", path, e)
    return False


def remove_files(paths: Iterable[Path]) -> int:
    """Unlink each path. Returns the number of files actually removed."""
    return sum(1 for p in paths if _safe_unlink(p))


def _paths_from_filenames(filenames: Iterable[str]) -> list[Path]:
    return [UPLOADS_DIR / fn for fn in filenames if fn]


def trade_image_paths(db: Session, trade_ids: Iterable[int]) -> list[Path]:
    """Screenshot file paths for the given trades. Call BEFORE deleting the trades."""
    ids = list(trade_ids)
    if not ids:
        return []
    rows = db.query(TradeImage.file_path).filter(TradeImage.trade_id.in_(ids)).all()
    return _paths_from_filenames(fp for (fp,) in rows)


def trade_image_paths_for_accounts(db: Session, account_ids: Iterable[int]) -> list[Path]:
    """Screenshot file paths for every trade under the given accounts.

    Call BEFORE deleting the accounts/trades. Used by trading-account deletion,
    bulk trade reset, and whole-user deletion (pass all of the user's account ids).
    """
    ids = list(account_ids)
    if not ids:
        return []
    sub = select(Trade.id).where(Trade.account_id.in_(ids))
    rows = db.query(TradeImage.file_path).filter(TradeImage.trade_id.in_(sub)).all()
    return _paths_from_filenames(fp for (fp,) in rows)


def purge_user_journal_images(user_id: int) -> int:
    """Remove every journal image belonging to a user.

    Journal images are not tracked as DB rows — they are embedded in note/template
    HTML — but their filenames encode the owner (``journal_{user_id}_{uuid}.ext``).
    The trailing underscore keeps the prefix unambiguous (``journal_1_`` never matches
    ``journal_11_``). Only call this when the whole user is being deleted.
    """
    if not JOURNAL_DIR.is_dir():
        return 0
    return remove_files(JOURNAL_DIR.glob(f"journal_{user_id}_*"))
