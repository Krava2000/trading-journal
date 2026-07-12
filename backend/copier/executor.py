"""Slave executor: applies master events to one slave terminal.

One executor process per slave (own portable terminal). This module keeps
`handle_event` free of process/loop concerns so tests can drive it with a
MagicMock mt5 and an in-memory DB. Pendings + the process loop land in the
same file (Task 8)."""
import json
import logging
import math
import time

from ..models import CopierPositionMap, CopierSlave
from .dblog import log_event, notify_admin
from .events import Event
from .symbols import resolve_symbol
from .volume import compute_slave_volume

logger = logging.getLogger(__name__)

# Transient retcodes worth a plain retry (requote / price-off / timeout / no-conn).
_RETRYABLE = {10004, 10021, 10012, 10031}
_INVALID_FILL = 10030
_DONE_PARTIAL = 10010

FILL_SYNC_TIMEOUT_S = 10.0
FILL_SYNC_POLL_S = 0.5
_HEDGING_MARGIN_MODE = 2   # mt5.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING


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


def _snap_down(volume: float, step: float) -> float:
    if step <= 0:
        return 0.0
    return round(math.floor(volume / step + 1e-9) * step, 8)


def _map_row(db, slave_id: int, master_ticket: int, kind: str):
    return (db.query(CopierPositionMap)
              .filter_by(slave_id=slave_id, master_ticket=master_ticket,
                         kind=kind, state="open")
              .first())


def _fail(db, slave, ev, action, result, request):
    retcode = getattr(result, "retcode", None)
    comment = getattr(result, "comment", "order_send returned None")
    log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
              symbol=ev.symbol, action=action, request=json.dumps(request, default=str),
              retcode=retcode, error=comment)
    notify_admin("copy_failed", f"slave={slave.name} {action} {ev.symbol} "
                                f"master_ticket={ev.ticket} retcode={retcode}")


def _handle_open(mt5, db, slave: CopierSlave, ev: Event) -> None:
    started = time.monotonic()
    # Idempotency: any existing row for this (slave, master ticket) means the
    # open was already handled (or deliberately recorded as missed) — a
    # redelivered event must not fire a second real order.
    existing = (db.query(CopierPositionMap)
                  .filter_by(slave_id=slave.id, master_ticket=ev.ticket,
                             kind="position")
                  .first())
    if existing is not None:
        log_event(db, "duplicate_open_skipped", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=ev.symbol, action="open")
        return
    symbol = resolve_symbol(db, mt5, slave.id, ev.symbol)
    if symbol is None:
        log_event(db, "symbol_unmapped", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=ev.symbol, action="open")
        return
    mt5.symbol_select(symbol, True)
    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    if not info or not tick:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=symbol, action="open", error="no symbol info/tick")
        return
    master_contract = ev.data.get("master_contract")
    if not master_contract or master_contract <= 0:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=symbol, action="open", error="master contract size unknown; not sizing order")
        return
    vol, clamped = compute_slave_volume(
        ev.data["volume"], slave.risk_pct, master_contract,
        info.trade_contract_size, info.volume_min, info.volume_max, info.volume_step)
    if vol <= 0:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=symbol, action="open", error="computed volume is 0")
        return
    is_buy = ev.data["type"] == 0
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": vol,
        "type": mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL,
        "price": tick.ask if is_buy else tick.bid,
        "sl": _round_price(ev.data.get("sl"), info.digits),
        "tp": _round_price(ev.data.get("tp"), info.digits),
        "deviation": slave.deviation_points,
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = send_with_retry(mt5, request)
    if not _is_filled(mt5, result):
        _fail(db, slave, ev, "open", result, request)
        return
    # Trust result.volume only on a 10010 partial; a full DONE fills exactly the
    # requested `vol` (and result.volume may be absent), so record vol there.
    filled_vol = (getattr(result, "volume", None) if result.retcode == _DONE_PARTIAL else vol) or vol
    try:
        db.add(CopierPositionMap(master_ticket=ev.ticket, slave_id=slave.id,
                                 slave_ticket=result.order, kind="position",
                                 state="open", symbol=ev.symbol,
                                 master_volume=ev.data["volume"],
                                 slave_volume=filled_vol))
        db.commit()
    except Exception as exc:
        # The order IS live on the slave broker; losing the mapping strands
        # real exposure. Make the failure unmistakable and carry the slave
        # ticket in the error text for manual reconciliation (the order's
        # magic number also holds the master ticket).
        db.rollback()
        log_event(db, "copy_open_untracked", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=symbol, action="open",
                  error=f"order filled (slave ticket {result.order}) but mapping "
                        f"write failed: {exc}")
        notify_admin("copy_open_untracked",
                     f"slave={slave.name} {symbol} master={ev.ticket} "
                     f"slave_ticket={result.order}")
        return
    log_event(db, "copy_open", master_ticket=ev.ticket, slave_id=slave.id,
              symbol=symbol, action="open", request=json.dumps(request, default=str),
              retcode=result.retcode, clamped=clamped,
              latency_ms=int((time.monotonic() - started) * 1000))


