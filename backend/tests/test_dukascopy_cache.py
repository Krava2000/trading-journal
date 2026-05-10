"""Tests for the window-level cache wrapping ``get_candles``.

The cache keys by exact ``(symbol, timeframe, start_epoch, end_epoch)``.
These tests verify:
- Identical calls hit the cache (no second fetch).
- Different windows / symbols / timeframes cache independently.
- LRU eviction works under capacity pressure.
- ``clear_cache`` resets state and counters.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pandas as pd
import pytest

from backend import dukascopy_service as ds


def _bars_frame(start: datetime, periods: int, freq: str = "1min") -> pd.DataFrame:
    idx = pd.date_range(start, periods=periods, freq=freq, tz="UTC")
    return pd.DataFrame(
        {
            "open":   [100.0 + i for i in range(periods)],
            "high":   [101.0 + i for i in range(periods)],
            "low":    [ 99.0 + i for i in range(periods)],
            "close":  [100.5 + i for i in range(periods)],
            "volume": [  1.0      for _ in range(periods)],
        },
        index=idx,
    )


@pytest.fixture(autouse=True)
def _clean_cache():
    ds.clear_cache()
    yield
    ds.clear_cache()


def test_identical_call_uses_cache():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_native", return_value=_bars_frame(start, 10)) as mock:
        ds.get_candles("XAUUSD", "M1", start, end)
        ds.get_candles("XAUUSD", "M1", start, end)

    assert mock.call_count == 1


def test_different_windows_cache_independently():
    s1 = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    e1 = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)
    s2 = datetime(2025, 4, 14, 9, 0, tzinfo=timezone.utc)
    e2 = datetime(2025, 4, 14, 9, 10, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_native", return_value=_bars_frame(s1, 10)) as mock:
        ds.get_candles("XAUUSD", "M1", s1, e1)
        ds.get_candles("XAUUSD", "M1", s2, e2)

    assert mock.call_count == 2


def test_different_symbols_do_not_share_cache():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_native", return_value=_bars_frame(start, 10)) as mock:
        ds.get_candles("XAUUSD", "M1", start, end)
        ds.get_candles("EURUSD", "M1", start, end)

    assert mock.call_count == 2


def test_different_timeframes_cache_independently():
    """Each TF is its own cache entry — switching from M5 to M15 on the
    same window triggers a separate Dukascopy call (each at the native
    interval — no resample)."""
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 9, 0, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_native", return_value=_bars_frame(start, 12, "5min")) as mock:
        ds.get_candles("XAUUSD", "M5", start, end)
        ds.get_candles("XAUUSD", "M15", start, end)

    assert mock.call_count == 2


def test_lru_eviction_drops_oldest_window():
    """At capacity 2, a third unique window evicts the first."""
    ds.set_cache_capacity(2)
    try:
        s1 = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
        s2 = datetime(2025, 4, 14, 9, 0, tzinfo=timezone.utc)
        s3 = datetime(2025, 4, 14, 10, 0, tzinfo=timezone.utc)
        end = lambda s: s + timedelta(minutes=10)

        with patch.object(ds, "fetch_native", side_effect=lambda *a, **kw: _bars_frame(a[2], 10)) as mock:
            ds.get_candles("XAUUSD", "M1", s1, end(s1))   # cached
            ds.get_candles("XAUUSD", "M1", s2, end(s2))   # cached (cache=2)
            ds.get_candles("XAUUSD", "M1", s3, end(s3))   # evicts s1
            ds.get_candles("XAUUSD", "M1", s1, end(s1))   # miss → refetch

        assert mock.call_count == 4
        assert ds.cache_info().entries == 2
    finally:
        ds.set_cache_capacity(200)


def test_clear_cache_resets_state():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_native", return_value=_bars_frame(start, 10)) as mock:
        ds.get_candles("XAUUSD", "M1", start, end)
        ds.clear_cache()
        ds.get_candles("XAUUSD", "M1", start, end)

    assert mock.call_count == 2
    info = ds.cache_info()
    assert info.entries == 1   # one window in cache after the second call
    assert info.hits == 0
    assert info.misses == 1


def test_cache_info_counts_hits_and_misses():
    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 8, 10, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_native", return_value=_bars_frame(start, 10)):
        ds.get_candles("XAUUSD", "M1", start, end)   # miss
        ds.get_candles("XAUUSD", "M1", start, end)   # hit
        ds.get_candles("XAUUSD", "M1", start, end)   # hit

    info = ds.cache_info()
    assert info.misses == 1
    assert info.hits == 2


def test_naive_datetime_rejected():
    naive = datetime(2025, 4, 14, 8, 0)
    aware = datetime(2025, 4, 14, 8, 5, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        ds.get_candles("XAUUSD", "M1", naive, aware)


def test_unsupported_timeframe_rejected():
    aware = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        ds.get_candles("XAUUSD", "M3", aware, aware + timedelta(minutes=10))


def test_inverted_range_returns_empty():
    aware = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    df = ds.get_candles("XAUUSD", "M1", aware, aware)  # equal → empty
    assert df.empty


def test_concurrent_identical_fetches_dedupe():
    """Two threads asking for the same uncached window simultaneously must
    share a single Dukascopy call — the second waits on the in-flight
    Event and reads the cached result rather than racing a duplicate fetch.
    """
    import threading
    import time

    start = datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 4, 14, 9, 0, tzinfo=timezone.utc)

    fetch_started = threading.Event()
    release_fetch = threading.Event()
    fetch_calls = 0

    def slow_fetch(symbol, tf, s, e):
        nonlocal fetch_calls
        fetch_calls += 1
        fetch_started.set()
        # Hold the fetch open so the second thread definitely arrives mid-fetch.
        release_fetch.wait(timeout=2)
        return _bars_frame(s, 60)

    with patch.object(ds, "fetch_native", side_effect=slow_fetch):
        results: list[int] = []

        def worker():
            df = ds.get_candles("XAUUSD", "M1", start, end)
            results.append(len(df))

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        fetch_started.wait(timeout=2)
        t2.start()
        time.sleep(0.05)  # let t2 reach the in-flight wait
        release_fetch.set()
        t1.join(timeout=5)
        t2.join(timeout=5)

    assert fetch_calls == 1
    assert results == [60, 60]


def test_native_fetch_called_with_target_interval():
    """The whole point of the rewrite: D1 must hit Dukascopy at the native
    daily interval, never via the M1 path. We assert that fetch_native is
    invoked with the requested timeframe directly."""
    start = datetime(2025, 4, 14, tzinfo=timezone.utc)
    end = datetime(2025, 4, 24, tzinfo=timezone.utc)

    with patch.object(ds, "fetch_native", return_value=_bars_frame(start, 10, "1D")) as mock:
        ds.get_candles("BTCUSD", "D1", start, end)

    assert mock.call_count == 1
    args, kwargs = mock.call_args
    # call signature: fetch_native(symbol, timeframe, start, end)
    assert args[0] == "BTCUSD"
    assert args[1] == "D1"
