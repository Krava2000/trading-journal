"""Tests for the historical_refresh daemon's gating logic.

Two groups:
- DB precondition: ``_any_backtest_account_exists`` returns False on an
  empty DB and True after one is created.
- Refetch-avoidance: a restart must not re-download bars that are already
  on disk or that the source provably has nothing for (dead head ranges,
  the still-forming W1/MN1 period). Cycles here run against a tmp store
  with ``ds.fetch_native`` mocked — Dukascopy is never hit.
"""
import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from backend.tests.conftest import TestSession
from backend import historical_refresh as hr


def test_no_backtest_accounts_returns_false(client):
    # ``client`` fixture brings up the test DB + dependency override but
    # doesn't create any accounts. The check should be False.
    assert hr._any_backtest_account_exists(session_factory=TestSession) is False


def test_one_backtest_account_returns_true(client, auth_headers):
    """After creating a backtest account, the check flips to True."""
    resp = client.post("/api/accounts/", json={
        "name": "BT", "initial_balance": 1000.0, "is_backtest": True,
    }, headers=auth_headers)
    assert resp.status_code == 201
    assert hr._any_backtest_account_exists(session_factory=TestSession) is True


def test_real_accounts_only_returns_false(client, auth_headers):
    """A regular (non-backtest) account doesn't trigger the daemon."""
    resp = client.post("/api/accounts/", json={
        "name": "Real", "initial_balance": 1000.0, "is_backtest": False,
    }, headers=auth_headers)
    assert resp.status_code == 201
    assert hr._any_backtest_account_exists(session_factory=TestSession) is False


# ── Refetch-avoidance across cycles/restarts ──────────────────────────────────
# Frozen clock for all cycle tests: "today" is 2024-03-11, so the daemon's
# target window is [TARGET_START, 2024-03-10 23:59:59].
_TS = datetime(2024, 1, 1, tzinfo=timezone.utc)
_TE = datetime(2024, 3, 10, 23, 59, 59, tzinfo=timezone.utc)


def _df(rows):
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])


def _bar(t):
    return (t, 1.0, 1.0, 1.0, 1.0, 0)


_EMPTY = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])


@pytest.fixture
def refresh_store(tmp_path, monkeypatch):
    """Tmp store + a one-symbol sweep + frozen clock. No DB, no network."""
    monkeypatch.setenv("HISTORICAL_DATA_DIR", str(tmp_path))
    # Force re-read of STORAGE_DIR (captured at module load, like
    # test_historical_data does). Reload keeps module identity, so the
    # reference held by historical_refresh sees the new dir too.
    import importlib
    from backend import historical_data
    importlib.reload(historical_data)
    # The DB precondition is covered above — stub it out here.
    monkeypatch.setattr(hr, "_any_backtest_account_exists",
                        lambda session_factory=None: True)
    # One symbol so fetch-call counting is deterministic.
    monkeypatch.setattr(hr.ds, "SUPPORTED_INSTRUMENTS", {"EURUSD": object()})
    monkeypatch.setattr(hr, "TARGET_START", _TS)
    monkeypatch.setattr(hr, "_target_end", lambda: _TE)
    return tmp_path


def _counting_fetch(monkeypatch, response):
    """Patch ds.fetch_native with a stub that records (start, end) args and
    returns ``response`` (a DataFrame, or an Exception instance to raise)."""
    calls: list[tuple[datetime, datetime]] = []

    def fake(symbol, tf, start, end):
        calls.append((start, end))
        if isinstance(response, Exception):
            raise response
        return response.copy()

    monkeypatch.setattr(hr.ds, "fetch_native", fake)
    return calls


def _seed_w1_store(hd):
    """Weekly bars every Monday 2024-01-01 → 2024-03-04. The 2024-03-11 bar
    doesn't exist at the source yet (period still forming) — the store is as
    caught-up as the source allows."""
    mondays = [_TS + timedelta(weeks=i) for i in range(10)]
    hd.save_candles("EURUSD", "W1", _df([_bar(t) for t in mondays]))
    return mondays


