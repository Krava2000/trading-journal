"""Tests for demo-user lifecycle: /auth/demo is idempotent (never wipes
on its own), while ``reseed_demo_user`` (called by the daily demo-reseed
daemon) is the only place that regenerates fresh data."""

from datetime import datetime, timezone

from backend.models import User, Trade, Account, TradeDirection, TradeStatus
from backend.tests.conftest import TestSession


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
        assert db.query(Account).filter(Account.user_id == user.id).count() >= 1
        assert db.query(Trade).join(Account, Account.id == Trade.account_id) \
                 .filter(Account.user_id == user.id).count() > 0
    finally:
        db.close()


def test_second_call_does_not_wipe(client):
    """Repeated /auth/demo must keep the existing demo user and its data.
    Reseeding now happens only via the daily daemon, never in the request
    path — so two concurrent visitors can't race on INSERT and a later
    visitor can't pull the rug from under an earlier one's session."""
    _call_demo(client)

    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "demo").first()
        original_id = user.id
        account = db.query(Account).filter(Account.user_id == user.id).first()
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

    _call_demo(client)

    db = TestSession()
    try:
        user = db.query(User).filter(User.username == "demo").first()
        assert user.id == original_id, "demo user id changed — a wipe happened"
        still_there = db.query(Trade).filter(Trade.id == marker_id).first()
        assert still_there is not None, "marker trade was wiped by /auth/demo"
    finally:
        db.close()


def test_reseed_demo_user_wipes_and_recreates():
    """The explicit ``reseed_demo_user`` (called by the daily daemon) is
    what produces fresh demo data: wipe existing, then recreate."""
    from backend.demo_seed import seed_demo_user, reseed_demo_user

    db = TestSession()
    try:
        original = seed_demo_user(db, lang="ru")
        db.commit()
        account = db.query(Account).filter(Account.user_id == original.id).first()
        marker = Trade(
            account_id=account.id,
            user_id=original.id,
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
    finally:
        db.close()

    # Fresh session for the daemon's reseed — matches production where the
    # daemon holds its own session, never the one handling requests.
    db = TestSession()
    try:
        reseed_demo_user(db, lang="ru")
        db.commit()
    finally:
        db.close()

    db = TestSession()
    try:
        gone = db.query(Trade).filter(Trade.symbol == "MARKER_XYZ").first()
        assert gone is None, "reseed did not wipe the marker trade"
        recreated = db.query(User).filter(User.username == "demo").first()
        assert recreated is not None, "reseed did not recreate the demo user"
        # Fresh data: seeded trades belong to the new user
        assert db.query(Trade).join(Account, Account.id == Trade.account_id) \
                 .filter(Account.user_id == recreated.id).count() > 0
    finally:
        db.close()


def test_en_and_ru_are_independent(client):
    _call_demo(client, lang="ru")
    _call_demo(client, lang="en")

    db = TestSession()
    try:
        assert db.query(User).filter(User.username == "demo").first() is not None
        assert db.query(User).filter(User.username == "demo_en").first() is not None
    finally:
        db.close()
