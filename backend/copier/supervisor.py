"""Copier daemon supervisor: spawns/monitors the watcher and one executor per
slave, restarts wedged children (staleness watchdog + per-terminal force-kill),
prunes the log. Runs in the interactive desktop session (MT5 requirement) —
started by copier.bat, NOT from the FastAPI lifespan."""
import json
import logging
import multiprocessing as mp
import time
from datetime import datetime, timedelta, timezone

from ..config import settings
from ..database import SessionLocal
from ..models import CopierLog, CopierMaster, CopierSlave, CopierStatus
from .dblog import beat, notify_admin
from .executor import run_executor
from .terminal import kill_terminal
from .watcher import run_watcher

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
    db.commit()
    return n


def escalate_backoff(current: float) -> float:
    """Double the backoff up to the cap — used when a spawned child has died."""
    return min(current * 2, BACKOFF_MAX_S)


def watcher_needs_respawn(spawned_ids, current_ids) -> bool:
    """The watcher is spawned with a FROZEN snapshot of the slave-queue set
    (multiprocessing spawn copies its args). If slaves were added/removed since,
    it must be respawned — otherwise a slave added at runtime silently never
    receives events (its executor runs but the watcher fans out to a stale set)."""
    return set(spawned_ids) != set(current_ids)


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


def connection_changed(spawned_tuple, current_tuple) -> bool:
    """True when the (terminal_path, login, server) a child was spawned with no
    longer matches the current DB row. Children read their connection config
    from the DB once, at process start — an admin edit reaches the running
    daemon only through a retire+respawn, otherwise it silently keeps
    mirroring/trading the OLD account."""
    return tuple(spawned_tuple) != tuple(current_tuple)


class _Child:
    def __init__(self, component, target, args, terminal_path, conn):
        self.component = component
        self.target = target
        self.args = args
        # Watchdog kill target — refreshed from the current DB row every cycle
        # so kill_terminal never aims at a stale path.
        self.terminal_path = terminal_path
        self.conn = conn                     # (terminal_path, login, server) at spawn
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
    watcher_queue_ids: set[int] = set()   # slave-queue set the live watcher was spawned with
    db = SessionLocal()
    last_prune = 0.0
    try:
        while True:
            try:
                now_mono = time.monotonic()
                now_utc = datetime.now(timezone.utc)
                db.expire_all()

                master = db.query(CopierMaster).first()
                slaves = db.query(CopierSlave).all()

                # Desired children: watcher (когда мастер настроен) + slave_<id>.
                desired: dict[str, _Child] = {}
                if master:
                    master_conn = (master.terminal_path, master.login, master.server)
                    for s in slaves:
                        if s.id not in queues:
                            queues[s.id] = ctx.Queue()
                    # Drop queues for deleted slaves so the watcher stops targeting them.
                    live_ids = {s.id for s in slaves}
                    for sid in [q for q in queues if q not in live_ids]:
                        queues.pop(sid, None)
                    # A running watcher must be retired (so it respawns fresh this
                    # cycle) when its FROZEN spawn-time config went stale: the
                    # slave-queue set changed (a runtime-added slave never receives
                    # events) or the master connection was edited (it keeps
                    # mirroring the OLD account — children read config only at
                    # process start).
                    wc = children.get("watcher")
                    if wc is not None:
                        reason = None
                        if watcher_needs_respawn(watcher_queue_ids, queues):
                            reason = "slave set changed"
                        elif connection_changed(wc.conn, master_conn):
                            reason = "master connection changed"
                        if reason:
                            logger.info("%s — respawning watcher", reason)
                            if wc.alive():
                                wc.process.terminate()
                            children.pop("watcher", None)
                    # Executors first so the watcher's queues dict is complete.
                    for s in slaves:
                        comp = f"slave_{s.id}"
                        slave_conn = (s.terminal_path, s.login, s.server)
                        child = children.get(comp)
                        if child is not None and connection_changed(child.conn, slave_conn):
                            logger.info("[%s] connection changed — respawning executor", comp)
                            if child.alive():
                                child.process.terminate()
                            children.pop(comp, None)
                            child = None
                        if child is None:
                            child = _Child(comp, run_executor,
                                           (s.id, queues[s.id], stop_event),
                                           s.terminal_path, slave_conn)
                        else:
                            child.terminal_path = s.terminal_path   # keep watchdog kill target live
                        desired[comp] = child
                    if "watcher" not in children:
                        watcher_queue_ids = set(queues)   # snapshot we're about to spawn with
                    wchild = children.get("watcher")
                    if wchild is None:
                        wchild = _Child("watcher", run_watcher,
                                        (stop_event, {sid: q for sid, q in queues.items()}),
                                        master.terminal_path, master_conn)
                    else:
                        wchild.terminal_path = master.terminal_path   # keep watchdog kill target live
                    desired["watcher"] = wchild

                # Retire children for deleted slaves.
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
