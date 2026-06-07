"""Characterization tests for /trades/analytics sections that the other suites
don't cover (discipline by_emotion/by_session, streaks drawdown/R-distribution/
current, cancel_stats incl. avg_daily, missed_stats, confluence_stats, avg_rr,
daily_pnl/today/week).

These exist to guard the get_analytics decomposition refactor: the endpoint's
output for these sections must stay byte-identical when the monolith is split
into helpers. test_analytics_deep + test_trade_grades + test_account_timezone
already lock the core stats / by_symbol / equity / time / grades / TZ buckets.
"""
import pytest


def _mk(account_id, **over):
    base = {
        "account_id": account_id, "symbol": "EURUSD", "direction": "buy",
        "entry_price": 1.10, "exit_price": 1.11, "lots": 1.0, "profit_loss": 100.0,
        "status": "closed", "open_time": "2026-03-06T10:00:00",
        "close_time": "2026-03-06T12:00:00",
    }
    base.update(over)
    return base


def _seed(client, headers, rows):
    ids = []
    for r in rows:
        resp = client.post("/api/trades/", json=r, headers=headers)
        assert resp.status_code == 201, resp.text
        ids.append(resp.json()["id"])
    return ids


def _conf(client, headers, name, color="#3B82F6"):
    resp = client.post("/api/confluences/", json={"name": name, "color": color}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_char_discipline_emotion_and_session(client, auth_headers, account):
    aid = account["id"]
    _seed(client, auth_headers, [
        _mk(aid, profit_loss=300.0, emotion="calm", open_time="2026-03-06T09:00:00"),  # morning
        _mk(aid, profit_loss=100.0, emotion="calm", open_time="2026-03-06T10:00:00"),  # morning
        _mk(aid, profit_loss=-250.0, emotion="fomo", open_time="2026-03-06T14:00:00"),  # day
        _mk(aid, profit_loss=-200.0, emotion="fomo", open_time="2026-03-06T15:00:00"),  # day
        _mk(aid, profit_loss=150.0, emotion="calm", open_time="2026-03-06T20:00:00"),  # evening
        _mk(aid, profit_loss=500.0, emotion="calm", open_time="2026-03-06T21:00:00"),  # evening
    ])
    d = client.get("/api/trades/analytics", headers=auth_headers).json()["discipline"]

    emo = {e["emotion"]: e for e in d["by_emotion"]}
    assert set(emo) == {"calm", "fomo"}
    assert emo["calm"]["count"] == 4
    assert emo["calm"]["total_pnl"] == pytest.approx(1050.0)
    assert emo["fomo"]["total_pnl"] == pytest.approx(-450.0)
    assert d["by_emotion"][0]["emotion"] == "calm"   # sorted by total_pnl desc

    sess = {s["session"]: s for s in d["by_session"]}
    assert sess["morning"]["count"] == 2
    assert sess["day"]["count"] == 2
    assert sess["evening"]["count"] == 2
    assert sess["day"]["total_pnl"] == pytest.approx(-450.0)


def test_char_streaks_drawdown_and_r(client, auth_headers, account):
    aid = account["id"]
    _seed(client, auth_headers, [
        _mk(aid, entry_price=100.0, stop_loss=90.0, exit_price=120.0, profit_loss=200.0,
            open_time="2026-03-06T09:00:00", close_time="2026-03-06T10:00:00"),   # R = +2.0
        _mk(aid, entry_price=100.0, stop_loss=90.0, exit_price=85.0, profit_loss=-150.0,
            open_time="2026-03-06T11:00:00", close_time="2026-03-06T12:00:00"),   # R = -1.5, last → loss
    ])
    s = client.get("/api/trades/analytics", headers=auth_headers).json()["streaks"]
    assert s is not None
    assert s["max_drawdown_pct"] > 0
    assert s["avg_r"] == pytest.approx(0.25, abs=0.01)   # (2.0 + -1.5) / 2
    assert s["current_streak"] == 1
    assert s["is_current_win"] is False
    rd = {b["label"]: b["count"] for b in s["r_distribution"]}
    assert rd[">2R"] == 1
    assert rd["-2R~-1R"] == 1
    assert sum(rd.values()) == 2
    assert len(s["drawdown_series"]) == 2


def test_char_avg_rr(client, auth_headers, account):
    """Top-level avg_rr = mean of |TP-entry| / |entry-SL| over trades that have
    both a take_profit and a stop_loss. Distinct from streaks.avg_r (which uses
    the realized exit price)."""
    aid = account["id"]
    _seed(client, auth_headers, [
        _mk(aid, entry_price=100.0, stop_loss=90.0, take_profit=120.0, exit_price=110.0, profit_loss=100.0),  # 20/10 = 2.0
        _mk(aid, entry_price=100.0, stop_loss=90.0, take_profit=130.0, exit_price=110.0, profit_loss=100.0),  # 30/10 = 3.0
    ])
    a = client.get("/api/trades/analytics", headers=auth_headers).json()
    assert a["avg_rr"] == pytest.approx(2.5, abs=0.01)   # (2.0 + 3.0) / 2


def test_char_cancel_stats(client, auth_headers, account):
    """cancel_pct is overall; avg_daily_cancel_pct is the mean of each day's
    cancel %. Day 1: 1 cancelled order alone (100%). Day 2: 2 closed, 0 cancels
    (0%). Overall = 1/3 = 33.3; per-day average = (100+0)/2 = 50.0 — distinct,
    so it locks the per-day grouping the refactor's one changed line touched."""
    aid = account["id"]
    _seed(client, auth_headers, [
        _mk(aid, status="cancelled", profit_loss=None, exit_price=None, open_time="2026-03-06T10:00:00"),
        _mk(aid, profit_loss=100.0, open_time="2026-03-07T10:00:00"),
        _mk(aid, profit_loss=200.0, open_time="2026-03-07T11:00:00"),
    ])
    cs = client.get("/api/trades/analytics", headers=auth_headers).json()["cancel_stats"]
    assert cs["cancel_pct"] == pytest.approx(33.3, abs=0.1)
    assert cs["avg_daily_cancel_pct"] == pytest.approx(50.0, abs=0.1)


def test_char_confluence_stats(client, auth_headers, account):
    """Section-5 confluence_stats (a GROUP BY confluence aggregate) is distinct
    from trade_grades' combo enumeration — lock it independently, incl. the
    all-wins PF=99 sentinel."""
    aid = account["id"]
    ob = _conf(client, auth_headers, "OB")
    bos = _conf(client, auth_headers, "BOS")
    _seed(client, auth_headers, [
        _mk(aid, profit_loss=100.0, confluence_ids=[ob["id"]]),
        _mk(aid, profit_loss=100.0, confluence_ids=[ob["id"]]),
        _mk(aid, profit_loss=100.0, confluence_ids=[ob["id"]]),   # OB: 3 wins, no loss → PF 99
        _mk(aid, profit_loss=100.0, confluence_ids=[bos["id"]]),
        _mk(aid, profit_loss=-50.0, confluence_ids=[bos["id"]]),  # BOS: 1 win 1 loss → PF 2.0
    ])
    cs = {c["confluence_name"]: c for c in client.get("/api/trades/analytics", headers=auth_headers).json()["confluence_stats"]}
    assert cs["OB"]["count"] == 3
    assert cs["OB"]["win_rate"] == 100.0
    assert cs["OB"]["total_pnl"] == pytest.approx(300.0)
    assert cs["OB"]["profit_factor"] == 99.0   # all-wins sentinel
    assert cs["BOS"]["win_rate"] == 50.0
    assert cs["BOS"]["total_pnl"] == pytest.approx(50.0)
    assert cs["BOS"]["profit_factor"] == pytest.approx(2.0)   # 100 / 50


def test_char_daily_pnl_and_today_week_shape(client, auth_headers, account):
    """daily_pnl groups closed trades by close-date (mm/dd/yy); today_stats /
    week_stats are unpacked from _time_series_aggregates with a {pnl,count} shape."""
    aid = account["id"]
    _seed(client, auth_headers, [
        _mk(aid, profit_loss=100.0, open_time="2026-03-06T10:00:00", close_time="2026-03-06T12:00:00"),
        _mk(aid, profit_loss=50.0,  open_time="2026-03-06T13:00:00", close_time="2026-03-06T14:00:00"),
        _mk(aid, profit_loss=200.0, open_time="2026-03-07T10:00:00", close_time="2026-03-07T12:00:00"),
    ])
    a = client.get("/api/trades/analytics", headers=auth_headers).json()
    daily = {d["date"]: d["pnl"] for d in a["daily_pnl"]}
    assert daily.get("03/06/26") == pytest.approx(150.0)   # 100 + 50
    assert daily.get("03/07/26") == pytest.approx(200.0)
    assert set(a["today_stats"].keys()) == {"pnl", "count"}
    assert set(a["week_stats"].keys()) == {"pnl", "count"}


def test_char_missed_stats(client, auth_headers, account):
    """missed_stats over the 3 outcome classes (worked/lost/stalled) + by_setup
    via a confluence on a missed trade."""
    aid = account["id"]
    fvg = _conf(client, auth_headers, "FVG")
    ids = _seed(client, auth_headers, [
        _mk(aid, profit_loss=100.0, confluence_ids=[fvg["id"]]),
        _mk(aid, profit_loss=200.0),
        _mk(aid, profit_loss=300.0),
    ])
    for tid, oc in [(ids[0], "d"), (ids[1], "b"), (ids[2], "a")]:  # d→worked, b→lost, a→stalled
        resp = client.patch(f"/api/trades/{tid}", json={"is_missed": True, "missed_outcome": oc}, headers=auth_headers)
        assert resp.status_code == 200, resp.text
    ms = client.get("/api/trades/analytics", headers=auth_headers).json()["missed_stats"]
    assert ms["total_missed"] == 3
    assert ms["by_outcome"]["d"] == 1 and ms["by_outcome"]["b"] == 1 and ms["by_outcome"]["a"] == 1
    assert ms["summary"]["worked"] == 1
    assert ms["summary"]["lost"] == 1
    assert ms["summary"]["stalled"] == 1
    setups = {s["setup"]: s for s in ms["by_setup"]}
    assert "FVG" in setups
    assert setups["FVG"]["worked"] == 1   # the 'd' trade carried FVG
