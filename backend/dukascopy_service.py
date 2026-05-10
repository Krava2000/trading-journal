"""Dukascopy historical-data fetcher for Trade Replay + Simulator.

On-demand only: every request hits Dukascopy via ``dukascopy-python``,
resamples M1 to the requested timeframe in memory, and returns. No
disk persistence — the ``_BAR_CACHE`` below dedupes overlapping
requests, and the frontend's TanStack Query cache holds results for
the lifetime of the Replay session.

Trade-offs:
- Pro: no disk usage, no daily sync daemon, no stale data, no cold-start
  bootstrap.
- Con: every Replay open pays a few seconds of Dukascopy latency the
  first time. The per-bar cache makes follow-up opens (TF switches,
  overlapping windows, second user replaying the same trade) instant.
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Event, Lock

import dukascopy_python
import pandas as pd
from dukascopy_python.instruments import (
    INSTRUMENT_FX_CROSSES_AUD_JPY,
    INSTRUMENT_FX_CROSSES_CAD_JPY,
    INSTRUMENT_FX_CROSSES_CHF_JPY,
    INSTRUMENT_FX_CROSSES_EUR_AUD,
    INSTRUMENT_FX_CROSSES_EUR_CHF,
    INSTRUMENT_FX_CROSSES_EUR_GBP,
    INSTRUMENT_FX_CROSSES_EUR_JPY,
    INSTRUMENT_FX_CROSSES_GBP_CHF,
    INSTRUMENT_FX_CROSSES_GBP_JPY,
    INSTRUMENT_FX_CROSSES_NZD_JPY,
    INSTRUMENT_FX_MAJORS_AUD_USD,
    INSTRUMENT_FX_MAJORS_EUR_USD,
    INSTRUMENT_FX_MAJORS_GBP_USD,
    INSTRUMENT_FX_MAJORS_NZD_USD,
    INSTRUMENT_FX_MAJORS_USD_CAD,
    INSTRUMENT_FX_MAJORS_USD_CHF,
    INSTRUMENT_FX_MAJORS_USD_JPY,
    INSTRUMENT_FX_METALS_XAG_USD,
    INSTRUMENT_FX_METALS_XAU_USD,
    INSTRUMENT_IDX_AMERICA_E_D_J_IND,
    INSTRUMENT_IDX_AMERICA_E_NQ_100,
    INSTRUMENT_IDX_AMERICA_E_SANDP_500,
    INSTRUMENT_IDX_EUROPE_E_DAAX,
    INSTRUMENT_IDX_EUROPE_E_DJE50XX,
    INSTRUMENT_VCCY_BTC_USD,
    INSTRUMENT_VCCY_ETH_USD,
)

logger = logging.getLogger(__name__)


# ── Tunables ───────────────────────────────────────────────────────────────────
# Cache holds individual M1 bars. ~150 bytes/bar × 60_000 ≈ 9 MB max — covers
# ~1000 hours of one symbol or a healthy mix of a dozen instruments. Tune via
# ``set_cache_capacity``.
_BAR_CACHE_MAXSIZE = 60_000

_MINUTE = 60  # seconds in a minute


# ── Instrument registry ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Instrument:
    symbol: str            # canonical name we expose to clients
    duka_id: str           # constant from dukascopy_python.instruments
    display_name: str
    asset_class: str       # forex | metal | crypto | index


SUPPORTED_INSTRUMENTS: dict[str, Instrument] = {
    # Metals
    "XAUUSD": Instrument("XAUUSD", INSTRUMENT_FX_METALS_XAU_USD, "Gold / USD", "metal"),
    "XAGUSD": Instrument("XAGUSD", INSTRUMENT_FX_METALS_XAG_USD, "Silver / USD", "metal"),
    # FX majors
    "EURUSD": Instrument("EURUSD", INSTRUMENT_FX_MAJORS_EUR_USD, "EUR / USD", "forex"),
    "GBPUSD": Instrument("GBPUSD", INSTRUMENT_FX_MAJORS_GBP_USD, "GBP / USD", "forex"),
    "USDJPY": Instrument("USDJPY", INSTRUMENT_FX_MAJORS_USD_JPY, "USD / JPY", "forex"),
    "AUDUSD": Instrument("AUDUSD", INSTRUMENT_FX_MAJORS_AUD_USD, "AUD / USD", "forex"),
    "NZDUSD": Instrument("NZDUSD", INSTRUMENT_FX_MAJORS_NZD_USD, "NZD / USD", "forex"),
    "USDCAD": Instrument("USDCAD", INSTRUMENT_FX_MAJORS_USD_CAD, "USD / CAD", "forex"),
    "USDCHF": Instrument("USDCHF", INSTRUMENT_FX_MAJORS_USD_CHF, "USD / CHF", "forex"),
    # FX crosses
    "EURJPY": Instrument("EURJPY", INSTRUMENT_FX_CROSSES_EUR_JPY, "EUR / JPY", "forex"),
    "GBPJPY": Instrument("GBPJPY", INSTRUMENT_FX_CROSSES_GBP_JPY, "GBP / JPY", "forex"),
    "AUDJPY": Instrument("AUDJPY", INSTRUMENT_FX_CROSSES_AUD_JPY, "AUD / JPY", "forex"),
    "NZDJPY": Instrument("NZDJPY", INSTRUMENT_FX_CROSSES_NZD_JPY, "NZD / JPY", "forex"),
    "CADJPY": Instrument("CADJPY", INSTRUMENT_FX_CROSSES_CAD_JPY, "CAD / JPY", "forex"),
    "CHFJPY": Instrument("CHFJPY", INSTRUMENT_FX_CROSSES_CHF_JPY, "CHF / JPY", "forex"),
    "EURGBP": Instrument("EURGBP", INSTRUMENT_FX_CROSSES_EUR_GBP, "EUR / GBP", "forex"),
    "EURAUD": Instrument("EURAUD", INSTRUMENT_FX_CROSSES_EUR_AUD, "EUR / AUD", "forex"),
    "EURCHF": Instrument("EURCHF", INSTRUMENT_FX_CROSSES_EUR_CHF, "EUR / CHF", "forex"),
    "GBPCHF": Instrument("GBPCHF", INSTRUMENT_FX_CROSSES_GBP_CHF, "GBP / CHF", "forex"),
    # Crypto
    "BTCUSD": Instrument("BTCUSD", INSTRUMENT_VCCY_BTC_USD, "Bitcoin / USD", "crypto"),
    "ETHUSD": Instrument("ETHUSD", INSTRUMENT_VCCY_ETH_USD, "Ethereum / USD", "crypto"),
    # Indices
    "US500":  Instrument("US500",  INSTRUMENT_IDX_AMERICA_E_SANDP_500, "S&P 500", "index"),
    "NAS100": Instrument("NAS100", INSTRUMENT_IDX_AMERICA_E_NQ_100, "Nasdaq 100", "index"),
    "US30":   Instrument("US30",   INSTRUMENT_IDX_AMERICA_E_D_J_IND, "Dow Jones 30", "index"),
    "GER40":  Instrument("GER40",  INSTRUMENT_IDX_EUROPE_E_DAAX, "DAX 40", "index"),
    "EU50":   Instrument("EU50",   INSTRUMENT_IDX_EUROPE_E_DJE50XX, "Euro Stoxx 50", "index"),
}


# ── Timeframes ────────────────────────────────────────────────────────────────

# Names exposed externally → pandas resample rule. We always pull M1 from
# Dukascopy and resample locally — Dukascopy can serve other intervals
# directly but its native resampling is server-side and slower for the
# small windows we care about here.
SUPPORTED_TIMEFRAMES: dict[str, str] = {
    "M1":  "1min",
    "M5":  "5min",
    "M15": "15min",
    "H1":  "1h",
    "H4":  "4h",
    "D1":  "1D",
}


# ── Dukascopy fetch ────────────────────────────────────────────────────────────

def fetch_m1(symbol: str, start: datetime, end: datetime) -> pd.DataFrame:
    """Download M1 BID candles for ``symbol`` between ``start`` and ``end``.

    Returns a DataFrame indexed by UTC timestamp with columns
    ``[open, high, low, close, volume]``. Empty DataFrame if nothing is
    available (e.g. weekends for FX). ``start``/``end`` must be tz-aware UTC.
    """
    if symbol not in SUPPORTED_INSTRUMENTS:
        raise ValueError(f"Unsupported symbol: {symbol}")
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end must be tz-aware UTC datetimes")

    inst = SUPPORTED_INSTRUMENTS[symbol]
    df = dukascopy_python.fetch(
        inst.duka_id,
        dukascopy_python.INTERVAL_MIN_1,
        dukascopy_python.OFFER_SIDE_BID,
        start.astimezone(timezone.utc),
        end.astimezone(timezone.utc),
    )
    if df is None or df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    return df[["open", "high", "low", "close", "volume"]]


# ── Resampling ─────────────────────────────────────────────────────────────────

_OHLCV_AGG = {
    "open": "first",
    "high": "max",
    "low": "min",
    "close": "last",
    "volume": "sum",
}


def resample(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Resample an M1 OHLCV DataFrame into one of ``SUPPORTED_TIMEFRAMES``.

    Pass-through for ``M1`` so callers can use one code path. Empty groups
    (gaps in M1 — weekends, holidays) are dropped so the output stays a
    contiguous candle stream.
    """
    if timeframe not in SUPPORTED_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if timeframe == "M1" or df.empty:
        return df

    rule = SUPPORTED_TIMEFRAMES[timeframe]
    out = (
        df.resample(rule, label="left", closed="left")
        .agg(_OHLCV_AGG)
        .dropna(subset=["open"])
    )
    return out


