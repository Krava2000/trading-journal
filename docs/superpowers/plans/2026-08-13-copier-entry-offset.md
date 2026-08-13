# Copier Per-Edge Entry Offset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A per-(node, symbol) manual entry offset that shifts a child node's pending entry price (mirror semantics: buys +X, sells −X; X>0 = easier fill) to compensate cross-broker spread differences.

**Architecture:** New `entry_offset` Float column on `copier_symbol_map` (next to `normalize_price`). `resolve_symbol_flag` grows to a 3-tuple. The executor applies the signed shift in `_handle_pending_placed` / `_handle_pending_modified` only (entry `price` + `stoplimit`; SL/TP and market copies untouched), guarded at 2% of master price. `diff.py` adds the order `type` to `pending_modified` events so the executor knows the side on modify. Admin UI: offset field in the symbol-map add form + inline per-row editor.

**Tech Stack:** FastAPI + SQLAlchemy + Alembic (backend), pytest (MagicMock mt5 + in-memory SQLite `db_session` fixture), Next.js + TanStack Query (frontend).

**Spec:** `docs/superpowers/specs/2026-08-13-copier-entry-offset-design.md`

## Global Constraints

- Python interpreter: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe` (system 3.14 lacks deps).
- Run pytest from `backend/` (`cd backend && python -m pytest ...`).
- **NO git commits at any step** — the user commits explicitly at the end (standing user preference overrides this skill's commit steps).
- Focused tests only — never the full suite.
- Mirror semantics exactly: stored X > 0 means "easier entry"; executor applies `+X` to buy types (even MT5 enum: 2, 4, 6), `−X` to sell types (odd: 3, 5, 7).
- X = 0 (or no map row) must reproduce today's requests bit-for-bit.
- Fat-finger guard reuses `MAX_NORM_OFFSET_FRAC` (0.02) against the MASTER price.
- `alembic.ini` stays ASCII-only; revision files never import application code.

---

### Task 1: Model column + Alembic revision

**Files:**
- Modify: `backend/models.py` (class `CopierSymbolMap`, ~line 734)
- Create: `backend/alembic/versions/<autogen>_add_entry_offset_to_copier_symbol_map.py`

**Interfaces:**
- Produces: `CopierSymbolMap.entry_offset: Column(Float, nullable=False, default 0.0, server_default "0")` — every later task reads this attribute.

- [ ] **Step 1: Add the column to the model**

In `backend/models.py`, class `CopierSymbolMap`, after the `normalize_price` column:

```python
    # Manual per-edge entry shift for child pendings (spread compensation).
    # Mirror semantics: X>0 = easier fill — executor applies +X to buys,
    # -X to sells. Entry price + stoplimit only; never SL/TP or market copies.
    entry_offset = Column(Float, default=0.0, nullable=False, server_default=text("0"))
```

(`Float` and `text` are already imported in models.py.)

- [ ] **Step 2: Autogenerate the revision**

```bash
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini revision --autogenerate -m "add_entry_offset_to_copier_symbol_map"
```

- [ ] **Step 3: Review and trim the generated file**

The revision must contain ONLY this (trim any unrelated dev-DB drift, as the
normalize revision e2a212f3ff21 had to; keep the header docstring pointing at
the spec):

```python
def upgrade() -> None:
    op.add_column('copier_symbol_map',
                  sa.Column('entry_offset', sa.Float(),
                            server_default=sa.text('0'), nullable=False))


def downgrade() -> None:
    op.drop_column('copier_symbol_map', 'entry_offset')
```

`down_revision` must be `'507c92def905'` (current head).

- [ ] **Step 4: Apply and verify**

```bash
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini upgrade head
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m alembic -c backend/alembic.ini check
```

Expected: upgrade runs the one revision; `check` reports no new upgrade operations.

- [ ] **Step 5: Migration-chain test still green**

`backend/tests/test_copier_migrate_upgrade.py` pins its target to `e55a16e320d8` (not "head") so it is untouched; the full-chain SQLite test must still pass:

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_migrations.py -q
```

