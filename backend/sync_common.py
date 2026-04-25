"""Helpers shared by the broker sync engines (mt5/bybit/binance/ctrader).

Anything that's identical across drivers and not specific to one broker's
protocol lives here. Currently just :func:`calc_session`, which classifies
a UTC hour into a coarse trading-session bucket used for analytics.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional


def calc_session(open_time: Optional[datetime]) -> Optional[str]:
    """Classify a UTC datetime into a trading-session bucket.

    Buckets are coarse and overlap-free:
    ``night`` (00-05), ``morning`` (06-11), ``day`` (12-16), ``evening`` (17-23).
    Returns ``None`` when ``open_time`` is missing.
    """
    if not open_time:
        return None
    h = open_time.hour
    if h < 6:
        return "night"
    if h < 12:
        return "morning"
    if h < 17:
        return "day"
    return "evening"
