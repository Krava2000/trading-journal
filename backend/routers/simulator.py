"""Trade Replay + Simulator API.

Phase 1 (Replay) only needs the read endpoints exposed here:
- ``GET /simulator/instruments`` — what's available
- ``GET /simulator/candles`` — OHLCV for a window

Phase 2 will add ``POST /simulator/save-trade`` to persist a finished
simulation as a regular ``Trade`` row. Stub left out until that phase.

All endpoints are gated to Pro+: the entire feature is a Pro perk per the
product spec, so we reject early rather than serving partial data and
leaving the gating to the frontend.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import List, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import dukascopy_service as ds
from .. import historical_data as hd

logger = logging.getLogger(__name__)
from ..auth import get_effective_user
from ..database import get_db
from ..models import User
from ..plan_utils import require_pro
from ..symbol_mapping import resolve_symbol

router = APIRouter(prefix="/simulator", tags=["simulator"])

# Per-timeframe window cap. Dukascopy fetch cost scales with the number of
# minute-bars it has to deliver — 60 days of M1 is ~86k candles, but H4 over
# the same span is 360. So we let coarse timeframes pull a much wider window
# (e.g. a multi-week H4 trade still fits inside the 5y limit) while keeping
# M1 tight enough that a typo doesn't trigger an enormous fetch.
_MAX_WINDOW_DAYS_BY_TF: dict[str, int] = {
    "M1":  14,    # ~20k bars max — sliced to 5000 for the response
    "M5":  60,
    "M15": 180,
    "H1":  365,
    "H4":  1825,  # 5 years
    "D1":  3650,  # 10 years — daily bars stay well under the 5000-row cap
    "W1":  365 * 50,   # 50 years of weekly = ~2600 bars
    "MN1": 365 * 100,  # 100 years of monthly = ~1200 bars
}

# Hard cap on rows in the response. H4 over years stays well under this; M1
# over months would chew through memory. 5000 covers any sensible replay.
_MAX_RESPONSE_ROWS = 5000


# ── Schemas ────────────────────────────────────────────────────────────────────

class InstrumentOut(BaseModel):
    symbol: str
    display_name: str
    asset_class: str


class CandleOut(BaseModel):
    """Lightweight-charts wants ``time`` as a UNIX seconds integer; the
    frontend handles formatting. ``volume`` is float because Dukascopy
    reports fractional volumes for crypto."""
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class CandlesResponse(BaseModel):
    symbol: str            # canonical name actually queried
    timeframe: str
    candles: List[CandleOut]


class ReplayResolveResponse(BaseModel):
    """``/simulator/resolve`` — frontend asks 'is Replay possible for this
    broker symbol?' before enabling the button. Mirrors ``resolve_symbol``."""
    raw: str
    canonical: Optional[str]
    supported: bool


# ── Auth gate ──────────────────────────────────────────────────────────────────

def _require_pro(user: User, db: Session) -> None:
    """Reject users without an active paid plan. All simulator endpoints
    are Pro-only, so this runs at the top of every handler."""
    require_pro(db, user.id, feature="Simulator")


# ── Response serialization ───────────────────────────────────────────────────

