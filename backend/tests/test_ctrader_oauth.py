"""Tests for cTrader OAuth helpers (backend/ctrader_oauth.py)."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests

from backend import ctrader_oauth


# ── State store ──────────────────────────────────────────────────────────────

class TestStateStore:
    def test_issue_returns_unique_tokens(self):
        s = ctrader_oauth._StateStore()
        a = s.issue(user_id=1)
        b = s.issue(user_id=1)
        assert a != b
        assert len(a) >= 40  # URL-safe 32 bytes ≈ 43 chars

    def test_consume_returns_user_id_once(self):
        s = ctrader_oauth._StateStore()
        token = s.issue(user_id=42)
        assert s.consume(token) == 42
        # One-shot: second consume returns None (replay prevention)
        assert s.consume(token) is None

    def test_consume_unknown_token_returns_none(self):
        s = ctrader_oauth._StateStore()
        assert s.consume("definitely-not-a-real-token") is None

    def test_consume_expired_token_returns_none(self):
        s = ctrader_oauth._StateStore()
        token = s.issue(user_id=1)
        # Forge the creation timestamp to simulate a stale state
        with s._lock:
            entry = s._data[token]
            s._data[token] = ctrader_oauth._StateEntry(
                user_id=entry.user_id,
                created_at=time.time() - ctrader_oauth._STATE_TTL_SECONDS - 1,
            )
        assert s.consume(token) is None


# ── Authorize URL ────────────────────────────────────────────────────────────

class TestBuildAuthorizeUrl:
    def test_contains_required_params(self, monkeypatch):
        monkeypatch.setattr(ctrader_oauth.settings, "CTRADER_CLIENT_ID", "myclient")
        monkeypatch.setattr(ctrader_oauth.settings, "CTRADER_REDIRECT_URI", "https://app/cb")
        url = ctrader_oauth.build_authorize_url("STATE123")
        assert url.startswith(ctrader_oauth.AUTH_URL)
        assert "client_id=myclient" in url
        assert "redirect_uri=https%3A%2F%2Fapp%2Fcb" in url
        assert "state=STATE123" in url
        assert "scope=accounts" in url
        assert "response_type=code" in url


# ── Token exchange ───────────────────────────────────────────────────────────

def _mock_response(status: int, payload: dict | str):
    resp = MagicMock()
    resp.status_code = status
    if isinstance(payload, dict):
        resp.json.return_value = payload
        resp.text = str(payload)
    else:
        resp.text = payload
        resp.json.side_effect = ValueError
    return resp


class TestExchangeCode:
    def test_success_returns_bundle(self, monkeypatch):
        monkeypatch.setattr(ctrader_oauth.settings, "CTRADER_CLIENT_ID", "cid")
        monkeypatch.setattr(ctrader_oauth.settings, "CTRADER_CLIENT_SECRET", "csec")
        monkeypatch.setattr(ctrader_oauth.settings, "CTRADER_REDIRECT_URI", "http://cb")

        def fake_post(url, data, timeout):
            assert url == ctrader_oauth.TOKEN_URL
            assert data["grant_type"] == "authorization_code"
            assert data["code"] == "THECODE"
            return _mock_response(200, {
                "access_token": "atk", "refresh_token": "rtk", "expires_in": 3600,
            })

        with patch.object(requests, "post", fake_post):
            bundle = ctrader_oauth.exchange_code("THECODE")

        assert bundle.access_token == "atk"
        assert bundle.refresh_token == "rtk"
        # Expires_at is UTC and roughly +1h from now
        delta = (bundle.expires_at - datetime.now(timezone.utc)).total_seconds()
        assert 3500 < delta < 3700

    def test_failure_raises_oauth_error(self):
        with patch.object(requests, "post", lambda *a, **kw: _mock_response(400, "bad")):
            with pytest.raises(ctrader_oauth.OAuthError):
                ctrader_oauth.exchange_code("bad-code")

    def test_network_failure_raises_oauth_error(self):
        def boom(*a, **kw):
            raise requests.ConnectionError("network down")
        with patch.object(requests, "post", boom):
            with pytest.raises(ctrader_oauth.OAuthError):
                ctrader_oauth.exchange_code("x")


class TestRefreshToken:
    def test_rejected_refresh_raises_needs_reauth(self):
        """A 400/401 on a refresh-token grant means the refresh token itself
        is no longer valid — distinct from a transient network blip. We have
        to surface this as NeedsReauthError so the sync loop can flip the
        account's needs_reauth flag."""
        with patch.object(requests, "post", lambda *a, **kw: _mock_response(400, "invalid_grant")):
            with pytest.raises(ctrader_oauth.NeedsReauthError):
                ctrader_oauth.refresh_token("expired-rt")

    def test_refresh_success_returns_new_bundle(self):
        with patch.object(requests, "post", lambda *a, **kw: _mock_response(200, {
            "access_token": "new_atk", "refresh_token": "new_rtk", "expires_in": 1800,
        })):
            bundle = ctrader_oauth.refresh_token("old_rtk")
        assert bundle.access_token == "new_atk"
        assert bundle.refresh_token == "new_rtk"


# ── refresh_if_needed (DB-aware) ──────────────────────────────────────────────