def _handle_modify(mt5, db, slave: CopierSlave, ev: Event) -> None:
    row = _map_row(db, slave.id, ev.ticket, "position")
    if row is None:
        return  # missed/orphaned master position — nothing to modify
    symbol = resolve_symbol(db, mt5, slave.id, ev.symbol) or ev.symbol
    info = mt5.symbol_info(symbol)
    if not info:
        # Guessing digits=5 would silently mis-round SL/TP on JPY/metals/
        # indices — skip the modify and surface it (mirrors _handle_open).
        _fail(db, slave, ev, "modify", None, {"error": "no symbol info"})
        return
    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "position": row.slave_ticket,
        "symbol": symbol,
        "sl": _round_price(ev.data.get("sl"), info.digits),
        "tp": _round_price(ev.data.get("tp"), info.digits),
    }
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, slave, ev, "modify", result, request)
        return
    log_event(db, "copy_modify", master_ticket=ev.ticket, slave_id=slave.id,
              symbol=symbol, action="modify", retcode=result.retcode)


def _close_volume(mt5, db, slave: CopierSlave, ev: Event, row, volume: float | None) -> None:
    """Close `volume` (None = everything) of the mapped slave position."""
    positions = mt5.positions_get(ticket=row.slave_ticket)
    if positions is None:
        # Terminal/IPC error — NOT "position gone". Marking the row closed
        # here would strand a live position invisibly (the state filter hides
        # it from every later event and from orphan reconciliation).
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action="close",
                  error="positions_get returned None (terminal error); mapping left open")
        notify_admin("close_check_failed", f"slave={slave.name} master={ev.ticket}")
        return
    if not positions:
        row.state = "closed"
        db.commit()
        log_event(db, "already_closed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action="close")
        return
    pos = positions[0]
    tick = mt5.symbol_info_tick(pos.symbol)
    if not tick:
        _fail(db, slave, ev, "close", None, {"error": "no tick"})
        return
    closing_buy = pos.type == 0
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "position": row.slave_ticket,
        "symbol": pos.symbol,
        "volume": volume if volume is not None else pos.volume,
        "type": mt5.ORDER_TYPE_SELL if closing_buy else mt5.ORDER_TYPE_BUY,
        "price": tick.bid if closing_buy else tick.ask,
        "deviation": slave.deviation_points,
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = send_with_retry(mt5, request)
    if not _is_filled(mt5, result):
        _fail(db, slave, ev, "close", result, request)
        return
    # Account on the ACTUAL filled volume. A full DONE closes exactly what was
    # requested (result.volume may be absent), so only trust result.volume on a
    # 10010 partial — otherwise residual live exposure would be marked closed.
    requested = volume if volume is not None else pos.volume
    filled = (getattr(result, "volume", None) or 0.0) if result.retcode == _DONE_PARTIAL else requested
    remaining = round(pos.volume - filled, 8)
    if remaining <= 0:
        row.state = "closed"
    else:
        row.slave_volume = remaining   # residual exposure stays tracked & open
        if result.retcode == _DONE_PARTIAL:
            log_event(db, "partial_close_incomplete", master_ticket=ev.ticket, slave_id=slave.id,
                      symbol=pos.symbol, action="close", retcode=result.retcode,
                      error=f"requested {requested}, filled {filled}, {remaining} still open")
            notify_admin("partial_close_incomplete",
                         f"slave={slave.name} master={ev.ticket} remaining={remaining}")
    db.commit()
    log_event(db, "copy_close", master_ticket=ev.ticket, slave_id=slave.id,
              symbol=pos.symbol, action="close", retcode=result.retcode)


def _handle_partial_close(mt5, db, slave: CopierSlave, ev: Event) -> None:
    row = _map_row(db, slave.id, ev.ticket, "position")
    if row is None:
        return
    prev, curr = ev.data["prev_volume"], ev.data["volume"]
    if prev <= 0 or curr >= prev:
        return
    positions = mt5.positions_get(ticket=row.slave_ticket)
    if positions is None:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action="partial_close",
                  error="positions_get returned None (terminal error); mapping left open")
        notify_admin("close_check_failed", f"slave={slave.name} master={ev.ticket}")
        return
    if not positions:
        row.state = "closed"
        db.commit()
        log_event(db, "already_closed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action="partial_close")
        return
    info = mt5.symbol_info(positions[0].symbol)
    step = info.volume_step if info else 0.01
    close_vol = _snap_down(positions[0].volume * (prev - curr) / prev, step)
    if close_vol <= 0:
        log_event(db, "partial_too_small", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=ev.symbol, action="partial_close")
        return
    _close_volume(mt5, db, slave, ev, row, close_vol)


def _handle_close(mt5, db, slave: CopierSlave, ev: Event) -> None:
    row = _map_row(db, slave.id, ev.ticket, "position")
    if row is None:
        return
    _close_volume(mt5, db, slave, ev, row, None)


def _handle_pending_placed(mt5, db, slave: CopierSlave, ev: Event) -> None:
    # Idempotency: any existing pending row for this (slave, master ticket)
    # means the place was already handled — a redelivered event must not fire
    # a second real pending order.
    existing = (db.query(CopierPositionMap)
                  .filter_by(slave_id=slave.id, master_ticket=ev.ticket,
                             kind="pending")
                  .first())
    if existing is not None:
        log_event(db, "duplicate_pending_skipped", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=ev.symbol, action="pending_place")
        return
    symbol = resolve_symbol(db, mt5, slave.id, ev.symbol)
    if symbol is None:
        log_event(db, "symbol_unmapped", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=ev.symbol, action="pending_place")
        return
    mt5.symbol_select(symbol, True)
    info = mt5.symbol_info(symbol)
    if not info:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=symbol, action="pending_place", error="no symbol info")
        return
    master_contract = ev.data.get("master_contract")
    if not master_contract or master_contract <= 0:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=symbol, action="pending_place", error="master contract size unknown; not sizing order")
        return
    vol, clamped = compute_slave_volume(
        ev.data["volume"], slave.risk_pct, master_contract,
        info.trade_contract_size, info.volume_min, info.volume_max, info.volume_step)
    if vol <= 0:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=symbol, action="pending_place", error="computed volume is 0")
        return
    request = {
        "action": mt5.TRADE_ACTION_PENDING,
        "symbol": symbol,
        "volume": vol,
        "type": ev.data["type"],                     # same MT5 order-type enum
        "price": _round_price(ev.data["price"], info.digits),
        "sl": _round_price(ev.data.get("sl"), info.digits),
        "tp": _round_price(ev.data.get("tp"), info.digits),
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    if ev.data.get("stoplimit"):
        request["stoplimit"] = _round_price(ev.data["stoplimit"], info.digits)
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, slave, ev, "pending_place", result, request)
        return
    try:
        db.add(CopierPositionMap(master_ticket=ev.ticket, slave_id=slave.id,
                                 slave_ticket=result.order, kind="pending",
                                 state="open", symbol=ev.symbol,
                                 master_volume=ev.data["volume"], slave_volume=vol))
        db.commit()
    except Exception as exc:
        # The pending IS live on the slave broker; losing the mapping strands
        # it (the state filter hides it from delete/fill-sync and orphan
        # reconciliation). Carry the slave ticket in the error text for manual
        # reconciliation (the order's magic number also holds the master ticket).
        db.rollback()
        log_event(db, "copy_pending_untracked", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=symbol, action="pending_place",
                  error=f"pending placed (slave ticket {result.order}) but mapping "
                        f"write failed: {exc}")
        notify_admin("copy_pending_untracked",
                     f"slave={slave.name} {symbol} master={ev.ticket} "
                     f"slave_ticket={result.order}")
        return
    log_event(db, "copy_pending", master_ticket=ev.ticket, slave_id=slave.id,
              symbol=symbol, action="pending_place", retcode=result.retcode,
              clamped=clamped)


