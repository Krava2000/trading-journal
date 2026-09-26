import logging
import time
import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Response, Request, Query
from fastapi.responses import RedirectResponse
from urllib.parse import urlencode
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session
from ..database import SessionLocal, get_db
from ..models import Account, User
from ..schemas import UserCreate, UserOut, UserUpdate, LoginRequest
from ..auth import (
    hash_password, verify_password, create_access_token, get_current_user, COOKIE_NAME, DEMO_USERNAMES,
    check_not_demo, token_invalidated_by_password_change, is_verification_satisfied, decode_session_payload,
)
from ..config import settings
from ..currencies import SUPPORTED
from ..email_service import send_verification_email
from ..rate_limit import (
    client_ip, demo_login_limiter, feature_request_limiter, resend_verification_limiter,
    enforce_rate_limit, enforce_rate_limit_key,
)

logger = logging.getLogger(__name__)


# Per-user lock guards against two concurrent logins both trying to rotate the
# same refresh token. Without it, the second thread reads the now-stale RT,
# Spotware rejects it as already-rotated, and we'd flip needs_reauth=True on a
# perfectly healthy account. The master lock keeps the dict mutation safe;
# setdefault in CPython is also atomic but we want explicit semantics here.
_ctrader_refresh_locks_master = threading.Lock()
_ctrader_refresh_locks: dict[int, threading.Lock] = {}


def _get_ctrader_refresh_lock(user_id: int) -> threading.Lock:
    with _ctrader_refresh_locks_master:
        lock = _ctrader_refresh_locks.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _ctrader_refresh_locks[user_id] = lock
        return lock


# Refresh at most ~once a day per account. cTrader access tokens live ~1h, so
# expires_at = last_refresh + 1h. "Last refresh > 22h ago" ⇒ expires_at older
# than (now - 22h). Stops a sliding-cookie user (login every hour) from
# spamming Spotware, and combined with the per-user lock makes the
# concurrent-login race a no-op for the second thread.
_REFRESH_DEBOUNCE = timedelta(hours=22)


