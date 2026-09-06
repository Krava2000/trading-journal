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

    def fake(symbol, tf, start, end, *, backoff_sec=None):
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


# ── Dukascopy rate-limit guard (regression) ───────────────────────────────────
# freeserv answers an exhausted request budget with HTTP 429 and a JSON object.
# dukascopy-python 4.0.1 ignores the status code and iterates that object as if
# it were a list of OHLC rows, so the daemon used to log the rate limit as
#   [US30/D1] fetch failed (...): '>' not supported between instances of
#   'str' and 'float'
# and the affected pairs went stale. ``ds._guarded_fetch`` classifies the
# payload before the library's row loop can trip over it.
#
# These drive the *real* library code path — only the HTTP call underneath it
# is stubbed — because the bug lives inside ``dukascopy_python._stream``.

import dukascopy_python  # noqa: E402

from backend import dukascopy_service as ds  # noqa: E402

# Verbatim body of a real 429 from freeserv.dukascopy.com (captured 2026-09-06).
_RATE_LIMIT_PAYLOAD = {
    "error": "Too Many Requests (Rate limited). For instructions, see: "
             "https://www.dukascopy.com/wiki/en/development/data-export/"
}
_W_START = datetime(2026, 9, 2, tzinfo=timezone.utc)
_W_END = datetime(2026, 9, 5, tzinfo=timezone.utc)
# One D1 bar inside that window. Serving it on every call is what the real
# endpoint does: the repeat equals the cursor, so the library stops there.
_ROW = [1788307200000, 52778.339, 53223.075, 52662.387, 53080.527, 13.2]


@pytest.fixture
def duka_http(monkeypatch):
    """Stub the raw HTTP call ``_guarded_fetch`` wraps; never really sleep.

    ``serve(payload, rate_limited_attempts=N)`` makes the first N
    ``fetch_native`` attempts come back rate-limited, then returns ``payload``.
    Counting attempts (via our own backoff) rather than raw calls keeps these
    independent of how many times the library retries internally.
    """
    # Stubbing _ORIG_FETCH only reaches the library if the guard is actually
    # installed over its ``_fetch``; without this check a regression would make
    # every test below fall through to a live HTTP call and pass by accident.
    assert dukascopy_python._fetch is ds._guarded_fetch, "payload guard not installed"
    slept: list[float] = []
    monkeypatch.setattr(ds, "_sleep", slept.append)
    # The library does its own 1s retry sleeps — don't sit through them.
    monkeypatch.setattr(dukascopy_python, "sleep", lambda _seconds: None)
    calls: list[dict] = []

    def serve(payload, rate_limited_attempts=0):
        def fake(**kwargs):
            calls.append(kwargs)
            if len(slept) < rate_limited_attempts:
                return _RATE_LIMIT_PAYLOAD
            return payload
        monkeypatch.setattr(ds, "_ORIG_FETCH", fake)
        return calls

    serve.slept = slept
    serve.calls = calls
    return serve


def test_rate_limit_is_typed_not_a_type_error(duka_http):
    """The regression: a 429 payload must not surface as the TypeError from
    the library's ``row[0] > end_timestamp``."""
    duka_http(_RATE_LIMIT_PAYLOAD)
    with pytest.raises(ds.DukascopyRateLimited) as excinfo:
        ds.fetch_native("US30", "D1", _W_START, _W_END, backoff_sec=(0.1,))
    assert "Too Many Requests" in str(excinfo.value)


def test_rate_limit_retries_then_succeeds(duka_http):
    """Backoff gives the budget time to refill, so the bars still land —
    this is what keeps US30/GER40 from going stale."""
    duka_http([_ROW], rate_limited_attempts=2)
    df = ds.fetch_native("GER40", "D1", _W_START, _W_END, backoff_sec=(0.1, 0.2))
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert len(df) == 1
    assert duka_http.slept == [0.1, 0.2]     # waited out both, on schedule