def _handle_pending_modified(mt5, db, slave: CopierSlave, ev: Event) -> None:
    row = _map_row(db, slave.id, ev.ticket, "pending")
    if row is None:
        return
    symbol = resolve_symbol(db, mt5, slave.id, ev.symbol) or ev.symbol
    info = mt5.symbol_info(symbol)
    if not info:
        # Guessing digits=5 would silently mis-round price/SL/TP on JPY/
        # metals/indices — skip the modify and surface it (mirrors _handle_open).
        _fail(db, slave, ev, "pending_modify", None, {"error": "no symbol info"})
        return
    request = {
        "action": mt5.TRADE_ACTION_MODIFY,
        "order": row.slave_ticket,
        "price": _round_price(ev.data["price"], info.digits),
        "sl": _round_price(ev.data.get("sl"), info.digits),
        "tp": _round_price(ev.data.get("tp"), info.digits),
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if ev.data.get("stoplimit"):
        request["stoplimit"] = _round_price(ev.data["stoplimit"], info.digits)
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, slave, ev, "pending_modify", result, request)
        return
    log_event(db, "copy_pending_modify", master_ticket=ev.ticket,
              slave_id=slave.id, symbol=symbol, action="pending_modify",
              retcode=result.retcode)


def _remove_pending(mt5, db, slave, ev, row) -> bool:
    """REMOVE the slave pending. True on success or already-gone."""
    orders = mt5.orders_get(ticket=row.slave_ticket)
    if orders is None:
        # Terminal/IPC error — do NOT assume the pending is gone.
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action="pending_delete",
                  error="orders_get returned None (terminal error); mapping left open")
        notify_admin("pending_check_failed", f"slave={slave.name} master={ev.ticket}")
        return False
    if not orders:
        row.state = "closed"
        db.commit()
        log_event(db, "already_closed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action="pending_delete")
        return True
    request = {"action": mt5.TRADE_ACTION_REMOVE, "order": row.slave_ticket}
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, slave, ev, "pending_delete", result, request)
        return False
    return True