# ── Per-bar in-memory cache ────────────────────────────────────────────────────
# Cache key is ``(symbol, minute_epoch)`` so overlapping requests share data:
# user A pulled minutes 10–20, user B asks for 15–25 → only 20–25 hit the
# network. Same gain when one user changes timeframe (the wider H1 window is
# a superset of the M1 window).
#
# Eviction: simple LRU via ``OrderedDict.move_to_end``. Concurrent identical
# fetches dedupe through ``_INFLIGHT`` — only one thread actually fetches,
# the rest wait on the same Event.

_BAR_CACHE: "OrderedDict[tuple[str, int], dict[str, float]]" = OrderedDict()
_BAR_CACHE_LOCK = Lock()

# (symbol, range_start, range_end) → Event signalled when the fetch finishes.
# Ranges are deduped per-call, not per-bar — collisions are rare enough that
# storing 86k events for a wide window isn't worth it.
_INFLIGHT: dict[tuple[str, int, int], Event] = {}
_INFLIGHT_LOCK = Lock()

_CACHE_HITS = 0
_CACHE_MISSES = 0


def _floor_to_minute(ts: int) -> int:
    return ts - (ts % _MINUTE)


def _scan_cache(
    symbol: str, start_min: int, end_min: int
) -> tuple[list[tuple[int, int]], list[dict[str, float] | None]]:
    """Single pass over the requested minute range, holding the cache lock
    once. Returns ``(missing_ranges, bars)`` where ``bars`` mirrors the
    requested grid (``None`` for missing minutes) and ``missing_ranges`` is
    a list of inclusive ``(rs, re)`` gaps.

    Keeping reads + LRU bumps + miss/hit counting in one walk avoids
    re-walking the grid for ``_read_window`` and stops minute-granular
    lock thrash on wide windows.
    """
    global _CACHE_HITS, _CACHE_MISSES

    bars: list[dict[str, float] | None] = []
    ranges: list[tuple[int, int]] = []
    run_start: int | None = None
    run_end: int | None = None
    hits = 0
    misses = 0

    with _BAR_CACHE_LOCK:
        t = start_min
        while t <= end_min:
            bar = _BAR_CACHE.get((symbol, t))
            if bar is None:
                misses += 1
                bars.append(None)
                if run_start is None:
                    run_start = t
                run_end = t
            else:
                hits += 1
                _BAR_CACHE.move_to_end((symbol, t))
                bars.append(bar)
                if run_start is not None:
                    ranges.append((run_start, run_end))  # type: ignore[arg-type]
                    run_start = None
                    run_end = None
            t += _MINUTE
        if run_start is not None:
            ranges.append((run_start, run_end))  # type: ignore[arg-type]

    _CACHE_HITS += hits
    _CACHE_MISSES += misses
    return ranges, bars


