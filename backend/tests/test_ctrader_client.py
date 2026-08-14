"""Regression tests for CTraderClient connection teardown (backend/ctrader_client.py).

Prod incident 2026-08-14: a CTraderError raised inside ``__enter__`` (or an
``__exit__`` hitting Spotware's no-op ``stopService`` while the connection was
momentarily down) leaked the underlying twisted ClientService, which
auto-reconnects forever. 77 zombie connections accumulated, each logging
"cTrader connection closed" every ~minute; and because
``TcpProtocol._send_queue`` is class-level state shared by every connection in
the process, the zombies stole outbound protobuf messages from live clients,
so every later sync timed out (30s Deferred) and added one more zombie.

Invariant under test: EVERY teardown path — failed ``__enter__`` included —
must force-stop the service via the twisted ``ClientService`` base class
(unconditional, unlike the Spotware override which no-ops when the connection
is momentarily down), exposed as the "ClientService" entry of
``_lazy_imports``.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import ctrader_client as cc


class FakeReactor:
    running = True  # _ensure_reactor_running() sees a live reactor and returns

    def callFromThread(self, fn, *args, **kwargs):
        fn(*args, **kwargs)


class FakeThreads:
    @staticmethod
    def blockingCallFromThread(reactor, fn):
        return fn()


class FakeBaseClientService:
    """Stands in for twisted.application.internet.ClientService."""

    stopped: list = []

    @classmethod
    def stopService(cls, client):
        cls.stopped.append(client)


class _Req:
    """Accepts arbitrary attribute assignment, like a protobuf message."""


class FakeSpotwareClient:
    """Mimics ctrader_open_api.Client, including its broken stopService."""

    connect_on_start = True
    fail_send = False

    def __init__(self, host, port, protocol):
        self.host = host
        self._on_connected = None

    def setConnectedCallback(self, cb):
        self._on_connected = cb

    def setDisconnectedCallback(self, cb):
        pass

    def setMessageReceivedCallback(self, cb):
        pass

    def startService(self):
        if self.connect_on_start:
            self._on_connected(self)

    def send(self, message, responseTimeoutInSeconds=30):
        if self.fail_send:
            raise RuntimeError("simulated Spotware failure")
        return b""

    def stopService(self):
        # The real override silently no-ops while disconnected; leaning on it
        # is exactly the leak. Teardown must go through the base class.
        raise AssertionError(
            "teardown must use the ClientService base, not the Spotware override"
        )


@pytest.fixture()
def lazy(monkeypatch):
    FakeBaseClientService.stopped = []

    class Client(FakeSpotwareClient):
        pass

    fake = {
        "Client": Client,
        "EndPoints": SimpleNamespace(
            PROTOBUF_LIVE_HOST="live", PROTOBUF_DEMO_HOST="demo", PROTOBUF_PORT=5035
        ),
        "Protobuf": None,
        "TcpProtocol": object,
        "pb": SimpleNamespace(ProtoOAApplicationAuthReq=_Req, ProtoOAAccountAuthReq=_Req),
        "pb_common": None,
        "reactor": FakeReactor(),
        "threads": FakeThreads,
        "ClientService": FakeBaseClientService,
    }
    monkeypatch.setattr(cc, "_lazy_imports", lambda: fake)
    return fake


def _make_client():
    return cc.CTraderClient(access_token="tok", account_id=1, host_type="demo")


class TestTeardownStopsService:
    def test_auth_failure_in_enter_stops_service(self, lazy):
        """__enter__ raising after startService must still stop the service —
        the context manager never calls __exit__ when __enter__ raises."""
        lazy["Client"].fail_send = True
        client = _make_client()
        with pytest.raises(cc.CTraderError):
            client.__enter__()
        assert len(FakeBaseClientService.stopped) == 1

    def test_connect_timeout_stops_service(self, lazy, monkeypatch):
        lazy["Client"].connect_on_start = False
        monkeypatch.setattr(cc.CTraderClient, "_CONNECT_TIMEOUT", 0.01, raising=False)
        client = _make_client()
        with pytest.raises(cc.CTraderError):
            client.__enter__()
        assert len(FakeBaseClientService.stopped) == 1

    def test_normal_exit_uses_base_stop(self, lazy):
        with _make_client():
            pass
        assert len(FakeBaseClientService.stopped) == 1

    def test_exit_idempotent(self, lazy):
        client = _make_client()
        client.__enter__()
        client.__exit__(None, None, None)
        client.__exit__(None, None, None)
        assert len(FakeBaseClientService.stopped) == 1
