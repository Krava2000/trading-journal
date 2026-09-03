from datetime import datetime, timedelta, timezone
from typing import Optional
import jwt  # PyJWT — HS256 only, no ecdsa/rsa dependency
from jwt import PyJWTError as JWTError
import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from .database import get_db
from .models import User
from .config import settings

# Lockstep with frontend/proxy.ts AUTH_COOKIE — the Next middleware treats the
# presence of this cookie as "logged in" for its /dashboard|/admin gate, so a
# rename here silently 301-bounces every logged-in user off the app.
COOKIE_NAME = "access_token"

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode["exp"] = expire
    to_encode["iat"] = now
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm="HS256")

def _decode_token(token: str) -> Optional[str]:
    """Decode JWT and return username, or None."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        return payload.get("sub")
    except JWTError:
        return None

def _decode_token_full(token: str) -> Optional[dict]:
    """Decode JWT and return full payload, or None."""
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
    except JWTError:
        return None

def decode_session_payload(token: Optional[str]) -> Optional[dict]:
    """Decode a JWT and return its payload ONLY if it is a usable session token:
    well-formed, has ``sub``, and carries NO ``type`` claim.

    Single source of truth for "is this a session credential?". Email-verify and
    password-reset tokens set ``type`` (``verify``/``reset``) and must never
    authenticate a session — funnelling every token-consuming entrypoint through
    this gate means a new entrypoint can't silently accept a typed token (the
    bug that left the cTrader OAuth callback open)."""
    if not token:
        return None
    payload = _decode_token_full(token)
    if not payload or not payload.get("sub") or payload.get("type"):
        return None
    return payload


def token_invalidated_by_password_change(user: User, iat_ts: Optional[int]) -> bool:
    """True if a token issued at ``iat_ts`` (unix seconds) predates the user's
    last password change — i.e. the session was invalidated and must be rejected.

    Single source of truth for the password-change session-invalidation rule,
    shared by ``get_current_user`` and the sliding-session middleware so the two
    can never drift. SQLite returns ``DateTime(timezone=True)`` as naive UTC, so
    normalize before comparing to the tz-aware token iat.
    """
    if not user.password_changed_at or not iat_ts:
        return False
    token_iat = datetime.fromtimestamp(iat_ts, tz=timezone.utc)
    pwd_changed = user.password_changed_at
    if pwd_changed.tzinfo is None:
        pwd_changed = pwd_changed.replace(tzinfo=timezone.utc)
    return token_iat < pwd_changed


DEMO_USERNAMES = {"demo", "demo_en"}


def is_verification_satisfied(user: User) -> bool:
    """Email-verification gate shared by login, session validation, WS auth and
    the sliding refresh. A password account must have confirmed its address
    (REQUIRE_EMAIL_VERIFICATION) — registration alone proves nothing about who
    owns the email, which is what made account pre-hijacking possible. Exempt:
    the shared demo identity (seeded, never mailed) and admins (an owner locked
    out of their own panel on deploy helps nobody; they are provisioned by hand).
    """
    if not settings.REQUIRE_EMAIL_VERIFICATION or user.is_verified:
        return True
    return bool(user.is_admin) or user.username in DEMO_USERNAMES


def get_user_from_token(token: str) -> Optional[User]:
    """Used for WebSocket (no Depends). Applies the same session-validity rules
    as get_current_user: reject `type`-claim (verify/reset) tokens and tokens
    invalidated by a password change, so WS auth can't outlive REST auth."""
    from .database import SessionLocal
    payload = decode_session_payload(token)
    if not payload:
        return None
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == payload["sub"]).first()
        if user is None or not user.is_active or not is_verification_satisfied(user):
            return None
        if token_invalidated_by_password_change(user, payload.get("iat")):
            return None
        return user
    except Exception:
        return None
    finally:
        db.close()


def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # 1. Try httpOnly cookie first
    jwt_token = request.cookies.get(COOKIE_NAME)
    # 2. Fallback to Authorization Bearer header
    if not jwt_token and token:
        jwt_token = token

    if not jwt_token:
        raise credentials_exception

    # Single gate: well-formed, has `sub`, and not a verify/reset token (those
    # carry a `type` claim and must never authenticate a session).
    payload = decode_session_payload(jwt_token)
    if not payload:
        raise credentials_exception

    user = db.query(User).filter(User.username == payload["sub"]).first()
    if user is None:
        raise credentials_exception

    # Admin deactivation (User.is_active=False) must actually lock the account
    # out: a still-valid JWT is no longer accepted. 401 (not 403) so the
    # frontend interceptor bounces to /login, where the login endpoint explains.
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account disabled",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not is_verification_satisfied(user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="email_not_verified",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Reject tokens issued before the password was changed (session invalidation).
    if token_invalidated_by_password_change(user, payload.get("iat")):
        raise credentials_exception

    # Throttled activity stamp: at most one UPDATE per user per 60s.
    # Drives the "Last activity" column in the admin panel. Swallow errors so
    # a transient write failure never blocks request-handling.
    # SQLite strips tzinfo on read, so treat naive datetimes as UTC.
    now = datetime.now(timezone.utc)
    last = user.last_activity_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if last is None or (now - last) > timedelta(seconds=60):
        try:
            user.last_activity_at = now
            # Distinct-day counter: insert today's row when it's the first
            # activity we've seen on this UTC date. `insert_ignore` shrugs off
            # the race where two concurrent requests both think they're first.
            today_utc = now.date()
            last_date_utc = last.date() if last else None
            if last_date_utc != today_utc:
                from .models import UserActiveDay
                from .db_utils import insert_ignore
                insert_ignore(db, UserActiveDay, [{"user_id": user.id, "date": today_utc}], ["user_id", "date"])
            db.commit()
        except Exception:
            db.rollback()

    from .observability import set_sentry_user
    set_sentry_user(user.id)

    return user


def get_effective_user(
    student_id: Optional[int] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Returns student User if student_id provided and mentor has access, else
    returns the authenticated user. Takes the authenticated user via
    Depends(get_current_user) so FastAPI resolves it once per request — an
    endpoint that ALSO depends on get_current_user (e.g. for rate-limit keying)
    shares the same cached user instead of running the lookup twice."""
    if student_id is None:
        return user
    from .models import MentorConnection
    conn = db.query(MentorConnection).filter(
        MentorConnection.mentor_user_id == user.id,
        MentorConnection.student_user_id == student_id,
    ).first()
    # Admins get read-only access to any user (support/diagnostics) without a
    # mentor link. Safe by construction: get_effective_user is wired ONLY into
    # GET endpoints — every write goes through get_current_user, so this can
    # never grant write access to another user's data.
    if not conn and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No mentor access to this student")
    student = db.query(User).filter(User.id == student_id).first()
    if not student:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    return student


def is_demo_user(user: Optional[User]) -> bool:
    """True if this is a shared demo account. All demo visitors share one user
    row, so per-user rate limits keyed on it would let one visitor 429 everyone
    — callers exempt the demo user from such limits."""
    return user is not None and user.username in DEMO_USERNAMES


def check_not_demo(user: User):
    """Raise 403 if user is the demo account."""
    if user.username in DEMO_USERNAMES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo account is read-only",
        )


def require_admin(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    user = get_current_user(request, token, db)
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return user
