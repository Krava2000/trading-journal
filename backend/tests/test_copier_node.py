"""backend/copier/node.py — merged watcher-half/executor-half unit tests.

Two sections:
  1. Merge-specific cases (is_armed, execute_drain, flush_queue, watch_step
     fan-out) — from the task-4 brief, Step 1 + Step 1b.
  2. Pure watch-half cases ported from the deleted test_copier_watcher.py
     (poll_cycle -> watch_step, WatcherState -> NodeState, master/slave ->
     root-node/child-node, CopierMaster/CopierSlave seeding -> CopierNode
     seeding, {slave_id: queue} -> {child_id: queue}).

Two bugs in the brief's illustrative snippet were fixed while porting (both
verified empirically, see task-4-report.md):
  - `_node()`'s default `parent_id=1` pointed at a CopierNode row that no
    test ever creates. copier_nodes.parent_id is a real self-FK and this
    repo's conftest forces SQLite `PRAGMA foreign_keys=ON` for prod parity,
    so every call using the default raised IntegrityError. Fixed by
    defaulting to `parent_id=None` (root) — none of the functions under test
    (`is_armed`, `execute_drain`, `watch_step`) ever read `node.parent_id`,
    so this is a pure FK fix with no behavioral change.
  - The brief's fan-out test watches node id=2 (login=2, per `_node`'s
    `login=id`) but calls the illustrative `_mt5_holding({...})` with no
    login override; a hardcoded login=1 default would make
    `snapshot_from_mt5`'s identity guard reject every cycle. Fixed by giving
    `_mt5_holding` an explicit `login` kwarg and passing `login=2` at that
    test's two call sites.

Three old watcher tests are intentionally NOT ported (no coverage lost):
  - test_disabled_master_emits_nothing_and_rearms: poll_cycle used to check
    `master.enabled` itself and reset state. watch_step no longer reads
    node.enabled at all — that gate is now is_armed() (unit-tested below)
    plus a 2-line inline branch in run_node's loop
    (`elif state.prev is not None: state.prev = None; state.debouncer.clear()`).
    Confirmed present by code review (see task-4-report.md); a dedicated
    run_node-loop test is out of scope per the brief (Task 8 integration).
  - test_should_attempt_recovery_boundaries: tested watcher.py's standalone
    `should_attempt_recovery()` predicate. node.py inlined the equivalent
    decision in run_node's loop, untested — and it covered only nodes with
    children, so a leaf never re-attached after its terminal restarted (prod
    2026-10-04). Since then it is `recovery_due`, tested at the end of this
    file together with a run_node-loop regression test.
  - test_reconcile_marks_orphans: tested watcher.py's global `reconcile()`.
    Fully superseded by `reconcile_children()`, already covered by
    test_copier_reconcile.py (test_reconcile_only_touches_direct_children,
    test_disabled_child_still_orphaned_but_not_missed).
"""
import queue as queue_mod
from unittest.mock import MagicMock

from backend.copier.node import execute_drain, flush_queue, is_armed, NodeState, watch_step
from backend.copier.events import PosState, Snapshot, snapshot_from_mt5
from backend.models import CopierNode, CopierControl, CopierPositionMap


class FakeQueue:
    def __init__(self, items=None):
        self.items = list(items or [])
    def put(self, x):
        self.items.append(x)
    def get_nowait(self):
        if not self.items:
            raise queue_mod.Empty
        return self.items.pop(0)


def _armed_control(db, armed=True):
    db.add(CopierControl(id=1, armed=armed)); db.commit()


def _node(db, id=2, parent_id=None, enabled=True):
    # NOTE: default parent_id=None (brief had 1 — see module docstring: FK fix).
    db.add(CopierNode(id=id, name=f"n{id}", terminal_path=f"C:/mt/{id}/t.exe",
                      login=id, server="S", password="pw", parent_id=parent_id, enabled=enabled))
    db.commit()
    return db.get(CopierNode, id)


