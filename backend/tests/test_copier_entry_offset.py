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
    assert json.loads(log.request)["entry_shift"] == pytest.approx(-0.2)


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
    assert "entry_shift" not in json.loads(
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
    assert logged["entry_shift"] == pytest.approx(-0.2)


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


def test_modify_stop_limit_stacks_with_normalize(db_session, node):
    """Modify path assembles price/stoplimit/snap/log by hand (not shared with
    placed) — regression net for the whole matrix on that copy: quote offset
    +1.0, mirror -0.2 for the sell-stop-limit, SL/TP normalize-only."""
    _pending_row(db_session, node)
    mt5 = _mt5(bid=4010.7, ask=4011.1)
    _offset(db_session, node, 0.2, normalize=True)
    handle_event(mt5, db_session, node,
                 Event("pending_modified", 30, "XAUUSD",
                       {"type": 7, "price": 4012.0, "sl": 4022.0, "tp": 4002.0,
                        "stoplimit": 4012.5,
                        "master_bid": 4009.7, "master_ask": 4010.1}))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_MODIFY and req["order"] == 777
    assert req["price"] == pytest.approx(4012.8)        # +1.0 - 0.2
    assert req["stoplimit"] == pytest.approx(4013.3)    # +1.0 - 0.2
    assert req["sl"] == pytest.approx(4023.0)           # normalize only
    assert req["tp"] == pytest.approx(4003.0)
    logged = json.loads(db_session.query(CopierLog)
                        .filter_by(event="copy_pending_modify").one().request)
    assert logged["normalize_offset"] == pytest.approx(1.0)
    assert logged["entry_shift"] == pytest.approx(-0.2)


def test_offset_with_zero_master_price_skips(db_session, node):
    """Defensive: a zero/absent master price must not pass the 2% guard as
    'exceeds 0' with a lying message — it gets its own skip + reason."""
    mt5 = _mt5()
    _offset(db_session, node, 0.2)
    handle_event(mt5, db_session, node, _placed(otype=3, price=0.0))
    mt5.order_send.assert_not_called()
    err = db_session.query(CopierLog).filter_by(event="copy_failed").one()
    assert "price missing" in err.error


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
