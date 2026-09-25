"""Node executor: applies master events to one node terminal.

One executor process per node (own portable terminal). This module keeps
`handle_event` free of process/loop concerns so tests can drive it with a
MagicMock mt5 and an in-memory DB. Pendings + the process loop land in the
same file (Task 8)."""
import json
import logging
import math
import time
from datetime import datetime, timezone

from ..models import CopierControl, CopierNode, CopierPositionMap
from .dblog import log_event, notify_admin
from .events import Event, snapshot_from_mt5
from .symbols import resolve_symbol_flag
from .volume import compute_slave_volume

logger = logging.getLogger(__name__)

# Transient retcodes worth a plain retry (requote / price-off / timeout / no-conn).
_RETRYABLE = {10004, 10021, 10012, 10031}
_INVALID_FILL = 10030
_DONE_PARTIAL = 10010

FILL_GRACE_S = 3.0        # observe-only window for near-simultaneous fills
FILL_GRACE_POLL_S = 0.5
_HEDGING_MARGIN_MODE = 2   # mt5.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING

# An admin command that TRADES (manual order action, closing orphans at
# market, copying missed trades at market) older than this when its node
# process reaches it is never executed: a click made while the daemon or the
# terminal was down must not fire when it comes back. The UI polls a bit longer.
TRADE_COMMAND_TTL_S = 15.0
_EXPIRING_CMDS = frozenset({"order_action", "close_orphans", "copy_missed"})


def send_with_retry(mt5, request: dict, attempts: int = 3):
    """order_send with bounded retries. 10030 switches IOC->FOK once (house
    pattern); transient codes retry with a short pause; anything else returns
    immediately. Never retries into a stale market beyond `attempts`."""
    result = None
    for i in range(attempts):
        result = mt5.order_send(request)
        if result is None:
            return None
        if result.retcode == mt5.TRADE_RETCODE_DONE:
            return result
        if result.retcode == _INVALID_FILL and request.get("type_filling") == mt5.ORDER_FILLING_IOC:
            request = {**request, "type_filling": mt5.ORDER_FILLING_FOK}
            continue
        if result.retcode in _RETRYABLE and i < attempts - 1:
            time.sleep(0.3)
            continue
        return result
    return result


def _is_filled(mt5, result) -> bool:
    """A market DEAL is filled on full OR partial completion (10010)."""
    return result is not None and result.retcode in (mt5.TRADE_RETCODE_DONE, _DONE_PARTIAL)


def _round_price(value: float, digits: int) -> float:
    return round(value or 0.0, digits)


MAX_NORM_OFFSET_FRAC = 0.02   # |offset| beyond 2% of price = mapping/quote problem


def _snap_price(value: float, info) -> float:
    """Tick-size snap for normalized prices: offset-shifted values can land
    off-grid on instruments ticking at 0.1/0.25, where digit-rounding alone
    keeps them invalid."""
    if not value:
        return 0.0
    tick = getattr(info, "trade_tick_size", 0) or 0
    if tick > 0:
        value = round(value / tick) * tick
    return round(value, info.digits)


def _px(value: float, info, normalize: bool) -> float:
    """Digit-round (legacy verbatim path) or tick-snap (normalized path)."""
    return _snap_price(value, info) if normalize else _round_price(value, info.digits)


def _quote_offset(mt5, db, node, ev: Event, symbol: str) -> float | None:
    """node_mid - master_mid for a normalize-flagged pending event; the master
    quote rides in ev.data (attached by the parent's watcher at emit time).
    None = cannot normalize — the CALLER MUST SKIP the copy: a verbatim price
    on a flagged symbol is exactly the misplacement this feature removes.
    Logging/notify already done here."""
    m_bid = ev.data.get("master_bid") or 0.0
    m_ask = ev.data.get("master_ask") or 0.0
    tick = mt5.symbol_info_tick(symbol)
    n_bid = getattr(tick, "bid", 0.0) or 0.0
    n_ask = getattr(tick, "ask", 0.0) or 0.0
    if m_bid <= 0 or m_ask <= 0 or n_bid <= 0 or n_ask <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error="normalize: master/node quote unavailable; not copying")
        notify_admin("normalize_no_quotes",
                     f"node={node.name} {symbol} master={ev.ticket}")
        return None
    master_mid = (m_bid + m_ask) / 2
    offset = (n_bid + n_ask) / 2 - master_mid
    if abs(offset) > MAX_NORM_OFFSET_FRAC * master_mid:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error=f"normalize: offset {offset:.2f} exceeds "
                        f"{MAX_NORM_OFFSET_FRAC:.0%} of price; check symbol mapping")
        notify_admin("normalize_offset_too_large",
                     f"node={node.name} {symbol} offset={offset:.2f} master={ev.ticket}")
        return None
    return offset


