"""Tests for the disk-backed candle store used by Backtest."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import pandas as pd
import pytest

# Point the store at a fresh per-test directory before importing the module.
# Has to happen at import time because STORAGE_DIR is captured at module load.


@pytest.fixture
def store_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HISTORICAL_DATA_DIR", str(tmp_path))
    # Force re-read of STORAGE_DIR.
    import importlib
    from backend import historical_data
    importlib.reload(historical_data)
    return tmp_path


def _df(rows: list[tuple[datetime, float, float, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])


def test_save_then_get_roundtrips_window(store_dir):
    from backend import historical_data as hd
    bars = _df([
        (datetime(2025, 1, 1, 0, tzinfo=timezone.utc), 1.10, 1.11, 1.09, 1.105, 100),
        (datetime(2025, 1, 1, 1, tzinfo=timezone.utc), 1.105, 1.12, 1.10, 1.115, 110),
        (datetime(2025, 1, 1, 2, tzinfo=timezone.utc), 1.115, 1.13, 1.11, 1.12, 90),
    ])
    rows = hd.save_candles("EURUSD", "H1", bars)
    assert rows == 3

    out = hd.get_candles(
        "EURUSD", "H1",
        datetime(2025, 1, 1, 0, tzinfo=timezone.utc),
        datetime(2025, 1, 1, 2, tzinfo=timezone.utc),
    )
    assert len(out) == 3
    assert list(out["close"]) == [1.105, 1.115, 1.12]


def test_get_candles_slices_window(store_dir):
    """get_candles only returns rows within [start, end] inclusive."""
    from backend import historical_data as hd
    bars = _df([
        (datetime(2025, 1, 1, h, tzinfo=timezone.utc), 1.0, 1.0, 1.0, 1.0 + h * 0.01, 100)
        for h in range(5)
    ])
    hd.save_candles("EURUSD", "H1", bars)

    out = hd.get_candles(
        "EURUSD", "H1",
        datetime(2025, 1, 1, 1, tzinfo=timezone.utc),
        datetime(2025, 1, 1, 3, tzinfo=timezone.utc),
    )
    assert len(out) == 3
    # close values: 1.01, 1.02, 1.03 — hours 1, 2, 3
    assert list(out["close"]) == [1.01, 1.02, 1.03]


def test_save_dedups_on_time(store_dir):
    """Re-saving the same bars is a no-op; same timestamp with new data wins."""
    from backend import historical_data as hd
    bars = _df([
        (datetime(2025, 1, 1, 0, tzinfo=timezone.utc), 1.10, 1.11, 1.09, 1.105, 100),
    ])
    hd.save_candles("EURUSD", "H1", bars)
    hd.save_candles("EURUSD", "H1", bars)
    out = hd.get_candles(
        "EURUSD", "H1",
        datetime(2025, 1, 1, tzinfo=timezone.utc),
        datetime(2025, 1, 1, 23, tzinfo=timezone.utc),
    )
    assert len(out) == 1

    # Now overwrite with a different close — the newer save wins (this is
    # how a daily refresh corrects yesterday's still-forming bar).
    updated = _df([
        (datetime(2025, 1, 1, 0, tzinfo=timezone.utc), 1.10, 1.20, 1.05, 1.18, 200),
    ])
    hd.save_candles("EURUSD", "H1", updated)
    out = hd.get_candles(
        "EURUSD", "H1",
        datetime(2025, 1, 1, tzinfo=timezone.utc),
        datetime(2025, 1, 1, 23, tzinfo=timezone.utc),
    )
    assert len(out) == 1
    assert out.iloc[0]["close"] == 1.18


def test_save_appends_disjoint_windows(store_dir):
    """A second save for non-overlapping timestamps merges with existing data."""
    from backend import historical_data as hd
    jan = _df([
        (datetime(2025, 1, 1, 0, tzinfo=timezone.utc), 1.0, 1.0, 1.0, 1.0, 100),
    ])
    feb = _df([
        (datetime(2025, 2, 1, 0, tzinfo=timezone.utc), 2.0, 2.0, 2.0, 2.0, 100),
    ])
    hd.save_candles("EURUSD", "H1", jan)
    hd.save_candles("EURUSD", "H1", feb)
    out = hd.get_candles(
        "EURUSD", "H1",
        datetime(2024, 12, 1, tzinfo=timezone.utc),
        datetime(2025, 3, 1, tzinfo=timezone.utc),
    )
    assert len(out) == 2
    assert list(out["close"]) == [1.0, 2.0]


def test_get_candles_missing_file_returns_empty(store_dir):
    from backend import historical_data as hd
    out = hd.get_candles(
        "EURUSD", "H1",
        datetime(2025, 1, 1, tzinfo=timezone.utc),
        datetime(2025, 1, 2, tzinfo=timezone.utc),
    )
    assert out.empty
    assert list(out.columns) == ["time", "open", "high", "low", "close", "volume"]


def test_stored_range_reports_min_max(store_dir):
    from backend import historical_data as hd
    bars = _df([
        (datetime(2025, 1, 1, h, tzinfo=timezone.utc), 1.0, 1.0, 1.0, 1.0, 0)
        for h in range(5)
    ])
    hd.save_candles("EURUSD", "H1", bars)
    rng = hd.stored_range("EURUSD", "H1")
    assert rng is not None
    lo, hi = rng
    assert lo == datetime(2025, 1, 1, 0, tzinfo=timezone.utc)
    assert hi == datetime(2025, 1, 1, 4, tzinfo=timezone.utc)


def test_stored_range_missing_returns_none(store_dir):
    from backend import historical_data as hd
    assert hd.stored_range("EURUSD", "H1") is None
