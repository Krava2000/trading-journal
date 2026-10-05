"""One process per node. Runs the watcher-half (poll own terminal -> diff ->
fan out to children) and/or the executor-half (drain parent's queue -> apply
to own terminal). Root = watcher-half only (investor pw). Leaf = executor-half
only. Intermediate = both, one terminal, one loop."""
import json
import logging
import queue as queue_mod
import time

from ..database import SessionLocal
from ..models import CopierControl, CopierNode
from .debounce import Debouncer
from .diff import diff_snapshots
from .dblog import beat, log_event, notify_admin
from .events import Snapshot, snapshot_from_mt5
from .executor import handle_event, process_commands, reconcile_node_positions
from .reconcile import reconcile_children, scan_missed
from .terminal import ensure_ready

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 0.3
CONFIG_REFRESH_S = 3.0
HOUSE_S = 3.0
RECONCILE_S = 30.0
MISSED_SCAN_S = 30.0              # parent-side divergence scan cadence
MISSED_MIN_AGE_S = 60.0           # ticket must be seen this long before 'missed'
DISCONNECT_REARM_S = 90.0
WEDGE_RECOVER_S = 60.0            # re-run ensure_ready after this long unreadable (I1)
COMMAND_POLL_S = 1.0              # admin commands (manual order actions want ~1 s)
_MODIFY_KINDS = {"position_modified", "pending_modified"}
_VOLUME_KINDS = {"position_opened", "pending_placed", "pending_filled"}
_TERMINAL_KINDS = {"position_closed", "pending_deleted", "pending_filled"}
_QUOTE_KINDS = {"pending_placed", "pending_modified"}


class NodeState:
    def __init__(self):
        self.prev: Snapshot | None = None
        self.debouncer = Debouncer(window_s=0.5)
        self.disconnect_since: float | None = None
        # Divergence-scan bookkeeping: first-seen is MONOTONIC (broker server
        # clocks are unreliable — UTC+2/3 offsets would defeat a wall-clock
        # age gate). Reset on restart — harmless, the startup reconcile runs
        # with every ticket eligible anyway.
        self.missed_first_seen: dict[int, float] = {}
        self.last_missed_scan: float = 0.0
        # Self-heal bookkeeping (see recovery_due). session_lost_since is
        # stamped by the heartbeat on EVERY node: monotonic time
        # terminal_info() first came back None, i.e. this process's MT5 IPC
        # session is gone because the terminal process restarted under it
        # (LiveUpdate, crash, closed by hand). disconnect_since alone exists
        # only on a node with children, so a leaf never re-attached
        # (prod 2026-10-04: an MT5 update left the slave on a dead session).
        self.session_lost_since: float | None = None
        self.recovery_anchor: float | None = None


def _unreadable_since(state: NodeState) -> float | None:
    marks = [m for m in (state.disconnect_since, state.session_lost_since) if m is not None]
    return min(marks) if marks else None


def recovery_due(state: NodeState, now: float) -> bool:
    """Self-heal gate (review I1): True at most once per WEDGE_RECOVER_S window
    while the terminal stays unreadable; the caller then re-runs ensure_ready,
    which re-attaches and kills/relaunches only a terminal still not ready.
    An unreadable node keeps a FRESH 'error' heartbeat, so the supervisor
    watchdog never fires — without this it stays dark until a human restarts
    the daemon. Marks, earliest wins:
    - disconnect_since: watch_step's snapshot unreadable (node with children);
    - session_lost_since: the IPC session itself is gone (any node). A leaf
      merely offline from its broker keeps its session and is left to
      reconnect by itself — ensure_ready would kill it (FTMO's daily rollover
      alone is ~70 s offline)."""
    since = _unreadable_since(state)
    if since is None:
        state.recovery_anchor = None
        return False
    if state.recovery_anchor is None:
        state.recovery_anchor = since
    if now - state.recovery_anchor < WEDGE_RECOVER_S:
        return False
    state.recovery_anchor = now                  # one attempt per window
    return True


def is_armed(db, node: CopierNode) -> bool:
    ctrl = db.get(CopierControl, 1)
    return bool(ctrl and ctrl.armed and node.enabled)


def flush_queue(q) -> int:
    n = 0
    while True:
        try:
            q.get_nowait(); n += 1
        except queue_mod.Empty:
            return n


