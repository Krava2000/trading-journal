"""A failing cTrader account must not poison the shared DB session for the rest.

_run_once / sync_accounts_now loop over all active accounts on ONE session. If
one account raises a session-deactivating DB error, the handler must rollback so
the next account can still sync — the other sync engines isolate per account.
"""

from backend import ctrader_sync
from backend.models import User, Account, Trade
from backend.tests.conftest import TestSession


def _make_two_ctrader_accounts() -> list[int]:
    db = TestSession()
    user = db.query(User).filter(User.username == "trader").first()
    accs = []
    for n in (111, 222):
        a = Account(user_id=user.id, name=f"ct-{n}", initial_balance=1, currency="USD",
                    ctrader_account_id=n, ctrader_refresh_token="enc", is_active=True)
        db.add(a)
        accs.append(a)
    db.commit()
    ids = [a.id for a in accs]
    db.close()
    return ids


def _poison_then_mark(state: dict):
    """Fake _sync_one: the first account poisons the session (a NOT NULL flush
    leaves it needing rollback); a later account writes a marker, which fails on
    a poisoned, un-rolled-back session."""
    def fake_sync_one(db, acc):
        state["n"] += 1
        if state["n"] == 1:
            db.add(Trade())   # missing NOT NULL columns
            db.flush()        # IntegrityError → session deactivated
        else:
            acc.ctrader_needs_reauth = True
            db.commit()
            state["second_id"] = acc.id
    return fake_sync_one


def test_run_once_isolates_failing_account(client, auth_headers, monkeypatch):
    _make_two_ctrader_accounts()
    monkeypatch.setattr(ctrader_sync, "SessionLocal", TestSession)
    state = {"n": 0}
    monkeypatch.setattr(ctrader_sync, "_sync_one", _poison_then_mark(state))

    ctrader_sync._run_once()

    assert state["n"] == 2, "second account was never attempted"
    assert "second_id" in state, "second account's commit failed — session was poisoned by the first"
    db = TestSession()
    assert db.get(Account, state["second_id"]).ctrader_needs_reauth is True
    db.close()


def test_sync_accounts_now_isolates_failing_account(client, auth_headers, monkeypatch):
    ids = _make_two_ctrader_accounts()
    monkeypatch.setattr(ctrader_sync, "SessionLocal", TestSession)
    monkeypatch.setattr(ctrader_sync.settings, "CTRADER_ENABLED", True)
    state = {"n": 0}
    monkeypatch.setattr(ctrader_sync, "_sync_one", _poison_then_mark(state))

    ctrader_sync.sync_accounts_now(ids)

    assert state["n"] == 2, "second account was never attempted"
    assert "second_id" in state, "second account's commit failed — session was poisoned by the first"
    db = TestSession()
    assert db.get(Account, state["second_id"]).ctrader_needs_reauth is True
    db.close()
