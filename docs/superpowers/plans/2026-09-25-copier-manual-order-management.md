# Copier manual order management — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** From the admin copier Positions panel, modify/delete pending orders and modify SL/TP / fully or partially close positions on any non-root account.

**Architecture:** The router validates and enqueues an `order_action` `CopierCommand`; the target node's own daemon process (the only process bound to that terminal) executes it via a new `backend/copier/manual.py`, on a 1 s command tick, with a 15 s TTL. A copy closed/deleted by hand is marked `dismissed` so the Missed scan ignores it. The UI moves the Positions panel into its own file and adds inline editors.

**Tech Stack:** FastAPI + SQLAlchemy + Pydantic v2, MetaTrader5 python package (daemon only), pytest with MagicMock mt5 + SQLite; Next.js 16 client components, TanStack Query, jest + ts-jest.

**Spec:** `docs/superpowers/specs/2026-09-25-copier-manual-order-management-design.md`

## Global Constraints

- `backend/routers/copier.py` must never import MetaTrader5 — the daemon does all MT5 work.
- No schema change and no Alembic migration (`cmd` and `state` are plain strings; `dismissed` is a new value).
- Root node = view-only: refused by the router (400) AND by the daemon (defence in depth). Netting nodes refused by the router (400).
- `ORDER_ACTION_TTL_S = 15.0` (daemon); `COMMAND_POLL_S = 1.0` (node loop); UI polls 20 × 1 s.
- Python: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe`. Run backend tests from `backend/` (`python -m pytest tests/<file> -q -p no:cacheprovider`). Focused files only; never two pytest processes at once (they share the SQLite file `test_trading.db`).
- House rule: NO commits while executing this plan — one commit at the end, only when the owner asks.
- Admin copier UI copy is English (the page has no i18n).

---

### Task 1: `dismissed` copies are exempt from Missed

**Files:**
- Modify: `backend/copier/reconcile.py:10-52` (`scan_missed`)
- Modify: `backend/models.py:752-755` (`CopierPositionMap` docstring)
- Test: `backend/tests/test_copier_reconcile.py` (append), `backend/tests/test_copier_executor.py` (append)

**Interfaces:**
- Produces: map-row state `"dismissed"` — inert everywhere, exempts `(child, parent_ticket)` in `scan_missed`.

- [ ] **Step 1: Write the failing tests** — append to `backend/tests/test_copier_reconcile.py`:

```python
# ── dismissed = removed by hand from the admin Positions panel ───────────────

def test_scan_missed_skips_dismissed_position(db_session):
    """Owner decision 2026-09-25: a copy the admin closed by hand is
    intentional — never flagged missed again while the master still holds."""
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 800, state="dismissed", node_ticket=9001)
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    scan_missed(db_session, snap, all_child_ids=[2], enabled_child_ids=[2])
    (row,) = db_session.query(CopierPositionMap).filter_by(node_id=2, parent_ticket=800).all()
    assert row.state == "dismissed"


def test_scan_missed_skips_ticket_whose_pending_copy_was_dismissed(db_session):
    """A child pending deleted by hand stays dropped even after the master's
    pending fills into a position: no missed row is created for it."""
    _node(db_session, 1, None); _node(db_session, 2, 1)
    _row(db_session, 2, 800, kind="pending", state="dismissed", node_ticket=9001)
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    scan_missed(db_session, snap, all_child_ids=[2], enabled_child_ids=[2])
    assert db_session.query(CopierPositionMap).filter_by(
        node_id=2, parent_ticket=800, kind="position").first() is None
```

Append to `backend/tests/test_copier_executor.py` (characterization — passes already; guards the "never re-copied" half of the decision):

```python
def test_open_skips_dismissed_copy(db_session, node):
    """A copy the admin removed by hand (dismissed) is never re-opened — a
    re-emitted open for the same master ticket must not fire an order."""
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id, node_ticket=555,
                                     kind="position", state="dismissed", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _open_event(ticket=10))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "dismissed"
```

- [ ] **Step 2: Run to verify the reconcile ones fail**

Run: `python -m pytest tests/test_copier_reconcile.py -q -p no:cacheprovider -k dismissed`
Expected: `test_scan_missed_skips_ticket_whose_pending_copy_was_dismissed` FAILS (a missed position row is created). `test_scan_missed_skips_dismissed_position` may already pass (no branch touches a dismissed position row) — that is fine, it pins the behaviour.

- [ ] **Step 3: Implement** — in `backend/copier/reconcile.py` `scan_missed`, replace

```python
    live = {(r.node_id, r.parent_ticket) for r in rows if r.state == "open"}
```
with
```python
    # A DISMISSED row exempts the ticket like an OPEN one: the admin removed
    # that copy by hand from the Positions panel, and resurfacing it as
    # missed would invite re-copying a trade deliberately dropped (owner
    # decision 2026-09-25).
    exempt = {(r.node_id, r.parent_ticket) for r in rows
              if r.state in ("open", "dismissed")}
```
and in the loop replace `if (cid, ticket) in live:` with `if (cid, ticket) in exempt:`.
Add to the docstring after the "An ORPHAN row is left alone …" sentence:
```
    A DISMISSED row (closed/deleted by hand from the admin Positions panel)
    exempts the ticket too.
```

In `backend/models.py` replace the `CopierPositionMap` docstring with:
```python
    """Per-node mirror memory relative to its parent.
    state: open | closed | orphan (parent side gone) | missed (on the parent,
    no live copy on this node — never copied OR closed on this node only) |
    dismissed (closed/deleted by hand from the admin Positions panel — never
    flagged missed, never re-copied)."""
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_copier_reconcile.py tests/test_copier_executor.py -q -p no:cacheprovider`
Expected: all PASS.

---

### Task 2: `manual.py` — guards + pending actions

**Files:**
- Create: `backend/copier/manual.py`
- Test: `backend/tests/test_copier_manual.py` (new)

**Interfaces:**
- Consumes: `executor.send_with_retry(mt5, request)`, `executor._snap_price(value, info)`, `executor._snap_down(volume, step)`, `executor._is_filled(mt5, result)`, `executor._DONE_PARTIAL`; `dblog.log_event`.
- Produces: `order_action(mt5, db, node, args: dict) -> dict`. `args` = `{"action", "ticket", "by", <action fields>}`. Returns `{"ok": True, "retcode": int, ...}` or `{"error": str, "retcode"?: int}`. Constant `ACTIONS`.

- [ ] **Step 1: Write the failing tests** — create `backend/tests/test_copier_manual.py`:

```python
import json
from unittest.mock import MagicMock

import pytest

from backend.copier.manual import order_action
from backend.models import CopierLog, CopierNode, CopierPositionMap

DONE, DONE_PARTIAL, NO_CHANGES, INVALID_STOPS = 10009, 10010, 10025, 10016


def _mt5(login=2):
    m = MagicMock()
    m.TRADE_RETCODE_DONE = DONE
    m.TRADE_ACTION_DEAL = 1
    m.TRADE_ACTION_SLTP, m.TRADE_ACTION_MODIFY, m.TRADE_ACTION_REMOVE = 6, 7, 8
    m.ORDER_TYPE_BUY, m.ORDER_TYPE_SELL = 0, 1
    m.ORDER_TIME_GTC = 0
    m.ORDER_FILLING_IOC, m.ORDER_FILLING_FOK = 1, 2
    m.terminal_info.return_value = MagicMock(connected=True)
    m.account_info.return_value = MagicMock(login=login)
    m.symbol_info.return_value = MagicMock(digits=2, trade_tick_size=0.01,
                                           volume_min=0.01, volume_step=0.01)
    m.symbol_info_tick.return_value = MagicMock(bid=2400.0, ask=2400.5)
    m.order_send.return_value = MagicMock(retcode=DONE, order=0, comment="done")
    return m


def _order(ticket=900, type=2, price=2390.0, sl=2380.0, tp=2420.0, stoplimit=0.0,
           type_time=0, expiration=0, symbol="XAUUSD"):
    return MagicMock(ticket=ticket, type=type, symbol=symbol, price_open=price,
                     sl=sl, tp=tp, price_stoplimit=stoplimit, volume_current=1.0,
                     type_time=type_time, time_expiration=expiration)


def _args(action, ticket=900, **kw):
    return {"action": action, "ticket": ticket, "by": 7, **kw}


@pytest.fixture
def root(db_session):
    n = CopierNode(name="root", terminal_path="C:/r/terminal64.exe", login=1,
                   server="S", password="pw")
    db_session.add(n)
    db_session.commit()
    return n


@pytest.fixture
def node(db_session, root):
    n = CopierNode(name="child", terminal_path="C:/c/terminal64.exe", login=2,
                   server="S", password="pw", parent_id=root.id, deviation_points=15)
    db_session.add(n)
    db_session.commit()
    return n


