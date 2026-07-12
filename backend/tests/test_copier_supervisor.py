from datetime import datetime, timedelta, timezone

from backend.copier.supervisor import is_stale, prune_log
from backend.models import CopierLog


def test_is_stale_boundaries():
    now = datetime(2026, 7, 9, 12, 0, 0, tzinfo=timezone.utc)
    fresh = now - timedelta(seconds=5)
    old = now - timedelta(seconds=45)
    assert is_stale(fresh, now) is False
    assert is_stale(old, now) is True
    assert is_stale(None, now) is True                      # never beat
    naive = (now - timedelta(seconds=45)).replace(tzinfo=None)
    assert is_stale(naive, now) is True                     # SQLite returns naive UTC


def test_prune_log_deletes_only_old_rows(db_session):
    old = CopierLog(event="copy_open")
    db_session.add(old)
    db_session.add(CopierLog(event="copy_close"))
    db_session.commit()
    # Backdate one row past the retention window.
    old.created_at = datetime.now(timezone.utc) - timedelta(days=91)
    db_session.commit()
    assert prune_log(db_session, keep_days=90) == 1
    assert db_session.query(CopierLog).count() == 1


def test_watcher_needs_respawn():
    from backend.copier.supervisor import watcher_needs_respawn
    assert watcher_needs_respawn(set(), {1}) is True
    assert watcher_needs_respawn({1, 2}, {1}) is True
    assert watcher_needs_respawn({1, 2}, {1, 2}) is False
    assert watcher_needs_respawn(set(), set()) is False


def test_escalate_backoff():
    from backend.copier.supervisor import escalate_backoff
    assert escalate_backoff(5.0) == 10.0
    assert escalate_backoff(40.0) == 60.0          # capped
    assert escalate_backoff(60.0) == 60.0           # already at cap


def test_past_startup_grace():
    """C3: the staleness watchdog must not judge a freshly-spawned child against
    the PREVIOUS incarnation's leftover copier_status row — after any daemon
    restart >30s the row is stale by definition, and killing on it at t≈3s
    (before ensure_ready's ~90s cold recovery can possibly beat) is a permanent
    kill/relogin storm."""
    from backend.copier.supervisor import STARTUP_GRACE_S, past_startup_grace
    assert past_startup_grace(None, 1000.0) is False               # never spawned by us
    assert past_startup_grace(1000.0, 1003.0) is False             # freshly spawned
    assert past_startup_grace(1000.0, 1000.0 + STARTUP_GRACE_S) is False   # boundary: still in grace
    assert past_startup_grace(1000.0, 1000.0 + STARTUP_GRACE_S + 0.1) is True
    assert past_startup_grace(50.0, 200.0, grace=100.0) is True    # custom grace


def test_startup_grace_covers_cold_recovery():
    """The grace must sit above ensure_ready's worst case (~90s: kill + 2x30s
    init attempts + sleeps) AND above the stale threshold, or the fix is moot."""
    from backend.copier.supervisor import STALE_AFTER_S, STARTUP_GRACE_S
    assert STARTUP_GRACE_S > 90.0
    assert STARTUP_GRACE_S > STALE_AFTER_S


def test_connection_changed():
    """I9: children read (terminal_path, login, server) from the DB once at
    process start — an admin edit reaches the daemon only via retire+respawn,
    and this is the decision that triggers it."""
    from backend.copier.supervisor import connection_changed
    spawned = (r"C:\mt5_copier\slave_1\terminal64.exe", 111, "Broker-Srv")
    assert connection_changed(
        spawned, (r"C:\mt5_copier\slave_1\terminal64.exe", 111, "Broker-Srv")) is False
    assert connection_changed(
        spawned, (r"C:\mt5_copier\slave_2\terminal64.exe", 111, "Broker-Srv")) is True   # path edit
    assert connection_changed(
        spawned, (r"C:\mt5_copier\slave_1\terminal64.exe", 222, "Broker-Srv")) is True   # login edit
    assert connection_changed(
        spawned, (r"C:\mt5_copier\slave_1\terminal64.exe", 111, "Other-Srv")) is True    # server edit