def _refresh_ctrader_tokens_for_user(user_id: int):
    """Rotate cTrader OAuth tokens for the user's active accounts that have a
    cTrader OAuth connection.

    Spotware refresh tokens expire after ~30 days of inactivity. Since
    broker syncs are on-demand, a passive user could lose their refresh
    token before ever clicking "Sync". Calling this on every login keeps
    the rotation clock alive without touching the trading API.

    Runs in its own SessionLocal — the request-scoped session is already
    closed by the time the worker thread executes.
    """
    from .. import ctrader_oauth

    with _get_ctrader_refresh_lock(user_id):
        db = SessionLocal()
        try:
            cutoff = datetime.now(timezone.utc) - _REFRESH_DEBOUNCE
            accounts = db.query(Account).filter(
                Account.user_id == user_id,
                Account.ctrader_refresh_token.isnot(None),
                Account.ctrader_needs_reauth == False,  # noqa: E712 SQL boolean cmp
                Account.is_active == True,  # noqa: E712
                or_(
                    Account.ctrader_token_expires_at.is_(None),
                    Account.ctrader_token_expires_at < cutoff,
                ),
            ).all()
            for acc in accounts:
                try:
                    bundle = ctrader_oauth.refresh_token(acc.ctrader_refresh_token)
                except ctrader_oauth.NeedsReauthError:
                    acc.ctrader_needs_reauth = True
                    db.commit()
                    logger.info("cTrader account %s needs reauth (refresh rejected)", acc.id)
                    continue
                except Exception:
                    logger.warning("cTrader token refresh failed for account %s", acc.id, exc_info=True)
                    db.rollback()
                    continue
                acc.ctrader_access_token = bundle.access_token
                acc.ctrader_refresh_token = bundle.refresh_token
                acc.ctrader_token_expires_at = bundle.expires_at
                db.commit()
        except Exception:
            # Best-effort background refresh: swallow infra/DB failures so they
            # never surface as an unhandled thread exception. The common case in
            # CI is a test tearing its schema down under this fire-and-forget
            # worker after the request returned ("no such table: accounts");
            # in prod a transient DB blip just means we retry on the next login.
            logger.debug("cTrader token refresh aborted (DB/infra unavailable)", exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass
        finally:
            db.close()


class RateLimiter:
    def __init__(self, max_attempts: int = 5, window_seconds: int = 300):
        self.max_attempts = max_attempts
        self.window = window_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def is_limited(self, key: str) -> bool:
        now = time.time()
        # Prune old attempts; drop the bucket entirely when empty so an attacker
        # can't grow the dict without bound by cycling distinct keys (spoofed IPs
        # / usernames). defaultdict recreates it on the next record().
        kept = [t for t in self._attempts[key] if now - t < self.window]
        if kept:
            self._attempts[key] = kept
        else:
            self._attempts.pop(key, None)
        return len(kept) >= self.max_attempts

    def record(self, key: str):
        self._attempts[key].append(time.time())

    def clear(self, key: str):
        self._attempts.pop(key, None)

login_limiter = RateLimiter(max_attempts=5, window_seconds=300)
register_limiter = RateLimiter(max_attempts=3, window_seconds=900)
# Per-account throttle on FAILED logins, keyed on the (normalized) username.
# Catches a distributed brute-force of one account (many IPs, so no single IP
# is hot). More lenient than the per-IP limit and reset on a successful login,
# so an honest user's typos never lock them out for long; the tradeoff is that
# an attacker spamming a victim's username can briefly (≤ window) block it —
# the standard account-lockout compromise.
login_account_limiter = RateLimiter(max_attempts=10, window_seconds=900)


class EmailRateLimiter:
    def __init__(self, cooldown_seconds: int = 300):
        self.cooldown = cooldown_seconds
        self._last_sent: dict[str, float] = {}

    def can_send(self, email: str) -> bool:
        last = self._last_sent.get(email, 0)
        return time.time() - last >= self.cooldown

    def record(self, email: str):
        self._last_sent[email] = time.time()

    def remaining(self, email: str) -> int:
        last = self._last_sent.get(email, 0)
        remaining = self.cooldown - (time.time() - last)
        return max(0, int(remaining))

email_limiter = EmailRateLimiter(cooldown_seconds=300)

router = APIRouter(prefix="/auth", tags=["auth"])

_IS_HTTPS = settings.APP_URL.startswith("https")

# Cookie с реф-кодом ставится фронтовым middleware при заходе на ?ref=CODE.
# Хранится 30 дней, читается на регистрации.
REFERRAL_COOKIE_NAME = "ref_code"


def _resolve_referrer(db: Session, code: Optional[str], new_email: str) -> Optional[int]:
    """Находит партнёра по коду. Игнорирует невалидный/неактивный код, защита
    от self-referral по email. Возвращает referrer_id или None."""
    if not code:
        return None
    code = code.strip()
    if not code or len(code) > 16:
        return None
    partner = (
        db.query(User)
        .filter(User.referral_code == code, User.is_partner == True, User.is_active == True)
        .first()
    )
    if not partner:
        return None
    if new_email and partner.email and partner.email.lower() == new_email.lower():
        return None  # self-referral
    return partner.id

def _set_token_cookie(response: Response, token: str):
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=_IS_HTTPS,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )


def _origin_of(url: str) -> str:
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else url.rstrip("/")


# Origins a browser may legitimately POST from: the CORS allowlist plus the
# frontend's own canonical origin (APP_URL) — the latter matters when the API is
# served same-origin behind nginx and CORS_ORIGINS was never needed for it.
_ALLOWED_ORIGINS = {o.strip().rstrip("/") for o in settings.CORS_ORIGINS.split(",") if o.strip()}
_ALLOWED_ORIGINS.add(_origin_of(settings.APP_URL))