Expected: PASS.

---

### Task 2: API — schema field + router round-trip

**Files:**
- Modify: `backend/schemas.py` (class `CopierSymbolMapIn`, ~line 722)
- Modify: `backend/routers/copier.py` (`list_symbol_map` ~line 200, `upsert_symbol_map` ~line 208)
- Test: `backend/tests/test_copier_router.py` (append after `test_symbol_map_normalize_price_roundtrip`)

**Interfaces:**
- Consumes: `CopierSymbolMap.entry_offset` (Task 1).
- Produces: `CopierSymbolMapIn.entry_offset: float = 0` (validated ±1e6, no inf/nan); `GET /admin/copier/symbol-map` items carry `"entry_offset": float`; POST upserts it.

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_copier_router.py`:

```python
def test_symbol_map_entry_offset_roundtrip(client, admin_headers):
    """entry_offset: defaults to 0, settable, upsert WITHOUT the field resets
    to 0 (same contract as normalize_price — the UI always sends the current
    value), garbage magnitudes are rejected."""
    r = client.post("/api/admin/copier/nodes", json=_node("eo", login=705), headers=admin_headers)
    nid = r.json()["id"]
    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "XAUUSD",
                          "local_symbol": "XAUUSD", "entry_offset": 0.2},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "XAUUSD")
    assert row["entry_offset"] == pytest.approx(0.2)

    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "XAUUSD",
                          "local_symbol": "XAUUSD"},
                    headers=admin_headers)
    assert r.status_code == 200
    rows = client.get("/api/admin/copier/symbol-map", headers=admin_headers).json()
    row = next(x for x in rows if x["parent_symbol"] == "XAUUSD")
    assert row["entry_offset"] == 0.0

    r = client.post("/api/admin/copier/symbol-map",
                    json={"node_id": nid, "parent_symbol": "XAUUSD",
                          "local_symbol": "XAUUSD", "entry_offset": 1e7},
                    headers=admin_headers)
    assert r.status_code == 422
```

(`pytest` is already imported in that file; `_node` helper exists there.)

- [ ] **Step 2: Run to verify it fails**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_router.py::test_symbol_map_entry_offset_roundtrip -q
```

Expected: FAIL — `KeyError: 'entry_offset'` on the GET body.

- [ ] **Step 3: Implement**

`backend/schemas.py`, class `CopierSymbolMapIn` — add after `normalize_price`:

```python
    # Mirror-semantics entry shift (X>0 = easier fill: buys +X, sells -X).
    entry_offset: float = Field(default=0.0, ge=-1e6, le=1e6, allow_inf_nan=False)
```

`backend/routers/copier.py`, `list_symbol_map` — add the field to the dict:

```python
    return [{"id": r.id, "node_id": r.node_id, "parent_symbol": r.parent_symbol,
             "local_symbol": r.local_symbol, "source": r.source,
             "normalize_price": r.normalize_price,
             "entry_offset": r.entry_offset} for r in rows]
```

`upsert_symbol_map` — update branch gains one line (create branch already gets it via `**data.model_dump()`):

```python
    if row:
        row.local_symbol, row.source = data.local_symbol, "manual"
        row.normalize_price = data.normalize_price
        row.entry_offset = data.entry_offset
```

- [ ] **Step 4: Run to verify it passes**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_router.py -q
```

Expected: all PASS (the whole router file — the normalize round-trip must not regress).

---

### Task 3: `resolve_symbol_flag` → 3-tuple

**Files:**
- Modify: `backend/copier/symbols.py`
- Modify: `backend/copier/executor.py` (4 unpack sites — keeps imports compiling; offset USE comes in Task 5)
- Test: `backend/tests/test_copier_symbols.py`

**Interfaces:**
- Consumes: `CopierSymbolMap.entry_offset` (Task 1).
- Produces: `resolve_symbol_flag(db, mt5, node_id, parent_symbol) -> tuple[str, bool, float] | None` — `(local_symbol, normalize_price, entry_offset)`. Non-row resolutions return `(..., False, 0.0)`. `resolve_symbol` keeps its `str | None` signature.

- [ ] **Step 1: Update the three existing tuple assertions + add the offset test**

In `backend/tests/test_copier_symbols.py` change:

```python
    assert resolve_symbol_flag(db_session, MagicMock(), 1, "NAS100") == ("US100.cash", True, 0.0)
