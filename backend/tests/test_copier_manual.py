import json
from unittest.mock import MagicMock

import pytest

from backend.copier.manual import order_action
from backend.models import CopierLog, CopierNode, CopierPositionMap

DONE, DONE_PARTIAL, NO_CHANGES, INVALID_STOPS = 10009, 10010, 10025, 10016


def _mt5(login=2):
    m = MagicMock()
    m.TRADE_RETCODE_DONE = DONE
    m.TRADE_ACTION_DEAL = 1
    m.TRADE_ACTION_SLTP, m.TRADE_ACTION_MODIFY, m.TRADE_ACTION_REMOVE = 6, 7, 8
    m.ORDER_TYPE_BUY, m.ORDER_TYPE_SELL = 0, 1
    m.ORDER_TIME_GTC = 0
    m.ORDER_FILLING_IOC, m.ORDER_FILLING_FOK = 1, 2
    m.terminal_info.return_value = MagicMock(connected=True)
    m.account_info.return_value = MagicMock(login=login)
    m.symbol_info.return_value = MagicMock(digits=2, trade_tick_size=0.01,
                                           volume_min=0.01, volume_step=0.01)
    m.symbol_info_tick.return_value = MagicMock(bid=2400.0, ask=2400.5)
    m.order_send.return_value = MagicMock(retcode=DONE, order=0, comment="done")
    return m


def _order(ticket=900, type=2, price=2390.0, sl=2380.0, tp=2420.0, stoplimit=0.0,
           type_time=0, expiration=0, symbol="XAUUSD"):
    return MagicMock(ticket=ticket, type=type, symbol=symbol, price_open=price,
                     sl=sl, tp=tp, price_stoplimit=stoplimit, volume_current=1.0,
                     type_time=type_time, time_expiration=expiration)


def _args(action, ticket=900, **kw):
    return {"action": action, "ticket": ticket, "by": 7, **kw}


@pytest.fixture(autouse=True)
def _no_grace_sleep(monkeypatch):
    """The post-action re-read polls with real sleeps — skip them in tests."""
    monkeypatch.setattr("backend.copier.manual.time.sleep", lambda s: None)


@pytest.fixture
def root(db_session):
    n = CopierNode(name="root", terminal_path="C:/r/terminal64.exe", login=1,
                   server="S", password="pw")
    db_session.add(n)
    db_session.commit()
    return n


@pytest.fixture
def node(db_session, root):
    n = CopierNode(name="child", terminal_path="C:/c/terminal64.exe", login=2,
                   server="S", password="pw", parent_id=root.id, deviation_points=15)
    db_session.add(n)
    db_session.commit()
    return n


def _map(db, node, node_ticket, kind="pending", state="open", parent_ticket=50, **kw):
    db.add(CopierPositionMap(parent_ticket=parent_ticket, node_id=node.id,
                             node_ticket=node_ticket, kind=kind, state=state,
                             symbol="XAUUSD", **kw))
    db.commit()


# ── pending_modify ───────────────────────────────────────────────────────────

def test_pending_modify_sends_modify_keeping_lifetime(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(type_time=2, expiration=1790000000),)
    out = order_action(mt5, db_session, node,
                       _args("pending_modify", price=2391.234, sl=2381.0, tp=2425.0))
    req = mt5.order_send.call_args.args[0]
    assert req["action"] == mt5.TRADE_ACTION_MODIFY and req["order"] == 900
    assert (req["price"], req["sl"], req["tp"]) == (2391.23, 2381.0, 2425.0)  # tick-snapped
    assert (req["type_time"], req["expiration"]) == (2, 1790000000)         # lifetime kept
    assert "stoplimit" not in req
    assert out == {"ok": True, "retcode": DONE,
                   "sent": {"price": 2391.23, "sl": 2381.0, "tp": 2425.0}}


def test_pending_modify_absent_level_keeps_live_value_zero_removes(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(sl=2380.0, tp=2420.0),)
    order_action(mt5, db_session, node, _args("pending_modify", price=2390.0, tp=0))
    req = mt5.order_send.call_args.args[0]
    assert req["sl"] == 2380.0        # absent -> live SL kept
    assert req["tp"] == 0.0           # 0 -> TP removed