def _pos(volume=1.0):
    return PosState(symbol="EURUSD", type=0, volume=volume, sl=0.0, tp=0.0, price_open=1.1)


def _mt5_holding(snapshot_positions, login=1):
    """Mirrors test_copier_watcher.py's `_mt5_with`. `login` must match the
    watched node's `login` (== its id, per `_node()` above) or
    snapshot_from_mt5's identity guard makes every cycle read as
    disconnected — see module docstring."""
    mt5 = MagicMock()
    mt5.terminal_info.return_value = MagicMock(connected=True)
    mt5.positions_get.return_value = [
        MagicMock(ticket=t, symbol=p.symbol, type=p.type, volume=p.volume,
                  sl=p.sl, tp=p.tp, price_open=p.price_open)
        for t, p in snapshot_positions.items()]
    mt5.orders_get.return_value = []
    mt5.symbol_info.return_value = MagicMock(trade_contract_size=100000.0)
    # Real mt5.account_info() is either None or a namedtuple with a numeric
    # .equity; an unconfigured MagicMock auto-vivifies .equity as another
    # MagicMock, which json.dumps() rejects. Stub it explicitly.
    mt5.account_info.return_value = MagicMock(equity=10000.0, login=login)
    return mt5


# ─── Step 1: is_armed / execute_drain / flush_queue ──────────────────────────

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
    _node(db_session, id=2, parent_id=None); _node(db_session, id=3, parent_id=2)
    qC = FakeQueue()
    state = NodeState()
    mt5 = _mt5_holding({}, login=2)               # helper below, B holds nothing
    watch_step(mt5, db_session, db_session.get(CopierNode, 2), state, {3: qC}, now=0.0)
    watch_step(_mt5_holding({11: _pos()}, login=2), db_session, db_session.get(CopierNode, 2),
               state, {3: qC}, now=1.0)
    assert [e.kind for e in qC.items] == ["position_opened"]


# ─── Step 1b: fill-sync cap ───────────────────────────────────────────────────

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


# ─── Ported watch-half cases (poll_cycle -> watch_step) ──────────────────────
# Convention: node id=1 (parent_id=None) stands in for the old master;
# node id=2 (/3) with parent_id=1 stand in for the old slave(s). Queues are
# keyed by child id.

def test_first_cycle_reconciles_and_emits_nothing(db_session):
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=0.0)
    assert q.items == []                        # no retro-copy
    assert state.prev is not None
    missed = db_session.query(CopierPositionMap).filter_by(state="missed").all()
    assert [(m.parent_ticket, m.node_id) for m in missed] == [(10, 2)]


def test_second_cycle_emits_open_to_all_queues(db_session):
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    _node(db_session, id=3, parent_id=1, enabled=True)
    q1, q2 = FakeQueue(), FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q1, 3: q2}, now=0.0)
    watch_step(_mt5_holding({11: _pos()}), db_session, root, state, {2: q1, 3: q2}, now=1.0)
    assert [e.kind for e in q1.items] == ["position_opened"]
    assert [e.kind for e in q2.items] == ["position_opened"]
    assert q1.items[0].data["master_contract"] == 100000.0  # enrichment


def test_disconnect_skips_cycle_and_keeps_prev(db_session):
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=0.0)
    prev = state.prev
    dead = MagicMock()
    dead.terminal_info.return_value = MagicMock(connected=False)
    watch_step(dead, db_session, root, state, {2: q}, now=1.0)
    assert q.items == [] and state.prev is prev  # nothing emitted, state kept


def test_modify_is_debounced(db_session):
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=0.0)
    base = {10: _pos()}
    watch_step(_mt5_holding(base), db_session, root, state, {2: q}, now=1.0)   # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    watch_step(_mt5_holding(moved), db_session, root, state, {2: q}, now=2.0)  # modify -> held
    assert [e.kind for e in q.items] == ["position_opened"]
    watch_step(_mt5_holding(moved), db_session, root, state, {2: q}, now=3.0)  # window over -> released
    assert [e.kind for e in q.items] == ["position_opened", "position_modified"]