def _handle_pending_deleted(mt5, db, slave: CopierSlave, ev: Event) -> None:
    row = _map_row(db, slave.id, ev.ticket, "pending")
    if row is None:
        return
    if _remove_pending(mt5, db, slave, ev, row) and row.state != "closed":
        row.state = "closed"
        db.commit()
        log_event(db, "copy_pending_delete", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=ev.symbol, action="pending_delete")


def _rekey_filled_pending(db, slave: CopierSlave, ev: Event, row) -> None:
    """Re-key a naturally-filled pending map row to kind="position".

    Belt-and-suspenders for the partial-fill mis-diff (C1): if some earlier
    path already created a kind="position" row for this (slave, master
    ticket), blindly flipping kind would violate uq_copier_posmap and crash
    the handler mid-flight. Close the pending row and surface the conflict
    instead — the existing position row keeps tracking the live exposure."""
    existing = (db.query(CopierPositionMap)
                  .filter_by(slave_id=slave.id, master_ticket=row.master_ticket,
                             kind="position")
                  .first())
    if existing is not None:
        row.state = "closed"
        db.commit()
        log_event(db, "pending_rekey_conflict", master_ticket=ev.ticket,
                  slave_id=slave.id, symbol=ev.symbol, action="fill_sync",
                  error=f"kind='position' map row already exists (id={existing.id}, "
                        f"slave_ticket={existing.slave_ticket}); pending row closed "
                        f"instead of re-keyed")
        notify_admin("pending_rekey_conflict",
                     f"slave={slave.name} master={ev.ticket} "
                     f"pending_slave_ticket={row.slave_ticket}")
        return
    row.kind = "position"
    db.commit()
    log_event(db, "pending_fill_synced", master_ticket=ev.ticket,
              slave_id=slave.id, symbol=ev.symbol, action="fill_sync")