def _root_write_capable(mt5, node) -> bool:
    """Best-effort read-only guarantee for a ROOT (review I6): an investor
    (read-only) login reports trading disabled at the account level. Conservative
    — only report write-capable on a POSITIVE signal (`account_info().trade_allowed
    is True`), never block a root on an ambiguous/None read. Known limitation: a
    trade-pw root with AutoTrading OFF reads trade_allowed=False (false negative);
    documented residual risk in the runbook/UI."""
    ai = mt5.account_info()
    return getattr(ai, "trade_allowed", None) is True


def execute_drain(mt5, db, node, inbound, armed, max_batch=64, _handle=handle_event) -> None:
    """Drain up to max_batch events non-blocking so the watcher-half is never
    starved. Apply only when armed; otherwise discard (matches the old executor's
    `queue.get` then `if not enabled: continue`) so the queue cannot grow."""
    if inbound is None:
        return
    for _ in range(max_batch):
        try:
            ev = inbound.get_nowait()
        except queue_mod.Empty:
            return
        if armed:
            _handle(mt5, db, node, ev)
            # pending_filled can block up to FILL_GRACE_S (~3s) in its
            # observe-only grace poll. Cap ONE such event per cycle so several
            # queued fills can't stack past the supervisor's 30s staleness
            # kill between heartbeats (review I2; the forced market entry
            # itself was removed by design — see _handle_pending_filled).
            if getattr(ev, "kind", None) == "pending_filled":
                return


def _live_state(mt5, expected_login: int) -> dict | None:
    """Positions/pendings for the heartbeat detail (admin 'Positions' view).
    Same guards as snapshot_from_mt5: connected + expected login, and any
    unreadable list aborts. None means "unknown right now" — NEVER an empty
    list (empty = genuinely flat; the distinction is the classic copier
    disaster)."""
    ti = mt5.terminal_info()
    if not ti or not ti.connected:
        return None
    ai = mt5.account_info()
    if not ai or ai.login != expected_login:
        return None
    positions = mt5.positions_get()
    orders = mt5.orders_get()
    if positions is None or orders is None:
        return None
    return {
        "positions": [{
            "ticket": p.ticket, "symbol": p.symbol, "type": p.type,
            "volume": p.volume, "price_open": p.price_open,
            "price_current": getattr(p, "price_current", None),
            "sl": p.sl, "tp": p.tp, "profit": getattr(p, "profit", None),
        } for p in positions],
        # Real pending types only (2..7) — orders_get() also returns in-flight
        # market orders for the instant they await execution.
        "pendings": [{
            "ticket": o.ticket, "symbol": o.symbol, "type": o.type,
            "volume": o.volume_current, "price": o.price_open,
            "sl": o.sl, "tp": o.tp, "stoplimit": o.price_stoplimit,
        } for o in orders if 2 <= o.type <= 7],
    }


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


def _all_child_ids(db, node_id: int) -> list[int]:
    return [r.id for r in db.query(CopierNode).filter_by(parent_id=node_id).all()]


def _enabled_child_ids(db, node_id: int) -> list[int]:
    return [r.id for r in db.query(CopierNode).filter_by(parent_id=node_id, enabled=True).all()]