def test_close_drops_held_modify_same_cycle(db_session):
    """Close arrives after the debounce window: the held SL modify must be
    dropped, not released after position_closed (causally backwards — every
    queue and copier_log would see a modify for a closed ticket)."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=0.0)         # reconcile
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=1.0)  # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    watch_step(_mt5_holding(moved), db_session, root, state, {2: q}, now=2.0)      # modify -> held
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=3.0)         # closed, window elapsed
    assert [e.kind for e in q.items] == ["position_opened", "position_closed"]


def test_close_drops_held_modify_before_window(db_session):
    """Close arrives INSIDE the debounce window: the held modify must be
    dropped immediately and never leak on any later cycle."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=0.0)         # reconcile
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=1.0)  # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    watch_step(_mt5_holding(moved), db_session, root, state, {2: q}, now=2.0)      # modify -> held
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=2.1)         # closed, window NOT elapsed
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=3.0)         # window elapsed -> must NOT leak
    assert [e.kind for e in q.items] == ["position_opened", "position_closed"]


def test_rearm_clears_held_modify(db_session):
    """Port of the old 'disable clears held modify' case. The enabled/
    disabled gate itself moved OUT of the watch-half: watch_step no longer
    reads node.enabled (that's is_armed(), tested above) or resets state —
    run_node's loop now does `state.prev = None; state.debouncer.clear()`
    inline when armed flips off (see node.py). This test drives that same
    transition directly to prove the invariant it exists for still holds at
    the watch_step/Debouncer layer: a pre-disable modify must never leak
    past the re-arm boundary (no-retro rule)."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=0.0)         # reconcile
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=1.0)  # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    watch_step(_mt5_holding(moved), db_session, root, state, {2: q}, now=2.0)      # modify -> held
    state.prev = None; state.debouncer.clear()    # simulates run_node's disarm branch
    watch_step(_mt5_holding(moved), db_session, root, state, {2: q}, now=3.0)      # re-arm -> reconcile
    watch_step(_mt5_holding(moved), db_session, root, state, {2: q}, now=4.0)      # normal, window long over
    assert [e.kind for e in q.items] == ["position_opened"]  # held modify never surfaces


def test_enrichment_none_when_symbol_info_missing(db_session):
    """symbol_info() missing/blipped must NOT fall back to the FX-standard
    100000 contract size (mis-sizes XAUUSD/indices/crypto ~1000x) — the
    executor treats master_contract=None as skip + copy_failed."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=0.0)   # reconcile
    mt5 = _mt5_holding({11: _pos()})
    mt5.symbol_info.return_value = None
    watch_step(mt5, db_session, root, state, {2: q}, now=1.0)                # open, no contract info
    assert [e.kind for e in q.items] == ["position_opened"]
    assert q.items[0].data["master_contract"] is None


def test_long_outage_rearms_no_open_replay(db_session):
    """A disconnect longer than DISCONNECT_REARM_S must re-arm (no prev) so
    every open the admin made during the outage goes through reconciliation
    (missed) instead of being replayed as a live, stale-price market order."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=0.0)             # cycle1: empty prev
    dead = MagicMock()
    dead.terminal_info.return_value = MagicMock(connected=False)
    watch_step(dead, db_session, root, state, {2: q}, now=10.0)                        # cycle2: disconnect begins
    assert state.disconnect_since == 10.0
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=200.0)  # cycle3: long outage over
    assert q.items == []                           # no replayed open
    missed = db_session.query(CopierPositionMap).filter_by(state="missed").all()
    assert [(m.parent_ticket, m.node_id) for m in missed] == [(10, 2)]


def test_short_blip_still_emits_close(db_session):
    """A short disconnect (< DISCONNECT_REARM_S) must NOT re-arm — the
    existing replay-closes behavior for a blip is preserved."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=0.0)  # cycle1: position established
    dead = MagicMock()
    dead.terminal_info.return_value = MagicMock(connected=False)
    watch_step(dead, db_session, root, state, {2: q}, now=1.0)                        # cycle2: brief disconnect
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=2.0)            # cycle3: reconnect, gone -> close
    assert [e.kind for e in q.items] == ["position_closed"]