```

```python
    assert resolve_symbol_flag(db_session, mt5, 1, "EURUSD") == ("EURUSD", False, 0.0)
```

```python
    assert resolve_symbol_flag(db_session, mt5, 1, "EURUSD") == ("EURUSD.r", False, 0.0)
```

Append:

```python
def test_resolve_flag_explicit_row_carries_entry_offset(db_session):
    _seed_node(db_session)
    db_session.add(CopierSymbolMap(node_id=1, parent_symbol="XAUUSD",
                                   local_symbol="XAUUSD", source="manual",
                                   entry_offset=0.2))
    db_session.commit()
    assert resolve_symbol_flag(db_session, MagicMock(), 1, "XAUUSD") == ("XAUUSD", False, 0.2)
```

- [ ] **Step 2: Run to verify the new/changed tests fail**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_symbols.py -q
```

Expected: 4 FAIL (three 2-tuple != 3-tuple mismatches + the new test), rest PASS.

- [ ] **Step 3: Implement in `symbols.py`**

```python
def resolve_symbol_flag(db, mt5, node_id: int, parent_symbol: str) -> tuple[str, bool, float] | None:
    """(local_symbol, normalize_price, entry_offset) for this edge, or None
    when unmapped. Flags/offset are carried only by an explicit map row —
    exact-name and auto-suffix resolutions default to (False, 0.0) (the admin
    flags an edge by creating/editing its row, identity rows included)."""
    row = (db.query(CopierSymbolMap)
             .filter_by(node_id=node_id, parent_symbol=parent_symbol)
             .first())
    if row:
        return row.local_symbol, bool(row.normalize_price), float(row.entry_offset or 0.0)

    info = mt5.symbol_info(parent_symbol)
    if info is not None and info.trade_mode != _TRADE_MODE_DISABLED:
        return parent_symbol, False, 0.0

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
    return resolved, False, 0.0
```

(`resolve_symbol` needs no change — it already does `res[0]`.)

In `backend/copier/executor.py` update the four unpack sites so a 3-tuple doesn't crash them (offset is USED only in Task 5):

`_handle_open` (~line 154): `symbol, normalize = resolved` → `symbol, normalize, _ = resolved`

`_handle_modify` (~line 332): `symbol, normalize = resolved if resolved is not None else (ev.symbol, False)` → `symbol, normalize, _ = resolved if resolved is not None else (ev.symbol, False, 0.0)`

`_handle_pending_placed` (~line 491): `symbol, normalize = resolved` → `symbol, normalize, entry_offset = resolved`

`_handle_pending_modified` (~line 577): `symbol, normalize = resolved if resolved is not None else (ev.symbol, False)` → `symbol, normalize, entry_offset = resolved if resolved is not None else (ev.symbol, False, 0.0)`

- [ ] **Step 4: Run to verify everything passes**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_symbols.py tests/test_copier_normalize.py tests/test_copier_executor_pendings.py -q
```

Expected: all PASS (unpack changes are behavior-neutral).

---

### Task 4: `pending_modified` events carry the order side

**Files:**
- Modify: `backend/copier/diff.py` (~line 14)
- Test: `backend/tests/test_copier_diff.py` (`test_pending_placed_modified_deleted`)

**Interfaces:**
- Produces: `pending_modified` `Event.data` gains `"type": <mt5 order-type int>` (the `PendState.type` already in the snapshot). Task 5's `_handle_pending_modified` reads `ev.data.get("type")`.

- [ ] **Step 1: Extend the diff test**

In `test_pending_placed_modified_deleted`, after `assert ev[0].data["price"] == 1.08` add:

```python
    assert ev[0].data["type"] == 2      # side rides along for the entry offset
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_diff.py::test_pending_placed_modified_deleted -q
```

Expected: FAIL — `KeyError: 'type'`.

- [ ] **Step 3: Implement in `diff.py`**

```python
            if (c.price, c.sl, c.tp, c.stoplimit) != (pend.price, pend.sl, pend.tp, pend.stoplimit):
                events.append(Event("pending_modified", ticket, c.symbol,
                                    {"type": c.type, "price": c.price, "sl": c.sl,
                                     "tp": c.tp, "stoplimit": c.stoplimit}))