def _entry_shift(db, node, ev: Event, symbol: str, entry_offset: float) -> float | None:
    """Signed per-edge manual entry shift for a pending event. Mirror
    semantics: stored X>0 = "easier fill" -> +X on buy types (even enum),
    -X on sell types (odd). None = misconfiguration (magnitude out of scale,
    or side unknowable) — the CALLER MUST SKIP the copy, a verbatim price on
    an offset edge is exactly the miss this feature exists to remove.
    Logging/notify already done here. Zero offset short-circuits to 0.0."""
    if not entry_offset:
        return 0.0
    master_price = ev.data.get("price") or 0.0
    if master_price <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error="entry offset configured but master price missing; not copying")
        notify_admin("entry_offset_no_price",
                     f"node={node.name} {symbol} master={ev.ticket}")
        return None
    if abs(entry_offset) > MAX_NORM_OFFSET_FRAC * master_price:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error=f"entry offset {entry_offset} exceeds "
                        f"{MAX_NORM_OFFSET_FRAC:.0%} of price; check symbol map")
        notify_admin("entry_offset_too_large",
                     f"node={node.name} {symbol} offset={entry_offset} master={ev.ticket}")
        return None
    otype = ev.data.get("type")
    if otype is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error="entry offset configured but order side unknown; not copying")
        notify_admin("entry_offset_no_side",
                     f"node={node.name} {symbol} master={ev.ticket}")
        return None
    return entry_offset if otype % 2 == 0 else -entry_offset


def _snap_down(volume: float, step: float) -> float:
    if step <= 0:
        return 0.0
    return round(math.floor(volume / step + 1e-9) * step, 8)


def _map_row(db, node_id: int, parent_ticket: int, kind: str):
    return (db.query(CopierPositionMap)
              .filter_by(node_id=node_id, parent_ticket=parent_ticket,
                         kind=kind, state="open")
              .first())


def _fail(db, node, ev, action, result, request):
    retcode = getattr(result, "retcode", None)
    comment = getattr(result, "comment", "order_send returned None")
    log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
              symbol=ev.symbol, action=action, request=json.dumps(request, default=str),
              retcode=retcode, error=comment)
    notify_admin("copy_failed", f"node={node.name} {action} {ev.symbol} "
                                f"parent_ticket={ev.ticket} retcode={retcode}")


def _handle_open(mt5, db, node: CopierNode, ev: Event) -> None:
    started = time.monotonic()
    # Idempotency: any existing row for this (node, parent ticket) means the
    # open was already handled — a redelivered event must not fire a second
    # real order. EXCEPT state='missed': that row records "not copied yet";
    # the copy proceeds and on success the missed row itself is updated in
    # place (uq_copier_posmap forbids a second position row).
    existing = (db.query(CopierPositionMap)
                  .filter_by(node_id=node.id, parent_ticket=ev.ticket,
                             kind="position")
                  .first())
    if existing is not None and existing.state != "missed":
        log_event(db, "duplicate_open_skipped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="open")
        return
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    if resolved is None:
        log_event(db, "symbol_unmapped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="open")
        return
    symbol, normalize, _ = resolved
    mt5.symbol_select(symbol, True)
    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    if not info or not tick:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="open", error="no symbol info/tick")
        return
    master_contract = ev.data.get("master_contract")
    if not master_contract or master_contract <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="open", error="master contract size unknown; not sizing order")
        return
    vol, clamped = compute_slave_volume(
        ev.data["volume"], node.risk_pct, master_contract,
        info.trade_contract_size, info.volume_min, info.volume_max, info.volume_step)
    if vol <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="open", error="computed volume is 0")
        return
    is_buy = ev.data["type"] == 0
    entry_side = tick.ask if is_buy else tick.bid
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    if normalize and (sl or tp):
        # Distance translation off the price_open anchor: exact on risk and
        # needs no master tick (position_opened carries price_open).
        anchor = ev.data.get("price_open") or 0.0
        if anchor > 0:
            if sl:
                sl = entry_side + (sl - anchor)
            if tp:
                tp = entry_side + (tp - anchor)
        else:
            log_event(db, "normalize_no_anchor", parent_ticket=ev.ticket,
                      node_id=node.id, symbol=symbol, action="open",
                      error="master price_open missing; SL/TP copied verbatim")
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": vol,
        "type": mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL,
        "price": entry_side,
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
        "deviation": node.deviation_points,
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = send_with_retry(mt5, request)
    if not _is_filled(mt5, result):
        _fail(db, node, ev, "open", result, request)
        return
    # Trust result.volume only on a 10010 partial; a full DONE fills exactly the
    # requested `vol` (and result.volume may be absent), so record vol there.
    filled_vol = (getattr(result, "volume", None) if result.retcode == _DONE_PARTIAL else vol) or vol
    try:
        if existing is not None:                 # the 'missed' row — fill it in
            existing.node_ticket = result.order
            existing.node_volume = filled_vol
            existing.parent_volume = ev.data["volume"]
            existing.symbol = ev.symbol
            existing.state = "open"
        else:
            db.add(CopierPositionMap(parent_ticket=ev.ticket, node_id=node.id,
                                     node_ticket=result.order, kind="position",
                                     state="open", symbol=ev.symbol,
                                     parent_volume=ev.data["volume"],
                                     node_volume=filled_vol))
        db.commit()
    except Exception as exc:
        # The order IS live on the node broker; losing the mapping strands
        # real exposure. Make the failure unmistakable and carry the node
        # ticket in the error text for manual reconciliation (the order's
        # magic number also holds the master ticket).
        db.rollback()
        log_event(db, "copy_open_untracked", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=symbol, action="open",
                  error=f"order filled (node ticket {result.order}) but mapping "
                        f"write failed: {exc}")
        notify_admin("copy_open_untracked",
                     f"node={node.name} {symbol} master={ev.ticket} "
                     f"node_ticket={result.order}")
        return
    log_event(db, "copy_open", parent_ticket=ev.ticket, node_id=node.id,
              symbol=symbol, action="open", request=json.dumps(request, default=str),
              retcode=result.retcode, clamped=clamped,
              latency_ms=int((time.monotonic() - started) * 1000))


