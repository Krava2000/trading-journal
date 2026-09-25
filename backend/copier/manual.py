"""Admin-initiated order management on ONE node's own terminal (the admin
Positions panel). Runs inside that node's process via process_commands — the
only process bound to the terminal — so a manual order never races a copy
order on the same terminal.

Owner decisions (2026-09-25): a root is view-only (investor password; the
copier never trades a source); a manual price/SL/TP edit is overwritten the
next time the master changes that order (no sticky flag); a copy closed or
deleted by hand is 'dismissed' — never flagged missed, never re-copied."""
import json
import time

from ..models import CopierPositionMap
from .dblog import log_event
from .executor import (
    _close_deal, _filled_volume, _is_filled, _snap_down, _snap_price, send_with_retry,
)

ACTIONS = ("pending_modify", "pending_delete", "position_modify", "position_close")
_NO_CHANGES = 10025                # mt5.TRADE_RETCODE_NO_CHANGES
_STOP_LIMIT_TYPES = (6, 7)         # buy/sell stop limit carry a second (limit) price
# MT5's local trade cache can lag order_send's DONE reply, so the post-action
# re-read retries briefly before concluding the ticket is still live (~1.5 s).
DISMISS_READS = 6
DISMISS_POLL_S = 0.25


def _live_rows(db, node, ticket: int) -> list:
    """This node's open/orphan map rows for one of ITS tickets — either kind:
    on hedging a filled pending keeps its ticket as the position ticket."""
    return (db.query(CopierPositionMap)
              .filter(CopierPositionMap.node_id == node.id,
                      CopierPositionMap.node_ticket == ticket,
                      CopierPositionMap.state.in_(("open", "orphan")))
              .all())


def _parent_ticket(db, node, ticket) -> int | None:
    if not isinstance(ticket, int) or ticket <= 0:
        return None                # never match node_ticket IS NULL (missed rows)
    row = (db.query(CopierPositionMap.parent_ticket)
             .filter(CopierPositionMap.node_id == node.id,
                     CopierPositionMap.node_ticket == ticket)
             .first())
    return row[0] if row else None


def _audit(db, node, args: dict, *, symbol=None, request=None, retcode=None,
           error=None) -> None:
    """One copier_log row per manual action, executed or refused, carrying the
    issuing admin (`by`) — manual trading on real accounts must be traceable."""
    action, ticket = args.get("action"), args.get("ticket")
    payload = dict(request) if request else {"ticket": ticket}
    payload["by"] = args.get("by")
    log_event(db, f"manual_{action}" if action in ACTIONS else "manual_invalid",
              parent_ticket=_parent_ticket(db, node, ticket), node_id=node.id,
              symbol=symbol, action=action,
              request=json.dumps(payload, default=str), retcode=retcode, error=error)


def _refuse(db, node, args, error: str, *, symbol=None, request=None,
            retcode=None) -> dict:
    _audit(db, node, args, symbol=symbol, request=request, retcode=retcode, error=error)
    out = {"error": error}
    if retcode is not None:
        out["retcode"] = retcode
    return out


def _broker_refused(db, node, args, symbol, request, result) -> dict:
    if result is None:
        return _refuse(db, node, args, "order_send returned None (terminal error) — nothing done",
                       symbol=symbol, request=request)
    comment = getattr(result, "comment", "") or "no comment"
    return _refuse(db, node, args, f"broker refused: {comment}", symbol=symbol,
                   request=request, retcode=result.retcode)


def _sent(request: dict) -> dict:
    return {k: request[k] for k in ("price", "stoplimit", "sl", "tp", "volume")
            if k in request}


def _dismiss_if_gone(mt5, db, node, args, symbol) -> int:
    """Owner decision: a copy removed by hand becomes 'dismissed' — but only
    once the node AUTHORITATIVELY holds nothing under the ticket. A partially
    filled pending leaves a live position on the same ticket, and a None read
    is an IPC error, never 'gone': both keep the rows tracked. The terminal
    may still list the ticket for a moment after DONE, so re-read for up to
    DISMISS_READS polls. Returns the number of rows dismissed."""
    ticket = args["ticket"]
    rows = _live_rows(db, node, ticket)
    if not rows:
        return 0
    for attempt in range(DISMISS_READS):
        if attempt:
            time.sleep(DISMISS_POLL_S)
        positions = mt5.positions_get(ticket=ticket)
        orders = mt5.orders_get(ticket=ticket)
        if positions is None or orders is None:
            log_event(db, "manual_dismiss_unverified", parent_ticket=rows[0].parent_ticket,
                      node_id=node.id, symbol=symbol, action=args["action"],
                      error="terminal read failed after the action; the copy stays "
                            "tracked (it may show in Missed)")
            return 0
        if not positions and not orders:
            for row in rows:
                row.state = "dismissed"
            db.commit()
            return len(rows)
    return 0                       # still live under this ticket: keep tracking


def _modify_result(mt5, db, node, args, symbol, request) -> dict:
    """Shared tail of both modify actions: DONE or NO_CHANGES is a success."""
    result = send_with_retry(mt5, request)
    retcode = getattr(result, "retcode", None)
    if result is None or retcode not in (mt5.TRADE_RETCODE_DONE, _NO_CHANGES):
        return _broker_refused(db, node, args, symbol, request, result)
    _audit(db, node, args, symbol=symbol, request=request, retcode=retcode)
    out = {"ok": True, "retcode": retcode, "sent": _sent(request)}
    if retcode == _NO_CHANGES:
        out["note"] = "no changes"
    return out


