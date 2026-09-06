"""Dukascopy historical-data fetcher for Trade Replay + Simulator.

Fetches at the requested interval directly (no M1 → resample funnel) and
caches whole windows in memory by ``(symbol, timeframe, start, end)``.
This keeps D1 over a year fast (one Dukascopy call returning ~250 daily
bars) and M1 over an hour fast for the same reason — both paths look
identical to the caller.

Trade-offs:
- Pro: no disk usage, no daemon, no pagination death on wide D1 windows,
  one ~simple cache layer.
- Con: overlapping requests don't share data (only exact-window matches
  hit). Acceptable for Phase 1 Replay where each trade has its own
  window; if Phase 2 simulator needs sliding-window reuse, we'll bring
  back per-bar caching at that point.
"""
from __future__ import annotations

import logging
import time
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
# Cache holds whole-window OHLCV frames keyed by (symbol, tf, start, end).
# 200 entries × ~30 KB DataFrame ≈ 6 MB max — negligible. Tune via
# ``set_cache_capacity``.
_CACHE_MAXSIZE = 200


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

# Canonical TF names → Dukascopy interval constants. Fetches go through the
# native interval so we never pull M1 just to aggregate it — D1 over a year
# is 250 native bars vs. 360k M1 bars.
_DUKA_INTERVAL_BY_TF: dict[str, str] = {
    "M1":  dukascopy_python.INTERVAL_MIN_1,
    "M5":  dukascopy_python.INTERVAL_MIN_5,
    "M15": dukascopy_python.INTERVAL_MIN_15,
    "H1":  dukascopy_python.INTERVAL_HOUR_1,
    "H4":  dukascopy_python.INTERVAL_HOUR_4,
    "D1":  dukascopy_python.INTERVAL_DAY_1,
    "W1":  dukascopy_python.INTERVAL_WEEK_1,
    "MN1": dukascopy_python.INTERVAL_MONTH_1,
}

# Public set of supported timeframe names. Used as ``in`` membership checks
# from the router; the values aren't read anywhere.
SUPPORTED_TIMEFRAMES: tuple[str, ...] = tuple(_DUKA_INTERVAL_BY_TF.keys())


# ── Dukascopy fetch ────────────────────────────────────────────────────────────

# freeserv answers an exhausted request budget with HTTP 429 and a JSON *object*
# instead of the usual list of OHLC rows:
#     {"error": "Too Many Requests (Rate limited). ..."}
# dukascopy-python 4.0.1 ignores the status code, json-decodes the body anyway
# and iterates the result as rows (``for row in lastUpdates``). Iterating a dict
# walks its *keys*, so ``row`` becomes "error" and the library's own
# ``row[0] > end_timestamp`` compares "e" against a float:
#     TypeError: '>' not supported between instances of 'str' and 'float'
# The rate limit reaches us disguised as a type error — indistinguishable from a
# real bug, and retried by the library nine times a second apart, which only
# burns more of the budget. So we wrap its single HTTP entry point and turn a
# non-row payload into a typed exception before it can reach that loop.

class DukascopyError(RuntimeError):
    """Dukascopy answered with something that isn't market data."""


class DukascopyRateLimited(DukascopyError):
    """freeserv rejected the request with its rate-limit error payload."""


class DukascopyPayloadError(DukascopyError):
    """freeserv returned a payload that isn't a list of OHLC rows."""


# ``__wrapped__`` keeps this idempotent: a module reload wraps the original
# ``_fetch`` again rather than wrapping our own wrapper (infinite recursion).
_ORIG_FETCH = getattr(dukascopy_python._fetch, "__wrapped__", dukascopy_python._fetch)


def _guarded_fetch(**kwargs):
    """``dukascopy_python._fetch`` + a payload-shape check. An empty list is
    legitimate ("no bars in this window") and passes through untouched."""
    payload = _ORIG_FETCH(**kwargs)
    if isinstance(payload, list) and all(isinstance(row, list) for row in payload):
        return payload
    detail = payload.get("error", payload) if isinstance(payload, dict) else payload
    text = str(detail)
    lowered = text.lower()
    if "rate limit" in lowered or "too many requests" in lowered:
        raise DukascopyRateLimited(text)
    raise DukascopyPayloadError(f"unexpected payload: {text:.200}")