def _resting_fallback(mt5, db, node: CopierNode, ev: Event, notify: bool):
    """A master POSITION event arrived but this node is still tracked as
    kind='pending' (its copy hadn't filled when the master did — a designed
    state since the forced market entry was removed). If the node ticket has
    since become a live position, re-key and return the row so the caller
    proceeds; otherwise skip the event. IPC None never guesses."""
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return None
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action=ev.kind,
                  error="positions_get returned None resolving resting pending; event skipped")
        return None
    if not positions:
        log_event(db, "skipped_resting_pending", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action=ev.kind)
        if notify:
            notify_admin("skipped_resting_pending",
                         f"node={node.name} {ev.kind} master={ev.ticket}")
        return None
    _rekey_filled_pending(db, node, ev, row)
    return row if row.kind == "position" else None


def _close_resting_pending(mt5, db, node: CopierNode, ev: Event) -> None:
    """Master position closed while this node is still tracked as
    kind='pending'. A resting limit must not survive its master's trade (it
    would later fill into a position with no master counterpart): still an
    order -> REMOVE it; filled in the gap -> re-key and close like any
    position; IPC None -> leave untouched (never guess)."""
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    orders = mt5.orders_get(ticket=row.node_ticket)
    if orders is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="close",
                  error="orders_get returned None resolving resting pending; mapping left open")
        notify_admin("close_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if orders:
        request = {"action": mt5.TRADE_ACTION_REMOVE, "order": row.node_ticket}
        result = send_with_retry(mt5, request)
        if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
            row.state = "closed"
            db.commit()
            log_event(db, "pending_removed_master_closed", parent_ticket=ev.ticket,
                      node_id=node.id, symbol=ev.symbol, action="close")
            return
        # REMOVE may have failed BECAUSE the pending just filled — re-check
        # (a confirmed DONE above is mutually exclusive with a fill).
        positions = mt5.positions_get(ticket=row.node_ticket)
        if positions:
            _rekey_filled_pending(db, node, ev, row)
            if row.kind == "position":
                _close_volume(mt5, db, node, ev, row, None)
            return
        _fail(db, node, ev, "close_resting_pending", result, request)
        return
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="close",
                  error="positions_get returned None resolving resting pending; mapping left open")
        notify_admin("close_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if positions:
        _rekey_filled_pending(db, node, ev, row)
        if row.kind == "position":
            _close_volume(mt5, db, node, ev, row, None)
        return
    row.state = "closed"
    db.commit()
    log_event(db, "already_closed", parent_ticket=ev.ticket, node_id=node.id,
              symbol=ev.symbol, action="close")


def _handle_modify(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "position")
    if row is None:
        row = _resting_fallback(mt5, db, node, ev, notify=False)
        if row is None:
            return  # missed/orphaned master position or still-resting pending
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    symbol, normalize, _ = resolved if resolved is not None else (ev.symbol, False, 0.0)
    info = mt5.symbol_info(symbol)
    if not info:
        # Guessing digits=5 would silently mis-round SL/TP on JPY/metals/
        # indices — skip the modify and surface it (mirrors _handle_open).
        _fail(db, node, ev, "modify", None, {"error": "no symbol info"})
        return
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    if normalize and (sl or tp):
        anchor = ev.data.get("price_open") or 0.0
        positions = mt5.positions_get(ticket=row.node_ticket)
        if not anchor or positions is None or not positions:
            # Without both anchors a translated stop cannot be computed, and a
            # verbatim one would sit on the wrong quote basis — skip, surface.
            _fail(db, node, ev, "modify", None,
                  {"error": "normalize: master price_open or node position unavailable"})
            return
        node_open = positions[0].price_open
        if sl:
            sl = node_open + (sl - anchor)
        if tp:
            tp = node_open + (tp - anchor)
    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "position": row.node_ticket,
        "symbol": symbol,
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
    }
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, node, ev, "modify", result, request)
        return
    log_event(db, "copy_modify", parent_ticket=ev.ticket, node_id=node.id,
              symbol=symbol, action="modify", retcode=result.retcode)


def _close_deal(mt5, node: CopierNode, pos, ticket: int, volume: float, tick,
                magic: int, comment: str) -> dict:
    """Market DEAL closing `volume` of position `ticket` (opposite side at the
    current bid/ask). Shared by the copy close path and manual closes."""
    closing_buy = pos.type == 0
    return {
        "action": mt5.TRADE_ACTION_DEAL,
        "position": ticket,
        "symbol": pos.symbol,
        "volume": volume,
        "type": mt5.ORDER_TYPE_SELL if closing_buy else mt5.ORDER_TYPE_BUY,
        "price": tick.bid if closing_buy else tick.ask,
        "deviation": node.deviation_points,
        "magic": magic,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }


