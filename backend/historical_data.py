"""On-disk historical candle store for the Backtest feature.

Why this exists
---------------
The Replay flow fetches Dukascopy on-demand for small windows (per-trade
chart). Backtest is different: the user picks a months-long period and may
step through it on any timeframe. Hitting Dukascopy for every
``(symbol, tf, from, to)`` slice would be slow and would also bump into the
per-TF window caps in ``simulator.py`` (M1 caps at 14 days).

Storage layout
--------------
``backend/historical_data/{symbol}/{tf}.parquet`` — one file per
``(symbol, timeframe)`` pair. Parquet because:
- Snappy compression on OHLCV reaches ~5 bytes/row, so all 26 instruments
  × 6 timeframes × 5 years fits in well under a gig.
- Pandas reads/writes natively, slice-on-read with predicate pushdown.

The "one file per pair" choice (instead of monthly partitions) is sized for
the actual workload: a single file maxes out at ~10 MB (M1 over 5 years
compressed), so atomic rewrite-on-append is cheap. Concurrent writes to the
same file are guarded by a per-pair lock.

Lazy-fill semantics
-------------------
``get_candles`` returns whatever is on disk for the requested window. The
endpoint layer compares the returned range to the requested range and, on
any gap, calls ``fetch_and_persist`` for the missing chunk(s). Subsequent
requests for that same window hit disk and return instantly.

Concurrency
-----------
- Reads: parquet files are immutable on read, multiple readers are safe.
- Writes: a per-``(symbol, tf)`` ``threading.Lock`` guarantees only one
  writer at a time. Two concurrent fallbacks for the same pair will
  serialize through the lock; the second will see the data the first wrote
  and may decide there's no remaining gap to fill.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import pandas as pd

from . import dukascopy_service as ds

logger = logging.getLogger(__name__)

# Where parquet files live. Override with HISTORICAL_DATA_DIR for tests so
# they don't touch the dev/prod store.
STORAGE_DIR = Path(os.environ.get(
    "HISTORICAL_DATA_DIR",
    str(Path(__file__).parent / "historical_data"),
))

# Column order in stored parquet — matches what Dukascopy fetch returns +
# what the simulator router expects in its CandleOut response.
COLUMNS = ["time", "open", "high", "low", "close", "volume"]

# Per-pair write locks. Multiple readers OK; writers serialize per file so
# we never race-overwrite a half-flushed parquet.
_LOCKS: dict[tuple[str, str], threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(symbol: str, tf: str) -> threading.Lock:
    """Get-or-create the lock for a ``(symbol, tf)`` pair."""
    key = (symbol, tf)
    # Double-checked locking: the outer check avoids taking the guard on
    # the hot path where the lock already exists.
    lock = _LOCKS.get(key)
    if lock is None:
        with _LOCKS_GUARD:
            lock = _LOCKS.get(key)
            if lock is None:
                lock = threading.Lock()
                _LOCKS[key] = lock
    return lock


def _path_for(symbol: str, tf: str) -> Path:
    return STORAGE_DIR / symbol / f"{tf}.parquet"


def _ensure_utc(dt: datetime) -> datetime:
    """Coerce naive datetimes to UTC; pass aware datetimes through."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def stored_range(symbol: str, tf: str) -> tuple[datetime, datetime] | None:
    """Return the earliest/latest candle times on disk for ``(symbol, tf)``,
    or ``None`` if no file exists. Used by the daily-refresh daemon to know
    where to resume."""
    path = _path_for(symbol, tf)
    if not path.exists():
        return None
    try:
        df = pd.read_parquet(path, columns=["time"])
    except Exception as e:
        logger.warning("Failed to read %s: %s", path, e)
        return None
    if df.empty:
        return None
    return (
        df["time"].min().to_pydatetime().replace(tzinfo=timezone.utc),
        df["time"].max().to_pydatetime().replace(tzinfo=timezone.utc),
    )


def get_candles(symbol: str, tf: str, start: datetime, end: datetime) -> pd.DataFrame:
    """Read candles from disk for the requested window.

    Returns a DataFrame with columns ``[time, open, high, low, close,
    volume]`` sorted ascending by ``time``. Empty if no file exists or the
    window has no overlapping rows. Does **not** fetch — callers wanting
    fill-on-miss should call ``fetch_and_persist`` themselves.
    """
    path = _path_for(symbol, tf)
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    start = _ensure_utc(start)
    end = _ensure_utc(end)
    # Predicate pushdown: only materialize row-groups overlapping [start, end]
    # instead of loading the whole file (M1 over years is millions of rows /
    # ~10 MB). The stored ``time`` column is tz-aware UTC (see save_candles),
    # so the filter bounds must be tz-aware too — naive bounds raise in pyarrow.
    # Pushdown is row-group-granular (returns a superset), so the mask below
    # still runs. Any failure (older/naive file, corrupt metadata) falls back
    # to a full read; correctness is guaranteed by the mask either way.
    try:
        df = pd.read_parquet(path, filters=[("time", ">=", start), ("time", "<=", end)])
    except Exception as e:
        logger.warning("Parquet pushdown failed for %s/%s (%s); full read", symbol, tf, e)
        df = pd.read_parquet(path)
    if df.empty:
        return df
    # Parquet stores ``time`` as tz-naive ns by default — coerce to UTC for
    # comparison with the (aware) inputs.
    if pd.api.types.is_datetime64_any_dtype(df["time"]) and df["time"].dt.tz is None:
        df["time"] = df["time"].dt.tz_localize("UTC")
    mask = (df["time"] >= start) & (df["time"] <= end)
    return df.loc[mask].sort_values("time").reset_index(drop=True)