def _df_to_candles(df: pd.DataFrame) -> list[CandleOut]:
    """Vectorized OHLCV DataFrame → ``CandleOut`` list. Shared by ``/candles``
    (dukascopy frame, time in the index) and ``/backtest-candles`` (disk frame,
    time in a ``time`` column).

    ``iterrows()`` + a ``CandleOut()`` per row is 3-10x slower than pulling each
    column to a list once and zipping — for a 3-month M1 chunk (~130k rows) that
    per-row overhead dominated response-build time. ``to_numpy(dtype=float)``
    avoids an extra copy when a column is already float64. Volume defaults to 0
    when absent.
    """
    if df.empty:
        return []
    time_src = df["time"] if "time" in df.columns else df.index
    # Resolution-independent epoch seconds. ``astype("int64")`` on a datetime is
    # resolution-DEPENDENT (ns vs us vs s): pandas 2.x infers ``datetime64[us]``
    # from python ``datetime`` objects, so a hard ``// 1_000_000_000`` divisor is
    # off by 1000x on a us frame. Normalize to tz-naive UTC (epoch is tz-agnostic;
    # a naive source is treated as UTC, matching the old per-element path), floor
    # to second resolution via ``datetime64[s]``, then to int64. ``pd.DatetimeIndex``
    # unifies the column (disk) and index (dukascopy) cases.
    dti = pd.DatetimeIndex(time_src)
    if dti.tz is not None:
        dti = dti.tz_convert("UTC").tz_localize(None)
    times = dti.to_numpy().astype("datetime64[s]").astype("int64").tolist()
    opens = df["open"].to_numpy(dtype=float).tolist()
    highs = df["high"].to_numpy(dtype=float).tolist()
    lows = df["low"].to_numpy(dtype=float).tolist()
    closes = df["close"].to_numpy(dtype=float).tolist()
    volumes = (
        df["volume"].to_numpy(dtype=float).tolist()
        if "volume" in df.columns else [0.0] * len(df)
    )
    return [
        CandleOut(time=t, open=o, high=h, low=lo, close=c, volume=v)
        for t, o, h, lo, c, v in zip(times, opens, highs, lows, closes, volumes)
    ]


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.get("/instruments", response_model=List[InstrumentOut])
def list_instruments(
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
) -> List[InstrumentOut]:
    """The fixed list of instruments the simulator has data for. Used by
    the Phase 2 simulator page (instrument picker) and by the frontend's
    Replay-availability checks."""
    _require_pro(user, db)
    return [
        InstrumentOut(symbol=i.symbol, display_name=i.display_name, asset_class=i.asset_class)
        for i in ds.SUPPORTED_INSTRUMENTS.values()
    ]


@router.get("/resolve", response_model=ReplayResolveResponse)
def resolve(
    symbol: str = Query(..., description="Broker-side symbol from the trade"),
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
) -> ReplayResolveResponse:
    """Tell the frontend whether a trade's broker symbol can be replayed.

    Frontend uses this to decide whether to render the 'Replay' button on
    a TradeModal — a 404 from /candles is a worse UX than just hiding the
    button when we know up front the symbol isn't covered.
    """
    _require_pro(user, db)
    canonical = resolve_symbol(symbol)
    return ReplayResolveResponse(
        raw=symbol,
        canonical=canonical,
        supported=canonical is not None,
    )


