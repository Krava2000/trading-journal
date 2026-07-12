from unittest.mock import MagicMock

from backend.copier.events import PosState, Snapshot, snapshot_from_mt5
from backend.copier.watcher import WatcherState, poll_cycle, reconcile
from backend.models import CopierMaster, CopierPositionMap, CopierSlave, CopierStatus


def _pos(volume=1.0):
    return PosState(symbol="EURUSD", type=0, volume=volume, sl=0.0, tp=0.0, price_open=1.1)


def _mt5_with(snapshot_positions):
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
    # MagicMock (getattr's default never kicks in), which json.dumps() in
    # poll_cycle's final beat() rejects. Stub it like test_copier_terminal.py
    # already does for account_info(). login=1 matches _enabled_master —
    # snapshot_from_mt5's identity guard skips the cycle on any mismatch.
    mt5.account_info.return_value = MagicMock(equity=10000.0, login=1)
    return mt5


def _enabled_master(db):
    db.add(CopierMaster(terminal_path="C:/x/terminal64.exe", login=1,
                        server="S", investor_password="pw", enabled=True))
    db.commit()


# copier_position_map.slave_id is a real FK -> copier_slaves.id, and this
# repo's conftest forces SQLite PRAGMA foreign_keys=ON for prod parity (see
# test_copier_models.py::test_copier_position_map_unique). reconcile() also
# derives its enabled-slave set from the DB, not from thin air, so any test
# that expects a 'missed'/'orphan' row for slave_id=1 must first seed a real
# CopierSlave(id=1) row.
def _seed_slave(db, id=1, enabled=True):
    db.add(CopierSlave(id=id, name=f"slave-{id}", terminal_path="C:/x/terminal64.exe",
                       login=1, server="S", password="pw", enabled=enabled))
    db.commit()


class FakeQueue:
    def __init__(self):
        self.items = []
    def put(self, item):
        self.items.append(item)


def test_first_cycle_reconciles_and_emits_nothing(db_session):
    _enabled_master(db_session)
    _seed_slave(db_session, id=1, enabled=True)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=0.0)
    assert q.items == []                        # no retro-copy
    assert state.prev is not None
    missed = db_session.query(CopierPositionMap).filter_by(state="missed").all()
    assert [(m.master_ticket, m.slave_id) for m in missed] == [(10, 1)]


def test_second_cycle_emits_open_to_all_queues(db_session):
    _enabled_master(db_session)
    q1, q2 = FakeQueue(), FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({}), db_session, state, {1: q1, 2: q2}, now=0.0)
    poll_cycle(_mt5_with({11: _pos()}), db_session, state, {1: q1, 2: q2}, now=1.0)
    assert [e.kind for e in q1.items] == ["position_opened"]
    assert [e.kind for e in q2.items] == ["position_opened"]
    assert q1.items[0].data["master_contract"] == 100000.0  # enrichment


def test_disconnect_skips_cycle_and_keeps_prev(db_session):
    _enabled_master(db_session)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=0.0)
    prev = state.prev
    dead = MagicMock()
    dead.terminal_info.return_value = MagicMock(connected=False)
    poll_cycle(dead, db_session, state, {1: q}, now=1.0)
    assert q.items == [] and state.prev is prev  # nothing emitted, state kept


def test_modify_is_debounced(db_session):
    _enabled_master(db_session)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=0.0)
    base = {10: _pos()}
    poll_cycle(_mt5_with(base), db_session, state, {1: q}, now=1.0)   # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=2.0)  # modify -> held
    assert [e.kind for e in q.items] == ["position_opened"]
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=3.0)  # window over -> released
    assert [e.kind for e in q.items] == ["position_opened", "position_modified"]


def test_disabled_master_emits_nothing_and_rearms(db_session):
    db_session.add(CopierMaster(terminal_path="C:/x/terminal64.exe", login=1,
                                server="S", investor_password="pw", enabled=False))
    db_session.commit()
    q = FakeQueue()
    state = WatcherState()
    state.prev = Snapshot()
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=0.0)
    assert q.items == [] and state.prev is None


def test_close_drops_held_modify_same_cycle(db_session):
    """Close arrives after the debounce window: the held SL modify must be
    dropped, not released after position_closed (causally backwards — every
    queue and copier_log would see a modify for a closed ticket)."""
    _enabled_master(db_session)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=0.0)         # reconcile
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=1.0)  # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=2.0)      # modify -> held
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=3.0)         # closed, window elapsed
    assert [e.kind for e in q.items] == ["position_opened", "position_closed"]


