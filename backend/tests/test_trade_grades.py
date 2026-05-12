"""Tests for auto trade grades.

Grading rules:
- A+: single best setup. Requires >= 5 trades AND PF >= 1.5. Picked by a 60/40
  rank-blend of total_pnl and profit_factor (PnL primary, PF as quality check).
- A: any other setup with PF >= 1.5 (no trade minimum beyond the general 3).
- B: PF 1.0-1.5.
- C: PF < 1.0.
"""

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
    """A+ = single best with 5+ trades & PF>=1.5, A = PF>=1.5, B = PF 1.0-1.5, C = PF<1.0."""
    good = _create_confluence(client, auth_headers, "GoodSetup")
    ok = _create_confluence(client, auth_headers, "OkSetup")
    bad = _create_confluence(client, auth_headers, "BadSetup")

    # GoodSetup: 5 wins, 0 losses → PF 99, count >= 5 → A+
    for _ in range(5):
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


def test_pf_no_losses_alone_is_not_enough_for_a_plus(client, auth_headers, account):
    """A 3-trade no-loss fluke caps at PF 99 but doesn't qualify for A+ — the
    minimum-trades gate exists precisely to keep the "best setup" callout from
    crowning small-sample flukes. It still shows in the table as grade A."""
    conf = _create_confluence(client, auth_headers, "Perfect")
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], 100.0, [conf["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    assert len(grades) == 1
    assert grades[0]["profit_factor"] == 99.0
    assert grades[0]["count"] == 3
    assert grades[0]["grade"] == "A"  # not A+ — too few trades


def test_a_plus_min_5_trades(client, auth_headers, account):
    """4 trades isn't enough for A+; bumping to 5 promotes it."""
    conf = _create_confluence(client, auth_headers, "Borderline")
    # 4 trades — should be A, not A+
    for _ in range(4):
        _create_trade(client, auth_headers, account["id"], 100.0, [conf["id"]])
    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    assert grades[0]["grade"] == "A"

    # Add one more → 5 trades, now A+
    _create_trade(client, auth_headers, account["id"], 100.0, [conf["id"]])
    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    assert grades[0]["count"] == 5
    assert grades[0]["grade"] == "A+"


def test_a_plus_picks_higher_pnl_not_higher_pf(client, auth_headers, account):
    """The bug Vlad hit: a 5-trade fluke with PF 99 and small total_pnl was
    beating proven setups with lower PF but huge total_pnl. The 60/40 blend
    should now pick the high-PnL setup as A+ even when its PF is lower."""
    fluke = _create_confluence(client, auth_headers, "Fluke")
    workhorse = _create_confluence(client, auth_headers, "Workhorse")

    # Fluke: 5 perfect wins of $100 each → PF 99, total $500
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], 100.0, [fluke["id"]])

    # Workhorse: 20 trades, 15 wins of $400 + 5 losses of $200 each → PF = 6000/1000 = 6.0, total $5000
    for _ in range(15):
        _create_trade(client, auth_headers, account["id"], 400.0, [workhorse["id"]])
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], -200.0, [workhorse["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = {g["combo"]: g for g in resp.json()["trade_grades"]}
    assert grades["Workhorse"]["grade"] == "A+"
    assert grades["Fluke"]["grade"] == "A"


def test_display_order_within_grade_uses_composite(client, auth_headers, account):
    """Within a grade band, rows order by the 60/40 composite so high-impact
    setups float to the top — not by pure PF.

    Three setups, all PF >= 1.5 (all grade A material), constructed so:
      decoy:    huge PnL, decent PF — wins A+ by composite
      high_pnl: medium PnL, very high PF — A band, should appear above high_pf
      high_pf:  small PnL, max PF, only 4 trades — A band (no A+ for too few trades)

    PnL ranks:    decoy=0, high_pnl=1, high_pf=2
    PF ranks:     high_pf=0, high_pnl=1, decoy=2
    Composite:    decoy=0.8, high_pnl=1.0, high_pf=1.2  → that order in display.

    Pure-PF ordering (the bug) would put high_pf first in the A band because
    PF 99 > PF 9.0. The composite correctly puts high_pnl first instead."""
    high_pf = _create_confluence(client, auth_headers, "HighPF")
    high_pnl = _create_confluence(client, auth_headers, "HighPnL")
    decoy = _create_confluence(client, auth_headers, "Decoy")

    # HighPF: 4 wins of $100, no losses → PF 99, $400, count 4 (fails min-5 for A+)
    for _ in range(4):
        _create_trade(client, auth_headers, account["id"], 100.0, [high_pf["id"]])

    # HighPnL: 6 wins of $300 + 1 loss of $200 → PF 9.0, $1600, count 7
    for _ in range(6):
        _create_trade(client, auth_headers, account["id"], 300.0, [high_pnl["id"]])
    _create_trade(client, auth_headers, account["id"], -200.0, [high_pnl["id"]])

    # Decoy: 20 wins of $1000 + 5 losses of $500 → PF 8.0, $17500, count 25
    for _ in range(20):
        _create_trade(client, auth_headers, account["id"], 1000.0, [decoy["id"]])
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], -500.0, [decoy["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    rows = [g for g in grades if g["combo"] in {"HighPF", "HighPnL", "Decoy"}]

    grade_map = {g["combo"]: g["grade"] for g in rows}
    assert grade_map == {"Decoy": "A+", "HighPnL": "A", "HighPF": "A"}, grade_map

    a_band_names = [g["combo"] for g in rows if g["grade"] == "A"]
    assert a_band_names == ["HighPnL", "HighPF"], \
        f"Expected HighPnL before HighPF in A band, got {a_band_names}"


def test_a_plus_global_ranks_demote_high_pnl_singleton(client, auth_headers, account):
    """Locks in a load-bearing design choice: A+ composite ranks are computed
    over ALL setups (including non-candidates), not only A+ candidates.

    Effect: small-sample no-loss setups that fail the count gate still pollute
    the global PF ranking, pushing a high-PnL singleton's PF rank down enough
    that a high-PF combo can win A+ even when the singleton has more PnL and
    more trades.

    Scenario constructed so:
      WorkhorseSetup — 15 trades, PF 10.0, $5400 PnL
      AlphaSetup + BetaSetup — 5 trades, PF 99, $2000 PnL (high-PF combo)
      5 × FlukeSetup — 3 trades each, PF 99 (don't qualify but pollute PF rank)

    Under ranks-over-candidates (Edit 1 logic), WorkhorseSetup wins A+.
    Under the current ranks-over-all (Edit 2), the combo wins A+ because the
    flukes push WorkhorseSetup from PF rank 1 to PF rank 6.

    The flip was the surprise that prompted this test. Either logic is
    defensible on its own merits — the test exists so a future refactor
    between them is intentional, not silent."""
    workhorse = _create_confluence(client, auth_headers, "WorkhorseSetup")
    alpha = _create_confluence(client, auth_headers, "AlphaSetup")
    beta = _create_confluence(client, auth_headers, "BetaSetup")

    # WorkhorseSetup: 12 wins $500 + 3 losses $200 → 15 trades, PF 10.0, $5400
    for _ in range(12):
        _create_trade(client, auth_headers, account["id"], 500.0, [workhorse["id"]])
    for _ in range(3):
        _create_trade(client, auth_headers, account["id"], -200.0, [workhorse["id"]])

    # AlphaSetup alone & BetaSetup alone: give each real losses so their
    # singleton PFs aren't 99 (otherwise singletons would compete with the
    # combo on PF and the test outcome blurs).
    for _ in range(4):
        _create_trade(client, auth_headers, account["id"], 300.0, [alpha["id"]])
    _create_trade(client, auth_headers, account["id"], -400.0, [alpha["id"]])
    for _ in range(4):
        _create_trade(client, auth_headers, account["id"], 300.0, [beta["id"]])
    _create_trade(client, auth_headers, account["id"], -400.0, [beta["id"]])

    # AlphaSetup + BetaSetup combo: 5 wins $400 → 5 trades, PF 99, $2000
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], 400.0, [alpha["id"], beta["id"]])

    # Pollutants: enough small-sample no-loss flukes to push Workhorse's PF
    # rank from 1 (top of non-99 group) down to 6 in the global ranking.
    for i in range(5):
        fluke = _create_confluence(client, auth_headers, f"FlukeSetup{i}")
        for _ in range(3):
            _create_trade(client, auth_headers, account["id"], 100.0 - i * 15.0, [fluke["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = resp.json()["trade_grades"]
    grade_map = {g["combo"]: g["grade"] for g in grades}

    # Combo wins A+ despite WorkhorseSetup having 2.7× the PnL and 3× the
    # trades. If anyone refactors A+ to use ranks-over-candidates, this flips
    # to WorkhorseSetup = A+ and the test fires.
    assert grade_map.get("AlphaSetup + BetaSetup") == "A+", grade_map
    assert grade_map["WorkhorseSetup"] == "A", grade_map


def test_a_plus_picks_higher_pf_when_pnls_close(client, auth_headers, account):
    """When PnLs are similar, the 40% PF weight should still let the cleaner
    setup win A+. Validates that PF isn't ignored entirely."""
    clean = _create_confluence(client, auth_headers, "Clean")
    messy = _create_confluence(client, auth_headers, "Messy")

    # Clean: 5 wins of $200 → PF 99, total $1000
    for _ in range(5):
        _create_trade(client, auth_headers, account["id"], 200.0, [clean["id"]])

    # Messy: 10 trades, 6 wins of $250 + 4 losses of $125 → PF = 1500/500 = 3.0, total $1000
    for _ in range(6):
        _create_trade(client, auth_headers, account["id"], 250.0, [messy["id"]])
    for _ in range(4):
        _create_trade(client, auth_headers, account["id"], -125.0, [messy["id"]])

    resp = client.get("/api/trades/analytics", headers=auth_headers)
    grades = {g["combo"]: g for g in resp.json()["trade_grades"]}
    # Both at $1000 PnL (tied), so PF ordering decides → Clean (PF 99) wins
    assert grades["Clean"]["grade"] == "A+"
    assert grades["Messy"]["grade"] == "A"