def _store_bars(symbol: str, df: pd.DataFrame) -> None:
    """Insert every bar from ``df`` into the cache and evict the oldest
    entries until we're back under the cap. Single lock for the whole
    batch."""
    if df.empty:
        return
    with _BAR_CACHE_LOCK:
        for ts, row in df.iterrows():
            minute_ts = int(ts.timestamp())
            key = (symbol, minute_ts)
            _BAR_CACHE[key] = {
                "open":   float(row["open"]),
                "high":   float(row["high"]),
                "low":    float(row["low"]),
                "close":  float(row["close"]),
                "volume": float(row["volume"]),
            }
            _BAR_CACHE.move_to_end(key)
        while len(_BAR_CACHE) > _BAR_CACHE_MAXSIZE:
            _BAR_CACHE.popitem(last=False)


def _fetch_with_dedup(symbol: str, rs: int, re: int) -> None:
    """Fetch a contiguous minute range from Dukascopy, ensuring concurrent
    callers asking for the *same* range only trigger one network call.
    Late callers wait on an ``Event`` then read straight out of the cache.
    """
    key = (symbol, rs, re)
    waiter: Event | None = None
    with _INFLIGHT_LOCK:
        if key in _INFLIGHT:
            waiter = _INFLIGHT[key]
        else:
            _INFLIGHT[key] = Event()

    if waiter is not None:
        # Another thread is already fetching this range — block until it
        # finishes, then return. The cache will have the bars by the time
        # ``_read_assembled`` runs.
        waiter.wait(timeout=30)
        return

    try:
        start = datetime.fromtimestamp(rs, tz=timezone.utc)
        # Dukascopy treats the upper bound as exclusive; bump by a minute so
        # bar at ``re`` is included.
        end = datetime.fromtimestamp(re + _MINUTE, tz=timezone.utc)
        df = fetch_m1(symbol, start, end)
        _store_bars(symbol, df)
    finally:
        with _INFLIGHT_LOCK:
            ev = _INFLIGHT.pop(key, None)
        if ev is not None:
            ev.set()