def _map(db, node, node_ticket, kind="pending", state="open", parent_ticket=50, **kw):
    db.add(CopierPositionMap(parent_ticket=parent_ticket, node_id=node.id,
                             node_ticket=node_ticket, kind=kind, state=state,
                             symbol="XAUUSD", **kw))
    db.commit()


# ── pending_modify ───────────────────────────────────────────────────────────

def test_pending_modify_sends_modify_keeping_lifetime(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(type_time=2, expiration=1790000000),)
    out = order_action(mt5, db_session, node,
                       _args("pending_modify", price=2391.234, sl=2381.0, tp=2425.0))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_MODIFY and req["order"] == 900
    assert (req["price"], req["sl"], req["tp"]) == (2391.23, 2381.0, 2425.0)  # tick-snapped
    assert (req["type_time"], req["expiration"]) == (2, 1790000000)         # lifetime kept
    assert "stoplimit" not in req
    assert out == {"ok": True, "retcode": DONE,
                   "sent": {"price": 2391.23, "sl": 2381.0, "tp": 2425.0}}


def test_pending_modify_absent_level_keeps_live_value_zero_removes(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(sl=2380.0, tp=2420.0),)
    order_action(mt5, db_session, node, _args("pending_modify", price=2390.0, tp=0))
    req = mt5.order_send.call_args.args[0]
    assert req["sl"] == 2380.0        # absent -> live SL kept
    assert req["tp"] == 0.0           # 0 -> TP removed


def test_pending_modify_stop_limit_carries_limit_price(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(type=6, price=2400.0, stoplimit=2398.0),)
    order_action(mt5, db_session, node, _args("pending_modify", price=2401.0))
    assert mt5.order_send.call_args.args[0]["stoplimit"] == 2398.0      # live limit kept
    order_action(mt5, db_session, node,
                 _args("pending_modify", price=2401.0, stoplimit=2399.5))
    assert mt5.order_send.call_args.args[0]["stoplimit"] == 2399.5


