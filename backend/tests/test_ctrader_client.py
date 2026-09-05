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


# ── Spotware error replies ────────────────────────────────────────────────────
#
# Prod 2026-09-05 (Sentry PYTHON-FASTAPI-10 / PYTHON-FASTAPI-Z): Spotware
# answered a deal-list / order-list request with ``ProtoOAErrorRes`` under the
# request's clientMsgId. ``_send`` handed it over like any reply and the caller
# parsed it as the list it asked for — field 3 is ``deal`` (a message) on the
# list and ``errorCode`` (a string) on the error, so protobuf read the error
# text as a deal and died with ``DecodeError: Unexpected end-group tag``, which
# is not a CTraderError and crashed the whole account sync.

from datetime import datetime, timedelta, timezone


@pytest.fixture()
def lazy_real(monkeypatch):
    """Like ``lazy`` but with the REAL Spotware protobuf modules, so replies
    carry genuine payloadType discriminators and field layouts."""
    pb = pytest.importorskip("ctrader_open_api.messages.OpenApiMessages_pb2")
    pbc = pytest.importorskip("ctrader_open_api.messages.OpenApiCommonMessages_pb2")
    FakeBaseClientService.stopped = []

    class Client(FakeSpotwareClient):
        replies: dict = {}      # request class name -> reply
        responder = None        # or a callable(message) -> reply

        def send(self, message, responseTimeoutInSeconds=30):
            if type(self).responder is not None:
                return type(self).responder(message)
            return type(self).replies.get(type(message).__name__, b"")

    fake = {
        "Client": Client,
        "EndPoints": SimpleNamespace(
            PROTOBUF_LIVE_HOST="live", PROTOBUF_DEMO_HOST="demo", PROTOBUF_PORT=5035
        ),
        "Protobuf": None,
        "TcpProtocol": object,
        "pb": pb,
        "pb_common": pbc,
        "reactor": FakeReactor(),
        "threads": FakeThreads,
        "ClientService": FakeBaseClientService,
    }
    monkeypatch.setattr(cc, "_lazy_imports", lambda: fake)
    return fake


def _wrap(pbc, msg):
    """What the SDK's TcpProtocol hands to the response Deferred."""
    w = pbc.ProtoMessage()
    w.payloadType = msg.payloadType
    w.payload = msg.SerializeToString()
    w.clientMsgId = "1"
    return w


def _empty_list_res(lazy, cls_name: str):
    """An empty ProtoOADealListRes/ProtoOAOrderListRes with its proto2
    ``required`` fields set, so it actually serializes."""
    res = getattr(lazy["pb"], cls_name)()
    res.ctidTraderAccountId = 47694130
    res.hasMore = False
    return res


def _oa_error(lazy, code: str, description: str = "") -> object:
    err = lazy["pb"].ProtoOAErrorRes()
    err.ctidTraderAccountId = 47694130
    err.errorCode = code
    if description:
        err.description = description
    return _wrap(lazy["pb_common"], err)


_NOW = datetime(2026, 9, 5, 15, 0, tzinfo=timezone.utc)


