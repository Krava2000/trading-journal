"""FastAPI endpoints for the cTrader OAuth flow.

Thin HTTP layer over ``backend/ctrader_oauth.py`` — this file shouldn't host
business logic beyond orchestrating the three-hop flow:

    1. POST /api/accounts/ctrader/authorize     → returns Spotware URL + state
    2. GET  /api/accounts/ctrader/callback      → consumes state, exchanges
                                                  code for tokens, lists
                                                  accounts, returns an HTML
                                                  page that postMessages the
                                                  result back to window.opener
    3. POST /api/accounts/ctrader/link          → persists chosen account(s)

Token handling lives in ``ctrader_oauth.py``. Encryption lives in
``encryption.py``. This file just wires it up.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

import sentry_sdk

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import ctrader_oauth as oauth
from ..auth import check_not_demo, get_current_user
from ..config import settings
from ..database import get_db
from ..models import Account, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/accounts/ctrader", tags=["accounts-ctrader"])

# Spotware sometimes omits ``state`` from the redirect back to us. Rather than
# fall back to the session cookie (which would let ANY page that opened the
# consent popup complete the flow under the victim's session), /authorize also
# pins the state in a short-lived httpOnly cookie: the callback accepts the
# state from the URL or from that cookie, and both are minted only by our own
# /authorize call, i.e. by the Accounts page of the logged-in user.
STATE_COOKIE = "ctrader_oauth_state"
_STATE_COOKIE_MAX_AGE = 10 * 60
_IS_HTTPS = settings.APP_URL.startswith("https")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _require_enabled() -> None:
    if not settings.CTRADER_ENABLED:
        raise HTTPException(status_code=404, detail="cTrader integration disabled")
    if not settings.CTRADER_CLIENT_ID or not settings.CTRADER_CLIENT_SECRET:
        raise HTTPException(
            status_code=503,
            detail="cTrader OAuth is not configured on this server",
        )


def _app_origin() -> str:
    """Origin (scheme://host[:port]) of the frontend that opened the popup."""
    from urllib.parse import urlsplit
    parts = urlsplit(settings.APP_URL)
    return f"{parts.scheme}://{parts.netloc}"


def _callback_html(payload: dict) -> str:
    """HTML page that posts the OAuth result back to window.opener and closes.

    The page is served directly from the callback redirect, so it runs in the
    Spotware-returned context. The payload never contains raw tokens, but it does
    carry the user's broker account list (numbers, balances) plus the one-shot
    link state — so it is posted ONLY to our own frontend origin, never ``'*'``:
    a foreign page that opened the consent popup must not receive it.
    """
    safe = json.dumps(payload).replace("</", "<\\/")
    target_origin = json.dumps(_app_origin())
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>cTrader connected</title></head>
<body style="font-family:system-ui;background:#0a0a0a;color:#eee;padding:2rem;">
<p>Connecting to cTrader...</p>
<script>
  const payload = {safe};
  try {{
    if (window.opener) {{
      window.opener.postMessage({{ kind: 'ctrader', payload }}, {target_origin});
    }} else {{
      document.body.innerHTML += '<p style="color:orange">No opener — open this URL from the Accounts page.</p>';
    }}
  }} catch (e) {{ console.error(e); }}
  setTimeout(() => window.close(), 600);
</script>
</body></html>"""


# ── Schemas ───────────────────────────────────────────────────────────────────

class AuthorizeOut(BaseModel):
    authorize_url: str
    state: str


class LinkAccountIn(BaseModel):
    state: str = Field(..., description="State returned by the callback; one-shot.")
    ctrader_account_ids: list[int] = Field(..., min_length=1)
    # Per-account name overrides, keyed by ctidTraderAccountId
    name_overrides: dict[int, str] = Field(default_factory=dict)


class LinkAccountOut(BaseModel):
    account_ids: list[int]  # our internal Account.id values


# ── Temporary handshake store ─────────────────────────────────────────────────
# After the callback exchanges code→tokens we need to hold the tokens briefly
# until the user picks which trading accounts to link. Reusing the OAuth state
# store would be clean — but we also need to carry the token bundle + the list
# of accounts, so we use a second, similarly-scoped dict keyed by a fresh
# "link state" token and gated by a 10-min TTL.

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class _Handshake:
    user_id: int
    access_token: str
    refresh_token: str
    expires_at: datetime
    accounts: list[dict]
    created_at: float


_handshake_lock = threading.Lock()
_handshake_store: dict[str, _Handshake] = {}
_HANDSHAKE_TTL_SECONDS = 10 * 60


def _prune_handshakes() -> None:
    cutoff = time.time() - _HANDSHAKE_TTL_SECONDS
    with _handshake_lock:
        for k in [k for k, v in _handshake_store.items() if v.created_at < cutoff]:
            _handshake_store.pop(k, None)


def _put_handshake(handshake: _Handshake) -> str:
    _prune_handshakes()
    import secrets as _secrets
    token = _secrets.token_urlsafe(32)
    with _handshake_lock:
        _handshake_store[token] = handshake
    return token


def _take_handshake(token: str) -> Optional[_Handshake]:
    _prune_handshakes()
    with _handshake_lock:
        return _handshake_store.pop(token, None)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/authorize", response_model=AuthorizeOut)
def authorize(
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the Spotware authorize URL for the frontend to open in a popup.

    Mints a random single-use state bound to this user — the callback won't
    accept a code without a matching state, and the state expires after 10 min.
    The state is also pinned in an httpOnly cookie (see STATE_COOKIE) so the
    callback still works when Spotware drops it from the redirect.
    """
    _require_enabled()
    check_not_demo(user)
    state = oauth.issue_state(user.id)
    response.set_cookie(
        STATE_COOKIE, state, httponly=True, secure=_IS_HTTPS, samesite="lax",
        max_age=_STATE_COOKIE_MAX_AGE, path="/",
    )
    return AuthorizeOut(authorize_url=oauth.build_authorize_url(state), state=state)


@router.get("/callback", response_class=HTMLResponse)
def callback(
    request: Request,
    db: Session = Depends(get_db),
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
):
    """Spotware-invoked redirect handler.

    Identity comes ONLY from the single-use state minted by ``/authorize`` —
    taken from the ``state`` query param or, when Spotware drops it from the
    redirect, from the STATE_COOKIE our own /authorize set. There is
    deliberately no fallback to the session cookie: a foreign page can open
    the Spotware consent popup for a logged-in victim, and a session-based
    fallback would let that page drive the flow (and, via postMessage, learn
    the victim's broker accounts).

    On success, we exchange the code for tokens, list accounts, stash them
    under a short-lived ``link_state``, and return a tiny HTML page that pipes
    the result back to the original tab via ``window.postMessage``.
    """
    _require_enabled()

    def _html(payload: dict) -> HTMLResponse:
        resp = HTMLResponse(_callback_html(payload))
        resp.delete_cookie(STATE_COOKIE, path="/")
        return resp

    if error:
        return _html({"ok": False, "error": f"{error}: {error_description or ''}"})
    if not code:
        return _html({"ok": False, "error": "Missing authorization code"})

    state_token = state or request.cookies.get(STATE_COOKIE)
    user_id: Optional[int] = oauth.consume_state(state_token) if state_token else None
    if user_id is None:
        return _html({
            "ok": False, "error": "No active session — start the connection from the Accounts page",
        })

    try:
        bundle = oauth.exchange_code(code)
    except oauth.OAuthError as e:
        sentry_sdk.capture_exception(e)
        logger.exception("Token exchange failed")
        return _html({"ok": False, "error": "cTrader authorisation failed. Please try again."})

    try:
        accounts = oauth.list_trading_accounts(bundle.access_token)
    except oauth.OAuthError as e:
        sentry_sdk.capture_exception(e)
        logger.exception("Listing accounts failed")
        return _html({"ok": False, "error": "Could not retrieve cTrader accounts. Please try again."})

    link_state = _put_handshake(_Handshake(
        user_id=user_id,
        access_token=bundle.access_token,
        refresh_token=bundle.refresh_token,
        expires_at=bundle.expires_at,
        accounts=accounts,
        created_at=time.time(),
    ))

    # Never return tokens to the frontend — it only needs the picker data.
    picker = [{
        "ctrader_account_id": a.get("accountId") or a.get("traderLogin") or a.get("login"),
        "broker_name": a.get("brokerTitle") or a.get("brokerName") or a.get("broker"),
        "account_number": a.get("accountNumber") or a.get("traderLogin") or a.get("login"),
        "live": bool(a.get("live")),
        "balance": a.get("balance"),
        "currency": a.get("depositCurrency") or a.get("currency"),
    } for a in accounts]

    return _html({
        "ok": True,
        "link_state": link_state,
        "accounts": picker,
    })


@router.post("/link", response_model=LinkAccountOut)
def link_accounts(
    body: LinkAccountIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persist the cTrader accounts the user picked in the frontend modal."""
    _require_enabled()
    check_not_demo(user)
    handshake = _take_handshake(body.state)
    if handshake is None:
        raise HTTPException(status_code=400, detail="Link state expired or unknown")
    if handshake.user_id != user.id:
        # Paranoia — the state was issued for a different user. Never leak.
        raise HTTPException(status_code=400, detail="State does not belong to this user")

    # Map the picked ctidTraderAccountIds to their corresponding Spotware payload
    by_id = {}
    for a in handshake.accounts:
        aid = a.get("accountId") or a.get("traderLogin") or a.get("login")
        if aid is not None:
            by_id[int(aid)] = a

    created: list[int] = []
    # Tokens are encrypted by the EncryptedString column type on commit —
    # we just hand the model plaintext.
    access_plain = handshake.access_token
    refresh_plain = handshake.refresh_token

    for ctid in body.ctrader_account_ids:
        info = by_id.get(int(ctid))
        if not info:
            raise HTTPException(status_code=400, detail=f"Account {ctid} not in handshake")
        # If the user reconnects the same ctidTraderAccountId, update in place
        # instead of creating a duplicate row. This is how we handle reauth.
        existing = (
            db.query(Account)
            .filter(Account.user_id == user.id, Account.ctrader_account_id == ctid)
            .first()
        )
        display_name = body.name_overrides.get(ctid) or (
            f"cTrader {info.get('brokerTitle') or info.get('brokerName') or ''} "
            f"#{info.get('accountNumber') or ctid}"
        ).strip()
        broker = info.get("brokerTitle") or info.get("brokerName") or info.get("broker")
        currency = info.get("depositCurrency") or info.get("currency") or "USD"
        # Spotware's /connect/tradingaccounts returns balance scaled by the
        # account's moneyDigits exponent (real = balance / 10**moneyDigits).
        # Defaults to 2 (cents) when the field is absent.
        balance = info.get("balance")
        if isinstance(balance, (int, float)):
            _bal_digits = info.get("moneyDigits")
            _bal_digits = int(_bal_digits) if isinstance(_bal_digits, (int, float)) else 2
            balance = balance / (10 ** _bal_digits)

        is_live = bool(info.get("live"))
        if existing:
            existing.ctrader_access_token = access_plain
            existing.ctrader_refresh_token = refresh_plain
            existing.ctrader_token_expires_at = handshake.expires_at
            existing.ctrader_broker_name = broker
            existing.ctrader_needs_reauth = False
            existing.ctrader_is_live = is_live
            if existing.name is None or existing.name.startswith("cTrader "):
                existing.name = display_name
            created.append(existing.id)
            continue

        acc = Account(
            user_id=user.id,
            name=display_name,
            broker=broker,
            currency=currency,
            initial_balance=float(balance) if balance is not None else 0.0,
            ctrader_account_id=ctid,
            ctrader_access_token=access_plain,
            ctrader_refresh_token=refresh_plain,
            ctrader_token_expires_at=handshake.expires_at,
            ctrader_broker_name=broker,
            ctrader_needs_reauth=False,
            ctrader_is_live=is_live,
        )
        db.add(acc)
        db.flush()
        created.append(acc.id)

    db.commit()
    logger.info("Linked %d cTrader account(s) for user_id=%s", len(created), user.id)
    return LinkAccountOut(account_ids=created)
