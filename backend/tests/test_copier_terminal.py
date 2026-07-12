from unittest.mock import MagicMock, patch

from backend.copier.terminal import init_kwargs, ensure_ready, kill_terminal
from backend.copier.dblog import beat, log_event, notify_admin
from backend.models import CopierLog, CopierStatus


def test_init_kwargs_shapes():
    assert init_kwargs(r"C:\x\terminal64.exe", 5000) == {
        "path": r"C:\x\terminal64.exe", "timeout": 5000}
    kw = init_kwargs(r"C:\x\terminal64.exe", 5000, login=1, password="p", server="s")
    assert kw["login"] == 1 and kw["password"] == "p" and kw["server"] == "s"


def test_ensure_ready_happy_path():
    mt5 = MagicMock()
    mt5.initialize.return_value = True
    mt5.terminal_info.return_value = MagicMock(connected=True)
    mt5.account_info.return_value = MagicMock(login=123)
    assert ensure_ready(mt5, r"C:\x\terminal64.exe", 123, "pw", "Srv", "master") is True
    mt5.initialize.assert_called_once()


def test_ensure_ready_wrong_account_forces_restart():
    """account_info().login mismatch -> kill + programmatic relaunch with creds."""
    mt5 = MagicMock()
    mt5.initialize.return_value = True
    mt5.terminal_info.return_value = MagicMock(connected=True)
    # First attach lands on the wrong account, after restart the right one.
    mt5.account_info.side_effect = [MagicMock(login=999), MagicMock(login=123)]
    with patch("backend.copier.terminal.kill_terminal") as kill:
        ok = ensure_ready(mt5, r"C:\x\terminal64.exe", 123, "pw", "Srv", "m")
    assert ok is True
    kill.assert_called_once_with(r"C:\x\terminal64.exe")
    # Relaunch passes creds programmatically (no stuck login dialog).
    assert mt5.initialize.call_args.kwargs.get("login") == 123


def test_ensure_ready_gives_up_after_failed_restart():
    mt5 = MagicMock()
    mt5.initialize.return_value = False
    mt5.last_error.return_value = (-6, "auth failed")
    with patch("backend.copier.terminal.kill_terminal"):
        assert ensure_ready(mt5, r"C:\x\terminal64.exe", 123, "pw", "Srv", "m") is False


def test_kill_terminal_escapes_single_quotes_in_path():
    """A literal ' in the path must be PS-escaped ('') — otherwise it terminates
    the -eq single-quoted string early (silent filter corruption, worst case
    injection into the Stop-Process pipeline)."""
    with patch("backend.copier.terminal.subprocess.run") as run:
        kill_terminal(r"C:\O'Brien\terminal64.exe")
    cmd = run.call_args.args[0][3]  # ["powershell", "-NoProfile", "-Command", ps]
    assert "O''Brien" in cmd


def test_normalize_terminal_path_slash_and_case_agnostic():
    """I2: Windows paths are case-insensitive and slash-agnostic; raw string
    compares are not. One canonical form for all Python-side compares."""
    from backend.copier.terminal import normalize_terminal_path
    assert (normalize_terminal_path("C:/MT5_Copier/Slave_1/terminal64.exe")
            == normalize_terminal_path(r"c:\mt5_copier\slave_1\TERMINAL64.EXE"))
    assert (normalize_terminal_path(r"C:\mt5\.\slave\terminal64.exe")
            == normalize_terminal_path(r"C:\mt5\slave\terminal64.exe"))
    assert normalize_terminal_path("") == ""


def test_kill_terminal_is_slash_and_case_agnostic():
    """I2 kill side: a DB path stored as C:/… must still match the on-disk
    C:\\… process path. A raw  -eq 'C:/…'  literal can never match a backslash
    Get-Process Path -> kill_terminal becomes a silent no-op and recovery is
    dead. The filter must canonicalize BOTH sides (GetFullPath) and compare
    case-insensitively (-ieq)."""
    with patch("backend.copier.terminal.subprocess.run") as run:
        kill_terminal("C:/mt5_copier/slave_1/terminal64.exe")
    cmd = run.call_args.args[0][3]
    assert "-eq 'C:/mt5_copier/slave_1/terminal64.exe'" not in cmd
    assert "GetFullPath" in cmd
    assert "-ieq" in cmd


def test_log_event_and_beat(db_session):
    log_event(db_session, "copy_open", master_ticket=5, slave_id=1,
              symbol="EURUSD", action="open", retcode=10009, latency_ms=120)
    row = db_session.query(CopierLog).one()
    assert row.event == "copy_open" and row.retcode == 10009

    beat(db_session, "watcher", state="ok", detail='{"connected": true}')
    beat(db_session, "watcher", state="error", detail=None)  # upsert same row
    rows = db_session.query(CopierStatus).all()
    assert len(rows) == 1 and rows[0].state == "error"


def test_notify_admin_is_noop():
    notify_admin("copy_failed", "whatever")  # must not raise, returns None
