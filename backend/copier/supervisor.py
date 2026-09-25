"""Copier daemon supervisor: spawns/monitors one `run_node` process per
CopierNode, wired along tree edges (one inbound mp.Queue per node, fanned
out to each node's children), restarts wedged children (staleness watchdog +
per-terminal force-kill), prunes the log. Runs in the interactive desktop
session (MT5 requirement) — started by copier.bat, NOT from the FastAPI
lifespan."""
import json
import logging
import multiprocessing as mp
import time
from datetime import datetime, timedelta, timezone

from ..config import settings
from ..database import SessionLocal
from ..models import CopierCommand, CopierLog, CopierNode, CopierStatus
from .dblog import beat, notify_admin
from .node import run_node
from .terminal import kill_terminal

logger = logging.getLogger(__name__)

STALE_AFTER_S = 30.0
CYCLE_S = 3.0
BACKOFF_START_S, BACKOFF_MAX_S = 5.0, 60.0
# Staleness is judged only after this long since the child's process.start():
# above ensure_ready's cold-recovery worst case (~90s: kill + 2x30s init
# attempts + sleeps), so a fresh child always gets a real chance to beat.
STARTUP_GRACE_S = 120.0


def is_stale(last_beat, now: datetime, threshold_s: float = STALE_AFTER_S) -> bool:
    if last_beat is None:
        return True
    if last_beat.tzinfo is None:                 # SQLite: naive UTC
        last_beat = last_beat.replace(tzinfo=timezone.utc)
    return (now - last_beat).total_seconds() > threshold_s


def prune_log(db, keep_days: int = 90) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    n = db.query(CopierLog).filter(CopierLog.created_at < cutoff).delete()
    # Command rows are write-once history too, and every node process scans
    # the table for pending rows once a second — keep it bounded.
    db.query(CopierCommand).filter(CopierCommand.created_at < cutoff).delete()
    db.commit()
    return n


def escalate_backoff(current: float) -> float:
    """Double the backoff up to the cap — used when a spawned child has died."""
    return min(current * 2, BACKOFF_MAX_S)


def past_startup_grace(spawned_at, now_mono: float,
                       grace: float = STARTUP_GRACE_S) -> bool:
    """May the staleness watchdog judge this child yet?

    Guards the cross-incarnation trap: right after a daemon restart the
    copier_status row still holds the PREVIOUS incarnation's last_beat, so a
    freshly-spawned child looks stale ~3s after spawn and gets its terminal
    killed before its cold ensure_ready could possibly beat — a permanent
    kill/relogin storm. None = this supervisor never started the child ->
    never past grace."""
    if spawned_at is None:
        return False
    return now_mono - spawned_at > grace


def build_edges(nodes) -> dict:
    """parent_id -> [child ids] (root's parent_id is None)."""
    edges: dict = {}
    for n in nodes:
        edges.setdefault(n.parent_id, []).append(n.id)
    for k in edges:
        edges[k].sort()
    return edges


def node_respawn_reason(spawned_parent, current_parent, spawned_conn, current_conn,
                        spawned_children, current_children) -> str | None:
    """A node process froze its (parent, connection, child-id set) at spawn
    (multiprocessing copies args). Any drift needs a respawn: parent change ->
    wrong inbound queue; connection change -> wrong account; child-set change ->
    its watcher-half fans out to a frozen queue set (a new child never receives)."""
    if tuple(spawned_conn) != tuple(current_conn):
        return "connection changed"
    if spawned_parent != current_parent:
        return "parent changed"
    if set(spawned_children) != set(current_children):
        return "child set changed"
    return None


def wire_node(node, edges, queues) -> tuple:
    """(inbound, child_map) for one node. Root (parent_id None) has no inbound;
    child_map targets each child's inbound queue. All queues are created before
    this is called, so a parent never references a missing child queue."""
    inbound = queues[node.id] if node.parent_id is not None else None
    child_map = {cid: queues[cid] for cid in edges.get(node.id, [])}
    return inbound, child_map


class _Child:
    def __init__(self, component, target, args, terminal_path, conn):
        self.component = component
        self.target = target
        self.args = args
        # Watchdog kill target — refreshed from the current DB row every cycle
        # so kill_terminal never aims at a stale path.
        self.terminal_path = terminal_path
        self.conn = conn                     # (terminal_path, login, server) at spawn
        self.spawned_parent = None           # parent_id at spawn (tree-edge drift check)
        self.spawned_children = set()        # child-id set at spawn (tree-edge drift check)
        self.process: mp.Process | None = None
        self.spawned_at: float | None = None  # monotonic time of last process.start()
        self.backoff = BACKOFF_START_S
        self.next_start = 0.0

    def alive(self) -> bool:
        return self.process is not None and self.process.is_alive()


