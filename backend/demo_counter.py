"""Daily demo-login counter backed by a single JSON file.

Why not a DB table: the counter is transient, one row per day, and we never
need to query history over time ranges — a ~1KB JSON file is enough. Why
not in-memory: uvicorn restarts wipe today's number.

File shape: ``{"2026-04-15": 42, "2026-04-14": 17}``. Old days beyond
``_RETENTION_DAYS`` are dropped on every bump so the file stays tiny.

Concurrency: we run a single uvicorn worker in production, so a simple
``threading.Lock`` is enough. The read-modify-write is serialized within
one process; cross-process safety would require fcntl/msvcrt file locks
and isn't warranted here.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_FILE_PATH = Path(__file__).parent / "demo_counters.json"
_RETENTION_DAYS = 30
_lock = threading.Lock()


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _load() -> dict[str, int]:
    if not _FILE_PATH.exists():
        return {}
    try:
        with _FILE_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        # Be defensive about hand-edits / truncated writes.
        if not isinstance(data, dict):
            return {}
        return {str(k): int(v) for k, v in data.items() if isinstance(v, (int, float))}
    except (json.JSONDecodeError, OSError, ValueError) as e:
        logger.warning("demo_counter: failed to read %s (%s) — treating as empty", _FILE_PATH, e)
        return {}


def _save(data: dict[str, int]) -> None:
    tmp = _FILE_PATH.with_suffix(".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f)
        tmp.replace(_FILE_PATH)  # atomic on POSIX; Windows best-effort.
    except OSError as e:
        logger.warning("demo_counter: failed to write %s (%s)", _FILE_PATH, e)
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _prune(data: dict[str, int]) -> dict[str, int]:
    """Drop entries older than ``_RETENTION_DAYS`` to keep the file tiny.
    Uses lexical comparison — safe for ISO-format YYYY-MM-DD keys."""
    today = datetime.now(timezone.utc).date()
    cutoff = (today.replace(day=1) if today.day > 0 else today).isoformat()  # placeholder for typing
    from datetime import timedelta as _td
    cutoff = (today - _td(days=_RETENTION_DAYS)).isoformat()
    return {k: v for k, v in data.items() if k >= cutoff}


def bump() -> int:
    """Increment today's counter and return the new value."""
    with _lock:
        data = _prune(_load())
        today = _today()
        data[today] = data.get(today, 0) + 1
        _save(data)
        return data[today]


def today_count() -> int:
    """Read today's counter without modifying it."""
    with _lock:
        return _load().get(_today(), 0)