def _pending_modify(mt5, db, node, args, order, info) -> dict:
    # The UI sends only the fields the admin changed: an absent one keeps its
    # LIVE value, so a concurrent master change to it is never reverted.
    price = order.price_open if args.get("price") is None else args["price"]
    if price <= 0:
        return _refuse(db, node, args, "price must be positive", symbol=order.symbol)
    sl = order.sl if args.get("sl") is None else args["sl"]
    tp = order.tp if args.get("tp") is None else args["tp"]
    request = {
        "action": mt5.TRADE_ACTION_MODIFY,
        "order": order.ticket,
        "price": _snap_price(price, info),
        "sl": _snap_price(sl, info),
        "tp": _snap_price(tp, info),
        # Keep the order's own lifetime: a manual edit must not turn a
        # DAY/SPECIFIED order into GTC.
        "type_time": order.type_time,
        "expiration": order.time_expiration,
    }
    if order.type in _STOP_LIMIT_TYPES:
        request["stoplimit"] = _snap_price(args.get("stoplimit") or order.price_stoplimit,
                                           info)
    return _modify_result(mt5, db, node, args, order.symbol, request)


def _pending_delete(mt5, db, node, args, order, info) -> dict:
    request = {"action": mt5.TRADE_ACTION_REMOVE, "order": order.ticket}
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        return _broker_refused(db, node, args, order.symbol, request, result)
    dismissed = _dismiss_if_gone(mt5, db, node, args, order.symbol)
    _audit(db, node, args, symbol=order.symbol, request=request, retcode=result.retcode)
    return {"ok": True, "retcode": result.retcode, "dismissed": dismissed}


def _position_modify(mt5, db, node, args, pos, info) -> dict:
    sl = pos.sl if args.get("sl") is None else args["sl"]
    tp = pos.tp if args.get("tp") is None else args["tp"]
    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "position": pos.ticket,
        "symbol": pos.symbol,
        "sl": _snap_price(sl, info),
        "tp": _snap_price(tp, info),
    }
    return _modify_result(mt5, db, node, args, pos.symbol, request)


def _position_close(mt5, db, node, args, pos, info) -> dict:
    wanted = args.get("volume")
    full = wanted is None or wanted >= pos.volume - 1e-9
    volume = pos.volume if full else _snap_down(wanted, info.volume_step)
    if not full and volume < info.volume_min:
        return _refuse(db, node, args,
                       f"volume {wanted} is below the minimum lot {info.volume_min} "
                       f"(step {info.volume_step}) — nothing done", symbol=pos.symbol)
    tick = mt5.symbol_info_tick(pos.symbol)
    if not tick:
        return _refuse(db, node, args, "no quote — nothing done", symbol=pos.symbol)
    request = _close_deal(mt5, node, pos, pos.ticket, volume, tick,
                          magic=pos.magic, comment="cp:manual")
    result = send_with_retry(mt5, request)
    if not _is_filled(mt5, result):
        return _broker_refused(db, node, args, pos.symbol, request, result)
    filled = _filled_volume(result, volume)          # a 10010 partial fills less
    remaining = round(pos.volume - filled, 8)
    dismissed = 0
    if remaining <= 0:
        dismissed = _dismiss_if_gone(mt5, db, node, args, pos.symbol)
    else:
        for row in _live_rows(db, node, pos.ticket):
            if row.kind == "position":
                row.node_volume = remaining       # residual exposure stays tracked
        db.commit()
    _audit(db, node, args, symbol=pos.symbol, request=request, retcode=result.retcode)
    return {"ok": True, "retcode": result.retcode, "closed": filled,
            "remaining": max(remaining, 0.0), "dismissed": dismissed}


_HANDLERS = {
    "pending_modify": _pending_modify,
    "pending_delete": _pending_delete,
    "position_modify": _position_modify,
    "position_close": _position_close,
}


def order_action(mt5, db, node, args: dict) -> dict:
    """Execute one manual action (args from the router: action, ticket, the
    action's own fields, `by` = admin id). Returns {"ok": True, ...} or
    {"error": ...}; every path writes one audit row."""
    action, ticket = args.get("action"), args.get("ticket")
    if node.parent_id is None:
        return _refuse(db, node, args,
                       "master account is view-only — change its orders in your own terminal")
    if action not in ACTIONS or not isinstance(ticket, int) or ticket <= 0:
        return _refuse(db, node, args, "invalid order action")
    ti = mt5.terminal_info()
    if not ti or not ti.connected:
        return _refuse(db, node, args, "terminal not connected — nothing done")
    ai = mt5.account_info()
    if not ai or ai.login != node.login:
        # Same guard as snapshot_from_mt5: never act on a terminal a human
        # re-logged into another account.
        return _refuse(db, node, args, "terminal is not on this account — nothing done")
    what = "order" if action.startswith("pending_") else "position"
    found = (mt5.orders_get(ticket=ticket) if what == "order"
             else mt5.positions_get(ticket=ticket))
    if found is None:
        return _refuse(db, node, args, f"terminal error reading the {what} — nothing done")
    # orders_get also returns in-flight MARKET orders (type 0/1) — not pendings.
    target = next((x for x in found if x.ticket == ticket
                   and (what == "position" or 2 <= x.type <= 7)), None)
    if target is None:
        gone = "filled or removed" if what == "order" else "already closed"
        return _refuse(db, node, args, f"{what} no longer exists ({gone})")
    info = mt5.symbol_info(target.symbol)
    if not info:
        return _refuse(db, node, args, "no symbol info — nothing done", symbol=target.symbol)
    return _HANDLERS[action](mt5, db, node, args, target, info)