def main() -> None:
    if not settings.COPIER_ENABLED:
        logger.warning("COPIER_ENABLED is off — daemon exits")
        return
    ctx = mp.get_context("spawn")
    stop_event = ctx.Event()
    queues: dict[int, mp.Queue] = {}
    children: dict[str, _Child] = {}
    db = SessionLocal()
    last_prune = 0.0
    try:
        while True:
            try:
                now_mono = time.monotonic()
                now_utc = datetime.now(timezone.utc)
                db.expire_all()

                nodes = db.query(CopierNode).all()
                edges = build_edges(nodes)
                live_ids = {n.id for n in nodes}
                for n in nodes:                       # one inbound queue per node, ALL created
                    queues.setdefault(n.id, ctx.Queue())   # before any child_map is built (no race)
                for dead in [q for q in list(queues) if q not in live_ids]:
                    queues.pop(dead, None)

                # Desired children: one node_<id> per CopierNode row, wired
                # along the tree edges built above.
                desired: dict[str, _Child] = {}
                for n in nodes:
                    comp = f"node_{n.id}"
                    conn = (n.terminal_path, n.login, n.server)
                    inbound, child_map = wire_node(n, edges, queues)
                    child_ids = set(edges.get(n.id, []))
                    child = children.get(comp)
                    if child is not None:
                        # A running node must be retired (so it respawns fresh
                        # this cycle) when its FROZEN spawn-time config went
                        # stale — see node_respawn_reason.
                        reason = node_respawn_reason(child.spawned_parent, n.parent_id,
                                                     child.conn, conn,
                                                     child.spawned_children, child_ids)
                        if reason:
                            logger.info("[%s] %s — respawning", comp, reason)
                            if child.alive():
                                child.process.terminate()
                            children.pop(comp, None)
                            child = None
                    if child is None:
                        child = _Child(comp, run_node, (n.id, inbound, child_map, stop_event),
                                       n.terminal_path, conn)
                        child.spawned_parent = n.parent_id
                        child.spawned_children = child_ids
                    else:
                        child.terminal_path = n.terminal_path      # keep the watchdog kill target live
                    desired[comp] = child

                # Retire children for deleted nodes.
                for comp, child in list(children.items()):
                    if comp not in desired:
                        if child.alive():
                            child.process.terminate()
                        children.pop(comp)

                # (Re)spawn.
                for comp, child in desired.items():
                    children[comp] = child
                    if child.alive():
                        status = db.query(CopierStatus).filter_by(component=comp).first()
                        # Judge staleness only past the startup grace: right after
                        # a daemon restart the status row is the PREVIOUS
                        # incarnation's leftover, so a fresh child would look
                        # stale at t≈3s and be killed before its cold recovery
                        # could ever beat — a permanent kill/relogin storm.
                        if (status and past_startup_grace(child.spawned_at, now_mono)
                                and is_stale(status.last_beat, now_utc)):
                            logger.error("[%s] heartbeat stale — killing child + terminal", comp)
                            child.process.terminate()
                            kill_terminal(child.terminal_path)
                            child.backoff = min(child.backoff * 2, BACKOFF_MAX_S)
                            child.next_start = now_mono + child.backoff
                        else:
                            child.backoff = BACKOFF_START_S   # healthy — reset backoff
                        continue
                    if now_mono < child.next_start:
                        continue
                    if child.process is not None:   # previously spawned, has since died
                        child.backoff = escalate_backoff(child.backoff)
                    logger.info("[%s] spawning", comp)
                    child.process = ctx.Process(target=child.target, args=child.args,
                                                name=comp, daemon=False)
                    child.process.start()
                    child.spawned_at = now_mono   # grace anchor for the staleness watchdog
                    child.next_start = now_mono + child.backoff

                if now_mono - last_prune > 24 * 3600:
                    prune_log(db)
                    last_prune = now_mono

                beat(db, "supervisor", state="ok",
                     detail=json.dumps({"children": {c: ch.alive() for c, ch in children.items()}}))
            except Exception:
                logger.exception("supervisor cycle failed; will retry next cycle")
                notify_admin("supervisor_cycle_error", "supervisor cycle raised; see logs")
                try:
                    db.rollback()
                except Exception:
                    pass
            time.sleep(CYCLE_S)
    except KeyboardInterrupt:
        logger.info("supervisor stopping...")
    finally:
        stop_event.set()
        for child in children.values():
            if child.alive():
                child.process.join(timeout=10)
                if child.alive():
                    child.process.terminate()
        beat(db, "supervisor", state="stopped")
        db.close()