def test_pending_modify_no_changes_is_success(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    mt5.order_send.return_value = MagicMock(retcode=NO_CHANGES, comment="No changes")
    out = order_action(mt5, db_session, node, _args("pending_modify", price=2390.0))
    assert out["ok"] is True and out["note"] == "no changes"


def test_pending_modify_broker_refusal_is_error_and_audited(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    mt5.order_send.return_value = MagicMock(retcode=INVALID_STOPS, comment="Invalid stops")
    out = order_action(mt5, db_session, node,
                       _args("pending_modify", price=2390.0, sl=2395.0))
    assert out == {"error": "broker refused: Invalid stops", "retcode": INVALID_STOPS}
    log = db_session.query(CopierLog).filter_by(event="manual_pending_modify").one()
    assert log.error == "broker refused: Invalid stops" and log.retcode == INVALID_STOPS
    assert json.loads(log.request)["by"] == 7


# ── pending_delete + dismissal ───────────────────────────────────────────────

def test_pending_delete_removes_and_dismisses_copy(db_session, node):
    _map(db_session, node, 900)
    mt5 = _mt5()
    mt5.orders_get.side_effect = [(_order(),), ()]      # before REMOVE / after
    mt5.positions_get.return_value = ()
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert mt5.order_send.call_args.args[0] == {"action": mt5.TRADE_ACTION_REMOVE,
                                                "order": 900}
    assert out == {"ok": True, "retcode": DONE, "dismissed": 1}
    assert db_session.query(CopierPositionMap).one().state == "dismissed"
    log = db_session.query(CopierLog).filter_by(event="manual_pending_delete").one()
    assert log.parent_ticket == 50 and log.error is None


def test_pending_delete_partial_fill_keeps_tracking(db_session, node):
    """A partially-filled pending leaves a live position on the same ticket —
    its row must stay tracked (never dismiss live exposure)."""
    _map(db_session, node, 900)
    mt5 = _mt5()
    mt5.orders_get.side_effect = [(_order(),), ()]
    mt5.positions_get.return_value = (MagicMock(ticket=900),)
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert out["dismissed"] == 0
    assert db_session.query(CopierPositionMap).one().state == "open"


def test_pending_delete_unverified_reread_keeps_tracking(db_session, node):
    _map(db_session, node, 900)
    mt5 = _mt5()
    mt5.orders_get.side_effect = [(_order(),), None]    # re-read after REMOVE fails
    mt5.positions_get.return_value = ()
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert out["ok"] is True and out["dismissed"] == 0
    assert db_session.query(CopierPositionMap).one().state == "open"
    assert db_session.query(CopierLog).filter_by(
        event="manual_dismiss_unverified").count() == 1


# ── guards: nothing is sent ──────────────────────────────────────────────────

@pytest.mark.parametrize("setup, error", [
    (lambda m: setattr(m.terminal_info, "return_value", MagicMock(connected=False)),
     "terminal not connected — nothing done"),
    (lambda m: setattr(m.account_info, "return_value", MagicMock(login=999)),
     "terminal is not on this account — nothing done"),
    (lambda m: setattr(m.orders_get, "return_value", None),
     "terminal error reading the order — nothing done"),
    (lambda m: setattr(m.orders_get, "return_value", ()),
     "order no longer exists (filled or removed)"),
    (lambda m: setattr(m.orders_get, "return_value", (_order(type=0),)),  # in-flight market
     "order no longer exists (filled or removed)"),
])
def test_pending_guards_send_nothing(db_session, node, setup, error):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    setup(mt5)
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert out == {"error": error}
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(
        event="manual_pending_delete").one().error == error


def test_root_is_view_only(db_session, root):
    mt5 = _mt5(login=1)
    mt5.orders_get.return_value = (_order(),)
    out = order_action(mt5, db_session, root, _args("pending_delete"))
    assert out["error"].startswith("master account is view-only")
    mt5.order_send.assert_not_called()


def test_no_symbol_info_sends_nothing(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    mt5.symbol_info.return_value = None
    out = order_action(mt5, db_session, node, _args("pending_modify", price=2390.0))
    assert out == {"error": "no symbol info — nothing done"}
    mt5.order_send.assert_not_called()


def test_invalid_action_refused(db_session, node):
    mt5 = _mt5()
    out = order_action(mt5, db_session, node, {"action": "rm_rf", "ticket": 900, "by": 7})
    assert out == {"error": "invalid order action"}
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="manual_invalid").count() == 1
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_copier_manual.py -q -p no:cacheprovider`
Expected: collection ERROR — `ModuleNotFoundError: No module named 'backend.copier.manual'`.

- [ ] **Step 3: Implement** — create `backend/copier/manual.py`:

```python
"""Admin-initiated order management on ONE node's own terminal (the admin
Positions panel). Runs inside that node's process via process_commands — the
only process bound to the terminal — so a manual order never races a copy
order on the same terminal.

Owner decisions (2026-09-25): a root is view-only (investor password; the
copier never trades a source); a manual price/SL/TP edit is overwritten the
next time the master changes that order (no sticky flag); a copy closed or
deleted by hand is 'dismissed' — never flagged missed, never re-copied."""
import json

from ..models import CopierPositionMap
from .dblog import log_event
from .executor import _DONE_PARTIAL, _is_filled, _snap_down, _snap_price, send_with_retry

ACTIONS = ("pending_modify", "pending_delete", "position_modify", "position_close")
_NO_CHANGES = 10025                # mt5.TRADE_RETCODE_NO_CHANGES
_STOP_LIMIT_TYPES = (6, 7)         # buy/sell stop limit carry a second (limit) price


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
    is an IPC error, never 'gone': both keep the rows tracked. Returns the
    number of rows dismissed."""
    ticket = args["ticket"]
    rows = _live_rows(db, node, ticket)
    if not rows:
        return 0
    positions = mt5.positions_get(ticket=ticket)
    orders = mt5.orders_get(ticket=ticket)
    if positions is None or orders is None:
        log_event(db, "manual_dismiss_unverified", parent_ticket=rows[0].parent_ticket,
                  node_id=node.id, symbol=symbol, action=args["action"],
                  error="terminal read failed after the action; the copy stays "
                        "tracked (it may show in Missed)")
        return 0
    if positions or orders:
        return 0
    for row in rows:
        row.state = "dismissed"
    db.commit()
    return len(rows)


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
    price = args.get("price")
    if not price or price <= 0:
        return _refuse(db, node, args, "price is required", symbol=order.symbol)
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


_HANDLERS = {
    "pending_modify": _pending_modify,
    "pending_delete": _pending_delete,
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
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_copier_manual.py -q -p no:cacheprovider`
Expected: all PASS.

---

### Task 3: `manual.py` — position actions

**Files:**
- Modify: `backend/copier/manual.py` (add two handlers, extend `_HANDLERS`)
- Test: `backend/tests/test_copier_manual.py` (append)

**Interfaces:**
- Consumes: Task 2's `_refuse`, `_broker_refused`, `_modify_result`, `_dismiss_if_gone`, `_live_rows`, `_audit`.
- Produces: `position_modify` result `{"ok", "retcode", "sent"[, "note"]}`; `position_close` result `{"ok", "retcode", "closed", "remaining", "dismissed"}`.

- [ ] **Step 1: Write the failing tests** — append to `backend/tests/test_copier_manual.py`:

```python
# ── positions ────────────────────────────────────────────────────────────────

def _pos(ticket=700, type=0, volume=1.0, sl=2380.0, tp=2450.0, magic=4242,
         symbol="XAUUSD"):
    return MagicMock(ticket=ticket, type=type, volume=volume, sl=sl, tp=tp,
                     magic=magic, symbol=symbol, price_open=2400.0)


def test_position_modify_sends_sltp(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(),)
    out = order_action(mt5, db_session, node, _args("position_modify", ticket=700, sl=2395.0))
    assert mt5.order_send.call_args.args[0] == {
        "action": mt5.TRADE_ACTION_SLTP, "position": 700, "symbol": "XAUUSD",
        "sl": 2395.0, "tp": 2450.0}                  # tp absent -> live TP kept
    assert out["ok"] is True
    assert db_session.query(CopierLog).filter_by(
        event="manual_position_modify").one().error is None


def test_position_close_full_buy_sells_at_bid_and_dismisses(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60, node_volume=1.0)
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(),), ()]     # before / after the close
    mt5.orders_get.return_value = ()
    out = order_action(mt5, db_session, node, _args("position_close", ticket=700))
    req = mt5.order_send.call_args.args[0]
    assert (req["action"], req["position"], req["volume"]) == (mt5.TRADE_ACTION_DEAL, 700, 1.0)
    assert (req["type"], req["price"]) == (mt5.ORDER_TYPE_SELL, 2400.0)   # buy closes at bid
    assert (req["deviation"], req["magic"], req["comment"]) == (15, 4242, "cp:manual")
    assert out == {"ok": True, "retcode": DONE, "closed": 1.0, "remaining": 0.0,
                   "dismissed": 1}
    assert db_session.query(CopierPositionMap).one().state == "dismissed"


def test_position_close_sell_buys_at_ask(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(type=1),), ()]
    mt5.orders_get.return_value = ()
    order_action(mt5, db_session, node, _args("position_close", ticket=700))
    req = mt5.order_send.call_args.args[0]
    assert (req["type"], req["price"]) == (mt5.ORDER_TYPE_BUY, 2400.5)


def test_position_close_partial_snaps_down_and_keeps_row_open(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60, node_volume=1.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(volume=1.0),)
    out = order_action(mt5, db_session, node,
                       _args("position_close", ticket=700, volume=0.257))
    assert mt5.order_send.call_args.args[0]["volume"] == 0.25      # snapped DOWN to step
    assert out["remaining"] == 0.75 and out["dismissed"] == 0
    row = db_session.query(CopierPositionMap).one()
    assert (row.state, row.node_volume) == ("open", 0.75)


def test_position_close_volume_at_or_above_live_is_full(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(volume=0.5),), ()]
    mt5.orders_get.return_value = ()
    order_action(mt5, db_session, node, _args("position_close", ticket=700, volume=9.0))
    assert mt5.order_send.call_args.args[0]["volume"] == 0.5


def test_position_close_below_min_lot_sends_nothing(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(volume=1.0),)
    out = order_action(mt5, db_session, node,
                       _args("position_close", ticket=700, volume=0.004))
    assert "below the minimum lot" in out["error"]
    mt5.order_send.assert_not_called()


def test_position_close_partial_fill_uses_filled_volume(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60, node_volume=1.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(volume=1.0),)
    mt5.order_send.return_value = MagicMock(retcode=DONE_PARTIAL, volume=0.4,
                                            comment="partial")
    out = order_action(mt5, db_session, node, _args("position_close", ticket=700))
    assert (out["closed"], out["remaining"], out["dismissed"]) == (0.4, 0.6, 0)
    row = db_session.query(CopierPositionMap).one()
    assert (row.state, row.node_volume) == ("open", 0.6)


def test_position_close_refused_leaves_row_alone(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60)
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(),)
    mt5.order_send.return_value = MagicMock(retcode=10018, comment="Market closed")
    out = order_action(mt5, db_session, node, _args("position_close", ticket=700))
    assert out == {"error": "broker refused: Market closed", "retcode": 10018}
    assert db_session.query(CopierPositionMap).one().state == "open"


def test_position_gone_or_unreadable_sends_nothing(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.return_value = ()
    assert order_action(mt5, db_session, node, _args("position_close", ticket=700)) == \
        {"error": "position no longer exists (already closed)"}
    mt5.positions_get.return_value = None
    assert order_action(mt5, db_session, node,
                        _args("position_modify", ticket=700, sl=1.0)) == \
        {"error": "terminal error reading the position — nothing done"}
    mt5.order_send.assert_not_called()


def test_orphan_copy_closed_by_hand_is_dismissed(db_session, node):
    _map(db_session, node, 700, kind="position", state="orphan", parent_ticket=60)
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(),), ()]
    mt5.orders_get.return_value = ()
    order_action(mt5, db_session, node, _args("position_close", ticket=700))
    assert db_session.query(CopierPositionMap).one().state == "dismissed"
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_copier_manual.py -q -p no:cacheprovider -k position`
Expected: FAIL with `KeyError: 'position_modify'` / `'position_close'` (no handler yet); `test_position_gone_or_unreadable_sends_nothing` passes (guards run before dispatch).

- [ ] **Step 3: Implement** — in `backend/copier/manual.py`, add above `_HANDLERS`:

```python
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
    closing_buy = pos.type == 0
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "position": pos.ticket,
        "symbol": pos.symbol,
        "volume": volume,
        "type": mt5.ORDER_TYPE_SELL if closing_buy else mt5.ORDER_TYPE_BUY,
        "price": tick.bid if closing_buy else tick.ask,
        "deviation": node.deviation_points,
        "magic": pos.magic,
        "comment": "cp:manual",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = send_with_retry(mt5, request)
    if not _is_filled(mt5, result):
        return _broker_refused(db, node, args, pos.symbol, request, result)
    # A 10010 partial fills less than asked — account on what actually filled.
    filled = ((getattr(result, "volume", None) or 0.0)
              if result.retcode == _DONE_PARTIAL else volume)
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
```

and extend `_HANDLERS`:

```python
_HANDLERS = {
    "pending_modify": _pending_modify,
    "pending_delete": _pending_delete,
    "position_modify": _position_modify,
    "position_close": _position_close,
}
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_copier_manual.py -q -p no:cacheprovider`
Expected: all PASS.

---

### Task 4: `process_commands` — dispatch, TTL, handled count

**Files:**
- Modify: `backend/copier/executor.py` (imports, new constant + helper, `process_commands`)
- Modify: `backend/models.py:798` (`CopierCommand.cmd` comment)
- Test: `backend/tests/test_copier_manual.py` (append)

**Interfaces:**
- Consumes: `manual.order_action(mt5, db, node, args) -> dict` (Tasks 2–3).
- Produces: `executor.ORDER_ACTION_TTL_S = 15.0`; `process_commands(...) -> int` (commands of THIS node handled this pass, incl. expired ones). An `order_action` whose result has `"error"` gets status `"error"`, else `"done"`.

- [ ] **Step 1: Write the failing tests** — append to `backend/tests/test_copier_manual.py`:

```python
# ── process_commands: dispatch + TTL ─────────────────────────────────────────

from datetime import datetime, timedelta, timezone

from backend.copier.executor import ORDER_ACTION_TTL_S, process_commands
from backend.models import CopierCommand


def _cmd(db, node, age_s=0.0, **args):
    cmd = CopierCommand(cmd="order_action",
                        args=json.dumps({"node_id": node.id, "by": 7, **args}))
    if age_s:
        cmd.created_at = datetime.now(timezone.utc) - timedelta(seconds=age_s)
    db.add(cmd)
    db.commit()
    return cmd


def test_process_commands_runs_order_action(db_session, node):
    cmd = _cmd(db_session, node, action="pending_delete", ticket=900)
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    assert process_commands(mt5, db_session, node) == 1
    db_session.refresh(cmd)
    assert cmd.status == "done"
    assert json.loads(cmd.result) == {"ok": True, "retcode": DONE, "dismissed": 0}


def test_process_commands_order_action_error_status(db_session, node):
    cmd = _cmd(db_session, node, action="pending_delete", ticket=900)
    mt5 = _mt5()
    mt5.orders_get.return_value = ()
    process_commands(mt5, db_session, node)
    db_session.refresh(cmd)
    assert cmd.status == "error"
    assert json.loads(cmd.result)["error"].startswith("order no longer exists")


def test_process_commands_expired_order_action_never_runs(db_session, node):
    """A click made while the daemon was down must not fire on restart."""
    cmd = _cmd(db_session, node, age_s=ORDER_ACTION_TTL_S + 5,
               action="pending_delete", ticket=900)
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    assert process_commands(mt5, db_session, node) == 1
    mt5.order_send.assert_not_called()
    mt5.orders_get.assert_not_called()
    db_session.refresh(cmd)
    assert cmd.status == "error"
    assert json.loads(cmd.result)["error"].startswith("expired")
    assert db_session.query(CopierLog).filter_by(event="manual_expired").count() == 1


def test_process_commands_counts_only_own_node(db_session, node):
    _cmd(db_session, node, action="pending_delete", ticket=900)
    db_session.add(CopierCommand(cmd="order_action",
                                 args=json.dumps({"node_id": node.id + 99})))
    db_session.commit()
    mt5 = _mt5()
    mt5.orders_get.return_value = ()
    assert process_commands(mt5, db_session, node) == 1
    assert process_commands(mt5, db_session, node) == 0     # nothing left for this node
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_copier_manual.py -q -p no:cacheprovider -k process_commands`
Expected: collection ERROR — `ImportError: cannot import name 'ORDER_ACTION_TTL_S'`.

- [ ] **Step 3: Implement** — in `backend/copier/executor.py`:

(a) imports — after `import time` add:
```python
from datetime import datetime, timezone
```

(b) after `_HEDGING_MARGIN_MODE = 2 ...` add:
```python
# A manual order action (admin Positions panel) older than this when its node
# process reaches it is never executed: a click made while the daemon or the
# terminal was down must not fire when it comes back. The UI polls a bit longer.
ORDER_ACTION_TTL_S = 15.0
```

(c) just above `def process_commands` add:
```python
def _command_age_s(created_at) -> float:
    """Seconds since the command row was written (DB now() at insert). The
    daemon and the DB share one host — the supervisor's staleness watchdog
    relies on the same clock. Unknown timestamp = too old."""
    if created_at is None:
        return float("inf")
    if created_at.tzinfo is None:                # SQLite returns naive UTC
        created_at = created_at.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created_at).total_seconds()
```

(d) in `process_commands`:
- signature/docstring → 
```python
def process_commands(mt5, db, node: CopierNode, child_queues: dict | None = None) -> int:
    """Run this node's pending admin commands; returns how many were handled
    (the node loop beats right after a non-zero pass so the admin panel shows
    the effect at once). An order_action older than ORDER_ACTION_TTL_S is
    expired, never executed."""
```
- after `from ..models import CopierCommand` add `handled = 0`.
- replace
```python
        if args.get("node_id") != node.id:
            continue
        cmd.status = "running"
```
with
```python
        if args.get("node_id") != node.id:
            continue
        handled += 1
        if cmd.cmd == "order_action" and _command_age_s(cmd.created_at) > ORDER_ACTION_TTL_S:
            error = (f"expired: not picked up within {ORDER_ACTION_TTL_S:.0f}s "
                     f"— nothing was done")
            cmd.status, cmd.result = "error", _json.dumps({"error": error})
            db.commit()
            log_event(db, "manual_expired", node_id=node.id, action=args.get("action"),
                      request=_json.dumps(args), error=error)
            continue
        cmd.status = "running"
```
- add a branch before `elif cmd.cmd == "test_connection":`
```python
            elif cmd.cmd == "order_action":
                from .manual import order_action   # lazy: manual imports this module
                result = order_action(mt5, db, node, args)
```
- replace `cmd.status, cmd.result = "done", _json.dumps(result)` with
```python
            failed = cmd.cmd == "order_action" and "error" in result
            cmd.status, cmd.result = ("error" if failed else "done"), _json.dumps(result)
```
- after the loop's final `db.commit()` (end of function, loop-level dedent) add `return handled`.

In `backend/models.py` change the `CopierCommand.cmd` comment to
`# test_connection | close_orphans | resync_node | copy_missed | order_action`.

- [ ] **Step 4: Run to verify they pass (plus the older command tests)**

Run: `python -m pytest tests/test_copier_manual.py tests/test_copier_executor_pendings.py tests/test_copier_executor.py -q -p no:cacheprovider`
Expected: all PASS.

---

### Task 5: node loop — 1 s command tick, forced beat, `stoplimit` in the heartbeat

**Files:**
- Modify: `backend/copier/node.py` (constant, `_live_state`, new `command_tick`, `run_node` loop)
- Test: `backend/tests/test_copier_node.py` (append)

**Interfaces:**
- Consumes: `process_commands(...) -> int` (Task 4).
- Produces: `node.COMMAND_POLL_S = 1.0`; `node.command_tick(mt5, db, node, child_queues, component) -> bool`; heartbeat pendings gain `"stoplimit"`.

- [ ] **Step 1: Write the failing tests** — append to `backend/tests/test_copier_node.py`:

```python
# ─── manual order management support ─────────────────────────────────────────

from backend.copier.node import command_tick


def test_live_state_pendings_carry_stoplimit():
    """The panel's edit form prefills a stop-limit's limit price from here."""
    mt5 = MagicMock()
    mt5.terminal_info.return_value = MagicMock(connected=True)
    mt5.account_info.return_value = MagicMock(login=7)
    mt5.positions_get.return_value = []
    mt5.orders_get.return_value = [MagicMock(ticket=101, symbol="XAUUSD", type=6,
                                             volume_current=0.5, price_open=2400.0,
                                             sl=2390.0, tp=2450.0, price_stoplimit=2398.0)]
    (p,) = _live_state(mt5, 7)["pendings"]
    assert p == {"ticket": 101, "symbol": "XAUUSD", "type": 6, "volume": 0.5,
                 "price": 2400.0, "sl": 2390.0, "tp": 2450.0, "stoplimit": 2398.0}


def test_command_tick_reports_handled_and_survives_errors():
    db = MagicMock()
    with patch("backend.copier.node.process_commands", return_value=2):
        assert command_tick(MagicMock(), db, MagicMock(), {}, "node_1") is True
    with patch("backend.copier.node.process_commands", return_value=0):
        assert command_tick(MagicMock(), db, MagicMock(), {}, "node_1") is False
    with patch("backend.copier.node.process_commands", side_effect=RuntimeError("db down")):
        assert command_tick(MagicMock(), db, MagicMock(), {}, "node_1") is False
    db.rollback.assert_called_once()
```

(Check the file's imports: it must have `from unittest.mock import MagicMock, patch` — add `patch` if missing.)

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_copier_node.py -q -p no:cacheprovider -k "stoplimit or command_tick"`
Expected: ImportError `cannot import name 'command_tick'`.

- [ ] **Step 3: Implement** — in `backend/copier/node.py`:

(a) after `WEDGE_RECOVER_S = 60.0 ...` add:
```python
COMMAND_POLL_S = 1.0              # admin commands (manual order actions want ~1 s)
```

(b) in `_live_state` pendings dict, after `"sl": o.sl, "tp": o.tp,` add `"stoplimit": o.price_stoplimit,` (so the line reads `"sl": o.sl, "tp": o.tp, "stoplimit": o.price_stoplimit,`).

(c) add below `_live_state`:
```python
def command_tick(mt5, db, node, child_queues: dict, component: str) -> bool:
    """Run this node's pending admin commands; True when any was handled (the
    caller then beats at once). A failure here (e.g. a DB blip) is logged and
    never takes the node loop down."""
    try:
        return bool(process_commands(mt5, db, node, child_queues))
    except Exception:
        db.rollback()
        logger.exception("[%s] command processing failed", component)
        return False
```

(d) in `run_node` replace
```python
        last_house = last_reconcile = last_cfg = 0.0
```
with
```python
        last_house = last_reconcile = last_cfg = last_cmd = 0.0
```
and replace
```python
            armed = is_armed(db, node)
            # Heartbeat FIRST, before the (possibly blocking) executor-half, so a
```
with
```python
            armed = is_armed(db, node)
            # Admin commands on their own ~1 s tick. A handled command forces
            # this pass's heartbeat so the Positions panel shows its effect
            # right away (manual order actions).
            if now - last_cmd >= COMMAND_POLL_S:
                last_cmd = now
                if command_tick(mt5, db, node, child_queues, component):
                    last_house = 0.0
            # Heartbeat FIRST, before the (possibly blocking) executor-half, so a
```
and delete the line `                process_commands(mt5, db, node, child_queues)` inside the `if now - last_house >= HOUSE_S:` block.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_copier_node.py -q -p no:cacheprovider`
Expected: all PASS.

---

### Task 6: API — `POST /admin/copier/nodes/{node_id}/order-action`

**Files:**
- Modify: `backend/schemas.py` (after `CopierCommandIn`)
- Modify: `backend/routers/copier.py` (import + endpoint)
- Test: `backend/tests/test_copier_router.py` (append; extend `ALL_ENDPOINTS`)

**Interfaces:**
- Produces: `CopierOrderActionIn` (fields `action, ticket, price, stoplimit, sl, tp, volume`); endpoint returns `{"id": int, "status": "pending"}` and stores `CopierCommand(cmd="order_action", args=json({"node_id", **fields_without_None, "by": admin.id}))`.

- [ ] **Step 1: Write the failing tests** — in `backend/tests/test_copier_router.py` add `import json` at the top, add `("post", "/api/admin/copier/nodes/1/order-action"),` to `ALL_ENDPOINTS`, and append:

```python
# ── manual order actions ─────────────────────────────────────────────────────

def _tree(client, admin_headers):
    root = _create(client, admin_headers, name="R", login=100)
    child = _create(client, admin_headers, name="C", login=200, parent_id=root["id"])
    return root, child


def _order_action(client, admin_headers, node_id, body):
    return client.post(f"/api/admin/copier/nodes/{node_id}/order-action",
                       json=body, headers=admin_headers)


def test_order_action_enqueues_command_for_node(client, admin_headers, db_session):
    from backend.models import CopierCommand
    _, child = _tree(client, admin_headers)
    r = _order_action(client, admin_headers, child["id"],
                      {"action": "pending_modify", "ticket": 900, "price": 2390.5, "sl": 0})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"
    cmd = db_session.get(CopierCommand, r.json()["id"])
    args = json.loads(cmd.args)
    assert cmd.cmd == "order_action"
    assert (args["node_id"], args["action"]) == (child["id"], "pending_modify")
    assert (args["ticket"], args["price"], args["sl"]) == (900, 2390.5, 0)
    assert "tp" not in args                     # absent = keep the live value
    assert isinstance(args["by"], int)


def test_order_action_refuses_root(client, admin_headers):
    root, _ = _tree(client, admin_headers)
    r = _order_action(client, admin_headers, root["id"],
                      {"action": "pending_delete", "ticket": 1})
    assert r.status_code == 400 and "view-only" in r.json()["detail"]


def test_order_action_refuses_netting_node(client, admin_headers, db_session):
    from backend.models import CopierNode
    _, child = _tree(client, admin_headers)
    db_session.get(CopierNode, child["id"]).margin_mode = "netting"
    db_session.commit()
    r = _order_action(client, admin_headers, child["id"],
                      {"action": "pending_delete", "ticket": 1})
    assert r.status_code == 400 and "netting" in r.json()["detail"]


def test_order_action_unknown_node_404(client, admin_headers):
    r = _order_action(client, admin_headers, 9999, {"action": "pending_delete", "ticket": 1})
    assert r.status_code == 404


@pytest.mark.parametrize("body", [
    {"action": "rm_rf", "ticket": 1},
    {"action": "pending_delete", "ticket": 0},
    {"action": "pending_modify", "ticket": 1},                           # price required
    {"action": "pending_modify", "ticket": 1, "price": -1},
    {"action": "pending_modify", "ticket": 1, "price": 1, "volume": 1},  # volume not modifiable
    {"action": "pending_delete", "ticket": 1, "price": 1},
    {"action": "position_modify", "ticket": 1},                          # sl or tp required
    {"action": "position_modify", "ticket": 1, "price": 1, "sl": 1},
    {"action": "position_modify", "ticket": 1, "sl": -0.5},
    {"action": "position_close", "ticket": 1, "volume": 0},
    {"action": "position_close", "ticket": 1, "sl": 1},
])
def test_order_action_validation(client, admin_headers, body):
    _, child = _tree(client, admin_headers)
    assert _order_action(client, admin_headers, child["id"], body).status_code == 422, body
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_copier_router.py -q -p no:cacheprovider -k "order_action or every_endpoint"`
Expected: FAIL — 404/405 on the unknown route (and the non-admin sweep gets 404 instead of 403).

- [ ] **Step 3: Implement** — `backend/schemas.py`, after `CopierCommandIn`:

```python
class CopierOrderActionIn(BaseModel):
    """Manual order action on a non-root node's own terminal (admin Positions
    panel). sl/tp: absent = keep the live value, 0 = remove. A live order's
    volume cannot be modified (MT5) — volume is for position_close only."""
    action: Literal["pending_modify", "pending_delete", "position_modify", "position_close"]
    ticket: int = Field(ge=1)
    price: float | None = Field(default=None, gt=0, le=1e9, allow_inf_nan=False)
    stoplimit: float | None = Field(default=None, gt=0, le=1e9, allow_inf_nan=False)
    sl: float | None = Field(default=None, ge=0, le=1e9, allow_inf_nan=False)
    tp: float | None = Field(default=None, ge=0, le=1e9, allow_inf_nan=False)
    volume: float | None = Field(default=None, gt=0, le=1e6, allow_inf_nan=False)

    @model_validator(mode="after")
    def _fields_fit_action(self):
        allowed = {
            "pending_modify": {"price", "stoplimit", "sl", "tp"},
            "pending_delete": set(),
            "position_modify": {"sl", "tp"},
            "position_close": {"volume"},
        }[self.action]
        given = {f for f in ("price", "stoplimit", "sl", "tp", "volume")
                 if getattr(self, f) is not None}
        if given - allowed:
            raise ValueError(f"{', '.join(sorted(given - allowed))} not allowed for {self.action}")
        if self.action == "pending_modify" and self.price is None:
            raise ValueError("price is required for pending_modify")
        if self.action == "position_modify" and self.sl is None and self.tp is None:
            raise ValueError("sl or tp is required for position_modify")
        return self
```

`backend/routers/copier.py`: add `CopierOrderActionIn` to the `..schemas` import list, and after `enqueue_command` add:

```python
@router.post("/nodes/{node_id}/order-action")
def enqueue_order_action(node_id: int, data: CopierOrderActionIn,
                         admin: User = Depends(require_admin),
                         db: Session = Depends(get_db)):
    """Queue a manual order action for the node's OWN process (the only one
    bound to its terminal). The daemon expires it unexecuted after
    ORDER_ACTION_TTL_S; the UI polls GET /command/{id} for the verdict."""
    n = db.get(CopierNode, node_id)
    if not n:
        raise HTTPException(404, "node not found")
    if n.parent_id is None:
        raise HTTPException(400, "master account is view-only — change its orders "
                                 "in your own terminal")
    if n.margin_mode == "netting":
        raise HTTPException(400, "netting accounts are not run by the copier")
    args = {"node_id": node_id, **data.model_dump(exclude_none=True), "by": admin.id}
    cmd = CopierCommand(cmd="order_action", args=json.dumps(args))
    db.add(cmd)
    db.commit()
    db.refresh(cmd)
    return {"id": cmd.id, "status": cmd.status}
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_copier_router.py -q -p no:cacheprovider`
Expected: all PASS.

---

### Task 7: Frontend helpers — `shared.ts` + `orderActions.ts`

**Files:**
- Create: `frontend/app/admin/copier/shared.ts`
- Create: `frontend/app/admin/copier/orderActions.ts`
- Modify: `frontend/lib/queries.ts:649-652` (`CopierLivePending`)
- Test: `frontend/__tests__/copierOrderActions.test.ts` (new)

**Interfaces:**
- Produces (shared.ts): `extractErrorDetail(e, fallback?)`, `POSITION_TYPE`, `PENDING_TYPE`, `fmtNum(v, digits)`, `pollCopierCommand(id, tries): Promise<{status, result}>`, `runCopierCommand(cmd, args): Promise<string>`.
- Produces (orderActions.ts): `OrderActionBody`, `Outcome {ok, text}`, `ORDER_POLL_TRIES = 20`, `isStopLimit(type)`, `parseLevel(s)`, `buildPendingEdit(ticket, type, f)`, `buildPositionEdit(ticket, f)`, `buildClose(ticket, liveVolume, volume)`, `describeOutcome(status, result)`, `runOrderAction(nodeId, body)`. Builders return a body or an error string.

- [ ] **Step 1: Write the failing test** — create `frontend/__tests__/copierOrderActions.test.ts`:

```ts
jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn() } }));

import api from "@/lib/api";
import {
  buildClose, buildPendingEdit, buildPositionEdit, describeOutcome, parseLevel, runOrderAction,
} from "@/app/admin/copier/orderActions";

describe("parseLevel", () => {
  it("treats empty as none and rejects garbage and negatives", () => {
    expect(parseLevel("")).toBe(0);
    expect(parseLevel(" 2390.5 ")).toBe(2390.5);
    expect(parseLevel("-1")).toBeNull();
    expect(parseLevel("abc")).toBeNull();
  });
});

describe("buildPendingEdit", () => {
  it("builds a modify body; empty SL/TP mean none", () => {
    expect(buildPendingEdit(9, 2, { price: "2390", sl: "", tp: "2420", stoplimit: "" }))
      .toEqual({ action: "pending_modify", ticket: 9, price: 2390, sl: 0, tp: 2420 });
  });
  it("requires a positive price", () => {
    expect(buildPendingEdit(9, 2, { price: "", sl: "", tp: "", stoplimit: "" })).toMatch(/Price/);
    expect(buildPendingEdit(9, 2, { price: "0", sl: "", tp: "", stoplimit: "" })).toMatch(/Price/);
  });
  it("sends the limit price only for stop-limit orders", () => {
    expect(buildPendingEdit(9, 6, { price: "2400", sl: "", tp: "", stoplimit: "2398" }))
      .toEqual({ action: "pending_modify", ticket: 9, price: 2400, sl: 0, tp: 0, stoplimit: 2398 });
    expect(buildPendingEdit(9, 6, { price: "2400", sl: "", tp: "", stoplimit: "" })).toMatch(/Limit/);
  });
});

describe("buildPositionEdit", () => {
  it("builds sl/tp and rejects negatives", () => {
    expect(buildPositionEdit(7, { sl: "2395", tp: "" }))
      .toEqual({ action: "position_modify", ticket: 7, sl: 2395, tp: 0 });
    expect(buildPositionEdit(7, { sl: "-3", tp: "" })).toMatch(/SL\/TP/);
  });
});

describe("buildClose", () => {
  it("empty or >= live volume is a full close without a volume", () => {
    expect(buildClose(7, 1, "")).toEqual({ body: { action: "position_close", ticket: 7 }, partial: false, lots: 1 });
    expect(buildClose(7, 1, "1.5")).toEqual({ body: { action: "position_close", ticket: 7 }, partial: false, lots: 1 });
  });
  it("a smaller volume is a partial close", () => {
    expect(buildClose(7, 1, "0.25")).toEqual({
      body: { action: "position_close", ticket: 7, volume: 0.25 }, partial: true, lots: 0.25 });
  });
  it("rejects zero and garbage", () => {
    expect(buildClose(7, 1, "0")).toMatch(/Volume/);
    expect(buildClose(7, 1, "x")).toMatch(/Volume/);
  });
});

describe("describeOutcome", () => {
  it("maps daemon verdicts to one panel line", () => {
    expect(describeOutcome("done", { ok: true, retcode: 10009 })).toEqual({ ok: true, text: "done" });
    expect(describeOutcome("done", { ok: true, note: "no changes" })).toEqual({ ok: true, text: "no changes" });
    // toLocaleString follows the OS locale (0,75 on a ru-RU box)
    expect(describeOutcome("done", { ok: true, remaining: 0.75 }).text).toMatch(/0[.,]75 lots still open/);
    expect(describeOutcome("error", { error: "broker refused: Invalid stops", retcode: 10016 }))
      .toEqual({ ok: false, text: "broker refused: Invalid stops (retcode 10016)" });
    expect(describeOutcome("running", null).text).toMatch(/Still running/);
    expect(describeOutcome("pending", null).text).toMatch(/expired and will not run/);
  });
});

describe("runOrderAction", () => {
  afterEach(() => jest.useRealTimers());
  it("posts to the node endpoint and polls the command verdict", async () => {
    jest.useFakeTimers();
    (api.post as jest.Mock).mockResolvedValue({ data: { id: 5 } });
    (api.get as jest.Mock).mockResolvedValue({ data: { status: "done", result: { ok: true } } });
    const p = runOrderAction(3, { action: "pending_delete", ticket: 9 });
    await jest.advanceTimersByTimeAsync(1000);
    await expect(p).resolves.toEqual({ ok: true, text: "done" });
    expect(api.post).toHaveBeenCalledWith("/admin/copier/nodes/3/order-action",
                                          { action: "pending_delete", ticket: 9 });
    expect(api.get).toHaveBeenCalledWith("/admin/copier/command/5");
  });
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd frontend && npx jest __tests__/copierOrderActions.test.ts`
Expected: FAIL — `Cannot find module '@/app/admin/copier/orderActions'`.

- [ ] **Step 3: Implement**

`frontend/app/admin/copier/shared.ts`:
```ts
import api from "@/lib/api";

// Helpers shared by the copier page and its Positions panel.

export function extractErrorDetail(e: unknown, fallback = "Request failed"): string {
  const ax = e as { response?: { data?: { detail?: unknown } } };
  const detail = ax?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

export const POSITION_TYPE: Record<number, string> = { 0: "buy", 1: "sell" };
export const PENDING_TYPE: Record<number, string> = {
  2: "buy limit", 3: "sell limit", 4: "buy stop", 5: "sell stop",
  6: "buy stop limit", 7: "sell stop limit",
};

export function fmtNum(v: number | null | undefined, digits: number): string {
  return v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: digits });
}

export interface CommandState { status: string; result: unknown }

/** Poll a queued daemon command once a second, up to `tries` times, until it
 *  is done/error. On timeout the last seen state (pending/running) is returned. */
export async function pollCopierCommand(id: number, tries: number): Promise<CommandState> {
  let last: CommandState = { status: "pending", result: null };
  for (let i = 0; i < tries; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    const { data } = await api.get<CommandState>(`/admin/copier/command/${id}`);
    last = data;
    if (data.status === "done" || data.status === "error") return data;
  }
  return last;
}

/** POST a daemon command and poll for its result — the daemon picks commands
 *  up from the DB queue every ~1 s; give up after 10 s (daemon not running). */
export async function runCopierCommand(cmd: string, args: Record<string, unknown>): Promise<string> {
  const { data: c0 } = await api.post<{ id: number }>("/admin/copier/command", { cmd, args });
  const c = await pollCopierCommand(c0.id, 10);
  if (c.status === "done" || c.status === "error") {
    return c.result != null ? JSON.stringify(c.result) : c.status;
  }
  return "enqueued — daemon not running?";
}
```

`frontend/app/admin/copier/orderActions.ts`:
```ts
import api from "@/lib/api";
import { fmtNum, pollCopierCommand } from "./shared";

/** Body of POST /admin/copier/nodes/{id}/order-action (CopierOrderActionIn). */
export type OrderActionBody =
  | { action: "pending_modify"; ticket: number; price: number; sl: number; tp: number; stoplimit?: number }
  | { action: "pending_delete"; ticket: number }
  | { action: "position_modify"; ticket: number; sl: number; tp: number }
  | { action: "position_close"; ticket: number; volume?: number };

export interface Outcome { ok: boolean; text: string }

/** 1 s polls: the daemon's 15 s order-action TTL plus margin — a command
 *  still pending after this can never run. */
export const ORDER_POLL_TRIES = 20;

export const isStopLimit = (type: number) => type === 6 || type === 7;

/** SL/TP input: "" = none (0); otherwise a finite number ≥ 0, else null. */
export function parseLevel(s: string): number | null {
  const t = s.trim();
  if (t === "") return 0;
  const n = Number(t);
  return Number.isFinite(n) && n >= 0 ? n : null;
}

function parsePositive(s: string): number | null {
  const t = s.trim();
  const n = Number(t);
  return t !== "" && Number.isFinite(n) && n > 0 ? n : null;
}

const LEVEL_ERROR = "SL/TP must be empty or a number ≥ 0";

/** Pending edit form → pending_modify body, or an error message. */
export function buildPendingEdit(
  ticket: number, type: number,
  f: { price: string; sl: string; tp: string; stoplimit: string },
): OrderActionBody | string {
  const price = parsePositive(f.price);
  if (price === null) return "Price must be a positive number";
  const sl = parseLevel(f.sl);
  const tp = parseLevel(f.tp);
  if (sl === null || tp === null) return LEVEL_ERROR;
  const body: Extract<OrderActionBody, { action: "pending_modify" }> =
    { action: "pending_modify", ticket, price, sl, tp };
  if (isStopLimit(type)) {
    const stoplimit = parsePositive(f.stoplimit);
    if (stoplimit === null) return "Limit price must be a positive number";
    body.stoplimit = stoplimit;
  }
  return body;
}

/** Position SL/TP form → position_modify body, or an error message. */
export function buildPositionEdit(ticket: number, f: { sl: string; tp: string }): OrderActionBody | string {
  const sl = parseLevel(f.sl);
  const tp = parseLevel(f.tp);
  if (sl === null || tp === null) return LEVEL_ERROR;
  return { action: "position_modify", ticket, sl, tp };
}

/** Close form → body. Empty or ≥ the live volume = full close (no volume sent). */
export function buildClose(ticket: number, liveVolume: number, volume: string):
    { body: OrderActionBody; partial: boolean; lots: number } | string {
  const full = { body: { action: "position_close" as const, ticket }, partial: false, lots: liveVolume };
  if (volume.trim() === "") return full;
  const v = parsePositive(volume);
  if (v === null) return "Volume must be a positive number";
  if (v >= liveVolume) return full;
  return { body: { action: "position_close", ticket, volume: v }, partial: true, lots: v };
}

/** Daemon verdict (GET /command/{id}) → one line for the panel. */
export function describeOutcome(status: string, result: unknown): Outcome {
  const r = (result ?? {}) as { error?: string; retcode?: number; note?: string; remaining?: number };
  if (status === "done") {
    if (r.note) return { ok: true, text: r.note };
    if (r.remaining) return { ok: true, text: `done — ${fmtNum(r.remaining, 2)} lots still open` };
    return { ok: true, text: "done" };
  }
  if (status === "error") {
    return { ok: false, text: `${r.error ?? "failed"}${r.retcode != null ? ` (retcode ${r.retcode})` : ""}` };
  }
  if (status === "running") {
    return { ok: false, text: "Still running on the terminal — check the positions and the copy log." };
  }
  return {
    ok: false,
    text: "Not executed: the account's process did not pick it up within 15 s "
      + "(daemon or terminal down). It expired and will not run.",
  };
}

/** Queue a manual action on the node's own terminal and wait for the verdict. */
export async function runOrderAction(nodeId: number, body: OrderActionBody): Promise<Outcome> {
  const { data } = await api.post<{ id: number }>(`/admin/copier/nodes/${nodeId}/order-action`, body);
  const c = await pollCopierCommand(data.id, ORDER_POLL_TRIES);
  return describeOutcome(c.status, c.result);
}
```

`frontend/lib/queries.ts` — replace the `CopierLivePending` interface with:
```ts
export interface CopierLivePending {
  ticket: number; symbol: string; type: number; volume: number;
  price: number; sl: number; tp: number;
  /** Limit price of a stop-limit (types 6/7), 0 otherwise. Absent from a
   *  daemon older than the manual-orders release. */
  stoplimit?: number;
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd frontend && npx jest __tests__/copierOrderActions.test.ts`
Expected: all PASS.

---

### Task 8: Positions panel with order actions, wired into the page

**Files:**
- Create: `frontend/app/admin/copier/PositionsPanel.tsx`
- Modify: `frontend/app/admin/copier/page.tsx` (drop moved helpers + old panel; import; new props)

**Interfaces:**
- Consumes: Task 7 exports.
- Produces: `PositionsPanel({ comp, nodeId, nodeName, isRoot, childCount })`.

- [ ] **Step 1: Create `frontend/app/admin/copier/PositionsPanel.tsx`**

```tsx
"use client";
import { Fragment, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  CopierComponentDetail, CopierLivePending, CopierLivePosition, CopierStatusData,
} from "@/lib/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PENDING_TYPE, POSITION_TYPE, extractErrorDetail, fmtNum } from "./shared";
import {
  OrderActionBody, buildClose, buildPendingEdit, buildPositionEdit, isStopLimit, runOrderAction,
} from "./orderActions";

type Component = CopierStatusData["components"][number];

/** The one inline editor open in a panel; values are raw input strings. */
type Editor =
  | { kind: "sltp"; ticket: number; sl: string; tp: string }
  | { kind: "close"; ticket: number; volume: string }
  | { kind: "pending"; ticket: number; price: string; sl: string; tp: string; stoplimit: string };

/** 0 = "none" in MT5 → empty input. */
const lvl = (v: number | null | undefined) => (v ? String(v) : "");

function NumField({ label, value, onChange }: {
  label: string; value: string; onChange: (v: string) => void;
}) {
  return (
    <label className="flex items-center gap-1">
      <span className="text-muted-foreground">{label}</span>
      <Input type="number" step="any" inputMode="decimal" className="h-7 w-28 text-xs"
             value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** Live holdings of one node, straight from its heartbeat detail, with manual
 *  order actions on non-root nodes — executed by the node's own daemon
 *  process. null positions = terminal unreadable (NOT flat) — say so instead
 *  of "no positions". */
export function PositionsPanel({ comp, nodeId, nodeName, isRoot, childCount }: {
  comp: Component | undefined; nodeId: number; nodeName: string;
  isRoot: boolean; childCount: number;
}) {
  const qc = useQueryClient();
  const [editor, setEditor] = useState<Editor | null>(null);
  const [busyTicket, setBusyTicket] = useState<number | null>(null);
  const [outcome, setOutcome] = useState<{ ticket: number; ok: boolean; text: string } | null>(null);

  if (!comp) {
    return <p className="text-xs text-muted-foreground border rounded-lg p-3">
      No heartbeat from this node&apos;s process yet — daemon not running?
    </p>;
  }
  const d = comp.detail as CopierComponentDetail | null;
  const positions = d?.positions;
  const pendings = d?.pendings;
  const canAct = !isRoot && !comp.stale;
  const busy = busyTicket !== null;
  const cascadeNote = childCount > 0
    ? `Its ${childCount} sub-account(s) follow this change while the copier is armed and they are enabled.`
    : null;

  const send = async (ticket: number, body: OrderActionBody | string, confirmText?: string) => {
    if (typeof body === "string") { setOutcome({ ticket, ok: false, text: body }); return; }
    if (confirmText && !confirm(cascadeNote ? `${confirmText}\n\n${cascadeNote}` : confirmText)) return;
    setBusyTicket(ticket);
    setOutcome(null);
    try {
      const r = await runOrderAction(nodeId, body);
      setOutcome({ ticket, ...r });
      if (r.ok) setEditor(null);
    } catch (e) {
      setOutcome({ ticket, ok: false, text: extractErrorDetail(e) });
    } finally {
      setBusyTicket(null);
      qc.invalidateQueries({ queryKey: ["copier"] });
    }
  };

  const open = (e: Editor) => { setOutcome(null); setEditor(e); };

  const closePosition = (p: CopierLivePosition, volume: string) => {
    const c = buildClose(p.ticket, p.volume, volume);
    if (typeof c === "string") return send(p.ticket, c);
    const lots = c.partial ? `${fmtNum(c.lots, 2)} of ${fmtNum(p.volume, 2)}` : fmtNum(p.volume, 2);
    return send(p.ticket, c.body,
      `Close ${lots} lots ${p.symbol} ${POSITION_TYPE[p.type] ?? p.type} #${p.ticket} on "${nodeName}" at market?`);
  };

  const deletePending = (o: CopierLivePending) =>
    send(o.ticket, { action: "pending_delete", ticket: o.ticket },
      `Delete ${PENDING_TYPE[o.type] ?? o.type} ${o.symbol} ${fmtNum(o.volume, 2)} lots @ ${fmtNum(o.price, 5)} #${o.ticket} on "${nodeName}"?`);

  const actionsCell = (ticket: number, buttons: ReactNode) => (
    <td className="text-right whitespace-nowrap space-x-1 pl-2">
      {busyTicket === ticket ? <span className="text-muted-foreground">sending…</span> : buttons}
    </td>
  );

  return (
    <div className="border rounded-lg p-3 space-y-2 text-xs">
      {comp.stale && (
        <p className="text-amber-600 dark:text-amber-400">
          Daemon down — data as of {new Date(comp.last_beat).toLocaleString()}
          {!isRoot && " · order actions unavailable"}
        </p>
      )}
      {isRoot && (
        <p className="text-muted-foreground">
          Master account — view only. Change its orders in your own terminal; the copier propagates them.
        </p>
      )}
      {!isRoot && cascadeNote && <p className="text-muted-foreground">{cascadeNote}</p>}
      {outcome && (
        <p className={outcome.ok ? "text-green-600 dark:text-green-400" : "text-destructive"}>
          #{outcome.ticket}: {outcome.text}
        </p>
      )}
      {positions == null ? (
        <p className="text-muted-foreground">Terminal not readable (disconnected or wrong login) — positions unknown.</p>
      ) : positions.length === 0 ? (
        <p className="text-muted-foreground">No open positions.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="text-left text-muted-foreground">
              <tr><th className="py-1">Ticket</th><th>Symbol</th><th>Dir</th><th>Lots</th>
                  <th>Open</th><th>Now</th><th>SL</th><th>TP</th><th className="text-right">P/L</th>
                  {!isRoot && <th />}</tr>
            </thead>
            <tbody>
              {positions.map((p) => (
                <Fragment key={p.ticket}>
                  <tr className="border-t">
                    <td className="py-1">{p.ticket}</td>
                    <td className="font-medium">{p.symbol}</td>
                    <td className={p.type === 0 ? "text-green-500" : "text-red-500"}>
                      {POSITION_TYPE[p.type] ?? p.type}
                    </td>
                    <td>{fmtNum(p.volume, 2)}</td>
                    <td>{fmtNum(p.price_open, 5)}</td>
                    <td>{fmtNum(p.price_current, 5)}</td>
                    <td>{p.sl ? fmtNum(p.sl, 5) : "—"}</td>
                    <td>{p.tp ? fmtNum(p.tp, 5) : "—"}</td>
                    <td className={`text-right ${(p.profit ?? 0) < 0 ? "text-red-500" : "text-green-500"}`}>
                      {fmtNum(p.profit, 2)}
                    </td>
                    {!isRoot && actionsCell(p.ticket, <>
                      <Button size="xs" variant="outline" disabled={!canAct || busy}
                              onClick={() => open({ kind: "sltp", ticket: p.ticket, sl: lvl(p.sl), tp: lvl(p.tp) })}>
                        SL/TP
                      </Button>
                      <Button size="xs" variant="outline" disabled={!canAct || busy}
                              onClick={() => open({ kind: "close", ticket: p.ticket, volume: String(p.volume) })}>
                        Close
                      </Button>
                    </>)}
                  </tr>
                  {editor?.ticket === p.ticket && editor.kind === "sltp" && (
                    <tr><td colSpan={10} className="pb-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <NumField label="SL" value={editor.sl} onChange={(v) => setEditor({ ...editor, sl: v })} />
                        <NumField label="TP" value={editor.tp} onChange={(v) => setEditor({ ...editor, tp: v })} />
                        <Button size="xs" disabled={!canAct || busy}
                                onClick={() => send(p.ticket, buildPositionEdit(p.ticket, editor))}>Save</Button>
                        <Button size="xs" variant="outline" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button>
                        <span className="text-muted-foreground">empty = none</span>
                      </div>
                    </td></tr>
                  )}
                  {editor?.ticket === p.ticket && editor.kind === "close" && (
                    <tr><td colSpan={10} className="pb-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <NumField label="Lots" value={editor.volume} onChange={(v) => setEditor({ ...editor, volume: v })} />
                        <Button size="xs" variant="destructive" disabled={!canAct || busy}
                                onClick={() => closePosition(p, editor.volume)}>Close at market</Button>
                        <Button size="xs" variant="outline" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button>
                        <span className="text-muted-foreground">less than {fmtNum(p.volume, 2)} = partial close</span>
                      </div>
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pendings != null && pendings.length > 0 && (
        <>
          <p className="font-medium">Pending orders ({pendings.length})</p>
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="text-left text-muted-foreground">
                <tr><th className="py-1">Ticket</th><th>Symbol</th><th>Type</th><th>Lots</th>
                    <th>Price</th><th>SL</th><th>TP</th>{!isRoot && <th />}</tr>
              </thead>
              <tbody>
                {pendings.map((o) => (
                  <Fragment key={o.ticket}>
                    <tr className="border-t">
                      <td className="py-1">{o.ticket}</td>
                      <td className="font-medium">{o.symbol}</td>
                      <td>{PENDING_TYPE[o.type] ?? o.type}</td>
                      <td>{fmtNum(o.volume, 2)}</td>
                      <td>
                        {isStopLimit(o.type) && o.stoplimit
                          ? `${fmtNum(o.price, 5)} → ${fmtNum(o.stoplimit, 5)}`
                          : fmtNum(o.price, 5)}
                      </td>
                      <td>{o.sl ? fmtNum(o.sl, 5) : "—"}</td>
                      <td>{o.tp ? fmtNum(o.tp, 5) : "—"}</td>
                      {!isRoot && actionsCell(o.ticket, <>
                        <Button size="xs" variant="outline" disabled={!canAct || busy}
                                onClick={() => open({ kind: "pending", ticket: o.ticket, price: String(o.price),
                                                      sl: lvl(o.sl), tp: lvl(o.tp), stoplimit: lvl(o.stoplimit) })}>
                          Edit
                        </Button>
                        <Button size="xs" variant="destructive" disabled={!canAct || busy}
                                onClick={() => deletePending(o)}>
                          Delete
                        </Button>
                      </>)}
                    </tr>
                    {editor?.ticket === o.ticket && editor.kind === "pending" && (
                      <tr><td colSpan={8} className="pb-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <NumField label={isStopLimit(o.type) ? "Stop" : "Price"} value={editor.price}
                                    onChange={(v) => setEditor({ ...editor, price: v })} />
                          {isStopLimit(o.type) && (
                            <NumField label="Limit" value={editor.stoplimit}
                                      onChange={(v) => setEditor({ ...editor, stoplimit: v })} />
                          )}
                          <NumField label="SL" value={editor.sl} onChange={(v) => setEditor({ ...editor, sl: v })} />
                          <NumField label="TP" value={editor.tp} onChange={(v) => setEditor({ ...editor, tp: v })} />
                          <Button size="xs" disabled={!canAct || busy}
                                  onClick={() => send(o.ticket, buildPendingEdit(o.ticket, o.type, editor))}>Save</Button>
                          <Button size="xs" variant="outline" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button>
                          <span className="text-muted-foreground">empty SL/TP = none</span>
                        </div>
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
```

- [ ] **Step 2: Wire `page.tsx`**

- Delete from `page.tsx`: `extractErrorDetail` (lines 25-29), `runCopierCommand` (56-69), `POSITION_TYPE` / `PENDING_TYPE` (71-75), `fmtNum` (77-79), and the whole old `PositionsPanel` (249-329, incl. its doc comment).
- Add imports after the `@/components/ui/switch` import:
```tsx
import { POSITION_TYPE, extractErrorDetail, fmtNum, runCopierCommand } from "./shared";
import { PositionsPanel } from "./PositionsPanel";
```
- In `NodeRow` replace `<PositionsPanel comp={comp} />` with:
```tsx
            <PositionsPanel comp={comp} nodeId={node.id} nodeName={node.name}
                            isRoot={node.parent_id === null} childCount={kids.length} />
```
- Keep the `@/lib/queries` import list; remove any name ESLint reports as unused.

- [ ] **Step 3: Type-check, lint, re-run the helper tests**

Run: `cd frontend && npx tsc --noEmit && npx eslint app/admin/copier __tests__/copierOrderActions.test.ts && npx jest __tests__/copierOrderActions.test.ts`
Expected: no tsc errors, no ESLint errors, jest PASS.

---

### Task 9: Docs + full focused verification

**Files:**
- Modify: `CLAUDE.md` (Copier section)

- [ ] **Step 1: CLAUDE.md** — in the `#### Copier` block, after the sentence ending `... _handle_open fills a missed row in place instead of skipping it (spec: ...missed-panel-live-positions-design.md).` insert:

```
  Manual order management (admin Positions panel, per non-root node): modify/
  delete pendings, modify SL/TP and (partially) close positions via an
  `order_action` command that the node's OWN process executes
  (`copier/manual.py`, 1 s command tick, `ORDER_ACTION_TTL_S` = 15 s — an
  older command expires unexecuted). Root = view-only (router 400 + daemon
  guard), netting refused. A copy closed/deleted by hand becomes `dismissed`
  (exempt from Missed, never re-copied); a manual edit is overwritten by the
  master's next change; a change on an intermediate node cascades via its
  watcher. Every action is audited in copier_log as `manual_<action>` with
  `by` = admin id (spec:
  docs/superpowers/specs/2026-09-25-copier-manual-order-management-design.md).
```

- [ ] **Step 2: Full copier backend suite (focused scope)**

Run: `cd backend && python -m pytest tests/test_copier_*.py -q -p no:cacheprovider`
Expected: all PASS (baseline was 239 + the new tests).

- [ ] **Step 3: Frontend checks**

Run: `cd frontend && npx tsc --noEmit && npx eslint app/admin/copier __tests__/copierOrderActions.test.ts && npx jest __tests__/copierOrderActions.test.ts`
Expected: clean.

- [ ] **Step 4: Browser check** — start `backend` + `frontend` (preview_start). Seed the dev DB with a root + child `CopierNode`, fresh `copier_status` rows (`node_<id>` with positions + pendings incl. a stop-limit, `supervisor`), open `/admin/copier` as an admin, open the child's panel: verify action buttons, editors prefill, confirm texts, the root's view-only note, no console errors; clicking Save with the daemon absent must end in the "expired / not executed" line after ~20 s. Remove the seeded rows afterwards.

- [ ] **Step 5: Hand-off** — report results; the owner decides on the commit (house rule) and on the stand checklist from the spec (needs live terminals).