def test_pending_modify_stop_limit_carries_limit_price(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(type=6, price=2400.0, stoplimit=2398.0),)
    order_action(mt5, db_session, node, _args("pending_modify", price=2401.0))
    assert mt5.order_send.call_args.args[0]["stoplimit"] == 2398.0      # live limit kept
    order_action(mt5, db_session, node,
                 _args("pending_modify", price=2401.0, stoplimit=2399.5))
    assert mt5.order_send.call_args.args[0]["stoplimit"] == 2399.5


def test_pending_modify_no_changes_is_success(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    mt5.order_send.return_value = MagicMock(retcode=NO_CHANGES, comment="No changes")
    out = order_action(mt5, db_session, node, _args("pending_modify", price=2390.0))
    assert out["ok"] is True and out["note"] == "no changes"


def test_pending_modify_broker_refusal_is_error_and_audited(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    mt5.order_send.return_value = MagicMock(retcode=INVALID_STOPS, comment="Invalid stops")
    out = order_action(mt5, db_session, node,
                       _args("pending_modify", price=2390.0, sl=2395.0))
    assert out == {"error": "broker refused: Invalid stops", "retcode": INVALID_STOPS}
    log = db_session.query(CopierLog).filter_by(event="manual_pending_modify").one()
    assert log.error == "broker refused: Invalid stops" and log.retcode == INVALID_STOPS
    assert json.loads(log.request)["by"] == 7


# ── pending_delete + dismissal ───────────────────────────────────────────────

def test_pending_delete_removes_and_dismisses_copy(db_session, node):
    _map(db_session, node, 900)
    mt5 = _mt5()
    mt5.orders_get.side_effect = [(_order(),), ()]      # before REMOVE / after
    mt5.positions_get.return_value = ()
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert mt5.order_send.call_args.args[0] == {"action": mt5.TRADE_ACTION_REMOVE,
                                                "order": 900}
    assert out == {"ok": True, "retcode": DONE, "dismissed": 1}
    assert db_session.query(CopierPositionMap).one().state == "dismissed"
    log = db_session.query(CopierLog).filter_by(event="manual_pending_delete").one()
    assert log.parent_ticket == 50 and log.error is None


def test_pending_delete_partial_fill_keeps_tracking(db_session, node):
    """A partially-filled pending leaves a live position on the same ticket —
    its row must stay tracked (never dismiss live exposure)."""
    _map(db_session, node, 900)
    mt5 = _mt5()
    mt5.orders_get.side_effect = [(_order(),)] + [()] * 10
    mt5.positions_get.return_value = (MagicMock(ticket=900),)   # survives the grace
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert out["dismissed"] == 0
    assert db_session.query(CopierPositionMap).one().state == "open"


def test_dismiss_waits_for_terminal_to_catch_up(db_session, node):
    """MT5's trade cache can lag order_send's DONE: the first re-read may
    still list the closed position. Dismissal must not give up on it."""
    _map(db_session, node, 700, kind="position", parent_ticket=60, node_volume=1.0)
    mt5 = _mt5()
    live = MagicMock(ticket=700, type=0, volume=1.0, sl=0.0, tp=0.0, magic=1,
                     symbol="XAUUSD", price_open=2400.0)
    mt5.positions_get.side_effect = [(live,), (live,), ()]   # lookup, stale re-read, gone
    mt5.orders_get.return_value = ()
    out = order_action(mt5, db_session, node, _args("position_close", ticket=700))
    assert out["dismissed"] == 1
    assert db_session.query(CopierPositionMap).one().state == "dismissed"


def test_pending_modify_absent_price_keeps_live_price(db_session, node):
    """Only changed fields are sent; an absent price keeps the live one."""
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(price=2390.0, sl=2380.0),)
    order_action(mt5, db_session, node, _args("pending_modify", sl=2385.0))
    req = mt5.order_send.call_args.args[0]
    assert (req["price"], req["sl"]) == (2390.0, 2385.0)


def test_pending_delete_unverified_reread_keeps_tracking(db_session, node):
    _map(db_session, node, 900)
    mt5 = _mt5()
    mt5.orders_get.side_effect = [(_order(),), None]    # re-read after REMOVE fails
    mt5.positions_get.return_value = ()
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert out["ok"] is True and out["dismissed"] == 0
    assert db_session.query(CopierPositionMap).one().state == "open"
    assert db_session.query(CopierLog).filter_by(
        event="manual_dismiss_unverified").count() == 1


# ── guards: nothing is sent ──────────────────────────────────────────────────

@pytest.mark.parametrize("setup, error", [
    (lambda m: setattr(m.terminal_info, "return_value", MagicMock(connected=False)),
     "terminal not connected — nothing done"),
    (lambda m: setattr(m.account_info, "return_value", MagicMock(login=999)),
     "terminal is not on this account — nothing done"),
    (lambda m: setattr(m.orders_get, "return_value", None),
     "terminal error reading the order — nothing done"),
    (lambda m: setattr(m.orders_get, "return_value", ()),
     "order no longer exists (filled or removed)"),
    (lambda m: setattr(m.orders_get, "return_value", (_order(type=0),)),  # in-flight market
     "order no longer exists (filled or removed)"),
])
def test_pending_guards_send_nothing(db_session, node, setup, error):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    setup(mt5)
    out = order_action(mt5, db_session, node, _args("pending_delete"))
    assert out == {"error": error}
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(
        event="manual_pending_delete").one().error == error


def test_root_is_view_only(db_session, root):
    mt5 = _mt5(login=1)
    mt5.orders_get.return_value = (_order(),)
    out = order_action(mt5, db_session, root, _args("pending_delete"))
    assert out["error"].startswith("master account is view-only")
    mt5.order_send.assert_not_called()


def test_no_symbol_info_sends_nothing(db_session, node):
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    mt5.symbol_info.return_value = None
    out = order_action(mt5, db_session, node, _args("pending_modify", price=2390.0))
    assert out == {"error": "no symbol info — nothing done"}
    mt5.order_send.assert_not_called()


def test_invalid_action_refused(db_session, node):
    mt5 = _mt5()
    out = order_action(mt5, db_session, node, {"action": "rm_rf", "ticket": 900, "by": 7})
    assert out == {"error": "invalid order action"}
    mt5.order_send.assert_not_called()
    assert db_session.query(CopierLog).filter_by(event="manual_invalid").count() == 1


# ── positions ────────────────────────────────────────────────────────────────

def _pos(ticket=700, type=0, volume=1.0, sl=2380.0, tp=2450.0, magic=4242,
         symbol="XAUUSD"):
    return MagicMock(ticket=ticket, type=type, volume=volume, sl=sl, tp=tp,
                     magic=magic, symbol=symbol, price_open=2400.0)


def test_position_modify_sends_sltp(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(),)
    out = order_action(mt5, db_session, node, _args("position_modify", ticket=700, sl=2395.0))
    assert mt5.order_send.call_args.args[0] == {
        "action": mt5.TRADE_ACTION_SLTP, "position": 700, "symbol": "XAUUSD",
        "sl": 2395.0, "tp": 2450.0}                  # tp absent -> live TP kept
    assert out["ok"] is True
    assert db_session.query(CopierLog).filter_by(
        event="manual_position_modify").one().error is None


def test_position_close_full_buy_sells_at_bid_and_dismisses(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60, node_volume=1.0)
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(),), ()]     # before / after the close
    mt5.orders_get.return_value = ()
    out = order_action(mt5, db_session, node, _args("position_close", ticket=700))
    req = mt5.order_send.call_args.args[0]
    assert (req["action"], req["position"], req["volume"]) == (mt5.TRADE_ACTION_DEAL, 700, 1.0)
    assert (req["type"], req["price"]) == (mt5.ORDER_TYPE_SELL, 2400.0)   # buy closes at bid
    assert (req["deviation"], req["magic"], req["comment"]) == (15, 4242, "cp:manual")
    assert out == {"ok": True, "retcode": DONE, "closed": 1.0, "remaining": 0.0,
                   "dismissed": 1}
    assert db_session.query(CopierPositionMap).one().state == "dismissed"


