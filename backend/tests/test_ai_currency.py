"""The AI prompts say amounts are in the user's currency — make that true for
mixed-currency accounts (pinned rates: 1 USD = 7 CNY)."""
from types import SimpleNamespace
from unittest.mock import patch

from backend.models import User
from backend.routers import ai_analysis, ai_mentor
from backend.routers.ai_analysis import _collect_diary_data, _collect_stats
from backend.tests.conftest import TestSession


def _acc(client, headers, name, currency):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": 0, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00", **over,
    }
    assert client.post("/api/trades/", json=body, headers=headers).status_code == 201


def _me(db):
    return db.query(User).filter(User.username == "trader").first()


def test_stats_convert_mixed_accounts_into_the_users_currency(client, auth_headers):
    usd = _acc(client, auth_headers, "Dollars", "USD")
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    for _ in range(3):
        _trade(client, auth_headers, usd, 100.0)                    # 3 × 100 USD
    for _ in range(2):
        _trade(client, auth_headers, cny, 700.0, commission=-70.0)  # 2 × 630 CNY net = 2 × 90 USD
    db = TestSession()
    try:
        stats = _collect_stats(_me(db), db, account_ids=[usd, cny])
        assert stats["total_pnl"] == 480
        assert stats["by_symbol"]["EURUSD"]["pnl"] == 480
        assert sum(d["pnl"] for d in stats["by_day_of_week"].values()) == 480
        assert stats["commission_total"] == -20

        me = _me(db)
        me.base_currency = "CNY"
        db.commit()
        stats = _collect_stats(_me(db), db, account_ids=[usd, cny])
        assert stats["total_pnl"] == 3360
        assert stats["commission_total"] == -140
    finally:
        db.close()


def test_diary_trade_pnl_in_the_users_currency(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    for i in range(5):
        _trade(client, auth_headers, cny, 700.0, notes=f"Followed the plan on setup number {i}")
    db = TestSession()
    try:
        data = _collect_diary_data(_me(db), db, account_ids=[cny])
    finally:
        db.close()
    assert [n["pnl"] for n in data["trade_notes"]] == [100.0] * 5


def _capture():
    captured: dict = {}

    def factory(*args, **kwargs):
        def create(**kw):
            captured.update(kw)
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="Insight.")], stop_reason="end_turn",
            )
        return SimpleNamespace(messages=SimpleNamespace(create=create))

    return captured, factory


def test_prompts_name_the_yuan_with_its_symbol():
    captured, factory = _capture()
    with patch("anthropic.Anthropic", factory):
        ai_analysis._call_haiku({"total_trades": 5}, "en", "CNY")
    assert "CNY (¥)" in captured["system"]

    captured, factory = _capture()
    with patch("anthropic.Anthropic", factory):
        ai_mentor._call_haiku_mentor("stats", "Why?", "en", "CNY")
    assert "CNY (¥)" in captured["system"]