def test_close_drops_held_modify_before_window(db_session):
    """Close arrives INSIDE the debounce window: the held modify must be
    dropped immediately and never leak on any later cycle."""
    _enabled_master(db_session)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=0.0)         # reconcile
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=1.0)  # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=2.0)      # modify -> held
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=2.1)         # closed, window NOT elapsed
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=3.0)         # window elapsed -> must NOT leak
    assert [e.kind for e in q.items] == ["position_opened", "position_closed"]


def test_disable_clears_held_modify(db_session):
    """Kill switch flips while a modify sits in the debouncer: the re-arm
    (prev=None) must also clear the debouncer, or the pre-disable modify is
    released by due() on the first normal cycle after re-enable — a retro
    event across the re-arm boundary (no-retro rule, spec §4.4)."""
    _enabled_master(db_session)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=0.0)         # reconcile
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=1.0)  # open
    moved = {10: PosState("EURUSD", 0, 1.0, 1.05, 0.0, 1.1)}
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=2.0)      # modify -> held
    master = db_session.query(CopierMaster).first()
    master.enabled = False
    db_session.commit()
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=3.0)      # disabled -> re-arm
    master.enabled = True
    db_session.commit()
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=4.0)      # reconcile again
    poll_cycle(_mt5_with(moved), db_session, state, {1: q}, now=5.0)      # normal, window long over
    assert [e.kind for e in q.items] == ["position_opened"]  # held modify never surfaces


def test_enrichment_none_when_symbol_info_missing(db_session):
    """symbol_info() missing/blipped must NOT fall back to the FX-standard
    100000 contract size (mis-sizes XAUUSD/indices/crypto ~1000x) — the
    executor treats master_contract=None as skip + copy_failed."""
    _enabled_master(db_session)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=0.0)   # reconcile
    mt5 = _mt5_with({11: _pos()})
    mt5.symbol_info.return_value = None
    poll_cycle(mt5, db_session, state, {1: q}, now=1.0)             # open, no contract info
    assert [e.kind for e in q.items] == ["position_opened"]
    assert q.items[0].data["master_contract"] is None


def test_long_outage_rearms_no_open_replay(db_session):
    """A disconnect longer than DISCONNECT_REARM_S must re-arm (no prev) so
    every open the admin made during the outage goes through reconciliation
    (missed) instead of being replayed as a live, stale-price market order."""
    _enabled_master(db_session)
    _seed_slave(db_session, id=1, enabled=True)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=0.0)             # cycle1: empty prev
    dead = MagicMock()
    dead.terminal_info.return_value = MagicMock(connected=False)
    poll_cycle(dead, db_session, state, {1: q}, now=10.0)                     # cycle2: disconnect begins
    assert state.disconnect_since == 10.0
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=200.0)  # cycle3: long outage over
    assert q.items == []                           # no replayed open
    missed = db_session.query(CopierPositionMap).filter_by(state="missed").all()
    assert [(m.master_ticket, m.slave_id) for m in missed] == [(10, 1)]


def test_short_blip_still_emits_close(db_session):
    """A short disconnect (< DISCONNECT_REARM_S) must NOT re-arm — the
    existing replay-closes behavior for a blip is preserved."""
    _enabled_master(db_session)
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=0.0)   # cycle1: position established
    dead = MagicMock()
    dead.terminal_info.return_value = MagicMock(connected=False)
    poll_cycle(dead, db_session, state, {1: q}, now=1.0)                      # cycle2: brief disconnect
    poll_cycle(_mt5_with({}), db_session, state, {1: q}, now=2.0)             # cycle3: reconnect, gone -> close
    assert [e.kind for e in q.items] == ["position_closed"]


def _order(ticket, type):
    return MagicMock(ticket=ticket, symbol="EURUSD", type=type, volume_current=0.5,
                     price_open=1.09, sl=0.0, tp=0.0, price_stoplimit=0.0)


def test_snapshot_excludes_transient_market_orders():
    """orders_get() also returns in-flight MARKET orders (type 0/1) for the
    instant they await execution. Ingesting one as a pending makes the differ
    emit pending_placed + pending_deleted noise (or worse, a spurious fill
    correlation). Only real pending types 2..7 belong in Snapshot.pendings."""
    mt5 = _mt5_with({})
    mt5.orders_get.return_value = [_order(50, type=0),   # transient market buy
                                   _order(51, type=2)]   # buy limit — real pending
    snap = snapshot_from_mt5(mt5, expected_login=1)
    assert list(snap.pendings) == [51]
    assert snap.pendings[51].type == 2