def test_position_close_sell_buys_at_ask(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(type=1),), ()]
    mt5.orders_get.return_value = ()
    order_action(mt5, db_session, node, _args("position_close", ticket=700))
    req = mt5.order_send.call_args.args[0]
    assert (req["type"], req["price"]) == (mt5.ORDER_TYPE_BUY, 2400.5)


def test_position_close_partial_snaps_down_and_keeps_row_open(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60, node_volume=1.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(volume=1.0),)
    out = order_action(mt5, db_session, node,
                       _args("position_close", ticket=700, volume=0.257))
    assert mt5.order_send.call_args.args[0]["volume"] == 0.25      # snapped DOWN to step
    assert out["remaining"] == 0.75 and out["dismissed"] == 0
    row = db_session.query(CopierPositionMap).one()
    assert (row.state, row.node_volume) == ("open", 0.75)


def test_position_close_volume_at_or_above_live_is_full(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(volume=0.5),), ()]
    mt5.orders_get.return_value = ()
    order_action(mt5, db_session, node, _args("position_close", ticket=700, volume=9.0))
    assert mt5.order_send.call_args.args[0]["volume"] == 0.5


def test_position_close_below_min_lot_sends_nothing(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(volume=1.0),)
    out = order_action(mt5, db_session, node,
                       _args("position_close", ticket=700, volume=0.004))
    assert "below the minimum lot" in out["error"]
    mt5.order_send.assert_not_called()


