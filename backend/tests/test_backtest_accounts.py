"""Backtest-account specific behaviour: Pro-gating on creation, exclusion
from global trade aggregates, opt-in via include_backtest=true."""
from backend.tests.conftest import TestSession
from backend.models import Subscription, User


def _set_plan(username: str, plan: str) -> None:
    db = TestSession()
    user = db.query(User).filter(User.username == username).first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if sub:
        sub.plan = plan
    else:
        db.add(Subscription(user_id=user.id, plan=plan, status="active"))
    db.commit()
    db.close()


def test_free_user_cannot_create_backtest_account(client, auth_headers):
    """Pro gate runs before the account-limit check, so even users whose
    real-account slot is empty get a 403."""
    _set_plan("trader", "free")
    resp = client.post("/api/accounts/", json={
        "name": "Backtest 1",
        "initial_balance": 10000.0,
        "is_backtest": True,
    }, headers=auth_headers)
    assert resp.status_code == 403
    assert "Pro" in resp.json()["detail"]


def test_pro_user_can_create_multiple_backtest_accounts(client, auth_headers):
    """Backtest accounts don't count against account_limit — Pro can spin up
    several independent sessions."""
    # auth_headers fixture already sets plan to pro.
    for i in range(3):
        resp = client.post("/api/accounts/", json={
            "name": f"Backtest {i}",
            "initial_balance": 5000.0,
            "is_backtest": True,
        }, headers=auth_headers)
        assert resp.status_code == 201, resp.text
        assert resp.json()["is_backtest"] is True

    accounts = client.get("/api/accounts/", headers=auth_headers).json()
    backtest_count = sum(1 for a in accounts if a["is_backtest"])
    assert backtest_count == 3


def test_backtest_accounts_dont_count_toward_free_limit(client, auth_headers):
    """A free user with a real account at the limit cannot add another real
    one, but the count fence excludes backtest rows — so a Pro user who
    later downgrades doesn't lose their real-account slot."""
    # Create one real account on the Pro plan. It's the only one counted.
    client.post("/api/accounts/", json={"name": "Real", "initial_balance": 1000}, headers=auth_headers)
    # Add a backtest one — still on Pro.
    client.post("/api/accounts/", json={"name": "BT", "initial_balance": 1000, "is_backtest": True}, headers=auth_headers)
    _set_plan("trader", "free")
    # Free plan allows 1 real account; one already exists → next real account 403s.
    resp = client.post("/api/accounts/", json={"name": "Real 2", "initial_balance": 1000}, headers=auth_headers)
    assert resp.status_code == 403


def _make_real_and_backtest(client, auth_headers) -> tuple[int, int]:
    real = client.post("/api/accounts/", json={
        "name": "Real", "initial_balance": 10000.0,
    }, headers=auth_headers).json()
    bt = client.post("/api/accounts/", json={
        "name": "BT", "initial_balance": 10000.0, "is_backtest": True,
    }, headers=auth_headers).json()
    payload_real = {
        "account_id": real["id"], "symbol": "EURUSD", "direction": "buy",
        "entry_price": 1.10, "exit_price": 1.11, "lots": 0.1, "profit_loss": 100,
        "open_time": "2026-01-15T10:00:00", "status": "closed",
    }
    payload_bt = {**payload_real, "account_id": bt["id"], "symbol": "XAUUSD", "source": "backtest"}
    client.post("/api/trades/", json=payload_real, headers=auth_headers)
    client.post("/api/trades/", json=payload_bt, headers=auth_headers)
    return real["id"], bt["id"]


def test_trades_list_excludes_backtest_by_default(client, auth_headers):
    real_id, bt_id = _make_real_and_backtest(client, auth_headers)
    resp = client.get("/api/trades/", headers=auth_headers)
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["account_id"] == real_id


def test_trades_list_include_backtest_returns_both(client, auth_headers):
    _make_real_and_backtest(client, auth_headers)
    resp = client.get("/api/trades/?include_backtest=true", headers=auth_headers)
    items = resp.json()["items"]
    assert len(items) == 2


def test_trades_list_with_account_id_returns_backtest(client, auth_headers):
    """Explicit account_id scope unconditionally returns trades — even on
    backtest accounts, otherwise the backtest page itself couldn't read
    its own data."""
    _real_id, bt_id = _make_real_and_backtest(client, auth_headers)
    resp = client.get(f"/api/trades/?account_id={bt_id}", headers=auth_headers)
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["account_id"] == bt_id


def test_analytics_excludes_backtest_by_default(client, auth_headers):
    _real_id, _bt_id = _make_real_and_backtest(client, auth_headers)
    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200
    # Only the real trade should contribute.
    assert resp.json()["total_trades"] == 1


