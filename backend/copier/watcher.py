"""Master watcher: poll -> snapshot -> diff -> fan-out to executor queues.

Runs as its own process, pinned to the master terminal (investor password —
read-only). Never trades. All emitted events also land in copier_log with
slave_id=NULL: with zero enabled slaves that IS the observe mode from the
rollout plan (watch the event stream in the admin page before arming
executors)."""
import json
import logging
import time

from ..database import SessionLocal
from ..models import CopierMaster, CopierPositionMap, CopierSlave
from .debounce import Debouncer
from .diff import diff_snapshots
from .dblog import beat, log_event
from .events import Snapshot, snapshot_from_mt5
from .terminal import ensure_ready

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 0.3
CONFIG_REFRESH_S = 3.0
DISCONNECT_REARM_S = 90.0
WEDGE_RECOVER_S = 60.0
_MODIFY_KINDS = {"position_modified", "pending_modified"}
_VOLUME_KINDS = {"position_opened", "pending_placed", "pending_filled"}
# Terminal events for a ticket cancel its held modifies — a debounced SL edit
# must never be released after the close/delete/fill of the same ticket.
_TERMINAL_KINDS = {"position_closed", "pending_deleted", "pending_filled"}


class WatcherState:
    def __init__(self):
        self.prev: Snapshot | None = None
        self.debouncer = Debouncer(window_s=0.5)
        self.disconnect_since: float | None = None


def should_attempt_recovery(disconnect_since: float | None, now: float,
                            threshold: float = WEDGE_RECOVER_S) -> bool:
    """True once the terminal has been unreadable for >= threshold.

    Pure decision for run_watcher's wedge self-heal: a responsive-but-wedged
    terminal (snapshot_from_mt5 -> None every cycle) beats 'error' with a
    fresh timestamp forever, so the supervisor's STALENESS watchdog never
    fires — the watcher must reconnect its own terminal. The caller
    rate-limits by resetting its anchor to `now` after each attempt."""
    return disconnect_since is not None and now - disconnect_since >= threshold


def reconcile(db, snapshot: Snapshot, enabled_slave_ids: list[int]) -> None:
    """Startup / re-enable pass. No events are emitted from this state.
    - master positions with no map row -> 'missed' per enabled slave
    - open map rows whose master ticket is gone -> 'orphan'"""
    open_rows = db.query(CopierPositionMap).filter_by(state="open").all()
    mapped = set()
    for row in open_rows:
        mapped.add((row.master_ticket, row.slave_id, row.kind))
        live = (row.master_ticket in snapshot.positions if row.kind == "position"
                else row.master_ticket in snapshot.pendings)
        if not live:
            row.state = "orphan"
    for ticket, pos in snapshot.positions.items():
        for sid in enabled_slave_ids:
            if (ticket, sid, "position") not in mapped:
                exists = (db.query(CopierPositionMap)
                            .filter_by(master_ticket=ticket, slave_id=sid, kind="position")
                            .first())
                if not exists:
                    db.add(CopierPositionMap(master_ticket=ticket, slave_id=sid,
                                             kind="position", state="missed",
                                             symbol=pos.symbol, master_volume=pos.volume))
    db.commit()