_guarded_fetch.__wrapped__ = _ORIG_FETCH
dukascopy_python._fetch = _guarded_fetch


# Seconds to wait between attempts once a fetch comes back rate-limited.
# Measured against freeserv on 2026-09-06: the budget is ~150 requests per
# window and the 429 carries no Retry-After header, so the schedule is ours to
# pick. A lightly tripped limiter clears in ~5s, but one exhausted back-to-back
# needed a full ~70s in testing, hence the long tail. The daemon runs daily and
# nobody waits on it; a user staring at a replay chart does, so the live path
# gives up quickly and lets them retry instead.
LIVE_BACKOFF_SEC: tuple[float, ...] = (2.0, 6.0)
DAEMON_BACKOFF_SEC: tuple[float, ...] = (5.0, 15.0, 45.0, 90.0)

# The library retries internally on any exception, one second apart. At its
# default of 7 (i.e. 9 attempts) it would fire eight more requests at an
# already-exhausted budget before our backoff got a turn; 1 keeps enough
# tolerance for a transient network blip without the stampede.
_LIB_MAX_RETRIES = 1

# Indirection so tests can assert the backoff schedule without really sleeping.
_sleep = time.sleep


def fetch_native(symbol: str, timeframe: str, start: datetime, end: datetime,
                 *, backoff_sec: tuple[float, ...] | None = None) -> pd.DataFrame:
    """Fetch ``timeframe`` bars directly from Dukascopy.

    Returns a DataFrame indexed by UTC timestamp with columns
    ``[open, high, low, close, volume]``. Empty DataFrame for periods
    Dukascopy has no data for (e.g. weekend gaps for FX). ``start`` and
    ``end`` must be tz-aware UTC datetimes.

    A rate-limited fetch is retried on the ``backoff_sec`` schedule
    (``LIVE_BACKOFF_SEC`` by default; batch callers pass the more patient
    ``DAEMON_BACKOFF_SEC``) and raises ``DukascopyRateLimited`` if the budget
    still hasn't recovered by the last attempt.
    """
    if symbol not in SUPPORTED_INSTRUMENTS:
        raise ValueError(f"Unsupported symbol: {symbol}")
    if timeframe not in _DUKA_INTERVAL_BY_TF:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end must be tz-aware UTC datetimes")

    inst = SUPPORTED_INSTRUMENTS[symbol]
    schedule = LIVE_BACKOFF_SEC if backoff_sec is None else tuple(backoff_sec)
    for attempt in range(len(schedule) + 1):
        try:
            df = dukascopy_python.fetch(
                inst.duka_id,
                _DUKA_INTERVAL_BY_TF[timeframe],
                dukascopy_python.OFFER_SIDE_BID,
                start.astimezone(timezone.utc),
                end.astimezone(timezone.utc),
                max_retries=_LIB_MAX_RETRIES,
            )
            break
        except DukascopyRateLimited:
            if attempt == len(schedule):
                raise
            pause = schedule[attempt]
            logger.warning("[%s/%s] Dukascopy rate-limited; retrying in %gs",
                           symbol, timeframe, pause)
            _sleep(pause)
    if df is None or df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    return df[["open", "high", "low", "close", "volume"]]


# ── Window-level cache + concurrent-fetch dedup ────────────────────────────────
# Historical Dukascopy data is immutable, so a process-local cache is safe.
# Cache key is ``(symbol, timeframe, start_minute, end_minute)`` — epochs
# floored to the minute so requests with millisecond drift hit the same entry.
#
# ``_INFLIGHT`` covers the brief window between cache miss and cache write:
# without it, two parallel fetches for the same window would each call
# Dukascopy. With it, the second caller blocks on an Event until the first
# finishes, then reads the populated cache.

