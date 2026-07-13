# Cascade Multi-Master Copier ("chains") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generalise the admin MT5 copier from one master → N flat slaves into a tree of accounts, so a trade cascades master → intermediate node → its own slaves.

**Architecture:** Replace the `CopierMaster`(singleton)+`CopierSlave`(flat) data model with a self-referential `CopierNode` tree plus a global `CopierControl` kill switch. Replace the separate watcher process + per-slave executor processes with **one `run_node` process per account** that runs a watcher-half (poll own terminal → diff → fan out to children) and/or an executor-half (drain parent's queue → apply to own terminal) depending on its tree position. The supervisor wires one in-memory `mp.Queue` per node along tree edges. ~80% of the existing daemon (diff, volume, debounce, symbols, terminal, dblog, per-node reconcile) is reused after a mechanical rename; the master-side `reconcile` is re-scoped to a node's direct children (the review's C1 blocker).

**Tech Stack:** FastAPI + SQLAlchemy + PostgreSQL (prod) / SQLite (dev+tests); Alembic; `MetaTrader5` Python package (one terminal per process); Python `multiprocessing` (spawn); Next.js + TanStack Query frontend.

**Spec:** `docs/superpowers/specs/2026-07-12-copier-cascade-multimaster-design.md` (read it — every task implicitly requires its invariants).

## Global Constraints

- **Feature flag:** `COPIER_ENABLED` (default off; daemon exits immediately when unset). Unchanged.
- **Admin-only:** `routers/copier.py` is behind `require_admin` and MUST NEVER import `MetaTrader5`.
- **One terminal per process:** the `MetaTrader5` package binds exactly one terminal per OS process — this is why each node is its own process.
- **Kill by exe path only:** `kill_terminal(path)` (terminal.py) kills by normalized exe path; never `taskkill /IM terminal64.exe`. Unchanged.
- **None-guards are sacred:** `positions_get()`/`orders_get()` returning `None` means IPC/terminal error, NOT "position gone" — never mass-close on `None`. Preserve in every reused function.
- **Python interpreter (dev):** `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe`. Prod uses Python 3.12.
- **Backend run dir:** repo root `f:/app`, not `backend/`.
- **Commits (user preference — OVERRIDES the skill's "commit per task"):** do NOT `git add`/`commit` between tasks. Implement all tasks, run focused tests, then present for ONE batch commit **only when the user explicitly asks**. The "Commit" steps below are omitted deliberately.
- **Tests (user preference):** run only the **focused** tests for the changed area (e.g. `pytest backend/tests/test_copier_node.py -q`), not the full suite, between tasks.
- **Migration mechanism (corrected vs spec §8):** copier tables are **not** in `main.py`'s every-boot raw-DDL block — they are Alembic-managed (`20260709_2003_baebae2cc222_add_copier_tables.py`) plus `create_all` when `DB_AUTO_CREATE=1`. This feature follows the same pattern: `models.py` + one new Alembic revision (`down_revision='baebae2cc222'`) + an idempotent data function. Do NOT add copier DDL to the `main.py` raw block.
- **Rename map (applied throughout backend):** `CopierMaster`+`CopierSlave` → `CopierNode`; `slave`/`slave_id` → `node`/`node_id`; `master_ticket` → `parent_ticket`; `slave_ticket` → `node_ticket`; `master_symbol` → `parent_symbol`; `slave_symbol` → `local_symbol`; `master_volume` → `parent_volume`; `slave_volume` → `node_volume`; heartbeat component `slave_<id>`/`watcher` → `node_<id>`.

---

## File Structure

**Backend — model & migration**
- `backend/models.py` (modify) — replace `CopierMaster`+`CopierSlave` with `CopierNode`; add `CopierControl`; re-key `CopierSymbolMap`/`CopierPositionMap`/`CopierLog`.
- `backend/copier/migrate_nodes.py` (create) — `migrate_to_nodes(bind)` idempotent data migration; runnable as `python -m backend.copier.migrate_nodes`.
- `backend/alembic/versions/<rev>_copier_cascade_nodes.py` (create) — structural DDL (create `copier_nodes`/`copier_control`, rename child columns, re-point FKs) + calls `migrate_to_nodes`.

**Backend — daemon**
- `backend/copier/events.py` (modify) — comment-only: `Event.ticket` is "this node's ticket".
- `backend/copier/symbols.py` (modify) — `resolve_symbol(db, mt5, node_id, parent_symbol)`.
- `backend/copier/dblog.py` (modify) — `log_event(..., node_id=..., parent_ticket=...)`.
- `backend/copier/executor.py` (modify) — rename to node terms; handlers take `node: CopierNode`; `reconcile_slave_positions` → `reconcile_node_positions`.
- `backend/copier/reconcile.py` (create) — `reconcile_children(db, snapshot, node_id, enabled_child_ids)` (C1, re-scoped).
- `backend/copier/node.py` (create) — `run_node(...)` merged loop + `watch_step` + `execute_drain` + `NodeState`. Absorbs `watcher.py`'s poll/diff/debounce logic.
- `backend/copier/watcher.py` (delete) — logic moves to `node.py`.
- `backend/copier/supervisor.py` (modify) — build tree, one process per node, per-edge queues, respawn triggers, read `CopierControl`.

**Backend — API**
- `backend/schemas.py` (modify) — `CopierNodeIn`/`Out`/`Update`, `CopierControlOut`, `CopierTreeNodeOut`; drop `CopierMaster*`/`CopierSlave*`.
- `backend/routers/copier.py` (modify) — node CRUD + validation (parent-exists, cycle, identity, delete-guard), tree/status by `node_id`, global arm/disarm.

**Frontend**
- `frontend/lib/queries.ts` (modify) — `CopierNode` types + tree/CRUD/control hooks.
- `frontend/app/admin/copier/page.tsx` (modify) — tree view.

**Docs**
- `plans/copier_prod_launch.md` (modify) — prod migration runbook step.
- `CLAUDE.md` (modify) — copier section.
- `docs/superpowers/specs/2026-07-12-copier-cascade-multimaster-design.md` (modify) — §8 mechanism correction note.

**Tests** (modify existing to node terms; create new)
- create: `test_copier_migrate_nodes.py`, `test_copier_reconcile.py`, `test_copier_node.py`.
- modify: `test_copier_models.py`, `test_copier_executor.py`, `test_copier_executor_pendings.py`, `test_copier_symbols.py`, `test_copier_supervisor.py`, `test_copier_router.py`.
- delete: `test_copier_watcher.py` (its cases move into `test_copier_node.py`).

---

## Task 1: Data model (`CopierNode` + `CopierControl`) + migration

**Files:**
- Modify: `backend/models.py:694-800` (the copier model block)
- Create: `backend/copier/migrate_nodes.py`
- Create: `backend/alembic/versions/<rev>_copier_cascade_nodes.py`
- Modify: `backend/tests/test_copier_models.py`
- Create: `backend/tests/test_copier_migrate_nodes.py`

**Interfaces:**
- Produces: `CopierNode(id, parent_id, name, terminal_path, login, server, password, risk_pct, deviation_points, enabled, auto_close_orphans, margin_mode, created_at, updated_at)`; `CopierControl(id, armed, updated_at)`; `CopierSymbolMap(id, node_id, parent_symbol, local_symbol, source)`; `CopierPositionMap(id, parent_ticket, node_id, node_ticket, kind, state, symbol, parent_volume, node_volume, ...)`; `CopierLog(... parent_ticket, node_id ...)`.
- Produces: `migrate_to_nodes(bind) -> dict` (idempotent).

- [ ] **Step 0: Unblock test collection — make conftest import the app lazily (review C2)**

`backend/tests/conftest.py:7` does `from backend.main import app` and `:47` does `app.dependency_overrides[get_db] = override_get_db` at **module load**. `main.py:17` → `routers.copier` → `from ..models import (…, CopierMaster, …, CopierSlave)`. Deleting those classes in Step 3 makes `backend.main` un-importable, so **every** test errors at collection (conftest fails to import) until the router is ported in Task 6. Since the daemon modules and `models` are NOT imported by `backend.main`'s consumers except the router, move the app import out of module scope so unit tests (models/migration/executor/reconcile/node/supervisor) collect without a working app. Only `client`-based tests (router, Task 6) then need the app — ported by the time they run.

Replace conftest.py line 7 (`from backend.main import app`) and line 47 (`app.dependency_overrides[get_db] = override_get_db`) — delete both — and rewrite the `client` fixture (line 117-121) to import + wire the app lazily:

```python
@pytest.fixture
def client():
    from backend.main import app          # lazy: unit tests don't need a working app
    app.dependency_overrides[get_db] = override_get_db
    c = TestClient(app)
    c.cookies.clear()
    return c
```

Leave everything else in conftest unchanged (`db_session`, `reset_db`, the SQLite FK PRAGMA listeners, etc. do not touch the app).

> **Ordering note:** with this change, focused unit-test runs (the only kind this plan runs between tasks — see Global Constraints) collect fine at every task boundary even though `backend.main`/the full suite stays intentionally red between Task 1 (classes deleted) and Task 6 (router ported). Do NOT run the full suite or push mid-rename; the single batch commit happens only after Task 8's green sweep.

- [ ] **Step 1: Write the failing model test**

Add to `backend/tests/test_copier_models.py`:

```python
from backend.models import CopierNode, CopierControl, CopierPositionMap

def test_node_tree_parent_child(db_session):
    root = CopierNode(name="A", terminal_path="C:/mt/A/terminal64.exe", login=1,
                      server="S", password="inv", parent_id=None)
    db_session.add(root); db_session.commit()
    child = CopierNode(name="B", terminal_path="C:/mt/B/terminal64.exe", login=2,
                       server="S", password="tr", parent_id=root.id)
    db_session.add(child); db_session.commit()
    assert child.parent_id == root.id
    # defaults
    assert root.enabled is False and root.risk_pct == 100 and root.auto_close_orphans is False

def test_control_singleton_default_disarmed(db_session):
    c = CopierControl(id=1)
    db_session.add(c); db_session.commit()
    assert c.armed is False

def test_posmap_unique_per_node_parent_kind(db_session):
    import pytest
    from sqlalchemy.exc import IntegrityError
    n = CopierNode(name="B", terminal_path="C:/mt/B/terminal64.exe", login=2,
                   server="S", password="tr")
    db_session.add(n); db_session.commit()
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=n.id, kind="position"))
    db_session.commit()
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=n.id, kind="position"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
```

- [ ] **Step 2: Run it — expect ImportError/collection failure**

Run: `cd backend && pytest tests/test_copier_models.py::test_node_tree_parent_child -q`
Expected: FAIL (`ImportError: cannot import name 'CopierNode'`).

- [ ] **Step 3: Replace the copier model block in `backend/models.py`**

Replace the `CopierMaster` and `CopierSlave` classes (lines ~694-724) with `CopierNode` + `CopierControl`, and re-key the child tables (lines ~727-800). Keep `CopierStatus` and `CopierCommand` as-is (only their string keys change at call sites). Full replacement:

```python
class CopierNode(Base):
    """One account in the copy tree. parent_id NULL = root (investor pw,
    read-only source). Non-root = trade pw; risk_pct is relative to the
    direct parent and compounds down the chain."""
    __tablename__ = "copier_nodes"
    __table_args__ = (Index("ix_copier_nodes_parent", "parent_id"),)

    id = Column(Integer, primary_key=True)
    # RESTRICT: the DB refuses to delete a node that still has children; the
    # router returns a friendly 400 first (delete-guard). Never CASCADE — a
    # stray delete must not silently drop a whole subtree's config.
    parent_id = Column(Integer, ForeignKey("copier_nodes.id", ondelete="RESTRICT"),
                       nullable=True, index=True)
    name = Column(String, nullable=False)
    terminal_path = Column(String, nullable=False)
    login = Column(BigInteger, nullable=False)
    server = Column(String, nullable=False)
    # Investor (read-only) pw for a root, trade pw for a non-root. Capability is
    # verified at connect (executor/router), not by the column.
    password = Column(EncryptedString, nullable=False)
    risk_pct = Column(Integer, default=100, nullable=False, server_default=text("100"))
    deviation_points = Column(Integer, default=20, nullable=False, server_default=text("20"))
    enabled = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    auto_close_orphans = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    margin_mode = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CopierControl(Base):
    """Singleton (id=1) global arm switch. armed=false freezes the whole
    daemon: no node applies incoming events and no node emits to children.
    Replaces the old master.enabled global stop."""
    __tablename__ = "copier_control"

    id = Column(Integer, primary_key=True)
    armed = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CopierSymbolMap(Base):
    __tablename__ = "copier_symbol_map"
    __table_args__ = (UniqueConstraint("node_id", "parent_symbol", name="uq_copier_symmap"),)

    id = Column(Integer, primary_key=True)
    node_id = Column(Integer, ForeignKey("copier_nodes.id", ondelete="CASCADE"), nullable=False)
    parent_symbol = Column(String, nullable=False)   # symbol as seen on the parent
    local_symbol = Column(String, nullable=False)    # symbol on this node's broker
    source = Column(String, default="manual", nullable=False, server_default="manual")


class CopierPositionMap(Base):
    """Per-node mirror memory relative to its parent.
    state: open | closed | orphan (parent side gone) | missed (never copied)."""
    __tablename__ = "copier_position_map"
    __table_args__ = (
        UniqueConstraint("node_id", "parent_ticket", "kind", name="uq_copier_posmap"),
        Index("ix_copier_posmap_state", "state"),
    )

    id = Column(Integer, primary_key=True)
    parent_ticket = Column(BigInteger, nullable=False, index=True)
    node_id = Column(Integer, ForeignKey("copier_nodes.id", ondelete="CASCADE"), nullable=False)
    node_ticket = Column(BigInteger, nullable=True)
    kind = Column(String, nullable=False)
    state = Column(String, default="open", nullable=False, server_default="open")
    symbol = Column(String, nullable=True)
    parent_volume = Column(Float, nullable=True)
    node_volume = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CopierLog(Base):
    __tablename__ = "copier_log"
    __table_args__ = (Index("ix_copier_log_created", "created_at"),)

    id = Column(Integer, primary_key=True)
    event = Column(String, nullable=False)
    parent_ticket = Column(BigInteger, nullable=True, index=True)
    node_id = Column(Integer, nullable=True, index=True)
    symbol = Column(String, nullable=True)
    action = Column(String, nullable=True)
    request = Column(Text, nullable=True)
    retcode = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    latency_ms = Column(Integer, nullable=True)
    clamped = Column(Boolean, default=False, nullable=False, server_default=text("false"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
```

Leave `CopierStatus` and `CopierCommand` unchanged.

- [ ] **Step 4: Run the model test — expect PASS**

Run: `cd backend && pytest tests/test_copier_models.py -q`
Expected: PASS (the SQLite `db_session` fixture builds the new schema via `create_all`). Fix any other tests in this file that referenced `CopierMaster`/`CopierSlave` by porting them to `CopierNode` (or delete master-specific cases).

- [ ] **Step 5: Write the failing migration test**

Create `backend/tests/test_copier_migrate_nodes.py`. This test builds the OLD-shaped tables with raw SQL (the ORM only knows the new schema), seeds a master + 2 slaves + a couple of child rows, runs `migrate_to_nodes`, and asserts the node tree + control + that child rows still resolve by the preserved ids.

```python
from sqlalchemy import text
from backend.copier.migrate_nodes import migrate_to_nodes

def _make_old_tables(bind):
    # The test DB is a FILE (conftest: sqlite:///./test_trading.db) and reset_db
    # only drops Base.metadata tables — these legacy shapes aren't in metadata,
    # so DROP-first or a second `pytest` run hits "table already exists" /
    # duplicate PKs (review Mi5).
    for t in ("copier_master", "copier_slaves"):
        bind.execute(text(f"DROP TABLE IF EXISTS {t}"))
    bind.execute(text("""CREATE TABLE copier_master (id INTEGER PRIMARY KEY, terminal_path TEXT,
        login BIGINT, server TEXT, investor_password TEXT, enabled BOOLEAN, auto_close_orphans BOOLEAN)"""))
    bind.execute(text("""CREATE TABLE copier_slaves (id INTEGER PRIMARY KEY, name TEXT, terminal_path TEXT,
        login BIGINT, server TEXT, password TEXT, risk_pct INTEGER, deviation_points INTEGER,
        enabled BOOLEAN, margin_mode TEXT)"""))

def test_migrate_builds_tree_and_is_idempotent(db_session):
    bind = db_session.connection()
    _make_old_tables(bind)
    bind.execute(text("INSERT INTO copier_master VALUES (1,'C:/mt/A/terminal64.exe',100,'S','inv',1,0)"))
    bind.execute(text("INSERT INTO copier_slaves VALUES (1,'B','C:/mt/B/terminal64.exe',200,'S','trB',50,20,1,'hedging')"))
    bind.execute(text("INSERT INTO copier_slaves VALUES (2,'C','C:/mt/C/terminal64.exe',300,'S','trC',100,20,0,NULL)"))
    db_session.commit()

    r1 = migrate_to_nodes(bind)
    nodes = {n.name: n for n in __import__("backend.models", fromlist=["CopierNode"]).CopierNode.__table__ and db_session.query(_Node()).all()}  # see note
    # simpler assertions via raw select:
    rows = {row.name: row for row in bind.execute(text(
        "SELECT id, parent_id, name, password, risk_pct FROM copier_nodes")).mappings()}
    assert rows["A"]["parent_id"] is None and rows["A"]["password"] == "inv"       # root = investor pw
    assert rows["B"]["parent_id"] == rows["A"]["id"] and rows["B"]["password"] == "trB"
    assert rows["B"]["id"] == 1 and rows["C"]["id"] == 2                            # slave ids preserved
    assert rows["B"]["risk_pct"] == 50
    ctrl = bind.execute(text("SELECT armed FROM copier_control WHERE id=1")).scalar()
    assert ctrl in (0, False)                                                       # disarmed on migrate
    r2 = migrate_to_nodes(bind)                                                     # idempotent
    assert r2["skipped"] is True
    assert bind.execute(text("SELECT COUNT(*) FROM copier_nodes")).scalar() == 3
```

> Note: drop the messy `nodes = {...}` line — assert only via the raw `SELECT` shown below it. (Kept here so the implementer sees intent; delete it.)

- [ ] **Step 6: Run it — expect ImportError**

Run: `cd backend && pytest tests/test_copier_migrate_nodes.py -q`
Expected: FAIL (`ModuleNotFoundError: backend.copier.migrate_nodes`).

- [ ] **Step 7: Implement `backend/copier/migrate_nodes.py`**

```python
"""Idempotent one-shot data migration: copier_master + copier_slaves ->
copier_nodes tree + copier_control. DB-agnostic (Postgres prod, SQLite dev).
Called from the Alembic revision AND runnable standalone on prod:
    python -m backend.copier.migrate_nodes
Structural DDL (create tables, rename child columns) lives in the Alembic
revision; this module only moves DATA and is safe to re-run."""
import logging
from sqlalchemy import text

logger = logging.getLogger(__name__)


def _has_rows(bind, table: str) -> bool:
    try:
        return bind.execute(text(f"SELECT 1 FROM {table} LIMIT 1")).first() is not None
    except Exception:
        return False   # table absent -> nothing to read


def migrate_to_nodes(bind) -> dict:
    """Populate copier_nodes/copier_control from the legacy tables. Idempotent:
    if copier_nodes already has rows, or there is no legacy master, do nothing."""
    if _has_rows(bind, "copier_nodes"):
        return {"skipped": True, "reason": "copier_nodes already populated"}
    # Guard the legacy read too (review I3): a fresh create_all DB (or the
    # standalone runbook fallback) has copier_nodes but NO copier_master — an
    # unguarded SELECT would raise OperationalError and abort the upgrade.
    if not _has_rows(bind, "copier_master"):
        return {"skipped": True, "reason": "no legacy tables"}
    master = bind.execute(text(
        "SELECT id, terminal_path, login, server, investor_password, enabled, "
        "auto_close_orphans FROM copier_master WHERE id=1")).mappings().first()
    if master is None:
        return {"skipped": True, "reason": "no legacy master"}

    slaves = list(bind.execute(text(
        "SELECT id, name, terminal_path, login, server, password, risk_pct, "
        "deviation_points, enabled, margin_mode FROM copier_slaves ORDER BY id")).mappings())
    # Root id must not collide with the preserved slave ids (child tables'
    # renamed node_id already equals the old slave_id).
    max_slave = max((s["id"] for s in slaves), default=0)
    root_id = max_slave + 1

    bind.execute(text(
        "INSERT INTO copier_nodes (id, parent_id, name, terminal_path, login, server, "
        "password, risk_pct, deviation_points, enabled, auto_close_orphans, margin_mode) "
        "VALUES (:id, NULL, :name, :tp, :login, :server, :pw, 100, 20, :en, :aco, NULL)"),
        {"id": root_id, "name": "master", "tp": master["terminal_path"],
         "login": master["login"], "server": master["server"],
         "pw": master["investor_password"], "en": bool(master["enabled"]),
         "aco": bool(master["auto_close_orphans"])})
    for s in slaves:
        bind.execute(text(
            "INSERT INTO copier_nodes (id, parent_id, name, terminal_path, login, server, "
            "password, risk_pct, deviation_points, enabled, auto_close_orphans, margin_mode) "
            "VALUES (:id, :parent, :name, :tp, :login, :server, :pw, :risk, :dev, :en, false, :mm)"),
            {"id": s["id"], "parent": root_id, "name": s["name"], "tp": s["terminal_path"],
             "login": s["login"], "server": s["server"], "pw": s["password"],
             "risk": s["risk_pct"], "dev": s["deviation_points"], "en": bool(s["enabled"]),
             "mm": s["margin_mode"]})
    # Global switch disarmed on migrate — arming is a deliberate post-deploy step.
    bind.execute(text("INSERT INTO copier_control (id, armed) VALUES (1, false)"))
    # Postgres: explicit-id inserts do NOT advance the SERIAL sequence, so the
    # first router-created node would collide on the PK (review C3). Resync it.
    # SQLite uses rowid (max+1) so this is Postgres-only.
    if bind.dialect.name == "postgresql":
        bind.execute(text("SELECT setval(pg_get_serial_sequence('copier_nodes','id'), "
                          "(SELECT MAX(id) FROM copier_nodes))"))
    logger.info("copier migrate_to_nodes: root=%s, %d children", root_id, len(slaves))
    return {"skipped": False, "root_id": root_id, "children": len(slaves)}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from ..database import engine
    with engine.begin() as conn:
        print(migrate_to_nodes(conn))
```

- [ ] **Step 8: Run the migration test — expect PASS**

Run: `cd backend && pytest tests/test_copier_migrate_nodes.py -q`
Expected: PASS. (Delete the placeholder `nodes = {...}` line from Step 5 if you left it in.)

- [ ] **Step 9: Write the Alembic revision (structural DDL + data call)**

Generate the file then hand-write it (autogenerate won't produce the renames or the data call correctly):

Run: `alembic -c backend/alembic.ini revision -m "copier_cascade_nodes"`

Edit the new file to:

```python
revision = '<generated>'
down_revision = 'baebae2cc222'

from alembic import op
import sqlalchemy as sa
from backend.copier.migrate_nodes import migrate_to_nodes

def upgrade() -> None:
    op.create_table('copier_nodes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('parent_id', sa.Integer(), sa.ForeignKey('copier_nodes.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('terminal_path', sa.String(), nullable=False),
        sa.Column('login', sa.BigInteger(), nullable=False),
        sa.Column('server', sa.String(), nullable=False),
        sa.Column('password', sa.String(), nullable=False),   # EncryptedString renders as String
        sa.Column('risk_pct', sa.Integer(), server_default=sa.text('100'), nullable=False),
        sa.Column('deviation_points', sa.Integer(), server_default=sa.text('20'), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('auto_close_orphans', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('margin_mode', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_copier_nodes_parent', 'copier_nodes', ['parent_id'])
    op.create_table('copier_control',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('armed', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    # DATA first (populate copier_nodes preserving slave ids) so the re-pointed
    # FKs below resolve.
    migrate_to_nodes(op.get_bind())
    # Child tables: rename columns, swap the unique constraint, and RE-POINT the
    # FK from copier_slaves -> copier_nodes. Executable, NOT a note (review C1):
    # a node created after the migration gets a copier_nodes id absent from
    # copier_slaves, so a stale FK would reject its first copier_position_map /
    # copier_symbol_map insert — the headline "add a node" feature would be
    # broken on day one. All ops INSIDE batch_alter_table so the revision runs on
    # SQLite too (batch rebuilds the table) — review I4. The naming_convention
    # arg lets batch drop the FK by a deterministic name on BOTH backends (this
    # repo has no global MetaData naming_convention — CLAUDE.md KNOWN DEBT); it
    # equals Postgres's own default `<table>_<col>_fkey`, so the same name works
    # on prod. Verify with `\d copier_position_map` before applying to prod.
    _fk = {"fk": "%(table_name)s_%(column_0_name)s_fkey"}
    with op.batch_alter_table('copier_symbol_map', schema=None, naming_convention=_fk) as b:
        b.alter_column('slave_id', new_column_name='node_id')
        b.alter_column('master_symbol', new_column_name='parent_symbol')
        b.alter_column('slave_symbol', new_column_name='local_symbol')
        b.drop_constraint('copier_symbol_map_slave_id_fkey', type_='foreignkey')
        b.drop_constraint('uq_copier_symmap', type_='unique')
        b.create_unique_constraint('uq_copier_symmap', ['node_id', 'parent_symbol'])
        b.create_foreign_key('fk_copier_symmap_node', 'copier_nodes', ['node_id'], ['id'], ondelete='CASCADE')
    with op.batch_alter_table('copier_position_map', schema=None, naming_convention=_fk) as b:
        b.alter_column('slave_id', new_column_name='node_id')
        b.alter_column('master_ticket', new_column_name='parent_ticket')
        b.alter_column('slave_ticket', new_column_name='node_ticket')
        b.alter_column('master_volume', new_column_name='parent_volume')
        b.alter_column('slave_volume', new_column_name='node_volume')
        b.drop_constraint('copier_position_map_slave_id_fkey', type_='foreignkey')
        b.drop_constraint('uq_copier_posmap', type_='unique')
        b.create_unique_constraint('uq_copier_posmap', ['node_id', 'parent_ticket', 'kind'])
        b.create_foreign_key('fk_copier_posmap_node', 'copier_nodes', ['node_id'], ['id'], ondelete='CASCADE')
    with op.batch_alter_table('copier_log', schema=None) as b:
        b.alter_column('slave_id', new_column_name='node_id')     # copier_log.node_id has no FK
        b.alter_column('master_ticket', new_column_name='parent_ticket')
    # Legacy copier_master / copier_slaves tables are LEFT in place for one
    # release (rollback safety); a follow-up cleanup revision drops them.

def downgrade() -> None:
    raise NotImplementedError("cascade copier migration is forward-only; restore from backup")
```

- [ ] **Step 10: End-to-end migration upgrade test (review I4 — catches C1 and the FK re-point)**

The riskiest artifact (a destructive restructure of a live real-money DB) needs green coverage of its **structural** half, not just `migrate_to_nodes`'s data half. Add `backend/tests/test_copier_migrate_upgrade.py` that seeds the OLD schema in a disposable SQLite DB, runs the real Alembic upgrade, and proves a **new** node can insert a `copier_position_map` row (the exact thing a stale FK would reject):

```python
import os, tempfile
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

def test_upgrade_repoints_child_fk_to_nodes():
    d = tempfile.mkdtemp(); dbpath = os.path.join(d, "mig.db")
    eng = create_engine(f"sqlite:///{dbpath}")
    with eng.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        # Build the schema at the PRIOR head (baebae2cc222) via that revision, or
        # hand-create the copier_* legacy tables + alembic_version stamped to
        # 'baebae2cc222'. Seed a master + one slave (id=1) + one position_map row.
        # ... (create copier_master, copier_slaves, copier_position_map with the
        #     OLD columns + FK to copier_slaves; INSERT master, slave id=1, a map row;
        #     CREATE TABLE alembic_version; INSERT 'baebae2cc222')
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{dbpath}")
    command.upgrade(cfg, "head")
    with eng.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        n = c.execute(text("SELECT COUNT(*) FROM copier_nodes")).scalar()
        assert n == 2                                   # root + former slave
        # The money assertion: a NEW node (id absent from copier_slaves) can take
        # a copier_position_map row — proves node_id now FKs copier_nodes, not
        # copier_slaves (review C1).
        c.execute(text("INSERT INTO copier_nodes (id, parent_id, name, terminal_path, login, "
                       "server, password, risk_pct, deviation_points, enabled, auto_close_orphans) "
                       "VALUES (99, NULL, 'new', 'C:/mt/new/t.exe', 999, 'S', 'p', 100, 20, 0, 0)"))
        c.execute(text("INSERT INTO copier_position_map (parent_ticket, node_id, kind, state) "
                       "VALUES (1, 99, 'position', 'open')"))   # must NOT raise FK error
```

> The implementer fills the legacy-DDL seed. If applying the revision from `baebae2cc222` is awkward in a unit test, an acceptable alternative is to hand-build the legacy tables + `alembic_version='baebae2cc222'` as shown, so `command.upgrade(cfg, "head")` runs exactly the one new revision.

Run: `cd backend && pytest tests/test_copier_migrate_upgrade.py -q`
Expected: PASS (no `IntegrityError` on the new-node map insert). This is the green gate for the FK re-point (C1) and SQLite-runnability (I4).

---

## Task 2: Rename the reuse layer to node terms

Mechanical rename of the existing, working per-event copy layer so it operates on a `CopierNode` and the re-keyed maps. No behavior change. Apply the **Rename map** from Global Constraints.

**Files:**
- Modify: `backend/copier/events.py` (comment only), `backend/copier/symbols.py`, `backend/copier/dblog.py`, `backend/copier/executor.py`
- Modify: `backend/tests/test_copier_symbols.py`, `backend/tests/test_copier_executor.py`, `backend/tests/test_copier_executor_pendings.py`

**Interfaces:**
- Produces: `resolve_symbol(db, mt5, node_id, parent_symbol) -> str | None`
- Produces: `log_event(db, event, *, parent_ticket=None, node_id=None, symbol=None, action=None, request=None, retcode=None, error=None, latency_ms=None, clamped=False)`
- Produces: `handle_event(mt5, db, node: CopierNode, ev: Event)`; `_handle_open/_handle_modify/_handle_partial_close/_handle_close/_handle_pending_*` all take `node`
- Produces: `reconcile_node_positions(mt5, db, node) -> dict`; `close_orphans(mt5, db, node) -> dict`; `process_commands(mt5, db, node)`

- [ ] **Step 1: Port the symbols test, run to fail**

In `backend/tests/test_copier_symbols.py` replace `CopierSymbolMap(slave_id=...)`/`resolve_symbol(db, mt5, slave_id, master_symbol)` with `node_id`/`parent_symbol`, and `.slave_symbol` asserts with `.local_symbol`.

Run: `cd backend && pytest tests/test_copier_symbols.py -q` → FAIL (signature mismatch).

- [ ] **Step 2: Rename in `symbols.py`**

`resolve_symbol(db, mt5, node_id, parent_symbol)`; query `CopierSymbolMap.filter_by(node_id=node_id, parent_symbol=parent_symbol)`; return `row.local_symbol`; on auto-map insert `CopierSymbolMap(node_id=node_id, parent_symbol=parent_symbol, local_symbol=resolved, source="auto")`. Update log strings `slave=` → `node=`.

Run: `cd backend && pytest tests/test_copier_symbols.py -q` → PASS.

- [ ] **Step 3: Rename in `dblog.py`**

`log_event(db, event, *, parent_ticket=None, node_id=None, ...)` inserting `CopierLog(event=..., parent_ticket=parent_ticket, node_id=node_id, ...)`. `beat`/`notify_admin` unchanged.

- [ ] **Step 4: Rename in `events.py`**

Change only the `Event.ticket` comment to `# this node's ticket` and the `snapshot_from_mt5` docstring "master state" → "this node's terminal state". No code change.

- [ ] **Step 5: Rename in `executor.py`**

Apply the rename map across the whole file:
- every `slave: CopierSlave` param → `node: CopierNode`; import `CopierNode` instead of `CopierSlave`.
- `slave.id`→`node.id`, `slave.name`→`node.name`, `slave.risk_pct`→`node.risk_pct`, `slave.deviation_points`→`node.deviation_points`.
- `CopierPositionMap.filter_by(slave_id=..., master_ticket=...)` → `node_id=..., parent_ticket=...`; `.slave_ticket`→`.node_ticket`; on insert `master_volume=`→`parent_volume=`, `slave_volume=`→`node_volume=`.
- every `log_event(..., master_ticket=ev.ticket, slave_id=slave.id, ...)` → `parent_ticket=ev.ticket, node_id=node.id`.
- `resolve_symbol(db, mt5, slave.id, ev.symbol)` → `resolve_symbol(db, mt5, node.id, ev.symbol)`.
- rename `reconcile_slave_positions` → `reconcile_node_positions` (same body, node terms; log event stays `"reconcile_closed"`).
- `process_commands`: the arg guard `args.get("slave_id") != slave.id` → `args.get("node_id") != node.id`; rename the command `"resync_slave"` → `"resync_node"` (single name — do NOT keep a `resync_slave` alias; the schema `Literal` rejects it, so it would be dead — review N1). The `magic`/`comment` still use `ev.ticket` (the parent's ticket at this hop) — correct and unchanged.

Representative example (the top of `_handle_open`, after rename):

```python
def _handle_open(mt5, db, node: CopierNode, ev: Event) -> None:
    started = time.monotonic()
    existing = (db.query(CopierPositionMap)
                  .filter_by(node_id=node.id, parent_ticket=ev.ticket, kind="position")
                  .first())
    if existing is not None:
        log_event(db, "duplicate_open_skipped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="open")
        return
    symbol = resolve_symbol(db, mt5, node.id, ev.symbol)
    ...
    vol, clamped = compute_slave_volume(
        ev.data["volume"], node.risk_pct, master_contract,
        info.trade_contract_size, info.volume_min, info.volume_max, info.volume_step)
    ...
    db.add(CopierPositionMap(parent_ticket=ev.ticket, node_id=node.id,
                             node_ticket=result.order, kind="position", state="open",
                             symbol=ev.symbol, parent_volume=ev.data["volume"],
                             node_volume=filled_vol))
```

Apply the identical rename to every other handler, `_close_volume`, `_map_row`, `close_orphans`, `reconcile_node_positions`, and `process_commands`. `handle_event`'s handler dict keys (the event kinds) are unchanged.

- [ ] **Step 6: Port the executor tests**

In `test_copier_executor.py` and `test_copier_executor_pendings.py`: replace `CopierSlave(...)` seeds with `CopierNode(...)`; `handle_event(mt5, db, slave, ev)` → `handle_event(mt5, db, node, ev)`; `CopierPositionMap(slave_id=, master_ticket=, slave_ticket=)` → `(node_id=, parent_ticket=, node_ticket=)`; `reconcile_slave_positions` → `reconcile_node_positions`; assert on `.node_ticket`/`.parent_ticket`/`.node_volume`.

- [ ] **Step 7: Run the executor tests — expect PASS**

Run: `cd backend && pytest tests/test_copier_executor.py tests/test_copier_executor_pendings.py -q`
Expected: PASS (behavior unchanged; only names moved).

---

## Task 3: C1 — re-scoped children reconcile

The master-side `reconcile` from the old `watcher.py` queried **all** open position-map rows globally — reused as-is in a multi-node daemon it would orphan (then, via `close_orphans`, **close**) live positions in unrelated subtrees. Re-scope it to a node's **direct children only**.

**Files:**
- Create: `backend/copier/reconcile.py`
- Create: `backend/tests/test_copier_reconcile.py`

**Interfaces:**
- Consumes: `Snapshot` (events.py); `CopierPositionMap`, `CopierNode` (models)
- Produces: `reconcile_children(db, snapshot, node_id: int, all_child_ids: list[int], enabled_child_ids: list[int]) -> None`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_copier_reconcile.py
from backend.copier.events import PosState, Snapshot
from backend.copier.reconcile import reconcile_children
from backend.models import CopierNode, CopierPositionMap

def _node(db, id, parent_id, enabled=True):
    n = CopierNode(id=id, name=f"n{id}", terminal_path=f"C:/mt/{id}/terminal64.exe",
                   login=id, server="S", password="pw", parent_id=parent_id, enabled=enabled)
    db.add(n); db.commit(); return n

def test_reconcile_only_touches_direct_children(db_session):
    # Tree: A(1) -> B(2) -> C(3). B's reconcile runs against B's terminal.
    _node(db_session, 1, None); _node(db_session, 2, 1); _node(db_session, 3, 2)
    # B's OWN mirror row (node_id=2) tracks A's ticket 500 — must NOT be touched
    # by B's reconcile (that belongs to A's reconcile).
    db_session.add(CopierPositionMap(node_id=2, parent_ticket=500, node_ticket=9001,
                                     kind="position", state="open", symbol="EURUSD"))
    # C's mirror row (node_id=3) tracks B's ticket 700, which IS gone from B's snapshot.
    db_session.add(CopierPositionMap(node_id=3, parent_ticket=700, node_ticket=9002,
                                     kind="position", state="open", symbol="EURUSD"))
    db_session.commit()
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})  # B holds 800, not 700
    reconcile_children(db_session, snap, node_id=2, all_child_ids=[3], enabled_child_ids=[3])

    own = db_session.query(CopierPositionMap).filter_by(node_id=2).one()
    # node_id=3 legitimately ends up with TWO rows (orphaned 700 + missed 800);
    # disambiguate by parent_ticket or .one() raises MultipleResultsFound.
    childrow = db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=700).one()
    assert own.state == "open"          # B's own row untouched (C1 — the money bug)
    assert childrow.state == "orphan"   # C's row orphaned: parent ticket 700 gone from B
    # B holds 800 with no child row for C -> C gets a 'missed'
    missed = db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=800).one()
    assert missed.state == "missed"

def test_disabled_child_still_orphaned_but_not_missed(db_session):
    # Parity with the old global reconcile (review Mi1): a DISABLED child's stale
    # rows still get orphaned (visible in the orphans panel), but no new 'missed'
    # rows are created for a disabled child.
    _node(db_session, 1, None); _node(db_session, 2, 1); _node(db_session, 3, 2, enabled=False)
    db_session.add(CopierPositionMap(node_id=3, parent_ticket=700, node_ticket=9002,
                                     kind="position", state="open", symbol="EURUSD"))
    db_session.commit()
    snap = Snapshot(positions={800: PosState("EURUSD", 0, 1.0, 0, 0, 1.1)})
    reconcile_children(db_session, snap, node_id=2, all_child_ids=[3], enabled_child_ids=[])
    assert db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=700).one().state == "orphan"
    assert db_session.query(CopierPositionMap).filter_by(node_id=3, parent_ticket=800).first() is None
