from backend.copier.volume import compute_slave_volume
from backend.copier.debounce import Debouncer
from backend.copier.events import Event


def test_full_risk_same_contract():
    assert compute_slave_volume(1.0, 100, 100000, 100000, 0.01, 100.0, 0.01) == (1.0, False)


def test_half_risk():
    assert compute_slave_volume(1.0, 50, 100000, 100000, 0.01, 100.0, 0.01) == (0.5, False)


def test_contract_size_normalization():
    # Slave contract 10x smaller -> 10x more lots for the same risk.
    vol, clamped = compute_slave_volume(0.5, 100, 100, 10, 0.01, 500.0, 0.01)
    assert vol == 5.0 and clamped is False


def test_snap_down_to_step():
    vol, _ = compute_slave_volume(1.0, 33, 100000, 100000, 0.01, 100.0, 0.01)
    assert vol == 0.33


def test_clamp_to_min():
    vol, clamped = compute_slave_volume(0.02, 10, 100000, 100000, 0.01, 100.0, 0.01)
    assert (vol, clamped) == (0.01, True)


def test_clamp_to_max():
    vol, clamped = compute_slave_volume(90.0, 200, 100000, 100000, 0.01, 100.0, 0.01)
    assert (vol, clamped) == (100.0, True)


def test_invalid_inputs_give_zero():
    assert compute_slave_volume(0.0, 100, 100000, 100000, 0.01, 100.0, 0.01) == (0.0, False)
    assert compute_slave_volume(1.0, 100, 100000, 0, 0.01, 100.0, 0.01) == (0.0, False)
    assert compute_slave_volume(1.0, 0, 100000, 100000, 0.01, 100.0, 0.01) == (0.0, False)


def _mod(ticket, sl):
    return Event("position_modified", ticket, "EURUSD", {"sl": sl, "tp": 0.0})


def test_debouncer_holds_then_releases_latest():
    d = Debouncer(window_s=0.5)
    d.push(_mod(1, 1.01), now=10.0)
    d.push(_mod(1, 1.02), now=10.2)   # storm: replaces the first
    assert d.due(now=10.4) == []      # window not elapsed since last push
    out = d.due(now=10.75)
    assert len(out) == 1 and out[0].data["sl"] == 1.02


def test_debouncer_separates_kinds_and_tickets():
    d = Debouncer(window_s=0.5)
    d.push(_mod(1, 1.01), now=0.0)
    d.push(Event("pending_modified", 2, "EURUSD",
                 {"price": 1.0, "sl": 0.0, "tp": 0.0, "stoplimit": 0.0}), now=0.0)
    out = d.due(now=1.0)
    assert {e.kind for e in out} == {"position_modified", "pending_modified"}
    assert d.due(now=2.0) == []       # drained


def test_debouncer_drop_and_clear():
    d = Debouncer(window_s=0.5)
    d.push(_mod(1, 1.01), now=0.0)
    d.push(_mod(2, 1.02), now=0.0)
    d.drop(1)                          # terminal event for ticket 1
    out = d.due(now=1.0)
    assert [e.ticket for e in out] == [2]   # only ticket 2 survives
    d.push(_mod(3, 1.03), now=2.0)
    d.clear()                          # watcher re-arm (kill switch off)
    assert d.due(now=10.0) == []       # nothing leaks past the boundary
