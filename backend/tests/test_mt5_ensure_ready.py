"""Unit tests for _ensure_mt5_ready terminal lifecycle.

Covers the two MT5-cascade hardening changes:
  (A) deterministic restart — mt5.initialize() gets path= when MT5_TERMINAL_PATH
      is configured (so a force-kill recovery relaunches reliably), and behaves
      exactly as before when it's unset.
  (B') a login failure on a CONNECTED terminal skips the account WITHOUT force-
      killing the shared terminal — so one dead broker can't cascade into the
      other accounts of the same sync run. A force-kill is reserved for genuine
      terminal problems (not connected / initialize failed).

_ensure_mt5_ready takes the mt5 module as a parameter, so we drive it with a
fake — no MetaTrader5 install or real terminal needed.
"""
import types
import pytest

from backend import mt5_sync


class FakeMT5:
    def __init__(self, *, initialize=None, connected=None, login=None, account_login=1000):
        self._initialize = list(initialize if initialize is not None else [True])
        self._connected = list(connected if connected is not None else [True])
        self._login = list(login if login is not None else [True])
        self.account_login = account_login
        self.init_calls = []   # records kwargs of each initialize() call
        self.login_calls = 0
        self.shutdown_calls = 0

    def initialize(self, **kw):
        self.init_calls.append(kw)
        return self._initialize.pop(0) if self._initialize else True

    def terminal_info(self):
        c = self._connected.pop(0) if self._connected else True
        return types.SimpleNamespace(connected=c)

    def login(self, login, password=None, server=None, timeout=None):
        self.login_calls += 1
        return self._login.pop(0) if self._login else False

    def account_info(self):
        return types.SimpleNamespace(login=self.account_login)

    def last_error(self):
        return (-10005, "fake")

    def shutdown(self):
        self.shutdown_calls += 1


@pytest.fixture
def harness(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *a, **k: None)
    kills: list[int] = []
    monkeypatch.setattr(mt5_sync, "_kill_mt5", lambda: kills.append(1))
    monkeypatch.setattr(mt5_sync.settings, "MT5_TERMINAL_PATH", "")
    return types.SimpleNamespace(kills=kills, monkeypatch=monkeypatch)


def test_happy_path_no_kill(harness):
    fake = FakeMT5()  # initialize True, connected True, login True, account 1000
    assert mt5_sync._ensure_mt5_ready(fake, 1000, "pw", "Srv", "Acc") is True
    assert harness.kills == []         # no force-kill on the happy path
    assert fake.login_calls == 1


def test_connected_login_fail_skips_without_kill(harness):
    """A login failure on a connected terminal NEVER force-kills: it's an account/
    broker problem, and the kill+restart is futile and harmful (the relaunch auto-
    relogs into the same bad account and re-wedges). The account is skipped and the
    shared terminal is left untouched for the rest of the run."""
    fake = FakeMT5(login=[False, False])   # both in-place login attempts fail
    assert mt5_sync._ensure_mt5_ready(fake, 1000, "pw", "DeadBroker", "Acc") is False
    assert harness.kills == []         # terminal left untouched — no kill, no restart
    assert fake.login_calls == 2       # one in-place retry, then skip


def test_restart_reconnects_programmatically_to_intended_account(harness):
    """The post-kill restart connects via initialize(login=, password=, server=) —
    NOT a separate login() — so the fresh terminal goes straight to the intended
    account instead of auto-relogging into a previously-wedged one."""
    fake = FakeMT5(initialize=[True, True], connected=[False, True])  # Attempt 1 not connected → restart
    assert mt5_sync._ensure_mt5_ready(fake, 1000, "pw", "Srv", "Acc") is True
    assert harness.kills == [1]
    assert "login" not in fake.init_calls[0]            # Attempt-1 attach carries no creds
    assert fake.init_calls[1].get("login") == 1000      # restart connects programmatically
    assert fake.init_calls[1].get("password") == "pw"
    assert fake.init_calls[1].get("server") == "Srv"
    assert fake.login_calls == 0                        # no separate login() on the restart


def test_wrong_account_breaks_to_restart(harness):
    """Login succeeds but the terminal is on the WRONG account -> break out of the
    in-place loop and fall through to the force-kill restart (unchanged behavior)."""
    fake = FakeMT5(login=[True], account_login=99999)   # logged in, but as 99999 not 1000
    assert mt5_sync._ensure_mt5_ready(fake, 1000, "pw", "Srv", "Acc") is False
    assert harness.kills == [1]        # wrong-account weirdness still triggers a restart


def test_connected_login_recovers_on_inplace_retry(harness):
    fake = FakeMT5(login=[False, True])     # transient blip, then succeeds
    assert mt5_sync._ensure_mt5_ready(fake, 1000, "pw", "Srv", "Acc") is True
    assert harness.kills == []         # recovered without a destructive restart
    assert fake.login_calls == 2


def test_terminal_not_connected_triggers_restart(harness):
    # Attempt 1: initialize True but terminal NOT connected -> genuine terminal
    # problem -> force-kill + programmatic-connect restart. Attempt 2 then succeeds.
    fake = FakeMT5(initialize=[True, True], connected=[False, True])
    assert mt5_sync._ensure_mt5_ready(fake, 1000, "pw", "Srv", "Acc") is True
    assert harness.kills == [1]        # restart IS used for a terminal-level problem


def test_sync_one_connect_failure_is_account_auth_error(harness):
    """When _ensure_mt5_ready can't connect the account (deactivated, deleted, wrong
    creds, fake server), _sync_one must raise an ACCOUNT-level message that classifies
    as mt5_auth_failed ("check login/password/server") — NOT a "terminal not connected"
    message. The terminal is usually up; it's the account that won't authorize."""
    from backend.safe_errors import safe_broker_error

    harness.monkeypatch.setattr(mt5_sync, "_ensure_mt5_ready", lambda *a, **k: False)
    acc = types.SimpleNamespace(name="bad", mt5_login=2332, mt5_password="x", mt5_server="FakeSrv")

    with pytest.raises(RuntimeError) as ei:
        mt5_sync._sync_one(object(), object(), acc, {})

    assert safe_broker_error(RuntimeError(str(ei.value)), "mt5")["code"] == "mt5_auth_failed"


def test_init_kwargs_includes_path_when_configured(harness):
    harness.monkeypatch.setattr(mt5_sync.settings, "MT5_TERMINAL_PATH", r"C:\MT5\terminal64.exe")
    assert mt5_sync._mt5_init_kwargs(10000) == {"timeout": 10000, "path": r"C:\MT5\terminal64.exe"}


def test_init_kwargs_omits_path_when_unset(harness):
    assert mt5_sync._mt5_init_kwargs(10000) == {"timeout": 10000}


def test_init_kwargs_includes_credentials_when_given(harness):
    kw = mt5_sync._mt5_init_kwargs(30000, login=1000, password="pw", server="Srv")
    assert kw["timeout"] == 30000
    assert kw["login"] == 1000 and kw["password"] == "pw" and kw["server"] == "Srv"


def test_path_threaded_into_initialize(harness):
    harness.monkeypatch.setattr(mt5_sync.settings, "MT5_TERMINAL_PATH", r"C:\MT5\terminal64.exe")
    fake = FakeMT5()
    mt5_sync._ensure_mt5_ready(fake, 1000, "pw", "Srv", "Acc")
    assert fake.init_calls[0].get("path") == r"C:\MT5\terminal64.exe"