_CACHE: "OrderedDict[tuple[str, str, int, int], pd.DataFrame]" = OrderedDict()
_CACHE_LOCK = Lock()
_CACHE_HITS = 0
_CACHE_MISSES = 0

_INFLIGHT: dict[tuple[str, str, int, int], Event] = {}
_INFLIGHT_LOCK = Lock()

_MINUTE = 60  # seconds


def _floor_to_minute(ts: int) -> int:
    return ts - (ts % _MINUTE)


def _cache_get(key: tuple[str, str, int, int]) -> pd.DataFrame | None:
    global _CACHE_HITS, _CACHE_MISSES
    with _CACHE_LOCK:
        df = _CACHE.get(key)
        if df is None:
            _CACHE_MISSES += 1
            return None
        _CACHE.move_to_end(key)
        _CACHE_HITS += 1
        return df


def _cache_put(key: tuple[str, str, int, int], df: pd.DataFrame) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = df
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAXSIZE:
            _CACHE.popitem(last=False)


def get_candles(symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
    """Pull bars covering [start, end] at ``timeframe``.

    Cached by exact window (floored to minute). Identical re-requests are
    served from memory; different windows go through to Dukascopy. Two
    parallel fetches for the same window dedupe through ``_INFLIGHT``
    rather than each hitting the network.

    All input validation happens in ``fetch_native``; we don't redo it
    here.
    """
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end must be tz-aware UTC datetimes")

    start_epoch = _floor_to_minute(int(start.astimezone(timezone.utc).timestamp()))
    end_epoch = _floor_to_minute(int(end.astimezone(timezone.utc).timestamp()))
    if start_epoch >= end_epoch:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    key = (symbol, timeframe, start_epoch, end_epoch)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    # Either claim the in-flight slot ourselves or wait on an existing one.
    waiter: Event | None = None
    with _INFLIGHT_LOCK:
        if key in _INFLIGHT:
            waiter = _INFLIGHT[key]
        else:
            _INFLIGHT[key] = Event()

    if waiter is not None:
        # Another thread is already fetching this window — block briefly,
        # then re-read the cache the leader populated. 30s timeout is well
        # above any sane Dukascopy fetch.
        waiter.wait(timeout=30)
        cached = _cache_get(key)
        if cached is not None:
            return cached
        # Timeout / leader failed — fall through to a fresh fetch.

    try:
        df = fetch_native(symbol, timeframe, start, end)
        _cache_put(key, df)
        return df
    finally:
        with _INFLIGHT_LOCK:
            ev = _INFLIGHT.pop(key, None)
        if ev is not None:
            ev.set()


# ── Cache introspection / admin ────────────────────────────────────────────────

@dataclass
class CacheInfo:
    entries: int    # cached windows currently in memory
    maxsize: int
    hits: int
    misses: int


def cache_info() -> CacheInfo:
    """Snapshot of the cache state. Exposed for debugging and a potential
    future ``/_cache`` admin endpoint."""
    return CacheInfo(
        entries=len(_CACHE),
        maxsize=_CACHE_MAXSIZE,
        hits=_CACHE_HITS,
        misses=_CACHE_MISSES,
    )


def clear_cache() -> None:
    """Drop all cached windows. Used by tests."""
    global _CACHE_HITS, _CACHE_MISSES
    with _CACHE_LOCK:
        _CACHE.clear()
    with _INFLIGHT_LOCK:
        _INFLIGHT.clear()
    _CACHE_HITS = 0
    _CACHE_MISSES = 0


def set_cache_capacity(n: int) -> None:
    """Resize the cache. Tests use this to force eviction without filling
    the production-sized cache; production never calls it."""
    global _CACHE_MAXSIZE
    with _CACHE_LOCK:
        _CACHE_MAXSIZE = n
        while len(_CACHE) > _CACHE_MAXSIZE:
            _CACHE.popitem(last=False)
