# Copier Price Normalizer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Per-symbol price normalization for the MT5 copier (translate pending prices + SL/TP into each child broker's quote basis) and removal of the fill-sync forced market entry, per spec `docs/superpowers/specs/2026-07-13-copier-price-normalizer-design.md`.

**Architecture:** A `normalize_price` flag on `copier_symbol_map` (per tree edge). The parent's watcher attaches its bid/ask to pending events; the child's executor computes `offset = child_mid − master_mid` and shifts pending price/stoplimit/SL/TP. Market-copy SL/TP are translated as distances from `price_open` anchors (no ticks needed). `_handle_pending_filled` no longer removes the child pending or enters at market — a lagging child pending keeps resting, and new fallbacks resolve that state on later master events.

**Tech Stack:** FastAPI + SQLAlchemy + Alembic (backend), pytest + MagicMock mt5 (tests), Next.js admin page (frontend). No new dependencies.

## Global Constraints

- Python for ALL backend commands: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe` (system 3.14 lacks deps).
- Backend tests run from `backend/`: `cd backend` first, then `...python.exe -m pytest tests/<file> -v`.
- **NO git commits at any step.** User rule: batch everything → test → ONE commit at the end, and only after the user explicitly approves (Task 8 asks). Ignore the per-task commit steps convention.
- Focused tests only — never run the full pytest suite; only the copier test files named in each task.
- Unflagged symbols must behave **byte-for-byte identically** to today (except the fill-sync removal, which applies to all symbols).
- Alembic revision files must never import application code; `alembic.ini` stays ASCII-only.
- `backend/routers/copier.py` must never import MetaTrader5.
- Admin UI copy is English (matches the existing copier page).
- `Event` is a frozen dataclass but `ev.data` is a plain dict — watcher-side enrichment mutates `ev.data` before `queue.put` (established `master_contract` pattern; `mp.Queue` pickles per child).
- Feature flag: none of its own — rides `COPIER_ENABLED`; normalization is opt-in per symbol-map row.

---

### Task 1: `normalize_price` column — model, migration, schema, router

**Files:**
- Modify: `backend/models.py` (class `CopierSymbolMap`, ~line 734)
- Create: `backend/alembic/versions/<autogen>_add_normalize_price_to_copier_symbol_map.py`
- Modify: `backend/schemas.py:722-726` (`CopierSymbolMapIn`)
- Modify: `backend/routers/copier.py:200-220` (`list_symbol_map`, `upsert_symbol_map`)
- Test: `backend/tests/test_copier_router.py` (append)

**Interfaces:**
- Consumes: existing `CopierSymbolMap` model, `_node()` helper already defined in `test_copier_router.py`.
- Produces: `CopierSymbolMap.normalize_price: bool` column (NOT NULL, server_default false); `CopierSymbolMapIn.normalize_price: bool = False`; GET `/admin/copier/symbol-map` items include `"normalize_price"`; POST upsert writes it.

- [ ] **Step 1: Write the failing router test**

Append to `backend/tests/test_copier_router.py`:

```python
def test_symbol_map_normalize_price_roundtrip(client, admin_headers):
    """normalize_price: defaults to False, settable on create, flippable on
    upsert (an upsert WITHOUT the field resets it to the schema default False —
    the UI always sends the current value)."""
    r = client.post("/api/admin/copier/nodes", json=_node("np", login=704), headers=admin_headers)
    nid = r.json()["id"]
    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "NAS100",
                          "local_symbol": "US100.cash", "normalize_price": True},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "NAS100")
    assert row["normalize_price"] is True

    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "NAS100",
                          "local_symbol": "US100.cash"},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "NAS100")
    assert row["normalize_price"] is False
```

- [ ] **Step 2: Run the test to verify it fails**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_router.py::test_symbol_map_normalize_price_roundtrip -v
```
Expected: FAIL — `KeyError: 'normalize_price'` (list response lacks the field).

- [ ] **Step 3: Add the model column**

In `backend/models.py`, class `CopierSymbolMap`, after the `source` column:

```python
    source = Column(String, default="manual", nullable=False, server_default="manual")
    # Translate this edge's pending prices + SL/TP into the node broker's quote
    # basis (indices quote on different bases across brokers). Per-edge flag.
    normalize_price = Column(Boolean, default=False, nullable=False, server_default=text("false"))
```

- [ ] **Step 4: Extend the Pydantic schema**

In `backend/schemas.py`, `CopierSymbolMapIn`:

```python
class CopierSymbolMapIn(BaseModel):
    node_id: int
    parent_symbol: str = Field(min_length=1, max_length=32)
    local_symbol: str = Field(min_length=1, max_length=32)
    normalize_price: bool = False
```

- [ ] **Step 5: Echo + persist the flag in the router**

In `backend/routers/copier.py`:

```python
@router.get("/symbol-map")
def list_symbol_map(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(CopierSymbolMap).order_by(CopierSymbolMap.node_id).all()
    return [{"id": r.id, "node_id": r.node_id, "parent_symbol": r.parent_symbol,
             "local_symbol": r.local_symbol, "source": r.source,
             "normalize_price": r.normalize_price} for r in rows]
```

and in `upsert_symbol_map`, the existing-row branch:

```python
    if row:
        row.local_symbol, row.source = data.local_symbol, "manual"
        row.normalize_price = data.normalize_price
    else:
        db.add(CopierSymbolMap(**data.model_dump(), source="manual"))
```

(`data.model_dump()` now carries `normalize_price`, so the create branch needs no edit.)

