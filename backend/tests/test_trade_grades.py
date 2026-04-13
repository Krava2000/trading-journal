"""Tests for auto trade grades (confluence combo grading in analytics)."""

import pytest

TRADE_BASE = {
    "symbol": "EURUSD",
    "direction": "buy",
    "entry_price": 1.1000,
    "exit_price": 1.1050,
    "lots": 0.1,
    "open_time": "2026-01-15T10:00:00",
    "close_time": "2026-01-15T12:00:00",
    "status": "closed",
}


def _create_confluence(client, auth_headers, name, color="#3B82F6"):
    resp = client.post(
        "/api/confluences/",
        json={"name": name, "color": color},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    return resp.json()


def _create_trade(client, auth_headers, account_id, profit_loss, confluence_ids=None):
    payload = {
        **TRADE_BASE,
        "account_id": account_id,
        "profit_loss": profit_loss,
    }
    if confluence_ids is not None:
        payload["confluence_ids"] = confluence_ids
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


def test_grades_returned_in_analytics(client, auth_headers, account):
    """Two combos with 6+ trades each; the one with higher PF gets A+."""
    conf_a = _create_confluence(client, auth_headers, "FVG")
    conf_b = _create_confluence(client, auth_headers, "OrderBlock", "#EF4444")

    # Combo A: 5 wins (+100) and 1 loss (-50) -> PF = 500/50 = 10.0
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], 100.0, [conf_a["id"]])
    _create_trade(client, auth_headers, account["id"], -50.0, [conf_a["id"]])

    # Combo B: 3 wins (+80) and 3 losses (-90) -> PF = 240/270 = 0.89
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 80.0, [conf_b["id"]])
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], -90.0, [conf_b["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()

    grades = data["trade_grades"]
    assert len(grades) == 2

    # First entry (sorted by PF desc) should be FVG with A+
    best = grades[0]
    assert best["combo"] == "FVG"
    assert best["grade"] == "A+"
    assert best["count"] == 6
    assert best["wins"] == 5
    assert best["losses"] == 1
    assert best["profit_factor"] == 10.0

    # Check all expected fields exist on second entry
    second = grades[1]
    assert second["combo"] == "OrderBlock"
    assert second["grade"] in ("A", "B", "C")
    for key in ("count", "wins", "losses", "win_rate", "total_pnl", "avg_pnl", "profit_factor"):
        assert key in second


def test_grades_require_min_5_trades(client, auth_headers, account):
    """Combos with fewer than 5 trades should not appear in grades."""
    conf = _create_confluence(client, auth_headers, "BOS")

    for _ in range(4):
        _create_trade(client, auth_headers, account["id"], 100.0, [conf["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["trade_grades"] == []


def test_untagged_trades_excluded(client, auth_headers, account):
    """Trades without confluences should not produce any grade entries."""
    for _ in range(6):
        _create_trade(client, auth_headers, account["id"], 100.0)

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["trade_grades"] == []


def test_combo_treated_differently_from_single(client, auth_headers, account):
    """[FVG] and [FVG + OrderBlock] are separate combos."""
    conf_fvg = _create_confluence(client, auth_headers, "FVG")
    conf_ob = _create_confluence(client, auth_headers, "OrderBlock", "#EF4444")

    # 5 trades with only FVG
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], 100.0, [conf_fvg["id"]])

    # 5 trades with FVG + OrderBlock
    for _ in range(5):
        _create_trade(
            client, auth_headers, account["id"], 80.0,
            [conf_fvg["id"], conf_ob["id"]],
        )

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200

    grades = resp.json()["trade_grades"]
    assert len(grades) == 2

    combos = {g["combo"] for g in grades}
    assert "FVG" in combos
    assert "FVG + OrderBlock" in combos