def _order(ticket, type):
    return MagicMock(ticket=ticket, symbol="EURUSD", type=type, volume_current=0.5,
                     price_open=1.09, sl=0.0, tp=0.0, price_stoplimit=0.0)


def test_snapshot_excludes_transient_market_orders():
    """orders_get() also returns in-flight MARKET orders (type 0/1) for the
    instant they await execution. Ingesting one as a pending makes the differ
    emit pending_placed + pending_deleted noise (or worse, a spurious fill
    correlation). Only real pending types 2..7 belong in Snapshot.pendings."""
    mt5 = _mt5_holding({})
    mt5.orders_get.return_value = [_order(50, type=0),   # transient market buy
                                   _order(51, type=2)]   # buy limit — real pending
    snap = snapshot_from_mt5(mt5, expected_login=1)
    assert list(snap.pendings) == [51]
    assert snap.pendings[51].type == 2


def test_snapshot_none_on_login_mismatch():
    """Half of the disconnect guard: connected-but-wrong-account (a human
    re-logged the pinned terminal) must read as 'no snapshot', never as this
    node's state."""
    mt5 = _mt5_holding({10: _pos()})
    mt5.account_info.return_value = MagicMock(equity=10000.0, login=999)
    assert snapshot_from_mt5(mt5, expected_login=1) is None


def test_snapshot_none_when_account_info_unreadable():
    mt5 = _mt5_holding({10: _pos()})
    mt5.account_info.return_value = None
    assert snapshot_from_mt5(mt5, expected_login=1) is None


def test_snapshot_ok_when_login_matches():
    mt5 = _mt5_holding({10: _pos()})
    snap = snapshot_from_mt5(mt5, expected_login=1)
    assert snap is not None and list(snap.positions) == [10]


def test_wrong_account_login_treated_as_disconnect(db_session):
    """Terminal connected but logged into a DIFFERENT account: its (empty)
    positions must never diff against this node's prev — that reads as
    'everything closed' and flattens every child. Skip the cycle like a
    disconnect: nothing emitted, prev kept.

    (The old watcher.py test also asserted a CopierStatus 'error' beat here;
    watch_step no longer calls beat() at all — that responsibility moved
    entirely to run_node's HOUSE_S housekeeping block, which derives
    wedged/error from state.disconnect_since. Covered at the run_node
    integration level, not here.)"""
    root = _node(db_session, id=1, parent_id=None)          # login=1
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=0.0)
    prev = state.prev
    hijacked = _mt5_holding({})                              # other account: zero positions
    hijacked.account_info.return_value = MagicMock(equity=10000.0, login=999)
    watch_step(hijacked, db_session, root, state, {2: q}, now=1.0)
    assert q.items == []                                     # no position_closed flatten
    assert state.prev is prev


class ExplodingQueue:
    """put() raises on the first call only (a torn multiprocessing pipe, an
    executor dying mid-put), then behaves."""
    def __init__(self):
        self.items = []
        self.calls = 0
    def put(self, item):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("pipe torn")
        self.items.append(item)