```

- [ ] **Step 2: Run — expect ImportError**

Run: `cd backend && pytest tests/test_copier_reconcile.py -q` → FAIL (no module).

- [ ] **Step 3: Implement `backend/copier/reconcile.py`**

```python
"""Per-node reconcile: parent-side view. Scoped to a node's DIRECT CHILDREN —
NEVER a global position-map query (that would orphan, then close, live
positions in unrelated subtrees — review finding C1). A node's watcher-half
calls this against its OWN terminal snapshot; the parent_ticket of a child's
row is one of THIS node's tickets."""
from .events import Snapshot
from ..models import CopierPositionMap


def reconcile_children(db, snapshot: Snapshot, node_id: int,
                       all_child_ids: list[int], enabled_child_ids: list[int]) -> None:
    """Startup / re-arm pass for one node. No events emitted. Scoped to THIS
    node's children (review C1 — NEVER a global query).
    - a child's open map row whose parent ticket (one of THIS node's tickets) is
      gone from the snapshot -> 'orphan'. Checked for ALL children (incl.
      disabled) so a paused child's stale rows still surface in the orphans panel
      (parity with the old global reconcile — review Mi1).
    - a position on THIS node's terminal with no child map row -> 'missed', per
      ENABLED child only (a disabled child gets no new missed rows)."""
    orphan_ids = set(all_child_ids)
    missed_ids = set(enabled_child_ids)
    # Only rows belonging to THIS node's children. Leaf (no children) -> no-op.
    open_rows = (db.query(CopierPositionMap)
                   .filter(CopierPositionMap.state == "open",
                           CopierPositionMap.node_id.in_(orphan_ids or [-1]))
                   .all())
    mapped = set()
    for row in open_rows:
        mapped.add((row.parent_ticket, row.node_id, row.kind))
        live = (row.parent_ticket in snapshot.positions if row.kind == "position"
                else row.parent_ticket in snapshot.pendings)
        if not live:
            row.state = "orphan"
    for ticket, pos in snapshot.positions.items():
        for cid in missed_ids:
            if (ticket, cid, "position") not in mapped:
                exists = (db.query(CopierPositionMap)
                            .filter_by(parent_ticket=ticket, node_id=cid, kind="position")
                            .first())
                if not exists:
                    db.add(CopierPositionMap(parent_ticket=ticket, node_id=cid,
                                             kind="position", state="missed",
                                             symbol=pos.symbol, parent_volume=pos.volume))
    db.commit()