def test_position_close_partial_fill_uses_filled_volume(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60, node_volume=1.0)
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(volume=1.0),)
    mt5.order_send.return_value = MagicMock(retcode=DONE_PARTIAL, volume=0.4,
                                            comment="partial")
    out = order_action(mt5, db_session, node, _args("position_close", ticket=700))
    assert (out["closed"], out["remaining"], out["dismissed"]) == (0.4, 0.6, 0)
    row = db_session.query(CopierPositionMap).one()
    assert (row.state, row.node_volume) == ("open", 0.6)


def test_position_close_refused_leaves_row_alone(db_session, node):
    _map(db_session, node, 700, kind="position", parent_ticket=60)
    mt5 = _mt5()
    mt5.positions_get.return_value = (_pos(),)
    mt5.order_send.return_value = MagicMock(retcode=10018, comment="Market closed")
    out = order_action(mt5, db_session, node, _args("position_close", ticket=700))
    assert out == {"error": "broker refused: Market closed", "retcode": 10018}
    assert db_session.query(CopierPositionMap).one().state == "open"


def test_position_gone_or_unreadable_sends_nothing(db_session, node):
    mt5 = _mt5()
    mt5.positions_get.return_value = ()
    assert order_action(mt5, db_session, node, _args("position_close", ticket=700)) == \
        {"error": "position no longer exists (already closed)"}
    mt5.positions_get.return_value = None
    assert order_action(mt5, db_session, node,
                        _args("position_modify", ticket=700, sl=1.0)) == \
        {"error": "terminal error reading the position — nothing done"}
    mt5.order_send.assert_not_called()


def test_orphan_copy_closed_by_hand_is_dismissed(db_session, node):
    _map(db_session, node, 700, kind="position", state="orphan", parent_ticket=60)
    mt5 = _mt5()
    mt5.positions_get.side_effect = [(_pos(),), ()]
    mt5.orders_get.return_value = ()
    order_action(mt5, db_session, node, _args("position_close", ticket=700))
    assert db_session.query(CopierPositionMap).one().state == "dismissed"


# ── process_commands: dispatch + TTL ─────────────────────────────────────────

from datetime import datetime, timedelta, timezone

