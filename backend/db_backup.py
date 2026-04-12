"""Automatic daily DB backup.

Started from main.lifespan as a background thread. At every local midnight,
runs pg_dump (or a file copy for SQLite in dev/tests) and then prunes dumps
older than settings.BACKUP_KEEP_DAYS. A catch-up backup runs on first
startup so a midnight restart doesn't miss the window.

pg_dump must be available: either on PATH, or override via settings.PG_DUMP_PATH.
On Windows PostgreSQL installs the binary lives under
``C:\\Program Files\\PostgreSQL\\<ver>\\bin\\pg_dump.exe``.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse, unquote

from .config import settings

logger = logging.getLogger(__name__)


# ── DB URL parsing ─────────────────────────────────────────────────────────────

def _parse_db_url(url: str) -> dict:
    """Split a SQLAlchemy-style URL into connection parts.

    ``postgresql+psycopg2://user:pwd@host:5432/db`` → individual fields;
    ``sqlite:///./test.db`` → {"scheme": "sqlite", "path": "./test.db"}.
    """
    parsed = urlparse(url)
    scheme = parsed.scheme.split("+", 1)[0]  # strip driver: postgresql+psycopg2 → postgresql
    if scheme.startswith("sqlite"):
        # sqlite:/// is 3 slashes for relative, 4 for absolute on *nix
        path = url.split("://", 1)[1]
        if path.startswith("/"):
            path = path[1:]
        return {"scheme": "sqlite", "path": path}
    return {
        "scheme": scheme,
        "host": parsed.hostname or "localhost",
        "port": str(parsed.port or 5432),
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "dbname": (parsed.path or "/").lstrip("/"),
    }


# ── Backup creation ────────────────────────────────────────────────────────────

def _timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H%M%S")


def make_backup(backup_dir: Path, db_url: str, pg_dump: str = "pg_dump") -> Path | None:
    """Write a new dump into ``backup_dir``. Returns the path, or None on failure.

    Writes to a ``.tmp`` sibling first, then atomically renames to the final
    name — so a crash mid-dump never leaves a half-written file that cleanup
    could confuse for a valid backup.
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    info = _parse_db_url(db_url)

    if info["scheme"] == "sqlite":
        src = Path(info["path"])
        if not src.exists():
            logger.warning("SQLite DB not found, skipping backup: %s", src)
            return None
        final = backup_dir / f"sqlite_{_timestamp()}.db"
        tmp = final.with_suffix(final.suffix + ".tmp")
        shutil.copy2(src, tmp)
        tmp.replace(final)
        logger.info("SQLite backup created: %s (%.1f KB)", final, final.stat().st_size / 1024)
        return final

    if info["scheme"] != "postgresql":
        logger.warning("Unsupported DB scheme for backup: %s", info["scheme"])
        return None

    final = backup_dir / f"trading_journal_{_timestamp()}.dump"
    tmp = final.with_suffix(final.suffix + ".tmp")
    env = {**os.environ, "PGPASSWORD": info["password"]}
    cmd = [
        pg_dump, "-Fc",
        "-h", info["host"], "-p", info["port"],
        "-U", info["user"], "-d", info["dbname"],
        "-f", str(tmp),
    ]
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        logger.error("pg_dump not found (looked for %r). Install PostgreSQL client or set PG_DUMP_PATH.", pg_dump)
        return None
    except subprocess.TimeoutExpired:
        logger.error("pg_dump timed out after 600s — is the DB reachable?")
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return None

    if result.returncode != 0:
        logger.error("pg_dump failed (rc=%d): %s", result.returncode, result.stderr.strip()[:500])
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return None

    tmp.replace(final)
    logger.info("DB backup created: %s (%.1f MB)", final, final.stat().st_size / 1e6)
    return final


# ── Retention ─────────────────────────────────────────────────────────────────

_BACKUP_EXTENSIONS = (".dump", ".db")


def cleanup_old_backups(backup_dir: Path, keep_days: int) -> int:
    """Delete backup files older than ``keep_days``. Returns number deleted.

    Uses file mtime rather than parsing the timestamp out of the filename so
    it keeps working if the naming scheme ever changes. Ignores ``.tmp``
    files — they either belong to an in-progress dump or were orphaned on a
    crash and are cheap to leave for manual review.
    """
    if not backup_dir.exists():
        return 0
    cutoff = time.time() - max(0, keep_days) * 86400
    deleted = 0
    for f in backup_dir.iterdir():
        if not f.is_file():
            continue
        if f.suffix not in _BACKUP_EXTENSIONS:
            continue
        if f.stat().st_mtime >= cutoff:
            continue
        try:
            f.unlink()
            deleted += 1
        except OSError as e:
            logger.warning("Failed to delete old backup %s: %s", f, e)
    return deleted


def _latest_backup_mtime(backup_dir: Path) -> float | None:
    if not backup_dir.exists():
        return None
    latest = 0.0
    for f in backup_dir.iterdir():
        if f.is_file() and f.suffix in _BACKUP_EXTENSIONS:
            latest = max(latest, f.stat().st_mtime)
    return latest or None


# ── Scheduler thread ───────────────────────────────────────────────────────────

def _mirror_to_gdrive_safe(local_path: Path) -> None:
    """Invoke the Google Drive mirror if it's configured. Separate helper
    so a crash there can't nuke the scheduler loop."""
    try:
        from . import gdrive_backup
        gdrive_backup.mirror_to_gdrive(local_path)
    except Exception:
        logger.exception("Drive mirror failed for %s", local_path)


def _seconds_until_next_midnight(now: datetime | None = None) -> float:
    """Seconds from ``now`` (local time) to the next 00:00."""
    now = now or datetime.now()
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (tomorrow - now).total_seconds()


def start_backup_thread(stop_event: threading.Event | None = None) -> threading.Thread | None:
    """Start the daily backup daemon. No-op if disabled in settings.

    Returns the thread handle (for tests) or None if backups are disabled.
    """
    if not settings.BACKUP_ENABLED:
        logger.info("Automatic DB backup disabled (BACKUP_ENABLED=false)")
        return None

    backup_dir = Path(settings.BACKUP_DIR)
    db_url = settings.DATABASE_URL
    keep_days = settings.BACKUP_KEEP_DAYS
    pg_dump = settings.PG_DUMP_PATH
    stop = stop_event or threading.Event()

    def _loop():
        # Catch-up: if we haven't backed up in the last 24h, do it now so that
        # a restart past the scheduled hour doesn't silently skip a day.
        latest = _latest_backup_mtime(backup_dir)
        if latest is None or (time.time() - latest) > 23 * 3600:
            logger.info("Running catch-up backup on startup")
            try:
                path = make_backup(backup_dir, db_url, pg_dump)
                cleanup_old_backups(backup_dir, keep_days)
                if path is not None:
                    _mirror_to_gdrive_safe(path)
            except Exception:
                logger.exception("Startup catch-up backup failed")

        while not stop.is_set():
            wait_s = _seconds_until_next_midnight()
            logger.info("Next DB backup in %.1f h", wait_s / 3600)
            if stop.wait(wait_s):
                break
            try:
                path = make_backup(backup_dir, db_url, pg_dump)
                deleted = cleanup_old_backups(backup_dir, keep_days)
                if deleted:
                    logger.info("Pruned %d old backup(s)", deleted)
                if path is not None:
                    _mirror_to_gdrive_safe(path)
            except Exception:
                logger.exception("Scheduled backup failed")

    t = threading.Thread(target=_loop, daemon=True, name="db-backup")
    t.start()
    return t