```

- [ ] **Step 4: Run — expect PASS**

Run: `cd backend && pytest tests/test_copier_reconcile.py -q` → PASS.

---

## Task 4: `run_node` merged loop

One process per node running the watcher-half and/or executor-half against its single terminal. Absorbs the old `watcher.py` poll/diff/debounce logic; replaces `run_executor`. Adds: startup queue flush (I7), startup node-side reconcile (M9), non-blocking bounded drain (M10), global+per-node arm gate (I2), heartbeat every cycle even during a long fill-sync (I6).

**Files:**
- Create: `backend/copier/node.py`
- Delete: `backend/copier/watcher.py`
- Create: `backend/tests/test_copier_node.py`
- Delete: `backend/tests/test_copier_watcher.py` (cases ported below)

**Interfaces:**
- Consumes: `diff_snapshots`, `Snapshot`, `snapshot_from_mt5` (events/diff), `Debouncer` (debounce), `reconcile_children` (reconcile), `handle_event`, `reconcile_node_positions`, `process_commands` (executor), `ensure_ready` (terminal), `beat`, `log_event` (dblog), `CopierNode`, `CopierControl`.
- Produces: `run_node(node_id, inbound, child_queues, stop_event)`; `NodeState`; `watch_step(mt5, db, node, state, child_queues, now)`; `execute_drain(mt5, db, node, inbound, armed, max_batch=64)`; `is_armed(db, node) -> bool`; `flush_queue(q)`.

- [ ] **Step 1: Write failing tests (ported from watcher + new merge cases)**

Create `backend/tests/test_copier_node.py`. Port the pure watch-half cases from `test_copier_watcher.py` (rename `poll_cycle`→`watch_step`, `reconcile`→`reconcile_children` scoping, seed `CopierNode` with children, queues keyed by child id), and add the merge-specific cases:

```python
import queue as queue_mod
from unittest.mock import MagicMock
from backend.copier.node import execute_drain, flush_queue, is_armed, NodeState, watch_step
from backend.copier.events import PosState, Snapshot
from backend.models import CopierNode, CopierControl, CopierPositionMap