def _filled_volume(result, requested: float) -> float:
    """Volume a successful close actually filled. A full DONE fills exactly
    what was requested (result.volume may be absent), so result.volume is only
    trusted on a 10010 partial — otherwise residual live exposure would be
    accounted as closed."""
    if result.retcode == _DONE_PARTIAL:
        return getattr(result, "volume", None) or 0.0
    return requested


def _close_volume(mt5, db, node: CopierNode, ev: Event, row, volume: float | None) -> None:
    """Close `volume` (None = everything) of the mapped node position."""
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        # Terminal/IPC error — NOT "position gone". Marking the row closed
        # here would strand a live position invisibly (the state filter hides
        # it from every later event and from orphan reconciliation).
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="close",
                  error="positions_get returned None (terminal error); mapping left open")
        notify_admin("close_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if not positions:
        row.state = "closed"
        db.commit()
        log_event(db, "already_closed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="close")
        return
    pos = positions[0]
    tick = mt5.symbol_info_tick(pos.symbol)
    if not tick:
        _fail(db, node, ev, "close", None, {"error": "no tick"})
        return
    requested = volume if volume is not None else pos.volume
    request = _close_deal(mt5, node, pos, row.node_ticket, requested, tick,
                          magic=ev.ticket, comment=f"cp:{ev.ticket}")
    result = send_with_retry(mt5, request)
    if not _is_filled(mt5, result):
        _fail(db, node, ev, "close", result, request)
        return
    filled = _filled_volume(result, requested)      # account on the ACTUAL fill
    remaining = round(pos.volume - filled, 8)
    if remaining <= 0:
        row.state = "closed"
    else:
        row.node_volume = remaining   # residual exposure stays tracked & open
        if result.retcode == _DONE_PARTIAL:
            log_event(db, "partial_close_incomplete", parent_ticket=ev.ticket, node_id=node.id,
                      symbol=pos.symbol, action="close", retcode=result.retcode,
                      error=f"requested {requested}, filled {filled}, {remaining} still open")
            notify_admin("partial_close_incomplete",
                         f"node={node.name} master={ev.ticket} remaining={remaining}")
    db.commit()
    log_event(db, "copy_close", parent_ticket=ev.ticket, node_id=node.id,
              symbol=pos.symbol, action="close", retcode=result.retcode)


def _handle_partial_close(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "position")
    if row is None:
        # notify=True: exposure-relevant — a still-resting node pending may
        # later fill FULL size while the master already holds only a part.
        row = _resting_fallback(mt5, db, node, ev, notify=True)
        if row is None:
            return
    prev, curr = ev.data["prev_volume"], ev.data["volume"]
    if prev <= 0 or curr >= prev:
        return
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="partial_close",
                  error="positions_get returned None (terminal error); mapping left open")
        notify_admin("close_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if not positions:
        row.state = "closed"
        db.commit()
        log_event(db, "already_closed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="partial_close")
        return
    info = mt5.symbol_info(positions[0].symbol)
    step = info.volume_step if info else 0.01
    close_vol = _snap_down(positions[0].volume * (prev - curr) / prev, step)
    if close_vol <= 0:
        log_event(db, "partial_too_small", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="partial_close")
        return
    _close_volume(mt5, db, node, ev, row, close_vol)


def _handle_close(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "position")
    if row is not None:
        _close_volume(mt5, db, node, ev, row, None)
        return
    _close_resting_pending(mt5, db, node, ev)


def _handle_pending_placed(mt5, db, node: CopierNode, ev: Event) -> None:
    # Idempotency: any existing pending row for this (node, parent ticket)
    # means the place was already handled — a redelivered event must not fire
    # a second real pending order.
    existing = (db.query(CopierPositionMap)
                  .filter_by(node_id=node.id, parent_ticket=ev.ticket,
                             kind="pending")
                  .first())
    if existing is not None:
        log_event(db, "duplicate_pending_skipped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_place")
        return
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    if resolved is None:
        log_event(db, "symbol_unmapped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_place")
        return
    symbol, normalize, entry_offset = resolved
    mt5.symbol_select(symbol, True)
    info = mt5.symbol_info(symbol)
    if not info:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="pending_place", error="no symbol info")
        return
    master_contract = ev.data.get("master_contract")
    if not master_contract or master_contract <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="pending_place", error="master contract size unknown; not sizing order")
        return
    vol, clamped = compute_slave_volume(
        ev.data["volume"], node.risk_pct, master_contract,
        info.trade_contract_size, info.volume_min, info.volume_max, info.volume_step)
    if vol <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="pending_place", error="computed volume is 0")
        return
    price = ev.data["price"]
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    stoplimit = ev.data.get("stoplimit") or 0.0
    offset = 0.0
    if normalize:
        off = _quote_offset(mt5, db, node, ev, symbol)
        if off is None:
            return
        offset = off
        price += offset
        if sl:
            sl += offset
        if tp:
            tp += offset
        if stoplimit:
            stoplimit += offset
    shift = _entry_shift(db, node, ev, symbol, entry_offset)
    if shift is None:
        return
    price += shift
    if stoplimit:
        stoplimit += shift
    # Shifted values can land off-grid on 0.1/0.25-tick instruments — snap
    # them like normalized ones; untouched SL/TP keep the legacy rounding.
    snap = normalize or shift != 0.0
    request = {
        "action": mt5.TRADE_ACTION_PENDING,
        "symbol": symbol,
        "volume": vol,
        "type": ev.data["type"],                     # same MT5 order-type enum
        "price": _px(price, info, snap),
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    if stoplimit:
        request["stoplimit"] = _px(stoplimit, info, snap)
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, node, ev, "pending_place", result, request)
        return
    try:
        db.add(CopierPositionMap(parent_ticket=ev.ticket, node_id=node.id,
                                 node_ticket=result.order, kind="pending",
                                 state="open", symbol=ev.symbol,
                                 parent_volume=ev.data["volume"], node_volume=vol))
        db.commit()
    except Exception as exc:
        # The pending IS live on the node broker; losing the mapping strands
        # it (the state filter hides it from delete/fill-sync and orphan
        # reconciliation). Carry the node ticket in the error text for manual
        # reconciliation (the order's magic number also holds the master ticket).
        db.rollback()
        log_event(db, "copy_pending_untracked", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=symbol, action="pending_place",
                  error=f"pending placed (node ticket {result.order}) but mapping "
                        f"write failed: {exc}")
        notify_admin("copy_pending_untracked",
                     f"node={node.name} {symbol} master={ev.ticket} "
                     f"node_ticket={result.order}")
        return
    logged = dict(request)
    if normalize:
        logged["normalize_offset"] = round(offset, 5)
    if shift:
        # Applied SIGNED shift — deliberately NOT the column name entry_offset:
        # the stored X is unsigned-semantic (0.2 shifts a sell by -0.2).
        logged["entry_shift"] = round(shift, 5)
    log_event(db, "copy_pending", parent_ticket=ev.ticket, node_id=node.id,
              symbol=symbol, action="pending_place", retcode=result.retcode,
              request=json.dumps(logged, default=str), clamped=clamped)