def watch_step(mt5, db, node, state: NodeState, child_queues: dict, now: float) -> None:
    """Watcher-half: mirror THIS node's terminal to its children. Only called
    when the node has children AND is armed (caller gates)."""
    snap = snapshot_from_mt5(mt5, node.login)
    if snap is None:
        if state.disconnect_since is None:
            state.disconnect_since = now
        return
    if state.disconnect_since is not None:
        gap = now - state.disconnect_since
        state.disconnect_since = None
        if gap > DISCONNECT_REARM_S:
            state.prev = None
            state.debouncer.clear()
            logger.warning("[node %s] reconnected after %.0fs — re-arming (reconcile, no replay)",
                           node.id, gap)
    if state.prev is None:
        reconcile_children(db, snap, node.id, _all_child_ids(db, node.id),
                           _enabled_child_ids(db, node.id))
        state.prev = snap
        # The startup reconcile just handled every current ticket with age 0 —
        # anchor the periodic scan so it doesn't immediately re-run, and count
        # ticket ages from here.
        state.last_missed_scan = now
        state.missed_first_seen = {t: now for t in snap.positions}
        return
    out = []
    for ev in diff_snapshots(state.prev, snap):
        if ev.kind in _MODIFY_KINDS:
            state.debouncer.push(ev, now)
        else:
            if ev.kind in _TERMINAL_KINDS:
                state.debouncer.drop(ev.ticket)
            out.append(ev)
    out.extend(state.debouncer.due(now))
    state.prev = snap
    for ev in out:
        try:
            if ev.kind in _VOLUME_KINDS:
                si = mt5.symbol_info(ev.symbol)
                contract = getattr(si, "trade_contract_size", None)
                ev.data["master_contract"] = contract if (contract and contract > 0) else None
            if ev.kind in _QUOTE_KINDS:
                # Attach the parent quote for the executor-side normalizer.
                # Unconditional: one event object fans out to every child and
                # the watcher cannot know which children flagged the symbol.
                tick = mt5.symbol_info_tick(ev.symbol)
                bid = getattr(tick, "bid", 0) or 0
                ask = getattr(tick, "ask", 0) or 0
                if bid > 0 and ask > 0:
                    ev.data["master_bid"], ev.data["master_ask"] = bid, ask
            log_event(db, ev.kind, parent_ticket=ev.ticket, node_id=node.id,
                      symbol=ev.symbol, request=json.dumps(ev.data))
            for q in child_queues.values():
                q.put(ev)
        except Exception:
            logger.exception("[node %s] fan-out failed for %s ticket %s",
                             node.id, ev.kind, ev.ticket)
    # Periodic divergence scan (missed panel): a master position with no live
    # copy on an enabled child. Age-gated by first-seen so an in-flight open
    # (event emitted above, child not applied yet) never surfaces as a
    # transient missed row.
    if now - state.last_missed_scan >= MISSED_SCAN_S:
        state.last_missed_scan = now
        for t in snap.positions:
            state.missed_first_seen.setdefault(t, now)
        for t in [t for t in state.missed_first_seen if t not in snap.positions]:
            del state.missed_first_seen[t]
        eligible = {t for t, first in state.missed_first_seen.items()
                    if now - first >= MISSED_MIN_AGE_S}
        try:
            scan_missed(db, snap, _all_child_ids(db, node.id),
                        _enabled_child_ids(db, node.id), eligible)
        except Exception:
            db.rollback()
            logger.exception("[node %s] missed scan failed", node.id)