```

- [ ] **Step 4: Run to verify it passes**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_diff.py -q
```

Expected: all PASS.

---

### Task 5: Executor applies the mirror shift (TDD, new test file)

**Files:**
- Modify: `backend/copier/executor.py` (`_handle_pending_placed`, `_handle_pending_modified`, new helper `_entry_shift`)
- Create: `backend/tests/test_copier_entry_offset.py`

**Interfaces:**
- Consumes: 3-tuple from Task 3; `"type"` on `pending_modified` from Task 4; `MAX_NORM_OFFSET_FRAC`, `log_event`, `notify_admin`, `_px` — all already in `executor.py`.
- Produces: `_entry_shift(db, node, ev, symbol, entry_offset) -> float | None` — signed shift (`None` = caller must skip the copy). Log rows `copy_pending` / `copy_pending_modify` include `"entry_offset": <applied signed shift>` in their request JSON when nonzero.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_copier_entry_offset.py`:

```python
"""Per-edge manual entry offset: mirror semantics on child pendings.

Stored X = "how much easier to enter": buys get price+X, sells price-X — the
sign depends only on order SIDE, never limit-vs-stop (sells trigger on bid,
buys on ask; a wider child spread sits bid lower / ask higher). SL/TP stay
untouched, market copies ignore the offset entirely, X=0 must reproduce
today's requests bit-for-bit."""
import json
from unittest.mock import MagicMock

import pytest

from backend.copier.events import Event
from backend.copier.executor import handle_event
from backend.models import CopierLog, CopierNode, CopierPositionMap, CopierSymbolMap

DONE = 10009


def _mt5(bid=4009.5, ask=4009.9, tick_size=0.01):
    m = MagicMock()
    m.TRADE_RETCODE_DONE = DONE
    m.TRADE_ACTION_DEAL, m.TRADE_ACTION_PENDING = 1, 5
    m.TRADE_ACTION_SLTP, m.TRADE_ACTION_MODIFY, m.TRADE_ACTION_REMOVE = 6, 7, 8
    m.ORDER_TYPE_BUY, m.ORDER_TYPE_SELL = 0, 1
    m.ORDER_TIME_GTC = 0
    m.ORDER_FILLING_IOC, m.ORDER_FILLING_FOK = 1, 2
    m.symbol_info.return_value = MagicMock(
        trade_contract_size=100.0, volume_min=0.01, volume_max=100.0,
        volume_step=0.01, digits=2, trade_tick_size=tick_size, trade_mode=4)
    m.symbol_info_tick.return_value = MagicMock(bid=bid, ask=ask)
    m.order_send.return_value = MagicMock(retcode=DONE, order=777, comment="ok")
    return m


@pytest.fixture
def node(db_session):
    n = CopierNode(name="s1", terminal_path="C:/x/terminal64.exe", login=2,
                   server="S", password="pw", risk_pct=100, enabled=True)
    db_session.add(n)
    db_session.commit()
    return n


def _offset(db, node, x, parent="XAUUSD", local="XAUUSD", normalize=False):
    db.add(CopierSymbolMap(node_id=node.id, parent_symbol=parent,
                           local_symbol=local, source="manual",
                           normalize_price=normalize, entry_offset=x))
    db.commit()