def _handle_pending_filled(mt5, db, slave: CopierSlave, ev: Event) -> None:
    """Master pending filled. Wait for the slave's own fill (same ticket in
    positions), else force: remove pending + enter at market (fill-sync)."""
    row = _map_row(db, slave.id, ev.ticket, "pending")
    if row is None:
        return
    deadline = time.monotonic() + FILL_SYNC_TIMEOUT_S
    while True:
        positions = mt5.positions_get(ticket=row.slave_ticket)
        if positions:
            _rekey_filled_pending(db, slave, ev, row)
            return
        if time.monotonic() >= deadline:
            if positions is None:
                # Terminal/IPC error on the deciding check — forcing a market
                # entry now could DOUBLE exposure if the pending actually
                # filled behind the error. Abort; admin sees it in the log.
                log_event(db, "copy_failed", master_ticket=ev.ticket,
                          slave_id=slave.id, symbol=ev.symbol, action="fill_sync",
                          error="positions_get returned None at fill-sync deadline; "
                                "not forcing market entry")
                notify_admin("fill_sync_unverified",
                             f"slave={slave.name} master={ev.ticket}")
                return
            break
        time.sleep(FILL_SYNC_POLL_S)
    # Timed out. Blindly remove-then-market-enter would DOUBLE exposure if the
    # pending fills in the gap between check and remove, so re-check
    # authoritatively — only a CONFIRMED removal (mutually exclusive with a
    # fill) or a CONFIRMED no-position lets the market entry proceed.
    orders = mt5.orders_get(ticket=row.slave_ticket)
    if orders is None:
        log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action="fill_sync",
                  error="orders_get returned None at fill-sync deadline; not forcing entry")
        notify_admin("fill_sync_unverified", f"slave={slave.name} master={ev.ticket}")
        return
    if not orders:
        # Pending already gone — filled in the race, or cancelled/expired?
        positions = mt5.positions_get(ticket=row.slave_ticket)
        if positions is None:
            log_event(db, "copy_failed", master_ticket=ev.ticket, slave_id=slave.id,
                      symbol=ev.symbol, action="fill_sync",
                      error="positions_get None deciding natural fill; not forcing entry")
            notify_admin("fill_sync_unverified", f"slave={slave.name} master={ev.ticket}")
            return
        if positions:                      # natural fill won the race — re-key, no market
            _rekey_filled_pending(db, slave, ev, row)
            return
        # gone with no position → cancelled/expired; master DID fill, so a
        # market entry is the intended copy. Fall through.
    else:
        # Pending still live — remove it. A confirmed DONE proves it did not
        # fill, so the market entry below cannot double up.
        request = {"action": mt5.TRADE_ACTION_REMOVE, "order": row.slave_ticket}
        result = send_with_retry(mt5, request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            # The REMOVE may have failed BECAUSE the pending just filled
            # (e.g. 10036 invalid order status). Failing here would strand a
            # live slave position under kind="pending", deaf to every later
            # master event. Re-check before declaring failure.
            positions = mt5.positions_get(ticket=row.slave_ticket)
            if positions:                   # filled in the race — re-key, no market
                _rekey_filled_pending(db, slave, ev, row)
                return
            # None (IPC error — can't verify) or () (confirmed still-live /
            # absent-without-position): genuine failure. Never force a market
            # entry on an unverified state.
            _fail(db, slave, ev, "fill_sync_remove", result, request)
            return
    row.state = "closed"
    db.commit()
    log_event(db, "pending_fill_forced", master_ticket=ev.ticket,
              slave_id=slave.id, symbol=ev.symbol, action="fill_sync")
    _handle_open(mt5, db, slave, Event("position_opened", ev.ticket, ev.symbol, ev.data))


def handle_event(mt5, db, slave: CopierSlave, ev: Event) -> None:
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
        handler(mt5, db, slave, ev)
    except Exception as exc:
        db.rollback()
        logger.exception("handle_event %s failed", ev.kind)
        log_event(db, "executor_crash", master_ticket=ev.ticket, slave_id=slave.id,
                  symbol=ev.symbol, action=ev.kind, error=str(exc))


def close_orphans(mt5, db, slave: CopierSlave) -> dict:
    """Close every 'orphan' mapping of this slave at market (admin button)."""
    closed = failed = 0
    rows = (db.query(CopierPositionMap)
              .filter_by(slave_id=slave.id, state="orphan", kind="position")
              .all())
    for row in rows:
        ev = Event("position_closed", row.master_ticket, row.symbol or "", {})
        before = row.state
        _close_volume(mt5, db, slave, ev, row, None)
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
                  .filter_by(slave_id=slave.id, state="orphan", kind="pending").all()):
        ev = Event("pending_deleted", row.master_ticket, row.symbol or "", {})
        if _remove_pending(mt5, db, slave, ev, row):
            if row.state != "closed":
                row.state = "closed"
                db.commit()
            closed += 1
        else:
            failed += 1
    return {"closed": closed, "failed": failed}