def _reject_cross_site(request: Request) -> None:
    """CSRF guard for the POST endpoints that take NO JSON body (/auth/demo,
    /auth/logout). JSON endpoints are already safe — a cross-site <form> can't
    send application/json and SameSite=Lax withholds the cookie — but a bodiless
    POST is exactly what a hidden form submits, and the response's Set-Cookie
    would replace the victim's session (login-CSRF / forced logout). Browsers
    always send Origin on cross-site POSTs; a missing header means a non-browser
    client, which cannot be a CSRF victim, so it is allowed."""
    origin = request.headers.get("origin")
    if not origin:
        return
    origin = origin.rstrip("/")
    same_origin = origin == f"{request.url.scheme}://{request.url.netloc}"
    if not same_origin and origin not in _ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Cross-site request rejected")

@router.post("/register", response_model=UserOut, status_code=201)
def register(data: UserCreate, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if register_limiter.is_limited(ip):
        raise HTTPException(status_code=429, detail="Too many registration attempts. Please try again later.")
    register_limiter.record(ip)

    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    # Reserve the seeded demo usernames (case-insensitive) so nobody can take
    # them even if the demo seed hasn't run yet, or if someone deletes the
    # demo user from admin. The frontend identifies the demo viewer by exact
    # username; impersonating it would bypass the read-only chrome.
    if data.username.strip().lower() in DEMO_USERNAMES:
        raise HTTPException(status_code=400, detail="Username already taken")
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(status_code=400, detail="Username already taken")

    # Реф-код берём из тела (приоритет) или cookie. Невалидный код просто
    # игнорируется — регистрацию не блокируем.
    ref_code = data.referral_code or request.cookies.get(REFERRAL_COOKIE_NAME)
    referrer_id = _resolve_referrer(db, ref_code, data.email)

    user = User(
        email=data.email,
        username=data.username,
        hashed_password=hash_password(data.password),
        referrer_id=referrer_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Очистить ref-cookie после привязки
    if ref_code:
        response.delete_cookie(key=REFERRAL_COOKIE_NAME, path="/")

    # Create free subscription
    from ..models import Subscription
    sub = Subscription(user_id=user.id, plan="free", status="active")
    db.add(sub)
    db.commit()

    # Send verification email in background (with rate limit)
    if email_limiter.can_send(user.email):
        verify_token = create_access_token({"sub": user.username, "type": "verify"}, timedelta(hours=24))
        threading.Thread(target=send_verification_email, args=(user.email, verify_token), daemon=True).start()
        email_limiter.record(user.email)

    return user

@router.post("/login")
def login(data: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if login_limiter.is_limited(ip):
        raise HTTPException(status_code=429, detail="Too many login attempts. Please try again later.")

    user = db.query(User).filter(User.username == data.username).first()
    # Per-account throttle only tracks REAL usernames — a non-existent account
    # has nothing to brute-force, and keying on arbitrary request-supplied
    # strings would let an attacker grow the limiter dict without bound.
    account_key = data.username.strip().lower() if user else None

    if account_key and login_account_limiter.is_limited(account_key):
        raise HTTPException(status_code=429, detail="Too many login attempts. Please try again later.")

    if not user or not verify_password(data.password, user.hashed_password):
        login_limiter.record(ip)
        if account_key:
            login_account_limiter.record(account_key)
        raise HTTPException(status_code=401, detail="Invalid username or password")

    # Admin deactivation must actually lock the account out (checked AFTER the
    # password so a disabled account can't be used as a password oracle).
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account disabled")
    # Password proven but the address never was: no session until the link in
    # the verification email is clicked (the frontend offers a resend on this
    # code). Admins and the demo identity are exempt — see is_verification_satisfied.
    if not is_verification_satisfied(user):
        raise HTTPException(status_code=403, detail="email_not_verified")

    # Successful login clears the per-account failure counter. The per-IP counter
    # ages out on its own and may be shared by other users behind the same NAT,
    # so it is intentionally left untouched.
    login_account_limiter.clear(account_key)

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    threading.Thread(target=_refresh_ctrader_tokens_for_user, args=(user.id,), daemon=True).start()

    # The session lives ONLY in the httpOnly cookie. Echoing the JWT in the body
    # would hand it to any script running on the page (an XSS could read it),
    # defeating the point of httpOnly.
    _set_token_cookie(response, create_access_token({"sub": user.username}))
    return {"ok": True}

@router.post("/logout")
def logout(request: Request, response: Response):
    _reject_cross_site(request)
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"ok": True}

# OAuth endpoints. The server-side code flow (start/callback) is the primary,
# ad-blocker-proof path: it never loads Google's JS SDK (which uBlock/EasyPrivacy
# block), only a top-level redirect to the consent screen. POST /google stays for
# any ID-token client (kept backward-compatible).
GOOGLE_STATE_COOKIE = "g_oauth_state"
GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"


def _google_email_verified(idinfo: dict) -> bool:
    """Google returns ``email_verified`` as a JSON bool; some flows stringify it."""
    v = idinfo.get("email_verified")
    return v is True or str(v).lower() == "true"


def _upsert_google_user(db: Session, idinfo: dict, ref_code: Optional[str], request: Request) -> tuple[User, bool]:
    """Find-or-create a user from a VERIFIED Google id_token payload.

    Returns ``(user, ref_consumed)`` — the caller sets the auth cookie and, if
    ``ref_consumed``, deletes the referral cookie. Shared by the POST id-token
    handler and the redirect callback so both stay in lock-step.
    """
    email = idinfo.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Email not provided by Google")

    # verify_oauth2_token validates signature/iss/aud but NOT ownership of the
    # address — that is what email_verified is for. Some Google Workspace /
    # hosted-domain identities can present a token asserting an arbitrary email
    # with email_verified=false; without this gate such a token would find-or-
    # create (and log in as) a pre-existing password account with that email —
    # account takeover / pre-emption. Require a Google-verified address.
    if not _google_email_verified(idinfo):
        raise HTTPException(status_code=403, detail="Google account email is not verified")

    user = db.query(User).filter(User.email == email).first()
    ref_consumed = False
    if user:
        if not user.is_active:
            raise HTTPException(status_code=403, detail="Account disabled")
        if not user.is_verified:
            # Account pre-hijacking defense. Registration never required proving
            # ownership of the address, so this password account may have been
            # created by someone else with the victim's email (and their own
            # password). Google has now verified the address for the person in
            # front of us — rotate the stale password so only the Google identity
            # keeps access, and mark the address verified. Floored to the second
            # so the session token minted right after (iat = whole seconds) is not
            # itself treated as "issued before the password change".
            import secrets
            user.hashed_password = hash_password(secrets.token_hex(32))
            user.password_changed_at = datetime.now(timezone.utc).replace(microsecond=0)
            user.is_verified = True
            logger.warning(
                "Google sign-in into never-verified password account user_id=%s — password rotated",
                user.id,
            )
    if not user:
        import secrets
        username = email.split("@")[0]
        # Ensure unique username; also avoid colliding with reserved demo
        # usernames (e.g. a "demo@gmail.com" would otherwise auto-derive ``demo``).
        base = username
        counter = 1
        while (
            username.lower() in DEMO_USERNAMES
            or db.query(User).filter(User.username == username).first()
        ):
            username = f"{base}{counter}"
            counter += 1

        resolved_ref = ref_code or request.cookies.get(REFERRAL_COOKIE_NAME)
        referrer_id = _resolve_referrer(db, resolved_ref, email)

        user = User(
            email=email,
            username=username,
            hashed_password=hash_password(secrets.token_hex(32)),
            is_verified=True,
            referrer_id=referrer_id,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        from ..models import Subscription
        db.add(Subscription(user_id=user.id, plan="free", status="active"))
        db.commit()
        ref_consumed = bool(resolved_ref)

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    threading.Thread(target=_refresh_ctrader_tokens_for_user, args=(user.id,), daemon=True).start()
    return user, ref_consumed


@router.post("/google")
def google_login(data: dict, request: Request, response: Response, db: Session = Depends(get_db)):
    """Login or register via a Google OAuth ID token (credential)."""
    from google.oauth2 import id_token
    from google.auth.transport import requests as google_requests

    token = data.get("credential")
    if not token:
        raise HTTPException(status_code=400, detail="Missing credential")
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=500, detail="Google OAuth not configured")

    try:
        idinfo = id_token.verify_oauth2_token(token, google_requests.Request(), settings.GOOGLE_CLIENT_ID)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid Google token")

    user, ref_consumed = _upsert_google_user(db, idinfo, data.get("referral_code"), request)
    if ref_consumed:
        response.delete_cookie(key=REFERRAL_COOKIE_NAME, path="/")

    _set_token_cookie(response, create_access_token({"sub": user.username}))
    return {"ok": True}


@router.get("/google/start")
def google_start(request: Request, ref: str = Query("", max_length=16)):
    """Begin the server-side Google OAuth code flow: redirect to Google's consent
    screen. A random ``state`` is pinned in an httpOnly cookie for CSRF defense and
    echoed in the URL; the optional referral code is stashed in the referral cookie
    so the callback's upsert picks it up."""
    if not (settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET):
        raise HTTPException(status_code=503, detail="Google OAuth not configured")

    import secrets
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account",
    }
    resp = RedirectResponse(f"{GOOGLE_AUTH_ENDPOINT}?{urlencode(params)}", status_code=302)
    # SameSite=Lax so the cookie survives the top-level redirect back from Google.
    resp.set_cookie(GOOGLE_STATE_COOKIE, state, httponly=True, secure=_IS_HTTPS,
                    samesite="lax", max_age=600, path="/")
    ref = (ref or "").strip()
    if ref:
        resp.set_cookie(REFERRAL_COOKIE_NAME, ref, secure=_IS_HTTPS, samesite="lax",
                        max_age=600, path="/")
    return resp


@router.get("/google/callback")
def google_callback(
    request: Request,
    code: str = Query(None),
    state: str = Query(None),
    error: str = Query(None),
    db: Session = Depends(get_db),
):
    """Google redirects here with an auth ``code``. Verify CSRF state, exchange the
    code for tokens (client_secret), verify the ID token, establish the session,
    and redirect to the dashboard. Any failure redirects to /login?error=google."""
    fail = RedirectResponse(f"{settings.APP_URL}/login?error=google", status_code=303)
    fail.delete_cookie(GOOGLE_STATE_COOKIE, path="/")

    cookie_state = request.cookies.get(GOOGLE_STATE_COOKIE)
    # CSRF: the state echoed by Google must match the one we pinned in the cookie.
    if error or not code or not state or not cookie_state or cookie_state != state:
        return fail
    if not (settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET):
        return fail

    import requests as _requests
    from google.oauth2 import id_token
    from google.auth.transport import requests as google_requests

    try:
        token_resp = _requests.post(
            GOOGLE_TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
        token_resp.raise_for_status()
        id_tok = token_resp.json().get("id_token")
        if not id_tok:
            return fail
        idinfo = id_token.verify_oauth2_token(id_tok, google_requests.Request(), settings.GOOGLE_CLIENT_ID)
    except Exception as e:
        logger.warning("Google OAuth callback failed: %s", e)
        return fail

    try:
        user, ref_consumed = _upsert_google_user(db, idinfo, None, request)
    except HTTPException:
        return fail

    jwt_token = create_access_token({"sub": user.username})
    resp = RedirectResponse(f"{settings.APP_URL}/dashboard", status_code=303)
    _set_token_cookie(resp, jwt_token)
    resp.delete_cookie(GOOGLE_STATE_COOKIE, path="/")
    if ref_consumed:
        resp.delete_cookie(REFERRAL_COOKIE_NAME, path="/")
    return resp

@router.post("/demo")
def demo_login(request: Request, response: Response, lang: str = Query("ru"), db: Session = Depends(get_db)):
    """Login as the demo user. Data is reseeded by the daily demo-reseed
    daemon, not here — so concurrent clicks never race on INSERT and active
    demo sessions keep working across visitors."""
    from ..demo_seed import seed_demo_user

    # Bodiless POST that issues a session: guard against cross-site form posts
    # and bound how often one client can mint demo sessions.
    _reject_cross_site(request)
    ip = client_ip(request)
    if demo_login_limiter.is_limited(ip):
        raise HTTPException(status_code=429, detail="Too many demo logins. Please try again later.")
    demo_login_limiter.record(ip)

    user = seed_demo_user(db, lang=lang)
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Demo account is disabled")
    user.last_login_at = datetime.now(timezone.utc)
    # Rows seeded before the verification rule existed are unverified; the demo
    # identity is never mailed, so stamp it here (idempotent).
    if not user.is_verified:
        user.is_verified = True
    db.commit()

    # Persistent daily counter (survives backend restarts; not tied to the
    # demo user row, so it's immune to the reseed wipe).
    from .. import demo_counter
    demo_counter.bump()

    _set_token_cookie(response, create_access_token({"sub": user.username}))
    return {"ok": True}

@router.get("/verify-email")
def verify_email(token: str, db: Session = Depends(get_db)):
    """Verify email from link in verification email."""
    try:
        import jwt as _jwt
        payload = _jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        if payload.get("type") != "verify":
            raise HTTPException(status_code=400, detail="Invalid token type")
        username = payload.get("sub")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid or expired token")

    user = db.query(User).filter(User.username == username).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user.is_verified = True
    db.commit()
    return {"ok": True, "message": "Email verified successfully"}

class ResendVerificationIn(BaseModel):
    email: Optional[str] = Field(default=None, max_length=254)
    username: Optional[str] = Field(default=None, max_length=50)


_RESEND_OK = {"ok": True, "message": "If that account exists and is not verified yet, a new verification email has been sent"}


@router.post("/resend-verification")
def resend_verification(
    request: Request,
    body: Optional[ResendVerificationIn] = None,
    db: Session = Depends(get_db),
):
    """Re-send the verification link.

    Unauthenticated on purpose: with REQUIRE_EMAIL_VERIFICATION an unverified
    user cannot sign in, so the register/login pages identify the account by
    email or username. A logged-in caller (legacy dashboard banner) may omit the
    body and is resolved from the session cookie. The response never reveals
    whether the account exists or is verified; the per-email cooldown and a
    per-IP limiter bound the mail volume.
    """
    enforce_rate_limit_key(resend_verification_limiter, f"ip:{client_ip(request)}")

    user = None
    if body and body.email:
        user = db.query(User).filter(User.email == body.email.strip()).first()
    elif body and body.username:
        user = db.query(User).filter(User.username == body.username.strip()).first()
    else:
        payload = decode_session_payload(request.cookies.get(COOKIE_NAME))
        if payload:
            user = db.query(User).filter(User.username == payload["sub"]).first()

    if not user or user.is_verified or not user.is_active or user.username in DEMO_USERNAMES:
        return _RESEND_OK
    if not email_limiter.can_send(user.email):
        return _RESEND_OK  # cooldown — silently skip, same response

    verify_token = create_access_token({"sub": user.username, "type": "verify"}, timedelta(hours=24))
    threading.Thread(target=send_verification_email, args=(user.email, verify_token), daemon=True).start()
    email_limiter.record(user.email)
    return _RESEND_OK

@router.post("/forgot-password")
def forgot_password(data: dict, db: Session = Depends(get_db)):
    email = data.get("email", "")
    if not isinstance(email, str) or not email or len(email) > 254:
        raise HTTPException(status_code=400, detail="Valid email required")

    if not email_limiter.can_send(email):
        remaining = email_limiter.remaining(email)
        raise HTTPException(status_code=429, detail=f"Please wait {remaining} seconds before requesting again")

    user = db.query(User).filter(User.email == email).first()
    # Always return success (don't reveal if email exists)
    if not user:
        return {"ok": True, "message": "If the email is registered, a reset link has been sent"}

    reset_token = create_access_token({"sub": user.username, "type": "reset"}, timedelta(hours=1))

    from ..email_service import send_reset_email
    threading.Thread(target=send_reset_email, args=(email, reset_token), daemon=True).start()
    email_limiter.record(email)

    return {"ok": True, "message": "If the email is registered, a reset link has been sent"}

@router.post("/reset-password")
def reset_password(data: dict, db: Session = Depends(get_db)):
    token = data.get("token", "")
    new_password = data.get("password", "")

    if not isinstance(token, str) or len(token) > 4096:
        raise HTTPException(status_code=400, detail="Invalid token")
    if not isinstance(new_password, str) or len(new_password) < 8 or len(new_password) > 128:
        raise HTTPException(status_code=400, detail="Password must be 8-128 characters")

    try:
        import jwt as _jwt
        payload = _jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        if payload.get("type") != "reset":
            raise HTTPException(status_code=400, detail="Invalid token type")
        username = payload.get("sub")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid or expired token")

    user = db.query(User).filter(User.username == username).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # One-shot: a reset link issued before the last password change (including
    # the change this very link performed) is dead, even if it hasn't expired.
    # Otherwise a leaked URL (history, referrer, proxy log) could be replayed
    # for the full hour after the legitimate reset.
    if token_invalidated_by_password_change(user, payload.get("iat")):
        raise HTTPException(status_code=400, detail="Invalid or expired token")

    user.hashed_password = hash_password(new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "message": "Password updated successfully"}

class FeatureRequestIn(BaseModel):
    # Optional + default "" so a missing OR explicit-null title/description is
    # tolerated (matching the previous raw-dict `(data.get(x) or "")` behavior),
    # while an empty title still yields our own 400 below rather than a 422.
    title: Optional[str] = Field(default="", max_length=300)
    description: Optional[str] = Field(default="", max_length=5000)


@router.post("/feature-request")
def feature_request(data: FeatureRequestIn, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_not_demo(current_user)
    enforce_rate_limit(feature_request_limiter, current_user.id)
    title = (data.title or "").strip()
    description = (data.description or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title is required")

    # Save to DB
    from ..models import FeatureRequest as FRModel
    fr = FRModel(user_id=current_user.id, title=title, description=description)
    db.add(fr)
    db.commit()

    return {"ok": True}

@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    return current_user

@router.patch("/me", response_model=UserOut)
def update_me(body: UserUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_not_demo(current_user)  # shared identity: one visitor must not change settings for all
    if body.base_currency is not None:
        if body.base_currency not in SUPPORTED:
            raise HTTPException(status_code=400, detail=f"Currency must be one of: {', '.join(SUPPORTED)}")
        current_user.base_currency = body.base_currency
    db.commit()
    db.refresh(current_user)
    return current_user

@router.post("/me/viewed-tutorial", response_model=UserOut)
def mark_tutorial_viewed(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    current_user.has_viewed_tutorial = True
    db.commit()
    db.refresh(current_user)
    return current_user

@router.delete("/me", status_code=204)
def delete_my_account(response: Response, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Self-service account deletion. Removes all user data permanently."""
    from ..auth import check_not_demo
    check_not_demo(current_user)
    from .. import upload_cleanup
    from ..user_deletion import purge_user
    user_id = current_user.id
    trade_image_files = purge_user(db, current_user)
    db.commit()
    upload_cleanup.remove_files(trade_image_files)
    upload_cleanup.purge_user_journal_images(user_id)
    response.delete_cookie(key=COOKIE_NAME, path="/")