@router.get("/candles", response_model=CandlesResponse)
def get_candles(
    symbol: str = Query(..., description="Broker-side or canonical symbol"),
    timeframe: str = Query("M15", description="One of M1, M5, M15, H1, H4"),
    from_: datetime = Query(..., alias="from", description="UTC start (ISO 8601)"),
    to: datetime = Query(..., description="UTC end (ISO 8601)"),
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
) -> CandlesResponse:
    """Fetch M1 from Dukascopy for the window and resample to ``timeframe``.

    Per-bar in-memory cache in ``dukascopy_service`` deduplicates overlapping
    requests across users and across timeframe switches on the same trade.
    Empty windows (e.g. weekend gaps for FX) return an empty list rather
    than 500ing — the frontend renders a "no data" message.
    """
    _require_pro(user, db)

    canonical = resolve_symbol(symbol)
    if canonical is None:
        raise HTTPException(status_code=400, detail=f"Symbol {symbol!r} is not supported by the simulator")

    if timeframe not in ds.SUPPORTED_TIMEFRAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported timeframe {timeframe!r}. Use one of: {sorted(ds.SUPPORTED_TIMEFRAMES)}",
        )

    # Naive datetimes → assume UTC. Browsers can submit either form depending
    # on how the client formats; tolerate both rather than 422-ing.
    if from_.tzinfo is None:
        from_ = from_.replace(tzinfo=timezone.utc)
    if to.tzinfo is None:
        to = to.replace(tzinfo=timezone.utc)

    if from_ >= to:
        raise HTTPException(status_code=400, detail="`from` must be earlier than `to`")

    span_days = max(1, int((to - from_).total_seconds() // 86400) + 1)
    max_days = _MAX_WINDOW_DAYS_BY_TF[timeframe]
    if span_days > max_days:
        raise HTTPException(
            status_code=400,
            detail=f"Window too wide for {timeframe}; limit is {max_days} days",
        )

    df = ds.get_candles(canonical, timeframe, from_, to)
    if len(df) > _MAX_RESPONSE_ROWS:
        df = df.iloc[-_MAX_RESPONSE_ROWS:]

    candles = _df_to_candles(df)
    return CandlesResponse(symbol=canonical, timeframe=timeframe, candles=candles)


@router.get("/backtest-candles", response_model=CandlesResponse)
def get_backtest_candles(
    symbol: str = Query(..., description="Broker-side or canonical symbol"),
    timeframe: str = Query(..., description="One of M1, M5, M15, H1, H4, D1"),
    from_: datetime = Query(..., alias="from", description="UTC start (ISO 8601)"),
    to: datetime = Query(..., description="UTC end (ISO 8601)"),
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
) -> CandlesResponse:
    """Disk-first candle source for the Backtest page.

    Unlike ``/candles`` (Replay), there are **no per-TF window caps** here —
    a Pro user can ask for 5 years of M1. First read pulls from local
    parquet (filled either by the backfill CLI or by previous lazy fetches).
    Any gap between what's on disk and what was requested triggers a
    Dukascopy fetch + persist, after which subsequent calls hit disk
    instantly.

    Trade-offs vs. ``/candles``:
    - Pro: unbounded windows, fast repeat queries, no per-request Dukascopy hit.
    - Con: needs a one-time backfill (``python -m backend.historical_backfill``)
      to be useful from day one. Without it, every fresh window pays the
      Dukascopy round-trip on first call.
    """
    _require_pro(user, db)

    canonical = resolve_symbol(symbol)
    if canonical is None:
        raise HTTPException(status_code=400, detail=f"Symbol {symbol!r} is not supported")
    if timeframe not in ds.SUPPORTED_TIMEFRAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported timeframe {timeframe!r}. Use one of: {sorted(ds.SUPPORTED_TIMEFRAMES)}",
        )

    if from_.tzinfo is None:
        from_ = from_.replace(tzinfo=timezone.utc)
    if to.tzinfo is None:
        to = to.replace(tzinfo=timezone.utc)
    if from_ >= to:
        raise HTTPException(status_code=400, detail="`from` must be earlier than `to`")

    df = hd.get_candles(canonical, timeframe, from_, to)

    # Gap detection: if disk doesn't cover the full requested window, fetch
    # the missing chunk(s) and merge in. Conservative — if either end is
    # missing we re-fetch the whole window; Dukascopy's own cache absorbs
    # the duplicate work and parquet dedups on time.
    needs_fetch = (
        df.empty
        or df["time"].min() > from_ + pd.Timedelta(hours=1)  # type: ignore[operator]
        or df["time"].max() < to - pd.Timedelta(hours=1)     # type: ignore[operator]
    )
    if needs_fetch:
        try:
            df = hd.fetch_and_persist(canonical, timeframe, from_, to)
        except Exception as e:
            logger.warning("Backtest fallback fetch failed for %s/%s: %s", canonical, timeframe, e)
            # Serve what we have on disk rather than 500ing.
            df = hd.get_candles(canonical, timeframe, from_, to)

    candles = _df_to_candles(df)
    return CandlesResponse(symbol=canonical, timeframe=timeframe, candles=candles)
