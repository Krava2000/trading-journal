"""Offsite backup to Google Drive.

Runs alongside the local `db_backup.py` daemon. On every successful local
dump we also upload a copy to a Drive folder shared with our service
account, and prune dumps older than ``settings.GDRIVE_KEEP_DAYS``.

Drive is the only copy (db_backup.py deletes its local dumps) and the DR
fallback for when the VPS disk itself is gone. Retention is short — the
newest few backups of each kind are always kept, so failing dumps can't
prune Drive down to nothing.

Setup (one-time, see plans/gdrive_setup.md if later documented):
    1. Google Cloud Console → new or existing project
    2. Enable "Google Drive API"
    3. Create a service account, download its JSON key
    4. Create a Drive folder, share it (Editor) with the SA's email
    5. Fill GDRIVE_* env vars

Failures here never break the local backup cycle — every entry point
swallows exceptions and logs a warning.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .config import settings

logger = logging.getLogger(__name__)

# MIME type for pg_dump custom-format and SQLite files. Drive doesn't care
# beyond metadata; we use octet-stream so it never tries to "preview" them.
_UPLOAD_MIME = "application/octet-stream"


def _has_oauth_creds() -> bool:
    return bool(
        settings.GDRIVE_OAUTH_CLIENT_ID
        and settings.GDRIVE_OAUTH_CLIENT_SECRET
        and settings.GDRIVE_OAUTH_REFRESH_TOKEN
    )


def _has_service_account() -> bool:
    return bool(settings.GDRIVE_SERVICE_ACCOUNT_JSON)


def _is_enabled() -> bool:
    return bool(
        settings.GDRIVE_BACKUP_ENABLED
        and settings.GDRIVE_FOLDER_ID
        and (_has_oauth_creds() or _has_service_account())
    )


def _get_service():
    """Build the Drive v3 client, or None when Drive backup is off.

    OAuth refresh-token creds win when configured — uploaded files are owned
    by the human user (counts against their Gmail Drive quota), which is
    required for personal Google accounts since Google killed
    service-account storage outside Workspace Shared Drives in 2021.

    Falls back to the service-account JSON path for Workspace / Shared
    Drive setups that still work with SA uploads.
    """
    if not _is_enabled():
        return None
    try:
        from googleapiclient.discovery import build
    except ImportError:
        logger.warning("google-api-python-client not installed — Drive backup skipped")
        return None

    try:
        if _has_oauth_creds():
            from google.oauth2.credentials import Credentials
            from google.auth.transport.requests import Request
            creds = Credentials(
                token=None,
                refresh_token=settings.GDRIVE_OAUTH_REFRESH_TOKEN,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=settings.GDRIVE_OAUTH_CLIENT_ID,
                client_secret=settings.GDRIVE_OAUTH_CLIENT_SECRET,
                scopes=["https://www.googleapis.com/auth/drive.file"],
            )
            creds.refresh(Request())
            return build("drive", "v3", credentials=creds, cache_discovery=False)

        # Service-account fallback
        from google.oauth2 import service_account
        sa_path = Path(settings.GDRIVE_SERVICE_ACCOUNT_JSON)
        if not sa_path.exists():
            logger.warning("Drive service-account JSON not found at %s", sa_path)
            return None
        creds = service_account.Credentials.from_service_account_file(
            str(sa_path),
            scopes=["https://www.googleapis.com/auth/drive.file"],
        )
        return build("drive", "v3", credentials=creds, cache_discovery=False)
    except Exception as e:
        logger.warning("Failed to build Drive client: %s", e)
        return None


# ── Upload ───────────────────────────────────────────────────────────────────

def upload_file(file_path: Path) -> Optional[str]:
    """Upload ``file_path`` into the configured Drive folder. Returns the
    Drive file id, or None if Drive backup is disabled / the upload failed.
    """
    service = _get_service()
    if service is None:
        return None
    try:
        from googleapiclient.http import MediaFileUpload
        metadata = {
            "name": file_path.name,
            "parents": [settings.GDRIVE_FOLDER_ID],
        }
        media = MediaFileUpload(str(file_path), mimetype=_UPLOAD_MIME, resumable=False)
        file = service.files().create(
            body=metadata, media_body=media, fields="id, name, size",
            supportsAllDrives=True,
        ).execute()
        logger.info("Uploaded %s to Drive (id=%s, %.1f MB)",
                    file["name"], file["id"], int(file.get("size") or 0) / 1e6)
        return file["id"]
    except Exception as e:
        logger.warning("Drive upload failed for %s: %s", file_path.name, e)
        return None


# ── Retention ────────────────────────────────────────────────────────────────

def list_backups(service=None) -> list[dict]:
    """Return the list of DB-backup-ish files in the target folder.

    Shape: ``[{"id": "...", "name": "...", "createdTime": "..."}]``.
    """
    service = service or _get_service()
    if service is None:
        return []
    try:
        resp = service.files().list(
            q=f"'{settings.GDRIVE_FOLDER_ID}' in parents and trashed = false",
            fields="files(id, name, createdTime)",
            pageSize=100,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        return resp.get("files", [])
    except Exception as e:
        logger.warning("Drive list failed: %s", e)
        return []


def _is_backup_file(name: str) -> bool:
    """Only touch files we could plausibly have written ourselves — protects
    against nuking unrelated files a human dropped in the folder.

    Covers: pg_dump outputs (trading_journal_*.dump), SQLite copies
    (sqlite_*.db) and uploads snapshots (uploads_*.zip).
    """
    lower = name.lower()
    if lower.endswith(".dump"):
        return True
    if lower.startswith("sqlite_") and lower.endswith(".db"):
        return True
    if lower.startswith("uploads_") and lower.endswith(".zip"):
        return True
    return False


# The newest few backups of each kind are never pruned, however old — if the
# nightly dumps start failing, a short retention window must not age the last
# good copies out of Drive.
_MIN_KEEP_PER_KIND = 3


def cleanup_old_backups(keep_days: int, min_keep: int = _MIN_KEEP_PER_KIND) -> int:
    """Delete Drive files older than ``keep_days``. Returns count deleted.

    Uses Drive's ``createdTime`` (ISO 8601 UTC) rather than name parsing so
    the naming scheme can change without breaking retention. The newest
    ``min_keep`` backups of each kind (by extension: .dump / .db / .zip)
    survive regardless of age.
    """
    service = _get_service()
    if service is None:
        return 0
    files = list_backups(service)
    cutoff = time.time() - max(0, keep_days) * 86400
    by_kind: dict[str, list[tuple[float, dict]]] = {}
    for f in files:
        name = f.get("name", "")
        if not _is_backup_file(name):
            continue
        created = f.get("createdTime")
        if not created:
            continue
        try:
            ts = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        by_kind.setdefault(name.lower().rsplit(".", 1)[-1], []).append((ts, f))
    deleted = 0
    for kind, backups in by_kind.items():
        backups.sort(key=lambda b: b[0], reverse=True)  # newest first
        held = sum(ts < cutoff for ts, _ in backups[:min_keep])
        if held:
            logger.warning("Kept %d .%s backup(s) older than %d days on Drive: fewer "
                           "than %d newer ones exist — are backups failing?",
                           held, kind, keep_days, min_keep)
        for ts, f in backups[min_keep:]:
            if ts >= cutoff:
                continue
            try:
                service.files().delete(fileId=f["id"], supportsAllDrives=True).execute()
                deleted += 1
            except Exception as e:
                logger.warning("Failed to delete Drive file %s: %s", f.get("name"), e)
    if deleted:
        logger.info("Pruned %d old backup(s) from Drive", deleted)
    return deleted


# ── Orchestrator used by db_backup.py ─────────────────────────────────────────

def mirror_to_gdrive(local_path: Path) -> None:
    """Fire-and-forget upload + retention. Called after each successful
    local dump. Errors logged, never propagated — we don't want Drive
    issues to mask a successful local backup."""
    if not _is_enabled():
        return
    upload_file(local_path)
    try:
        cleanup_old_backups(settings.GDRIVE_KEEP_DAYS)
    except Exception:
        logger.exception("Drive retention failed")