def test_put_failure_does_not_drop_later_events(db_session):
    """state.prev = snap commits BEFORE the fan-out loop; a raise mid-loop
    means the undelivered tail is gone forever (next diff runs against the
    new prev). One bad queue/event must not cost the other children the
    remaining events — above all position_closed."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    _node(db_session, id=3, parent_id=1, enabled=True)
    bad, good = ExplodingQueue(), FakeQueue()
    child_queues = {2: bad, 3: good}                        # bad iterates first
    state = NodeState()
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, child_queues, now=0.0)  # reconcile
    # one cycle producing TWO events: position_opened(11) then position_closed(10)
    watch_step(_mt5_holding({11: _pos()}), db_session, root, state, child_queues, now=1.0)
    # event 1 (opened): bad.put raises -> that event is sacrificed for ALL queues,
    # but the loop must continue: event 2 (closed) reaches every queue.
    assert [e.kind for e in good.items] == ["position_closed"]
    assert [e.kind for e in bad.items] == ["position_closed"]


def test_pending_placed_carries_master_quote(db_session):
    """The watcher attaches its own bid/ask to pending events so a child's
    executor can normalize prices into its broker's quote basis."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}, login=1), db_session, root, state, {2: q}, now=0.0)  # reconcile
    mt5 = _mt5_holding({}, login=1)
    mt5.orders_get.return_value = [_order(60, type=2)]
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
    mt5.orders_get.return_value = [_order(61, type=2)]
    mt5.symbol_info_tick.return_value = None
    watch_step(mt5, db_session, root, state, {2: q}, now=1.0)
    assert [e.kind for e in q.items] == ["pending_placed"]
    assert "master_bid" not in q.items[0].data
    assert "master_ask" not in q.items[0].data


# ─── _live_state (heartbeat positions) + periodic missed scan ────────────────

from backend.copier.node import _live_state


def test_live_state_reports_positions_and_filters_market_orders():
    mt5 = MagicMock()
    mt5.terminal_info.return_value = MagicMock(connected=True)
    mt5.account_info.return_value = MagicMock(login=7)
    p = MagicMock(ticket=100, symbol="XAUUSD", type=1, volume=0.5,
                  price_open=2400.0, price_current=2390.0, sl=2410.0, tp=2350.0,
                  profit=25.0)
    o_pending = MagicMock(ticket=101, symbol="EURUSD", type=2, volume_current=1.0,
                          price_open=1.09, sl=0.0, tp=0.0)
    o_market = MagicMock(ticket=102, symbol="EURUSD", type=0, volume_current=1.0,
                         price_open=1.10, sl=0.0, tp=0.0)   # transient market order
    mt5.positions_get.return_value = [p]
    mt5.orders_get.return_value = [o_pending, o_market]
    live = _live_state(mt5, expected_login=7)
    assert live["positions"] == [{"ticket": 100, "symbol": "XAUUSD", "type": 1,
                                  "volume": 0.5, "price_open": 2400.0,
                                  "price_current": 2390.0, "sl": 2410.0,
                                  "tp": 2350.0, "profit": 25.0}]
    assert [x["ticket"] for x in live["pendings"]] == [101]   # market order filtered


def test_live_state_none_when_unreadable_or_wrong_login():
    """None = unknown, never an empty list — an unreadable terminal must not
    render as 'flat' in the admin positions view."""
    mt5 = MagicMock()
    mt5.terminal_info.return_value = MagicMock(connected=False)
    assert _live_state(mt5, 7) is None
    mt5.terminal_info.return_value = MagicMock(connected=True)
    mt5.account_info.return_value = MagicMock(login=999)      # re-logged terminal
    assert _live_state(mt5, 7) is None
    mt5.account_info.return_value = MagicMock(login=7)
    mt5.positions_get.return_value = None                     # IPC hiccup
    mt5.orders_get.return_value = []
    assert _live_state(mt5, 7) is None


