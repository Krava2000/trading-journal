"""Tests for the per-account AI scope helper.

`_resolve_account_ids` parses the optional `account_ids` (csv) / `account_id`
(legacy single int) query params, ownership-validates against the calling user's
accounts, and returns the resolved list — or raises 400/403 when scope was
explicitly requested but invalid. Silent fallback to "all accounts" would mask
both user error (typo'd ID) and probing for foreign accounts.
"""

import pytest
from fastapi import HTTPException

from backend.routers.ai_analysis import _resolve_account_ids
from backend.tests.conftest import TestSession
from backend.models import User


def _user(client, username: str, email: str) -> User:
    """Register a user via the API, return the ORM row."""
    resp = client.post("/api/auth/register", json={
        "email": email, "username": username, "password": "secret123",
    })
    assert resp.status_code == 201
    db = TestSession()
    user = db.query(User).filter(User.username == username).first()
    db.close()
    return user


def _account(client, headers, name: str = "Test") -> dict:
    resp = client.post("/api/accounts/", json={
        "name": name, "initial_balance": 10000.0, "account_type": "real", "currency": "USD",
    }, headers=headers)
    assert resp.status_code == 201
    return resp.json()


def test_returns_none_when_no_scope_provided(client, auth_headers):
    user = _user_from_headers(auth_headers)
    db = TestSession()
    try:
        assert _resolve_account_ids(db, user, account_ids=None, account_id=None) is None
    finally:
        db.close()


def test_legacy_account_id_owned(client, auth_headers, account):
    user = _user_from_headers(auth_headers)
    db = TestSession()
    try:
        assert _resolve_account_ids(db, user, account_ids=None, account_id=account["id"]) == [account["id"]]
    finally:
        db.close()


def test_csv_account_ids_owned(client, auth_headers, account):
    user = _user_from_headers(auth_headers)
    second = _account(client, auth_headers, name="Second")
    db = TestSession()
    try:
        result = _resolve_account_ids(
            db, user, account_ids=f"{account['id']},{second['id']}", account_id=None
        )
        assert sorted(result) == sorted([account["id"], second["id"]])
    finally:
        db.close()


def test_csv_takes_precedence_over_legacy(client, auth_headers, account):
    user = _user_from_headers(auth_headers)
    second = _account(client, auth_headers, name="Second")
    db = TestSession()
    try:
        # Legacy account_id should be ignored when account_ids is also present
        result = _resolve_account_ids(
            db, user, account_ids=str(second["id"]), account_id=account["id"]
        )
        assert result == [second["id"]]
    finally:
        db.close()


def test_csv_with_whitespace(client, auth_headers, account):
    user = _user_from_headers(auth_headers)
    db = TestSession()
    try:
        result = _resolve_account_ids(
            db, user, account_ids=f"  {account['id']}  ,, ", account_id=None
        )
        assert result == [account["id"]]
    finally:
        db.close()


def test_invalid_csv_raises_400(client, auth_headers):
    user = _user_from_headers(auth_headers)
    db = TestSession()
    try:
        with pytest.raises(HTTPException) as exc:
            _resolve_account_ids(db, user, account_ids="abc,def", account_id=None)
        assert exc.value.status_code == 400
    finally:
        db.close()


def test_foreign_account_id_rejected(client, auth_headers, account):
    """A user passing another user's account_id must not get data — and the
    response must be the same shape whether the account exists or not, so we
    don't leak existence information."""
    # Create a second user with their own account
    other = _user(client, "other", "other@test.com")
    db = TestSession()
    try:
        from backend.models import Account
        foreign = Account(user_id=other.id, name="Other", initial_balance=100, account_type="real", currency="USD")
        db.add(foreign)
        db.commit()
        foreign_id = foreign.id

        user = db.query(User).filter(User.username == "trader").first()
        with pytest.raises(HTTPException) as exc:
            _resolve_account_ids(db, user, account_ids=str(foreign_id), account_id=None)
        assert exc.value.status_code == 403

        # Same shape via legacy path
        with pytest.raises(HTTPException) as exc2:
            _resolve_account_ids(db, user, account_ids=None, account_id=foreign_id)
        assert exc2.value.status_code == 403
    finally:
        db.close()


def test_mixed_owned_and_foreign(client, auth_headers, account):
    """When the user owns some but not all of the requested IDs, return only
    the owned ones (don't error — they did pass at least one valid ID)."""
    other = _user(client, "other2", "other2@test.com")
    db = TestSession()
    try:
        from backend.models import Account
        foreign = Account(user_id=other.id, name="Other", initial_balance=100, account_type="real", currency="USD")
        db.add(foreign)
        db.commit()

        user = db.query(User).filter(User.username == "trader").first()
        result = _resolve_account_ids(
            db, user, account_ids=f"{account['id']},{foreign.id}", account_id=None
        )
        assert result == [account["id"]]
    finally:
        db.close()


def test_csv_input_capped(client, auth_headers, account):
    """Pathologically long CSV is truncated, not OOM'd. Owned IDs in the prefix
    still resolve."""
    user = _user_from_headers(auth_headers)
    db = TestSession()
    try:
        # 500 IDs, the real one near the front
        ids = [str(account["id"])] + [str(99000 + i) for i in range(500)]
        result = _resolve_account_ids(db, user, account_ids=",".join(ids), account_id=None)
        assert result == [account["id"]]
    finally:
        db.close()


# Helper: TestClient's auth_headers fixture doesn't expose the User row directly.
def _user_from_headers(_headers: dict) -> User:
    db = TestSession()
    try:
        return db.query(User).filter(User.username == "trader").first()
    finally:
        db.close()