def test_snapshot_none_on_login_mismatch():
    """Half of spec 4.3's disconnect guard: connected-but-wrong-account (a
    human re-logged the pinned terminal) must read as 'no snapshot', never as
    the master's state."""
    mt5 = _mt5_with({10: _pos()})
    mt5.account_info.return_value = MagicMock(equity=10000.0, login=999)
    assert snapshot_from_mt5(mt5, expected_login=1) is None


def test_snapshot_none_when_account_info_unreadable():
    mt5 = _mt5_with({10: _pos()})
    mt5.account_info.return_value = None
    assert snapshot_from_mt5(mt5, expected_login=1) is None


def test_snapshot_ok_when_login_matches():
    mt5 = _mt5_with({10: _pos()})
    snap = snapshot_from_mt5(mt5, expected_login=1)
    assert snap is not None and list(snap.positions) == [10]


def test_wrong_account_login_treated_as_disconnect(db_session):
    """Terminal connected but logged into a DIFFERENT account: its (empty)
    positions must never diff against the master's prev — that reads as
    'everything closed' and flattens every slave. Skip the cycle like a
    disconnect: nothing emitted, prev kept, error beat."""
    _enabled_master(db_session)                      # login=1
    q = FakeQueue()
    state = WatcherState()
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, {1: q}, now=0.0)
    prev = state.prev
    hijacked = _mt5_with({})                         # other account: zero positions
    hijacked.account_info.return_value = MagicMock(equity=10000.0, login=999)
    poll_cycle(hijacked, db_session, state, {1: q}, now=1.0)
    assert q.items == []                             # no position_closed flatten
    assert state.prev is prev
    row = db_session.query(CopierStatus).filter_by(component="watcher").one()
    assert row.state == "error"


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
    new prev). One bad queue/event must not cost the other slaves the
    remaining events — above all position_closed."""
    _enabled_master(db_session)
    bad, good = ExplodingQueue(), FakeQueue()
    queues = {1: bad, 2: good}                        # bad iterates first
    state = WatcherState()
    poll_cycle(_mt5_with({10: _pos()}), db_session, state, queues, now=0.0)  # reconcile
    # one cycle producing TWO events: position_opened(11) then position_closed(10)
    poll_cycle(_mt5_with({11: _pos()}), db_session, state, queues, now=1.0)
    # event 1 (opened): bad.put raises -> that event is sacrificed for ALL queues,
    # but the loop must continue: event 2 (closed) reaches every queue.
    assert [e.kind for e in good.items] == ["position_closed"]
    assert [e.kind for e in bad.items] == ["position_closed"]


def test_should_attempt_recovery_boundaries():
    """Pure decision for the wedged-master self-heal: a responsive-but-wedged
    terminal makes snapshot_from_mt5 return None every cycle; the watcher
    beats 'error' with a FRESH timestamp forever, so the supervisor staleness
    watchdog never fires. After WEDGE_RECOVER_S of unreadability run_watcher
    re-runs ensure_ready itself (rate-limited to once per window by resetting
    its recovery anchor to `now` after each attempt)."""
    from backend.copier.watcher import WEDGE_RECOVER_S, should_attempt_recovery
    assert should_attempt_recovery(None, 100.0, 60.0) is False    # connected
    assert should_attempt_recovery(50.0, 100.0, 60.0) is False    # only 50s down
    assert should_attempt_recovery(40.0, 100.0, 60.0) is True     # exactly 60s
    assert should_attempt_recovery(0.0, 1000.0, 60.0) is True     # deep wedge
    assert WEDGE_RECOVER_S == 60.0


def test_reconcile_marks_orphans(db_session):
    _seed_slave(db_session, id=1, enabled=True)
    db_session.add(CopierPositionMap(master_ticket=99, slave_id=1, slave_ticket=201,
                                     kind="position", state="open", symbol="EURUSD"))
    db_session.commit()
    reconcile(db_session, Snapshot(), enabled_slave_ids=[1])   # master side empty
    row = db_session.query(CopierPositionMap).one()
    assert row.state == "orphan"