def _handle_pending_modified(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    symbol, normalize, entry_offset = resolved if resolved is not None else (ev.symbol, False, 0.0)
    info = mt5.symbol_info(symbol)
    if not info:
        # Guessing digits=5 would silently mis-round price/SL/TP on JPY/
        # metals/indices — skip the modify and surface it (mirrors _handle_open).
        _fail(db, node, ev, "pending_modify", None, {"error": "no symbol info"})
        return
    price = ev.data["price"]
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    stoplimit = ev.data.get("stoplimit") or 0.0
    offset = 0.0
    if normalize:
        # Fresh offset on every master touch — doubles as re-normalization
        # when the cross-broker basis drifted since placement.
        off = _quote_offset(mt5, db, node, ev, symbol)
        if off is None:
            return
        offset = off
        price += offset
        if sl:
            sl += offset
        if tp:
            tp += offset
        if stoplimit:
            stoplimit += offset
    shift = _entry_shift(db, node, ev, symbol, entry_offset)
    if shift is None:
        return
    price += shift
    if stoplimit:
        stoplimit += shift
    # Shifted values can land off-grid on 0.1/0.25-tick instruments — snap
    # them like normalized ones; untouched SL/TP keep the legacy rounding.
    snap = normalize or shift != 0.0
    request = {
        "action": mt5.TRADE_ACTION_MODIFY,
        "order": row.node_ticket,
        "price": _px(price, info, snap),
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if stoplimit:
        request["stoplimit"] = _px(stoplimit, info, snap)
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, node, ev, "pending_modify", result, request)
        return
    logged = dict(request)
    if normalize:
        logged["normalize_offset"] = round(offset, 5)
    if shift:
        # Applied SIGNED shift — deliberately NOT the column name entry_offset:
        # the stored X is unsigned-semantic (0.2 shifts a sell by -0.2).
        logged["entry_shift"] = round(shift, 5)
    log_event(db, "copy_pending_modify", parent_ticket=ev.ticket,
              node_id=node.id, symbol=symbol, action="pending_modify",
              retcode=result.retcode, request=json.dumps(logged, default=str))


def _remove_pending(mt5, db, node, ev, row) -> bool:
    """REMOVE the node pending. True on success or already-gone."""
    orders = mt5.orders_get(ticket=row.node_ticket)
    if orders is None:
        # Terminal/IPC error — do NOT assume the pending is gone.
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="pending_delete",
                  error="orders_get returned None (terminal error); mapping left open")
        notify_admin("pending_check_failed", f"node={node.name} master={ev.ticket}")
        return False
    if not orders:
        row.state = "closed"
        db.commit()
        log_event(db, "already_closed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="pending_delete")
        return True
    request = {"action": mt5.TRADE_ACTION_REMOVE, "order": row.node_ticket}
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, node, ev, "pending_delete", result, request)
        return False
    return True


