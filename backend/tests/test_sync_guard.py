"""sync_guard coalesces concurrent syncs of the same account.

A double-click, two browser tabs, or two users must not launch overlapping
broker syncs of the same account (duplicate exchange API calls -> rate-limit /
IP-ban risk, plus a stomped shared status dict).
"""
import threading
import time

import pytest

from backend import sync_guard


@pytest.fixture(autouse=True)
def _reset_guard():
    sync_guard._in_flight.clear()
    yield
    sync_guard._in_flight.clear()


def _wait_until(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


def test_spawn_sync_skips_account_already_in_flight():
    release = threading.Event()
    calls = []

    def target(account_ids, *a, **k):
        calls.append(list(account_ids))
        release.wait(timeout=5)

    try:
        first = sync_guard.spawn_sync(target, [1])
        assert first == [1]
        assert sync_guard.in_flight() == {1}
        # second trigger while the first run is still active → coalesced
        second = sync_guard.spawn_sync(target, [1])
        assert second == []
    finally:
        release.set()

    assert _wait_until(lambda: sync_guard.in_flight() == set()), "account never released"
    assert calls == [[1]], "target must run exactly once"

    # once nothing is in flight, a fresh trigger schedules again
    done = threading.Event()
    done.set()
    third = sync_guard.spawn_sync(lambda ids, *a, **k: None, [1])
    assert third == [1]
    assert _wait_until(lambda: sync_guard.in_flight() == set())


def test_spawn_sync_schedules_only_the_fresh_accounts():
    release = threading.Event()
    seen = []

    def target(account_ids, *a, **k):
        seen.append(sorted(account_ids))
        release.wait(timeout=5)

    try:
        assert sync_guard.spawn_sync(target, [1]) == [1]
        # trigger [1, 2] while 1 is in flight → only 2 is fresh
        assert sync_guard.spawn_sync(target, [1, 2]) == [2]
        assert sync_guard.in_flight() == {1, 2}
    finally:
        release.set()

    assert _wait_until(lambda: sync_guard.in_flight() == set())
    assert seen == [[1], [2]]


def test_connect_endpoint_routes_through_the_guard(client, auth_headers, account, monkeypatch):
    """The connect-* endpoints must dispatch via sync_guard.spawn_sync (so the
    coalescing applies), with the right target and account id."""
    from backend.tests.conftest import TestSession
    from backend.models import Account
    from backend import binance_sync

    db = TestSession()
    acc = db.query(Account).filter(Account.id == account["id"]).first()
    acc.binance_api_key = "k"
    acc.binance_api_secret = "s"
    db.commit()
    db.close()

    calls = []

    def fake_spawn(*a, **k):
        calls.append((a, k))
        return []

    monkeypatch.setattr("backend.sync_guard.spawn_sync", fake_spawn)
    r = client.post(f"/api/accounts/{account['id']}/connect-binance", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert len(calls) == 1
    args, _ = calls[0]
    assert args[0] is binance_sync.sync_accounts_now
    assert args[1] == [account["id"]]


def test_spawn_sync_releases_slot_if_thread_start_fails(monkeypatch):
    """If the worker thread can't even be started (thread/FD/memory exhaustion),
    the acquired slot must still be released — otherwise the account is blocked
    from every future sync until the process restarts."""
    import threading as _threading

    def boom(*a, **k):
        raise RuntimeError("can't start a new thread")

    monkeypatch.setattr(_threading, "Thread", boom)
    with pytest.raises(RuntimeError):
        sync_guard.spawn_sync(lambda ids, *a, **k: None, [5])
    assert sync_guard.in_flight() == set(), "slot leaked when thread start failed"


def test_spawn_sync_passes_through_args_and_releases_on_error():
    captured = {}

    def target(account_ids, days, *, user_id=None):
        captured["ids"] = list(account_ids)
        captured["days"] = days
        captured["user_id"] = user_id
        raise RuntimeError("boom")  # must still release the in-flight slot

    assert sync_guard.spawn_sync(target, [7], 30, user_id=42) == [7]
    assert _wait_until(lambda: sync_guard.in_flight() == set()), "slot not released after error"
    assert captured == {"ids": [7], "days": 30, "user_id": 42}