def test_second_cycle_same_day_makes_no_refetch(refresh_store, monkeypatch):
    """A restart right after a completed cycle must not re-download the
    still-forming W1 period — the source has nothing new to give."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["W1"])
    mondays = _seed_w1_store(hd)
    # Source re-serves only the newest completed bar (already on disk).
    calls = _counting_fetch(monkeypatch, _df([_bar(mondays[-1])]))

    hr._run_cycle()
    assert len(calls) == 1          # first boot may re-check the tail once
    calls.clear()
    hr._run_cycle()                 # simulated restart, same day
    assert calls == []


def test_dead_head_range_probed_once_not_every_cycle(refresh_store, monkeypatch):
    """A head range the source has nothing for (e.g. index holiday before
    the first bar) is probed once, then remembered — not re-fetched forever."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["H1"])
    lo = datetime(2024, 1, 4, tzinfo=timezone.utc)
    hd.save_candles("EURUSD", "H1", _df([
        _bar(lo), _bar(datetime(2024, 3, 10, 23, tzinfo=timezone.utc)),
    ]))
    calls = _counting_fetch(monkeypatch, _EMPTY)

    hr._run_cycle()
    assert calls == [(_TS, lo)]     # the head is probed once...
    calls.clear()
    hr._run_cycle()
    assert calls == []              # ...and not hammered on the next boot


def test_new_day_still_fetches_trailing_bars(refresh_store, monkeypatch):
    """The daemon's real job survives: once the clock moves to the next day,
    the tail is fetched and genuinely new bars land on disk."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["W1"])
    mondays = _seed_w1_store(hd)
    calls = _counting_fetch(monkeypatch, _df([_bar(mondays[-1])]))
    hr._run_cycle()

    # Next day: the 2024-03-11 weekly bar now exists at the source.
    new_bar = datetime(2024, 3, 11, tzinfo=timezone.utc)
    monkeypatch.setattr(hr, "_target_end",
                        lambda: datetime(2024, 3, 11, 23, 59, 59, tzinfo=timezone.utc))
    calls = _counting_fetch(monkeypatch, _df([_bar(new_bar)]))
    hr._run_cycle()
    assert len(calls) == 1
    rng = hd.stored_range("EURUSD", "W1")
    assert rng is not None and rng[1] == new_bar


def test_target_start_extension_reopens_head(refresh_store, monkeypatch):
    """Moving TARGET_START earlier re-opens an already-probed head — the
    memory must not outlive the window it was recorded for."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["H1"])
    lo = datetime(2024, 1, 4, tzinfo=timezone.utc)
    hd.save_candles("EURUSD", "H1", _df([
        _bar(lo), _bar(datetime(2024, 3, 10, 23, tzinfo=timezone.utc)),
    ]))
    calls = _counting_fetch(monkeypatch, _EMPTY)
    hr._run_cycle()                 # probes + records the dead head
    calls.clear()

    earlier = datetime(2023, 12, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(hr, "TARGET_START", earlier)
    hr._run_cycle()
    assert calls == [(earlier, lo)]


def test_manual_head_trim_reopens_head_gap(refresh_store, monkeypatch):
    """If the stored head is trimmed after the probe (lo moved later than the
    recorded source floor), the head gap re-opens so the trim gets refilled."""
    from backend import historical_data as hd
    trimmed_lo = datetime(2024, 2, 1, tzinfo=timezone.utc)
    hd.save_candles("EURUSD", "H1", _df([
        _bar(trimmed_lo), _bar(datetime(2024, 3, 10, 23, tzinfo=timezone.utc)),
    ]))
    state = {
        "checked_until": _TE.isoformat(),
        "head_checked_to": _TS.isoformat(),
        "head_floor": datetime(2024, 1, 4, tzinfo=timezone.utc).isoformat(),
    }
    gaps = hr._gaps_for("EURUSD", "H1", _TE, state)
    assert gaps == [(_TS, trimmed_lo, "head")]


def test_corrupt_state_file_degrades_safely(refresh_store, monkeypatch):
    """Garbage in the state file must not disable the daemon: the cycle runs
    like a first boot, then rewrites valid state so the next boot is quiet."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["W1"])
    mondays = _seed_w1_store(hd)
    (refresh_store / "refresh_state.json").write_text("{{{not json", encoding="utf-8")
    calls = _counting_fetch(monkeypatch, _df([_bar(mondays[-1])]))

    hr._run_cycle()
    assert len(calls) == 1
    # The corrupt file was replaced with valid state...
    json.loads((refresh_store / "refresh_state.json").read_text(encoding="utf-8"))
    # ...so the next boot has memory again.
    calls.clear()
    hr._run_cycle()
    assert calls == []


def test_fetch_error_does_not_advance_state(refresh_store, monkeypatch):
    """A failed fetch must leave the pair eligible — otherwise a transient
    outage would silently skip a day of bars until the next cycle."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["W1"])
    _seed_w1_store(hd)
    calls = _counting_fetch(monkeypatch, RuntimeError("dukascopy down"))

    hr._run_cycle()
    assert len(calls) == 1
    calls.clear()
    hr._run_cycle()                 # same day, but last attempt errored
    assert len(calls) == 1          # retried, not remembered as done