def _handle_pending_deleted(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="pending_delete",
                  error="positions_get returned None (terminal error); mapping left open")
        notify_admin("pending_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if positions:
        # Reverse race: this node's copy filled BEFORE the master cancelled —
        # a live position with no master counterpart. Surface it as an orphan
        # (admin panel / close_orphans button); never silently close the row.
        _rekey_filled_pending(db, node, ev, row)
        if row.kind == "position":
            row.state = "orphan"
            db.commit()
        # Partial fill leaves a residual live order on the SAME ticket next to
        # the position — remove it: the master's pending is gone, nothing may
        # keep filling on top of the orphaned position.
        orders = mt5.orders_get(ticket=row.node_ticket)
        if orders is None:
            log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                      symbol=ev.symbol, action="pending_delete",
                      error="orders_get returned None checking for residual partial-fill order")
        elif orders:
            request = {"action": mt5.TRADE_ACTION_REMOVE, "order": row.node_ticket}
            result = send_with_retry(mt5, request)
            if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                _fail(db, node, ev, "pending_delete_residual", result, request)
        log_event(db, "pending_fill_reversed", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_delete",
                  error="master cancelled its pending but the node copy already "
                        "filled; node position marked orphan")
        notify_admin("pending_fill_reversed", f"node={node.name} master={ev.ticket}")
        return
    if _remove_pending(mt5, db, node, ev, row) and row.state != "closed":
        row.state = "closed"
        db.commit()
        log_event(db, "copy_pending_delete", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_delete")


def _rekey_filled_pending(db, node: CopierNode, ev: Event, row) -> None:
    """Re-key a naturally-filled pending map row to kind="position".

    Belt-and-suspenders for the partial-fill mis-diff (C1): if some earlier
    path already created a kind="position" row for this (node, parent
    ticket), blindly flipping kind would violate uq_copier_posmap and crash
    the handler mid-flight. Close the pending row and surface the conflict
    instead — the existing position row keeps tracking the live exposure."""
    existing = (db.query(CopierPositionMap)
                  .filter_by(node_id=node.id, parent_ticket=row.parent_ticket,
                             kind="position")
                  .first())
    if existing is not None:
        row.state = "closed"
        db.commit()
        log_event(db, "pending_rekey_conflict", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="fill_sync",
                  error=f"kind='position' map row already exists (id={existing.id}, "
                        f"node_ticket={existing.node_ticket}); pending row closed "
                        f"instead of re-keyed")
        notify_admin("pending_rekey_conflict",
                     f"node={node.name} master={ev.ticket} "
                     f"pending_node_ticket={row.node_ticket}")
        return
    row.kind = "position"
    db.commit()
    log_event(db, "pending_fill_synced", parent_ticket=ev.ticket,
              node_id=node.id, symbol=ev.symbol, action="fill_sync")


def _handle_pending_filled(mt5, db, node: CopierNode, ev: Event) -> None:
    """Master pending filled. If this node's own pending filled too (hedging:
    position ticket == order ticket), re-key the map row. Otherwise the node's
    pending KEEPS RESTING at its own level — the old remove-and-enter-at-market
    fill-sync was removed by explicit design (the copier must never chase a
    fill with a market order). The short grace poll only absorbs
    near-simultaneous fills so lagging alerts aren't false alarms; NO code
    path here sends an order. A still-resting row is resolved later by
    _resting_fallback / _close_resting_pending / _handle_pending_deleted."""
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    deadline = time.monotonic() + FILL_GRACE_S
    while True:
        positions = mt5.positions_get(ticket=row.node_ticket)
        if positions:
            _rekey_filled_pending(db, node, ev, row)
            return
        if time.monotonic() >= deadline:
            break
        time.sleep(FILL_GRACE_POLL_S)
    if positions is None:
        # IPC error on the deciding read — state unknown; leave the row for
        # the fallbacks (never guess).
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="fill_lag",
                  error="positions_get returned None; node fill state unverified")
        notify_admin("fill_lag_unverified", f"node={node.name} master={ev.ticket}")
        return
    orders = mt5.orders_get(ticket=row.node_ticket)
    if orders is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="fill_lag",
                  error="orders_get returned None; node fill state unverified")
        notify_admin("fill_lag_unverified", f"node={node.name} master={ev.ticket}")
        return
    if orders:
        # Designed state: master holds a position, this node's limit rests on.
        log_event(db, "pending_fill_lagging", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="fill_lag",
                  error="master filled; node pending left resting (forced entry removed)")
        notify_admin("pending_fill_lagging", f"node={node.name} master={ev.ticket}")
        return
    # Order gone and no position seen yet: one more position read decides
    # filled-in-the-race vs cancelled/expired.
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions:
        _rekey_filled_pending(db, node, ev, row)
        return
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="fill_lag",
                  error="positions_get None deciding cancelled-vs-filled; row left open")
        notify_admin("fill_lag_unverified", f"node={node.name} master={ev.ticket}")
        return
    row.state = "closed"
    db.commit()
    log_event(db, "pending_fill_divergence", parent_ticket=ev.ticket,
              node_id=node.id, symbol=ev.symbol, action="fill_lag",
              error="master filled but node pending was cancelled/expired; node has no position")
    notify_admin("pending_fill_divergence", f"node={node.name} master={ev.ticket}")


def handle_event(mt5, db, node: CopierNode, ev: Event) -> None:
    handlers = {
        "position_opened": _handle_open,
        "position_modified": _handle_modify,
        "position_partial_close": _handle_partial_close,
        "position_closed": _handle_close,
        "pending_placed": _handle_pending_placed,
        "pending_modified": _handle_pending_modified,
        "pending_deleted": _handle_pending_deleted,
        "pending_filled": _handle_pending_filled,
    }
    handler = handlers.get(ev.kind)
    if handler is None:
        logger.debug("no handler for %s (yet)", ev.kind)
        return
    try:
        handler(mt5, db, node, ev)
    except Exception as exc:
        db.rollback()
        logger.exception("handle_event %s failed", ev.kind)
        log_event(db, "executor_crash", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action=ev.kind, error=str(exc))