class FakeQueue:
    def __init__(self, items=None): self.items = list(items or [])
    def put(self, x): self.items.append(x)
    def get_nowait(self):
        if not self.items: raise queue_mod.Empty
        return self.items.pop(0)

def _armed_control(db, armed=True):
    db.add(CopierControl(id=1, armed=armed)); db.commit()

def _node(db, id=2, parent_id=1, enabled=True):
    db.add(CopierNode(id=id, name=f"n{id}", terminal_path=f"C:/mt/{id}/t.exe",
                      login=id, server="S", password="pw", parent_id=parent_id, enabled=enabled))
    db.commit()
    return db.get(CopierNode, id)

def test_is_armed_requires_global_and_node(db_session):
    n = _node(db_session, enabled=True)
    _armed_control(db_session, armed=False)
    assert is_armed(db_session, n) is False          # global disarmed -> frozen
    db_session.query(CopierControl).filter_by(id=1).update({"armed": True}); db_session.commit()
    assert is_armed(db_session, n) is True
    n.enabled = False; db_session.commit()
    assert is_armed(db_session, n) is False           # node disabled -> frozen

def test_execute_drain_discards_when_not_armed(db_session):
    n = _node(db_session)
    applied = []
    ev = MagicMock(kind="position_opened", ticket=1, symbol="EURUSD")
    q = FakeQueue([ev, ev])
    # not armed: drains (queue emptied) but does NOT apply
    execute_drain(MagicMock(), db_session, n, q, armed=False,
                  _handle=lambda *a: applied.append(a))
    assert q.items == [] and applied == []

