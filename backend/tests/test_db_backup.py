"""Tests for the daily DB backup scheduler (backend/db_backup.py)."""
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend import db_backup


# ── URL parsing ────────────────────────────────────────────────────────────────

class TestParseDbUrl:
    def test_postgres_full_url(self):
        info = db_backup._parse_db_url("postgresql://alice:s3cret@db.example.com:5433/trading")
        assert info == {
            "scheme": "postgresql",
            "host": "db.example.com",
            "port": "5433",
            "user": "alice",
            "password": "s3cret",
            "dbname": "trading",
        }

    def test_postgres_with_driver_prefix(self):
        info = db_backup._parse_db_url("postgresql+psycopg2://bob:pwd@localhost/tj")
        # Driver suffix must be stripped — pg_dump doesn't understand '+psycopg2'
        assert info["scheme"] == "postgresql"
        assert info["port"] == "5432"  # default

    def test_postgres_url_encoded_password(self):
        info = db_backup._parse_db_url("postgresql://u:p%40ss%3Aword@h/d")
        assert info["password"] == "p@ss:word"

    def test_sqlite_relative(self):
        info = db_backup._parse_db_url("sqlite:///./test.db")
        assert info == {"scheme": "sqlite", "path": "./test.db"}

    def test_sqlite_memory(self):
        info = db_backup._parse_db_url("sqlite:///:memory:")
        assert info["scheme"] == "sqlite"


# Note: local-retention helpers (cleanup_old_backups, _latest_backup_mtime)
# were removed when the daemon moved to Drive-only. Drive retention is
# tested in test_gdrive_backup.py.


# ── make_backup (SQLite branch only — pg_dump needs real Postgres) ────────────

class TestMakeBackupSqlite:
    def test_copies_sqlite_file(self, tmp_path):
        src = tmp_path / "source.db"
        # Real SQLite file so the copy is meaningful and opens afterwards
        con = sqlite3.connect(src)
        con.execute("CREATE TABLE t (id INTEGER)")
        con.execute("INSERT INTO t VALUES (1), (2), (3)")
        con.commit()
        con.close()

        backup_dir = tmp_path / "backups"
        result = db_backup.make_backup(backup_dir, f"sqlite:///{src}")
        assert result is not None
        assert result.exists()
        assert result.suffix == ".db"
        assert result.parent == backup_dir

        # Copy must still be a valid DB
        con = sqlite3.connect(result)
        rows = con.execute("SELECT id FROM t ORDER BY id").fetchall()
        con.close()
        assert rows == [(1,), (2,), (3,)]

    def test_missing_sqlite_returns_none(self, tmp_path):
        backup_dir = tmp_path / "backups"
        result = db_backup.make_backup(backup_dir, f"sqlite:///{tmp_path}/nonexistent.db")
        assert result is None


class TestMakeBackupPostgres:
    def test_missing_pg_dump_returns_none(self, tmp_path):
        # Provide an executable path that definitely doesn't exist on PATH
        result = db_backup.make_backup(
            tmp_path, "postgresql://u:p@localhost/db",
            pg_dump="pg_dump_does_not_exist_12345",
        )
        assert result is None
        # No leftover files
        assert list(tmp_path.glob("*")) == []


# ── Scheduler helpers ──────────────────────────────────────────────────────────

class TestSecondsUntilNextMidnight:
    def test_positive_and_under_one_day(self):
        s = db_backup._seconds_until_next_midnight()
        assert 0 < s <= 86400

    def test_just_after_midnight(self):
        ref = datetime(2026, 4, 12, 0, 0, 1)
        s = db_backup._seconds_until_next_midnight(ref)
        # Just after midnight → nearly a full day until the next one
        assert 86395 <= s <= 86400

    def test_just_before_midnight(self):
        ref = datetime(2026, 4, 12, 23, 59, 0)
        s = db_backup._seconds_until_next_midnight(ref)
        assert 58 <= s <= 62


class TestMakeUploadsBackup:
    def test_zips_uploads_tree(self, tmp_path):
        """The uploads tree should land in a single zip in backup_dir,
        preserving relative paths so restore is portable."""
        uploads = tmp_path / "uploads"
        (uploads / "journal").mkdir(parents=True)
        (uploads / "journal" / "img1.png").write_bytes(b"png-bytes")
        (uploads / "trade_42").mkdir()
        (uploads / "trade_42" / "screenshot.jpg").write_bytes(b"jpg-bytes")

        backup_dir = tmp_path / "backups"
        result = db_backup.make_uploads_backup(backup_dir, uploads)
        assert result is not None
        assert result.parent == backup_dir
        assert result.suffix == ".zip"
        assert result.name.startswith("uploads_")

        import zipfile
        with zipfile.ZipFile(result) as zf:
            names = set(zf.namelist())
        # Forward slashes are how zipfile stores paths on all platforms
        assert "journal/img1.png" in names
        assert "trade_42/screenshot.jpg" in names

    def test_missing_uploads_returns_none(self, tmp_path):
        """Nothing to back up → return None quietly rather than creating
        an empty archive that cleanup would prune anyway."""
        result = db_backup.make_uploads_backup(tmp_path / "backups", tmp_path / "nope")
        assert result is None

    def test_empty_uploads_returns_none(self, tmp_path):
        empty = tmp_path / "uploads"
        empty.mkdir()
        assert db_backup.make_uploads_backup(tmp_path / "backups", empty) is None

    def test_atomic_tmp_rename_leaves_no_tmp_on_success(self, tmp_path):
        """A finished run must leave only the .zip, no stray .tmp."""
        uploads = tmp_path / "uploads"
        uploads.mkdir()
        (uploads / "a.txt").write_text("x")
        backup_dir = tmp_path / "backups"
        db_backup.make_uploads_backup(backup_dir, uploads)
        tmps = list(backup_dir.glob("*.tmp"))
        assert tmps == []


class TestDriveLatestBackupTime:
    """The catch-up decision now reads Drive instead of local mtimes."""

    def test_empty_drive_returns_none(self):
        from unittest.mock import patch
        with patch("backend.gdrive_backup.list_backups", return_value=[]):
            assert db_backup._drive_latest_backup_time() is None

    def test_returns_latest_drive_createdtime(self):
        from unittest.mock import patch
        files = [
            {"name": "trading_journal_2026-04-20_120000.dump",
             "createdTime": "2026-04-20T12:00:00Z"},
            {"name": "trading_journal_2026-04-25_010000.dump",
             "createdTime": "2026-04-25T01:00:00Z"},  # most recent
            {"name": "trading_journal_2026-04-22_180000.dump",
             "createdTime": "2026-04-22T18:00:00Z"},
        ]
        with patch("backend.gdrive_backup.list_backups", return_value=files):
            ts = db_backup._drive_latest_backup_time()
        assert ts is not None
        # The 2026-04-25 entry should win
        assert datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().startswith(
            "2026-04-25T01:00:00"
        )

    def test_ignores_unrelated_drive_files(self):
        """Files in the same folder that aren't ours (a human dropped a doc)
        must not be considered when picking the catch-up cutoff."""
        from unittest.mock import patch
        files = [
            {"name": "random_doc.txt", "createdTime": "2030-01-01T00:00:00Z"},
            {"name": "trading_journal_2026-04-25_010000.dump",
             "createdTime": "2026-04-25T01:00:00Z"},
        ]
        with patch("backend.gdrive_backup.list_backups", return_value=files):
            ts = db_backup._drive_latest_backup_time()
        # Should only see the .dump, not the unrelated 2030 doc
        assert ts is not None
        assert datetime.fromtimestamp(ts, tz=timezone.utc).year == 2026