def _placed(otype=3, price=4010.0, sl=4020.0, tp=4000.0, stoplimit=0.0, **extra):
    data = {"type": otype, "volume": 0.5, "price": price, "sl": sl, "tp": tp,
            "stoplimit": stoplimit, "master_contract": 100.0, **extra}
    return Event("pending_placed", 30, "XAUUSD", data)


def _pending_row(db, node, ticket=30, node_ticket=777):
    db.add(CopierPositionMap(parent_ticket=ticket, node_id=node.id,
                             node_ticket=node_ticket, kind="pending",
                             state="open", symbol="XAUUSD"))
    db.commit()


def test_sell_limit_shifts_down_sl_tp_untouched(db_session, node):
    mt5 = _mt5()
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node, _placed(otype=3, price=4010.0))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_PENDING
    assert req["price"] == pytest.approx(4009.8)        # sell: -X
    assert req["sl"] == pytest.approx(4020.0)           # never shifted
    assert req["tp"] == pytest.approx(4000.0)
    log = db_session.query(CopierLog).filter_by(event="copy_pending").one()
    assert json.loads(log.request)["entry_offset"] == pytest.approx(-0.2)


def test_buy_limit_shifts_up(db_session, node):
    mt5 = _mt5()
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node, _placed(otype=2, price=4000.0, sl=3990.0, tp=4020.0))
    assert mt5.order_send.call_args.args[0]["price"] == pytest.approx(4000.2)  # buy: +X


def test_sell_stop_shifts_down_same_as_limit(db_session, node):
    mt5 = _mt5()
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node, _placed(otype=5, price=3990.0))
    assert mt5.order_send.call_args.args[0]["price"] == pytest.approx(3989.8)  # side, not stop-ness


def test_buy_stop_limit_shifts_both_prices(db_session, node):
    mt5 = _mt5()
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node,
                 _placed(otype=6, price=4015.0, stoplimit=4014.0))
    req = mt5.order_send.call_args.args[0]
    assert req["price"] == pytest.approx(4015.2)
    assert req["stoplimit"] == pytest.approx(4014.2)


def test_negative_offset_makes_entry_harder(db_session, node):
    mt5 = _mt5()
    _offset(db_session, node, -0.2)
    handle_event(mt5, db_session, node, _placed(otype=3, price=4010.0))
    assert mt5.order_send.call_args.args[0]["price"] == pytest.approx(4010.2)  # sell: -(-X)


def test_zero_offset_row_stays_verbatim(db_session, node):
    mt5 = _mt5()
    _offset(db_session, node, 0.0)
    handle_event(mt5, db_session, node, _placed(otype=3, price=4010.0))
    req = mt5.order_send.call_args.args[0]
    assert req["price"] == pytest.approx(4010.0)
    assert "entry_offset" not in json.loads(
        db_session.query(CopierLog).filter_by(event="copy_pending").one().request)


def test_no_map_row_stays_verbatim(db_session, node):
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _placed(otype=3, price=4010.0))
    assert mt5.order_send.call_args.args[0]["price"] == pytest.approx(4010.0)


def test_offset_above_cap_skips_and_logs(db_session, node):
    mt5 = _mt5()
    _offset(db_session, node, 100.0)                    # > 2% of 4010 (80.2)
    handle_event(mt5, db_session, node, _placed(otype=3, price=4010.0))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "entry offset" in err.error
    assert db_session.query(CopierPositionMap).count() == 0


def test_offset_stacks_with_normalize(db_session, node):
    """Quote offset +1.0 (node mid 4010.9 vs master mid 4009.9) then mirror
    -0.2 for the sell: 4010 + 1.0 - 0.2 = 4010.8."""
    mt5 = _mt5(bid=4010.7, ask=4011.1)
    _offset(db_session, node, 0.2, normalize=True)
    handle_event(mt5, db_session, node,
                 _placed(otype=3, price=4010.0, master_bid=4009.7, master_ask=4010.1))
    req = mt5.order_send.call_args.args[0]
    assert req["price"] == pytest.approx(4010.8)
    logged = json.loads(db_session.query(CopierLog)
                        .filter_by(event="copy_pending").one().request)
    assert logged["normalize_offset"] == pytest.approx(1.0)
    assert logged["entry_offset"] == pytest.approx(-0.2)