def test_execute_drain_applies_bounded_batch_when_armed(db_session):
    n = _node(db_session)
    applied = []
    evs = [MagicMock(kind="position_opened", ticket=i, symbol="X") for i in range(100)]
    q = FakeQueue(list(evs))
    execute_drain(MagicMock(), db_session, n, q, armed=True, max_batch=64,
                  _handle=lambda mt5, db, node, ev: applied.append(ev))
    assert len(applied) == 64 and len(q.items) == 36     # bounded

def test_flush_queue_empties(db_session):
    q = FakeQueue([1, 2, 3]); flush_queue(q); assert q.items == []

def test_watch_step_fans_out_to_children_only_when_armed(db_session):
    # Node B(2) with child C(3). First step reconciles (no emit); second emits.
    _armed_control(db_session, armed=True)
    _node(db_session, id=2, parent_id=1); _node(db_session, id=3, parent_id=2)
    qC = FakeQueue()
    state = NodeState()
    mt5 = _mt5_holding({})                       # helper below, B holds nothing
    watch_step(mt5, db_session, db_session.get(CopierNode, 2), state, {3: qC}, now=0.0)
    watch_step(_mt5_holding({11: _pos()}), db_session, db_session.get(CopierNode, 2),
               state, {3: qC}, now=1.0)
    assert [e.kind for e in qC.items] == ["position_opened"]
```

(Provide `_mt5_holding` / `_pos` helpers mirroring `test_copier_watcher.py`'s `_mt5_with`/`_pos`, with `account_info().login` matching the node's login so `snapshot_from_mt5`'s identity guard passes.)

- [ ] **Step 2: Run — expect ImportError**

Run: `cd backend && pytest tests/test_copier_node.py -q` → FAIL (no module).

- [ ] **Step 3: Implement `backend/copier/node.py`**

```python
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
from .dblog import beat, log_event
from .events import Snapshot, snapshot_from_mt5
from .executor import handle_event, process_commands, reconcile_node_positions
from .reconcile import reconcile_children
from .terminal import ensure_ready

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 0.3
CONFIG_REFRESH_S = 3.0
HOUSE_S = 3.0
RECONCILE_S = 30.0
DISCONNECT_REARM_S = 90.0
WEDGE_RECOVER_S = 60.0            # re-run ensure_ready after this long unreadable (I1)
_MODIFY_KINDS = {"position_modified", "pending_modified"}
_VOLUME_KINDS = {"position_opened", "pending_placed", "pending_filled"}
_TERMINAL_KINDS = {"position_closed", "pending_deleted", "pending_filled"}


class NodeState:
    def __init__(self):
        self.prev: Snapshot | None = None
        self.debouncer = Debouncer(window_s=0.5)
        self.disconnect_since: float | None = None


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
            # pending_filled can block up to FILL_SYNC_TIMEOUT_S (10s) inside
            # fill-sync. Cap ONE such event per cycle so the loop returns to beat
            # the heartbeat well within the supervisor's 30s staleness kill —
            # otherwise several queued fills back-to-back (~30s) trip the watchdog
            # mid-fill and kill_terminal a terminal that is deciding a market
            # entry (review I2).
            if getattr(ev, "kind", None) == "pending_filled":
                return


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
            log_event(db, ev.kind, parent_ticket=ev.ticket, node_id=node.id,
                      symbol=ev.symbol, request=json.dumps(ev.data))
            for q in child_queues.values():
                q.put(ev)
        except Exception:
            logger.exception("[node %s] fan-out failed for %s ticket %s",
                             node.id, ev.kind, ev.ticket)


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
        if is_root and _root_write_capable(mt5, node):
            # A root must be read-only (investor pw). If its terminal is trade-
            # capable, refuse to run rather than leave the real source writable (I6).
            beat(db, component, state="error", detail=json.dumps(
                {"error": "root_write_capable — use an investor (read-only) password"}))
            logger.error("[%s] root terminal appears write-capable; refusing to run", node.name)
            return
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
        flush_queue(inbound) if inbound is not None else None

        state = NodeState()
        last_house = last_reconcile = last_cfg = 0.0
        recovery_anchor = None                 # wedge-recovery window start (watcher-half)
        while not stop_event.is_set():
            now = time.monotonic()
            if now - last_cfg >= CONFIG_REFRESH_S:
                db.expire_all(); node = db.get(CopierNode, node_id); last_cfg = now
            armed = is_armed(db, node)
            # Heartbeat FIRST, before the (possibly blocking) executor-half, so a
            # single ~10s fill-sync this cycle cannot delay the beat past the
            # supervisor's 30s staleness kill. `execute_drain` caps fill-syncs to
            # one per cycle (I2); combined, the beat is always <~10s stale.
            if now - last_house >= HOUSE_S:
                process_commands(mt5, db, node)
                ti = mt5.terminal_info()
                connected = bool(ti and ti.connected)
                # A responsive-but-wedged terminal (watch_step reads None) is set
                # via state.disconnect_since — surface it as error so the admin
                # page shows the wedge (I1).
                wedged = bool(child_queues) and state.disconnect_since is not None
                beat(db, component,
                     state="error" if (not connected or wedged) else ("ok" if node.enabled else "stopped"),
                     detail=json.dumps({"connected": connected, "is_root": is_root,
                                        "enabled": node.enabled, "wedged": wedged,
                                        "equity": getattr(mt5.account_info(), "equity", None)}))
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
            # Wedge self-heal (review I1) — ports run_watcher's self-heal that this
            # merge dropped. A responsive-but-wedged terminal makes watch_step set
            # disconnect_since and return while the heartbeat above stays fresh, so
            # the supervisor watchdog never fires and the whole subtree goes dark.
            # After WEDGE_RECOVER_S re-run ensure_ready once per window.
            if child_queues and state.disconnect_since is not None:
                if recovery_anchor is None:
                    recovery_anchor = state.disconnect_since
                if now - recovery_anchor >= WEDGE_RECOVER_S:
                    logger.warning("[%s] terminal unreadable %.0fs — re-running ensure_ready",
                                   component, now - state.disconnect_since)
                    try:
                        ensure_ready(mt5, node.terminal_path, node.login, node.password,
                                     node.server, node.name)
                    except Exception:
                        logger.exception("[%s] wedge recovery attempt crashed", component)
                    recovery_anchor = now          # one attempt per window
            else:
                recovery_anchor = None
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
```

> **Blocking / heartbeat (reviews I1, I2):** `_handle_pending_filled` can block up to `FILL_SYNC_TIMEOUT_S=10s`. The loop now (a) emits the heartbeat **before** the drain, and (b) caps `execute_drain` to **one** `pending_filled` per cycle, so the beat is at most ~10s stale — safe vs the supervisor's `STALE_AFTER_S=30`. Do NOT remove either guard or raise `max_batch` such that multiple fill-syncs run in one cycle. The wedge self-heal re-runs `ensure_ready` after 60s of an unreadable terminal on a node with children (a leaf never had watcher-half wedge detection — same as the old executor, not a regression). If a future change lengthens fill-sync, move it to a cross-cycle state machine (out of scope here).

- [ ] **Step 1b: Add failing tests for the fill-sync cap and wedge self-heal**

Append to `test_copier_node.py`:

```python
def test_execute_drain_caps_one_fill_sync_per_cycle(db_session):
    n = _node(db_session)
    handled = []
    evs = [MagicMock(kind="pending_filled", ticket=1, symbol="X"),
           MagicMock(kind="position_opened", ticket=2, symbol="X")]
    q = FakeQueue(list(evs))
    execute_drain(MagicMock(), db_session, n, q, armed=True,
                  _handle=lambda mt5, db, node, ev: handled.append(ev.kind))
    assert handled == ["pending_filled"]          # returned after the fill; second event left
    assert len(q.items) == 1
