"""Admin-only trade-copier API. Pure DB reads/writes — the daemon does all
MT5 work; this module must never import MetaTrader5."""
import json
import ntpath
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..database import get_db
from ..models import (
    CopierCommand, CopierControl, CopierLog, CopierNode, CopierPositionMap,
    CopierStatus, CopierSymbolMap, User,
)
from ..schemas import (
    CopierArmIn, CopierCommandIn, CopierControlOut, CopierNodeIn,
    CopierNodeOut, CopierNodeUpdate, CopierOrderActionIn, CopierSymbolMapIn,
    CopierTreeNodeOut,
)

router = APIRouter(prefix="/admin/copier", tags=["copier"])

# A component's heartbeat older than this ⇒ its process is considered down.
# The daemon beats every ~3s, so 20s = ~6 missed beats — a real stop, not a blip.
STATUS_STALE_S = 20

# copier_control is a singleton; the row id is pinned so two concurrent
# first-time arm POSTs cannot both insert — the PK collision resolves the
# race and the loser retries as an update.
_CONTROL_ID = 1


def _norm_path(p: str) -> str:
    """Windows-normalize a terminal path for identity comparison:
    `C:\\mt5_copier\\x\\terminal64.exe` and `c:/mt5_copier/x/terminal64.exe`
    are the SAME terminal and must collide. Raw `==` lets a slash/case variant
    bypass the guards -> two processes re-logging one terminal."""
    return ntpath.normcase(ntpath.normpath(p)) if p else p


def _ancestors(db: Session, node_id: int) -> list[CopierNode]:
    """Walk parent chain from node_id upward; returns the list of ancestor rows."""
    out, seen, cur = [], set(), db.get(CopierNode, node_id)
    while cur and cur.parent_id is not None and cur.parent_id not in seen:
        seen.add(cur.parent_id)
        cur = db.get(CopierNode, cur.parent_id)
        if cur:
            out.append(cur)
    return out


def _would_cycle(db: Session, node_id: int, new_parent_id: int) -> bool:
    """True if making new_parent_id the parent of node_id closes a loop:
    node_id itself is new_parent, or node_id is an ancestor of new_parent."""
    if new_parent_id == node_id:
        return True
    cur, seen = db.get(CopierNode, new_parent_id), set()
    while cur is not None and cur.parent_id is not None:
        if cur.parent_id == node_id:
            return True
        if cur.parent_id in seen:
            break
        seen.add(cur.parent_id)
        cur = db.get(CopierNode, cur.parent_id)
    return False


def _validate_identity(db: Session, terminal_path: str, login: int, server: str,
                        parent_id: int | None, exclude_id: int | None) -> None:
    """Carry forward the money-scale guards (review I3): unique terminal_path,
    unique login+server, and account != any ancestor's (self-copy loop)."""
    tp = _norm_path(terminal_path)
    for other in db.query(CopierNode).all():
        if exclude_id is not None and other.id == exclude_id:
            continue
        if tp == _norm_path(other.terminal_path):
            raise HTTPException(400, "terminal_path already used by another node")
        if login == other.login and (server or "") == (other.server or ""):
            raise HTTPException(400, "login+server already used by another node (would double-copy)")
    if parent_id is not None:
        for anc in ([db.get(CopierNode, parent_id)] + _ancestors(db, parent_id)):
            if anc and login == anc.login and (server or "") == (anc.server or ""):
                raise HTTPException(400, "node account must differ from every ancestor (self-copy loop)")


def _node_out(n: CopierNode) -> CopierNodeOut:
    """CopierNodeOut.has_password is computed (not a column) — build it
    explicitly rather than relying on response_model's from_attributes, which
    would AttributeError on a raw ORM row."""
    return CopierNodeOut(
        id=n.id, parent_id=n.parent_id, name=n.name, terminal_path=n.terminal_path,
        login=n.login, server=n.server, risk_pct=n.risk_pct,
        deviation_points=n.deviation_points, enabled=n.enabled,
        auto_close_orphans=n.auto_close_orphans, margin_mode=n.margin_mode,
        has_password=bool(n.password),
    )


