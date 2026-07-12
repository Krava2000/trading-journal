import json
from unittest.mock import MagicMock, patch

import pytest

from backend.copier.events import Event
from backend.copier.executor import handle_event, send_with_retry
from backend.models import CopierLog, CopierPositionMap, CopierSlave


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
def slave(db_session):
    s = CopierSlave(name="s1", terminal_path="C:/x/terminal64.exe", login=2,
                    server="S", password="pw", risk_pct=50, deviation_points=20,
                    enabled=True)
    db_session.add(s)
    db_session.commit()
    return s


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


def test_open_copies_with_risk_pct_and_magic(db_session, slave):
    mt5 = _mt5()
    handle_event(mt5, db_session, slave, _open_event())
    req = mt5.order_send.call_args.args[0]
    assert req["volume"] == 0.5                      # risk_pct 50
    assert req["magic"] == 10 and req["comment"] == "cp:10"
    assert req["sl"] == 1.09 and req["tp"] == 1.12
    row = db_session.query(CopierPositionMap).one()
    assert (row.master_ticket, row.slave_ticket, row.kind, row.state) == (10, 555, "position", "open")
    log = db_session.query(CopierLog).filter_by(event="copy_open").one()
    assert log.slave_id == slave.id and log.retcode == DONE


def test_open_unmapped_symbol_skips(db_session, slave):
    mt5 = _mt5()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = []                # resolution fails
    handle_event(mt5, db_session, slave, _open_event())
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="symbol_unmapped").count() == 1
    assert db_session.query(CopierPositionMap).count() == 0


