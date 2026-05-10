"""Tests for the per-bar cache wrapping ``get_candles``.

The cache is per-bar, not per-window — overlapping requests should share
data. These tests verify:
- Identical calls hit the cache (no second fetch).
- Overlapping windows fetch only the missing tail.
- Different symbols don't collide.
- Switching timeframe on the same window reuses the M1 bars.
- LRU eviction when capacity is exceeded.
- ``clear_cache`` resets state and counters.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pandas as pd
import pytest

from backend import dukascopy_service as ds


def _m1_frame(start: datetime, minutes: int) -> pd.DataFrame:
    """Build ``minutes`` rows of synthetic M1 starting at ``start`` (UTC)."""
    idx = pd.date_range(start, periods=minutes, freq="1min", tz="UTC")
    return pd.DataFrame(
        {
            "open":   [100.0 + i for i in range(minutes)],
            "high":   [101.0 + i for i in range(minutes)],
            "low":    [ 99.0 + i for i in range(minutes)],
            "close":  [100.5 + i for i in range(minutes)],
            "volume": [  1.0      for _ in range(minutes)],
        },
        index=idx,
    )


def _fake_fetch_factory():
    """Return a side_effect function for ``fetch_m1`` that produces only
    the bars covering the requested range — mirrors how Dukascopy actually
    behaves and lets tests verify which minutes were asked for."""
    def fake(symbol: str, start: datetime, end: datetime) -> pd.DataFrame:
        # end is exclusive; difference in whole minutes
        minutes = int((end - start).total_seconds() // 60)
        if minutes <= 0:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        return _m1_frame(start, minutes)
    return fake


@pytest.fixture(autouse=True)
def _clean_cache():
    ds.clear_cache()
    yield
    ds.clear_cache()


def test_identical_call_uses_cache():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()) as mock:
        ds.get_candles("XAUUSD", "M1", start, end)
        ds.get_candles("XAUUSD", "M1", start, end)

    assert mock.call_count == 1


def test_overlapping_window_fetches_only_missing_tail():
    """User 1 pulls 10–20, user 2 wants 15–25. Second call should only
    fetch the 20–25 gap from Dukascopy."""
    s1 = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)
    e1 = datetime(2025, 4, 14, 8, 20, tzinfo=timezone.utc)
    s2 = datetime(2025, 4, 14, 8, 15, tzinfo=timezone.utc)
    e2 = datetime(2025, 4, 14, 8, 25, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()) as mock:
        ds.get_candles("XAUUSD", "M1", s1, e1)
        ds.get_candles("XAUUSD", "M1", s2, e2)

    assert mock.call_count == 2
    # Second fetch should start no earlier than the boundary of cached data.
    second_call_start = mock.call_args_list[1].args[1]
    assert second_call_start >= e1


def test_overlapping_superset_fetches_only_outside_gaps():
    """Cached: 10–20. New request: 5–25 → two fetches (5–10 and 20–25)."""
    inner_s = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)
    inner_e = datetime(2025, 4, 14, 8, 20, tzinfo=timezone.utc)
    outer_s = datetime(2025, 4, 14, 8, 5, tzinfo=timezone.utc)
    outer_e = datetime(2025, 4, 14, 8, 25, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()) as mock:
        ds.get_candles("XAUUSD", "M1", inner_s, inner_e)
        ds.get_candles("XAUUSD", "M1", outer_s, outer_e)

    # First call: inner. Then two head/tail gaps fill the outer.
    assert mock.call_count == 3


def test_different_symbols_do_not_share_cache():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()) as mock:
        ds.get_candles("XAUUSD", "M1", start, end)
        ds.get_candles("EURUSD", "M1", start, end)

    assert mock.call_count == 2


def test_switching_timeframe_reuses_m1_bars():
    """Same window, M1 then M5 — the M1 bars are cached, so the M5 call
    must NOT re-fetch from Dukascopy."""
    # Use a window aligned so resampling produces clean buckets.
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 24, tzinfo=timezone.utc)  # inclusive → 25 bars

    with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()) as mock:
        m1 = ds.get_candles("XAUUSD", "M1", start, end)
        m5 = ds.get_candles("XAUUSD", "M5", start, end)

    assert mock.call_count == 1
    # 25 M1 bars resample to 5 M5 bars (5×5).
    assert len(m1) == 25
    assert len(m5) == 5


def test_lru_eviction_drops_oldest_bars():
    """Force the cache down to a tiny capacity and verify older bars get
    evicted as new ones come in."""
    ds.set_cache_capacity(5)
    try:
        s1 = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
        e1 = s1 + timedelta(minutes=5)
        s2 = datetime(2025, 4, 14, 9, 0, tzinfo=timezone.utc)
        e2 = s2 + timedelta(minutes=5)

        with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()) as mock:
            ds.get_candles("XAUUSD", "M1", s1, e1)  # 5 bars
            ds.get_candles("XAUUSD", "M1", s2, e2)  # 5 more — pushes the first 5 out

            # Re-request the first window; should require a fresh fetch.
            ds.get_candles("XAUUSD", "M1", s1, e1)

        assert mock.call_count == 3
        info = ds.cache_info()
        assert info.bars == 5
    finally:
        ds.set_cache_capacity(60_000)


def test_clear_cache_resets_state():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 4, tzinfo=timezone.utc)  # inclusive → 5 bars

    with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()) as mock:
        ds.get_candles("XAUUSD", "M1", start, end)
        ds.clear_cache()
        ds.get_candles("XAUUSD", "M1", start, end)

    assert mock.call_count == 2
    info = ds.cache_info()
    assert info.bars == 5
    assert info.hits == 0
    assert info.misses == 5


def test_naive_datetime_rejected():
    naive = datetime(2025, 4, 14, 8, 0)
    aware = datetime(2025, 4, 14, 8, 5, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        ds.get_candles("XAUUSD", "M1", naive, aware)


def test_cache_info_counts_hits_and_misses():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 4, tzinfo=timezone.utc)  # inclusive → 5 bars

    with patch.object(ds, "fetch_m1", side_effect=_fake_fetch_factory()):
        ds.get_candles("XAUUSD", "M1", start, end)  # 5 misses, 0 hits
        ds.get_candles("XAUUSD", "M1", start, end)  # 5 hits

    info = ds.cache_info()
    assert info.misses == 5
    assert info.hits == 5


def test_concurrent_identical_fetches_dedupe():
    """Two threads asking for the same uncached window simultaneously must
    share a single Dukascopy call — second thread blocks on the in-flight
    Event and reads the cached result rather than racing a duplicate fetch.
    """
    import threading
    import time

    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 9, tzinfo=timezone.utc)  # inclusive → 10 bars

    fetch_started = threading.Event()
    release_fetch = threading.Event()
    fetch_calls = 0

    def slow_fetch(symbol, s, e):
        nonlocal fetch_calls
        fetch_calls += 1
        fetch_started.set()
        # Hold the fetch open so the second thread definitely arrives mid-fetch.
        release_fetch.wait(timeout=2)
        return _fake_fetch_factory()(symbol, s, e)

    with patch.object(ds, "fetch_m1", side_effect=slow_fetch):
        results: list[int] = []

        def worker():
            df = ds.get_candles("XAUUSD", "M1", start, end)
            results.append(len(df))

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        # Wait until the first fetch is actually mid-flight before launching
        # the second thread, so it definitely hits the in-flight check.
        fetch_started.wait(timeout=2)
        t2.start()
        time.sleep(0.05)  # let t2 reach the in-flight wait
        release_fetch.set()
        t1.join(timeout=5)
        t2.join(timeout=5)

    assert fetch_calls == 1
    assert results == [10, 10]