def close_orphans(mt5, db, node: CopierNode) -> dict:
    """Close every 'orphan' mapping of this node at market (admin button)."""
    closed = failed = 0
    rows = (db.query(CopierPositionMap)
              .filter_by(node_id=node.id, state="orphan", kind="position")
              .all())
    for row in rows:
        ev = Event("position_closed", row.parent_ticket, row.symbol or "", {})
        before = row.state
        _close_volume(mt5, db, node, ev, row, None)
        db.refresh(row)
        if row.state == "closed":
            closed += 1
        else:
            failed += 1
            row.state = before
            db.commit()
    # Orphan pendings: cancel them. Removing a pending prevents future untracked
    # exposure (it is not closing a live position), so no auto_close gate needed.
    for row in (db.query(CopierPositionMap)
                  .filter_by(node_id=node.id, state="orphan", kind="pending").all()):
        ev = Event("pending_deleted", row.parent_ticket, row.symbol or "", {})
        if _remove_pending(mt5, db, node, ev, row):
            if row.state != "closed":
                row.state = "closed"
                db.commit()
            closed += 1
        else:
            failed += 1
    return {"closed": closed, "failed": failed}


def copy_missed(mt5, db, node: CopierNode, child_queues: dict,
                child_id: int | None = None) -> dict:
    """Admin command, runs on the PARENT process (it owns the live master data
    and the queues to its children): for every 'missed' row of this node's
    enabled children (optionally one child), synthesize a position_opened
    event from FRESH terminal data and put it on that child's queue — the
    child then copies through the normal open path (sizing, symbol map,
    normalize, retries) and flips the missed row to open. Master tickets that
    are gone flip the row to closed (cleanup).

    Guards:
    - global arm + node.enabled — matches "copying needs BOTH armed and
      enabled": a disarmed child would silently discard the events, while a
      DISABLED parent's children would actually apply them even though the
      tree shows the subtree idle;
    - snapshot login guard — never copy from a terminal a human re-logged
      into another account;
    - a child pending row still open/orphan for the same ticket skips the
      copy: its resting order could fill at the broker on top of the market
      copy (double exposure) — resolve it (close_orphans) first."""
    ctrl = db.get(CopierControl, 1)
    if not (ctrl and ctrl.armed):
        return {"error": "copier is disarmed — arm it first"}
    if not node.enabled:
        return {"error": "this node is disabled — enable it first"}
    snap = snapshot_from_mt5(mt5, node.login)
    if snap is None:
        return {"error": "terminal not readable (disconnected or wrong login)"}
    children = db.query(CopierNode).filter_by(parent_id=node.id).all()
    if child_id is not None:
        children = [c for c in children if c.id == child_id]
    enqueued = cleaned = skipped = 0
    for child in children:
        rows = (db.query(CopierPositionMap)
                  .filter_by(node_id=child.id, kind="position", state="missed")
                  .all())
        queue = child_queues.get(child.id)
        for row in rows:
            pos = snap.positions.get(row.parent_ticket)
            if pos is None:                       # master side gone — stale row
                row.state = "closed"
                cleaned += 1
                continue
            if not child.enabled or queue is None:
                skipped += 1
                continue
            pending = (db.query(CopierPositionMap)
                         .filter(CopierPositionMap.node_id == child.id,
                                 CopierPositionMap.parent_ticket == row.parent_ticket,
                                 CopierPositionMap.kind == "pending",
                                 CopierPositionMap.state.in_(("open", "orphan")))
                         .first())
            if pending is not None:
                skipped += 1
                log_event(db, "copy_missed_skipped", parent_ticket=row.parent_ticket,
                          node_id=child.id, symbol=row.symbol, action="copy_missed",
                          error="child still has a live/orphan pending for this ticket — "
                                "resolve it (close orphans) before copying at market")
                continue
            si = mt5.symbol_info(pos.symbol)
            contract = getattr(si, "trade_contract_size", None)
            data = {"type": pos.type, "volume": pos.volume, "sl": pos.sl,
                    "tp": pos.tp, "price_open": pos.price_open,
                    "master_contract": contract if (contract and contract > 0) else None}
            log_event(db, "copy_missed_emit", parent_ticket=row.parent_ticket,
                      node_id=child.id, symbol=pos.symbol, action="copy_missed",
                      request=json.dumps(data))
            queue.put(Event("position_opened", row.parent_ticket, pos.symbol, data))
            enqueued += 1
    db.commit()
    return {"enqueued": enqueued, "cleaned": cleaned, "skipped": skipped}


