"""Synchronous facade over ``ctrader-open-api`` (Twisted) for use from
our sync-thread background workers.

Why wrap it. ``ctrader-open-api`` is fully event-driven — callbacks fire on
the Twisted reactor thread. Our sync modules (``mt5_sync``, ``bybit_sync`` …)
are plain OS threads that expect blocking call semantics. This file bridges
the two: one process-wide reactor thread is started lazily, and every
request is dispatched via :func:`twisted.internet.threads.blockingCallFromThread`
so callers see clean synchronous APIs.

Each :class:`CTraderClient` owns one TCP connection, performs application +
account auth on ``__enter__``, and tears down on ``__exit__``. A short-lived
connection per sync cycle is fine for v1; we can switch to a pooled
long-lived one later if protocol overhead becomes meaningful.

Tests mock this class wholesale — the sync engine depends on the interface,
not the protobuf internals. The protocol-level smoke test happens against a
real IC Markets cTrader demo account (see plans/ctrader_integration.md §9).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from .config import settings

logger = logging.getLogger(__name__)

# Imports guarded so that importing ``ctrader_sync`` during tests doesn't
# require Twisted if the test doesn't actually touch the client. If the
# feature is disabled, the sync module short-circuits before reaching here.
_TWISTED_LAZY: Optional[dict] = None


def _lazy_imports() -> dict:
    """Late-import Twisted/protobuf so module import stays cheap and
    test-friendly. Returns a dict of the symbols we need."""
    global _TWISTED_LAZY
    if _TWISTED_LAZY is not None:
        return _TWISTED_LAZY

    from ctrader_open_api import Client, EndPoints, Protobuf, TcpProtocol
    from ctrader_open_api.messages import OpenApiMessages_pb2 as pb
    from ctrader_open_api.messages import OpenApiCommonMessages_pb2 as pb_common
    from twisted.application.internet import ClientService
    from twisted.internet import reactor, threads

    _TWISTED_LAZY = {
        "Client": Client,
        "EndPoints": EndPoints,
        "Protobuf": Protobuf,
        "TcpProtocol": TcpProtocol,
        "pb": pb,
        "pb_common": pb_common,
        "reactor": reactor,
        "threads": threads,
        "ClientService": ClientService,
    }
    return _TWISTED_LAZY


# ── Reactor-in-a-thread singleton ─────────────────────────────────────────────

_reactor_lock = threading.Lock()
_reactor_thread: Optional[threading.Thread] = None

# Process-wide symbols cache: Spotware returns hundreds of symbols and the
# mapping doesn't change between syncs. Caching saves ~1-3s per sync cycle
# and avoids the heavy list_symbols request causing 30s protocol timeouts.
_SYMBOLS_CACHE_TTL_SECONDS = 24 * 3600
_symbols_cache_lock = threading.Lock()
_symbols_cache: dict[int, tuple[float, dict[int, str]]] = {}  # account_id -> (timestamp, mapping)
_symbol_details_cache: dict[tuple, tuple[float, dict[int, dict]]] = {}  # (account_id, "details") -> (timestamp, {sid: {...}})


def _ensure_reactor_running() -> None:
    """Start the Twisted reactor in a dedicated daemon thread if it isn't
    already running. Idempotent — repeated calls are a no-op.

    Twisted's default reactor is a process-wide singleton, so we guard
    startup with a lock to avoid the "already running" race.
    """
    global _reactor_thread
    with _reactor_lock:
        if _reactor_thread is not None and _reactor_thread.is_alive():
            return
        lazy = _lazy_imports()
        reactor = lazy["reactor"]
        if reactor.running:
            return

        def _run() -> None:
            # installSignalHandlers=False — we're not the main thread, Twisted
            # will refuse otherwise.
            reactor.run(installSignalHandlers=False)

        _reactor_thread = threading.Thread(target=_run, daemon=True, name="twisted-reactor")
        _reactor_thread.start()


# ── Data records ─────────────────────────────────────────────────────────────

@dataclass
class OrderRecord:
    """Subset of cTrader's ProtoOAOrder that the sync engine needs.

    Surfaces SL/TP (lives here, not on deals) plus the submitted price and
    status so the sync can also materialize *cancelled* orders as
    ``status=cancelled`` Trade rows.
    """
    order_id: str
    position_id: str
    symbol_id: int
    trade_side: str              # "BUY" or "SELL"
    order_type: str              # "MARKET", "LIMIT", "STOP", "STOP_LIMIT"
    order_status: str            # "FILLED", "CANCELLED", "EXPIRED", ...
    volume: int                  # requested volume (units * 100)
    limit_price: Optional[float]
    stop_price: Optional[float]
    stop_loss: Optional[float]
    take_profit: Optional[float]
    created_timestamp_ms: int


@dataclass
class DealRecord:
    """Subset of cTrader's ProtoOADeal that the sync engine needs.

    We flatten protobuf to a plain dataclass so tests can build synthetic
    deals without importing the Spotware package.
    """
    deal_id: str
    position_id: str
    order_id: str
    symbol_id: int
    trade_side: str              # "BUY" or "SELL"
    volume: int                  # units (divide by 100 for lots on most symbols)
    filled_volume: int
    execution_price: float
    commission: float            # in account currency, signed
    gross_profit: float          # closing deals only
    swap: float                  # from closePositionDetail
    balance_after: float         # from closePositionDetail
    created_timestamp_ms: int
    close_position_entry_price: Optional[float]  # None on opening deals
    close_position_lots: Optional[int]
    # Monetary exponent: real value = protocol value / 10**moneyDigits. cTrader
    # scales commission by the deal's moneyDigits and grossProfit/swap/balance by
    # the closePositionDetail's. Default 2 (cents) preserves the legacy /100.
    money_digits: int = 2
    close_money_digits: int = 2


# ── Client ────────────────────────────────────────────────────────────────────

class CTraderClient:
    """Synchronous wrapper around one Spotware protobuf connection.

    Construct with an OAuth access token (short-lived; caller must refresh
    first if needed), a ``ctidTraderAccountId``, and the host type. Use as a
    context manager — entry performs app auth + account auth, exit drops the
    connection.

    Calls block via :func:`blockingCallFromThread`. Default per-request
    timeout is 30 s; pass a different value to the methods if needed.
    """

    def __init__(self, access_token: str, account_id: int, host_type: Optional[str] = None):
        self.access_token = access_token
        self.account_id = int(account_id)
        self.host_type = (host_type or settings.CTRADER_HOST_TYPE or "live").lower()
        self._client = None
        self._connected_evt = threading.Event()
        self._symbols_cache: Optional[dict[int, str]] = None

    # Context-manager plumbing ────────────────────────────────────────────────

    _CONNECT_TIMEOUT = 20.0

    def __enter__(self) -> "CTraderClient":
        _ensure_reactor_running()
        lazy = _lazy_imports()
        EndPoints = lazy["EndPoints"]
        TcpProtocol = lazy["TcpProtocol"]
        Client = lazy["Client"]

        host = (EndPoints.PROTOBUF_LIVE_HOST if self.host_type == "live"
                else EndPoints.PROTOBUF_DEMO_HOST)
        self._client = Client(host, EndPoints.PROTOBUF_PORT, TcpProtocol)
        self._client.setConnectedCallback(self._on_connected)
        self._client.setDisconnectedCallback(self._on_disconnected)
        self._client.setMessageReceivedCallback(lambda c, msg: None)

        # startService kicks off the TCP+TLS handshake on the reactor thread
        lazy["reactor"].callFromThread(self._client.startService)
        try:
            if not self._connected_evt.wait(timeout=self._CONNECT_TIMEOUT):
                raise CTraderError("Timed out connecting to cTrader Open API")
            self._app_auth()
            self._account_auth()
        except BaseException:
            # ``with`` never calls __exit__ when __enter__ raises — tear down
            # here or the started service reconnects forever (see _shutdown).
            self._shutdown()
            raise
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self._shutdown()

    def _shutdown(self) -> None:
        """Force-stop the underlying service. Idempotent.

        Spotware's ``Client.stopService`` override silently no-ops while the
        connection is momentarily down (``if self.running and self.isConnected``),
        but a started ClientService keeps auto-reconnecting until stopped — so
        relying on the override leaks a zombie connection that reconnects
        forever. Worse, ``TcpProtocol._send_queue`` is class-level state shared
        by every connection in the process, so zombies steal outbound messages
        from live clients and every later sync times out, leaking one more
        zombie per cycle. Call the twisted ``ClientService`` base directly: it
        closes a live connection AND cancels the retry loop unconditionally.
        """
        client, self._client = self._client, None
        if client is None:
            return
        lazy = _lazy_imports()

        def _stop() -> None:
            try:
                lazy["ClientService"].stopService(client)
            except Exception:
                logger.debug("cTrader stopService failed", exc_info=True)

        try:
            lazy["reactor"].callFromThread(_stop)
        except Exception:
            logger.debug("cTrader teardown dispatch failed", exc_info=True)

    # Reactor callbacks ───────────────────────────────────────────────────────

    def _on_connected(self, client) -> None:
        self._connected_evt.set()

    def _on_disconnected(self, client, reason) -> None:
        logger.info("cTrader connection closed: %s", getattr(reason, "getErrorMessage", lambda: reason)())

    # Private: blocking send ──────────────────────────────────────────────────

    def _send(self, message, timeout: float = 30.0):
        """Dispatch a protobuf message on the reactor thread and block until
        the Deferred fires. Returns the reply — the SDK's ``ProtoMessage``
        wrapper (``payloadType`` + ``payload`` bytes); decode it with
        :func:`_parse_response`, never with a bare ``ParseFromString``.

        Spotware answers a failed request with ``ProtoOAErrorRes`` /
        ``ProtoErrorRes`` under the SAME clientMsgId, so the SDK resolves the
        Deferred with it like any other reply. It is raised here, once, as
        :class:`CTraderApiError`, so no caller can mistake an error for the
        message it asked for. (Prod 2026-09-05: an error reply parsed as
        ``ProtoOADealListRes`` died inside protobuf with ``DecodeError:
        Unexpected end-group tag`` and crashed the whole account sync.)
        """
        lazy = _lazy_imports()
        reactor = lazy["reactor"]
        threads = lazy["threads"]
        if self._client is None:
            raise CTraderError("Client is not connected")
        try:
            resp = threads.blockingCallFromThread(
                reactor,
                lambda: self._client.send(message, responseTimeoutInSeconds=int(timeout)),
            )
        except Exception as e:
            raise CTraderError(f"Spotware request failed: {e}") from e
        _raise_if_error_response(resp, lazy)
        return resp

    # Auth sequence ───────────────────────────────────────────────────────────

    def _app_auth(self) -> None:
        pb = _lazy_imports()["pb"]
        req = pb.ProtoOAApplicationAuthReq()
        req.clientId = settings.CTRADER_CLIENT_ID
        req.clientSecret = settings.CTRADER_CLIENT_SECRET
        self._send(req)

    def _account_auth(self) -> None:
        pb = _lazy_imports()["pb"]
        req = pb.ProtoOAAccountAuthReq()
        req.ctidTraderAccountId = self.account_id
        req.accessToken = self.access_token
        self._send(req)

    # Public API ──────────────────────────────────────────────────────────────

    def symbol_details(self, symbol_ids: list[int]) -> dict[int, dict]:
        """Return ``{symbolId: {"lotSize": int}}`` for the requested ids.

        ``list_symbols`` only returns the lightweight name mapping. Full
        symbol metadata (``lotSize``, ``pipPosition``) lives behind a second
        endpoint, ``ProtoOASymbolByIdReq``, which takes a batch of ids.

        We cache the result process-wide alongside the symbols name cache so
        a burst of syncs doesn't re-pull symbol details every time.
        """
        import time as _time
        if not symbol_ids:
            return {}
        now = _time.time()
        cache_key = (self.account_id, "details")
        with _symbols_cache_lock:
            entry = _symbol_details_cache.get(cache_key)
        cached: dict[int, dict] = {}
        if entry and now - entry[0] < _SYMBOLS_CACHE_TTL_SECONDS:
            cached = entry[1]
        missing = [sid for sid in symbol_ids if sid not in cached]
        if missing:
            pb = _lazy_imports()["pb"]
            req = pb.ProtoOASymbolByIdReq()
            req.ctidTraderAccountId = self.account_id
            req.symbolId.extend(int(s) for s in missing)
            resp = _parse_response(self._send(req, timeout=60.0), pb.ProtoOASymbolByIdRes)
            for s in resp.symbol:
                cached[int(s.symbolId)] = {
                    "lotSize": int(getattr(s, "lotSize", 0) or 0),
                    "pipPosition": int(getattr(s, "pipPosition", 0) or 0),
                }
            with _symbols_cache_lock:
                _symbol_details_cache[cache_key] = (now, cached)
        return {sid: cached[sid] for sid in symbol_ids if sid in cached}

    def list_symbols(self) -> dict[int, str]:
        """Return ``{symbolId: symbolName}`` for this trading account.

        Cached both per-instance and process-wide for 24h to avoid hitting
        the protocol with a heavy ~100KB symbols payload on every sync cycle.
        The mapping is stable across syncs for a given trading account.
        """
        import time as _time
        if self._symbols_cache is not None:
            return self._symbols_cache
        now = _time.time()
        with _symbols_cache_lock:
            entry = _symbols_cache.get(self.account_id)
        if entry and now - entry[0] < _SYMBOLS_CACHE_TTL_SECONDS:
            self._symbols_cache = entry[1]
            return self._symbols_cache
        pb = _lazy_imports()["pb"]
        req = pb.ProtoOASymbolsListReq()
        req.ctidTraderAccountId = self.account_id
        resp = _parse_response(self._send(req, timeout=60.0), pb.ProtoOASymbolsListRes)
        mapping = {s.symbolId: s.symbolName for s in resp.symbol}
        self._symbols_cache = mapping
        with _symbols_cache_lock:
            _symbols_cache[self.account_id] = (now, mapping)
        return mapping

    # Spotware's ProtoOADealListReq enforces a max query window around 7 days
    # in practice (undocumented). A naive 1-year request silently returns only
    # the tail of the window, so we page in week-sized chunks forward.
    _DEAL_WINDOW = timedelta(days=7)

    def list_deals(self, from_ts: datetime, to_ts: datetime) -> list[DealRecord]:
        """Fetch all deals filled between ``from_ts`` and ``to_ts`` (both UTC).

        Chunked in week-sized windows — iterated newest-first so recent deals
        always come through even if Spotware flakes on an older chunk. Returns
        partial results on repeated failures rather than raising, so the sync
        loop still stores whatever it did get — but raises when NOT ONE chunk
        came back (the caller would otherwise advance its watermark past a
        window nobody read) and on a dead OAuth grant (see ``needs_reauth``).
        """
        pb = _lazy_imports()["pb"]
        all_deals: list[DealRecord] = []
        chunk_end = to_ts
        failed_chunks = 0
        succeeded = 0
        last_error: Optional[CTraderError] = None
        while chunk_end > from_ts:
            chunk_start = max(chunk_end - self._DEAL_WINDOW, from_ts)
            try:
                all_deals.extend(self._list_deals_chunk(pb, chunk_start, chunk_end))
                failed_chunks = 0  # reset streak on a successful chunk
                succeeded += 1
            except CTraderError as e:
                if needs_reauth(e):
                    raise
                failed_chunks += 1
                last_error = e
                logger.warning(
                    "cTrader deal chunk failed (%s → %s): %s",
                    chunk_start.date(), chunk_end.date(), e,
                )
                if failed_chunks >= 3:
                    # Three flaky chunks in a row → give up older history and
                    # keep the recent deals we already have.
                    logger.info(
                        "cTrader deal backfill stopped at %s after repeated timeouts",
                        chunk_start.date(),
                    )
                    break
            chunk_end = chunk_start
        if not succeeded and last_error is not None:
            raise last_error
        return all_deals

    def _list_deals_chunk(self, pb, from_ts: datetime, to_ts: datetime) -> list[DealRecord]:
        req = pb.ProtoOADealListReq()
        req.ctidTraderAccountId = self.account_id
        req.fromTimestamp = int(from_ts.timestamp() * 1000)
        req.toTimestamp = int(to_ts.timestamp() * 1000)
        resp = _parse_response(self._send(req), pb.ProtoOADealListRes)
        logger.info("[ctrader] deal chunk %s → %s: %d deals (hasMore=%s)",
                    from_ts.date(), to_ts.date(), len(resp.deal), resp.hasMore)
        if resp.hasMore:
            # Within a 7-day chunk hasMore means >1000 deals — split further.
            mid = from_ts + (to_ts - from_ts) / 2
            return self._list_deals_chunk(pb, from_ts, mid) + self._list_deals_chunk(pb, mid, to_ts)
        return [_to_record(d) for d in resp.deal]

    # Spotware protobuf enum names, not hand-mirrored ints — the .proto has
    # moved these around historically and we shouldn't encode brittle magic
    # numbers. ``_resolve_enum_name`` looks up via the message descriptor.
    _ORDER_TYPE_NAMES: dict[int, str] = {}
    _ORDER_STATUS_NAMES: dict[int, str] = {}

    def list_orders(self, from_ts: datetime, to_ts: datetime) -> list[OrderRecord]:
        """Fetch orders whose lifecycle events fell inside ``[from_ts, to_ts]``.

        Used for two things in the sync engine:
          1. Extracting SL/TP levels for the opening order of each position —
             they live on orders in cTrader, not on deals.
          2. Materializing *cancelled* orders as `status=cancelled` trades so
             the journal mirrors what the trader sees in Order History.
        """
        pb = _lazy_imports()["pb"]
        req = pb.ProtoOAOrderListReq()
        req.ctidTraderAccountId = self.account_id
        req.fromTimestamp = int(from_ts.timestamp() * 1000)
        req.toTimestamp = int(to_ts.timestamp() * 1000)
        try:
            resp = _parse_response(self._send(req), pb.ProtoOAOrderListRes)
        except CTraderError as e:
            if needs_reauth(e):
                raise  # dead grant — the sync must flag the account, not carry on
            logger.warning("cTrader order list fetch failed: %s", e)
            return []
        return [_order_to_record(o, self._ORDER_TYPE_NAMES, self._ORDER_STATUS_NAMES)
                for o in resp.order]

    @staticmethod
    def sl_tp_map_from_orders(orders: list["OrderRecord"]) -> dict[str, tuple[Optional[float], Optional[float]]]:
        """Build ``{position_id: (stop_loss, take_profit)}`` from the first
        opening order per position. Later orders (partial-close markets) can
        carry their own SL/TP snapshots that differ from what was set at open.
        """
        out: dict[str, tuple[Optional[float], Optional[float]]] = {}
        # Sort chronologically so "first seen" really is the oldest order.
        for o in sorted(orders, key=lambda x: x.created_timestamp_ms):
            if not o.position_id or o.position_id in out:
                continue
            if o.stop_loss is None and o.take_profit is None:
                continue
            out[o.position_id] = (o.stop_loss, o.take_profit)
        return out

    def account_info(self) -> dict:
        """Return ``{balance, equity, leverage, currency, broker}`` for the
        authenticated account."""
        pb = _lazy_imports()["pb"]
        req = pb.ProtoOATraderReq()
        req.ctidTraderAccountId = self.account_id
        resp = _parse_response(self._send(req), pb.ProtoOATraderRes)
        tr = resp.trader
        # balance is scaled by the trader's moneyDigits (real = balance / 10**digits);
        # leverageInCents is always hundredths regardless.
        money_digits = _money_digits(tr, 2)
        return {
            "balance": tr.balance / (10 ** money_digits),
            "leverage": tr.leverageInCents / 100,
            "currency": tr.depositAssetId,
            "broker": getattr(tr, "brokerName", None),
        }


# ── Helpers ───────────────────────────────────────────────────────────────────

class CTraderError(RuntimeError):
    """Transport- or protocol-level error talking to the Spotware API."""


class CTraderApiError(CTraderError):
    """Spotware explicitly rejected a request (``ProtoOAErrorRes`` /
    ``ProtoErrorRes``). ``code`` is Spotware's symbolic error code, e.g.
    ``TIMEOUT_ERROR``, ``INVALID_REQUEST``, ``CH_ACCESS_TOKEN_INVALID``."""

    def __init__(self, code: str, description: str = ""):
        self.code = code or "UNKNOWN_ERROR"
        self.description = description or ""
        msg = f"Spotware error {self.code}"
        if self.description:
            msg += f": {self.description}"
        super().__init__(msg)


# Error codes meaning the stored OAuth grant no longer works for this account:
# only the user re-running the OAuth flow fixes it (``Account.ctrader_needs_reauth``,
# the same flag ``ctrader_oauth.refresh_if_needed`` sets when the refresh token
# dies). Deliberately NOT here: ACCOUNT_NOT_AUTHORIZED (per-connection auth
# state, not the grant) and CH_CLIENT_AUTH_FAILURE (our app credentials — a
# config problem on our side, nothing the user can fix by reconnecting).
REAUTH_ERROR_CODES = frozenset({
    "CH_ACCESS_TOKEN_INVALID",
    "OA_AUTH_TOKEN_EXPIRED",
    "CH_CTID_TRADER_ACCOUNT_NOT_FOUND",
})


def needs_reauth(exc: BaseException) -> bool:
    """True if ``exc`` is a Spotware rejection that only re-authorising fixes."""
    return isinstance(exc, CTraderApiError) and exc.code in REAUTH_ERROR_CODES


# payloadType discriminators of Spotware's two error replies. Pinned as plain
# numbers so comparing needs no SDK import; test_ctrader_client asserts they
# match the SDK's ProtoOAPayloadType / ProtoPayloadType enums.
PROTO_OA_ERROR_RES = 2142
PROTO_ERROR_RES = 50


def _raise_if_error_response(resp, lazy: dict) -> None:
    """Raise :class:`CTraderApiError` if ``resp`` is a Spotware error reply.

    ``resp`` is whatever the SDK resolved the request Deferred with — normally
    the ``ProtoMessage`` wrapper carrying ``payloadType`` + ``payload``. Anything
    without a ``payloadType`` is passed through untouched (tests stub raw bytes).
    """
    ptype = getattr(resp, "payloadType", None)
    if ptype == PROTO_OA_ERROR_RES:
        cls = getattr(lazy.get("pb"), "ProtoOAErrorRes", None)
    elif ptype == PROTO_ERROR_RES:
        cls = getattr(lazy.get("pb_common"), "ProtoErrorRes", None)
    else:
        return
    code, description = "UNKNOWN_ERROR", ""
    if cls is not None:
        try:
            err = cls()
            err.ParseFromString(_payload_bytes(resp))
            code = err.errorCode or code
            description = err.description or ""
        except Exception:
            logger.debug("Could not decode Spotware error payload", exc_info=True)
    raise CTraderApiError(code, description)


def _parse_response(resp, message_cls):
    """Decode a Spotware reply into ``message_cls``.

    Checks the wrapper's ``payloadType`` against the type the caller expects
    BEFORE touching the bytes: protobuf carries no self-description, so the
    bytes of one message type parse as another only by accident, and when
    they don't the failure is a bare ``DecodeError`` from inside the decoder.
    Either way the caller gets a :class:`CTraderError` it already handles.
    """
    expected = getattr(message_cls(), "payloadType", None)
    ptype = getattr(resp, "payloadType", None)
    if ptype is not None and expected and ptype != expected:
        raise CTraderError(
            f"Unexpected Spotware reply: payloadType {ptype} where "
            f"{message_cls.__name__} ({expected}) was expected"
        )
    msg = message_cls()
    try:
        msg.ParseFromString(_payload_bytes(resp))
    except Exception as e:  # google.protobuf.message.DecodeError and friends
        raise CTraderError(f"Malformed Spotware reply for {message_cls.__name__}: {e}") from e
    return msg


def _payload_bytes(resp) -> bytes:
    """``ctrader-open-api`` sometimes returns the raw payload, sometimes a
    ProtoMessage wrapper. Normalize so downstream ParseFromString works."""
    if hasattr(resp, "payload"):
        return resp.payload
    if isinstance(resp, (bytes, bytearray)):
        return bytes(resp)
    if hasattr(resp, "SerializeToString"):
        return resp.SerializeToString()
    return bytes(resp)


def _enum_name(message, field: str) -> str:
    """Resolve a protobuf enum field on ``message`` to its symbolic name.
    Returns ``"UNKNOWN"`` if the field isn't present or the value is unset.
    """
    try:
        val = int(getattr(message, field, 0) or 0)
        fd = message.DESCRIPTOR.fields_by_name.get(field)
        if fd is not None and fd.enum_type is not None:
            v = fd.enum_type.values_by_number.get(val)
            if v is not None:
                return v.name
    except Exception:
        pass
    return "UNKNOWN"


def _order_to_record(o, _type_names: dict, _status_names: dict) -> OrderRecord:
    """Flatten a Spotware ``ProtoOAOrder`` into our ``OrderRecord``.

    Resolves enum fields by name via the protobuf descriptor so we don't
    rely on hardcoded ints (Spotware has renumbered these historically).
    """
    td = getattr(o, "tradeData", None)
    side = "BUY" if _enum_name(td, "tradeSide") == "BUY" else "SELL"
    return OrderRecord(
        order_id=str(o.orderId),
        position_id=str(getattr(o, "positionId", "") or ""),
        symbol_id=int(getattr(td, "symbolId", 0) or 0) if td is not None else int(getattr(o, "symbolId", 0) or 0),
        trade_side=side,
        # Strip the common ORDER_STATUS_ prefix so ``CANCELLED`` matches our
        # status check regardless of proto version.
        order_type=_enum_name(o, "orderType"),
        order_status=_enum_name(o, "orderStatus").removeprefix("ORDER_STATUS_"),
        volume=int(getattr(td, "volume", 0) or 0) if td is not None else int(getattr(o, "volume", 0) or 0),
        limit_price=float(getattr(o, "limitPrice", 0.0)) if getattr(o, "limitPrice", 0) else None,
        stop_price=float(getattr(o, "stopPrice", 0.0)) if getattr(o, "stopPrice", 0) else None,
        stop_loss=float(getattr(o, "stopLoss", 0.0)) if getattr(o, "stopLoss", 0) else None,
        take_profit=float(getattr(o, "takeProfit", 0.0)) if getattr(o, "takeProfit", 0) else None,
        created_timestamp_ms=int(getattr(o, "utcLastUpdateTimestamp", 0) or getattr(o, "expirationTimestamp", 0) or 0),
    )


def _money_digits(obj, default: int) -> int:
    """Return the monetary exponent for a Spotware message (real = value / 10**n).

    moneyDigits is a proto3 field that reads 0 when unset, so a plain truthiness
    fallback (``x or default``) would coerce a LEGITIMATE 0 — whole-unit deposit
    currencies like JPY/HUF/KRW — to the default and divide P&L by 100 instead of
    1. Use proto presence (``HasField``) to tell 'unset → default' from 'really 0'.
    Objects without HasField (test fakes / non-proto) trust the value as-is.
    """
    val = getattr(obj, "moneyDigits", None)
    if val is None:
        return default
    has_field = getattr(obj, "HasField", None)
    if callable(has_field):
        try:
            return int(val) if has_field("moneyDigits") else default
        except (ValueError, TypeError):
            pass
    return int(val)


def _to_record(d) -> DealRecord:
    """Flatten a Spotware ``ProtoOADeal`` into our ``DealRecord``.

    Closing deals carry a ``closePositionDetail`` sub-message with the entry
    price, swap and balance-after — we surface those so the sync engine can
    reconstruct P&L without re-querying.
    """
    cpd = getattr(d, "closePositionDetail", None)
    has_close = cpd is not None and d.HasField("closePositionDetail") if hasattr(d, "HasField") else cpd is not None
    side = "BUY" if int(getattr(d, "tradeSide", 1)) == 1 else "SELL"
    money_digits = _money_digits(d, 2)
    # closePositionDetail carries its own moneyDigits for grossProfit/swap/balance;
    # fall back to the deal's when absent.
    close_money_digits = _money_digits(cpd, money_digits) if has_close else money_digits
    return DealRecord(
        deal_id=str(d.dealId),
        position_id=str(d.positionId),
        order_id=str(d.orderId),
        symbol_id=int(d.symbolId),
        trade_side=side,
        volume=int(d.volume),
        filled_volume=int(getattr(d, "filledVolume", d.volume) or 0),
        execution_price=float(getattr(d, "executionPrice", 0.0) or 0.0),
        commission=float(getattr(d, "commission", 0.0) or 0.0),
        gross_profit=float(getattr(cpd, "grossProfit", 0.0)) if has_close else 0.0,
        swap=float(getattr(cpd, "swap", 0.0)) if has_close else 0.0,
        balance_after=float(getattr(cpd, "balance", 0.0)) if has_close else 0.0,
        created_timestamp_ms=int(getattr(d, "createTimestamp", 0) or 0),
        close_position_entry_price=float(getattr(cpd, "entryPrice", 0.0)) if has_close else None,
        close_position_lots=int(getattr(cpd, "closedVolume", 0)) if has_close else None,
        money_digits=money_digits,
        close_money_digits=close_money_digits,
    )
