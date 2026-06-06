"""Helpers shared by the broker sync engines (mt5/bybit/binance/ctrader).

Anything that's identical across drivers and not specific to one broker's
protocol lives here. Currently just :func:`calc_session`, which classifies
a trade's open time into a coarse trading-session bucket used for analytics.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo


def calc_session(open_time: Optional[datetime], tz: str = "UTC") -> Optional[str]:
    """Classify a trade's open time into a trading-session bucket, in the
    ACCOUNT's local timezone.

    Buckets are coarse and overlap-free:
    ``night`` (00-05), ``morning`` (06-11), ``day`` (12-16), ``evening`` (17-23).

    ``open_time`` is stored as UTC; a naive value (SQLite strips tzinfo) is
    treated as UTC. ``tz`` is the account's IANA timezone (default ``"UTC"``);
    an unknown/empty zone falls back to UTC. Returns ``None`` when ``open_time``
    is missing.
    """
    if not open_time:
        return None
    dt = open_time if open_time.tzinfo is not None else open_time.replace(tzinfo=timezone.utc)
    try:
        h = dt.astimezone(ZoneInfo(tz or "UTC")).hour
    except Exception:
        h = dt.astimezone(timezone.utc).hour
    if h < 6:
        return "night"
    if h < 12:
        return "morning"
    if h < 17:
        return "day"
    return "evening"