def reconcile_slave_positions(mt5, db, slave: CopierSlave) -> dict:
    """SLAVE-side reconcile: mark closed any of this slave's open/orphan position
    map rows whose slave position no longer exists (closed manually on the slave,
    or SL/TP fired while the daemon was down). The watcher's reconcile only sees
    the MASTER side and marks rows 'orphan'; only this slave's own executor can
    confirm the slave position is actually gone — so a phantom orphan (row says
    orphan but the slave position was already closed) would otherwise linger.

    IPC-safe: positions_get() None → leave the row untouched (never guess
    'gone', mirroring _close_volume). A row whose slave position is STILL live is
    left as-is — a genuine orphan (master gone, slave still holding) is closed
    with a real order via close_orphans, never silently dropped here."""
    closed = unverified = 0
    rows = (db.query(CopierPositionMap)
              .filter(CopierPositionMap.slave_id == slave.id,
                      CopierPositionMap.kind == "position",
                      CopierPositionMap.state.in_(("open", "orphan")))
              .all())
    for row in rows:
        positions = mt5.positions_get(ticket=row.slave_ticket)
        if positions is None:                       # IPC/terminal error — don't guess
            unverified += 1
            continue
        if not positions:                           # () — authoritative "gone"
            row.state = "closed"
            closed += 1
            log_event(db, "reconcile_closed", master_ticket=row.master_ticket,
                      slave_id=slave.id, symbol=row.symbol, action="reconcile")
    db.commit()
    return {"closed": closed, "unverified": unverified}


def process_commands(mt5, db, slave: CopierSlave) -> None:
    import json as _json
    from ..models import CopierCommand
    cmds = (db.query(CopierCommand)
              .filter_by(status="pending")
              .order_by(CopierCommand.id)
              .all())
    for cmd in cmds:
        try:
            args = _json.loads(cmd.args or "{}")
        except Exception:
            # One malformed row must not take down the executor loop.
            cmd.status, cmd.result = "error", _json.dumps({"error": "invalid args json"})
            db.commit()
            continue
        if args.get("slave_id") != slave.id:
            continue
        cmd.status = "running"
        db.commit()
        try:
            if cmd.cmd == "close_orphans":
                result = close_orphans(mt5, db, slave)
            elif cmd.cmd == "test_connection":
                ai = mt5.account_info()
                result = {"connected": bool(ai), "login": getattr(ai, "login", None),
                          "equity": getattr(ai, "equity", None),
                          "margin_mode": getattr(ai, "margin_mode", None)}
            elif cmd.cmd == "resync_slave":
                stale = unverified = 0
                for row in db.query(CopierPositionMap).filter_by(
                        slave_id=slave.id, state="open", kind="position").all():
                    positions = mt5.positions_get(ticket=row.slave_ticket)
                    if positions is None:
                        # Terminal/IPC error — NOT "position gone". Closing
                        # here would let one admin resync click during a
                        # -10005 wedge mass-close EVERY open mapping and
                        # strand live untracked exposure (mirrors the
                        # None-guard in _close_volume).
                        unverified += 1
                        log_event(db, "copy_failed", master_ticket=row.master_ticket,
                                  slave_id=slave.id, symbol=row.symbol, action="resync",
                                  error="positions_get returned None during resync "
                                        "(terminal error); mapping left open")
                        notify_admin("resync_unverified",
                                     f"slave={slave.name} master={row.master_ticket}")
                        continue
                    if not positions:               # () — authoritative "gone"
                        row.state = "closed"
                        stale += 1
                        log_event(db, "resync_stale_closed",
                                  master_ticket=row.master_ticket, slave_id=slave.id,
                                  symbol=row.symbol, action="resync")
                db.commit()
                result = {"stale_closed": stale, "unverified": unverified}
            else:
                raise ValueError(f"unknown cmd {cmd.cmd}")
            cmd.status, cmd.result = "done", _json.dumps(result)
        except Exception as exc:
            cmd.status, cmd.result = "error", _json.dumps({"error": str(exc)})
            logger.exception("command %s failed", cmd.cmd)
        db.commit()