def test_offset_snaps_to_tick_size(db_session, node):
    """0.25-tick instrument: 4010 - 0.2 = 4009.8 -> snapped to 4009.75."""
    mt5 = _mt5(tick_size=0.25)
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node, _placed(otype=3, price=4010.0))
    assert mt5.order_send.call_args.args[0]["price"] == pytest.approx(4009.75)


def test_modify_applies_offset(db_session, node):
    _pending_row(db_session, node)
    mt5 = _mt5()
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "XAUUSD",
                       {"type": 3, "price": 4012.0, "sl": 4022.0, "tp": 4002.0,
                        "stoplimit": 0.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_MODIFY and req["order"] == 777
    assert req["price"] == pytest.approx(4011.8)
    assert req["sl"] == pytest.approx(4022.0)           # untouched
    assert req["tp"] == pytest.approx(4002.0)


def test_modify_without_side_with_offset_skips(db_session, node):
    """In-flight event emitted by a pre-deploy watcher has no "type": with an
    offset configured the side is unknowable -> skip + surface, never guess."""
    _pending_row(db_session, node)
    mt5 = _mt5()
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "XAUUSD",
                       {"price": 4012.0, "sl": 0.0, "tp": 0.0, "stoplimit": 0.0}))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "side unknown" in err.error


def test_modify_without_side_zero_offset_ok(db_session, node):
    """No offset configured -> old-shaped event (no "type") keeps working."""
    _pending_row(db_session, node)
    mt5 = _mt5()
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "XAUUSD",
                       {"price": 4012.0, "sl": 0.0, "tp": 0.0, "stoplimit": 0.0}))
    assert mt5.order_send.call_args.args[0]["price"] == pytest.approx(4012.0)


