"""Tests for the offsite Drive backup module.

The Drive API is mocked wholesale — no real network calls. We verify
enable-gating, upload, retention filtering (age + backup-name guard), and
that failures stay contained.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from backend import gdrive_backup


@pytest.fixture
def enabled_settings(tmp_path, monkeypatch):
    """Fully configure Drive backup settings and point SA at a dummy file
    on disk so _get_service() gets past the file-exists check."""
    sa_path = tmp_path / "sa.json"
    sa_path.write_text('{"type": "service_account"}')
    monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_BACKUP_ENABLED", True)
    monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_SERVICE_ACCOUNT_JSON", str(sa_path))
    monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_FOLDER_ID", "FOLDER_ID")
    monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_KEEP_DAYS", 30)
    return tmp_path


# ── Feature gate ──────────────────────────────────────────────────────────────

class TestEnabled:
    def test_disabled_when_flag_off(self, monkeypatch):
        """Flipping the flag off hides the feature regardless of other
        creds being present (local .env might have them set for real use)."""
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_BACKUP_ENABLED", False)
        assert gdrive_backup._is_enabled() is False

    def test_enabled_requires_all_three_fields(self, monkeypatch):
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_BACKUP_ENABLED", True)
        # Missing SA path and folder — should still be disabled
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_SERVICE_ACCOUNT_JSON", "")
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_FOLDER_ID", "")
        assert gdrive_backup._is_enabled() is False

    def test_missing_sa_file_returns_none(self, monkeypatch):
        """SA fallback path fails cleanly when the file is gone. Disable
        OAuth creds explicitly so this test exercises the SA branch even
        when the dev environment has OAuth configured."""
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_BACKUP_ENABLED", True)
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_OAUTH_CLIENT_ID", "")
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_OAUTH_CLIENT_SECRET", "")
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_OAUTH_REFRESH_TOKEN", "")
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_SERVICE_ACCOUNT_JSON",
                            "C:/definitely/not/there.json")
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_FOLDER_ID", "X")
        assert gdrive_backup._get_service() is None


# ── Upload ────────────────────────────────────────────────────────────────────

class TestUploadFile:
    def test_upload_returns_file_id(self, enabled_settings):
        local = enabled_settings / "trading_journal_2026-04-12_120000.dump"
        local.write_bytes(b"fake pg_dump")

        # Mock the chain files().create().execute() → returns a file dict
        service = MagicMock()
        service.files.return_value.create.return_value.execute.return_value = {
            "id": "DRIVE_ID_1", "name": local.name, "size": 12,
        }

        with patch.object(gdrive_backup, "_get_service", return_value=service):
            file_id = gdrive_backup.upload_file(local)

        assert file_id == "DRIVE_ID_1"
        # Verify we passed the correct parent folder
        call_kwargs = service.files.return_value.create.call_args.kwargs
        assert call_kwargs["body"]["parents"] == ["FOLDER_ID"]
        assert call_kwargs["body"]["name"] == local.name

    def test_upload_returns_none_when_disabled(self, tmp_path, monkeypatch):
        """Explicit disable overrides anything that might already be
        configured in the dev environment."""
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_BACKUP_ENABLED", False)
        local = tmp_path / "x.dump"
        local.write_bytes(b"x")
        assert gdrive_backup.upload_file(local) is None

    def test_upload_failure_is_contained(self, enabled_settings):
        local = enabled_settings / "x.dump"
        local.write_bytes(b"x")
        service = MagicMock()
        service.files.return_value.create.return_value.execute.side_effect = Exception("network")
        with patch.object(gdrive_backup, "_get_service", return_value=service):
            assert gdrive_backup.upload_file(local) is None


# ── Retention ─────────────────────────────────────────────────────────────────

def _drive_file(name, age_days):
    """Helper: build a fake Drive files().list() entry with an ISO createdTime."""
    created = datetime.now(timezone.utc) - timedelta(days=age_days)
    return {
        "id": f"id-{name}-{age_days}",
        "name": name,
        "createdTime": created.isoformat().replace("+00:00", "Z"),
    }


class TestCleanup:
    def _service_with_files(self, files):
        service = MagicMock()
        service.files.return_value.list.return_value.execute.return_value = {"files": files}
        return service

    def test_deletes_old_keeps_recent(self, enabled_settings):
        files = [
            _drive_file("trading_journal_old.dump", age_days=45),
            _drive_file("trading_journal_new.dump", age_days=3),
        ]
        service = self._service_with_files(files)
        with patch.object(gdrive_backup, "_get_service", return_value=service):
            deleted = gdrive_backup.cleanup_old_backups(keep_days=30, min_keep=0)
        assert deleted == 1
        # Only the old one was actually deleted on the Drive side
        delete_calls = service.files.return_value.delete.call_args_list
        assert len(delete_calls) == 1
        assert delete_calls[0].kwargs["fileId"] == files[0]["id"]

    def test_guard_against_unrelated_files(self, enabled_settings):
        """A human-dropped file in the same Drive folder must not get
        deleted by our retention logic — we only touch .dump / sqlite_*.db."""
        files = [
            _drive_file("not-a-backup.pdf", age_days=200),
            _drive_file("sqlite_dev.db", age_days=200),
        ]
        service = self._service_with_files(files)
        with patch.object(gdrive_backup, "_get_service", return_value=service):
            deleted = gdrive_backup.cleanup_old_backups(keep_days=30, min_keep=0)
        assert deleted == 1  # only the sqlite backup
        deleted_id = service.files.return_value.delete.call_args.kwargs["fileId"]
        assert deleted_id == files[1]["id"]

    def test_uploads_zip_is_pruned_too(self, enabled_settings):
        """uploads_*.zip snapshots should be retention-targeted so the
        Drive folder doesn't accumulate forever while DB dumps are."""
        files = [
            _drive_file("uploads_2025-01-01_000000.zip", age_days=200),
            _drive_file("uploads_2026-04-10_000000.zip", age_days=3),
            _drive_file("random-photo.zip", age_days=200),  # not ours — ignored
        ]
        service = self._service_with_files(files)
        with patch.object(gdrive_backup, "_get_service", return_value=service):
            deleted = gdrive_backup.cleanup_old_backups(keep_days=30, min_keep=0)
        assert deleted == 1
        assert service.files.return_value.delete.call_args.kwargs["fileId"] == files[0]["id"]

    def test_disabled_cleanup_is_noop(self):
        """With feature off, cleanup must not make any Drive calls."""
        # No settings fixture → feature disabled
        with patch.object(gdrive_backup, "_get_service", return_value=None) as p:
            assert gdrive_backup.cleanup_old_backups(keep_days=7) == 0
            p.assert_called_once()

    def test_individual_delete_failure_continues(self, enabled_settings):
        """One Drive delete failing shouldn't abort the whole cleanup pass."""
        files = [
            _drive_file("trading_journal_a.dump", age_days=60),
            _drive_file("trading_journal_b.dump", age_days=60),
        ]
        service = self._service_with_files(files)
        # First delete raises, second succeeds
        service.files.return_value.delete.return_value.execute.side_effect = [
            Exception("drive 500"), None,
        ]
        with patch.object(gdrive_backup, "_get_service", return_value=service):
            deleted = gdrive_backup.cleanup_old_backups(keep_days=30, min_keep=0)
        assert deleted == 1  # second one succeeded

    def test_default_retention_is_seven_days(self):
        """Without a .env override, Drive keeps 7 days of backups."""
        from backend.config import Settings
        assert Settings.model_fields["GDRIVE_KEEP_DAYS"].default == 7

    def test_newest_backups_survive_when_expired(self, enabled_settings, caplog):
        """If nightly dumps start failing, the short window must not age the
        last good copies out of Drive: the newest 3 of a kind always stay."""
        files = [_drive_file("trading_journal_x.dump", age_days=d) for d in (10, 11, 12, 13)]
        service = self._service_with_files(files)
        with patch.object(gdrive_backup, "_get_service", return_value=service):
            deleted = gdrive_backup.cleanup_old_backups(keep_days=5)
        assert deleted == 1  # only the oldest
        assert service.files.return_value.delete.call_args.kwargs["fileId"] == files[3]["id"]
        assert "are backups failing" in caplog.text

    def test_newest_kept_per_kind(self, enabled_settings):
        """Fresh DB dumps don't use up the uploads zips' floor (and vice versa)."""
        files = [
            *(_drive_file("trading_journal_x.dump", age_days=d) for d in (1, 2, 3, 10)),
            _drive_file("uploads_x.zip", age_days=10),
            _drive_file("uploads_x.zip", age_days=11),
        ]
        service = self._service_with_files(files)
        with patch.object(gdrive_backup, "_get_service", return_value=service):
            deleted = gdrive_backup.cleanup_old_backups(keep_days=5)
        assert deleted == 1  # the 10-day dump; both zips are their kind's newest
        assert service.files.return_value.delete.call_args.kwargs["fileId"] == files[3]["id"]


# ── Orchestrator ──────────────────────────────────────────────────────────────

class TestMirror:
    def test_mirror_calls_upload_and_cleanup(self, enabled_settings):
        local = enabled_settings / "trading_journal.dump"
        local.write_bytes(b"x")
        with patch.object(gdrive_backup, "upload_file") as upload, \
             patch.object(gdrive_backup, "cleanup_old_backups") as cleanup:
            gdrive_backup.mirror_to_gdrive(local)
        upload.assert_called_once_with(local)
        cleanup.assert_called_once()

    def test_mirror_noop_when_disabled(self, tmp_path, monkeypatch):
        """With the flag off, mirror makes zero Drive calls even if local
        .env happens to have other Drive settings populated."""
        monkeypatch.setattr(gdrive_backup.settings, "GDRIVE_BACKUP_ENABLED", False)
        with patch.object(gdrive_backup, "upload_file") as upload, \
             patch.object(gdrive_backup, "cleanup_old_backups") as cleanup:
            gdrive_backup.mirror_to_gdrive(tmp_path / "x.dump")
        upload.assert_not_called()
        cleanup.assert_not_called()
