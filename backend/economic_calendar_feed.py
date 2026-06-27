"""Pure logic for the economic calendar: fetching + parsing + ingesting the
ForexFactory weekly JSON feed. No threading, no FastAPI — the testable core.

Feed shape (one element):
  {"title","country","date" (ISO 8601 w/ offset),"impact","forecast","previous","actual"}
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

FEED_URLS = [
    "https://nfs.faireconomy.media/ff_calendar_lastweek.json",
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
]

_IMPACT = {"high": "high", "medium": "medium", "low": "low", "holiday": "holiday"}


def _event_key(currency: str, title: str, event_time_utc: datetime) -> str:
    raw = f"{currency}|{title}|{event_time_utc.isoformat()}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _clean(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


def parse_event(raw: dict) -> dict | None:
    """Normalize one feed element to a row dict, or None if unusable."""
    title = (raw.get("title") or "").strip()
    currency = (raw.get("country") or "").strip().upper()
    date_str = (raw.get("date") or "").strip()
    if not title or not currency or not date_str:
        return None
    try:
        dt = datetime.fromisoformat(date_str)  # offset-aware; numeric offsets parse on 3.7+, only a 'Z' suffix needs 3.11+
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    event_time_utc = dt.astimezone(timezone.utc)
    impact = _IMPACT.get((raw.get("impact") or "").strip().lower(), "low")
    return {
        "event_key": _event_key(currency, title, event_time_utc),
        "title": title,
        "currency": currency,
        "impact": impact,
        "event_time_utc": event_time_utc,
        "actual": _clean(raw.get("actual")),
        "forecast": _clean(raw.get("forecast")),
        "previous": _clean(raw.get("previous")),
    }
