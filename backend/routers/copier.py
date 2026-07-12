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
    CopierCommand, CopierLog, CopierMaster, CopierPositionMap, CopierSlave,
    CopierStatus, CopierSymbolMap, User,
)
from ..schemas import (
    CopierCommandIn, CopierMasterIn, CopierMasterOut, CopierSlaveIn,
    CopierSlaveOut, CopierSlaveUpdate, CopierSymbolMapIn, CopierToggleIn,
)

router = APIRouter(prefix="/admin/copier", tags=["copier"])

# A component's heartbeat older than this ⇒ its process is considered down.
# The daemon beats every ~3s, so 20s = ~6 missed beats — a real stop, not a blip.
STATUS_STALE_S = 20

# copier_master is a singleton; the row id is pinned so two concurrent
# first-time PUTs cannot both insert — the PK collision resolves the race
# and the loser retries as an update.
_MASTER_ID = 1


def _master(db: Session) -> CopierMaster | None:
    return db.get(CopierMaster, _MASTER_ID)


def _norm_path(p: str) -> str:
    """Windows-normalize a terminal path for identity comparison:
    `C:\\mt5_copier\\x\\terminal64.exe` and `c:/mt5_copier/x/terminal64.exe`
    are the SAME terminal and must collide. Raw `==` lets a slash/case variant
    bypass the guards -> two processes re-logging one terminal."""
    return ntpath.normcase(ntpath.normpath(p)) if p else p


def _validate_slave_identity(db: Session, terminal_path: str, login: int,
                              server: str, exclude_id: int | None) -> None:
    """Guard against money-scale one-field admin mistakes:
    - slave login+server == master's -> self-copy feedback loop (each copied
      open is re-seen as a new master open -> runaway).
    - slave login+server == another slave's -> the supervisor spawns one
      executor per row, both logged into the same real account -> every
      master open copied twice (2x size).
    - terminal_path shared with the master or another slave -> two processes
      re-logging one terminal -> wrong-account fills. Compared normalized."""
    tp = _norm_path(terminal_path)
    m = _master(db)
    if m and login == m.login and (server or "") == (m.server or ""):
        raise HTTPException(400, "slave login+server must differ from the master (self-copy loop)")
    if m and tp == _norm_path(m.terminal_path):
        raise HTTPException(400, "terminal_path collides with the master terminal")
    for other in db.query(CopierSlave).all():
        if exclude_id is not None and other.id == exclude_id:
            continue
        if tp == _norm_path(other.terminal_path):
            raise HTTPException(400, "terminal_path already used by another slave")
        if login == other.login and (server or "") == (other.server or ""):
            raise HTTPException(400, "login+server already used by another slave (would double-copy)")


def _validate_master_identity(db: Session, terminal_path: str, login: int,
                               server: str) -> None:
    """Symmetric to _validate_slave_identity: editing the master onto a
    slave's terminal_path (two processes re-logging one terminal ->
    wrong-account fills) or a slave's login+server (self-copy loop) must be
    rejected too. No-op on first setup (no slaves yet)."""
    tp = _norm_path(terminal_path)
    for s in db.query(CopierSlave).all():
        if tp == _norm_path(s.terminal_path):
            raise HTTPException(400, "terminal_path collides with a slave terminal")
        if login == s.login and (server or "") == (s.server or ""):
            raise HTTPException(400, "master login+server must differ from every slave (self-copy loop)")


@router.get("/master", response_model=CopierMasterOut | None)
def get_master(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    m = _master(db)
    if not m:
        return None
    return CopierMasterOut(terminal_path=m.terminal_path, login=m.login,
                           server=m.server, enabled=m.enabled,
                           auto_close_orphans=m.auto_close_orphans,
                           has_password=bool(m.investor_password))


@router.put("/master")
def put_master(data: CopierMasterIn, admin: User = Depends(require_admin),
               db: Session = Depends(get_db)):
    m = _master(db)
    _validate_master_identity(db, data.terminal_path, data.login, data.server)
    if not m:
        if not data.investor_password:
            raise HTTPException(400, "investor_password required on first setup")
        m = CopierMaster(id=_MASTER_ID, terminal_path=data.terminal_path,
                         login=data.login, server=data.server,
                         investor_password=data.investor_password,
                         auto_close_orphans=data.auto_close_orphans)
        db.add(m)
        try:
            db.commit()
            return {"ok": True}
        except IntegrityError:
            db.rollback()      # a concurrent PUT won the insert — apply as update
            m = _master(db)
            if m is None:
                raise HTTPException(409, "master row in flux; retry")
    m.terminal_path, m.login, m.server = data.terminal_path, data.login, data.server
    m.auto_close_orphans = data.auto_close_orphans
    if data.investor_password:                 # write-only; empty = keep
        m.investor_password = data.investor_password
    db.commit()
    return {"ok": True}


@router.post("/toggle")
def toggle(data: CopierToggleIn, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)):
    m = _master(db)
    if not m:
        raise HTTPException(404, "master not configured")
    m.enabled = data.enabled
    db.commit()
    return {"enabled": m.enabled}