class TestSpotwareErrorReplies:
    def test_error_payload_type_constants_match_sdk(self, lazy_real):
        assert cc.PROTO_OA_ERROR_RES == lazy_real["pb"].ProtoOAErrorRes().payloadType
        assert cc.PROTO_ERROR_RES == lazy_real["pb_common"].ProtoErrorRes().payloadType

    def test_send_raises_api_error_with_spotware_code(self, lazy_real):
        lazy_real["Client"].replies = {
            "ProtoOADealListReq": _oa_error(lazy_real, "TIMEOUT_ERROR", "Request timed out"),
        }
        with _make_client() as c:
            with pytest.raises(cc.CTraderApiError) as ei:
                c._send(lazy_real["pb"].ProtoOADealListReq())
        assert ei.value.code == "TIMEOUT_ERROR"
        assert "TIMEOUT_ERROR" in str(ei.value) and "Request timed out" in str(ei.value)
        assert isinstance(ei.value, cc.CTraderError)  # existing handlers keep working

    def test_common_proto_error_res_is_raised_too(self, lazy_real):
        err = lazy_real["pb_common"].ProtoErrorRes()
        err.errorCode = "CANT_ROUTE_REQUEST"
        lazy_real["Client"].replies = {"ProtoOATraderReq": _wrap(lazy_real["pb_common"], err)}
        with _make_client() as c:
            with pytest.raises(cc.CTraderApiError) as ei:
                c.account_info()
        assert ei.value.code == "CANT_ROUTE_REQUEST"

    def test_auth_rejection_surfaces_from_enter(self, lazy_real):
        """Account auth used to ignore its reply entirely — a dead token only
        showed up later as a DecodeError on an unrelated request."""
        lazy_real["Client"].replies = {
            "ProtoOAAccountAuthReq": _oa_error(lazy_real, "CH_ACCESS_TOKEN_INVALID", "Access token is invalid"),
        }
        with pytest.raises(cc.CTraderApiError) as ei:
            with _make_client():
                pass
        assert cc.needs_reauth(ei.value)
        assert FakeBaseClientService.stopped, "failed __enter__ must still stop the service"

    def test_error_reply_is_never_parsed_as_deal_list(self, lazy_real):
        """The exact prod failure: an error reply to ProtoOADealListReq."""
        from google.protobuf.message import DecodeError
        lazy_real["Client"].replies = {
            "ProtoOADealListReq": _oa_error(lazy_real, "TIMEOUT_ERROR", "Request timed out"),
        }
        with _make_client() as c:
            try:
                c.list_deals(_NOW - timedelta(hours=26), _NOW)
            except DecodeError:  # pragma: no cover - the regression
                pytest.fail("Spotware error reply was parsed as ProtoOADealListRes")
            except cc.CTraderApiError as e:
                assert e.code == "TIMEOUT_ERROR"
            else:
                pytest.fail("a failed-everywhere fetch must raise, not return []")

    def test_list_orders_returns_empty_on_transient_error(self, lazy_real):
        lazy_real["Client"].replies = {
            "ProtoOAOrderListReq": _oa_error(lazy_real, "TIMEOUT_ERROR"),
        }
        with _make_client() as c:
            assert c.list_orders(_NOW - timedelta(days=1), _NOW) == []

    def test_list_orders_reraises_dead_grant(self, lazy_real):
        lazy_real["Client"].replies = {
            "ProtoOAOrderListReq": _oa_error(lazy_real, "OA_AUTH_TOKEN_EXPIRED"),
        }
        with _make_client() as c:
            with pytest.raises(cc.CTraderApiError):
                c.list_orders(_NOW - timedelta(days=1), _NOW)

    def test_wrong_payload_type_is_rejected_before_parsing(self, lazy_real):
        """A reply of another type must not be decoded by accident."""
        lazy_real["Client"].replies = {
            "ProtoOADealListReq": _wrap(lazy_real["pb_common"], _empty_list_res(lazy_real, "ProtoOAOrderListRes")),
        }
        with _make_client() as c:
            with pytest.raises(cc.CTraderError, match="Unexpected Spotware reply"):
                c._list_deals_chunk(lazy_real["pb"], _NOW - timedelta(days=1), _NOW)

    def test_malformed_payload_becomes_ctrader_error(self, lazy_real):
        w = lazy_real["pb_common"].ProtoMessage()
        w.payloadType = lazy_real["pb"].ProtoOADealListRes().payloadType
        w.payload = b"\x1a\x03TIM"  # field 3, length 3 — garbage as a ProtoOADeal
        lazy_real["Client"].replies = {"ProtoOADealListReq": w}
        with _make_client() as c:
            with pytest.raises(cc.CTraderError, match="Malformed Spotware reply"):
                c._list_deals_chunk(lazy_real["pb"], _NOW - timedelta(days=1), _NOW)

    def test_raw_bytes_reply_still_accepted(self, lazy_real):
        """Stubs (and older SDK paths) hand back raw payload bytes with no
        wrapper — no payloadType means no type check, parse as before."""
        res = _empty_list_res(lazy_real, "ProtoOADealListRes")
        lazy_real["Client"].replies = {"ProtoOADealListReq": res.SerializeToString()}
        with _make_client() as c:
            assert c.list_deals(_NOW - timedelta(days=1), _NOW) == []


class TestListDealsChunkTolerance:
    """20-day window = 3 weekly chunks, iterated newest-first."""

    def _responder(self, lazy, outcomes: list):
        calls: list = []

        def responder(message):
            if type(message).__name__ != "ProtoOADealListReq":
                return b""
            calls.append((message.fromTimestamp, message.toTimestamp))
            outcome = outcomes[len(calls) - 1]
            if outcome == "ok":
                return _wrap(lazy["pb_common"], _empty_list_res(lazy, "ProtoOADealListRes"))
            return _oa_error(lazy, outcome)

        lazy["Client"].responder = responder
        return calls

    def test_newest_chunk_failure_keeps_older_chunks(self, lazy_real):
        calls = self._responder(lazy_real, ["TIMEOUT_ERROR", "ok", "ok"])
        with _make_client() as c:
            assert c.list_deals(_NOW - timedelta(days=20), _NOW) == []
        assert len(calls) == 3

    def test_all_chunks_failing_raises_instead_of_empty(self, lazy_real):
        """[] here would let the sync advance its watermark past 20 unread days."""
        calls = self._responder(lazy_real, ["TIMEOUT_ERROR", "INVALID_REQUEST", "TIMEOUT_ERROR"])
        with _make_client() as c:
            with pytest.raises(cc.CTraderApiError) as ei:
                c.list_deals(_NOW - timedelta(days=20), _NOW)
        assert ei.value.code == "TIMEOUT_ERROR"
        assert len(calls) == 3

    def test_dead_grant_stops_paging_immediately(self, lazy_real):
        calls = self._responder(lazy_real, ["CH_CTID_TRADER_ACCOUNT_NOT_FOUND", "ok", "ok"])
        with _make_client() as c:
            with pytest.raises(cc.CTraderApiError) as ei:
                c.list_deals(_NOW - timedelta(days=20), _NOW)
        assert cc.needs_reauth(ei.value)
        assert len(calls) == 1
