"""calc_session must bucket a trade's open time in the ACCOUNT's timezone, not
raw UTC — otherwise by_session analytics mislabels trades for non-UTC accounts.
"""
from datetime import datetime, timezone

from backend.sync_common import calc_session


def test_utc_buckets():
    assert calc_session(datetime(2026, 1, 15, 3, 0, tzinfo=timezone.utc)) == "night"
    assert calc_session(datetime(2026, 1, 15, 9, 0, tzinfo=timezone.utc)) == "morning"
    assert calc_session(datetime(2026, 1, 15, 14, 0, tzinfo=timezone.utc)) == "day"
    assert calc_session(datetime(2026, 1, 15, 23, 0, tzinfo=timezone.utc)) == "evening"


def test_converts_to_account_timezone():
    dt = datetime(2026, 1, 15, 23, 0, tzinfo=timezone.utc)
    # UTC+9 → 08:00 local → morning (NOT evening)
    assert calc_session(dt, "Asia/Tokyo") == "morning"
    # UTC-5 (EST in January) → 18:00 local → evening
    assert calc_session(dt, "America/New_York") == "evening"


def test_naive_open_time_treated_as_utc():
    # SQLite returns naive UTC datetimes
    assert calc_session(datetime(2026, 1, 15, 23, 0), "Asia/Tokyo") == "morning"


def test_none_open_time():
    assert calc_session(None) is None
    assert calc_session(None, "Asia/Tokyo") is None


def test_bad_timezone_falls_back_to_utc():
    dt = datetime(2026, 1, 15, 23, 0, tzinfo=timezone.utc)
    assert calc_session(dt, "Not/AZone") == "evening"
    assert calc_session(dt, None) == "evening"