def _bars_to_frame(times: list[int], bars: list[dict[str, float] | None]) -> pd.DataFrame:
    """Stitch a list of (possibly missing) bars into a DataFrame, skipping
    minutes that are still ``None`` after the fetch (genuine Dukascopy gaps
    like weekends)."""
    rows: list[dict[str, float]] = []
    kept_times: list[int] = []
    for t, bar in zip(times, bars):
        if bar is not None:
            rows.append(bar)
            kept_times.append(t)
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"])
    df.index = pd.DatetimeIndex(pd.to_datetime(kept_times, unit="s", utc=True), name="timestamp")
    return df


def get_candles(symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
    """Pull M1 covering [start, end], resample to ``timeframe``.

    Per-bar cache: only minutes not already in memory are fetched from
    Dukascopy. Two replays with overlapping windows share data; switching
    timeframe on the same trade reuses the M1 bars across the (now wider)
    window.
    """
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end must be tz-aware UTC datetimes")

    start_min = _floor_to_minute(int(start.astimezone(timezone.utc).timestamp()))
    end_min = _floor_to_minute(int(end.astimezone(timezone.utc).timestamp()))
    if start_min > end_min:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    # Pass 1: locate gaps and read whatever's already cached.
    missing, bars = _scan_cache(symbol, start_min, end_min)

    # Backfill each gap in one Dukascopy round-trip per gap.
    for rs, re in missing:
        try:
            _fetch_with_dedup(symbol, rs, re)
        except Exception:
            logger.exception("Dukascopy fetch failed for %s %d..%d", symbol, rs, re)
            # Keep going — partial data is better than 500ing the request.

    # Pass 2: re-read just the previously-missing minutes (the rest is
    # already in ``bars`` from pass 1). Cheap because the lock is held once.
    if missing:
        with _BAR_CACHE_LOCK:
            for i, t in enumerate(range(start_min, end_min + _MINUTE, _MINUTE)):
                if bars[i] is None:
                    bar = _BAR_CACHE.get((symbol, t))
                    if bar is not None:
                        bars[i] = bar
                        _BAR_CACHE.move_to_end((symbol, t))

    times = list(range(start_min, end_min + _MINUTE, _MINUTE))
    m1 = _bars_to_frame(times, bars)
    return resample(m1, timeframe)


# ── Cache introspection / admin ────────────────────────────────────────────────

@dataclass
class CacheInfo:
    bars: int
    maxsize: int
    hits: int
    misses: int


def cache_info() -> CacheInfo:
    """Snapshot of the bar cache state. Exposed for debugging and a
    potential future ``/_cache`` admin endpoint."""
    return CacheInfo(
        bars=len(_BAR_CACHE),
        maxsize=_BAR_CACHE_MAXSIZE,
        hits=_CACHE_HITS,
        misses=_CACHE_MISSES,
    )


def clear_cache() -> None:
    """Drop all cached bars. Used by tests."""
    global _CACHE_HITS, _CACHE_MISSES
    with _BAR_CACHE_LOCK:
        _BAR_CACHE.clear()
    with _INFLIGHT_LOCK:
        _INFLIGHT.clear()
    _CACHE_HITS = 0
    _CACHE_MISSES = 0


def set_cache_capacity(n: int) -> None:
    """Resize the cache. Tests use this to force eviction without filling
    the production-sized cache; production never calls it."""
    global _BAR_CACHE_MAXSIZE
    with _BAR_CACHE_LOCK:
        _BAR_CACHE_MAXSIZE = n
        while len(_BAR_CACHE) > _BAR_CACHE_MAXSIZE:
            _BAR_CACHE.popitem(last=False)
