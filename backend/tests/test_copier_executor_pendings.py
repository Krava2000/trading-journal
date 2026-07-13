import json
from unittest.mock import MagicMock, patch

import pytest

from backend.copier.events import Event
from backend.copier.executor import close_orphans, handle_event, process_commands
from backend.models import CopierCommand, CopierLog, CopierNode, CopierPositionMap

DONE = 10009


def _mt5():
    m = MagicMock()
    m.TRADE_RETCODE_DONE = DONE
    m.TRADE_ACTION_DEAL, m.TRADE_ACTION_PENDING = 1, 5
    m.TRADE_ACTION_SLTP, m.TRADE_ACTION_MODIFY, m.TRADE_ACTION_REMOVE = 6, 7, 8
    m.ORDER_TYPE_BUY, m.ORDER_TYPE_SELL = 0, 1
    m.ORDER_TIME_GTC = 0
    m.ORDER_FILLING_IOC, m.ORDER_FILLING_FOK = 1, 2
    m.symbol_info.return_value = MagicMock(
        trade_contract_size=100000.0, volume_min=0.01, volume_max=100.0,
        volume_step=0.01, digits=5, trade_mode=4)
    m.symbol_info_tick.return_value = MagicMock(ask=1.10005, bid=1.10000)
    m.order_send.return_value = MagicMock(retcode=DONE, order=777, comment="ok")
    return m


@pytest.fixture
def node(db_session):
    n = CopierNode(name="s1", terminal_path="C:/x/terminal64.exe", login=2,
                   server="S", password="pw", risk_pct=100, enabled=True)
    db_session.add(n)
    db_session.commit()
    return n


def _pend_map(db, node, parent_ticket=30, node_ticket=777):
    row = CopierPositionMap(parent_ticket=parent_ticket, node_id=node.id,
                            node_ticket=node_ticket, kind="pending",
                            state="open", symbol="EURUSD")
    db.add(row)
    db.commit()
    return row