def reconcile_node_positions(mt5, db, node: CopierNode) -> dict:
    """NODE-side reconcile: mark closed any of this node's open/orphan position
    map rows whose node position no longer exists (closed manually on the node,
    or SL/TP fired while the daemon was down). The watcher's reconcile only sees
    the MASTER side and marks rows 'orphan'; only this node's own executor can
    confirm the node position is actually gone — so a phantom orphan (row says
    orphan but the node position was already closed) would otherwise linger.

    IPC-safe: positions_get() None → leave the row untouched (never guess
    'gone', mirroring _close_volume). A row whose node position is STILL live is
    left as-is — a genuine orphan (master gone, node still holding) is closed
    with a real order via close_orphans, never silently dropped here."""
    closed = unverified = 0
    rows = (db.query(CopierPositionMap)
              .filter(CopierPositionMap.node_id == node.id,
                      CopierPositionMap.kind == "position",
                      CopierPositionMap.state.in_(("open", "orphan")))
              .all())
    for row in rows:
        positions = mt5.positions_get(ticket=row.node_ticket)
        if positions is None:                       # IPC/terminal error — don't guess
            unverified += 1
            continue
        if not positions:                           # () — authoritative "gone"
            row.state = "closed"
            closed += 1
            log_event(db, "reconcile_closed", parent_ticket=row.parent_ticket,
                      node_id=node.id, symbol=row.symbol, action="reconcile")
    db.commit()
    return {"closed": closed, "unverified": unverified}


def _command_age_s(created_at) -> float:
    """Seconds since the command row was written (DB now() at insert). The
    daemon and the DB share one host — the supervisor's staleness watchdog
    relies on the same clock. Unknown timestamp = too old."""
    if created_at is None:
        return float("inf")
    if created_at.tzinfo is None:                # SQLite returns naive UTC
        created_at = created_at.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created_at).total_seconds()


def process_commands(mt5, db, node: CopierNode, child_queues: dict | None = None) -> int:
    """Run this node's pending admin commands; returns how many were handled
    (the node loop beats right after a non-zero pass so the admin panel shows
    the effect at once). A trading command older than TRADE_COMMAND_TTL_S is
    expired, never executed."""
    import json as _json
    from ..models import CopierCommand
    handled = 0
    cmds = (db.query(CopierCommand)
              .filter_by(status="pending")
              .order_by(CopierCommand.id)
              .all())
    for cmd in cmds:
        try:
            args = _json.loads(cmd.args or "{}")
        except Exception:
            args = None
        if not isinstance(args, dict):
            # One malformed row (bad JSON, or valid JSON that is not an
            # object) must not take down — or wedge — the command loop.
            cmd.status, cmd.result = "error", _json.dumps({"error": "invalid args json"})
            db.commit()
            continue
        if args.get("node_id") != node.id:
            continue
        handled += 1
        if cmd.cmd in _EXPIRING_CMDS and _command_age_s(cmd.created_at) > TRADE_COMMAND_TTL_S:
            error = (f"expired: not picked up within {TRADE_COMMAND_TTL_S:.0f}s "
                     f"— nothing was done")
            cmd.status, cmd.result = "error", _json.dumps({"error": error})
            db.commit()
            log_event(db, "manual_expired" if cmd.cmd == "order_action" else "command_expired",
                      node_id=node.id, action=args.get("action") or cmd.cmd,
                      request=_json.dumps(args), error=error)
            continue
        cmd.status = "running"
        db.commit()
        try:
            if cmd.cmd == "close_orphans":
                result = close_orphans(mt5, db, node)
            elif cmd.cmd == "copy_missed":
                result = copy_missed(mt5, db, node, child_queues or {},
                                     args.get("child_id"))
            elif cmd.cmd == "order_action":
                from .manual import order_action   # lazy: manual imports this module
                result = order_action(mt5, db, node, args)
            elif cmd.cmd == "test_connection":
                ai = mt5.account_info()
                result = {"connected": bool(ai), "login": getattr(ai, "login", None),
                          "equity": getattr(ai, "equity", None),
                          "margin_mode": getattr(ai, "margin_mode", None)}
            elif cmd.cmd == "resync_node":
                stale = unverified = 0
                for row in db.query(CopierPositionMap).filter_by(
                        node_id=node.id, state="open", kind="position").all():
                    positions = mt5.positions_get(ticket=row.node_ticket)
                    if positions is None:
                        # Terminal/IPC error — NOT "position gone". Closing
                        # here would let one admin resync click during a
                        # -10005 wedge mass-close EVERY open mapping and
                        # strand live untracked exposure (mirrors the
                        # None-guard in _close_volume).
                        unverified += 1
                        log_event(db, "copy_failed", parent_ticket=row.parent_ticket,
                                  node_id=node.id, symbol=row.symbol, action="resync",
                                  error="positions_get returned None during resync "
                                        "(terminal error); mapping left open")
                        notify_admin("resync_unverified",
                                     f"node={node.name} master={row.parent_ticket}")
                        continue
                    if not positions:               # () — authoritative "gone"
                        row.state = "closed"
                        stale += 1
                        log_event(db, "resync_stale_closed",
                                  parent_ticket=row.parent_ticket, node_id=node.id,
                                  symbol=row.symbol, action="resync")
                db.commit()
                result = {"stale_closed": stale, "unverified": unverified}
            else:
                raise ValueError(f"unknown cmd {cmd.cmd}")
            failed = cmd.cmd == "order_action" and "error" in result
            cmd.status, cmd.result = ("error" if failed else "done"), _json.dumps(result)
        except Exception as exc:
            cmd.status, cmd.result = "error", _json.dumps({"error": str(exc)})
            logger.exception("command %s failed", cmd.cmd)
        db.commit()
    return handled