def test_watch_step_periodic_scan_age_gates_missed(db_session):
    """A master position whose open never landed on the child (copy failed)
    surfaces as missed — but only once first-seen >= MISSED_MIN_AGE_S, so an
    in-flight open can't produce a transient missed row."""
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=0.0)   # reconcile
    mt5 = _mt5_holding({11: _pos()})
    watch_step(mt5, db_session, root, state, {2: q}, now=1.0)   # open emitted, copy never lands
    watch_step(mt5, db_session, root, state, {2: q}, now=31.0)  # scan: ticket first seen NOW
    assert db_session.query(CopierPositionMap).filter_by(state="missed").count() == 0
    watch_step(mt5, db_session, root, state, {2: q}, now=62.0)  # 31s old — still young
    assert db_session.query(CopierPositionMap).filter_by(state="missed").count() == 0
    watch_step(mt5, db_session, root, state, {2: q}, now=95.0)  # 64s old — missed
    missed = db_session.query(CopierPositionMap).filter_by(state="missed").one()
    assert (missed.parent_ticket, missed.node_id) == (11, 2)


def test_watch_step_scan_cleans_missed_and_prunes_first_seen(db_session):
    root = _node(db_session, id=1, parent_id=None)
    _node(db_session, id=2, parent_id=1, enabled=True)
    q = FakeQueue()
    state = NodeState()
    # Startup reconcile: ticket 10 never copied -> missed, first-seen seeded.
    watch_step(_mt5_holding({10: _pos()}), db_session, root, state, {2: q}, now=0.0)
    assert db_session.query(CopierPositionMap).filter_by(state="missed").count() == 1
    assert 10 in state.missed_first_seen
    # Master closes it -> next scan flips the row to closed and prunes tracking.
    watch_step(_mt5_holding({}), db_session, root, state, {2: q}, now=31.0)
    assert db_session.query(CopierPositionMap).filter_by(state="missed").count() == 0
    assert db_session.query(CopierPositionMap).filter_by(state="closed").count() == 1
    assert state.missed_first_seen == {}


# ─── manual order management support ─────────────────────────────────────────

from unittest.mock import patch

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


# ─── terminal-session self-heal on EVERY node (prod 2026-10-04) ──────────────
# An MT5 LiveUpdate restarted the slave terminal under a running leaf node.
# The node kept talking to the dead process (terminal_info() None, every copy
# "no symbol info") and its fresh 'error' heartbeat never tripped the
# supervisor watchdog. Only a node with children ever re-ran ensure_ready, so
# the leaf stayed dark until a human restarted the daemon.

import json
import sys
from types import SimpleNamespace

import backend.copier.node as node_mod
from backend.models import CopierStatus


class _Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def monotonic(self):
        return self.t


class _StopAfter:
    """run_node's stop_event: each wait() advances the fake clock by `step`
    (then runs `on_wait`); the loop ends after `limit` cycles."""
    def __init__(self, clock, step, limit, on_wait):
        self.clock, self.step, self.limit, self.on_wait = clock, step, limit, on_wait
        self.n = 0

    def is_set(self):
        return self.n >= self.limit

    def wait(self, _timeout):
        self.n += 1
        self.clock.t += self.step
        self.on_wait(self.clock.t)


def _session_mt5(login):
    """MT5 stand-in whose IPC session can be flipped between alive and lost."""
    mt5 = MagicMock()

    def set_alive(alive):
        if alive:
            mt5.terminal_info.return_value = MagicMock(connected=True)
            mt5.account_info.return_value = MagicMock(login=login, margin_mode=2, equity=1000.0)
            mt5.positions_get.return_value = []
            mt5.orders_get.return_value = []
        else:   # the terminal process this session belonged to is gone
            mt5.terminal_info.return_value = None
            mt5.account_info.return_value = None
            mt5.positions_get.return_value = None
            mt5.orders_get.return_value = None

    mt5.set_alive = set_alive
    set_alive(True)
    return mt5


