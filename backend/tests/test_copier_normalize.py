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


def test_market_open_normalized_sl_tp_are_distances(db_session, node):
    """Buy at own ask 30076; master opened at 30000 with SL 29900 (-100) and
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
    """node_sl = node_open + (master_sl - master_open) = 30080 + (-50) = 30030."""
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
