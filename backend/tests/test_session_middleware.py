"""SlidingSessionMiddleware must not resurrect invalidated sessions.

Two regressions:
  #16 — logout deletes the cookie, but the middleware (running after the handler)
        re-issued a fresh token when the incoming token was past half its life,
        so logout silently failed.
  #10 — after a password change/reset, a pre-change token is rejected by
        get_current_user, but the middleware minted a fresh token (iat=now) from
        it, which then passes the password_changed_at check — resurrecting the
        killed session. (Also exercises #31: the password_changed_at comparison
        must not TypeError on SQLite's naive datetimes.)
"""
import sys
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()

from jose import jwt

from backend.config import settings
from backend.models import User
from backend.tests.conftest import TestSession


def _stale_token(username: str) -> str:
    """A token issued 50 min ago (past half of the 60-min life) but still within
    its exp by 10 min — exactly the window where the middleware refreshes."""
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": username, "iat": now - timedelta(minutes=50), "exp": now + timedelta(minutes=10)},
        settings.SECRET_KEY, algorithm="HS256",
    )


def test_logout_does_not_reissue_session_cookie(client, registered_user):
    client.cookies.set("access_token", _stale_token(registered_user["username"]))
    resp = client.post("/api/auth/logout")
    assert resp.status_code == 200
    access = [c for c in resp.headers.get_list("set-cookie") if c.startswith("access_token=")]
    # logout must emit the deletion cookie and the middleware must NOT add a
    # fresh JWT (JWTs start with "eyJ").
    assert access, "logout should clear the access_token cookie"
    assert not any(c.startswith("access_token=eyJ") for c in access)


def test_invalidated_token_not_refreshed_after_password_change(client, registered_user):
    now = datetime.now(timezone.utc)
    db = TestSession()
    u = db.query(User).filter(User.username == registered_user["username"]).first()
    u.password_changed_at = now
    db.commit()
    db.close()

    client.cookies.set("access_token", _stale_token(registered_user["username"]))
    resp = client.get("/api/subscription/")
    # The pre-change token is rejected (401, not a 500 from a naive-datetime
    # TypeError)...
    assert resp.status_code == 401
    # ...and the middleware must not mint a fresh, resurrecting token.
    assert not any(
        c.startswith("access_token=eyJ") for c in resp.headers.get_list("set-cookie")
    )
