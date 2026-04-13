"""Tests for auto trade grades (threshold-based: A+ PF>=1.5 #1, A PF>=1.5, B PF 1.0-1.5, C PF<1.0)."""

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


def test_threshold_grading(client, auth_headers, account):
    """A+ = #1 with PF>=1.5, A = PF>=1.5, B = PF 1.0-1.5, C = PF<1.0."""
    good = _create_confluence(client, auth_headers, "GoodSetup")
    ok = _create_confluence(client, auth_headers, "OkSetup")
    bad = _create_confluence(client, auth_headers, "BadSetup")

    # GoodSetup: 3 wins, 0 losses → PF 99 → A+
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 100.0, [good["id"]])

    # OkSetup: 2 wins, 2 losses → PF = 100/80 = 1.25 → B
    for _ in range(2):
        _create_trade(client, auth_headers, account["id"], 50.0, [ok["id"]])
    for _ in range(2):
        _create_trade(client, auth_headers, account["id"], -40.0, [ok["id"]])
    _create_trade(client, auth_headers, account["id"], -1.0, [ok["id"]])

    # BadSetup: 1 win, 2 losses → PF < 1.0 → C
    _create_trade(client, auth_headers, account["id"], 30.0, [bad["id"]])
    _create_trade(client, auth_headers, account["id"], -50.0, [bad["id"]])
    _create_trade(client, auth_headers, account["id"], -40.0, [bad["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.status_code == 200
    grades = resp.json()["trade_grades"]

    grade_map = {g["combo"]: g["grade"] for g in grades}
    assert grade_map["GoodSetup"] == "A+"
    assert grade_map["OkSetup"] == "B"
    assert grade_map["BadSetup"] == "C"


def test_all_profitable_no_c(client, auth_headers, account):
    """When all setups have PF >= 1.0, no C grades should appear."""
    s1 = _create_confluence(client, auth_headers, "Setup1")
    s2 = _create_confluence(client, auth_headers, "Setup2")

    # Both profitable with PF > 1.5
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 100.0, [s1["id"]])
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 80.0, [s2["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    c_grades = [g for g in grades if g["grade"] == "C"]
    assert len(c_grades) == 0


def test_individual_and_combo_both_graded(client, auth_headers, account):
    """Individual setups AND combos both appear in grades."""
    fvg = _create_confluence(client, auth_headers, "FVG")
    ob = _create_confluence(client, auth_headers, "OrderBlock")

    # 3 trades with FVG only
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 100.0, [fvg["id"]])

    # 3 trades with FVG + OrderBlock combo
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 200.0, [fvg["id"], ob["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    combos = {g["combo"] for g in grades}

    assert "FVG" in combos          # FVG counted across all 6 trades
    assert "OrderBlock" in combos   # OrderBlock counted in 3 combo trades
    assert "FVG + OrderBlock" in combos  # combo entry

    fvg_grade = next(g for g in grades if g["combo"] == "FVG")
    assert fvg_grade["count"] == 6  # 3 solo + 3 combo


def test_require_min_3_trades(client, auth_headers, account):
    """Setups with fewer than 3 trades don't appear."""
    conf = _create_confluence(client, auth_headers, "TooFew")
    for _ in range(2):
        _create_trade(client, auth_headers, account["id"], 100.0, [conf["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.json()["trade_grades"] == []


def test_untagged_excluded(client, auth_headers, account):
    """Trades without confluences produce no grades."""
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], 100.0)

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    assert resp.json()["trade_grades"] == []


def test_pf_no_losses_is_high(client, auth_headers, account):
    """100% win rate → PF 99, qualifies for A+."""
    conf = _create_confluence(client, auth_headers, "Perfect")
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 100.0, [conf["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    assert len(grades) == 1
    assert grades[0]["profit_factor"] == 99.0
    assert grades[0]["grade"] == "A+"