@router.get("/nodes", response_model=list[CopierNodeOut])
def list_nodes(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [_node_out(n) for n in db.query(CopierNode).order_by(CopierNode.id).all()]


@router.post("/nodes", response_model=CopierNodeOut)
def create_node(data: CopierNodeIn, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    if not data.password:
        raise HTTPException(400, "password required")
    if data.parent_id is not None and db.get(CopierNode, data.parent_id) is None:
        raise HTTPException(404, "parent not found")
    _validate_identity(db, data.terminal_path, data.login, data.server,
                       data.parent_id, exclude_id=None)
    n = CopierNode(**data.model_dump())
    db.add(n)
    db.commit()
    db.refresh(n)
    return _node_out(n)


@router.put("/nodes/{node_id}", response_model=CopierNodeOut)
def update_node(node_id: int, data: CopierNodeUpdate, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    s = db.get(CopierNode, node_id)
    if not s:
        raise HTTPException(404, "node not found")
    raw = data.model_dump(exclude_unset=True)
    had_password = bool(raw.get("password"))
    if not raw.get("password"):
        raw.pop("password", None)               # write-only; empty = keep
    parent_given = "parent_id" in raw
    new_parent = raw.pop("parent_id", None)     # may legitimately be None (demote to root)
    for k, v in raw.items():                    # non-parent fields: None means "unset", skip
        if v is not None:
            setattr(s, k, v)
    if parent_given:
        if new_parent is not None:
            if db.get(CopierNode, new_parent) is None:
                raise HTTPException(404, "parent not found")
            if _would_cycle(db, s.id, new_parent):
                raise HTTPException(400, "parent change would create a cycle")
        if (s.parent_id is None) != (new_parent is None) and not had_password:
            raise HTTPException(400, "re-enter the password for the new role (root=investor / non-root=trade)")
        s.parent_id = new_parent
    _validate_identity(db, s.terminal_path, s.login, s.server, s.parent_id, exclude_id=s.id)
    db.commit()
    db.refresh(s)
    return _node_out(s)


@router.delete("/nodes/{node_id}")
def delete_node(node_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    n = db.get(CopierNode, node_id)
    if not n:
        raise HTTPException(404, "node not found")
    if db.query(CopierNode).filter_by(parent_id=node_id).first():
        raise HTTPException(400, "reparent or delete child accounts first")
    db.delete(n)                                    # symbol_map/pos_map cascade
    # The daemon's heartbeat row is keyed by component name, not FK — remove it
    # too, or /status renders a phantom card for the deleted node forever.
    db.query(CopierStatus).filter(
        CopierStatus.component == f"node_{node_id}").delete(synchronize_session=False)
    db.commit()
    return {"ok": True}


@router.get("/tree", response_model=list[CopierTreeNodeOut])
def get_tree(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return db.query(CopierNode).order_by(CopierNode.id).all()


@router.post("/arm", response_model=CopierControlOut)
def set_armed(data: CopierArmIn, admin: User = Depends(require_admin),
             db: Session = Depends(get_db)):
    c = db.get(CopierControl, _CONTROL_ID)
    if not c:
        c = CopierControl(id=_CONTROL_ID, armed=data.armed)
        db.add(c)
        try:
            db.commit()
            db.refresh(c)
            return c
        except IntegrityError:
            db.rollback()      # a concurrent POST won the insert — apply as update
            c = db.get(CopierControl, _CONTROL_ID)
            if c is None:
                raise HTTPException(409, "control row in flux; retry")
    c.armed = data.armed
    db.commit()
    db.refresh(c)
    return c


@router.get("/control", response_model=CopierControlOut)
def get_control(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    c = db.get(CopierControl, _CONTROL_ID)
    return CopierControlOut(armed=bool(c.armed) if c else False)


@router.get("/symbol-map")
def list_symbol_map(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(CopierSymbolMap).order_by(CopierSymbolMap.node_id).all()
    return [{"id": r.id, "node_id": r.node_id, "parent_symbol": r.parent_symbol,
             "local_symbol": r.local_symbol, "source": r.source,
             "normalize_price": r.normalize_price,
             "entry_offset": r.entry_offset} for r in rows]


@router.post("/symbol-map")
def upsert_symbol_map(data: CopierSymbolMapIn, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)):
    if not db.get(CopierNode, data.node_id):
        raise HTTPException(404, "node not found")   # would otherwise 500 on the FK
    row = (db.query(CopierSymbolMap)
             .filter_by(node_id=data.node_id, parent_symbol=data.parent_symbol)
             .first())
    if row:
        row.local_symbol, row.source = data.local_symbol, "manual"
        row.normalize_price = data.normalize_price
        row.entry_offset = data.entry_offset
    else:
        db.add(CopierSymbolMap(**data.model_dump(), source="manual"))
    db.commit()
    return {"ok": True}


@router.delete("/symbol-map/{map_id}")
def delete_symbol_map(map_id: int, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)):
    row = db.get(CopierSymbolMap, map_id)
    if not row:
        raise HTTPException(404, "not found")
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.get("/status")
def status(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)

    def _stale(lb) -> bool:
        if lb is None:
            return True
        if lb.tzinfo is None:                 # SQLite returns naive UTC
            lb = lb.replace(tzinfo=timezone.utc)
        return (now - lb).total_seconds() > STATUS_STALE_S

    # Heartbeat rows are keyed by component name, not by FK, so a key nothing
    # beats anymore survives forever and renders as a permanent "down" card:
    # the pre-cascade flat-copier keys ('watcher'/'slave_<id>'), or a node
    # deleted straight in the DB. Report only keys the daemon can still write.
    live = {"supervisor"} | {f"node_{i}" for (i,) in db.query(CopierNode.id).all()}
    components = [{"component": c.component, "state": c.state,
                   "detail": json.loads(c.detail) if c.detail else None,
                   "last_beat": c.last_beat, "stale": _stale(c.last_beat)}
                  for c in db.query(CopierStatus).all()
                  if c.component in live]
    # The daemon is "alive" only if the supervisor has beaten recently.
    _sup = next((c for c in components if c["component"] == "supervisor"), None)
    daemon_alive = bool(_sup and not _sup["stale"])
    nodes = []
    for n in db.query(CopierNode).order_by(CopierNode.id).all():
        open_count = (db.query(CopierPositionMap)
                        .filter_by(node_id=n.id, state="open").count())
        nodes.append({"id": n.id, "parent_id": n.parent_id, "name": n.name,
                      "enabled": n.enabled, "risk_pct": n.risk_pct,
                      "margin_mode": n.margin_mode, "open_copies": open_count})
    orphans = [{"id": r.id, "node_id": r.node_id, "parent_ticket": r.parent_ticket,
                "node_ticket": r.node_ticket, "symbol": r.symbol}
               for r in db.query(CopierPositionMap).filter_by(state="orphan").all()]
    missed = [{"id": r.id, "node_id": r.node_id, "parent_ticket": r.parent_ticket,
               "symbol": r.symbol, "parent_volume": r.parent_volume,
               "created_at": r.created_at}
              for r in db.query(CopierPositionMap).filter_by(state="missed").all()]
    mapped_symbols = {r[0] for r in db.query(CopierSymbolMap.parent_symbol).distinct().all()}
    unmapped = [s for s in
                (row[0] for row in db.query(CopierLog.symbol)
                                     .filter(CopierLog.event == "symbol_unmapped")
                                     .distinct().limit(200).all())
                if s and s not in mapped_symbols]
    control = db.get(CopierControl, _CONTROL_ID)
    return {"components": components, "daemon_alive": daemon_alive, "nodes": nodes,
            "orphans": orphans, "missed": missed, "unmapped_symbols": unmapped,
            "armed": bool(control.armed) if control else False}


@router.get("/log")
def get_log(page: int = 1, page_size: int = 50, errors_only: bool = False,
           node_id: int | None = None, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)):
    page = max(1, page)
    page_size = min(max(1, page_size), 200)
    q = db.query(CopierLog)
    if errors_only:
        q = q.filter(CopierLog.error.isnot(None))
    if node_id is not None:
        q = q.filter(CopierLog.node_id == node_id)
    total = q.count()
    rows = (q.order_by(CopierLog.id.desc())
             .offset((page - 1) * page_size).limit(page_size).all())
    return {"total": total, "page": page,
            "items": [{"id": r.id, "event": r.event, "parent_ticket": r.parent_ticket,
                       "node_id": r.node_id, "symbol": r.symbol, "action": r.action,
                       "retcode": r.retcode, "error": r.error,
                       "latency_ms": r.latency_ms, "clamped": r.clamped,
                       "created_at": r.created_at} for r in rows]}


@router.post("/command")
def enqueue_command(data: CopierCommandIn, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    cmd = CopierCommand(cmd=data.cmd, args=json.dumps(data.args))
    db.add(cmd)
    db.commit()
    db.refresh(cmd)
    return {"id": cmd.id, "status": cmd.status}


@router.post("/nodes/{node_id}/order-action")
def enqueue_order_action(node_id: int, data: CopierOrderActionIn,
                         admin: User = Depends(require_admin),
                         db: Session = Depends(get_db)):
    """Queue a manual order action for the node's OWN process (the only one
    bound to its terminal). The daemon expires it unexecuted after
    TRADE_COMMAND_TTL_S; the UI polls GET /command/{id} for the verdict."""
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


@router.get("/command/{command_id}")
def get_command(command_id: int, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    cmd = db.get(CopierCommand, command_id)
    if not cmd:
        raise HTTPException(404, "not found")
    return {"id": cmd.id, "cmd": cmd.cmd, "status": cmd.status,
            "result": json.loads(cmd.result) if cmd.result else None}
