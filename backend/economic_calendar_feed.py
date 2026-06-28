"""Pure logic for the economic calendar: fetching + parsing + ingesting the
ForexFactory weekly JSON feed. No threading, no FastAPI — the testable core.

Feed shape (one element):
  {"title","country","date" (ISO 8601 w/ offset),"impact","forecast","previous","actual"}
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime as _dt, timezone
import httpx
from sqlalchemy.orm import Session

from .db_utils import upsert
from .models import EconomicEvent

logger = logging.getLogger(__name__)

FEED_URLS = [
    # ForexFactory only serves the CURRENT week as JSON on this CDN. The
    # ff_calendar_lastweek.json / ff_calendar_nextweek.json variants return 404
    # (confirmed dead from the server, curl, and an independent fetch), so we
    # ingest thisweek only. Events are never deleted, so past weeks accumulate
    # as history; each event's `actual` fills in on later polls once it resolves
    # within the current week (the only window the feed re-serves).
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
]

_IMPACT = {"high": "high", "medium": "medium", "low": "low", "holiday": "holiday"}


def _event_key(currency: str, title: str, event_time_utc: _dt) -> str:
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
        dt = _dt.fromisoformat(date_str)  # offset-aware; numeric offsets parse on 3.7+, only a 'Z' suffix needs 3.11+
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


def ingest_events(db: Session, raw_events: list[dict], prune_window: bool = False) -> int:
    """Parse + upsert a batch of feed elements. Idempotent on event_key.
    Returns the number of rows written.

    `event_key` hashes the event time, so a rescheduled ForexFactory release
    (same currency/title, new time) yields a NEW key and would otherwise pile
    up as a stale duplicate at the old time. When `prune_window` is set — only
    by the daemon after a COMPLETE fetch (all feeds OK), so the batch is the
    authoritative truth for the window it covers — any existing row inside the
    batch's [min, max] event-time span that the current feed no longer lists is
    deleted. That clears rescheduled-away and ForexFactory-cancelled events.
    Rows older than the feed window are outside [min, max] and untouched, so
    history is preserved. Pruning stays OFF for partial fetches, so a transient
    feed outage can never delete events it simply failed to re-fetch."""
    rows: list[dict] = []
    seen: set[str] = set()
    now = _dt.now(timezone.utc)
    for raw in raw_events:
        parsed = parse_event(raw)
        if parsed is None or parsed["event_key"] in seen:
            continue
        seen.add(parsed["event_key"])
        parsed["updated_at"] = now
        rows.append(parsed)
    if not rows:
        return 0
    upsert(
        db, EconomicEvent, rows,
        conflict_column="event_key",
        update_fields=["actual", "forecast", "previous", "impact", "updated_at"],
    )
    if prune_window:
        times = [r["event_time_utc"] for r in rows]
        db.query(EconomicEvent).filter(
            EconomicEvent.event_time_utc >= min(times),
            EconomicEvent.event_time_utc <= max(times),
            EconomicEvent.event_key.notin_(seen),
        ).delete(synchronize_session=False)
    db.commit()
    return len(rows)


def fetch_feeds() -> tuple[list[dict], int]:
    """GET every feed URL, concatenate the JSON arrays. Per-URL failures are
    logged and skipped so one dead feed can't sink the whole poll. Returns
    (events, ok_count) — ok_count is how many feeds returned a NON-EMPTY array.
    An empty-but-200 response (a stale/cached empty CDN body, or a week not yet
    published) does NOT count: otherwise it would push ok_count to a "complete
    fetch" and authorize pruning a window it carries no data for, silently
    deleting that whole week's previously-ingested events."""
    out: list[dict] = []
    ok = 0
    for url in FEED_URLS:
        try:
            resp = httpx.get(url, timeout=30.0)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list) and data:
                out.extend(data)
                ok += 1
        except Exception as exc:  # noqa: BLE001 — never let the daemon die
            logger.warning("economic calendar feed fetch failed for %s: %s", url, exc)
    return out, ok
