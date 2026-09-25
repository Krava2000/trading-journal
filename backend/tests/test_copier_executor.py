import json
from unittest.mock import MagicMock, patch

import pytest

from backend.copier.events import Event
from backend.copier.executor import handle_event, send_with_retry
from backend.models import CopierLog, CopierNode, CopierPositionMap


DONE, REQUOTE, INVALID_FILL = 10009, 10004, 10030


def _mt5():
    m = MagicMock()
    # Constants the code reads off the injected module:
    m.TRADE_RETCODE_DONE = DONE
    m.TRADE_ACTION_DEAL, m.TRADE_ACTION_PENDING = 1, 5
    m.TRADE_ACTION_SLTP, m.TRADE_ACTION_MODIFY, m.TRADE_ACTION_REMOVE = 6, 7, 8
    m.ORDER_TYPE_BUY, m.ORDER_TYPE_SELL = 0, 1
    m.ORDER_TIME_GTC = 0
    m.ORDER_FILLING_IOC, m.ORDER_FILLING_FOK = 1, 2
    m.symbol_info.return_value = MagicMock(
        trade_contract_size=100000.0, volume_min=0.01, volume_max=100.0,
        volume_step=0.01, digits=5, point=0.00001, trade_mode=4)
    m.symbol_info_tick.return_value = MagicMock(ask=1.10005, bid=1.10000)
    m.order_send.return_value = MagicMock(retcode=DONE, order=555, comment="ok")
    return m


@pytest.fixture
def node(db_session):
    n = CopierNode(name="s1", terminal_path="C:/x/terminal64.exe", login=2,
                   server="S", password="pw", risk_pct=50, deviation_points=20,
                   enabled=True)
    db_session.add(n)
    db_session.commit()
    return n


def _open_event(ticket=10, volume=1.0):
    return Event("position_opened", ticket, "EURUSD",
                 {"type": 0, "volume": volume, "sl": 1.09, "tp": 1.12,
                  "price_open": 1.1, "master_contract": 100000.0})


def test_send_with_retry_requote_then_done():
    mt5 = _mt5()
    mt5.order_send.side_effect = [MagicMock(retcode=REQUOTE),
                                  MagicMock(retcode=DONE, order=1)]
    res = send_with_retry(mt5, {"type_filling": mt5.ORDER_FILLING_IOC})
    assert res.retcode == DONE and mt5.order_send.call_count == 2


def test_send_with_retry_invalid_fill_switches_to_fok():
    mt5 = _mt5()
    mt5.order_send.side_effect = [MagicMock(retcode=INVALID_FILL),
                                  MagicMock(retcode=DONE, order=1)]
    send_with_retry(mt5, {"type_filling": mt5.ORDER_FILLING_IOC})
    assert mt5.order_send.call_args.args[0]["type_filling"] == mt5.ORDER_FILLING_FOK


def test_open_copies_with_risk_pct_and_magic(db_session, node):
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _open_event())
    req = mt5.order_send.call_args.args[0]
    assert req["volume"] == 0.5                      # risk_pct 50
    assert req["magic"] == 10 and req["comment"] == "cp:10"
    assert req["sl"] == 1.09 and req["tp"] == 1.12
    row = db_session.query(CopierPositionMap).one()
    assert (row.parent_ticket, row.node_ticket, row.kind, row.state) == (10, 555, "position", "open")
    log = db_session.query(CopierLog).filter_by(event="copy_open").one()
    assert log.node_id == node.id and log.retcode == DONE


def test_open_unmapped_symbol_skips(db_session, node):
    mt5 = _mt5()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = []                # resolution fails
    handle_event(mt5, db_session, node, _open_event())
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="symbol_unmapped").count() == 1
    assert db_session.query(CopierPositionMap).count() == 0