def _run_leaf(db, monkeypatch, mt5, *, on_ensure_ready, on_wait, cycles):
    """Run the real run_node loop for leaf node 2 (child of root 1) on a fake
    clock (5 s per cycle); returns the fake-clock time of every ensure_ready."""
    from backend.tests.conftest import TestSession
    _node(db, id=1)
    leaf = _node(db, id=2, parent_id=1)
    _armed_control(db)
    clock = _Clock()
    calls = []

    def fake_ensure_ready(*_a, **_k):
        calls.append(clock.t)
        on_ensure_ready(len(calls))
        return True

    monkeypatch.setitem(sys.modules, "MetaTrader5", mt5)   # run_node imports it lazily
    monkeypatch.setattr(node_mod, "SessionLocal", TestSession)
    monkeypatch.setattr(node_mod, "time", SimpleNamespace(monotonic=clock.monotonic))
    monkeypatch.setattr(node_mod, "ensure_ready", fake_ensure_ready)
    monkeypatch.setattr(node_mod, "reconcile_node_positions", lambda *a, **k: None)
    node_mod.run_node(leaf.id, FakeQueue(), {}, _StopAfter(clock, 5.0, cycles, on_wait))
    return calls


def _leaf_status(db):
    db.expire_all()
    return db.query(CopierStatus).filter_by(component="node_2").one()


def test_leaf_reattaches_after_its_terminal_restarts(db_session, monkeypatch):
    mt5 = _session_mt5(login=2)
    lost_at = []

    def on_wait(t):
        if not lost_at:                    # the terminal restarts under the node
            lost_at.append(t)
            mt5.set_alive(False)

    def on_ensure_ready(n):
        if n == 2:                         # the self-heal attaches to the new process
            mt5.set_alive(True)

    calls = _run_leaf(db_session, monkeypatch, mt5, on_ensure_ready=on_ensure_ready,
                      on_wait=on_wait, cycles=30)
    assert len(calls) == 2                 # startup + exactly one self-heal
    assert calls[1] - lost_at[0] >= node_mod.WEDGE_RECOVER_S
    st = _leaf_status(db_session)
    assert st.state == "ok"
    assert json.loads(st.detail)["positions"] == []    # readable again (and flat)


def test_leaf_offline_from_its_broker_is_left_to_reconnect(db_session, monkeypatch):
    """terminal_info() still answers, only connected=False: the session is
    fine and the terminal reconnects to its broker by itself (FTMO's daily
    rollover takes ~70 s). ensure_ready kills an attached-but-disconnected
    terminal, so a leaf must not run it on that signal."""
    mt5 = _session_mt5(login=2)

    def on_wait(_t):
        mt5.terminal_info.return_value = MagicMock(connected=False)

    calls = _run_leaf(db_session, monkeypatch, mt5, on_ensure_ready=lambda n: None,
                      on_wait=on_wait, cycles=40)                 # 200 s offline
    assert len(calls) == 1                 # startup only: no kill/relaunch
    assert _leaf_status(db_session).state == "error"              # still surfaced


def test_recovery_due_once_per_window_for_either_mark():
    for mark in ("disconnect_since", "session_lost_since"):     # watcher / any node
        state = NodeState()
        setattr(state, mark, 100.0)
        w = node_mod.WEDGE_RECOVER_S
        assert node_mod.recovery_due(state, 100.0 + w - 1) is False
        assert node_mod.recovery_due(state, 100.0 + w) is True
        assert node_mod.recovery_due(state, 100.0 + w + 1) is False   # same window
        assert node_mod.recovery_due(state, 100.0 + 2 * w) is True    # next window


def test_recovery_due_earliest_mark_wins_and_readable_resets():
    state = NodeState()
    state.session_lost_since, state.disconnect_since = 100.0, 130.0
    assert node_mod.recovery_due(state, 160.0) is True        # 60 s since the EARLIER mark
    state.session_lost_since = state.disconnect_since = None  # readable again
    assert node_mod.recovery_due(state, 161.0) is False
    assert state.recovery_anchor is None
    state.session_lost_since = 200.0                          # a later outage: fresh window
    assert node_mod.recovery_due(state, 259.0) is False
    assert node_mod.recovery_due(state, 260.0) is True