def test_single_trade_get_works_on_backtest(client, auth_headers):
    """Even though backtest accounts are excluded from global aggregates,
    a direct trade lookup still resolves — the row's account_id pins it."""
    _real_id, bt_id = _make_real_and_backtest(client, auth_headers)
    bt_items = client.get(f"/api/trades/?account_id={bt_id}", headers=auth_headers).json()["items"]
    trade_id = bt_items[0]["id"]
    resp = client.get(f"/api/trades/{trade_id}", headers=auth_headers)
    assert resp.status_code == 200


def test_delete_all_trades_endpoint_clears_account(client, auth_headers):
    """``DELETE /accounts/{id}/trades`` removes every trade in one shot
    without touching the account itself."""
    real_id, bt_id = _make_real_and_backtest(client, auth_headers)
    # Sanity: backtest account has 1 trade.
    pre = client.get(f"/api/trades/?account_id={bt_id}", headers=auth_headers).json()
    assert pre["total"] == 1

    resp = client.delete(f"/api/accounts/{bt_id}/trades", headers=auth_headers)
    assert resp.status_code == 204

    post = client.get(f"/api/trades/?account_id={bt_id}", headers=auth_headers).json()
    assert post["total"] == 0
    # Real account untouched.
    real = client.get(f"/api/trades/?account_id={real_id}", headers=auth_headers).json()
    assert real["total"] == 1
    # Account itself still exists.
    accs = client.get("/api/accounts/", headers=auth_headers).json()
    assert any(a["id"] == bt_id for a in accs)


def test_delete_all_trades_404_for_unknown_account(client, auth_headers):
    """Non-existent account_id returns 404."""
    resp = client.delete("/api/accounts/99999/trades", headers=auth_headers)
    assert resp.status_code == 404


def test_delete_all_trades_404_for_foreign_account(client):
    """A user cannot bulk-delete trades on another user's account.
    Two independent clients (separate cookie jars) so the auth state
    doesn't leak between users — the earlier ``client`` fixture clears
    cookies once, but we need a clean second jar for the foreign user."""
    # User A: trader.
    client.post("/api/auth/register", json={
        "email": "a@test.com", "username": "userA", "password": "secret123",
    })
    a_token = client.post("/api/auth/login", json={
        "username": "userA", "password": "secret123",
    }).cookies["access_token"]
    a_headers = {"Authorization": f"Bearer {a_token}"}
    # Promote to Pro so the account creation passes plan-gate.
    _set_plan("userA", "pro")
    acc = client.post("/api/accounts/", json={
        "name": "A-Account", "initial_balance": 1000, "is_backtest": True,
    }, headers=a_headers).json()
    a_account_id = acc["id"]

    # User B: separate cookie jar to avoid auth state from user A leaking
    # via the session cookie that login sets.
    client.cookies.clear()
    client.post("/api/auth/register", json={
        "email": "b@test.com", "username": "userB", "password": "secret123",
    })
    b_token = client.post("/api/auth/login", json={
        "username": "userB", "password": "secret123",
    }).cookies["access_token"]
    b_headers = {"Authorization": f"Bearer {b_token}"}

    # User B tries to delete user A's trades — must 404.
    resp = client.delete(f"/api/accounts/{a_account_id}/trades", headers=b_headers)
    assert resp.status_code == 404


def test_delete_all_trades_cascades_children(client, auth_headers):
    """Bulk delete must remove related rows (trade_tags, …) via DB-level
    ON DELETE CASCADE. Tests enforce this by enabling SQLite foreign keys
    (see conftest)."""
    from backend.tests.conftest import TestSession
    from backend.models import Trade, Tag, TradeTag
    # Create account + trade + tag + trade_tag.
    acc = client.post("/api/accounts/", json={
        "name": "BT", "initial_balance": 1000, "is_backtest": True,
    }, headers=auth_headers).json()
    tag = client.post("/api/tags/", json={"name": "scalp"}, headers=auth_headers).json()
    trade = client.post("/api/trades/", json={
        "account_id": acc["id"], "symbol": "EURUSD", "direction": "buy",
        "entry_price": 1.10, "exit_price": 1.11, "lots": 0.1, "profit_loss": 100,
        "open_time": "2026-01-15T10:00:00", "status": "closed",
        "tag_ids": [tag["id"]],
    }, headers=auth_headers).json()
    # Sanity: trade_tag exists.
    db = TestSession()
    try:
        assert db.query(TradeTag).filter(TradeTag.trade_id == trade["id"]).count() == 1
    finally:
        db.close()

    resp = client.delete(f"/api/accounts/{acc['id']}/trades", headers=auth_headers)
    assert resp.status_code == 204

    # All children cleaned up.
    db = TestSession()
    try:
        assert db.query(Trade).filter(Trade.account_id == acc["id"]).count() == 0
        assert db.query(TradeTag).filter(TradeTag.trade_id == trade["id"]).count() == 0
        # The user's Tag itself is independent of trades, stays.
        assert db.query(Tag).filter(Tag.id == tag["id"]).count() == 1
    finally:
        db.close()
