import json
from unittest.mock import MagicMock, patch

import pytest

from backend.copier.events import Event
from backend.copier.executor import close_orphans, handle_event, process_commands
from backend.models import CopierCommand, CopierLog, CopierPositionMap, CopierSlave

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
def slave(db_session):
    s = CopierSlave(name="s1", terminal_path="C:/x/terminal64.exe", login=2,
                    server="S", password="pw", risk_pct=100, enabled=True)
    db_session.add(s)
    db_session.commit()
    return s


def _pend_map(db, slave, master_ticket=30, slave_ticket=777):
    row = CopierPositionMap(master_ticket=master_ticket, slave_id=slave.id,
                            slave_ticket=slave_ticket, kind="pending",
                            state="open", symbol="EURUSD")
    db.add(row)
    db.commit()
    return row


def test_pending_placed(db_session, slave):
    mt5 = _mt5()
    handle_event(mt5, db_session, slave,
                 Event("pending_placed", 30, "EURUSD",
                       {"type": 2, "volume": 0.5, "price": 1.09, "sl": 1.08,
                        "tp": 1.12, "stoplimit": 0.0, "master_contract": 100000.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_PENDING
    assert req["type"] == 2 and req["price"] == 1.09 and req["volume"] == 0.5
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.slave_ticket == 777


def test_pending_modified_and_deleted(db_session, slave):
    _pend_map(db_session, slave)
    mt5 = _mt5()
    handle_event(mt5, db_session, slave,
                 Event("pending_modified", 30, "EURUSD",
                       {"price": 1.085, "sl": 1.08, "tp": 1.12, "stoplimit": 0.0}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_MODIFY and req["order"] == 777
    assert req["price"] == 1.085

    mt5.orders_get.return_value = [MagicMock(ticket=777)]
    handle_event(mt5, db_session, slave, Event("pending_deleted", 30, "EURUSD", {}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_REMOVE and req["order"] == 777
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_pending_filled_naturally_rekeys(db_session, slave):
    _pend_map(db_session, slave)
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777)]  # slave filled too
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "open"


def test_pending_filled_timeout_forces_market(db_session, slave, monkeypatch):
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = []               # slave pending never fills
    mt5.orders_get.return_value = [MagicMock(ticket=777)]
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    actions = [c.args[0]["action"] for c in mt5.order_send.call_args_list]
    assert actions == [mt5.TRADE_ACTION_REMOVE, mt5.TRADE_ACTION_DEAL]
    # Two rows now: the closed pending mapping + the fresh market-position one.
    old = db_session.query(CopierPositionMap).filter_by(kind="pending").one()
    assert old.state == "closed"
    row = db_session.query(CopierPositionMap).filter_by(kind="position", state="open").one()
    assert row.slave_ticket == 777  # ticket of the forced market order


def test_close_orphans(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=90, slave_id=slave.id,
                                     slave_ticket=901, kind="position",
                                     state="orphan", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=901, symbol="EURUSD",
                                                type=0, volume=0.5)]
    result = close_orphans(mt5, db_session, slave)
    assert result == {"closed": 1, "failed": 0}
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_close_orphans_removes_pending(db_session, slave):
    """Orphan pendings must not dead-end: close_orphans also cancels them
    (kind='pending'), so the admin button and reconciliation don't leave a
    pending that can later fill into untracked exposure."""
    db_session.add(CopierPositionMap(master_ticket=91, slave_id=slave.id,
                                     slave_ticket=902, kind="pending",
                                     state="orphan", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.orders_get.return_value = [MagicMock(ticket=902)]
    result = close_orphans(mt5, db_session, slave)
    assert result == {"closed": 1, "failed": 0}
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_REMOVE and req["order"] == 902
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_process_commands_runs_targeted_close_orphans(db_session, slave):
    cmd = CopierCommand(cmd="close_orphans", args=json.dumps({"slave_id": slave.id}))
    db_session.add(cmd)
    db_session.commit()
    mt5 = _mt5()
    process_commands(mt5, db_session, slave)
    db_session.refresh(cmd)
    assert cmd.status == "done"
    assert json.loads(cmd.result) == {"closed": 0, "failed": 0}


def test_process_commands_ignores_other_slaves(db_session, slave):
    cmd = CopierCommand(cmd="close_orphans", args=json.dumps({"slave_id": slave.id + 1}))
    db_session.add(cmd)
    db_session.commit()
    process_commands(_mt5(), db_session, slave)
    db_session.refresh(cmd)
    assert cmd.status == "pending"


def test_pending_deleted_orders_get_none_keeps_mapping_open(db_session, slave):
    _pend_map(db_session, slave)
    mt5 = _mt5()
    mt5.orders_get.return_value = None            # IPC error, not "gone"
    handle_event(mt5, db_session, slave, Event("pending_deleted", 30, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_fill_sync_none_at_deadline_does_not_force_market(db_session, slave, monkeypatch):
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = None         # deciding check is an IPC error
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()            # no REMOVE, no forced market entry
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "open"


def test_fill_sync_natural_fill_in_gap_rekeys_no_market(db_session, slave, monkeypatch):
    """Pending gone at the deadline, but a position appears on the re-check:
    natural fill won the race → re-key to position, NO market order (no double)."""
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    # loop sees empty (times out), re-check after 'orders gone' sees the fill.
    mt5.positions_get.side_effect = [[], [MagicMock(ticket=777)]]
    mt5.orders_get.return_value = []              # pending gone (filled in the gap)
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()            # re-keyed, no REMOVE/DEAL
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "open"


def test_fill_sync_cancelled_pending_forces_market(db_session, slave, monkeypatch):
    """Pending gone AND no position (cancelled/expired on the slave) → master
    DID fill, so a single market entry is the intended copy (DEAL only, no REMOVE)."""
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.side_effect = [[], []]      # timeout empty, re-check still empty
    mt5.orders_get.return_value = []              # pending gone, no fill
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    actions = [c.args[0]["action"] for c in mt5.order_send.call_args_list]
    assert actions == [mt5.TRADE_ACTION_DEAL]     # no REMOVE (pending already gone)
    old = db_session.query(CopierPositionMap).filter_by(kind="pending").one()
    assert old.state == "closed"
    assert db_session.query(CopierPositionMap).filter_by(kind="position", state="open").one()


def test_pending_modify_no_symbol_info_skips_instead_of_guessing_digits(db_session, slave):
    """Same guard as _handle_modify: a blipped symbol_info() must not guess
    digits=5 and mis-round the pending's price/SL/TP — skip and surface."""
    _pend_map(db_session, slave)
    mt5 = _mt5()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = []            # symbol resolution finds nothing
    handle_event(mt5, db_session, slave,
                 Event("pending_modified", 30, "EURUSD",
                       {"price": 1.085, "sl": 1.08, "tp": 1.12, "stoplimit": 0.0}))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.action == "pending_modify"


def test_pending_rekey_conflict_closes_pending_no_crash(db_session, slave):
    """C1 belt-and-suspenders: a kind='position' row already exists for the
    same (slave, master ticket) — e.g. a duplicate position_opened slipped
    through before the diff-engine fix. The natural-fill re-key must NOT
    blindly flip kind (uq_copier_posmap IntegrityError -> executor_crash);
    it closes the pending row and surfaces the conflict instead."""
    _pend_map(db_session, slave, master_ticket=30, slave_ticket=777)
    db_session.add(CopierPositionMap(master_ticket=30, slave_id=slave.id,
                                     slave_ticket=888, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=777)]  # natural fill seen
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    pend = db_session.query(CopierPositionMap).filter_by(kind="pending").one()
    assert pend.state == "closed"                 # resolved, not re-keyed
    pos = db_session.query(CopierPositionMap).filter_by(kind="position").one()
    assert pos.slave_ticket == 888 and pos.state == "open"    # untouched
    assert db_session.query(CopierLog).filter_by(
        event="pending_rekey_conflict").count() == 1
    assert db_session.query(CopierLog).filter_by(event="executor_crash").count() == 0


def test_pending_placed_duplicate_skipped(db_session, slave):
    _pend_map(db_session, slave)                  # pre-existing pending map for (slave, 30)
    mt5 = _mt5()
    handle_event(mt5, db_session, slave,
                 Event("pending_placed", 30, "EURUSD",
                       {"type": 2, "volume": 0.5, "price": 1.09, "sl": 1.08,
                        "tp": 1.12, "stoplimit": 0.0, "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(
        event="duplicate_pending_skipped").count() == 1
    assert db_session.query(CopierPositionMap).count() == 1


def test_pending_placed_untracked_when_mapping_write_fails(db_session, slave):
    mt5 = _mt5()
    # First commit inside _handle_pending_placed is the mapping write (the
    # exact-name symbol path performs no commit in resolve_symbol) -> it fails;
    # the later log_event commit "succeeds" (mock returns None).
    with patch.object(db_session, "commit",
                      side_effect=[Exception("db down"), None, None]):
        handle_event(mt5, db_session, slave,
                     Event("pending_placed", 30, "EURUSD",
                           {"type": 2, "volume": 0.5, "price": 1.09, "sl": 1.08,
                            "tp": 1.12, "stoplimit": 0.0,
                            "master_contract": 100000.0}))  # must not raise
    db_session.commit()  # persist the log row the mocked no-op commit swallowed
    assert mt5.order_send.call_count == 1
    assert db_session.query(CopierPositionMap).count() == 0
    err = db_session.query(CopierLog).filter_by(event="copy_pending_untracked").one()
    assert "777" in err.error


def test_fill_sync_orders_get_none_at_deadline(db_session, slave, monkeypatch):
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = []           # loop times out (empty, not None)
    mt5.orders_get.return_value = None            # re-check is an IPC error
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_fill_sync_natural_fill_positions_none_on_recheck(db_session, slave, monkeypatch):
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.side_effect = [[], None]    # loop empty -> break; re-check None
    mt5.orders_get.return_value = []              # pending gone
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    mt5.order_send.assert_not_called()
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending" and row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 1


def test_fill_sync_remove_fails_no_market(db_session, slave, monkeypatch):
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = []           # slave pending never fills
    mt5.orders_get.return_value = [MagicMock(ticket=777)]  # pending still live
    mt5.order_send.return_value = MagicMock(retcode=10013, comment="rejected")  # REMOVE fails
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    actions = [c.args[0]["action"] for c in mt5.order_send.call_args_list]
    assert actions == [mt5.TRADE_ACTION_REMOVE]   # REMOVE only, no forced DEAL
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "pending"
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.action == "fill_sync_remove"


def test_resync_slave_positions_get_none_leaves_all_open(db_session, slave):
    """C2: positions_get()->None is a terminal/IPC error, NOT 'position gone'.
    One admin resync click during a -10005 wedge must NOT mass-close every
    open mapping (that would strand live untracked exposure)."""
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.add(CopierPositionMap(master_ticket=11, slave_id=slave.id,
                                     slave_ticket=556, kind="position",
                                     state="open", symbol="XAUUSD"))
    db_session.add(CopierCommand(cmd="resync_slave",
                                 args=json.dumps({"slave_id": slave.id})))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None         # IPC wedge for the whole resync
    process_commands(mt5, db_session, slave)
    states = [r.state for r in db_session.query(CopierPositionMap)
                                         .order_by(CopierPositionMap.master_ticket).all()]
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


def test_resync_slave_closes_stale_row(db_session, slave):
    """C2 counterpart: an empty tuple IS authoritative 'gone' — resync closes it."""
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.add(CopierCommand(cmd="resync_slave",
                                 args=json.dumps({"slave_id": slave.id})))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = ()           # truly gone on the broker
    process_commands(mt5, db_session, slave)
    assert db_session.query(CopierPositionMap).one().state == "closed"
    cmd = db_session.query(CopierCommand).one()
    assert cmd.status == "done"
    assert json.loads(cmd.result) == {"stale_closed": 1, "unverified": 0}
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 0


def test_fill_sync_remove_fails_because_filled_rekeys_no_market(db_session, slave, monkeypatch):
    """I6: the REMOVE failed (10036 invalid order status) BECAUSE the pending
    just filled. The old code _fail'd and left the row kind='pending' — a live
    slave position stranded deaf to every later master event. It must re-check
    positions_get and re-key to kind='position' — no market DEAL, no _fail."""
    _pend_map(db_session, slave)
    monkeypatch.setattr("backend.copier.executor.FILL_SYNC_TIMEOUT_S", 0.0)
    mt5 = _mt5()
    # Poll sees no position (timeout); after the failed REMOVE the re-check
    # DOES see the position (the pending filled in the race).
    mt5.positions_get.side_effect = [[], [MagicMock(ticket=777)]]
    mt5.orders_get.return_value = [MagicMock(ticket=777)]     # still live pre-REMOVE
    mt5.order_send.return_value = MagicMock(retcode=10036, comment="invalid order status")
    handle_event(mt5, db_session, slave,
                 Event("pending_filled", 30, "EURUSD",
                       {"type": 0, "volume": 0.5, "sl": 1.08, "tp": 1.12,
                        "master_contract": 100000.0}))
    actions = [c.args[0]["action"] for c in mt5.order_send.call_args_list]
    assert actions == [mt5.TRADE_ACTION_REMOVE]   # NO market DEAL fired
    row = db_session.query(CopierPositionMap).one()
    assert row.kind == "position" and row.state == "open"
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 0
    assert db_session.query(CopierLog).filter_by(event="pending_fill_synced").count() == 1


def test_process_commands_malformed_args(db_session, slave):
    bad = CopierCommand(cmd="close_orphans", args="{not json")
    db_session.add(bad)
    db_session.commit()
    good = CopierCommand(cmd="close_orphans", args=json.dumps({"slave_id": slave.id}))
    db_session.add(good)
    db_session.commit()
    process_commands(_mt5(), db_session, slave)   # must NOT raise
    db_session.refresh(bad)
    db_session.refresh(good)
    assert bad.status == "error"
    assert good.status == "done"                  # loop survived the bad row
    assert json.loads(good.result) == {"closed": 0, "failed": 0}


def test_reconcile_slave_positions_clears_phantom_orphan(db_session, slave):
    """Slave-side reconcile: a phantom row (state open/orphan but the slave
    position is GONE) is marked closed; a real orphan whose slave position is
    still LIVE is left for close_orphans (never silently dropped)."""
    from backend.copier.executor import reconcile_slave_positions
    from backend.models import CopierPositionMap as M
    db_session.add(M(master_ticket=1, slave_id=slave.id, slave_ticket=101,
                     kind="position", state="orphan", symbol="BTCUSD"))   # phantom (gone)
    db_session.add(M(master_ticket=2, slave_id=slave.id, slave_ticket=102,
                     kind="position", state="orphan", symbol="BTCUSD"))   # real (still live)
    db_session.add(M(master_ticket=3, slave_id=slave.id, slave_ticket=103,
                     kind="position", state="open", symbol="BTCUSD"))     # stale open (gone)
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.side_effect = lambda ticket=None, **k: (
        [] if ticket in (101, 103) else [MagicMock(ticket=102)])
    result = reconcile_slave_positions(mt5, db_session, slave)
    assert result == {"closed": 2, "unverified": 0}
    st = {r.master_ticket: r.state for r in db_session.query(M).all()}
    assert st == {1: "closed", 2: "orphan", 3: "closed"}   # live orphan untouched


def test_reconcile_slave_positions_none_leaves_rows(db_session, slave):
    """positions_get None (IPC wedge) must NOT mass-close — rows left as-is."""
    from backend.copier.executor import reconcile_slave_positions
    from backend.models import CopierPositionMap as M
    db_session.add(M(master_ticket=1, slave_id=slave.id, slave_ticket=101,
                     kind="position", state="orphan", symbol="BTCUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None
    result = reconcile_slave_positions(mt5, db_session, slave)
    assert result == {"closed": 0, "unverified": 1}
    assert db_session.query(M).one().state == "orphan"     # untouched
