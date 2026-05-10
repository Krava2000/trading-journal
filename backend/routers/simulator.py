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

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import dukascopy_service as ds
from ..auth import get_effective_user
from ..database import get_db
from ..models import User
from ..plan_utils import get_user_plan, is_pro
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
    if not is_pro(get_user_plan(db, user.id)):
        raise HTTPException(status_code=403, detail="Simulator requires a Pro plan")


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

    candles = [
        CandleOut(
            time=int(ts.timestamp()),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row["volume"]),
        )
        for ts, row in df.iterrows()
    ]
    return CandlesResponse(symbol=canonical, timeframe=timeframe, candles=candles)