def test_rate_limit_gives_up_after_the_schedule(duka_http):
    """A budget that never recovers raises instead of looping forever."""
    duka_http(_RATE_LIMIT_PAYLOAD)
    with pytest.raises(ds.DukascopyRateLimited):
        ds.fetch_native("US30", "D1", _W_START, _W_END, backoff_sec=(0.1, 0.2))
    assert duka_http.slept == [0.1, 0.2]


def test_live_path_backs_off_less_than_the_daemon(duka_http):
    """Default schedule is the live one — a replay chart must not hang for a
    minute waiting on a rate limit the daemon would happily sit out."""
    duka_http(_RATE_LIMIT_PAYLOAD)
    with pytest.raises(ds.DukascopyRateLimited):
        ds.fetch_native("US30", "D1", _W_START, _W_END)
    assert duka_http.slept == list(ds.LIVE_BACKOFF_SEC)
    assert sum(ds.LIVE_BACKOFF_SEC) < sum(ds.DAEMON_BACKOFF_SEC)


def test_non_row_payload_is_typed_too(duka_http):
    """An unknown instrument comes back as ``[null]`` — also not rows, and
    also iterated blindly upstream. Classified, not crashed on."""
    duka_http([None])
    with pytest.raises(ds.DukascopyPayloadError):
        ds.fetch_native("US30", "D1", _W_START, _W_END, backoff_sec=())


def test_guard_passes_normal_payloads_through(duka_http):
    """The happy path is untouched: real rows still become a DataFrame."""
    duka_http([_ROW])
    df = ds.fetch_native("US30", "D1", _W_START, _W_END)
    assert len(df) == 1
    assert df["close"].iloc[0] == 53080.527
    assert duka_http.slept == []             # nothing to back off from


def test_empty_payload_still_means_no_bars(duka_http):
    """An empty list is a legitimate answer ("the source has nothing here")
    and must not be mistaken for an error payload."""
    duka_http([])
    assert ds.fetch_native("US30", "D1", _W_START, _W_END).empty


def test_daemon_leaves_rate_limited_pair_eligible(refresh_store, monkeypatch):
    """End of the chain: a rate-limited pair must not be recorded as checked,
    or it would stay stale until someone noticed."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["W1"])
    _seed_w1_store(hd)
    calls = _counting_fetch(monkeypatch, ds.DukascopyRateLimited("Too Many Requests"))

    hr._run_cycle()
    assert len(calls) == 1
    calls.clear()
    hr._run_cycle()                 # same day, but the pair never succeeded
    assert len(calls) == 1          # so it is retried, not skipped


def test_daemon_asks_for_the_patient_backoff(refresh_store, monkeypatch):
    """The daemon opts into the long schedule; nobody is waiting on it."""
    from backend import historical_data as hd
    monkeypatch.setattr(hr, "_TF_ORDER_COARSE_FIRST", ["W1"])
    _seed_w1_store(hd)
    seen: list = []

    def fake(symbol, tf, start, end, *, backoff_sec=None):
        seen.append(backoff_sec)
        return _EMPTY

    monkeypatch.setattr(hr.ds, "fetch_native", fake)
    hr._run_cycle()
    assert seen == [ds.DAEMON_BACKOFF_SEC]


def test_upstream_still_mangles_the_error_payload(monkeypatch):
    """Why the guard has to exist, pinned to the library rather than to us.

    Goes straight at ``dukascopy_python._fetch``, bypassing the guard: 4.0.1
    still walks the error object's *keys*, so ``row`` is "error" and it
    compares "e" against a float. If a dependency bump ever fixes this, this
    test fails — and ``_guarded_fetch`` can be retired.
    """
    monkeypatch.setattr(dukascopy_python, "sleep", lambda _seconds: None)
    monkeypatch.setattr(dukascopy_python, "_fetch",
                        lambda **kwargs: _RATE_LIMIT_PAYLOAD)
    with pytest.raises(TypeError, match="'>' not supported between instances "
                                        "of 'str' and 'float'"):
        dukascopy_python.fetch(
            ds.SUPPORTED_INSTRUMENTS["US30"].duka_id,
            dukascopy_python.INTERVAL_DAY_1,
            dukascopy_python.OFFER_SIDE_BID,
            _W_START, _W_END, max_retries=0,
        )
