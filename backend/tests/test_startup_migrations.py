"""The startup DB-readiness retry guard (_wait_for_db).

A transient DB outage at boot (container still starting, brief network blip,
TCP up but not yet serving queries) must be retried with backoff rather than
crashing the process on import. Programming/other errors must NOT be retried.
"""

import pytest
from sqlalchemy.exc import OperationalError, InterfaceError


def _mk(exc, msg="database is starting up"):
    # OperationalError/InterfaceError take (statement, params, orig); others take a message.
    if issubclass(exc, (OperationalError, InterfaceError)):
        return exc("SELECT 1", {}, Exception(msg))
    return exc(msg)


class _FakeConn:
    def __init__(self, on_execute=None):
        self._on_execute = on_execute

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, *a, **k):
        if self._on_execute:
            self._on_execute()
        return None


class _FlakyEngine:
    """connect() raises `exc` the first `fail_connect` calls; once connected,
    execute() raises `exc` the first `fail_execute` calls."""

    def __init__(self, fail_connect=0, fail_execute=0, exc=OperationalError):
        self.fail_connect = fail_connect
        self.fail_execute = fail_execute
        self.exc = exc
        self.connect_calls = 0
        self.execute_calls = 0

    def connect(self):
        self.connect_calls += 1
        if self.connect_calls <= self.fail_connect:
            raise _mk(self.exc)
        eng = self

        def _on_execute():
            eng.execute_calls += 1
            if eng.execute_calls <= eng.fail_execute:
                raise _mk(eng.exc)

        return _FakeConn(on_execute=_on_execute)


def test_wait_for_db_retries_until_ready():
    from backend.main import _wait_for_db
    eng = _FlakyEngine(fail_connect=2)
    _wait_for_db(eng, attempts=5, base_delay=0.001, max_delay=0.005)
    assert eng.connect_calls == 3  # failed twice, succeeded on the third


def test_wait_for_db_raises_after_exhausting_attempts():
    from backend.main import _wait_for_db
    eng = _FlakyEngine(fail_connect=99)
    with pytest.raises(OperationalError):
        _wait_for_db(eng, attempts=3, base_delay=0.001, max_delay=0.005)
    assert eng.connect_calls == 3


def test_wait_for_db_returns_immediately_when_ready():
    from backend.main import _wait_for_db
    eng = _FlakyEngine()
    _wait_for_db(eng, attempts=5, base_delay=0.001, max_delay=0.005)
    assert eng.connect_calls == 1


def test_wait_for_db_retries_interface_error():
    """A connection dropped mid-handshake surfaces as InterfaceError (a sibling
    of OperationalError, not a subclass) — it must be retried too."""
    from backend.main import _wait_for_db
    eng = _FlakyEngine(fail_connect=2, exc=InterfaceError)
    _wait_for_db(eng, attempts=5, base_delay=0.001, max_delay=0.005)
    assert eng.connect_calls == 3


def test_wait_for_db_retries_query_failure_after_connect():
    """The realistic boot race: TCP accepts but the server can't serve queries
    yet — connect() succeeds, the SELECT 1 raises. Must be retried."""
    from backend.main import _wait_for_db
    eng = _FlakyEngine(fail_execute=2)
    _wait_for_db(eng, attempts=5, base_delay=0.001, max_delay=0.005)
    assert eng.execute_calls == 3  # query failed twice, succeeded on the third


def test_wait_for_db_does_not_retry_unrelated_errors():
    """Non-connection errors (programming bugs etc.) must propagate immediately,
    not be swallowed and retried for the whole backoff window."""
    from backend.main import _wait_for_db
    eng = _FlakyEngine(fail_connect=99, exc=ValueError)
    with pytest.raises(ValueError):
        _wait_for_db(eng, attempts=5, base_delay=0.001, max_delay=0.005)
    assert eng.connect_calls == 1  # no retry
