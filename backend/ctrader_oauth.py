"""cTrader Open API OAuth helpers.

Spotware uses textbook OAuth 2.0 authorization-code flow. Users are sent to
``connect.spotware.com/apps/auth`` where they sign in and grant our app the
``accounts`` scope, then bounced back to our ``/api/accounts/ctrader/callback``
endpoint with a short-lived ``code``. We exchange that for an access token
(hour-ish lifetime) and a refresh token (long-lived, rotated on every refresh).

This module is protocol-only — no FastAPI, no DB writes. The router layer
uses these helpers; the sync engine uses ``refresh_if_needed`` to always get
a valid token before touching the protobuf API.
"""
from __future__ import annotations

import logging
import secrets
import threading
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests
from sqlalchemy.orm import Session

from .config import settings

logger = logging.getLogger(__name__)

# ── Endpoints ─────────────────────────────────────────────────────────────────
# Spotware hosts both auth and token exchange on the same domain. These are
# stable URLs — hard-coding is fine and avoids a misconfigured env shooting us
# in the foot.
AUTH_URL = "https://connect.spotware.com/apps/auth"
TOKEN_URL = "https://connect.spotware.com/apps/token"
TRADING_ACCOUNTS_URL = "https://api.spotware.com/connect/tradingaccounts"

# Refresh proactively when the access token has <5 min left — the sync cycle
# takes a few seconds, and we want to avoid a mid-flight 401.
_REFRESH_MARGIN = timedelta(minutes=5)

# OAuth state TTL. Users usually authorize in under a minute; anything longer
# is a stale/abandoned flow we don't want to keep accepting.
_STATE_TTL_SECONDS = 10 * 60


# ── In-memory state store ─────────────────────────────────────────────────────
# One FastAPI worker → process-local dict is enough. If we ever scale to
# multiple workers, swap this for Redis (same interface, different backend).

@dataclass(frozen=True)
class _StateEntry:
    user_id: int
    created_at: float


class _StateStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, _StateEntry] = {}

    def issue(self, user_id: int) -> str:
        """Mint a fresh state token for this user. Returned string is
        URL-safe random bytes, not guessable."""
        self._prune()
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._data[token] = _StateEntry(user_id=user_id, created_at=time.time())
        return token

    def consume(self, token: str) -> Optional[int]:
        """Remove and return the associated user_id, or None if the state
        is unknown or expired. One-shot by design — replay prevention."""
        self._prune()
        with self._lock:
            entry = self._data.pop(token, None)
        if entry is None:
            return None
        if time.time() - entry.created_at > _STATE_TTL_SECONDS:
            return None
        return entry.user_id

    def _prune(self) -> None:
        """Drop expired entries so the dict doesn't grow unbounded."""
        cutoff = time.time() - _STATE_TTL_SECONDS
        with self._lock:
            for k in [k for k, v in self._data.items() if v.created_at < cutoff]:
                self._data.pop(k, None)


_state_store = _StateStore()


def issue_state(user_id: int) -> str:
    return _state_store.issue(user_id)


def consume_state(token: str) -> Optional[int]:
    return _state_store.consume(token)


# ── Authorize URL ─────────────────────────────────────────────────────────────