@router.get("/slaves", response_model=list[CopierSlaveOut])
def list_slaves(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return db.query(CopierSlave).order_by(CopierSlave.id).all()


@router.post("/slaves", response_model=CopierSlaveOut)
def create_slave(data: CopierSlaveIn, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    if not data.password:
        raise HTTPException(400, "password required")
    s = CopierSlave(**data.model_dump())
    _validate_slave_identity(db, s.terminal_path, s.login, s.server, exclude_id=None)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


@router.put("/slaves/{slave_id}", response_model=CopierSlaveOut)
def update_slave(slave_id: int, data: CopierSlaveUpdate,
                 admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.get(CopierSlave, slave_id)
    if not s:
        raise HTTPException(404, "slave not found")
    patch = data.model_dump(exclude_unset=True)
    if patch.get("password") in ("", None):
        patch.pop("password", None)                # write-only; empty = keep
    # Explicit nulls are never meaningful on this model — drop them so a stray
    # {"name": null} can't 500 on a NOT NULL constraint.
    patch = {k: v for k, v in patch.items() if v is not None}
    for k, v in patch.items():
        setattr(s, k, v)
    _validate_slave_identity(db, s.terminal_path, s.login, s.server, exclude_id=s.id)
    db.commit()
    db.refresh(s)
    return s


@router.delete("/slaves/{slave_id}")
def delete_slave(slave_id: int, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    s = db.get(CopierSlave, slave_id)
    if not s:
        raise HTTPException(404, "slave not found")
    db.delete(s)                                   # symbol_map/pos_map cascade
    # The daemon's heartbeat row is keyed by component name, not FK — remove it
    # too, or /status renders a phantom card for the deleted slave forever.
    db.query(CopierStatus).filter(
        CopierStatus.component == f"slave_{slave_id}").delete(synchronize_session=False)
    db.commit()
    return {"ok": True}


@router.get("/symbol-map")
def list_symbol_map(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(CopierSymbolMap).order_by(CopierSymbolMap.slave_id).all()
    return [{"id": r.id, "slave_id": r.slave_id, "master_symbol": r.master_symbol,
             "slave_symbol": r.slave_symbol, "source": r.source} for r in rows]


@router.post("/symbol-map")
def upsert_symbol_map(data: CopierSymbolMapIn, admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)):
    if not db.get(CopierSlave, data.slave_id):
        raise HTTPException(404, "slave not found")   # would otherwise 500 on the FK
    row = (db.query(CopierSymbolMap)
             .filter_by(slave_id=data.slave_id, master_symbol=data.master_symbol)
             .first())
    if row:
        row.slave_symbol, row.source = data.slave_symbol, "manual"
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
    m = _master(db)
    now = datetime.now(timezone.utc)

    def _stale(lb) -> bool:
        if lb is None:
            return True
        if lb.tzinfo is None:                 # SQLite returns naive UTC
            lb = lb.replace(tzinfo=timezone.utc)
        return (now - lb).total_seconds() > STATUS_STALE_S

    components = [{"component": c.component, "state": c.state,
                   "detail": json.loads(c.detail) if c.detail else None,
                   "last_beat": c.last_beat, "stale": _stale(c.last_beat)}
                  for c in db.query(CopierStatus).all()]
    # The daemon is "alive" only if the supervisor has beaten recently.
    _sup = next((c for c in components if c["component"] == "supervisor"), None)
    daemon_alive = bool(_sup and not _sup["stale"])
    slaves = []
    for s in db.query(CopierSlave).order_by(CopierSlave.id).all():
        open_count = (db.query(CopierPositionMap)
                        .filter_by(slave_id=s.id, state="open").count())
        slaves.append({"id": s.id, "name": s.name, "enabled": s.enabled,
                       "risk_pct": s.risk_pct, "margin_mode": s.margin_mode,
                       "open_copies": open_count})
    orphans = [{"id": r.id, "slave_id": r.slave_id, "master_ticket": r.master_ticket,
                "slave_ticket": r.slave_ticket, "symbol": r.symbol}
               for r in db.query(CopierPositionMap).filter_by(state="orphan").all()]
    missed = [{"id": r.id, "slave_id": r.slave_id, "master_ticket": r.master_ticket,
               "symbol": r.symbol}
              for r in db.query(CopierPositionMap).filter_by(state="missed").all()]
    mapped_symbols = {r[0] for r in db.query(CopierSymbolMap.master_symbol).distinct().all()}
    unmapped = [s for s in
                (row[0] for row in db.query(CopierLog.symbol)
                                     .filter(CopierLog.event == "symbol_unmapped")
                                     .distinct().limit(200).all())
                if s and s not in mapped_symbols]
    return {"master": (None if not m else
                       {"login": m.login, "server": m.server, "enabled": m.enabled}),
            "components": components, "daemon_alive": daemon_alive, "slaves": slaves,
            "orphans": orphans, "missed": missed, "unmapped_symbols": unmapped}


@router.get("/log")
def get_log(page: int = 1, page_size: int = 50, errors_only: bool = False,
            slave_id: int | None = None, admin: User = Depends(require_admin),
            db: Session = Depends(get_db)):
    page = max(1, page)
    page_size = min(max(1, page_size), 200)
    q = db.query(CopierLog)
    if errors_only:
        q = q.filter(CopierLog.error.isnot(None))
    if slave_id is not None:
        q = q.filter(CopierLog.slave_id == slave_id)
    total = q.count()
    rows = (q.order_by(CopierLog.id.desc())
             .offset((page - 1) * page_size).limit(page_size).all())
    return {"total": total, "page": page,
            "items": [{"id": r.id, "event": r.event, "master_ticket": r.master_ticket,
                       "slave_id": r.slave_id, "symbol": r.symbol, "action": r.action,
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


@router.get("/command/{command_id}")
def get_command(command_id: int, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    cmd = db.get(CopierCommand, command_id)
    if not cmd:
        raise HTTPException(404, "not found")
    return {"id": cmd.id, "cmd": cmd.cmd, "status": cmd.status,
            "result": json.loads(cmd.result) if cmd.result else None}