def test_pending_placed(db_session, node):
    mt5 = _mt5()
    handle_event(mt5, db_session, node,
                 Event("pending_placed", 30, "EURUSD",
                       {"type": 2, "volume": 0.5, "price": 1.09, "sl": 1.08,
                        "tp": 1.12, "stoplimit": 0.0, "master_contract": 100000.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_PENDING
    assert req["type"] == 2 and req["price"] == 1.09 and req["volume"] == 0.5
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.node_ticket == 777


def test_pending_modified_and_deleted(db_session, node):
    _pend_map(db_session, node)
    mt5 = _mt5()
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "EURUSD",
                       {"price": 1.085, "sl": 1.08, "tp": 1.12, "stoplimit": 0.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_MODIFY and req["order"] == 777
    assert req["price"] == 1.085

    mt5.orders_get.return_value = [MagicMock(ticket=777)]
    mt5.positions_get.return_value = []          # nothing filled on the node
    handle_event(mt5, db_session, node, Event("pending_deleted", 30, "EURUSD", {}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_REMOVE and req["order"] == 777
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_pending_filled_naturally_rekeys(db_session, node):
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777)]  # node filled too
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "open"


def test_pending_filled_lagging_leaves_pending_resting(db_session, node, monkeypatch):
    """Master filled, node pending still live -> NOTHING is sent (forced entry
    removed by design); row stays kind='pending' state='open'; lagging logged."""
    _pend_map(db_session, node)
    monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = []               # node pending never fills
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


def test_close_orphans(db_session, node):
    db_session.add(CopierPositionMap(parent_ticket=90, node_id=node.id,
                                     node_ticket=901, kind="position",
                                     state="orphan", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=901, symbol="EURUSD",
                                                type=0, volume=0.5)]
    result = close_orphans(mt5, db_session, node)
    assert result == {"closed": 1, "failed": 0}
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_close_orphans_removes_pending(db_session, node):
    """Orphan pendings must not dead-end: close_orphans also cancels them
    (kind='pending'), so the admin button and reconciliation don't leave a
    pending that can later fill into untracked exposure."""
    db_session.add(CopierPositionMap(parent_ticket=91, node_id=node.id,
                                     node_ticket=902, kind="pending",
                                     state="orphan", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.orders_get.return_value = [MagicMock(ticket=902)]
    result = close_orphans(mt5, db_session, node)
    assert result == {"closed": 1, "failed": 0}
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_REMOVE and req["order"] == 902
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_process_commands_runs_targeted_close_orphans(db_session, node):
    cmd = CopierCommand(cmd="close_orphans", args=json.dumps({"node_id": node.id}))
    db_session.add(cmd)
    db_session.commit()
    mt5 = _mt5()
    process_commands(mt5, db_session, node)
    db_session.refresh(cmd)
    assert cmd.status == "done"
    assert json.loads(cmd.result) == {"closed": 0, "failed": 0}


def test_process_commands_ignores_other_nodes(db_session, node):
    cmd = CopierCommand(cmd="close_orphans", args=json.dumps({"node_id": node.id + 1}))
    db_session.add(cmd)
    db_session.commit()
    process_commands(_mt5(), db_session, node)
    db_session.refresh(cmd)
    assert cmd.status == "pending"


def test_pending_deleted_orders_get_none_keeps_mapping_open(db_session, node):
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.positions_get.return_value = []           # no fill on the node
    mt5.orders_get.return_value = None            # IPC error, not "gone"
    handle_event(mt5, db_session, node, Event("pending_deleted", 30, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_fill_sync_none_at_deadline_does_not_force_market(db_session, node, monkeypatch):
    _pend_map(db_session, node)
    monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = None         # deciding check is an IPC error
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()            # no REMOVE, no forced market entry
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "open"


def test_fill_sync_natural_fill_in_gap_rekeys_no_market(db_session, node, monkeypatch):
    """Pending gone at the deadline, but a position appears on the re-check:
    natural fill won the race → re-key to position, NO market order (no double)."""
    _pend_map(db_session, node)
    monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)
    mt5 = _mt5()
    # loop sees empty (times out), re-check after 'orders gone' sees the fill.
    mt5.positions_get.side_effect = [[], [MagicMock(ticket=777)]]
    mt5.orders_get.return_value = []              # pending gone (filled in the gap)
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()            # re-keyed, no REMOVE/DEAL
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "open"


def test_pending_modify_no_symbol_info_skips_instead_of_guessing_digits(db_session, node):
    """Same guard as _handle_modify: a blipped symbol_info() must not guess
    digits=5 and mis-round the pending's price/SL/TP — skip and surface."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = []            # symbol resolution finds nothing
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "EURUSD",
                       {"price": 1.085, "sl": 1.08, "tp": 1.12, "stoplimit": 0.0}))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.action == "pending_modify"


def test_pending_rekey_conflict_closes_pending_no_crash(db_session, node):
    """C1 belt-and-suspenders: a kind='position' row already exists for the
    same (node, master ticket) — e.g. a duplicate position_opened slipped
    through before the diff-engine fix. The natural-fill re-key must NOT
    blindly flip kind (uq_copier_posmap IntegrityError -> executor_crash);
    it closes the pending row and surfaces the conflict instead."""
    _pend_map(db_session, node, parent_ticket=30, node_ticket=777)
    db_session.add(CopierPositionMap(parent_ticket=30, node_id=node.id,
                                     node_ticket=888, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777)]  # natural fill seen
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    pend = db_session.query(CopierPositionMap).filter_by(kind="pending").one()
    assert pend.state == "closed"                 # resolved, not re-keyed
    pos = db_session.query(CopierPositionMap).filter_by(kind="position").one()
    assert pos.node_ticket == 888 and pos.state == "open"    # untouched
    assert db_session.query(CopierLog).filter_by(
        event="pending_rekey_conflict").count() == 1
    assert db_session.query(CopierLog).filter_by(event="executor_crash").count() == 0


def test_pending_placed_duplicate_skipped(db_session, node):
    _pend_map(db_session, node)                  # pre-existing pending map for (node, 30)
    mt5 = _mt5()
    handle_event(mt5, db_session, node,
                 Event("pending_placed", 30, "EURUSD",
                       {"type": 2, "volume": 0.5, "price": 1.09, "sl": 1.08,
                        "tp": 1.12, "stoplimit": 0.0, "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(
        event="duplicate_pending_skipped").count() == 1
    assert db_session.query(CopierPositionMap).count() == 1


def test_pending_placed_untracked_when_mapping_write_fails(db_session, node):
    mt5 = _mt5()
    # First commit inside _handle_pending_placed is the mapping write (the
    # exact-name symbol path performs no commit in resolve_symbol) -> it fails;
    # the later log_event commit "succeeds" (mock returns None).
    with patch.object(db_session, "commit",
                      side_effect=[Exception("db down"), None, None]):
        handle_event(mt5, db_session, node,
                     Event("pending_placed", 30, "EURUSD",
                           {"type": 2, "volume": 0.5, "price": 1.09, "sl": 1.08,
                            "tp": 1.12, "stoplimit": 0.0,
                            "master_contract": 100000.0}))  # must not raise
    db_session.commit()  # persist the log row the mocked no-op commit swallowed
    assert mt5.order_send.call_count == 1
    assert db_session.query(CopierPositionMap).count() == 0
    err = db_session.query(CopierLog).filter_by(event="copy_pending_untracked").one()
    assert "777" in err.error


def test_fill_sync_orders_get_none_at_deadline(db_session, node, monkeypatch):
    _pend_map(db_session, node)
    monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = []           # loop times out (empty, not None)
    mt5.orders_get.return_value = None            # re-check is an IPC error
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_fill_sync_natural_fill_positions_none_on_recheck(db_session, node, monkeypatch):
    _pend_map(db_session, node)
    monkeypatch.setattr("backend.copier.executor.FILL_GRACE_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.side_effect = [[], None]    # loop empty -> break; re-check None
    mt5.orders_get.return_value = []              # pending gone
    handle_event(mt5, db_session, node,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_resync_node_positions_get_none_leaves_all_open(db_session, node):
    """C2: positions_get()->None is a terminal/IPC error, NOT 'position gone'.
    One admin resync click during a -10005 wedge must NOT mass-close every
    open mapping (that would strand live untracked exposure)."""
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.add(CopierPositionMap(parent_ticket=11, node_id=node.id,
                                     node_ticket=556, kind="position",
                                     state="open", symbol="XAUUSD"))
    db_session.add(CopierCommand(cmd="resync_node",
                                 args=json.dumps({"node_id": node.id})))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None         # IPC wedge for the whole resync
    process_commands(mt5, db_session, node)
    states = [r.state for r in db_session.query(CopierPositionMap)
                                         .order_by(CopierPositionMap.parent_ticket).all()]
    assert states == ["open", "open"]             # nothing closed
    errs = db_session.query(CopierLog).filter_by(event="copy_failed").all()
    assert len(errs) == 2
    assert "positions_get returned None" in errs[0].error
    assert "mapping left open" in errs[0].error
    cmd = db_session.query(CopierCommand).one()
    assert cmd.status == "done"
    result = json.loads(cmd.result)
    assert result["stale_closed"] == 0
    assert result["unverified"] == 2              # NOT a clean stale_closed


def test_resync_node_closes_stale_row(db_session, node):
    """C2 counterpart: an empty tuple IS authoritative 'gone' — resync closes it."""
    db_session.add(CopierPositionMap(parent_ticket=10, node_id=node.id,
                                     node_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.add(CopierCommand(cmd="resync_node",
                                 args=json.dumps({"node_id": node.id})))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = ()           # truly gone on the broker
    process_commands(mt5, db_session, node)
    assert db_session.query(CopierPositionMap).one().state == "closed"
    cmd = db_session.query(CopierCommand).one()
    assert cmd.status == "done"
    assert json.loads(cmd.result) == {"stale_closed": 1, "unverified": 0}
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 0


def test_process_commands_malformed_args(db_session, node):
    bad = CopierCommand(cmd="close_orphans", args="{not json")
    db_session.add(bad)
    db_session.commit()
    good = CopierCommand(cmd="close_orphans", args=json.dumps({"node_id": node.id}))
    db_session.add(good)
    db_session.commit()
    process_commands(_mt5(), db_session, node)   # must NOT raise
    db_session.refresh(bad)
    db_session.refresh(good)
    assert bad.status == "error"
    assert good.status == "done"                  # loop survived the bad row
    assert json.loads(good.result) == {"closed": 0, "failed": 0}


def test_reconcile_node_positions_clears_phantom_orphan(db_session, node):
    """Node-side reconcile: a phantom row (state open/orphan but the node
    position is GONE) is marked closed; a real orphan whose node position is
    still LIVE is left for close_orphans (never silently dropped)."""
    from backend.copier.executor import reconcile_node_positions
    from backend.models import CopierPositionMap as M
    db_session.add(M(parent_ticket=1, node_id=node.id, node_ticket=101,
                     kind="position", state="orphan", symbol="BTCUSD"))   # phantom (gone)
    db_session.add(M(parent_ticket=2, node_id=node.id, node_ticket=102,
                     kind="position", state="orphan", symbol="BTCUSD"))   # real (still live)
    db_session.add(M(parent_ticket=3, node_id=node.id, node_ticket=103,
                     kind="position", state="open", symbol="BTCUSD"))     # stale open (gone)
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.side_effect = lambda ticket=None, **k: (
        [] if ticket in (101, 103) else [MagicMock(ticket=102)])
    result = reconcile_node_positions(mt5, db_session, node)
    assert result == {"closed": 2, "unverified": 0}
    st = {r.parent_ticket: r.state for r in db_session.query(M).all()}
    assert st == {1: "closed", 2: "orphan", 3: "closed"}   # live orphan untouched


def test_reconcile_node_positions_none_leaves_rows(db_session, node):
    """positions_get None (IPC wedge) must NOT mass-close — rows left as-is."""
    from backend.copier.executor import reconcile_node_positions
    from backend.models import CopierPositionMap as M
    db_session.add(M(parent_ticket=1, node_id=node.id, node_ticket=101,
                     kind="position", state="orphan", symbol="BTCUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None
    result = reconcile_node_positions(mt5, db_session, node)
    assert result == {"closed": 0, "unverified": 1}
    assert db_session.query(M).one().state == "orphan"     # untouched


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
    its own. The old code closed the row and stranded the position — it must
    become a kind='position' state='orphan' row (admin panel + button)."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777, symbol="EURUSD",
                                                type=0, volume=0.5)]
    mt5.orders_get.return_value = []              # full fill — no residual order
    handle_event(mt5, db_session, node, Event("pending_deleted", 30, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "orphan"
    assert db_session.query(CopierLog).filter_by(event="pending_fill_reversed").count() == 1


def test_master_delete_after_node_partial_fill_orphans_and_removes_residual(db_session, node):
    """Node PARTIALLY filled when the master cancelled: a live residual order
    shares the ticket with the position. The position is orphaned AND the
    residual order is removed — neither may keep living untracked."""
    _pend_map(db_session, node)
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777, symbol="EURUSD",
                                                type=0, volume=0.2)]
    mt5.orders_get.return_value = [MagicMock(ticket=777)]   # residual live order
    handle_event(mt5, db_session, node, Event("pending_deleted", 30, "EURUSD", {}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_REMOVE and req["order"] == 777
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "orphan"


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
