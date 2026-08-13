"""Pure diff engine: every transition master state can make."""
from backend.copier.events import PosState, PendState, Snapshot
from backend.copier.diff import diff_snapshots


def _pos(volume=1.0, sl=0.0, tp=0.0):
    return PosState(symbol="EURUSD", type=0, volume=volume, sl=sl, tp=tp, price_open=1.1)


def _pend(price=1.09, sl=0.0, tp=0.0, stoplimit=0.0, volume=0.5):
    return PendState(symbol="EURUSD", type=2, volume=volume, price=price, sl=sl, tp=tp, stoplimit=stoplimit)


EMPTY = Snapshot(positions={}, pendings={})


def _kinds(events):
    return [(e.kind, e.ticket) for e in events]


def test_position_opened():
    ev = diff_snapshots(EMPTY, Snapshot({10: _pos()}, {}))
    assert _kinds(ev) == [("position_opened", 10)]
    assert ev[0].symbol == "EURUSD"
    assert ev[0].data["volume"] == 1.0


def test_position_closed():
    ev = diff_snapshots(Snapshot({10: _pos()}, {}), EMPTY)
    assert _kinds(ev) == [("position_closed", 10)]


def test_position_modified_sl_tp():
    ev = diff_snapshots(Snapshot({10: _pos(sl=1.0)}, {}),
                        Snapshot({10: _pos(sl=1.05, tp=1.2)}, {}))
    assert _kinds(ev) == [("position_modified", 10)]
    assert ev[0].data == {"sl": 1.05, "tp": 1.2, "price_open": 1.1}


def test_position_partial_close():
    ev = diff_snapshots(Snapshot({10: _pos(volume=1.0)}, {}),
                        Snapshot({10: _pos(volume=0.4)}, {}))
    assert _kinds(ev) == [("position_partial_close", 10)]
    assert ev[0].data == {"prev_volume": 1.0, "volume": 0.4}


def test_partial_close_and_modify_same_tick_emits_both():
    ev = diff_snapshots(Snapshot({10: _pos(volume=1.0, sl=1.0)}, {}),
                        Snapshot({10: _pos(volume=0.4, sl=1.05)}, {}))
    kinds = sorted(k for k, _ in _kinds(ev))
    assert kinds == ["position_modified", "position_partial_close"]


def test_no_events_on_identical_snapshots():
    s = Snapshot({10: _pos()}, {20: _pend()})
    assert diff_snapshots(s, s) == []


def test_pending_placed_modified_deleted():
    assert _kinds(diff_snapshots(EMPTY, Snapshot({}, {20: _pend()}))) == [("pending_placed", 20)]
    ev = diff_snapshots(Snapshot({}, {20: _pend(price=1.09)}),
                        Snapshot({}, {20: _pend(price=1.08)}))
    assert _kinds(ev) == [("pending_modified", 20)]
    assert ev[0].data["price"] == 1.08
    assert ev[0].data["type"] == 2      # side rides along for the entry offset
    assert _kinds(diff_snapshots(Snapshot({}, {20: _pend()}), EMPTY)) == [("pending_deleted", 20)]


def test_pending_filled_correlation():
    """Pending disappears AND a position with the same ticket appears -> filled, not delete+open."""
    prev = Snapshot({}, {30: _pend()})
    curr = Snapshot({30: _pos(volume=0.5)}, {})
    ev = diff_snapshots(prev, curr)
    assert _kinds(ev) == [("pending_filled", 30)]
    assert ev[0].data["volume"] == 0.5


def test_partial_fill_of_pending_emits_nothing():
    """A partially-filled pending sits in BOTH curr.positions and curr.pendings
    (MT5 keeps the order alive at reduced volume). Emitting position_opened here
    double-copies: the slave opens now AND again on the eventual pending_filled
    (~1.4x exposure + uq_copier_posmap collision on re-key). The copy must
    happen exactly once — on the final fill."""
    prev = Snapshot({}, {10: _pend(volume=1.0)})
    curr = Snapshot({10: _pos(volume=0.4)}, {10: _pend(volume=0.6)})
    assert diff_snapshots(prev, curr) == []          # no open, no spurious event


def test_partial_fill_then_full_fill_emits_single_pending_filled():
    """Continuation of the partial-fill transition: when the pending finally
    disappears and the position stands at full size, exactly one
    pending_filled fires (the single copy point)."""
    partial = Snapshot({10: _pos(volume=0.4)}, {10: _pend(volume=0.6)})
    final = Snapshot({10: _pos(volume=1.0)}, {})
    ev = diff_snapshots(partial, final)
    assert _kinds(ev) == [("pending_filled", 10)]
    assert ev[0].data["volume"] == 1.0


def test_position_modified_carries_price_open():
    """SL/TP-modify events carry the master's price_open so the executor can
    translate stops as distances on normalize-flagged symbols."""
    a = PosState(symbol="NAS100", type=0, volume=1.0, sl=0.0, tp=0.0, price_open=30000.0)
    b = PosState(symbol="NAS100", type=0, volume=1.0, sl=29900.0, tp=0.0, price_open=30000.0)
    evs = diff_snapshots(Snapshot(positions={1: a}), Snapshot(positions={1: b}))
    assert _kinds(evs) == [("position_modified", 1)]
    assert evs[0].data == {"sl": 29900.0, "tp": 0.0, "price_open": 30000.0}