def test_market_open_ignores_offset(db_session, node):
    _offset(db_session, node, 0.2)
    mt5 = _mt5()
    handle_event(mt5, db_session, node,
                 Event("position_opened", 40, "XAUUSD",
                       {"type": 1, "volume": 0.5, "sl": 4020.0, "tp": 4000.0,
                        "price_open": 4010.0, "master_contract": 100.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_DEAL
    assert req["price"] == pytest.approx(4009.5)        # sell fills at bid, unshifted
    assert req["sl"] == pytest.approx(4020.0)
    assert req["tp"] == pytest.approx(4000.0)
```

- [ ] **Step 2: Run to verify the shift tests fail**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_entry_offset.py -q
```

Expected: shift/guard/log tests FAIL (prices come back verbatim, no `entry_offset` key, no `copy_failed`); the verbatim/market tests may already pass.

- [ ] **Step 3: Implement in `executor.py`**

Add after `_quote_offset`:

```python
def _entry_shift(db, node, ev: Event, symbol: str, entry_offset: float) -> float | None:
    """Signed per-edge manual entry shift for a pending event. Mirror
    semantics: stored X>0 = "easier fill" -> +X on buy types (even enum),
    -X on sell types (odd). None = misconfiguration (magnitude out of scale,
    or side unknowable) — the CALLER MUST SKIP the copy, a verbatim price on
    an offset edge is exactly the miss this feature exists to remove.
    Logging/notify already done here. Zero offset short-circuits to 0.0."""
    if not entry_offset:
        return 0.0
    master_price = ev.data.get("price") or 0.0
    if abs(entry_offset) > MAX_NORM_OFFSET_FRAC * master_price:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error=f"entry offset {entry_offset} exceeds "
                        f"{MAX_NORM_OFFSET_FRAC:.0%} of price; check symbol map")
        notify_admin("entry_offset_too_large",
                     f"node={node.name} {symbol} offset={entry_offset} master={ev.ticket}")
        return None
    otype = ev.data.get("type")
    if otype is None:
        log_event(db, "copy_failed", parent_ticket=ev.ticket, node_id=node.id,
                  symbol=symbol, action=ev.kind,
                  error="entry offset configured but order side unknown; not copying")
        notify_admin("entry_offset_no_side",
                     f"node={node.name} {symbol} master={ev.ticket}")
        return None
    return entry_offset if otype % 2 == 0 else -entry_offset
```

In `_handle_pending_placed`, replace the block from `offset = 0.0` through the `request = {...}` / `if stoplimit:` lines with:

```python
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
    shift = _entry_shift(db, node, ev, symbol, entry_offset)
    if shift is None:
        return
    price += shift
    if stoplimit:
        stoplimit += shift
    # Shifted values can land off-grid on 0.1/0.25-tick instruments — snap
    # them like normalized ones; untouched SL/TP keep the legacy rounding.
    snap = normalize or shift != 0.0
    request = {
        "action": mt5.TRADE_ACTION_PENDING,
        "symbol": symbol,
        "volume": vol,
        "type": ev.data["type"],                     # same MT5 order-type enum
        "price": _px(price, info, snap),
        "sl": _px(sl, info, normalize),
        "tp": _px(tp, info, normalize),
        "magic": ev.ticket,
        "comment": f"cp:{ev.ticket}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    if stoplimit:
        request["stoplimit"] = _px(stoplimit, info, snap)
```

and replace the `logged = ...` line at the end of the function with:

```python
    logged = dict(request)
    if normalize:
        logged["normalize_offset"] = round(offset, 5)
    if shift:
        logged["entry_offset"] = round(shift, 5)
    log_event(db, "copy_pending", parent_ticket=ev.ticket, node_id=node.id,
              symbol=symbol, action="pending_place", retcode=result.retcode,
              request=json.dumps(logged, default=str), clamped=clamped)
```

In `_handle_pending_modified`, apply the same pattern: after the `if normalize:` block insert

```python
    shift = _entry_shift(db, node, ev, symbol, entry_offset)
    if shift is None:
        return
    price += shift
    if stoplimit:
        stoplimit += shift
    snap = normalize or shift != 0.0
```

switch the request's `"price"` to `_px(price, info, snap)` and its `stoplimit` line to `request["stoplimit"] = _px(stoplimit, info, snap)` (SL/TP keep `_px(..., info, normalize)`), and replace its `logged = ...` line with:

```python
    logged = dict(request)
    if normalize:
        logged["normalize_offset"] = round(offset, 5)
    if shift:
        logged["entry_offset"] = round(shift, 5)
    log_event(db, "copy_pending_modify", parent_ticket=ev.ticket,
              node_id=node.id, symbol=symbol, action="pending_modify",
              retcode=result.retcode, request=json.dumps(logged, default=str))
```

- [ ] **Step 4: Run the new file + all touched suites**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_entry_offset.py tests/test_copier_normalize.py tests/test_copier_executor_pendings.py tests/test_copier_executor.py -q
```

Expected: all PASS — the normalize suite proves X-absent behavior is unchanged.

---

### Task 6: Admin UI — offset in the symbol-map editor

**Files:**
- Modify: `frontend/lib/queries.ts` (`CopierSymbolMapRow` ~line 679, `useUpsertCopierSymbolMap` ~line 764)
- Modify: `frontend/app/admin/copier/page.tsx` (`SymbolMapEditor`, ~line 519)

**Interfaces:**
- Consumes: API round-trip from Task 2.
- Produces: `CopierSymbolMapRow.entry_offset: number`; upsert mutation accepts `entry_offset?: number`.

- [ ] **Step 1: Types + mutation param in `queries.ts`**

```ts
export interface CopierSymbolMapRow {
  id: number; node_id: number; parent_symbol: string; local_symbol: string; source: string;
  normalize_price: boolean;
  entry_offset: number;
}
```

```ts
    mutationFn: (m: { node_id: number; parent_symbol: string; local_symbol: string;
                      normalize_price?: boolean; entry_offset?: number }) =>
      api.post("/admin/copier/symbol-map", m).then((r) => r.data),
```

- [ ] **Step 2: Inline row editor component in `page.tsx`**

Add above `SymbolMapEditor`:

```tsx
/** Inline editor for a map row's entry offset. Commits on Enter/blur; the
 *  key at the call site re-seeds local state once the server confirms. */
function OffsetCell({ row, onSave }: {
  row: CopierSymbolMapRow; onSave: (v: number) => void;
}) {
  const [val, setVal] = useState(String(row.entry_offset ?? 0));
  const commit = () => {
    const n = Number(val);
    if (!Number.isFinite(n)) { setVal(String(row.entry_offset ?? 0)); return; }
    if (n !== row.entry_offset) onSave(n);
  };
  return (
    <input
      type="number" step="0.01" aria-label="entry offset"
      title="Entry offset: buys +X, sells −X (X>0 = fills easier). 0 = off. Master 4010 sell + X 0.2 → child 4009.8."
      className="w-20 border rounded px-1 py-0.5 text-xs bg-transparent"
      value={val}
      onChange={(e) => setVal(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
    />
  );
}
```

- [ ] **Step 3: Wire the row + preserve offset on the normalize toggle**

In `SymbolMapEditor`'s row `<p>`, insert between the normalize button and the delete button:

```tsx
          <OffsetCell key={`${r.id}:${r.entry_offset}`} row={r}
            onSave={(v) => upsert.mutate({ node_id: r.node_id, parent_symbol: r.parent_symbol,
                                           local_symbol: r.local_symbol,
                                           normalize_price: r.normalize_price,
                                           entry_offset: v })} />
```

and extend the existing normalize-toggle `upsert.mutate` call with `entry_offset: r.entry_offset` (the upsert resets omitted fields to their defaults — without this, toggling normalize would silently zero the offset).

- [ ] **Step 4: Add-form field**

Add state next to `normalize`:

```tsx
  const [offset, setOffset] = useState("");
```

`offset` parses as `const offsetNum = offset.trim() === "" ? 0 : Number(offset);` — extend `canAdd` with `&& Number.isFinite(offsetNum)` and pass `entry_offset: offsetNum` in the add `upsert.mutate` payload; reset with `setOffset("")` in `onSuccess`. New input between "Symbol on this node" and the normalize checkbox:

```tsx
          <div className="space-y-1">
            <Label className="text-xs">Entry offset</Label>
            <Input className="w-24" type="number" step="0.01" placeholder="0.00"
                   title="Buys +X, sells −X (X>0 = fills easier). 0 = off."
                   value={offset} onChange={(e) => setOffset(e.target.value)} />
          </div>
```

- [ ] **Step 5: Type-check and lint**

```bash
cd frontend && npx tsc --noEmit && npm run lint
```

Expected: both clean.

---

### Task 7: Docs + focused sweep

**Files:**
- Modify: `CLAUDE.md` (copier section, after the price-normalization sentence)

- [ ] **Step 1: One CLAUDE.md line**

After the per-edge price normalization sentence in the `#### Copier` section, add:

```
  Per-edge manual entry offset: `copier_symbol_map.entry_offset` shifts child
  pending entries with mirror semantics (X>0 = easier fill: buys +X, sells −X;
  stop-limit shifts both prices; SL/TP and market copies untouched; guarded at
  2% of master price; spec:
  docs/superpowers/specs/2026-08-13-copier-entry-offset-design.md).
```

- [ ] **Step 2: Focused backend sweep (all copier suites touched by this work)**

```bash
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_copier_entry_offset.py tests/test_copier_normalize.py tests/test_copier_symbols.py tests/test_copier_diff.py tests/test_copier_router.py tests/test_copier_executor.py tests/test_copier_executor_pendings.py tests/test_migrations.py -q
```

Expected: all PASS.

- [ ] **Step 3: Report** — summarize for the user; NO commit (user commits explicitly).