def poll_cycle(mt5, db, state: WatcherState, queues: dict, now: float) -> None:
    master = db.query(CopierMaster).first()
    if not master or not master.enabled:
        state.prev = None      # re-arm: next enable goes through reconciliation
        state.debouncer.clear()  # pre-disable modifies must not leak past re-arm
        state.disconnect_since = None
        beat(db, "watcher", state="stopped", detail=json.dumps({"enabled": False}))
        return

    snap = snapshot_from_mt5(mt5, master.login)
    if snap is None:
        # Disconnected or wrong account: do NOT touch state.prev — an empty
        # read must never become position_closed on the slaves.
        if state.disconnect_since is None:
            state.disconnect_since = now
        beat(db, "watcher", state="error", detail=json.dumps({"connected": False}))
        return
    if state.disconnect_since is not None:
        gap = now - state.disconnect_since
        state.disconnect_since = None
        if gap > DISCONNECT_REARM_S:
            # Long outage: replaying every open the admin made during the gap as
            # live market orders would enter at stale prices. Re-arm so the gap
            # goes through reconciliation (missed/orphan), exactly like a restart.
            state.prev = None
            state.debouncer.clear()
            logger.warning("master reconnected after %.0fs outage — re-arming (reconcile, no replay)", gap)

    if state.prev is None:
        enabled_ids = [s.id for s in db.query(CopierSlave).filter_by(enabled=True).all()]
        reconcile(db, snap, enabled_ids)
        state.prev = snap
        beat(db, "watcher", state="ok",
             detail=json.dumps({"connected": True, "positions": len(snap.positions),
                                "pendings": len(snap.pendings), "reconciled": True}))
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

    # state.prev is already committed: any event this loop fails to deliver is
    # gone forever (the next diff runs against the new prev). Isolate failures
    # per EVENT — one raising enrich/put must not drop the undelivered tail
    # (above all position_closed). Do NOT reorder/retry across cycles instead:
    # a re-emitted partial_close is not idempotent.
    for ev in out:
        try:
            if ev.kind in _VOLUME_KINDS:
                si = mt5.symbol_info(ev.symbol)
                contract = getattr(si, "trade_contract_size", None)
                # No guessing: an unknown/zero contract must NOT default to FX-standard
                # 100k (mis-sizes XAUUSD/indices/crypto ~1000x). Executors treat None
                # as "skip + copy_failed".
                ev.data["master_contract"] = contract if (contract and contract > 0) else None
            log_event(db, ev.kind, master_ticket=ev.ticket, symbol=ev.symbol,
                      request=json.dumps(ev.data))
            for q in queues.values():
                q.put(ev)
        except Exception:
            logger.exception("fan-out failed for %s ticket %s — continuing with remaining events",
                             ev.kind, ev.ticket)

    ai = mt5.account_info()
    beat(db, "watcher", state="ok",
         detail=json.dumps({"connected": True, "positions": len(snap.positions),
                            "pendings": len(snap.pendings),
                            "equity": getattr(ai, "equity", None)}))


def run_watcher(stop_event, queues: dict) -> None:
    """Process entrypoint (spawned by the supervisor)."""
    import MetaTrader5 as mt5
    db = SessionLocal()
    try:
        master = db.query(CopierMaster).first()
        if not master:
            beat(db, "watcher", state="error", detail=json.dumps({"error": "no master configured"}))
            return
        if not ensure_ready(mt5, master.terminal_path, master.login,
                            master.investor_password, master.server, "master"):
            beat(db, "watcher", state="error", detail=json.dumps({"error": "terminal not ready"}))
            return
        state = WatcherState()
        last_config_check = 0.0
        recovery_anchor: float | None = None   # start of the current wedge-recovery window
        while not stop_event.is_set():
            now = time.monotonic()
            if now - last_config_check >= CONFIG_REFRESH_S:
                db.expire_all()    # pick up admin edits (enabled flag, ...)
                last_config_check = now
            try:
                poll_cycle(mt5, db, state, queues, now)
            except Exception:
                logger.exception("watcher poll_cycle crashed")
                db.rollback()
            # Wedge self-heal: after WEDGE_RECOVER_S of unreadable terminal,
            # re-run ensure_ready (incl. its kill+relaunch fallback). The
            # rate-limit anchor — NOT state.disconnect_since — is reset per
            # attempt: the DISCONNECT_REARM_S gap measurement must stay exact,
            # or a >90s wedge with a failed attempt at 60s would dodge the
            # reconcile re-arm and replay stale opens. Beat stays "error"
            # throughout (poll_cycle owns the heartbeat).
            if state.disconnect_since is None:
                recovery_anchor = None
            elif recovery_anchor is None:
                recovery_anchor = state.disconnect_since
            if should_attempt_recovery(recovery_anchor, now, WEDGE_RECOVER_S):
                m = db.query(CopierMaster).first()
                if m and m.enabled:
                    logger.warning("master terminal unreadable for %.0fs — re-running ensure_ready",
                                   now - state.disconnect_since)
                    try:
                        ensure_ready(mt5, m.terminal_path, m.login,
                                     m.investor_password, m.server, "master")
                    except Exception:
                        logger.exception("wedge recovery attempt crashed")
                recovery_anchor = now   # one attempt per window, not every 300ms
            stop_event.wait(POLL_INTERVAL_S)
    finally:
        db.close()
        try:
            mt5.shutdown()
        except Exception:
            pass