from backend.copier.executor import TRADE_COMMAND_TTL_S, process_commands
from backend.models import CopierCommand


def _cmd(db, node, age_s=0.0, **args):
    cmd = CopierCommand(cmd="order_action",
                        args=json.dumps({"node_id": node.id, "by": 7, **args}))
    if age_s:
        cmd.created_at = datetime.now(timezone.utc) - timedelta(seconds=age_s)
    db.add(cmd)
    db.commit()
    return cmd


def test_process_commands_runs_order_action(db_session, node):
    cmd = _cmd(db_session, node, action="pending_delete", ticket=900)
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    assert process_commands(mt5, db_session, node) == 1
    db_session.refresh(cmd)
    assert cmd.status == "done"
    assert json.loads(cmd.result) == {"ok": True, "retcode": DONE, "dismissed": 0}


def test_process_commands_order_action_error_status(db_session, node):
    cmd = _cmd(db_session, node, action="pending_delete", ticket=900)
    mt5 = _mt5()
    mt5.orders_get.return_value = ()
    process_commands(mt5, db_session, node)
    db_session.refresh(cmd)
    assert cmd.status == "error"
    assert json.loads(cmd.result)["error"].startswith("order no longer exists")


def test_process_commands_expired_order_action_never_runs(db_session, node):
    """A click made while the daemon was down must not fire on restart."""
    cmd = _cmd(db_session, node, age_s=TRADE_COMMAND_TTL_S + 5,
               action="pending_delete", ticket=900)
    mt5 = _mt5()
    mt5.orders_get.return_value = (_order(),)
    assert process_commands(mt5, db_session, node) == 1
    mt5.order_send.assert_not_called()
    mt5.orders_get.assert_not_called()
    db_session.refresh(cmd)
    assert cmd.status == "error"
    assert json.loads(cmd.result)["error"].startswith("expired")
    assert db_session.query(CopierLog).filter_by(event="manual_expired").count() == 1


def test_process_commands_counts_only_own_node(db_session, node):
    _cmd(db_session, node, action="pending_delete", ticket=900)
    db_session.add(CopierCommand(cmd="order_action",
                                 args=json.dumps({"node_id": node.id + 99})))
    db_session.commit()
    mt5 = _mt5()
    mt5.orders_get.return_value = ()
    assert process_commands(mt5, db_session, node) == 1
    assert process_commands(mt5, db_session, node) == 0     # nothing left for this node


def test_process_commands_expired_close_orphans_never_runs(db_session, node):
    """Every command that trades expires, not just manual order actions: a
    'Close orphans' click made while the daemon was down must not close
    whatever happens to be orphaned hours later."""
    _map(db_session, node, 700, kind="position", state="orphan", parent_ticket=60)
    cmd = CopierCommand(cmd="close_orphans", args=json.dumps({"node_id": node.id}))
    cmd.created_at = datetime.now(timezone.utc) - timedelta(seconds=TRADE_COMMAND_TTL_S + 5)
    db_session.add(cmd)
    db_session.commit()
    mt5 = _mt5()
    process_commands(mt5, db_session, node)
    mt5.order_send.assert_not_called()
    db_session.refresh(cmd)
    assert cmd.status == "error" and json.loads(cmd.result)["error"].startswith("expired")
    assert db_session.query(CopierLog).filter_by(event="command_expired").count() == 1
    assert db_session.query(CopierPositionMap).one().state == "orphan"


def test_process_commands_non_object_args_does_not_block_queue(db_session, node):
    bad = CopierCommand(cmd="order_action", args="[]")
    db_session.add(bad)
    db_session.commit()
    good = _cmd(db_session, node, action="pending_delete", ticket=900)
    mt5 = _mt5()
    mt5.orders_get.return_value = ()
    process_commands(mt5, db_session, node)            # must NOT raise
    db_session.refresh(bad)
    db_session.refresh(good)
    assert bad.status == "error"
    assert good.status == "error"                      # processed (order gone), not stuck
    assert json.loads(good.result)["error"].startswith("order no longer exists")
