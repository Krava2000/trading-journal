"""Daily demo-user reseed daemon.

Started from ``main.lifespan`` as a background thread. At every local
midnight (same schedule as the DB backup), wipes both demo users
(``demo`` and ``demo_en``) and recreates them with fresh pre-seeded data.

Moving the wipe+recreate out of the HTTP request path avoids two
problems that bit us in production:

* concurrent ``POST /auth/demo`` calls racing on the ``users.email``
  unique index and producing 500s;
* a later visitor wiping a still-active demo session's ``user_id``,
  which silently breaks the earlier visitor's cookies.

The daemon is single-threaded, so its reseed cycle is inherently
serialised — no lock needed.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

from .database import SessionLocal

logger = logging.getLogger(__name__)


def _seconds_until_next_midnight(now: datetime | None = None) -> float:
    now = now or datetime.now()
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (tomorrow - now).total_seconds()


def _reseed_both_langs() -> None:
    """Reseed ``demo`` and ``demo_en``. Failures on one don't block the other."""
    from .demo_seed import reseed_demo_user

    for lang in ("ru", "en"):
        db = SessionLocal()
        try:
            reseed_demo_user(db, lang=lang)
            db.commit()
            logger.info("Reseeded demo user (lang=%s)", lang)
        except Exception:
            db.rollback()
            logger.exception("Demo reseed failed (lang=%s)", lang)
        finally:
            db.close()


def start_demo_reseed_thread(stop_event: threading.Event | None = None) -> threading.Thread:
    """Start the daily demo reseed daemon."""
    stop = stop_event or threading.Event()

    def _loop():
        while not stop.is_set():
            wait_s = _seconds_until_next_midnight()
            logger.info("Next demo reseed in %.1f h", wait_s / 3600)
            if stop.wait(wait_s):
                break
            _reseed_both_langs()

    t = threading.Thread(target=_loop, daemon=True, name="demo-reseed")
    t.start()
    return t