```

For the wedge self-heal, a focused test of `run_node` is heavy (it owns the process loop); instead assert the *decision* is present by extracting the "should re-run ensure_ready" predicate if the implementer factors one out, or cover it in the Task 8 local-stand run (step 4 already stops/wedges a terminal). Minimum: a code-review check that `WEDGE_RECOVER_S` recovery is wired for `child_queues` nodes.

- [ ] **Step 4: Run node tests — expect PASS; then run the ported watch cases**

Run: `cd backend && pytest tests/test_copier_node.py -q`
Expected: PASS. Delete `backend/tests/test_copier_watcher.py`.

---

## Task 5: Supervisor — tree, per-edge queues, respawn, control

Generalise the supervisor from "watcher + one executor per slave" to "one `run_node` per node, wired along tree edges."

**Files:**
- Modify: `backend/copier/supervisor.py`
- Modify: `backend/tests/test_copier_supervisor.py`

**Interfaces:**
- Consumes: `run_node` (node.py), `CopierNode`, `CopierStatus`, `kill_terminal`, `beat`.
- Produces (pure helpers, unit-tested): `build_edges(nodes) -> dict`; `wire_node(node, edges, queues) -> (inbound, child_map)`; `node_respawn_reason(spawned_parent, current_parent, spawned_conn, current_conn, spawned_children, current_children) -> str | None`.

- [ ] **Step 1: Write failing tests for the pure helpers**

```python
# additions to backend/tests/test_copier_supervisor.py
from backend.copier.supervisor import build_edges, node_respawn_reason

class N:  # tiny stand-in for a CopierNode row
    def __init__(self, id, parent_id): self.id, self.parent_id = id, parent_id

def test_build_edges_groups_children_by_parent():
    nodes = [N(1, None), N(2, 1), N(3, 2), N(4, 2)]
    assert build_edges(nodes) == {None: [1], 1: [2], 2: [3, 4]}

def test_respawn_on_parent_change():
    assert node_respawn_reason(spawned_parent=1, current_parent=9,
                               spawned_conn=("p",1,"S"), current_conn=("p",1,"S"),
                               spawned_children={2}, current_children={2}) == "parent changed"

def test_respawn_on_child_set_change():
    assert node_respawn_reason(1, 1, ("p",1,"S"), ("p",1,"S"), {2}, {2, 3}) == "child set changed"

def test_no_respawn_when_stable():
    assert node_respawn_reason(1, 1, ("p",1,"S"), ("p",1,"S"), {2}, {2}) is None

def test_first_child_gained_triggers_respawn():          # {} -> {3}
    assert node_respawn_reason(1, 1, ("p",1,"S"), ("p",1,"S"), set(), {3}) == "child set changed"

def test_wire_node_root_no_inbound_maps_children_leaf_reverse():
    from backend.copier.supervisor import wire_node
    q = {1: "q1", 2: "q2", 3: "q3"}
    edges = {None: [1], 1: [2, 3]}
    inbound, cmap = wire_node(N(1, None), edges, q)      # root
    assert inbound is None and cmap == {2: "q2", 3: "q3"}
    inbound2, cmap2 = wire_node(N(2, 1), edges, q)       # leaf
    assert inbound2 == "q2" and cmap2 == {}
```

- [ ] **Step 2: Run — expect ImportError/fail**

Run: `cd backend && pytest tests/test_copier_supervisor.py -q -k "edges or respawn"` → FAIL.

- [ ] **Step 3: Rewrite `supervisor.py`**

Keep the existing scaffolding (`_Child`, `is_stale`, `prune_log`, `escalate_backoff`, `past_startup_grace`, the backoff/staleness/kill_terminal watchdog, `STALE_AFTER_S`, `STARTUP_GRACE_S`). Replace the desired-children construction. New pure helpers + the spawn logic:

```python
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
```

Add `wire_node` (pure) and add `spawned_parent`/`spawned_children` attributes to `_Child.__init__` (default `None`/`set()`):

```python
def wire_node(node, edges, queues) -> tuple:
    """(inbound, child_map) for one node. Root (parent_id None) has no inbound;
    child_map targets each child's inbound queue. All queues are created before
    this is called, so a parent never references a missing child queue."""
    inbound = queues[node.id] if node.parent_id is not None else None
    child_map = {cid: queues[cid] for cid in edges.get(node.id, [])}
    return inbound, child_map
```

Main loop, replacing the old master/executor desired-children block (concrete — do NOT leave as prose):

```python
nodes = db.query(CopierNode).all()
edges = build_edges(nodes)
live_ids = {n.id for n in nodes}
for n in nodes:                       # one inbound queue per node, ALL created
    queues.setdefault(n.id, ctx.Queue())   # before any child_map is built (no race)
for dead in [q for q in list(queues) if q not in live_ids]:
    queues.pop(dead, None)

desired = {}
for n in nodes:
    comp = f"node_{n.id}"
    conn = (n.terminal_path, n.login, n.server)
    inbound, child_map = wire_node(n, edges, queues)
    child_ids = set(edges.get(n.id, []))
    child = children.get(comp)
    if child is not None:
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
```

Then retire children whose node was deleted, and `(re)spawn / monitor / kill` **exactly as today** (staleness watchdog past `STARTUP_GRACE_S`, backoff, `kill_terminal(child.terminal_path)`), keyed by `node_<id>`. Supervisor heartbeat `beat(db, "supervisor", ...)` unchanged.

> Reads of `CopierControl` are NOT needed in the supervisor — arming is enforced inside each `run_node` via `is_armed`. The supervisor spawns processes regardless of arm state (a disarmed daemon still runs, just applies/emits nothing), matching how enabled/disabled slaves are still spawned today.

- [ ] **Step 4: Run supervisor tests — expect PASS**

Run: `cd backend && pytest tests/test_copier_supervisor.py -q`
Expected: PASS. Port any existing cases that referenced `run_watcher`/`slave_<id>` to `run_node`/`node_<id>`.

---

## Task 6: Schemas + node router + validation + control

Replace the master/slave endpoints with node CRUD + tree/status keyed by node, the global arm toggle, and carry the identity guards forward while adding cycle + delete-guard.

**Files:**
- Modify: `backend/schemas.py:655-724`
- Modify: `backend/routers/copier.py`
- Modify: `backend/tests/test_copier_router.py`

**Interfaces:**
- Produces schemas: `CopierNodeIn`, `CopierNodeUpdate`, `CopierNodeOut`, `CopierTreeNodeOut`, `CopierControlOut`, `CopierSymbolMapIn` (node_id/parent_symbol/local_symbol), `CopierCommandIn` (`resync_node`|`close_orphans`|`test_connection`), `CopierArmIn`.
- Produces endpoints: `GET/POST /nodes`, `PUT/DELETE /nodes/{id}`, `GET /tree`, `GET /status`, `POST /arm`, `GET /control`, symbol-map + log + command (node-keyed).

- [ ] **Step 1: Write failing router tests**

```python
# key cases in backend/tests/test_copier_router.py (adapt fixtures/auth to existing pattern)
def test_create_root_then_child(client, admin_auth):
    r = client.post("/admin/copier/nodes", json={"name":"A","terminal_path":"C:/mt/A/t.exe",
        "login":100,"server":"S","password":"inv"}, headers=admin_auth)
    root_id = r.json()["id"]
    r2 = client.post("/admin/copier/nodes", json={"name":"B","terminal_path":"C:/mt/B/t.exe",
        "login":200,"server":"S","password":"tr","parent_id":root_id}, headers=admin_auth)
    assert r2.status_code == 200 and r2.json()["parent_id"] == root_id

def test_cycle_rejected(client, admin_auth):
    a = client.post("/admin/copier/nodes", json={...A...}, headers=admin_auth).json()["id"]
    b = client.post("/admin/copier/nodes", json={...B, parent_id=a...}, headers=admin_auth).json()["id"]
    # make A's parent = B -> A->B->A cycle
    r = client.put(f"/admin/copier/nodes/{a}", json={"parent_id": b}, headers=admin_auth)
    assert r.status_code == 400 and "cycle" in r.json()["detail"].lower()

def test_self_parent_rejected(client, admin_auth):
    a = client.post("/admin/copier/nodes", json={...A...}, headers=admin_auth).json()["id"]
    r = client.put(f"/admin/copier/nodes/{a}", json={"parent_id": a}, headers=admin_auth)
    assert r.status_code == 400

