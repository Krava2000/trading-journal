"""Live-trading endpoints (routers/trading.py) share ONE process-wide MT5
terminal with the sync engine. ``mt5.login()`` switches the whole terminal, so
every login→order_send sequence must run under ``mt5_sync._terminal_lock`` and
must verify the terminal really is on the requested account before sending
anything — otherwise a concurrent request/sync could switch the account under
us and the order would execute on someone else's book.

``MetaTrader5`` is Windows-only; the endpoints import it lazily, so the tests
inject a fake module into ``sys.modules``.
"""
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend import mt5_sync


def _fake_mt5(account_login: int, calls: list) -> MagicMock:
    m = MagicMock()
    m.TRADE_ACTION_DEAL = 1
    m.TRADE_ACTION_PENDING = 5
    m.TRADE_ACTION_REMOVE = 8
    m.ORDER_TYPE_BUY = 0
    m.ORDER_TYPE_SELL = 1
    m.ORDER_TYPE_BUY_LIMIT = 2
    m.ORDER_TYPE_SELL_LIMIT = 3
    m.ORDER_TYPE_BUY_STOP = 4
    m.ORDER_TYPE_SELL_STOP = 5
    m.ORDER_TYPE_BUY_STOP_LIMIT = 6
    m.ORDER_TYPE_SELL_STOP_LIMIT = 7
    m.ORDER_TIME_GTC = 0
    m.ORDER_FILLING_IOC = 1
    m.ORDER_FILLING_FOK = 0
    m.TRADE_RETCODE_DONE = 10009
    m.initialize.return_value = True
    m.login.return_value = True
    m.account_info.return_value = SimpleNamespace(login=account_login)
    m.symbol_info_tick.return_value = SimpleNamespace(bid=1.1000, ask=1.1002)
    m.positions_get.return_value = [
        SimpleNamespace(ticket=7, symbol="EURUSD", type=0, volume=0.1),
    ]

    def order_send(request):
        # Record whether the terminal lock was held at the moment of sending.
        calls.append(("order_send", mt5_sync._terminal_lock.locked(), dict(request)))
        return SimpleNamespace(retcode=10009, order=42, comment="done")

    m.order_send.side_effect = order_send
    return m


@pytest.fixture
def mt5_account(client, auth_headers) -> int:
    resp = client.post("/api/accounts/", json={
        "name": "MT5 live",
        "initial_balance": 1000.0,
        "mt5_login": 12345,
        "mt5_password": "pw",
        "mt5_server": "Broker-Live",
    }, headers=auth_headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


@pytest.fixture
def fake_mt5(monkeypatch):
    calls: list = []
    m = _fake_mt5(12345, calls)
    monkeypatch.setitem(sys.modules, "MetaTrader5", m)
    return m, calls


def _order(client, headers, account_id, **extra):
    body = {"account_id": account_id, "symbol": "EURUSD", "order_type": "buy", "volume": 0.1}
    body.update(extra)
    return client.post("/api/trading/order", json=body, headers=headers)


def test_order_send_runs_under_terminal_lock(client, auth_headers, mt5_account, fake_mt5):
    m, calls = fake_mt5
    resp = _order(client, auth_headers, mt5_account)
    assert resp.status_code == 200, resp.text
    assert resp.json()["ticket"] == 42
    assert calls and calls[0][0] == "order_send"
    assert calls[0][1] is True, "order_send must run while _terminal_lock is held"
    assert not mt5_sync._terminal_lock.locked(), "lock must be released after the request"
    m.login.assert_called_once()
    m.account_info.assert_called()  # identity verified before sending


def test_order_refused_when_terminal_is_on_wrong_account(client, auth_headers, mt5_account, monkeypatch):
    calls: list = []
    m = _fake_mt5(99999, calls)  # login() "succeeds" but the terminal stays on another account
    monkeypatch.setitem(sys.modules, "MetaTrader5", m)
    resp = _order(client, auth_headers, mt5_account)
    assert resp.status_code == 503, resp.text
    m.order_send.assert_not_called()
    assert not mt5_sync._terminal_lock.locked()


def test_close_position_verifies_account_and_holds_lock(client, auth_headers, mt5_account, fake_mt5):
    m, calls = fake_mt5
    resp = client.delete(f"/api/trading/position/7?account_id={mt5_account}", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert calls and calls[0][1] is True
    assert not mt5_sync._terminal_lock.locked()


def test_cancel_order_refused_on_wrong_account(client, auth_headers, mt5_account, monkeypatch):
    calls: list = []
    m = _fake_mt5(99999, calls)
    monkeypatch.setitem(sys.modules, "MetaTrader5", m)
    resp = client.delete(f"/api/trading/order/7?account_id={mt5_account}", headers=auth_headers)
    assert resp.status_code == 503, resp.text
    m.order_send.assert_not_called()
    assert not mt5_sync._terminal_lock.locked()


def test_lock_released_when_login_fails(client, auth_headers, mt5_account, fake_mt5):
    m, calls = fake_mt5
    m.login.return_value = False
    resp = _order(client, auth_headers, mt5_account)
    assert resp.status_code == 400, resp.text
    assert not mt5_sync._terminal_lock.locked()
    m.order_send.assert_not_called()


@pytest.mark.parametrize("bad", [
    {"volume": 0},
    {"volume": -1},
    {"volume": 1_000_000},
    {"deviation": -1},
    {"deviation": 100_000},
    {"comment": "x" * 500},
    {"sl": -5},
    {"symbol": "X" * 100},
])
def test_order_request_bounds(client, auth_headers, mt5_account, fake_mt5, bad):
    m, calls = fake_mt5
    resp = _order(client, auth_headers, mt5_account, **bad)
    assert resp.status_code == 422, resp.text
    m.order_send.assert_not_called()


def test_other_users_account_is_not_reachable(client, auth_headers, mt5_account, fake_mt5):
    """Ownership check unchanged by the refactor: a foreign account id is a 404."""
    client.post("/api/auth/register", json={
        "email": "other@test.com", "username": "other", "password": "secret123",
    })
    r = client.post("/api/auth/login", json={"username": "other", "password": "secret123"})
    other_headers = {"Authorization": f"Bearer {r.cookies['access_token']}"}
    resp = _order(client, other_headers, mt5_account)
    assert resp.status_code == 404
    fake_mt5[0].order_send.assert_not_called()