def test_modify_uses_mapped_ticket(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    handle_event(mt5, db_session, slave,
                 Event("position_modified", 10, "EURUSD", {"sl": 1.095, "tp": 1.13}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_SLTP
    assert req["position"] == 555 and req["sl"] == 1.095


def test_modify_no_symbol_info_skips_instead_of_guessing_digits(db_session, slave):
    """A blipped symbol_info() must NOT fall back to digits=5 — that silently
    mis-rounds SL/TP on JPY/metals/indices. Skip the modify and surface it
    (mirrors _handle_open's no-info guard)."""
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.symbol_info.return_value = None
    mt5.symbols_get.return_value = []            # symbol resolution finds nothing
    handle_event(mt5, db_session, slave,
                 Event("position_modified", 10, "EURUSD", {"sl": 1.095, "tp": 1.13}))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.action == "modify"


def test_modify_without_mapping_is_ignored(db_session, slave):
    mt5 = _mt5()
    handle_event(mt5, db_session, slave,
                 Event("position_modified", 77, "EURUSD", {"sl": 1.0, "tp": 0.0}))
    mt5.order_send.assert_not_called()


def test_partial_close_fraction(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=0.5)]
    # Master went 1.0 -> 0.4: close 60% -> slave closes 0.3 of 0.5.
    handle_event(mt5, db_session, slave,
                 Event("position_partial_close", 10, "EURUSD",
                       {"prev_volume": 1.0, "volume": 0.4}))
    req = mt5.order_send.call_args.args[0]
    assert req["volume"] == 0.3 and req["position"] == 555
    assert req["type"] == mt5.ORDER_TYPE_SELL        # closing a buy


def test_close_marks_map_closed(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=0.5)]
    handle_event(mt5, db_session, slave, Event("position_closed", 10, "EURUSD", {}))
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_close_already_closed_is_not_an_error(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = []              # slave SL already fired
    handle_event(mt5, db_session, slave, Event("position_closed", 10, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "closed"
    assert db_session.query(CopierLog).filter_by(event="already_closed").count() == 1


def test_open_failure_logs_error(db_session, slave):
    mt5 = _mt5()
    mt5.order_send.return_value = MagicMock(retcode=10019, comment="no money")  # NO_MONEY
    handle_event(mt5, db_session, slave, _open_event())
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.retcode == 10019 and err.slave_id == slave.id
    assert db_session.query(CopierPositionMap).count() == 0


def test_close_positions_get_none_keeps_mapping_open(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None            # terminal/IPC error, NOT "gone"
    handle_event(mt5, db_session, slave, Event("position_closed", 10, "EURUSD", {}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "open"
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "positions_get returned None" in err.error


def test_partial_close_positions_get_none_keeps_mapping_open(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = None            # terminal/IPC error, NOT "gone"
    handle_event(mt5, db_session, slave,
                 Event("position_partial_close", 10, "EURUSD",
                       {"prev_volume": 1.0, "volume": 0.4}))
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierPositionMap).one().state == "open"
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert err.action == "partial_close"
    assert "positions_get returned None" in err.error


def test_duplicate_open_skipped(db_session, slave):
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    handle_event(mt5, db_session, slave, _open_event())
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="duplicate_open_skipped").count() == 1
    assert db_session.query(CopierPositionMap).count() == 1


def test_open_skipped_when_contract_unknown(db_session, slave):
    """A blipped symbol_info() must never fall back to guessing 100000 —
    the watcher already sends master_contract=None; the executor must skip
    sizing entirely rather than mis-size an XAUUSD/index/crypto order."""
    mt5 = _mt5()
    ev = Event("position_opened", 10, "EURUSD",
              {"type": 0, "volume": 1.0, "sl": 1.09, "tp": 1.12,
               "price_open": 1.1, "master_contract": None})
    handle_event(mt5, db_session, slave, ev)
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "master contract size unknown" in err.error
    assert db_session.query(CopierPositionMap).count() == 0


def test_open_partial_fill_is_success(db_session, slave):
    """retcode 10010 (TRADE_RETCODE_DONE_PARTIAL) is a real fill, not a
    failure — leaving it unmapped would strand live untracked exposure."""
    mt5 = _mt5()
    mt5.order_send.return_value = MagicMock(retcode=10010, order=555,
                                             volume=0.3, comment="partial")
    handle_event(mt5, db_session, slave, _open_event(volume=1.0))
    row = db_session.query(CopierPositionMap).one()
    assert (row.state, row.slave_ticket, row.slave_volume) == ("open", 555, 0.3)
    assert db_session.query(CopierLog).filter_by(event="copy_failed").count() == 0


def test_full_close_partial_fill_keeps_remainder_open(db_session, slave):
    """A full close that only PARTIALLY fills (10010, filled < requested) must
    keep the row open with the residual volume tracked — marking it closed
    while live slave exposure remains is strictly worse than the base behavior
    (which routed 10010 to _fail, leaving the row open for reconcile)."""
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=1.0)]
    mt5.order_send.return_value = MagicMock(retcode=10010, order=555,
                                             volume=0.6, comment="partial")
    handle_event(mt5, db_session, slave, Event("position_closed", 10, "EURUSD", {}))
    row = db_session.query(CopierPositionMap).one()
    assert row.state == "open"
    assert row.slave_volume == 0.4                    # 1.0 requested, 0.6 filled
    assert db_session.query(CopierLog).filter_by(
        event="partial_close_incomplete").count() == 1


def test_full_close_full_fill_closes(db_session, slave):
    """Full close, full fill (default DONE, no result.volume attribute): the
    DONE path must decide 'closed' on the REQUESTED volume and NOT read
    result.volume (a naive fix would TypeError on the mock's auto-volume)."""
    db_session.add(CopierPositionMap(master_ticket=10, slave_id=slave.id,
                                     slave_ticket=555, kind="position",
                                     state="open", symbol="EURUSD"))
    db_session.commit()
    mt5 = _mt5()
    mt5.positions_get.return_value = [MagicMock(ticket=555, symbol="EURUSD",
                                                type=0, volume=0.5)]
    handle_event(mt5, db_session, slave, Event("position_closed", 10, "EURUSD", {}))
    assert db_session.query(CopierPositionMap).one().state == "closed"


def test_open_full_fill_records_requested_volume(db_session, slave):
    """On a full DONE open the mapping must record the computed volume, not
    the mock's auto-vivified result.volume (MagicMock.__float__ -> 1.0)."""
    mt5 = _mt5()
    handle_event(mt5, db_session, slave, _open_event(volume=1.0))   # risk_pct 50
    assert db_session.query(CopierPositionMap).one().slave_volume == 0.5


def test_open_untracked_when_mapping_write_fails(db_session, slave):
    mt5 = _mt5()
    # First commit inside handle_event is the mapping write (the exact-name
    # symbol path performs no commit in resolve_symbol) -> it fails; the later
    # log_event commit "succeeds" (mock returns None).
    with patch.object(db_session, "commit",
                      side_effect=[Exception("db down"), None, None]):
        handle_event(mt5, db_session, slave, _open_event())  # must not raise
    db_session.commit()  # persist the log row the mocked no-op commit swallowed
    assert mt5.order_send.call_count == 1
    assert db_session.query(CopierPositionMap).count() == 0
    err = db_session.query(CopierLog).filter_by(event="copy_open_untracked").one()
    assert "555" in err.error