def test_identity_collision_rejected(client, admin_auth):
    client.post("/admin/copier/nodes", json={"name":"A","terminal_path":"C:/mt/A/t.exe",
        "login":100,"server":"S","password":"p"}, headers=admin_auth)
    r = client.post("/admin/copier/nodes", json={"name":"B","terminal_path":"C:/mt/A/t.exe",  # same terminal
        "login":200,"server":"S","password":"p"}, headers=admin_auth)
    assert r.status_code == 400

def test_delete_with_children_blocked(client, admin_auth):
    a = client.post("/admin/copier/nodes", json={...A...}, headers=admin_auth).json()["id"]
    client.post("/admin/copier/nodes", json={...B, parent_id=a...}, headers=admin_auth)
    r = client.delete(f"/admin/copier/nodes/{a}", headers=admin_auth)
    assert r.status_code == 400 and "child" in r.json()["detail"].lower()

def test_arm_toggle(client, admin_auth):
    assert client.post("/admin/copier/arm", json={"armed": True}, headers=admin_auth).json()["armed"] is True
```

- [ ] **Step 2: Run — expect failures (endpoints don't exist / 404)**

Run: `cd backend && pytest tests/test_copier_router.py -q` → FAIL.

- [ ] **Step 3: Replace the copier schemas (`backend/schemas.py:655-724`)**

```python
class CopierNodeIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    terminal_path: str = Field(min_length=1)
    login: int = Field(ge=1)
    server: str = Field(min_length=1)
    password: str | None = None                 # required on create (router 400s)
    parent_id: int | None = None                # None = root
    risk_pct: int = Field(default=100, ge=1, le=1000)
    deviation_points: int = Field(default=20, ge=0, le=1000)
    auto_close_orphans: bool = False

class CopierNodeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    terminal_path: str | None = Field(default=None, min_length=1)
    login: int | None = Field(default=None, ge=1)
    server: str | None = Field(default=None, min_length=1)
    password: str | None = None
    parent_id: int | None = None                # note: cannot distinguish "set root" from "unchanged"; see router
    risk_pct: int | None = Field(default=None, ge=1, le=1000)
    deviation_points: int | None = Field(default=None, ge=0, le=1000)
    enabled: bool | None = None
    auto_close_orphans: bool | None = None

class CopierNodeOut(BaseModel):
    id: int
    parent_id: int | None
    name: str
    terminal_path: str
    login: int
    server: str
    risk_pct: int
    deviation_points: int
    enabled: bool
    auto_close_orphans: bool
    margin_mode: str | None
    has_password: bool
    model_config = {"from_attributes": True}

class CopierControlOut(BaseModel):
    armed: bool
    model_config = {"from_attributes": True}

class CopierArmIn(BaseModel):
    armed: bool

class CopierSymbolMapIn(BaseModel):
    node_id: int
    parent_symbol: str = Field(min_length=1, max_length=32)
    local_symbol: str = Field(min_length=1, max_length=32)

class CopierCommandIn(BaseModel):
    cmd: Literal["test_connection", "close_orphans", "resync_node"]
    args: dict = {}
```

Drop `CopierMasterIn/Out`, `CopierSlaveIn/Out/Update`, `CopierToggleIn`.

- [ ] **Step 4: Rewrite `backend/routers/copier.py`**

Full CRUD + validation. Key helpers (complete code):

```python
def _norm_path(p: str) -> str:
    return ntpath.normcase(ntpath.normpath(p)) if p else p

def _ancestors(db, node_id: int) -> list:
    """Walk parent chain from node_id upward; returns the list of ancestor rows."""
    out, seen, cur = [], set(), db.get(CopierNode, node_id)
    while cur and cur.parent_id is not None and cur.parent_id not in seen:
        seen.add(cur.parent_id)
        cur = db.get(CopierNode, cur.parent_id)
        if cur:
            out.append(cur)
    return out

def _would_cycle(db, node_id: int, new_parent_id: int) -> bool:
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

def _validate_identity(db, terminal_path, login, server, parent_id, exclude_id):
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
```

Endpoints (complete list; bodies follow the existing style — `require_admin`, `get_db`):

- `GET /nodes` → `list[CopierNodeOut]` (order by id), `has_password=bool(n.password)`.
- `POST /nodes` → create; 400 if no password; if `parent_id` set, 404 if parent missing; `_validate_identity(...)`; `_would_cycle` not needed on create (new id can't be an ancestor) but reject `parent_id == <about-to-be id>` is impossible pre-insert — skip. Persist, return row.
- `PUT /nodes/{id}` — use `model_dump(exclude_unset=True)`, which **does** distinguish an explicit `null` from an omitted field (Pydantic v2 — review I5; the old `update_slave` relied on this). Do **NOT** port the old blanket `{k:v for k,v if v is not None}` filter — it silently swallows a `parent_id: null` demotion-to-root. Handle `parent_id` explicitly:

```python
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
db.commit(); db.refresh(s)
return s
```

> **I6 (residual, not fully closed by the re-prompt):** the password re-prompt on a root-ness flip reduces accidental reuse but does NOT guarantee a root is read-only — MT5 does not expose investor-vs-trade at the API, and `ensure_ready` only checks connected+account (terminal.py:60-105). `run_node`'s root branch adds a best-effort capability probe (Task 4) and the runbook/UI document the residual risk (Task 8). Do not present the re-prompt as fully closing I5.
- `DELETE /nodes/{id}` → 404 if missing; **if it has children (`db.query(CopierNode).filter_by(parent_id=id).first()`) → 400 "reparent or delete child accounts first"**; else delete, remove its `CopierStatus` row `component=f"node_{id}"`, commit.
- `GET /tree` → nodes as `CopierTreeNodeOut` list (id, parent_id, name, login, server, enabled, risk_pct, margin_mode) — the frontend builds the tree from parent_id.
- `POST /arm` (`CopierArmIn`) → upsert `CopierControl(id=1)`, set `armed`, return `{"armed": ...}`.
- `GET /control` → `CopierControlOut` (armed; default false if row missing).
- `GET /status` → like today but: iterate nodes (not slaves); per node `open_copies = CopierPositionMap.filter_by(node_id=n.id, state="open").count()`; orphans/missed use `node_id`/`parent_ticket`; `daemon_alive` from the `supervisor` component; add `"armed": bool(control.armed)`. Component staleness unchanged (`STATUS_STALE_S`).
- `GET /symbol-map`, `POST /symbol-map` (validate `node_id` exists), `DELETE /symbol-map/{id}` — node-keyed, `local_symbol`.
- `GET /log` — filter param renamed `slave_id`→`node_id`; item fields `parent_ticket`/`node_id`.
- `POST /command`, `GET /command/{id}` — unchanged except `resync_node`.

Update the import block: `from ..models import (CopierCommand, CopierControl, CopierLog, CopierNode, CopierPositionMap, CopierStatus, CopierSymbolMap, User)`.

- [ ] **Step 5: Port `test_copier_router.py` and run — expect PASS**

Run: `cd backend && pytest tests/test_copier_router.py -q`
Expected: PASS. Remove old master/slave endpoint tests; keep symbol-map/log/command cases ported to node terms.

---

## Task 7: Frontend tree UI

**Files:**
- Modify: `frontend/lib/queries.ts:612-680` (copier section)
- Modify: `frontend/app/admin/copier/page.tsx`

**Interfaces:**
- Produces hooks: `useCopierTree()`, `useCopierStatus()` (now node-keyed + `armed`), `useCopierControl()`, node CRUD mutations, `useCopierArm()`.

- [ ] **Step 1: Replace the copier types + hooks in `queries.ts`**

Replace `CopierSlave`/`CopierMasterData` interfaces and `useCopierMaster`/`useCopierSlaves` with:

```ts
export interface CopierNode {
  id: number; parent_id: number | null; name: string;
  terminal_path: string; login: number; server: string;
  risk_pct: number; deviation_points: number; enabled: boolean;
  auto_close_orphans: boolean; margin_mode: string | null; has_password: boolean;
}
export interface CopierStatusData {
  armed: boolean; daemon_alive: boolean;
  components: { component: string; state: string; detail: unknown; last_beat: string; stale: boolean }[];
  nodes: { id: number; name: string; parent_id: number | null; enabled: boolean;
           risk_pct: number; margin_mode: string | null; open_copies: number }[];
  orphans: { id: number; node_id: number; parent_ticket: number; node_ticket: number | null; symbol: string }[];
  missed: { id: number; node_id: number; parent_ticket: number; symbol: string }[];
  unmapped_symbols: string[];
}
export function useCopierTree() {
  return useQuery({ queryKey: ["copier","tree"],
    queryFn: () => api.get<CopierNode[]>("/admin/copier/tree").then(r => r.data),
    refetchInterval: 5000 });
}
export function useCopierArm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (armed: boolean) => api.post("/admin/copier/arm", { armed }).then(r => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }) });
}
```

Keep `useCopierStatus`/`useCopierLog`/`useCopierSymbolMap` (retarget types). Add node create/update/delete mutations mirroring the old slave mutations against `/admin/copier/nodes`.

- [ ] **Step 2: Rewrite `page.tsx` as a tree**

Render nodes grouped by `parent_id` into an indented tree (root(s) first, recurse children). Each node row: name/login/server, `enabled` switch, `risk %`, status badge from `status.components.find(c => c.component === "node_"+id)` with the existing `stale`/`DAEMON DOWN` treatment, and per-node open-copies. Add-node form takes a **parent** select (existing nodes, plus "— (root)") and the role-appropriate password label (investor vs trade based on whether parent is empty). Add a prominent **global Arm/Disarm** button bound to `useCopierArm()` reflecting `status.armed`. Keep the orphans/missed/unmapped/log panels (retargeted to node fields).

> **Command args (review Mi3):** the copy/orphan/resync command buttons must POST `{"cmd": "...", "args": {"node_id": <id>}}` — the executor's `process_commands` now matches on `node_id` (Task 2), so a leftover `{"slave_id": …}` would silently match no node and never run.
> **Arm + enable (review Mi4):** `is_armed = CopierControl.armed AND node.enabled`. The UI should make clear that copying needs BOTH the global switch armed AND the node (and its ancestors) enabled — arming globally while a node is disabled copies nothing. Surface a hint when `status.armed` is true but a node is disabled.

- [ ] **Step 3: Typecheck + lint**

Run: `cd frontend && npm run build` (or `npx tsc --noEmit`) and `npm run lint`.
Expected: no type/lint errors. (UI behavior is verified live in Task 8.)

---

## Task 8: Prod migration runbook + docs + local-stand live test

**Files:**
- Modify: `plans/copier_prod_launch.md`
- Modify: `CLAUDE.md` (the `#### Copier` section)
- Modify: `docs/superpowers/specs/2026-07-12-copier-cascade-multimaster-design.md` (§8 mechanism note)

