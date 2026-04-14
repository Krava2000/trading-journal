"""Tests for /auth/demo cooldown: we skip the expensive reseed on
back-to-back clicks but always refresh once the window expires."""

from datetime import datetime, timezone, timedelta

import pytest

from backend.routers import auth as auth_router
from backend.models import User, Trade, Account
from backend.tests.conftest import TestSession


@pytest.fixture(autouse=True)
def reset_cooldown_state():
    """Demo cooldown is process-local — reset between tests so one test's
    state does not bleed into the next."""
    auth_router._last_demo_seed.clear()
    yield
    auth_router._last_demo_seed.clear()


def _call_demo(client, lang="ru"):
    resp = client.post(f"/api/auth/demo?lang={lang}")
    assert resp.status_code == 200, resp.text
    return resp


def test_first_call_seeds_demo_user(client):
    _call_demo(client)

    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "demo").first()
        assert user is not None
        # Seed produced an account and some trades
        assert db.query(Account).filter(Account.user_id == user.id).count() >= 1
        assert db.query(Trade).join(Account, Account.id == Trade.account_id) \
                 .filter(Account.user_id == user.id).count() > 0
    finally:
        db.close()


def test_second_call_within_cooldown_skips_reseed(client):
    _call_demo(client)

    # Add a marker trade the normal seed would never insert. If a reseed
    # happens on the second /demo call, _wipe_demo_user deletes it.
    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "demo").first()
        assert user is not None
        account = db.query(Account).filter(Account.user_id == user.id).first()
        from backend.models import TradeDirection, TradeStatus
        marker = Trade(
            account_id=account.id,
            user_id=user.id,
            symbol="MARKER_XYZ",
            direction=TradeDirection.buy,
            status=TradeStatus.closed,
            entry_price=1.0,
            exit_price=1.1,
            lots=0.1,
            profit_loss=10.0,
            open_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
            close_time=datetime(2026, 1, 1, 1, tzinfo=timezone.utc),
        )
        db.add(marker)
        db.commit()
        marker_id = marker.id
    finally:
        db.close()

    _call_demo(client)  # within cooldown — should NOT reseed

    db = TestSession()
    try:
        still_there = db.query(Trade).filter(Trade.id == marker_id).first()
        assert still_there is not None, "cooldown click wiped data — reseed should have been skipped"
    finally:
        db.close()


def test_reseed_happens_after_cooldown_expires(client):
    _call_demo(client)

    # Insert marker as in the previous test
    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "demo").first()
        account = db.query(Account).filter(Account.user_id == user.id).first()
        from backend.models import TradeDirection, TradeStatus
        marker = Trade(
            account_id=account.id,
            user_id=user.id,
            symbol="MARKER_XYZ",
            direction=TradeDirection.buy,
            status=TradeStatus.closed,
            entry_price=1.0,
            exit_price=1.1,
            lots=0.1,
            profit_loss=10.0,
            open_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
            close_time=datetime(2026, 1, 1, 1, tzinfo=timezone.utc),
        )
        db.add(marker)
        db.commit()
        marker_id = marker.id
    finally:
        db.close()

    # Rewind the cached timestamp past the cooldown
    auth_router._last_demo_seed["ru"] = (
        datetime.now(timezone.utc) - auth_router.DEMO_RESEED_COOLDOWN - timedelta(seconds=1)
    )

    _call_demo(client)  # cooldown expired — reseed must run

    db = TestSession()
    try:
        gone = db.query(Trade).filter(Trade.id == marker_id).first()
        assert gone is None, "expired cooldown did not trigger a reseed"
    finally:
        db.close()


def test_en_and_ru_cooldowns_are_independent(client):
    _call_demo(client, lang="ru")
    _call_demo(client, lang="en")

    # Both users should exist even though they were seeded back-to-back
    db = TestSession()
    try:
        assert db.query(User).filter(User.username == "demo").first() is not None
        assert db.query(User).filter(User.username == "demo_en").first() is not None
    finally:
        db.close()

    # Each language tracked separately
    assert "ru" in auth_router._last_demo_seed
    assert "en" in auth_router._last_demo_seed