def save_candles(symbol: str, tf: str, new_df: pd.DataFrame) -> int:
    """Merge ``new_df`` into the on-disk parquet for ``(symbol, tf)`` and
    return the number of rows that ended up in the file after the merge.

    Dedup key is the ``time`` column — same timestamp wins from
    ``new_df`` (the newer fetch is the source of truth for any timestamp
    that's already on disk, e.g. when a daily refresh re-fetches the most
    recent bar that was incomplete last run).

    Idempotent: passing the same ``new_df`` twice leaves the file
    unchanged. Empty ``new_df`` is a no-op.
    """
    if new_df.empty:
        return _row_count(symbol, tf)
    # Reshape: dukascopy returns a DatetimeIndex named "timestamp"; we want
    # ``time`` as a column. ``rename_axis`` before ``reset_index`` works
    # whether the index was named or not.
    if "time" not in new_df.columns:
        new_df = new_df.rename_axis("time").reset_index()
    # Normalize tz to UTC so the comparison + concat doesn't mix aware/naive.
    if pd.api.types.is_datetime64_any_dtype(new_df["time"]):
        if new_df["time"].dt.tz is None:
            new_df["time"] = new_df["time"].dt.tz_localize("UTC")
        else:
            new_df["time"] = new_df["time"].dt.tz_convert("UTC")
    # Ensure column subset + order matches our schema. Volume may be missing
    # on instruments where Dukascopy doesn't publish it — coerce to 0.
    if "volume" not in new_df.columns:
        new_df["volume"] = 0
    new_df = new_df[COLUMNS].copy()

    lock = _lock_for(symbol, tf)
    with lock:
        path = _path_for(symbol, tf)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            existing = pd.read_parquet(path)
            if pd.api.types.is_datetime64_any_dtype(existing["time"]) and existing["time"].dt.tz is None:
                existing["time"] = existing["time"].dt.tz_localize("UTC")
            # New rows win on duplicate ``time`` — that's how a re-fetch of
            # an incomplete bar gets corrected.
            combined = pd.concat([existing, new_df], ignore_index=True)
            combined = combined.drop_duplicates(subset=["time"], keep="last")
        else:
            combined = new_df
        combined = combined.sort_values("time").reset_index(drop=True)
        # Atomic-ish write: write to tmp, then rename. Avoids a half-written
        # parquet if the process crashes mid-flush.
        tmp = path.with_suffix(".parquet.tmp")
        combined.to_parquet(tmp, compression="snappy", index=False)
        tmp.replace(path)
        return len(combined)


def _row_count(symbol: str, tf: str) -> int:
    """Cheap row count without loading the OHLCV columns."""
    path = _path_for(symbol, tf)
    if not path.exists():
        return 0
    try:
        return len(pd.read_parquet(path, columns=["time"]))
    except Exception:
        return 0


def fetch_and_persist(symbol: str, tf: str, start: datetime, end: datetime) -> pd.DataFrame:
    """Fetch the ``[start, end]`` window from Dukascopy and persist it.

    Returns the *full* DataFrame for the requested window after merge —
    i.e. what ``get_candles`` would return on the next call. This makes
    the endpoint layer simple: try ``get_candles``; if it didn't cover the
    requested range, call ``fetch_and_persist``; return the union.
    """
    start = _ensure_utc(start)
    end = _ensure_utc(end)
    fetched = ds.fetch_native(symbol, tf, start, end)
    if fetched is None or fetched.empty:
        return get_candles(symbol, tf, start, end)
    save_candles(symbol, tf, fetched)
    return get_candles(symbol, tf, start, end)


# ── Backfill helpers (used by the CLI) ────────────────────────────────────────

def _chunk_starts(start: datetime, end: datetime, days_per_chunk: int) -> Iterable[datetime]:
    """Yield ``days_per_chunk``-wide start points covering ``[start, end]``.
    Used by the backfill CLI to slice long windows into ranges the Dukascopy
    fetcher is comfortable with."""
    cur = start
    while cur < end:
        yield cur
        cur = cur + pd.Timedelta(days=days_per_chunk)


# Dukascopy practical fetch-window caps per TF. Slightly smaller than the
# router's hard caps so a single backfill chunk never hits the wire limit.
BACKFILL_CHUNK_DAYS: dict[str, int] = {
    "M1": 7,
    "M5": 30,
    "M15": 90,
    "H1": 180,
    "H4": 365,
    "D1": 1825,
    # Weekly/Monthly are tiny (hundreds of bars per decade) — pull each in
    # one shot.
    "W1": 365 * 50,
    "MN1": 365 * 100,
}