- [ ] **Step 1: Correct spec §8 mechanism note**

Add to the spec §8: "Verified during planning: copier tables are Alembic/`create_all`-managed, NOT in `main.py`'s raw-DDL block; the migration is one Alembic revision (`down_revision='baebae2cc222'`) calling the idempotent `migrate_to_nodes`, plus a standalone `python -m backend.copier.migrate_nodes` for a manual prod run."

- [ ] **Step 2: Update `CLAUDE.md` copier section**

Replace the master/slaves description with the node-tree model: `CopierNode` (self-referential `parent_id`), `CopierControl` global arm switch, one `run_node` process per node (watcher-half + executor-half), per-edge queues, re-scoped `reconcile_children`, node-keyed heartbeats `node_<id>`. Reference this plan + the spec.

- [ ] **Step 3: Write the prod migration runbook step**

Add to `plans/copier_prod_launch.md` a **cascade upgrade** section (Russian, matching the file's style):
1. Stop the copier daemon (Ctrl-C in its window) and confirm no `terminal64.exe` under `C:\mt5_copier\` remain if reconfiguring.
2. Back up the DB (`pg_dump -Fc`).
3. `git pull` on prod; `pip install -r backend/requirements.txt` (no new deps expected).
4. Confirm alembic state: `alembic -c backend/alembic.ini current` → expect `baebae2cc222`.
5. Apply: `alembic -c backend/alembic.ini upgrade head`. If prod is NOT alembic-wired for copier, fallback: apply the revision's DDL by hand then `python -m backend.copier.migrate_nodes`.
6. Verify (Postgres):
   - `SELECT id, parent_id, name FROM copier_nodes;` shows the root (parent NULL) + former slaves; `SELECT armed FROM copier_control;` = false.
   - **Sequence resynced (review C3):** `SELECT nextval(pg_get_serial_sequence('copier_nodes','id'));` returns > MAX(id) (the migration calls `setval`). If not, the first UI-created node will PK-collide — re-run the setval.
   - **FK re-pointed (review C1):** `\d copier_position_map` shows the `node_id` FK now references `copier_nodes`, not `copier_slaves`.
7. Restart the backend; open `/admin/copier` — the tree shows the migrated nodes, daemon shows DOWN until the daemon is started.
8. Start the daemon (`copier.bat`); once nodes beat green: ensure each node you want active is **enabled** (the migration disarms the global switch and preserves each account's previous `enabled` flag — the root from the old master, each child from its old slave row; nothing copies while disarmed), then **Arm** the global switch. Copying needs BOTH armed AND per-node enabled (review Mi4).
9. **Root read-only (review I6):** confirm the root node's terminal uses the **investor** password. If the daemon logs `root_write_capable`, the root has a trade-capable credential — stop and re-enter the investor password before arming. The capability probe is best-effort; treat the investor-password discipline as the real guarantee.

- [ ] **Step 4: Local-stand live test (on `F:\mt5_copier`)**

Using the two portable terminals from the local stand, build a 3-level chain A→B→C (A root/investor, B child-of-A + parent-of-C, C child-of-B). With the daemon running and the global switch armed:
1. Open a trade on A → appears on B (~0.3s) then C (~0.6s).
2. Modify SL on B by hand → propagates to C, not to A.
3. Partial-close on A → cascades to B then C.
4. Stop B's process mid-trade, let A close+reopen, restart B → confirm B does NOT replay the stale A events (I7 flush): no ghost position on B/C.
5. Disarm the global switch → new actions on A do nothing; re-arm → resumes.
Record the results in memory (`project_copier_local_test.md`).

- [ ] **Step 5: Focused full-copier test sweep**

Run: `cd backend && pytest tests/test_copier_models.py tests/test_copier_migrate_nodes.py tests/test_copier_reconcile.py tests/test_copier_node.py tests/test_copier_executor.py tests/test_copier_executor_pendings.py tests/test_copier_symbols.py tests/test_copier_supervisor.py tests/test_copier_router.py -q`
Expected: all PASS. This is the batch to green before presenting for the single user-authorized commit.

---

## Self-Review (completed during authoring)

- **Spec coverage:** §1/§3 tree+cascade → Tasks 1,4,5; §5.1 CopierNode → Task 1; §5.2 CopierControl → Tasks 1,6; §5.3 re-keyed tables → Tasks 1,2; §6.1 run_node (C1, I2, I6, I7, M9, M10) → Tasks 3,4; §6.2 validation (cycle, identity I3, delete-guard, self-parent N15, capability I5) → Task 6; §6.3 respawn → Task 5; §7 subtree isolation → Tasks 3,4; §8 migration → Tasks 1,8; §9 tests → every task; §11 findings → mapped per task. I8 (risk drift/`clamped`) surfaces via the reused `compute_slave_volume`'s `clamped` flag already logged in Task 2 handlers + shown in the UI (Task 7) — no new logic, documented.
- **Placeholder scan:** the only illustrative-not-literal fragment is the `nodes = {...}` line in Task 1 Step 5, explicitly flagged for deletion; router test bodies use `{...A...}` shorthand for the same node payload shown in `test_create_root_then_child` — expand inline when writing.
- **Type consistency:** `node_id`/`parent_ticket`/`node_ticket`/`parent_volume`/`node_volume`/`local_symbol`/`parent_symbol` used consistently across models (T1), executor (T2), reconcile (T3), node (T4), router (T6), frontend (T7); `run_node(node_id, inbound, child_queues, stop_event)` signature consistent between node.py (T4) and supervisor (T5); `reconcile_children(db, snapshot, node_id, all_child_ids, enabled_child_ids)` consistent between reconcile (T3) and its `watch_step` caller (T4); `is_armed`/`reconcile_node_positions`/`wire_node`/`build_edges`/`node_respawn_reason` names stable across producer/consumer tasks.

## Plan Review Findings Incorporated (Fable, 2026-07-12)

Second adversarial pass on the plan itself. All fixes folded in above.

- **C1 (Critical) — child-table FK left as prose.** Made the FK re-point from `copier_slaves` to `copier_nodes` executable in the revision (drop old FK + `create_foreign_key`, in `batch_alter_table` with a `naming_convention` so it runs on SQLite too), and added an end-to-end upgrade test (Task 1 Step 10) that inserts a new node's position-map row — the exact thing a stale FK would reject.
- **C2 (Critical) — deleting the model classes made the whole suite uncollectable** (conftest imports the app at module load). Added Task 1 Step 0: make conftest import the app lazily inside the `client` fixture, so unit tests collect during the rename. Documented that the full suite/app is intentionally red between Task 1 and Task 6 (focused tests only; single batch commit at the end).
- **C3 (Critical) — Postgres SERIAL sequence not advanced after explicit-id inserts.** `migrate_to_nodes` now `setval`s the sequence (Postgres-only); runbook verifies it.
- **I1 — `run_node` dropped the watcher's wedge self-heal.** Ported it: after `WEDGE_RECOVER_S` of an unreadable terminal on a node with children, re-run `ensure_ready` once per window, and surface the wedge in the heartbeat.
- **I2 — fill-sync blocked the heartbeat.** Heartbeat now emitted before the drain, and `execute_drain` caps one `pending_filled` per cycle (≤~10s block vs 30s staleness). Corrected the false "regardless of progress" comment; added the fill-sync-cap test.
- **I3 — `migrate_to_nodes` crashed on a fresh DB with no legacy tables.** Added the `copier_master` existence guard.
- **I4 — the structural revision had no test.** Added the end-to-end upgrade test (also serves C1) and moved all constraint ops inside `batch_alter_table` so the revision is SQLite-runnable.
- **I5 — PUT `parent_id` None-drop trap.** Corrected the premise (Pydantic v2 distinguishes explicit null) and gave explicit handler code that never blanket-drops `parent_id: null`; a root-ness flip requires a password re-entry.
- **I6 — no runtime read-only enforcement on a root.** Added a best-effort `_root_write_capable` probe that refuses to run a trade-capable root, plus documented residual risk in the PUT note and the runbook (step 9).
- **Mi1 — reconcile parity.** `reconcile_children` now orphan-checks ALL children (disabled included) and creates `missed` only for enabled children, matching the old split; added a disabled-child test.
- **Mi2 — supervisor wiring was prose-only.** Provided concrete loop code + `wire_node` helper and tests (first-child-gained respawn, root/leaf wiring).
- **Mi3 — command args.** Frontend must send `{"node_id": …}` (note added to Task 7).
- **Mi4 — arm + enable.** Runbook + UI note that copying needs both.
- **Mi5 — migration test cross-run leak.** `DROP TABLE IF EXISTS` before seeding the file-based test DB.
- **N1 — dead `resync_slave` alias** dropped (single `resync_node`).
- **N2 — obscure queue expression** replaced by the readable `wire_node` helper.
- **N3 (noted, accepted):** legacy `copier_master`/`copier_slaves` are left on the DB for one release, so `alembic check` will report perpetual "drop table" drift and `downgrade()` is forward-only — do not trust a future autogenerate blindly; a follow-up cleanup revision drops them. `_drain_discard_forever`'s `inbound is None` branch is dead (roots never call it) — harmless.
- **Import audit (review item 7):** `CopierMaster`/`CopierSlave`/`copier_master`/`copier_slaves` appear only in models, router, schemas, the copier package, the historical `baebae2cc222` revision, and copier tests — nothing external. The only app-import breakage during the rename is the router (ported T6), covered by the C2 conftest fix.

**Verdict after fixes:** the three Critical blockers (C1/C2/C3) and the Important items are resolved in the plan text; remaining residuals (I6 best-effort probe, N3 drift) are documented, not silent. Ready to execute.