def run_node(node_id: int, inbound, child_queues: dict, stop_event) -> None:
    import MetaTrader5 as mt5
    db = SessionLocal()
    component = f"node_{node_id}"
    try:
        node = db.get(CopierNode, node_id)
        if not node:
            return
        is_root = node.parent_id is None
        if not ensure_ready(mt5, node.terminal_path, node.login, node.password,
                            node.server, node.name):
            beat(db, component, state="error", detail=json.dumps({"error": "terminal not ready"}))
            return
        # I6 is an ADVISORY, not a hard block: a root runs the watcher-half ONLY
        # (no executor-half — inbound is None), so the copier never sends an order
        # on a root regardless of its password, and a read-only watcher works with
        # an investor OR a trade login. The probe is also account-level
        # (account_info().trade_allowed is True for any tradeable account, even
        # under a legit investor login), so refusing to run false-positives and
        # blocks valid roots. Surface a recommendation; keep running.
        root_advisory = bool(is_root and _root_write_capable(mt5, node))
        if root_advisory:
            logger.warning("[%s] root terminal reports trade-capable — recommend an investor "
                           "(read-only) password for the source (advisory only; the copier "
                           "never trades a root)", node.name)
        # Non-root capability + hedging checks (executor-half will write here).
        if not is_root:
            ai = mt5.account_info()
            hedging = bool(ai) and getattr(ai, "margin_mode", None) == 2
            node.margin_mode = "hedging" if hedging else "netting"
            db.commit()
            if not hedging:
                _drain_discard_forever(db, component, inbound, stop_event)
                return
            # Startup node-side reconcile clears phantom rows (M9).
            try:
                reconcile_node_positions(mt5, db, node)
            except Exception:
                db.rollback(); logger.exception("[%s] startup reconcile failed", node.name)
        # Startup queue flush: no stale replay of events queued while down (I7).
        if inbound is not None:
            _discarded = flush_queue(inbound)
            if _discarded:
                log_event(db, "startup_flush_discarded", node_id=node.id,
                          error=f"{_discarded} queued parent event(s) discarded on (re)start; this "
                                f"node may have diverged from its parent (a close during the outage is "
                                f"dropped, leaving a position open). Heal: global Disarm then Arm — the "
                                f"parent's reconcile will orphan any stale row.")
                notify_admin("startup_flush_discarded", f"node={node.name} discarded={_discarded}")

        state = NodeState()
        last_house = last_reconcile = last_cfg = last_cmd = 0.0
        while not stop_event.is_set():
            now = time.monotonic()
            if now - last_cfg >= CONFIG_REFRESH_S:
                db.expire_all(); node = db.get(CopierNode, node_id); last_cfg = now
            armed = is_armed(db, node)
            # Admin commands on their own ~1 s tick. A handled command forces
            # this pass's heartbeat so the Positions panel shows its effect
            # right away (manual order actions).
            if now - last_cmd >= COMMAND_POLL_S:
                last_cmd = now
                if command_tick(mt5, db, node, child_queues, component):
                    last_house = 0.0
            # Heartbeat FIRST, before the (possibly blocking) executor-half, so a
            # single ~10s fill-sync this cycle cannot delay the beat past the
            # supervisor's 30s staleness kill. `execute_drain` caps fill-syncs to
            # one per cycle (I2); combined, the beat is always <~10s stale.
            if now - last_house >= HOUSE_S:
                ti = mt5.terminal_info()
                connected = bool(ti and ti.connected)
                if ti is not None:
                    state.session_lost_since = None
                elif state.session_lost_since is None:
                    state.session_lost_since = now
                # A responsive-but-wedged terminal (watch_step reads None) is set
                # via state.disconnect_since — surface it as error so the admin
                # page shows the wedge (I1).
                wedged = bool(child_queues) and state.disconnect_since is not None
                live = _live_state(mt5, node.login)
                beat(db, component,
                     state="error" if (not connected or wedged) else ("ok" if node.enabled else "stopped"),
                     detail=json.dumps({"connected": connected, "is_root": is_root,
                                        "enabled": node.enabled, "wedged": wedged,
                                        "root_advisory": root_advisory,
                                        "equity": getattr(mt5.account_info(), "equity", None),
                                        "positions": live["positions"] if live else None,
                                        "pendings": live["pendings"] if live else None}))
                last_house = now
            try:
                execute_drain(mt5, db, node, inbound, armed)     # bounded; ≤1 fill-sync/cycle
                if child_queues:
                    if armed:
                        watch_step(mt5, db, node, state, child_queues, now)
                    elif state.prev is not None:
                        state.prev = None; state.debouncer.clear()   # re-arm via reconcile
            except Exception:
                db.rollback(); logger.exception("[%s] cycle crashed", component)
            # Periodic node-side reconcile (cleanup, ungated).
            if not is_root and now - last_reconcile >= RECONCILE_S:
                try:
                    reconcile_node_positions(mt5, db, node)
                except Exception:
                    db.rollback()
                last_reconcile = now
            # Self-heal (review I1, every node since 2026-10-05) — see recovery_due.
            if recovery_due(state, now):
                logger.warning("[%s] terminal unreadable %.0fs — re-running ensure_ready",
                               component, now - _unreadable_since(state))
                try:
                    ensure_ready(mt5, node.terminal_path, node.login, node.password,
                                 node.server, node.name)
                except Exception:
                    logger.exception("[%s] wedge recovery attempt crashed", component)
            stop_event.wait(POLL_INTERVAL_S)
    finally:
        db.close()
        try:
            mt5.shutdown()
        except Exception:
            pass


def _drain_discard_forever(db, component, inbound, stop_event) -> None:
    last = 0.0
    while not stop_event.is_set():
        if inbound is not None:
            try:
                inbound.get(timeout=1.0)
            except queue_mod.Empty:
                pass
        else:
            stop_event.wait(1.0)
        now = time.monotonic()
        if now - last >= 3.0:
            beat(db, component, state="error", detail=json.dumps({"error": "netting_not_supported"}))
            last = now