def build_authorize_url(state: str) -> str:
    """Spotware OAuth authorize endpoint for the sign-in redirect.

    We request ``scope=accounts`` only — we don't trade via OAuth in v1, so no
    need for the ``trading`` scope (which users would rightfully be nervous to
    grant).
    """
    params = {
        "client_id": settings.CTRADER_CLIENT_ID,
        "redirect_uri": settings.CTRADER_REDIRECT_URI,
        "scope": "accounts",
        "response_type": "code",
        "state": state,
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


# ── Token exchange / refresh ──────────────────────────────────────────────────

class OAuthError(RuntimeError):
    """Spotware rejected the token request. Detail goes into the message."""


class NeedsReauthError(RuntimeError):
    """Refresh token is no longer valid — only a full OAuth re-flow will fix it."""


@dataclass
class TokenBundle:
    access_token: str
    refresh_token: str
    expires_at: datetime            # UTC, timezone-aware

    @classmethod
    def from_response(cls, payload: dict) -> "TokenBundle":
        # Spotware returns expires_in in seconds. Compute an absolute UTC
        # instant so downstream code doesn't juggle relative timing.
        expires_in = int(payload.get("expires_in", 0))
        return cls(
            access_token=payload["access_token"],
            refresh_token=payload["refresh_token"],
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
        )


def exchange_code(code: str) -> TokenBundle:
    """Trade an authorization code for the first token pair."""
    return _post_token({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.CTRADER_REDIRECT_URI,
        "client_id": settings.CTRADER_CLIENT_ID,
        "client_secret": settings.CTRADER_CLIENT_SECRET,
    })


def refresh_token(rt: str) -> TokenBundle:
    """Swap a refresh token for a new token pair. Spotware always rotates,
    so the caller MUST persist the new refresh token."""
    return _post_token({
        "grant_type": "refresh_token",
        "refresh_token": rt,
        "client_id": settings.CTRADER_CLIENT_ID,
        "client_secret": settings.CTRADER_CLIENT_SECRET,
    })


def _post_token(data: dict) -> TokenBundle:
    try:
        resp = requests.post(TOKEN_URL, data=data, timeout=15)
    except requests.RequestException as e:
        raise OAuthError(f"Token endpoint unreachable: {e}") from e
    if resp.status_code != 200:
        # Log the body but mask the secret in case it leaks
        safe = {k: ("***" if k == "client_secret" else v) for k, v in data.items()}
        logger.warning("Spotware token exchange failed (rc=%d) for %s: %s",
                       resp.status_code, safe.get("grant_type"), resp.text[:500])
        # Distinguish "refresh_token no longer accepted" from transient errors
        # so the caller can flip needs_reauth vs retry later.
        if data.get("grant_type") == "refresh_token" and resp.status_code in (400, 401):
            raise NeedsReauthError(resp.text[:200])
        raise OAuthError(f"status={resp.status_code} body={resp.text[:200]}")
    return TokenBundle.from_response(resp.json())


def list_trading_accounts(access_token: str) -> list[dict]:
    """Return the trading accounts visible under this OAuth token.

    Each item is a dict with keys including ``accountId`` (ctidTraderAccountId),
    ``brokerName``, ``accountNumber``, ``live`` (bool), ``balance``,
    ``depositCurrency``, etc. Shape comes straight from Spotware.
    """
    try:
        resp = requests.get(
            TRADING_ACCOUNTS_URL,
            params={"access_token": access_token},
            timeout=15,
        )
    except requests.RequestException as e:
        raise OAuthError(f"Trading accounts endpoint unreachable: {e}") from e
    if resp.status_code != 200:
        raise OAuthError(f"Failed to list accounts: {resp.status_code} {resp.text[:200]}")
    body = resp.json()
    # Spotware returns {"data": [...]}
    return body.get("data", body) if isinstance(body, dict) else body


# ── DB-aware refresh helper for the sync loop ─────────────────────────────────

# Per-account refresh serialization. Spotware rotates the refresh token on
# every use — two threads (the sync loop + a manual connect-ctrader/sync-all
# trigger) refreshing the same account concurrently would each POST the same
# refresh token; whoever lands second sends an already-invalidated token, gets
# 400, and the account is wrongly flagged needs_reauth. A process-local lock per
# account_id makes the read-token/refresh/persist block atomic.
_refresh_locks: dict[int, threading.Lock] = {}
_refresh_locks_guard = threading.Lock()


def _account_refresh_lock(account_id: int) -> threading.Lock:
    with _refresh_locks_guard:
        lock = _refresh_locks.get(account_id)
        if lock is None:
            lock = threading.Lock()
            _refresh_locks[account_id] = lock
        return lock


def refresh_if_needed(db: Session, account) -> str:
    """Return a currently-valid access token for ``account``, refreshing and
    persisting new tokens if the stored one is close to expiry or already gone.

    Serializes per account so concurrent syncs never both spend the rotating
    refresh token. Raises :class:`NeedsReauthError` and flips
    ``account.ctrader_needs_reauth`` if the refresh itself fails — the sync loop
    skips that account until the user reconnects via the UI.
    """
    if not account.ctrader_refresh_token:
        raise NeedsReauthError("No refresh token on file")

    def _still_valid() -> bool:
        # Tokens auto-decrypted by EncryptedString on load.
        access = account.ctrader_access_token
        expires_at = account.ctrader_token_expires_at
        # Normalize naive timestamps (SQLite) to UTC.
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return bool(
            access
            and expires_at is not None
            and expires_at - datetime.now(timezone.utc) > _REFRESH_MARGIN
        )

    # Fast path: skip the lock entirely when the cached token is clearly good.
    if _still_valid():
        return account.ctrader_access_token

    with _account_refresh_lock(account.id):
        # Re-read under the lock: a parallel worker may have rotated the token
        # while we waited. Re-using its fresh token avoids POSTing a refresh
        # token it already invalidated. Tolerate a failed re-read (account deleted
        # mid-cycle / detached / transient DB error) — proceed with in-memory state
        # rather than letting it crash the sync.
        try:
            db.refresh(account)
        except Exception:
            logger.warning("Could not re-read cTrader account %s before token refresh", getattr(account, "id", "?"))
        if _still_valid():
            return account.ctrader_access_token

        logger.info("Refreshing cTrader token for account_id=%s", account.id)
        try:
            bundle = refresh_token(account.ctrader_refresh_token)
        except NeedsReauthError:
            account.ctrader_needs_reauth = True
            db.commit()
            raise
        # EncryptedString encrypts these on commit.
        account.ctrader_access_token = bundle.access_token
        account.ctrader_refresh_token = bundle.refresh_token
        account.ctrader_token_expires_at = bundle.expires_at
        account.ctrader_needs_reauth = False
        db.commit()
        return bundle.access_token
