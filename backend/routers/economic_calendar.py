from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Query, Request, HTTPException, Response
from sqlalchemy.orm import Session
from typing import List, Optional

from ..database import get_db
from ..models import EconomicEvent
from ..schemas import EconomicEventOut
from ..rate_limit import economic_calendar_limiter

router = APIRouter(prefix="/economic-calendar", tags=["economic-calendar"])

_MAX_WINDOW = timedelta(days=70)  # bound query size


def _parse_iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date")
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@router.get("/events", response_model=List[EconomicEventOut])
def list_events(
    request: Request,
    response: Response,
    from_: Optional[str] = Query(default=None, alias="from"),
    to: Optional[str] = None,
    currencies: Optional[str] = None,
    impact: Optional[str] = None,
    db: Session = Depends(get_db),
):
    # IP rate limit (this endpoint is public / unauthenticated).
    ip = request.client.host if request.client else "unknown"
    if economic_calendar_limiter.is_limited(ip):
        retry = economic_calendar_limiter.retry_after(ip) or 1
        raise HTTPException(status_code=429, detail="Too many requests",
                            headers={"Retry-After": str(retry)})
    economic_calendar_limiter.record(ip)

    start = _parse_iso(from_) or (datetime.now(timezone.utc) - timedelta(days=7))
    end = _parse_iso(to) or (datetime.now(timezone.utc) + timedelta(days=14))
    if end < start:
        raise HTTPException(status_code=400, detail="`to` must be after `from`")
    if end - start > _MAX_WINDOW:
        end = start + _MAX_WINDOW

    q = db.query(EconomicEvent).filter(
        EconomicEvent.event_time_utc >= start,
        EconomicEvent.event_time_utc <= end,
    )
    if currencies:
        wanted = [c.strip().upper() for c in currencies.split(",") if c.strip()]
        if wanted:
            q = q.filter(EconomicEvent.currency.in_(wanted))
    if impact:
        levels = [i.strip().lower() for i in impact.split(",") if i.strip()]
        if levels:
            q = q.filter(EconomicEvent.impact.in_(levels))

    events = q.order_by(EconomicEvent.event_time_utc.asc()).limit(2000).all()
    response.headers["Cache-Control"] = "public, max-age=300"
    return events