def run_executor(slave_id: int, queue, stop_event) -> None:
    """Process entrypoint (spawned by the supervisor). One slave, one terminal."""
    import json as _json
    import queue as queue_mod
    import MetaTrader5 as mt5
    from ..database import SessionLocal
    from .dblog import beat
    from .terminal import ensure_ready

    db = SessionLocal()
    component = f"slave_{slave_id}"
    try:
        slave = db.get(CopierSlave, slave_id)
        if not slave:
            return
        if not ensure_ready(mt5, slave.terminal_path, slave.login,
                            slave.password, slave.server, slave.name):
            beat(db, component, state="error", detail=_json.dumps({"error": "terminal not ready"}))
            return
        ai = mt5.account_info()
        hedging = bool(ai) and getattr(ai, "margin_mode", None) == _HEDGING_MARGIN_MODE
        slave.margin_mode = "hedging" if hedging else "netting"
        db.commit()
        if not hedging:
            beat(db, component, state="error",
                 detail=_json.dumps({"error": "netting_not_supported"}))
            logger.error("[%s] netting account — copying disabled (spec: hedging only)", slave.name)
            last_beat = time.monotonic()
            while not stop_event.is_set():      # drain & discard, never trade
                try:
                    queue.get(timeout=1.0)
                except queue_mod.Empty:
                    pass
                # Keep the heartbeat fresh (~3s): without it the supervisor's
                # 30s staleness watchdog would terminate+relaunch this child
                # (and its terminal) in an endless churn loop.
                now = time.monotonic()
                if now - last_beat >= 3.0:
                    beat(db, component, state="error",
                         detail=_json.dumps({"error": "netting_not_supported"}))
                    last_beat = now
            return

        # SLAVE-side reconcile at startup: clear phantom open/orphan rows whose
        # slave position was actually closed while the daemon was down (the
        # watcher's master-side reconcile can't see the slave book).
        try:
            reconcile_slave_positions(mt5, db, slave)
        except Exception:
            db.rollback()
            logger.exception("[%s] startup reconcile failed", slave.name)

        last_house = 0.0
        last_reconcile = time.monotonic()
        while not stop_event.is_set():
            now = time.monotonic()
            if now - last_reconcile >= 30.0:     # periodic slave-side reconcile
                try:
                    reconcile_slave_positions(mt5, db, slave)
                except Exception:
                    db.rollback()
                last_reconcile = now
            if now - last_house >= 3.0:
                db.expire_all()                  # pick up enabled/risk_pct edits
                slave = db.get(CopierSlave, slave_id)
                process_commands(mt5, db, slave)
                ti = mt5.terminal_info()
                connected = bool(ti and ti.connected)
                beat(db, component,
                     state="error" if not connected else ("ok" if slave.enabled else "stopped"),
                     detail=_json.dumps({"connected": connected,
                                         "equity": getattr(mt5.account_info(), "equity", None),
                                         "enabled": slave.enabled}))
                last_house = now
            try:
                ev = queue.get(timeout=0.3)
            except queue_mod.Empty:
                continue
            if not slave.enabled:
                continue                          # dropped: no backfill on re-enable
            handle_event(mt5, db, slave, ev)
    finally:
        db.close()
        try:
            mt5.shutdown()
        except Exception:
            pass