def test_modify_uses_mapped_ticket(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    handle_event(mt5, db_session, node,
                 Event("position_modified", 10, "EURUSD", {"sl": 1.095, "tp": 1.13}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_SLTP
    assert req["position"] == 555 and req["sl"] == 1.095


def test_modify_no_symbol_info_skips_instead_of_guessing_digits(db_session, node):
    """A blipped symbol_info() must NOT fall back to digits=5 — that silently
    mis-rounds SL/TP on JPY/metals/indices. Skip the modify and surface it
    (mirrors _handle_open's no-info guard)."""
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = []            # symbol resolution finds nothing
    handle_event(mt5, db_session, node,
                 Event("position_modified", 10, "EURUSD", {"sl": 1.095, "tp": 1.13}))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.action == "modify"


def test_modify_without_mapping_is_ignored(db_session, node):
    mt5 = _mt5()
    handle_event(mt5, db_session, node,
                 Event("position_modified", 77, "EURUSD", {"sl": 1.0, "tp": 0.0}))
    mt5.order_send.assert_not_called()


def test_partial_close_fraction(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=0.5)]
    # Master went 1.0 -> 0.4: close 60% -> node closes 0.3 of 0.5.
    handle_event(mt5, db_session, node,
                 Event("position_partial_close", 10, "EURUSD",
                       {"prev_volume": 1.0, "volume": 0.4}))
    req = mt5.order_send.call_args.args[0]
    assert req["volume"] == 0.3 and req["position"] == 555
    assert req["type"] == mt5.ORDER_TYPE_SELL        # closing a buy


def test_close_marks_map_closed(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=0.5)]
    handle_event(mt5, db_session, node, Event("position_closed", 10, "EURUSD", {}))
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_close_already_closed_is_not_an_error(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = []              # node SL already fired
    handle_event(mt5, db_session, node, Event("position_closed", 10, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "closed"
    assert db_session.query(CopierLog).filter_by(event="already_closed").count() == 1


def test_open_failure_logs_error(db_session, node):
    mt5 = _mt5()
    mt5.order_send.return_value = MagicMock(retcode=10019, comment="no money")  # NO_MONEY
    handle_event(mt5, db_session, node, _open_event())
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.retcode == 10019 and err.node_id == node.id
    assert db_session.query(CopierPositionMap).count() == 0


def test_close_positions_get_none_keeps_mapping_open(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None            # terminal/IPC error, NOT "gone"
    handle_event(mt5, db_session, node, Event("position_closed", 10, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "open"
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "positions_get returned None" in err.error


def test_partial_close_positions_get_none_keeps_mapping_open(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None            # terminal/IPC error, NOT "gone"
    handle_event(mt5, db_session, node,
                 Event("position_partial_close", 10, "EURUSD",
                       {"prev_volume": 1.0, "volume": 0.4}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "open"
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.action == "partial_close"
    assert "positions_get returned None" in err.error


def test_duplicate_open_skipped(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _open_event())
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="duplicate_open_skipped").count() == 1
    assert db_session.query(CopierPositionMap).count() == 1


def test_open_skipped_when_contract_unknown(db_session, node):
    """A blipped symbol_info() must never fall back to guessing 100000 —
    the watcher already sends master_contract=None; the executor must skip
    sizing entirely rather than mis-size an XAUUSD/index/crypto order."""
    mt5 = _mt5()
    ev = Event("position_opened", 10, "EURUSD",
              {"type": 0, "volume": 1.0, "sl": 1.09, "tp": 1.12,
               "price_open": 1.1, "master_contract": None})
    handle_event(mt5, db_session, node, ev)
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "master contract size unknown" in err.error
    assert db_session.query(CopierPositionMap).count() == 0


def test_open_partial_fill_is_success(db_session, node):
    """retcode 10010 (TRADE_RETCODE_DONE_PARTIAL) is a real fill, not a
    failure — leaving it unmapped would strand live untracked exposure."""
    mt5 = _mt5()
    mt5.order_send.return_value = MagicMock(retcode=10010, order=555,
                                             volume=0.3, comment="partial")
    handle_event(mt5, db_session, node, _open_event(volume=1.0))
    row = db_session.query(CopierPositionMap).one()
    assert (row.state, row.node_ticket, row.node_volume) == ("open", 555, 0.3)
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 0


def test_full_close_partial_fill_keeps_remainder_open(db_session, node):
    """A full close that only PARTIALLY fills (10010, filled < requested) must
    keep the row open with the residual volume tracked — marking it closed
    while live node exposure remains is strictly worse than the base behavior
    (which routed 10010 to _fail, leaving the row open for reconcile)."""
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=1.0)]
    mt5.order_send.return_value = MagicMock(retcode=10010, order=555,
                                             volume=0.6, comment="partial")
    handle_event(mt5, db_session, node, Event("position_closed", 10, "EURUSD", {}))
    row = db_session.query(CopierPositionMap).one()
    assert row.state == "open"
    assert row.node_volume == 0.4                    # 1.0 requested, 0.6 filled
    assert db_session.query(CopierLog).filter_by(
        event="partial_close_incomplete").count() == 1


def test_full_close_full_fill_closes(db_session, node):
    """Full close, full fill (default DONE, no result.volume attribute): the
    DONE path must decide 'closed' on the REQUESTED volume and NOT read
    result.volume (a naive fix would TypeError on the mock's auto-volume)."""
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=0.5)]
    handle_event(mt5, db_session, node, Event("position_closed", 10, "EURUSD", {}))
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_open_full_fill_records_requested_volume(db_session, node):
    """On a full DONE open the mapping must record the computed volume, not
    the mock's auto-vivified result.volume (MagicMock.__float__ -> 1.0)."""
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _open_event(volume=1.0))   # risk_pct 50
    assert db_session.query(CopierPositionMap).one().node_volume == 0.5


def test_open_untracked_when_mapping_write_fails(db_session, node):
    mt5 = _mt5()
    # First commit inside handle_event is the mapping write (the exact-name
    # symbol path performs no commit in resolve_symbol) -> it fails; the later
    # log_event commit "succeeds" (mock returns None).
    with patch.object(db_session, "commit",
                      side_effect=[Exception("db down"), None, None]):
        handle_event(mt5, db_session, node, _open_event())  # must not raise
    db_session.commit()  # persist the log row the mocked no-op commit swallowed
    assert mt5.order_send.call_count == 1
    assert db_session.query(CopierPositionMap).count() == 0
    err = db_session.query(CopierLog).filter_by(event="copy_open_untracked").one()
    assert "555" in err.error


# ── missed-row flip in _handle_open + copy_missed command ────────────────────
import queue as queue_mod

from backend.copier.executor import copy_missed, process_commands
from backend.models import CopierCommand, CopierControl


def _missed_row(db, node_id, ticket=10, symbol="EURUSD", volume=2.0):
    row = CopierPositionMap(node_id=node_id, parent_ticket=ticket, kind="position",
                            state="missed", symbol=symbol, parent_volume=volume)
    db.add(row); db.commit(); return row


def test_open_missed_row_copies_and_flips_in_place(db_session, node):
    _missed_row(db_session, node.id)
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _open_event(volume=1.0))
    assert mt5.order_send.call_count == 1                    # real order fired
    rows = db_session.query(CopierPositionMap).all()
    assert len(rows) == 1                                    # updated, not inserted
    row = rows[0]
    assert (row.state, row.node_ticket, row.node_volume, row.parent_volume) == \
        ("open", 555, 0.5, 1.0)


def test_open_missed_row_failure_stays_missed(db_session, node):
    _missed_row(db_session, node.id)
    mt5 = _mt5()
    mt5.order_send.return_value = MagicMock(retcode=10013, comment="rejected")
    handle_event(mt5, db_session, node, _open_event())
    assert db_session.query(CopierPositionMap).one().state == "missed"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_open_still_skipped_when_row_open(db_session, node):
    db_session.add(CopierPositionMap(node_id=node.id, parent_ticket=10,
                                     kind="position", state="open", node_ticket=9))
    db_session.commit()
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _open_event())
    assert mt5.order_send.call_count == 0
    assert db_session.query(CopierLog).filter_by(event="duplicate_open_skipped").count() == 1


def _pos_obj(ticket=10, symbol="EURUSD", type=0, volume=1.5, sl=1.09, tp=1.12,
             price_open=1.1):
    p = MagicMock()
    p.ticket, p.symbol, p.type, p.volume = ticket, symbol, type, volume
    p.sl, p.tp, p.price_open = sl, tp, price_open
    return p


def _mt5_master(positions, login=1):
    m = _mt5()
    m.terminal_info.return_value = MagicMock(connected=True)
    m.account_info.return_value = MagicMock(login=login)
    m.positions_get.return_value = positions
    m.orders_get.return_value = []
    return m


@pytest.fixture
def family(db_session):
    """Armed control + parent(login 1) with one enabled child(login 2)."""
    db_session.add(CopierControl(id=1, armed=True))
    parent = CopierNode(name="master", terminal_path="C:/m/terminal64.exe",
                        login=1, server="S", password="pw", enabled=True)
    db_session.add(parent); db_session.commit()
    child = CopierNode(name="slave", terminal_path="C:/s/terminal64.exe",
                       login=2, server="S", password="pw", enabled=True,
                       parent_id=parent.id)
    db_session.add(child); db_session.commit()
    return parent, child


def test_copy_missed_enqueues_fresh_event(db_session, family):
    parent, child = family
    _missed_row(db_session, child.id, ticket=10, volume=2.0)   # stale volume
    q = queue_mod.Queue()
    mt5 = _mt5_master([_pos_obj(ticket=10, volume=1.5)])
    res = copy_missed(mt5, db_session, parent, {child.id: q})
    assert res == {"enqueued": 1, "cleaned": 0, "skipped": 0}
    ev = q.get_nowait()
    assert ev.kind == "position_opened" and ev.ticket == 10
    assert ev.data["volume"] == 1.5                          # FRESH master data
    assert ev.data["master_contract"] == 100000.0
    # The row flips to open only when the CHILD applies the event.
    assert db_session.query(CopierPositionMap).one().state == "missed"
    assert db_session.query(CopierLog).filter_by(event="copy_missed_emit").count() == 1


def test_copy_missed_cleans_dead_tickets(db_session, family):
    parent, child = family
    _missed_row(db_session, child.id, ticket=99)             # gone from master
    mt5 = _mt5_master([])
    res = copy_missed(mt5, db_session, parent, {child.id: queue_mod.Queue()})
    assert res == {"enqueued": 0, "cleaned": 1, "skipped": 0}
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_copy_missed_requires_armed(db_session, family):
    parent, child = family
    ctrl = db_session.get(CopierControl, 1)
    ctrl.armed = False
    db_session.commit()
    res = copy_missed(_mt5_master([]), db_session, parent, {})
    assert "disarmed" in res["error"]


def test_copy_missed_requires_parent_enabled(db_session, family):
    parent, child = family
    parent.enabled = False
    db_session.commit()
    res = copy_missed(_mt5_master([]), db_session, parent, {})
    assert "disabled" in res["error"]


def test_copy_missed_login_guard(db_session, family):
    parent, child = family
    _missed_row(db_session, child.id)
    mt5 = _mt5_master([_pos_obj()], login=777)               # re-logged terminal
    res = copy_missed(mt5, db_session, parent, {child.id: queue_mod.Queue()})
    assert "not readable" in res["error"]


def test_copy_missed_skips_disabled_child_and_missing_queue(db_session, family):
    parent, child = family
    _missed_row(db_session, child.id, ticket=10)
    mt5 = _mt5_master([_pos_obj(ticket=10)])
    # No queue wired for the child (supervisor respawn window).
    assert copy_missed(mt5, db_session, parent, {}) == \
        {"enqueued": 0, "cleaned": 0, "skipped": 1}
    child.enabled = False
    db_session.commit()
    assert copy_missed(mt5, db_session, parent, {child.id: queue_mod.Queue()}) == \
        {"enqueued": 0, "cleaned": 0, "skipped": 1}
    assert db_session.query(CopierPositionMap).one().state == "missed"  # untouched


def test_copy_missed_child_id_filter(db_session, family):
    parent, child = family
    other = CopierNode(name="slave2", terminal_path="C:/s2/terminal64.exe",
                       login=3, server="S", password="pw", enabled=True,
                       parent_id=parent.id)
    db_session.add(other); db_session.commit()
    _missed_row(db_session, child.id, ticket=10)
    _missed_row(db_session, other.id, ticket=10)
    q1, q2 = queue_mod.Queue(), queue_mod.Queue()
    mt5 = _mt5_master([_pos_obj(ticket=10)])
    res = copy_missed(mt5, db_session, parent, {child.id: q1, other.id: q2},
                      child_id=other.id)
    assert res["enqueued"] == 1
    assert q1.empty() and not q2.empty()


def test_copy_missed_skips_pending_conflict(db_session, family):
    # The child still holds a live/orphan pending for the same master ticket —
    # a market copy on top could double the exposure when it fills. Skip.
    parent, child = family
    _missed_row(db_session, child.id, ticket=10)
    db_session.add(CopierPositionMap(node_id=child.id, parent_ticket=10,
                                     kind="pending", state="orphan", node_ticket=9))
    db_session.commit()
    q = queue_mod.Queue()
    mt5 = _mt5_master([_pos_obj(ticket=10)])
    res = copy_missed(mt5, db_session, parent, {child.id: q})
    assert res == {"enqueued": 0, "cleaned": 0, "skipped": 1}
    assert q.empty()
    assert db_session.query(CopierLog).filter_by(event="copy_missed_skipped").count() == 1


def test_process_commands_dispatches_copy_missed(db_session, family):
    parent, child = family
    _missed_row(db_session, child.id, ticket=10)
    db_session.add(CopierCommand(cmd="copy_missed",
                                 args=json.dumps({"node_id": parent.id})))
    db_session.commit()
    q = queue_mod.Queue()
    process_commands(_mt5_master([_pos_obj(ticket=10)]), db_session, parent,
                     {child.id: q})
    cmd = db_session.query(CopierCommand).one()
    assert cmd.status == "done"
    assert json.loads(cmd.result)["enqueued"] == 1
    assert not q.empty()


def test_open_skips_dismissed_copy(db_session, node):
    """A copy the admin removed by hand (dismissed) is never re-opened — a
    re-emitted open for the same master ticket must not fire an order."""
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id, node_ticket=555,
                                     kind="position", state="dismissed", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    handle_event(mt5, db_session, node, _open_event(ticket=10))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "dismissed"
