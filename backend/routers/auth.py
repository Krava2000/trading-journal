import time
import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Response, Request, Query
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import User
from ..schemas import UserCreate, UserOut, UserUpdate, Token, LoginRequest
from ..auth import hash_password, verify_password, create_access_token, get_current_user, COOKIE_NAME
from ..config import settings
from ..email_service import send_verification_email


def _trigger_user_sync(user_id: int, db: Session):
    """Trigger MT5 sync for user's accounts in background thread."""
    from ..models import Account
    accounts = db.query(Account).filter(
        Account.user_id == user_id,
        Account.mt5_login.isnot(None),
        Account.mt5_password.isnot(None),
        Account.is_active == True,
    ).all()
    if not accounts:
        return
    account_ids = [a.id for a in accounts]

    def _sync():
        from .. import mt5_sync
        mt5_sync.sync_accounts_now(account_ids)

    threading.Thread(target=_sync, daemon=True).start()


class RateLimiter:
    def __init__(self, max_attempts: int = 5, window_seconds: int = 300):
        self.max_attempts = max_attempts
        self.window = window_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def is_limited(self, key: str) -> bool:
        now = time.time()
        # Clean old attempts
        self._attempts[key] = [t for t in self._attempts[key] if now - t < self.window]
        return len(self._attempts[key]) >= self.max_attempts

    def record(self, key: str):
        self._attempts[key].append(time.time())

login_limiter = RateLimiter(max_attempts=5, window_seconds=300)
register_limiter = RateLimiter(max_attempts=3, window_seconds=900)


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

@router.post("/register", response_model=UserOut, status_code=201)
def register(data: UserCreate, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    if register_limiter.is_limited(ip):
        raise HTTPException(status_code=429, detail="Too many registration attempts. Please try again later.")
    register_limiter.record(ip)

    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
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

@router.post("/login", response_model=Token)
def login(data: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"

    if login_limiter.is_limited(ip):
        raise HTTPException(status_code=429, detail="Too many login attempts. Please try again later.")

    user = db.query(User).filter(User.username == data.username).first()
    if not user or not verify_password(data.password, user.hashed_password):
        login_limiter.record(ip)
        raise HTTPException(status_code=401, detail="Invalid username or password")

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    token = create_access_token({"sub": user.username})
    _set_token_cookie(response, token)

    return {"access_token": token, "token_type": "bearer"}

@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"ok": True}

@router.post("/google")
def google_login(data: dict, request: Request, response: Response, db: Session = Depends(get_db)):
    """Login or register via Google OAuth ID token."""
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

    email = idinfo.get("email")
    name = idinfo.get("name", "")

    if not email:
        raise HTTPException(status_code=400, detail="Email not provided by Google")

    # Find existing user by email
    user = db.query(User).filter(User.email == email).first()

    if not user:
        # Auto-register
        import secrets
        username = email.split("@")[0]
        # Ensure unique username
        base = username
        counter = 1
        while db.query(User).filter(User.username == username).first():
            username = f"{base}{counter}"
            counter += 1

        # Захват реф-кода из cookie или тела запроса (на стороне Google
        # OAuth клиент может передать ref в data вместе с credential).
        ref_code = data.get("referral_code") or request.cookies.get(REFERRAL_COOKIE_NAME)
        referrer_id = _resolve_referrer(db, ref_code, email)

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

        # Create free subscription for Google user
        from ..models import Subscription
        sub = Subscription(user_id=user.id, plan="free", status="active")
        db.add(sub)
        db.commit()

        if ref_code:
            response.delete_cookie(key=REFERRAL_COOKIE_NAME, path="/")

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    jwt_token = create_access_token({"sub": user.username})
    _set_token_cookie(response, jwt_token)
    return {"access_token": jwt_token, "token_type": "bearer"}

@router.post("/demo")
def demo_login(response: Response, lang: str = Query("ru"), db: Session = Depends(get_db)):
    """Login as the demo user. Data is reseeded by the daily demo-reseed
    daemon, not here — so concurrent clicks never race on INSERT and active
    demo sessions keep working across visitors."""
    from ..demo_seed import seed_demo_user

    user = seed_demo_user(db, lang=lang)
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    # Persistent daily counter (survives backend restarts; not tied to the
    # demo user row, so it's immune to the reseed wipe).
    from .. import demo_counter
    demo_counter.bump()

    token = create_access_token({"sub": user.username})
    _set_token_cookie(response, token)
    return {"access_token": token, "token_type": "bearer"}

@router.get("/verify-email")
def verify_email(token: str, db: Session = Depends(get_db)):
    """Verify email from link in verification email."""
    try:
        from jose import jwt as _jwt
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

@router.post("/resend-verification")
def resend_verification(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Resend verification email."""
    if current_user.is_verified:
        return {"ok": True, "message": "Already verified"}

    if not email_limiter.can_send(current_user.email):
        remaining = email_limiter.remaining(current_user.email)
        raise HTTPException(status_code=429, detail=f"Please wait {remaining} seconds before requesting again")

    verify_token = create_access_token({"sub": current_user.username, "type": "verify"}, timedelta(hours=24))
    threading.Thread(target=send_verification_email, args=(current_user.email, verify_token), daemon=True).start()
    email_limiter.record(current_user.email)
    return {"ok": True, "message": "Verification email sent"}

@router.post("/forgot-password")
def forgot_password(data: dict, db: Session = Depends(get_db)):
    email = data.get("email", "")
    if not email:
        raise HTTPException(status_code=400, detail="Email required")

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

    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    try:
        from jose import jwt as _jwt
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

    from datetime import datetime, timezone
    user.hashed_password = hash_password(new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "message": "Password updated successfully"}

@router.post("/feature-request")
def feature_request(data: dict, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    title = (data.get("title") or "").strip()
    description = (data.get("description") or "").strip()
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
    if body.base_currency is not None:
        if body.base_currency not in ("USD", "EUR", "GBP"):
            raise HTTPException(status_code=400, detail="Currency must be USD, EUR, or GBP")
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
    from ..models import Account, Tag, Confluence, Rule, DailyNote, Goal
    # Delete all user-owned data
    db.query(Tag).filter(Tag.user_id == current_user.id).delete()
    db.query(Confluence).filter(Confluence.user_id == current_user.id).delete()
    db.query(Rule).filter(Rule.user_id == current_user.id).delete()
    db.query(DailyNote).filter(DailyNote.user_id == current_user.id).delete()
    db.query(Goal).filter(Goal.user_id == current_user.id).delete()
    accounts = db.query(Account).filter(Account.user_id == current_user.id).all()
    for acc in accounts:
        db.delete(acc)
    db.delete(current_user)
    db.commit()
    response.delete_cookie(key=COOKIE_NAME, path="/")
