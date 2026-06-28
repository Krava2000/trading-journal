"""Background daemon that keeps the economic_events table current.

Polls the ForexFactory thisweek feed every REFRESH_INTERVAL_SEC and upserts
(the lastweek/nextweek feeds are 404 — see economic_calendar_feed.FEED_URLS).
Past events are never deleted, so the table accumulates history over time.

Disable with ECONOMIC_CALENDAR_ENABLED=false (default) or under pytest.
"""
from __future__ import annotations

import logging
import os
import sys
import threading

from .database import SessionLocal
from .config import settings
from .economic_calendar_feed import FEED_URLS, fetch_feeds, ingest_events

logger = logging.getLogger(__name__)

REFRESH_INTERVAL_SEC = 30 * 60  # 30 minutes

_stop_event = threading.Event()
_thread: threading.Thread | None = None


def run_once(db) -> int:
    """One poll cycle: fetch all feeds and ingest. Returns rows written. Prunes
    stale (rescheduled/cancelled) rows only when every feed was fetched, so the
    batch is the authoritative truth for its window — see ingest_events."""
    raw, ok = fetch_feeds()
    return ingest_events(db, raw, prune_window=(ok == len(FEED_URLS)))


def _loop() -> None:
    while not _stop_event.is_set():
        try:
            db = SessionLocal()
            try:
                written = run_once(db)
                logger.info("economic calendar: ingested %s events", written)
            finally:
                db.close()
        except Exception as exc:  # noqa: BLE001
            logger.warning("economic calendar refresh cycle failed: %s", exc)
        _stop_event.wait(REFRESH_INTERVAL_SEC)


def _is_test_context() -> bool:
    return "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") is not None


def start_refresh_thread() -> None:
    """Start the daemon. No-op if disabled, under pytest, or already running."""
    global _thread
    if not settings.ECONOMIC_CALENDAR_ENABLED:
        logger.info("economic calendar daemon disabled (ECONOMIC_CALENDAR_ENABLED=false)")
        return
    if _is_test_context():
        return
    if _thread is not None and _thread.is_alive():
        return
    _stop_event.clear()
    _thread = threading.Thread(target=_loop, name="economic-calendar-refresh", daemon=True)
    _thread.start()
    logger.info("economic calendar daemon started (interval %ss)", REFRESH_INTERVAL_SEC)


def stop_refresh_thread() -> None:
    _stop_event.set()
    if _thread is not None:
        _thread.join(timeout=2)
