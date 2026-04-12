"""Tests for the daily DB backup scheduler (backend/db_backup.py)."""
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta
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


# ── Retention ──────────────────────────────────────────────────────────────────

class TestCleanupOldBackups:
    def _make_file(self, dir_path: Path, name: str, age_days: float) -> Path:
        p = dir_path / name
        p.write_bytes(b"x")
        age_sec = age_days * 86400
        mtime = time.time() - age_sec
        os.utime(p, (mtime, mtime))
        return p

    def test_deletes_older_than_keep_days(self, tmp_path):
        old = self._make_file(tmp_path, "trading_journal_old.dump", age_days=10)
        fresh = self._make_file(tmp_path, "trading_journal_new.dump", age_days=1)
        deleted = db_backup.cleanup_old_backups(tmp_path, keep_days=5)
        assert deleted == 1
        assert not old.exists()
        assert fresh.exists()

    def test_keeps_file_exactly_at_boundary(self, tmp_path):
        # Boundary is strictly-older-than cutoff, so a file right at the edge stays
        boundary = self._make_file(tmp_path, "boundary.dump", age_days=4.99)
        db_backup.cleanup_old_backups(tmp_path, keep_days=5)
        assert boundary.exists()

    def test_ignores_unrelated_extensions(self, tmp_path):
        note = self._make_file(tmp_path, "note.txt", age_days=100)
        db_backup.cleanup_old_backups(tmp_path, keep_days=5)
        # Only .dump and .db are pruned — other files are left alone
        assert note.exists()

    def test_ignores_tmp_files(self, tmp_path):
        # In-progress dumps end in .tmp and must not be touched by retention
        tmp = self._make_file(tmp_path, "trading_journal_wip.dump.tmp", age_days=100)
        db_backup.cleanup_old_backups(tmp_path, keep_days=5)
        assert tmp.exists()

    def test_missing_directory_is_noop(self, tmp_path):
        assert db_backup.cleanup_old_backups(tmp_path / "nope", keep_days=5) == 0

    def test_zero_keep_days_deletes_everything(self, tmp_path):
        f = self._make_file(tmp_path, "a.dump", age_days=0.01)
        db_backup.cleanup_old_backups(tmp_path, keep_days=0)
        assert not f.exists()

    def test_deletes_sqlite_backups_too(self, tmp_path):
        old_sqlite = self._make_file(tmp_path, "sqlite_old.db", age_days=10)
        db_backup.cleanup_old_backups(tmp_path, keep_days=5)
        assert not old_sqlite.exists()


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


class TestLatestBackupMtime:
    def test_empty_dir_returns_none(self, tmp_path):
        assert db_backup._latest_backup_mtime(tmp_path) is None

    def test_missing_dir_returns_none(self, tmp_path):
        assert db_backup._latest_backup_mtime(tmp_path / "nope") is None

    def test_returns_latest_mtime(self, tmp_path):
        (tmp_path / "old.dump").write_bytes(b"x")
        old_mtime = time.time() - 86400
        os.utime(tmp_path / "old.dump", (old_mtime, old_mtime))
        (tmp_path / "new.dump").write_bytes(b"x")
        latest = db_backup._latest_backup_mtime(tmp_path)
        assert latest is not None
        # The "new" file was touched just now, so latest ≈ now
        assert abs(latest - time.time()) < 5