- [ ] **Step 6: Run the test to verify it passes**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_router.py -v
```
Expected: ALL PASS (new test + no regressions in the file; conftest builds the schema from models, so the column exists in test DBs automatically).

- [ ] **Step 7: Generate the Alembic revision**

From `f:/app` root (NOT backend/):

```powershell
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini revision --autogenerate -m "add_normalize_price_to_copier_symbol_map"
```

Open the generated file in `backend/alembic/versions/` and verify it contains EXACTLY this (plus boilerplate; `down_revision` must be `'c15cade00001'`):

```python
def upgrade() -> None:
    op.add_column('copier_symbol_map',
                  sa.Column('normalize_price', sa.Boolean(),
                            server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    op.drop_column('copier_symbol_map', 'normalize_price')
```

If autogenerate emitted anything EXTRA (unrelated drift), delete those lines — this revision adds one column only.

- [ ] **Step 8: Apply and check**

```powershell
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini upgrade head
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini check
```
Expected: upgrade runs the new revision; `check` reports no new upgrade operations detected.

---

### Task 2: `resolve_symbol_flag` — symbol resolution that carries the flag

**Files:**
- Modify: `backend/copier/symbols.py`
- Test: `backend/tests/test_copier_symbols.py` (append)

**Interfaces:**
- Consumes: `CopierSymbolMap.normalize_price` (Task 1).
- Produces: `resolve_symbol_flag(db, mt5, node_id: int, parent_symbol: str) -> tuple[str, bool] | None` — `(local_symbol, normalize_price)`, or `None` when unmapped/ambiguous. `resolve_symbol(...) -> str | None` keeps its exact current signature/behavior (thin wrapper). Executor tasks 5–6 call `resolve_symbol_flag`.

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_copier_symbols.py` (reuse the file's existing import style; add missing imports only if not already present at top: `from backend.copier.symbols import resolve_symbol_flag`, `from backend.models import CopierNode, CopierSymbolMap`, `from unittest.mock import MagicMock`):

```python
def _flag_node(db, id=7):
    db.add(CopierNode(id=id, name=f"n{id}", terminal_path=f"C:/mt/{id}/t.exe",
                      login=id, server="S", password="pw", enabled=True))
    db.commit()
    return id


def test_resolve_flag_explicit_row_carries_normalize(db_session):
    nid = _flag_node(db_session)
    db_session.add(CopierSymbolMap(node_id=nid, parent_symbol="NAS100",
                                   local_symbol="US100.cash", source="manual",
                                   normalize_price=True))
    db_session.commit()
    assert resolve_symbol_flag(db_session, MagicMock(), nid, "NAS100") == ("US100.cash", True)


def test_resolve_flag_exact_name_defaults_false(db_session):
    nid = _flag_node(db_session, id=8)
    mt5 = MagicMock()
    mt5.symbol_info.return_value = MagicMock(trade_mode=4)
    assert resolve_symbol_flag(db_session, mt5, nid, "EURUSD") == ("EURUSD", False)


def test_resolve_flag_auto_suffix_creates_row_normalize_false(db_session):
    nid = _flag_node(db_session, id=9)
    mt5 = MagicMock()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = [MagicMock(trade_mode=4)]
    mt5.symbols_get.return_value[0].name = "EURUSD.r"
    assert resolve_symbol_flag(db_session, mt5, nid, "EURUSD") == ("EURUSD.r", False)
    row = db_session.query(CopierSymbolMap).filter_by(node_id=nid).one()
    assert row.source == "auto" and row.normalize_price is False
```

- [ ] **Step 2: Run to verify they fail**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_symbols.py -v
```
Expected: 3 new tests FAIL with `ImportError: cannot import name 'resolve_symbol_flag'`.

- [ ] **Step 3: Implement**

Rewrite the body of `backend/copier/symbols.py` (keep module docstring/imports/`_TRADE_MODE_DISABLED`):

```python
def resolve_symbol_flag(db, mt5, node_id: int, parent_symbol: str) -> tuple[str, bool] | None:
    """(local_symbol, normalize_price) for this edge, or None when unmapped.
    normalize_price is True only via an explicit map row — exact-name and
    auto-suffix resolutions default to False (the admin flags an edge by
    creating/editing its row, identity rows included)."""
    row = (db.query(CopierSymbolMap)
             .filter_by(node_id=node_id, parent_symbol=parent_symbol)
             .first())
    if row:
        return row.local_symbol, bool(row.normalize_price)

    info = mt5.symbol_info(parent_symbol)
    if info is not None and info.trade_mode != _TRADE_MODE_DISABLED:
        return parent_symbol, False

    candidates = [s for s in (mt5.symbols_get(f"{parent_symbol}*") or ())
                  if s.trade_mode != _TRADE_MODE_DISABLED]
    if len(candidates) != 1:
        logger.warning("symbol_unmapped node=%s %s -> %d candidates",
                       node_id, parent_symbol, len(candidates))
        return None

    resolved = candidates[0].name
    db.add(CopierSymbolMap(node_id=node_id, parent_symbol=parent_symbol,
                           local_symbol=resolved, source="auto"))
    db.commit()
    logger.info("symbol auto-mapped node=%s %s -> %s", node_id, parent_symbol, resolved)
    return resolved, False


def resolve_symbol(db, mt5, node_id: int, parent_symbol: str) -> str | None:
    res = resolve_symbol_flag(db, mt5, node_id, parent_symbol)
    return res[0] if res is not None else None
```

- [ ] **Step 4: Run to verify all pass (old + new)**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_symbols.py -v
```
Expected: ALL PASS.

---

### Task 3: Watcher quote enrichment + `price_open` in `position_modified`

**Files:**
- Modify: `backend/copier/diff.py:39-41`
- Modify: `backend/copier/node.py` (constant near line 28-30, `watch_step` fan-out loop lines 127-139)
- Test: `backend/tests/test_copier_diff.py` (append), `backend/tests/test_copier_node.py` (append)

**Interfaces:**
- Consumes: `PosState.price_open`, `symbol_info_tick`.
- Produces: `position_modified` events carry `data["price_open"]`; `pending_placed`/`pending_modified` events carry `data["master_bid"]`/`data["master_ask"]` when the parent has a live quote (keys ABSENT otherwise). Executor tasks 5–6 read these keys.

- [ ] **Step 1: Write the failing diff test**

Append to `backend/tests/test_copier_diff.py` (match the file's existing helpers for building `Snapshot`/`PosState` — if it has a `_pos`-style helper, reuse it; otherwise construct inline as below):

```python
def test_position_modified_carries_price_open():
    from backend.copier.diff import diff_snapshots
    from backend.copier.events import PosState, Snapshot
    a = PosState(symbol="NAS100", type=0, volume=1.0, sl=0.0, tp=0.0, price_open=30000.0)
    b = PosState(symbol="NAS100", type=0, volume=1.0, sl=29900.0, tp=0.0, price_open=30000.0)
    evs = diff_snapshots(Snapshot(positions={1: a}), Snapshot(positions={1: b}))
    assert [e.kind for e in evs] == ["position_modified"]
    assert evs[0].data == {"sl": 29900.0, "tp": 0.0, "price_open": 30000.0}
```

- [ ] **Step 2: Run to verify it fails**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_diff.py::test_position_modified_carries_price_open -v
```
Expected: FAIL — data dict lacks `price_open`.

- [ ] **Step 3: Implement the diff change**

In `backend/copier/diff.py`, the `position_modified` emit:

```python
            if (pos.sl, pos.tp) != (p.sl, p.tp):
                events.append(Event("position_modified", ticket, pos.symbol,
                                    {"sl": pos.sl, "tp": pos.tp,
                                     "price_open": pos.price_open}))
```

- [ ] **Step 4: Write the failing watcher tests**

Append to `backend/tests/test_copier_node.py` (uses that file's existing `_node`, `_mt5_holding`, `FakeQueue`, `NodeState`, `watch_step`):

```python
def _pend_order(ticket, price=30100.0):
    o = MagicMock(ticket=ticket, symbol="NAS100", type=2, volume_current=0.5,
                  price_open=price, sl=0.0, tp=0.0, price_stoplimit=0.0)
    return o


def test_pending_placed_carries_master_quote(db_session):
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}, login=1), db_session, root, state, {2: q}, now=0.0)  # reconcile
    mt5 = _mt5_holding({}, login=1)
    mt5.orders_get.return_value = [_pend_order(60)]
    mt5.symbol_info_tick.return_value = MagicMock(bid=30000.0, ask=30001.0)
    watch_step(mt5, db_session, root, state, {2: q}, now=1.0)
    assert [e.kind for e in q.items] == ["pending_placed"]
    assert q.items[0].data["master_bid"] == 30000.0
    assert q.items[0].data["master_ask"] == 30001.0


def test_pending_placed_no_tick_omits_master_quote(db_session):
    """No/zero quote -> keys ABSENT (executor's flag-on path then refuses to
    copy instead of normalizing against garbage)."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}, login=1), db_session, root, state, {2: q}, now=0.0)
    mt5 = _mt5_holding({}, login=1)
    mt5.orders_get.return_value = [_pend_order(61)]
    mt5.symbol_info_tick.return_value = None
    watch_step(mt5, db_session, root, state, {2: q}, now=1.0)
    assert [e.kind for e in q.items] == ["pending_placed"]
    assert "master_bid" not in q.items[0].data
    assert "master_ask" not in q.items[0].data
```

- [ ] **Step 5: Run to verify they fail**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_node.py -v -k master_quote
```
Expected: `test_pending_placed_carries_master_quote` FAILS with `KeyError: 'master_bid'`; the no-tick test may already pass (fine).

- [ ] **Step 6: Implement the watcher enrichment**

In `backend/copier/node.py`, next to the other kind-sets (~line 28):

```python
_QUOTE_KINDS = {"pending_placed", "pending_modified"}
```

In `watch_step`'s fan-out loop, after the `_VOLUME_KINDS` enrichment block:

```python
            if ev.kind in _QUOTE_KINDS:
                # Attach the parent quote for the executor-side normalizer.
                # Unconditional: one event object fans out to every child and
                # the watcher cannot know which children flagged the symbol.
                tick = mt5.symbol_info_tick(ev.symbol)
                bid = getattr(tick, "bid", 0) or 0
                ask = getattr(tick, "ask", 0) or 0
                if bid > 0 and ask > 0:
                    ev.data["master_bid"], ev.data["master_ask"] = bid, ask
```

- [ ] **Step 7: Run the two files**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_diff.py tests/test_copier_node.py -v
```
Expected: ALL PASS (existing diff/node tests unaffected — `position_modified` consumers ignore extra keys; `_mt5_holding`'s MagicMock `symbol_info_tick` returns bid/ask MagicMocks, but `MagicMock() > 0` would raise `TypeError`… therefore CHECK: if any existing watch_step test emits a pending event without stubbing `symbol_info_tick`, stub it in that test with `mt5.symbol_info_tick.return_value = MagicMock(bid=1.1, ask=1.10005)`. Existing tests emit only position events (`_mt5_holding` has `orders_get=[]`) except the pendings-filter test `test_orders_get_filters_transient_market_orders` — that one calls `snapshot_from_mt5` directly, not `watch_step`, so it does not hit the enrichment. If a pending-emitting watch_step test exists beyond the two added here, fix its mock the same way.)

---

### Task 4: Remove fill-sync forced market entry + resting-pending fallbacks

**Files:**
- Modify: `backend/copier/executor.py` (constants line 25-26; `_handle_modify`; `_handle_partial_close`; `_handle_close`; `_handle_pending_deleted`; `_handle_pending_filled`; new `_resting_fallback`, `_close_resting_pending`)
- Modify: `backend/copier/node.py:78-86` (comment only, in `execute_drain`)
- Test: `backend/tests/test_copier_executor_pendings.py` (rewrite fill-sync tests, add fallback tests)

**Interfaces:**
- Consumes: `_map_row`, `_rekey_filled_pending`, `_remove_pending`, `_close_volume`, `send_with_retry`, `log_event`, `notify_admin` (all existing).
- Produces: `FILL_GRACE_S = 3.0`, `FILL_GRACE_POLL_S = 0.5` (replace `FILL_SYNC_TIMEOUT_S`/`FILL_SYNC_POLL_S` — tests monkeypatch `FILL_GRACE_S`); `_resting_fallback(mt5, db, node, ev, notify: bool) -> CopierPositionMap | None`; `_close_resting_pending(mt5, db, node, ev) -> None`. New log event names: `pending_fill_lagging`, `pending_fill_divergence`, `skipped_resting_pending`, `pending_removed_master_closed`, `pending_fill_reversed` (+ existing `copy_failed`/`already_closed`). **No code path in `_handle_pending_filled` may ever call `order_send` or `_handle_open`.**

- [ ] **Step 1: Rewrite the fill-sync tests to the new semantics**

In `backend/tests/test_copier_executor_pendings.py`:

**DELETE** these tests entirely: `test_pending_filled_timeout_forces_market`, `test_fill_sync_cancelled_pending_forces_market`, `test_fill_sync_remove_fails_no_market`, `test_fill_sync_remove_fails_because_filled_rekeys_no_market`.

**EDIT** the four surviving fill-sync tests: replace every `monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)` with `monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)` (tests: `test_fill_sync_none_at_deadline_does_not_force_market`, `test_fill_sync_natural_fill_in_gap_rekeys_no_market`, `test_fill_sync_orders_get_none_at_deadline`, `test_fill_sync_natural_fill_positions_none_on_recheck`). Their assertions (no `order_send`, row states, `copy_failed` logs) remain valid under the new handler. `test_pending_filled_naturally_rekeys` and `test_pending_rekey_conflict_closes_pending_no_crash` need no changes.

**ADD** the new-behavior tests:

```python
def test_pending_filled_lagging_leaves_pending_resting(db_session, node, monkeypatch):
    """Master filled, node pending still live -> NOTHING is sent (forced entry
    removed); row stays kind='pending' state='open'; lagging is logged."""
    _pend_map(db_session, node)
    monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = []
    mt5.orders_get.return_value = [MagicMock(ticket=777)]
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="pending_fill_lagging").count() == 1


def test_pending_filled_cancelled_on_node_closes_row_no_market(db_session, node, monkeypatch):
    """Pending gone AND no position (cancelled/expired on the node): the old
    code force-entered at market; now it only records the divergence."""
    _pend_map(db_session, node)
    monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = []
    mt5.orders_get.return_value = []
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "closed"
    assert db_session.query(CopierLog).filter_by(event="pending_fill_divergence").count() == 1


def test_master_close_removes_resting_pending(db_session, node):
    """Master position closed while the node copy is still a resting pending:
    the pending is REMOVEd (it must not survive to fill with no master)."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.orders_get.return_value = [MagicMock(ticket=777)]
    handle_event(mt5, db_session, node, Event("position_closed", 30, "EURUSD", {}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_REMOVE and req["order"] == 777
    row = db_session.query(CopierPositionMap).one()
    assert row.state == "closed"
    assert db_session.query(CopierLog).filter_by(
        event="pending_removed_master_closed").count() == 1


def test_master_close_resting_pending_filled_in_gap_closes_position(db_session, node):
    """Order already gone, position exists (node filled just before the master
    closed): re-key and close the position like any tracked one."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.orders_get.return_value = []
    mt5.positions_get.return_value = [MagicMock(ticket=777, symbol="EURUSD",
                                                type=0, volume=0.5)]
    handle_event(mt5, db_session, node, Event("position_closed", 30, "EURUSD", {}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_DEAL and req["position"] == 777
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "closed"


def test_master_close_remove_fails_because_filled_closes_position(db_session, node):
    """REMOVE rejected (10036: it just filled) -> re-check, re-key, close.
    Never leave a live node position stranded under a 'failed remove'."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.orders_get.return_value = [MagicMock(ticket=777)]
    mt5.positions_get.return_value = [MagicMock(ticket=777, symbol="EURUSD",
                                                type=0, volume=0.5)]
    fail = MagicMock(retcode=10036, comment="invalid order status")
    done = MagicMock(retcode=DONE, order=777, comment="ok")
    mt5.order_send.side_effect = [fail, done]
    handle_event(mt5, db_session, node, Event("position_closed", 30, "EURUSD", {}))
    actions = [c.args[0]["action"] for c in mt5.order_send.call_args_list]
    assert actions == [mt5.TRADE_ACTION_REMOVE, mt5.TRADE_ACTION_DEAL]
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "closed"


def test_master_delete_after_node_filled_orphans_position(db_session, node):
    """Reverse race: the node's pending filled FIRST, then the master cancelled
    its own. Today's code closes the row and strands the position — it must
    become a kind='position' state='orphan' row (admin panel + button)."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777, symbol="EURUSD",
                                                type=0, volume=0.5)]
    handle_event(mt5, db_session, node, Event("pending_deleted", 30, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "orphan"
    assert db_session.query(CopierLog).filter_by(event="pending_fill_reversed").count() == 1


def test_modify_on_resting_pending_skipped(db_session, node):
    """SL move while the node copy is still a resting pending: skip + log
    (no third anchor convention; rare once prices are normalized)."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.positions_get.return_value = []
    handle_event(mt5, db_session, node,
                 Event("position_modified", 30, "EURUSD",
                       {"sl": 1.081, "tp": 1.12, "price_open": 1.09}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(
        event="skipped_resting_pending").count() == 1


def test_partial_close_rekeys_resting_pending_that_filled(db_session, node):
    """Master partial while the node ticket is (already) a position under a
    kind='pending' row: fallback re-keys, then the proportional close runs."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777, symbol="EURUSD",
                                                type=0, volume=0.5)]
    handle_event(mt5, db_session, node,
                 Event("position_partial_close", 30, "EURUSD",
                       {"prev_volume": 1.0, "volume": 0.5}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_DEAL
    assert req["volume"] == pytest.approx(0.25)          # 0.5 * (1.0-0.5)/1.0
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "open"
```

- [ ] **Step 2: Run to verify the new tests fail**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_executor_pendings.py -v
```
Expected: the ADDED tests FAIL (e.g. `AttributeError: ... FILL_GRACE_S` / old force-entry behavior asserts); deleted tests gone.

- [ ] **Step 3: Implement the executor changes**

In `backend/copier/executor.py`:

**(a)** Replace the constants (line 25-26):

```python
FILL_GRACE_S = 3.0        # observe-only window for near-simultaneous fills
FILL_GRACE_POLL_S = 0.5
```

**(b)** Add the two helpers (below `_rekey_filled_pending`):

```python
def _resting_fallback(mt5, db, node: CopierNode, ev: Event, notify: bool):
    """A master POSITION event arrived but this node is still tracked as
    kind='pending' (its copy hadn't filled when the master did — a designed
    state since the forced market entry was removed). If the node ticket has
    since become a live position, re-key and return the row so the caller
    proceeds; otherwise skip the event. IPC None never guesses."""
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return None
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action=ev.kind,
                  error="positions_get returned None resolving resting pending; event skipped")
        return None
    if not positions:
        log_event(db, "skipped_resting_pending", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action=ev.kind)
        if notify:
            notify_admin("skipped_resting_pending",
                         f"node={node.name} {ev.kind} master={ev.ticket}")
        return None
    _rekey_filled_pending(db, node, ev, row)
    return row if row.kind == "position" else None


def _close_resting_pending(mt5, db, node: CopierNode, ev: Event) -> None:
    """Master position closed while this node is still tracked as
    kind='pending'. A resting limit must not survive its master's trade (it
    would later fill into a position with no master counterpart): still an
    order -> REMOVE it; filled in the gap -> re-key and close like any
    position; IPC None -> leave untouched (never guess)."""
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    orders = mt5.orders_get(ticket=row.node_ticket)
    if orders is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="close",
                  error="orders_get returned None resolving resting pending; mapping left open")
        notify_admin("close_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if orders:
        request = {"action": mt5.TRADE_ACTION_REMOVE, "order": row.node_ticket}
        result = send_with_retry(mt5, request)
        if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
            row.state = "closed"
            db.commit()
            log_event(db, "pending_removed_master_closed", parent_ticket=ev.ticket,
                      node_id=node.id, symbol=ev.symbol, action="close")
            return
        # REMOVE may have failed BECAUSE the pending just filled — re-check;
        # a confirmed DONE above is mutually exclusive with a fill.
        positions = mt5.positions_get(ticket=row.node_ticket)
        if positions:
            _rekey_filled_pending(db, node, ev, row)
            if row.kind == "position":
                _close_volume(mt5, db, node, ev, row, None)
            return
        _fail(db, node, ev, "close_resting_pending", result, request)
        return
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="close",
                  error="positions_get returned None resolving resting pending; mapping left open")
        notify_admin("close_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if positions:
        _rekey_filled_pending(db, node, ev, row)
        if row.kind == "position":
            _close_volume(mt5, db, node, ev, row, None)
        return
    row.state = "closed"
    db.commit()
    log_event(db, "already_closed", parent_ticket=ev.ticket, node_id=node.id,
              symbol=ev.symbol, action="close")
```

**(c)** Wire the fallbacks into the position handlers:

`_handle_modify` — replace the first two lines:

```python
def _handle_modify(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "position")
    if row is None:
        row = _resting_fallback(mt5, db, node, ev, notify=False)
        if row is None:
            return
```

`_handle_partial_close` — replace the first two lines (notify=True: exposure-relevant — the node may later fill FULL size while the master holds half):

```python
def _handle_partial_close(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "position")
    if row is None:
        row = _resting_fallback(mt5, db, node, ev, notify=True)
        if row is None:
            return
```

`_handle_close` — full replacement:

```python
def _handle_close(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "position")
    if row is not None:
        _close_volume(mt5, db, node, ev, row, None)
        return
    _close_resting_pending(mt5, db, node, ev)
```

**(d)** `_handle_pending_deleted` — full replacement:

```python
def _handle_pending_deleted(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="pending_delete",
                  error="positions_get returned None (terminal error); mapping left open")
        notify_admin("pending_check_failed", f"node={node.name} master={ev.ticket}")
        return
    if positions:
        # Reverse race: this node's copy filled BEFORE the master cancelled —
        # a live position with no master counterpart. Surface it as an orphan
        # (admin panel / close_orphans button); never silently close the row.
        _rekey_filled_pending(db, node, ev, row)
        if row.kind == "position":
            row.state = "orphan"
            db.commit()
        log_event(db, "pending_fill_reversed", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_delete",
                  error="master cancelled its pending but the node copy already "
                        "filled; node position marked orphan")
        notify_admin("pending_fill_reversed", f"node={node.name} master={ev.ticket}")
        return
    if _remove_pending(mt5, db, node, ev, row) and row.state != "closed":
        row.state = "closed"
        db.commit()
        log_event(db, "copy_pending_delete", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_delete")
```

**(e)** `_handle_pending_filled` — full replacement (the docstring is load-bearing):

```python
def _handle_pending_filled(mt5, db, node: CopierNode, ev: Event) -> None:
    """Master pending filled. If this node's own pending filled too (hedging:
    position ticket == order ticket), re-key the map row. Otherwise the node's
    pending KEEPS RESTING at its own level — the old remove-and-enter-at-market
    fill-sync was removed by explicit design (the copier must never chase a
    fill with a market order). The short grace poll only absorbs
    near-simultaneous fills so lagging alerts aren't false alarms; NO code
    path here sends an order. A still-resting row is resolved later by
    _resting_fallback / _close_resting_pending / _handle_pending_deleted."""
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    deadline = time.monotonic() + FILL_GRACE_S
    while True:
        positions = mt5.positions_get(ticket=row.node_ticket)
        if positions:
            _rekey_filled_pending(db, node, ev, row)
            return
        if time.monotonic() >= deadline:
            break
        time.sleep(FILL_GRACE_POLL_S)
    if positions is None:
        # IPC error on the deciding read — state unknown; leave the row for
        # the fallbacks (never guess).
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="fill_lag",
                  error="positions_get returned None; node fill state unverified")
        notify_admin("fill_lag_unverified", f"node={node.name} master={ev.ticket}")
        return
    orders = mt5.orders_get(ticket=row.node_ticket)
    if orders is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="fill_lag",
                  error="orders_get returned None; node fill state unverified")
        notify_admin("fill_lag_unverified", f"node={node.name} master={ev.ticket}")
        return
    if orders:
        # Designed state: master holds a position, this node's limit rests on.
        log_event(db, "pending_fill_lagging", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="fill_lag",
                  error="master filled; node pending left resting (forced entry removed)")
        notify_admin("pending_fill_lagging", f"node={node.name} master={ev.ticket}")
        return
    # Order gone and no position seen yet: one more position read decides
    # filled-in-the-race vs cancelled/expired.
    positions = mt5.positions_get(ticket=row.node_ticket)
    if positions:
        _rekey_filled_pending(db, node, ev, row)
        return
    if positions is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=ev.symbol, action="fill_lag",
                  error="positions_get None deciding cancelled-vs-filled; row left open")
        notify_admin("fill_lag_unverified", f"node={node.name} master={ev.ticket}")
        return
    row.state = "closed"
    db.commit()
    log_event(db, "pending_fill_divergence", parent_ticket=ev.ticket,
              node_id=node.id, symbol=ev.symbol, action="fill_lag",
              error="master filled but node pending was cancelled/expired; node has no position")
    notify_admin("pending_fill_divergence", f"node={node.name} master={ev.ticket}")
```

Also delete the now-unused module constants `FILL_SYNC_TIMEOUT_S` / `FILL_SYNC_POLL_S` if step (a) didn't already replace them in place.

**(f)** In `backend/copier/node.py`, `execute_drain`: update the stale comment (the cap STAYS). Replace the comment block mentioning `FILL_SYNC_TIMEOUT_S (10s)` with:

```python
            # pending_filled can block up to FILL_GRACE_S (~3s) in its
            # observe-only grace poll. Cap ONE such event per cycle so several
            # queued fills can't stack past the supervisor's 30s staleness
            # kill between heartbeats (review I2; the forced market entry
            # itself was removed by design).
```

- [ ] **Step 4: Run the file**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_executor_pendings.py -v
```
Expected: ALL PASS.

- [ ] **Step 5: Run the neighbors that touch these handlers**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_executor.py tests/test_copier_node.py -v
```
Expected: ALL PASS (`_handle_close`/`_handle_modify`/`_handle_partial_close` behavior for rows that EXIST is unchanged; row-is-None paths now hit `_resting_fallback`, which no-ops when there is no pending row either).

---

### Task 5: Pending normalization in the executor

**Files:**
- Modify: `backend/copier/executor.py` (imports; new `MAX_NORM_OFFSET_FRAC`, `_snap_price`, `_px`, `_quote_offset`; rewrite price handling in `_handle_pending_placed` and `_handle_pending_modified`)
- Test: Create `backend/tests/test_copier_normalize.py`

**Interfaces:**
- Consumes: `resolve_symbol_flag` (Task 2), `master_bid`/`master_ask` event keys (Task 3), Task 4's handler shapes.
- Produces: `MAX_NORM_OFFSET_FRAC = 0.02`; `_snap_price(value: float, info) -> float`; `_px(value: float, info, normalize: bool) -> float`; `_quote_offset(mt5, db, node, ev, symbol) -> float | None` (None = caller MUST skip the copy; it has already logged+notified). Task 6 reuses `_px` and `resolve_symbol_flag`.

- [ ] **Step 1: Create the failing test file**

Create `backend/tests/test_copier_normalize.py`:

```python
"""Price normalizer: flagged symbols translate into the node's quote basis.

Master quotes NAS100 at 30000/30001 (mid 30000.5); the node broker quotes
30075/30076 (mid 30075.5) -> offset = +75.0. Unflagged symbols must stay
byte-for-byte verbatim."""
import json
from unittest.mock import MagicMock

import pytest

from backend.copier.events import Event
from backend.copier.executor import _snap_price, handle_event
from backend.models import CopierLog, CopierNode, CopierPositionMap, CopierSymbolMap

DONE = 10009


def _mt5_index(node_bid=30075.0, node_ask=30076.0):
    m = MagicMock()
    m.TRADE_RETCODE_DONE = DONE
    m.TRADE_ACTION_DEAL, m.TRADE_ACTION_PENDING = 1, 5
    m.TRADE_ACTION_SLTP, m.TRADE_ACTION_MODIFY, m.TRADE_ACTION_REMOVE = 6, 7, 8
    m.ORDER_TYPE_BUY, m.ORDER_TYPE_SELL = 0, 1
    m.ORDER_TIME_GTC = 0
    m.ORDER_FILLING_IOC, m.ORDER_FILLING_FOK = 1, 2
    m.symbol_info.return_value = MagicMock(
        trade_contract_size=1.0, volume_min=0.01, volume_max=100.0,
        volume_step=0.01, digits=2, trade_tick_size=0.1, trade_mode=4)
    m.symbol_info_tick.return_value = MagicMock(bid=node_bid, ask=node_ask)
    m.order_send.return_value = MagicMock(retcode=DONE, order=777, comment="ok")
    return m


@pytest.fixture
def node(db_session):
    n = CopierNode(name="s1", terminal_path="C:/x/terminal64.exe", login=2,
                   server="S", password="pw", risk_pct=100, enabled=True)
    db_session.add(n)
    db_session.commit()
    return n


def _flag(db, node, on=True, parent="NAS100", local="NAS100"):
    db.add(CopierSymbolMap(node_id=node.id, parent_symbol=parent,
                           local_symbol=local, source="manual",
                           normalize_price=on))
    db.commit()


def _placed(price=30100.0, sl=30150.0, tp=29900.0, with_quote=True, **extra):
    data = {"type": 3, "volume": 0.5, "price": price, "sl": sl, "tp": tp,
            "stoplimit": 0.0, "master_contract": 1.0, **extra}
    if with_quote:
        data["master_bid"], data["master_ask"] = 30000.0, 30001.0
    return Event("pending_placed", 30, "NAS100", data)


def test_snap_price_uses_tick_size():
    info = MagicMock(digits=2, trade_tick_size=0.1)
    assert _snap_price(30174.97, info) == pytest.approx(30175.0)
    info_no_tick = MagicMock(digits=2, trade_tick_size=0.0)
    assert _snap_price(30174.97, info_no_tick) == pytest.approx(30174.97)
    assert _snap_price(0.0, info) == 0.0


def test_pending_placed_normalized_shifts_prices(db_session, node):
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node, _placed())
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_PENDING
    assert req["price"] == pytest.approx(30175.0)      # 30100 + 75
    assert req["sl"] == pytest.approx(30225.0)         # 30150 + 75
    assert req["tp"] == pytest.approx(29975.0)         # 29900 + 75
    assert "stoplimit" not in req
    log = db_session.query(CopierLog).filter_by(event="copy_pending").one()
    assert json.loads(log.request)["normalize_offset"] == pytest.approx(75.0)


def test_pending_placed_unflagged_stays_verbatim(db_session, node):
    mt5 = _mt5_index()                                  # no map row at all
    handle_event(mt5, db_session, node, _placed())
    req = mt5.order_send.call_args.args[0]
    assert req["price"] == pytest.approx(30100.0)       # master quote ignored
    assert req["sl"] == pytest.approx(30150.0)


def test_pending_placed_flag_off_row_stays_verbatim(db_session, node):
    mt5 = _mt5_index()
    _flag(db_session, node, on=False)
    handle_event(mt5, db_session, node, _placed())
    assert mt5.order_send.call_args.args[0]["price"] == pytest.approx(30100.0)


def test_pending_placed_flagged_without_master_quote_skips(db_session, node):
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node, _placed(with_quote=False))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "quote unavailable" in err.error
    assert db_session.query(CopierPositionMap).count() == 0


def test_pending_placed_flagged_node_tick_missing_skips(db_session, node):
    mt5 = _mt5_index()
    mt5.symbol_info_tick.return_value = None
    _flag(db_session, node)
    handle_event(mt5, db_session, node, _placed())
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_pending_placed_offset_above_cap_skips(db_session, node):
    mt5 = _mt5_index(node_bid=40000.0, node_ask=40001.0)   # ~33% off: bad mapping
    _flag(db_session, node)
    handle_event(mt5, db_session, node, _placed())
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "check symbol mapping" in err.error


def test_pending_placed_normalized_sl_zero_stays_zero(db_session, node):
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node, _placed(sl=0.0, tp=0.0))
    req = mt5.order_send.call_args.args[0]
    assert req["sl"] == 0.0 and req["tp"] == 0.0


def test_pending_modified_normalized(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=30, node_id=node.id,
                                     node_ticket=777, kind="pending",
                                     state="open", symbol="NAS100"))
    db_session.commit()
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "NAS100",
                       {"price": 30050.0, "sl": 30120.0, "tp": 29850.0,
                        "stoplimit": 0.0,
                        "master_bid": 30000.0, "master_ask": 30001.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_MODIFY and req["order"] == 777
    assert req["price"] == pytest.approx(30125.0)
    assert req["sl"] == pytest.approx(30195.0)
    assert req["tp"] == pytest.approx(29925.0)


def test_pending_modified_flagged_without_quote_skips(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=30, node_id=node.id,
                                     node_ticket=777, kind="pending",
                                     state="open", symbol="NAS100"))
    db_session.commit()
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "NAS100",
                       {"price": 30050.0, "sl": 0.0, "tp": 0.0, "stoplimit": 0.0}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1
```

- [ ] **Step 2: Run to verify failures**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_normalize.py -v
```
Expected: FAIL — `ImportError: cannot import name '_snap_price'`.

- [ ] **Step 3: Implement in `backend/copier/executor.py`**

**(a)** Change the symbols import:

```python
from .symbols import resolve_symbol_flag
```

(Remove `resolve_symbol` from the import — after Tasks 5–6 the executor no longer uses it; the wrapper itself stays in symbols.py.)

**(b)** Add constants + helpers near `_round_price`:

```python
MAX_NORM_OFFSET_FRAC = 0.02   # |offset| beyond 2% of price = mapping/quote problem


def _snap_price(value: float, info) -> float:
    """Tick-size snap for normalized prices: offset-shifted values can land
    off-grid on instruments ticking at 0.1/0.25, where digit-rounding alone
    keeps them invalid."""
    if not value:
        return 0.0
    tick = getattr(info, "trade_tick_size", 0) or 0
    if tick > 0:
        value = round(value / tick) * tick
    return round(value, info.digits)


def _px(value: float, info, normalize: bool) -> float:
    """Digit-round (legacy verbatim path) or tick-snap (normalized path)."""
    return _snap_price(value, info) if normalize else _round_price(value, info.digits)


def _quote_offset(mt5, db, node, ev: Event, symbol: str) -> float | None:
    """node_mid - master_mid for a normalize-flagged pending event; the master
    quote rides in ev.data (attached by the parent's watcher at emit time).
    None = cannot normalize — the CALLER MUST SKIP the copy: a verbatim price
    on a flagged symbol is exactly the misplacement this feature removes.
    Logging/notify already done here."""
    m_bid = ev.data.get("master_bid") or 0.0
    m_ask = ev.data.get("master_ask") or 0.0
    tick = mt5.symbol_info_tick(symbol)
    n_bid = getattr(tick, "bid", 0.0) or 0.0
    n_ask = getattr(tick, "ask", 0.0) or 0.0
    if m_bid <= 0 or m_ask <= 0 or n_bid <= 0 or n_ask <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error="normalize: master/node quote unavailable; not copying")
        notify_admin("normalize_no_quotes",
                     f"node={node.name} {symbol} master={ev.ticket}")
        return None
    master_mid = (m_bid + m_ask) / 2
    offset = (n_bid + n_ask) / 2 - master_mid
    if abs(offset) > MAX_NORM_OFFSET_FRAC * master_mid:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error=f"normalize: offset {offset:.2f} exceeds "
                        f"{MAX_NORM_OFFSET_FRAC:.0%} of price; check symbol mapping")
        notify_admin("normalize_offset_too_large",
                     f"node={node.name} {symbol} offset={offset:.2f} master={ev.ticket}")
        return None
    return offset
```

**(c)** `_handle_pending_placed`: replace the resolution line and the request build. The function becomes:

```python
def _handle_pending_placed(mt5, db, node: CopierNode, ev: Event) -> None:
    existing = (db.query(CopierPositionMap)
                  .filter_by(node_id=node.id, parent_ticket=ev.ticket,
                             kind="pending")
                  .first())
    if existing is not None:
        log_event(db, "duplicate_pending_skipped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_place")
        return
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    if resolved is None:
        log_event(db, "symbol_unmapped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="pending_place")
        return
    symbol, normalize = resolved
    mt5.symbol_select(symbol, True)
    info = mt5.symbol_info(symbol)
    if not info:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="pending_place", error="no symbol info")
        return
    master_contract = ev.data.get("master_contract")
    if not master_contract or master_contract <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="pending_place", error="master contract size unknown; not sizing order")
        return
    vol, clamped = compute_slave_volume(
        ev.data["volume"], node.risk_pct, master_contract,
        info.trade_contract_size, info.volume_min, info.volume_max, info.volume_step)
    if vol <= 0:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action="pending_place", error="computed volume is 0")
        return
    price = ev.data["price"]
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    stoplimit = ev.data.get("stoplimit") or 0.0
    offset = 0.0
    if normalize:
        off = _quote_offset(mt5, db, node, ev, symbol)
        if off is None:
            return
        offset = off
        price += offset
        if sl:
            sl += offset
        if tp:
            tp += offset
        if stoplimit:
            stoplimit += offset
    request = {
        "action": mt5.TRADE_ACTION_PENDING,
        "symbol": symbol,
        "volume": vol,
        "type": ev.data["type"],                     # same MT5 order-type enum
        "price": _px(price, info, normalize),
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    if stoplimit:
        request["stoplimit"] = _px(stoplimit, info, normalize)
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, node, ev, "pending_place", result, request)
        return
    try:
        db.add(CopierPositionMap(parent_ticket=ev.ticket, node_id=node.id,
                                 node_ticket=result.order, kind="pending",
                                 state="open", symbol=ev.symbol,
                                 parent_volume=ev.data["volume"], node_volume=vol))
        db.commit()
    except Exception as exc:
        db.rollback()
        log_event(db, "copy_pending_untracked", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=symbol, action="pending_place",
                  error=f"pending placed (node ticket {result.order}) but mapping "
                        f"write failed: {exc}")
        notify_admin("copy_pending_untracked",
                     f"node={node.name} {symbol} master={ev.ticket} "
                     f"node_ticket={result.order}")
        return
    logged = {**request, "normalize_offset": round(offset, 5)} if normalize else request
    log_event(db, "copy_pending", parent_ticket=ev.ticket, node_id=node.id,
              symbol=symbol, action="pending_place", retcode=result.retcode,
              request=json.dumps(logged, default=str), clamped=clamped)
```

(NOTE: the untracked-mapping comment block from the original is preserved above minus prose trimmed to fit — keep the original longer comment if merging by hand. The behavioral delta vs today is ONLY: `resolve_symbol_flag`, the offset block, `_px` rounding, and `request=` added to the success `log_event`.)

**(d)** `_handle_pending_modified` — full replacement:

```python
def _handle_pending_modified(mt5, db, node: CopierNode, ev: Event) -> None:
    row = _map_row(db, node.id, ev.ticket, "pending")
    if row is None:
        return
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    symbol, normalize = resolved if resolved is not None else (ev.symbol, False)
    info = mt5.symbol_info(symbol)
    if not info:
        # Guessing digits=5 would silently mis-round price/SL/TP on JPY/
        # metals/indices — skip the modify and surface it (mirrors _handle_open).
        _fail(db, node, ev, "pending_modify", None, {"error": "no symbol info"})
        return
    price = ev.data["price"]
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    stoplimit = ev.data.get("stoplimit") or 0.0
    offset = 0.0
    if normalize:
        # Fresh offset on every master touch — doubles as re-normalization
        # when the cross-broker basis drifted since placement.
        off = _quote_offset(mt5, db, node, ev, symbol)
        if off is None:
            return
        offset = off
        price += offset
        if sl:
            sl += offset
        if tp:
            tp += offset
        if stoplimit:
            stoplimit += offset
    request = {
        "action": mt5.TRADE_ACTION_MODIFY,
        "order": row.node_ticket,
        "price": _px(price, info, normalize),
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
        "type_time": mt5.ORDER_TIME_GTC,
    }
    if stoplimit:
        request["stoplimit"] = _px(stoplimit, info, normalize)
    result = send_with_retry(mt5, request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        _fail(db, node, ev, "pending_modify", result, request)
        return
    logged = {**request, "normalize_offset": round(offset, 5)} if normalize else request
    log_event(db, "copy_pending_modify", parent_ticket=ev.ticket,
              node_id=node.id, symbol=symbol, action="pending_modify",
              retcode=result.retcode, request=json.dumps(logged, default=str))
```

- [ ] **Step 4: Run the new file + pendings regressions**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_normalize.py tests/test_copier_executor_pendings.py -v
```
Expected: ALL PASS. (Unflagged EURUSD tests in the pendings file resolve by exact name → `normalize=False` → `_round_price` path, prices unchanged.)

---

### Task 6: Market-copy SL/TP normalization (open + modify)

**Files:**
- Modify: `backend/copier/executor.py` (`_handle_open`, `_handle_modify`)
- Test: `backend/tests/test_copier_normalize.py` (append)

**Interfaces:**
- Consumes: `resolve_symbol_flag`, `_px` (Task 5), `_resting_fallback` shape of `_handle_modify` (Task 4), `position_modified.price_open` (Task 3), `position_opened.price_open` (already emitted by diff.py).
- Produces: distance-translated SL/TP on flagged symbols; new log event `normalize_no_anchor` (open-path fallback to verbatim when `price_open` missing).

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_copier_normalize.py`:

```python
def test_market_open_normalized_sl_tp_are_distances(db_session, node):
    """Buy at own ask 30076; master opened at 30000 with SL 29900 (−100) and
    TP 30300 (+300) -> node SL 29976 / TP 30376. No master tick needed."""
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node,
                 Event("position_opened", 40, "NAS100",
                       {"type": 0, "volume": 0.5, "sl": 29900.0, "tp": 30300.0,
                        "price_open": 30000.0, "master_contract": 1.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_DEAL
    assert req["price"] == pytest.approx(30076.0)
    assert req["sl"] == pytest.approx(29976.0)
    assert req["tp"] == pytest.approx(30376.0)


def test_market_open_unflagged_sl_tp_verbatim(db_session, node):
    mt5 = _mt5_index()
    handle_event(mt5, db_session, node,
                 Event("position_opened", 40, "NAS100",
                       {"type": 0, "volume": 0.5, "sl": 29900.0, "tp": 30300.0,
                        "price_open": 30000.0, "master_contract": 1.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["sl"] == pytest.approx(29900.0)
    assert req["tp"] == pytest.approx(30300.0)


def test_market_open_normalized_missing_anchor_falls_back_verbatim(db_session, node):
    """No price_open in the event (defensive: stale event shape): SL/TP go
    verbatim + normalize_no_anchor is logged — a naked position would be worse."""
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node,
                 Event("position_opened", 40, "NAS100",
                       {"type": 0, "volume": 0.5, "sl": 29900.0, "tp": 30300.0,
                        "master_contract": 1.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["sl"] == pytest.approx(29900.0)
    assert db_session.query(CopierLog).filter_by(event="normalize_no_anchor").count() == 1


def test_position_modify_normalized_uses_both_anchors(db_session, node):
    """node_sl = node_open + (master_sl − master_open) = 30080 + (−50) = 30030."""
    db_session.add(CopierPositionMap(parent_ticket=40, node_id=node.id,
                                     node_ticket=888, kind="position",
                                     state="open", symbol="NAS100"))
    db_session.commit()
    mt5 = _mt5_index()
    _flag(db_session, node)
    mt5.positions_get.return_value = [MagicMock(ticket=888, price_open=30080.0)]
    handle_event(mt5, db_session, node,
                 Event("position_modified", 40, "NAS100",
                       {"sl": 29950.0, "tp": 30250.0, "price_open": 30000.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_SLTP and req["position"] == 888
    assert req["sl"] == pytest.approx(30030.0)
    assert req["tp"] == pytest.approx(30330.0)


def test_position_modify_normalized_position_unreadable_skips(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=40, node_id=node.id,
                                     node_ticket=888, kind="position",
                                     state="open", symbol="NAS100"))
    db_session.commit()
    mt5 = _mt5_index()
    _flag(db_session, node)
    mt5.positions_get.return_value = None              # IPC error
    handle_event(mt5, db_session, node,
                 Event("position_modified", 40, "NAS100",
                       {"sl": 29950.0, "tp": 30250.0, "price_open": 30000.0}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_position_modify_normalized_clear_stops_passthrough(db_session, node):
    """sl=0/tp=0 (stops removed) needs no anchors and must pass through as 0."""
    db_session.add(CopierPositionMap(parent_ticket=40, node_id=node.id,
                                     node_ticket=888, kind="position",
                                     state="open", symbol="NAS100"))
    db_session.commit()
    mt5 = _mt5_index()
    _flag(db_session, node)
    handle_event(mt5, db_session, node,
                 Event("position_modified", 40, "NAS100",
                       {"sl": 0.0, "tp": 0.0, "price_open": 30000.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["sl"] == 0.0 and req["tp"] == 0.0
    mt5.positions_get.assert_not_called()              # no anchors needed
```

- [ ] **Step 2: Run to verify failures**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_normalize.py -v -k "market_open or position_modify"
```
Expected: normalization tests FAIL (SL/TP arrive verbatim); the two verbatim tests may already pass.

- [ ] **Step 3: Implement `_handle_open` changes**

In `_handle_open`, replace the resolution line:

```python
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    if resolved is None:
        log_event(db, "symbol_unmapped", parent_ticket=ev.ticket,
                  node_id=node.id, symbol=ev.symbol, action="open")
        return
    symbol, normalize = resolved
```

and replace the request build (from `is_buy = ...` through the `request = {...}` literal):

```python
    is_buy = ev.data["type"] == 0
    entry_side = tick.ask if is_buy else tick.bid
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    if normalize and (sl or tp):
        # Distance translation off the price_open anchor: exact on risk and
        # needs no master tick (position_opened carries price_open).
        anchor = ev.data.get("price_open") or 0.0
        if anchor > 0:
            if sl:
                sl = entry_side + (sl - anchor)
            if tp:
                tp = entry_side + (tp - anchor)
        else:
            log_event(db, "normalize_no_anchor", parent_ticket=ev.ticket,
                      node_id=node.id, symbol=symbol, action="open",
                      error="master price_open missing; SL/TP copied verbatim")
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": vol,
        "type": mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL,
        "price": entry_side,
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
        "deviation": node.deviation_points,
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
```

(`"price": entry_side` is the same value as the old `tick.ask if is_buy else tick.bid`.)

- [ ] **Step 4: Implement `_handle_modify` changes**

Replace everything between the Task 4 fallback block and `result = send_with_retry(...)`:

```python
    resolved = resolve_symbol_flag(db, mt5, node.id, ev.symbol)
    symbol, normalize = resolved if resolved is not None else (ev.symbol, False)
    info = mt5.symbol_info(symbol)
    if not info:
        # Guessing digits=5 would silently mis-round SL/TP on JPY/metals/
        # indices — skip the modify and surface it (mirrors _handle_open).
        _fail(db, node, ev, "modify", None, {"error": "no symbol info"})
        return
    sl = ev.data.get("sl") or 0.0
    tp = ev.data.get("tp") or 0.0
    if normalize and (sl or tp):
        anchor = ev.data.get("price_open") or 0.0
        positions = mt5.positions_get(ticket=row.node_ticket)
        if not anchor or positions is None or not positions:
            # Without both anchors a translated stop cannot be computed, and a
            # verbatim one would sit on the wrong quote basis — skip, surface.
            _fail(db, node, ev, "modify", None,
                  {"error": "normalize: master price_open or node position unavailable"})
            return
        node_open = positions[0].price_open
        if sl:
            sl = node_open + (sl - anchor)
        if tp:
            tp = node_open + (tp - anchor)
    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "position": row.node_ticket,
        "symbol": symbol,
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
    }
```

- [ ] **Step 5: Run the full backend copier battery**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_normalize.py tests/test_copier_executor.py tests/test_copier_executor_pendings.py tests/test_copier_symbols.py -v
```
Expected: ALL PASS. (Existing `_handle_open`/`_handle_modify` tests use unflagged symbols → `normalize=False` → `_round_price`, identical requests.)

---

### Task 7: Admin UI — flag on the symbol-map editor

**Files:**
- Modify: `frontend/lib/queries.ts:663-665` (`CopierSymbolMapRow`), `:747-754` (`useUpsertCopierSymbolMap`)
- Modify: `frontend/app/admin/copier/page.tsx:398-424` (`SymbolMapEditor`)

**Interfaces:**
- Consumes: API fields from Task 1.
- Produces: `CopierSymbolMapRow.normalize_price: boolean`; upsert mutation accepts `normalize_price?: boolean`; editor shows a per-row `⇄` toggle and a "normalize price" checkbox on the add form.

- [ ] **Step 1: Types + mutation in `frontend/lib/queries.ts`**

```typescript
export interface CopierSymbolMapRow {
  id: number; node_id: number; parent_symbol: string; local_symbol: string; source: string;
  normalize_price: boolean;
}
```

```typescript
export function useUpsertCopierSymbolMap() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (m: { node_id: number; parent_symbol: string; local_symbol: string;
                      normalize_price?: boolean }) =>
      api.post("/admin/copier/symbol-map", m).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["copier"] }),
  });
}
```

- [ ] **Step 2: Editor UI in `frontend/app/admin/copier/page.tsx`**

In `SymbolMapEditor`, add state next to the other `useState` calls:

```tsx
  const [normalize, setNormalize] = useState(false);
```

Update `add`:

```tsx
  const add = () => {
    if (!canAdd) return;
    upsert.mutate(
      { node_id: Number(nodeId), parent_symbol: parentSym.trim(), local_symbol: localSym.trim(),
        normalize_price: normalize },
      { onSuccess: () => { setParentSym(""); setLocalSym(""); setNormalize(false); } },
    );
  };
```

Replace the row render (the `rows.map` block) with:

```tsx
      {rows.map((r) => (
        <p key={r.id} className="text-muted-foreground flex items-center gap-2">
          <span>{nodeName(r.node_id)}: {r.parent_symbol} → {r.local_symbol} ({r.source})</span>
          <button type="button" aria-label="toggle price normalization"
                  title="Normalize prices: translate pending price / SL / TP into this node's quote basis (for symbols whose brokers quote different levels, e.g. indices). Toggling marks the row manual."
                  className={r.normalize_price ? "text-primary font-medium" : "opacity-40 hover:opacity-100"}
                  onClick={() => upsert.mutate({ node_id: r.node_id, parent_symbol: r.parent_symbol,
                                                 local_symbol: r.local_symbol,
                                                 normalize_price: !r.normalize_price })}>
            ⇄{r.normalize_price ? " norm" : ""}
          </button>
          <button type="button" aria-label="delete mapping"
                  className="text-destructive hover:underline" onClick={() => del.mutate(r.id)}>×</button>
        </p>
      ))}
```

In the add form (inside the `<div className="mt-2 flex flex-wrap items-end gap-2">`, after the local-symbol input's wrapper `div` and before the Add button), insert:

```tsx
          <label className="flex items-center gap-1 text-xs pb-2 cursor-pointer select-none">
            <input type="checkbox" checked={normalize}
                   onChange={(e) => setNormalize(e.target.checked)} />
            normalize price
          </label>
```

- [ ] **Step 3: Typecheck + lint**

```powershell
cd frontend; npx tsc --noEmit
cd frontend; npm run lint
```
Expected: both clean (fix any errors they surface in the touched files only).

---

### Task 8: Full focused verification + docs + commit gate

**Files:**
- Modify: `CLAUDE.md` (Copier section — one sentence)
- Modify: `docs/superpowers/specs/2026-07-13-copier-price-normalizer-design.md` (Status line only)

- [ ] **Step 1: Run every copier-related backend test file**

```powershell
cd backend; C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_diff.py tests/test_copier_node.py tests/test_copier_symbols.py tests/test_copier_executor.py tests/test_copier_executor_pendings.py tests/test_copier_normalize.py tests/test_copier_router.py tests/test_copier_models.py tests/test_copier_reconcile.py -q
```
Expected: ALL PASS, zero failures. Do NOT run the full suite.

- [ ] **Step 2: Alembic sanity**

```powershell
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini current
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini check
```
Expected: `current` shows the new revision as head; `check` detects no new operations.

- [ ] **Step 3: Document**

In `CLAUDE.md`, inside the `#### Copier` bullet (after the sentence about `CopierControl`/armed), append one sentence:

```
Per-edge price normalization: `copier_symbol_map.normalize_price` translates
pending price/stoplimit/SL/TP by the live quote offset (node mid − parent mid,
capped at 2%) and market-copy SL/TP as distances from `price_open` anchors;
the fill-sync forced market entry was removed — a lagging node pending keeps
resting and is resolved by resting-pending fallbacks (see
docs/superpowers/specs/2026-07-13-copier-price-normalizer-design.md).
```

In the spec header, change `- **Status:** Approved design, pending implementation plan` to `- **Status:** Implemented (2026-07-13)`.

- [ ] **Step 4: Commit gate — ASK THE USER**

Do NOT commit. Report: test results, files changed, migration revision id. Ask the user whether to commit (single batch commit, message below) — only proceed on explicit "yes":

```
feat(copier): per-symbol price normalizer + remove fill-sync forced market entry

Flagged symbol-map edges translate pending price/stoplimit/SL/TP into the
node broker's quote basis (live mid-offset, 2% cap, tick-size snap) and
market-copy SL/TP as price_open-anchored distances. Master fills no longer
force a market entry on lagging nodes: the node limit keeps resting, with
new fallbacks for master close/modify/partial/delete over a resting pending
(incl. orphaning a node position whose master pending was cancelled).
```

---

## Self-Review Notes (already applied)

- Spec §3 flag-on-row + identity rows → Task 1/2; §4 offset capture/apply/guards → Tasks 3/5; §5 anchors → Tasks 3/6; §6 fill-sync removal + fallbacks + `pending_deleted` orphan re-key → Task 4; §7 cascade needs no code; §8 schema/API/UI → Tasks 1/7; §9 tests distributed per task; §10 residuals need no code.
- Type consistency: `resolve_symbol_flag` returns `tuple[str, bool] | None` and every consumer unpacks or defaults `(ev.symbol, False)`; `_px(value, info, normalize)` used in Tasks 5 and 6 with the same signature; `FILL_GRACE_S` is the only fill-timing constant left.
- The one deliberate spec deviation: separate skip-log names collapsed to a single `skipped_resting_pending` (action column already distinguishes the event kind).