class _FakeAccount:
    """Just enough to satisfy `refresh_if_needed` without pulling in SQLAlchemy.

    Tokens are stored as plaintext: this fake bypasses the EncryptedString
    TypeDecorator (which only runs at the SQL boundary), so we mimic the
    post-load state the production code sees — already-decrypted strings.
    """
    def __init__(self, access, refresh, expires_at, needs_reauth=False):
        self.id = 1
        self.ctrader_access_token = access
        self.ctrader_refresh_token = refresh
        self.ctrader_token_expires_at = expires_at
        self.ctrader_needs_reauth = needs_reauth


class _FakeDB:
    def __init__(self):
        self.committed = 0
    def commit(self):
        self.committed += 1
    def refresh(self, obj):
        # Real Session.refresh re-reads the row; the no-op here means the fake
        # account keeps its in-memory state (no parallel writer in these tests).
        pass


class TestRefreshIfNeeded:
    def test_returns_existing_token_when_still_valid(self):
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        acc = _FakeAccount("atk", "rtk", future)
        db = _FakeDB()
        token = ctrader_oauth.refresh_if_needed(db, acc)
        assert token == "atk"
        # No refresh happened → no DB commit
        assert db.committed == 0

    def test_refreshes_when_expiring_soon(self):
        soon = datetime.now(timezone.utc) + timedelta(minutes=1)  # < margin
        acc = _FakeAccount("old_atk", "old_rtk", soon)
        db = _FakeDB()
        with patch.object(ctrader_oauth, "refresh_token", return_value=ctrader_oauth.TokenBundle(
            access_token="new_atk", refresh_token="new_rtk",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )):
            token = ctrader_oauth.refresh_if_needed(db, acc)
        assert token == "new_atk"
        # _FakeAccount bypasses the column type, so the assignment in
        # refresh_if_needed lands as plaintext — matches production behaviour
        # where readers see the post-decrypt value.
        assert acc.ctrader_access_token == "new_atk"
        assert acc.ctrader_refresh_token == "new_rtk"
        assert acc.ctrader_needs_reauth is False
        assert db.committed == 1

    def test_refreshes_when_no_access_token_stored(self):
        """If the access token column is empty (e.g. just linked), we should
        refresh proactively rather than returning None."""
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        acc = _FakeAccount(None, "rtk", future)
        db = _FakeDB()
        with patch.object(ctrader_oauth, "refresh_token", return_value=ctrader_oauth.TokenBundle(
            access_token="fresh_atk", refresh_token="fresh_rtk",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )):
            token = ctrader_oauth.refresh_if_needed(db, acc)
        assert token == "fresh_atk"

    def test_marks_needs_reauth_when_refresh_fails(self):
        """A hard failure (invalid refresh token) must flip the flag and
        re-raise so the sync loop can skip the account cleanly."""
        soon = datetime.now(timezone.utc) + timedelta(seconds=30)
        acc = _FakeAccount("old_atk", "dead_rtk", soon)
        db = _FakeDB()
        with patch.object(ctrader_oauth, "refresh_token",
                          side_effect=ctrader_oauth.NeedsReauthError("invalid_grant")):
            with pytest.raises(ctrader_oauth.NeedsReauthError):
                ctrader_oauth.refresh_if_needed(db, acc)
        assert acc.ctrader_needs_reauth is True
        assert db.committed == 1

    def test_no_refresh_token_raises_needs_reauth(self):
        acc = _FakeAccount(None, None, None)
        db = _FakeDB()
        with pytest.raises(ctrader_oauth.NeedsReauthError):
            ctrader_oauth.refresh_if_needed(db, acc)

    def test_refresh_survives_db_refresh_failure(self):
        """db.refresh can raise (account deleted mid-cycle / detached / transient
        DB error). That must NOT escape refresh_if_needed uncaught — we proceed
        with the in-memory token state instead of crashing the sync."""
        soon = datetime.now(timezone.utc) + timedelta(seconds=30)  # stale → refresh
        acc = _FakeAccount("old_atk", "old_rtk", soon)

        class _RaisingDB:
            def __init__(self):
                self.committed = 0
            def commit(self):
                self.committed += 1
            def refresh(self, obj):
                raise RuntimeError("instance is not persistent")

        db = _RaisingDB()
        with patch.object(ctrader_oauth, "refresh_token", return_value=ctrader_oauth.TokenBundle(
            access_token="new_atk", refresh_token="new_rtk",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )):
            token = ctrader_oauth.refresh_if_needed(db, acc)
        assert token == "new_atk"

    def test_reread_under_lock_skips_refresh_when_parallel_worker_already_rotated(self):
        """Concurrent-refresh guard: Spotware rotates the refresh token on every
        use, so two parallel syncs both POSTing it would invalidate each other
        (loser → 400 → needs_reauth). After taking the per-account lock,
        refresh_if_needed must RE-READ the row and, if a parallel worker already
        rotated the token, use the fresh one without POSTing again."""
        soon = datetime.now(timezone.utc) + timedelta(seconds=30)  # stale → would refresh
        acc = _FakeAccount("old_atk", "old_rtk", soon)

        class _RefreshingDB:
            def __init__(self):
                self.committed = 0
            def commit(self):
                self.committed += 1
            def refresh(self, obj):
                # Simulate the winning parallel worker having rotated + committed.
                obj.ctrader_access_token = "winner_atk"
                obj.ctrader_refresh_token = "winner_rtk"
                obj.ctrader_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)

        db = _RefreshingDB()
        with patch.object(ctrader_oauth, "refresh_token") as mock_refresh:
            token = ctrader_oauth.refresh_if_needed(db, acc)
        mock_refresh.assert_not_called()
        assert token == "winner_atk"
