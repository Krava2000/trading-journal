import json
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch
from backend.models import EconomicEvent
from backend.schemas import EconomicEventOut
from backend.economic_calendar_feed import parse_event, ingest_events
from backend import economic_calendar_feed as feed

_SAMPLE = json.loads((Path(__file__).parent / "fixtures" / "ff_calendar_sample.json").read_text())


def test_economic_event_table_and_schema(client):
    # `client` fixture pulls in conftest.reset_db → create_all builds the table.
    from backend.tests.conftest import TestSession
    db = TestSession()
    try:
        ev = EconomicEvent(
            event_key="abc123",
            title="Non-Farm Employment Change",
            currency="USD",
            impact="high",
            event_time_utc=datetime(2026, 6, 5, 12, 30, tzinfo=timezone.utc),
            actual=None, forecast="180K", previous="175K",
        )
        db.add(ev)
        db.commit()
        db.refresh(ev)
        out = EconomicEventOut.model_validate(ev)
        assert out.title == "Non-Farm Employment Change"
        assert out.currency == "USD"
        assert out.impact == "high"
        assert out.forecast == "180K"
        assert out.actual is None
        assert out.event_time_utc == datetime(2026, 6, 5, 12, 30)
    finally:
        db.close()


def test_parse_event_normalizes_to_utc_and_lowercases_impact():
    row = parse_event(_SAMPLE[0])
    assert row["title"] == "Non-Farm Employment Change"
    assert row["currency"] == "USD"
    assert row["impact"] == "high"
    # 08:30 -04:00 → 12:30 UTC
    assert row["event_time_utc"].hour == 12
    assert row["event_time_utc"].minute == 30
    assert str(row["event_time_utc"].tzinfo) in ("UTC", "datetime.timezone.utc")
    assert row["actual"] == "190K"
    assert row["forecast"] == "180K"


def test_parse_event_blank_fields_become_none():
    row = parse_event(_SAMPLE[1])   # actual is ""
    assert row["actual"] is None
    row2 = parse_event(_SAMPLE[2])  # forecast is ""
    assert row2["forecast"] is None


def test_parse_event_key_is_stable_and_deterministic():
    a = parse_event(_SAMPLE[0])["event_key"]
    b = parse_event(_SAMPLE[0])["event_key"]
    assert a == b and len(a) == 40  # sha1 hex


def test_parse_event_holiday_impact():
    row = parse_event(_SAMPLE[3])
    assert row["impact"] == "holiday"


def test_parse_event_rejects_missing_required_fields():
    assert parse_event({"title": "", "country": "USD", "date": "2026-06-05T08:30:00-04:00"}) is None
    assert parse_event({"title": "X", "country": "USD", "date": "not-a-date"}) is None


def test_ingest_is_idempotent_and_updates_actual():
    from backend.tests.conftest import TestSession
    db = TestSession()
    try:
        # First poll: NFP with no actual yet.
        before = dict(_SAMPLE[0]); before["actual"] = ""
        n1 = ingest_events(db, [before])
        assert n1 == 1
        assert db.query(EconomicEvent).count() == 1
        assert db.query(EconomicEvent).first().actual is None

        # Second poll, same event, actual now released.
        n2 = ingest_events(db, [_SAMPLE[0]])  # actual "190K"
        assert n2 == 1
        assert db.query(EconomicEvent).count() == 1            # no duplicate
        assert db.query(EconomicEvent).first().actual == "190K"  # updated in place
    finally:
        db.close()


def _raw(title, currency, date_iso, impact="high", actual="", forecast="", previous=""):
    return {"title": title, "country": currency, "date": date_iso, "impact": impact,
            "actual": actual, "forecast": forecast, "previous": previous}


def test_ingest_prune_window_removes_rescheduled_and_cancelled():
    from backend.tests.conftest import TestSession
    db = TestSession()
    try:
        # A "complete" first poll spanning the week: edge anchors keep the
        # prune window wide, plus an NFP and a mid-week event.
        early = _raw("Week Open", "USD", "2026-06-01T00:00:00+00:00")
        nfp = _raw("NFP", "USD", "2026-06-05T12:30:00+00:00")
        mid = _raw("Mid Event", "EUR", "2026-06-05T18:00:00+00:00")
        late = _raw("Week Close", "USD", "2026-06-07T23:00:00+00:00")
        ingest_events(db, [early, nfp, mid, late], prune_window=True)
        assert db.query(EconomicEvent).count() == 4

        # Next complete poll: NFP rescheduled 12:30 → 13:30 (new key), 'mid'
        # cancelled (absent). Window [06-01 00:00, 06-07 23:00] covers both.
        nfp_moved = _raw("NFP", "USD", "2026-06-05T13:30:00+00:00")
        ingest_events(db, [early, nfp_moved, late], prune_window=True)

        rows = {(e.title, e.event_time_utc.hour) for e in db.query(EconomicEvent).all()}
        assert db.query(EconomicEvent).count() == 3
        assert ("NFP", 13) in rows            # rescheduled row present
        assert ("NFP", 12) not in rows        # stale old-time row pruned
        assert ("Mid Event", 18) not in rows  # cancelled event pruned
        assert ("Week Open", 0) in rows       # still-listed rows kept
        assert ("Week Close", 23) in rows
    finally:
        db.close()


def test_ingest_without_prune_keeps_existing_rows():
    # Default prune_window=False (partial fetch / non-daemon caller): a
    # rescheduled event coexists with the old row — nothing is ever deleted,
    # so a transient feed outage cannot wipe events it failed to re-fetch.
    from backend.tests.conftest import TestSession
    db = TestSession()
    try:
        ingest_events(db, [_raw("NFP", "USD", "2026-06-05T12:30:00+00:00")])
        ingest_events(db, [_raw("NFP", "USD", "2026-06-05T13:30:00+00:00")])
        assert db.query(EconomicEvent).count() == 2  # both retained, no prune
    finally:
        db.close()


def test_ingest_dedups_within_batch_and_skips_unusable():
    from backend.tests.conftest import TestSession
    db = TestSession()
    try:
        rows = [_SAMPLE[0], _SAMPLE[0], {"title": "", "country": "USD", "date": "x"}]
        ingest_events(db, rows)
        assert db.query(EconomicEvent).count() == 1
    finally:
        db.close()


def test_fetch_feeds_concatenates_and_swallows_errors():
    class _Resp:
        def __init__(self, data): self._data = data
        def raise_for_status(self): pass
        def json(self): return self._data

    def fake_get(url, timeout):
        if "lastweek" in url:
            return _Resp([_SAMPLE[0]])
        if "thisweek" in url:
            return _Resp([_SAMPLE[1]])
        raise RuntimeError("network down")  # nextweek fails → swallowed

    with patch.object(feed.httpx, "get", side_effect=fake_get):
        events, ok = feed.fetch_feeds()
    assert len(events) == 2  # lastweek + thisweek; nextweek error ignored
    assert ok == 2           # only two feeds succeeded → caller skips pruning


def test_fetch_feeds_empty_200_does_not_count_as_complete():
    # An empty-but-200 feed (stale CDN body / week not yet published) must NOT
    # count toward ok, or it would authorize pruning a week it has no data for.
    class _Resp:
        def __init__(self, data): self._data = data
        def raise_for_status(self): pass
        def json(self): return self._data

    def fake_get(url, timeout):
        if "thisweek" in url:
            return _Resp([])            # transient empty 200 for the middle week
        return _Resp([_SAMPLE[0]])

    with patch.object(feed.httpx, "get", side_effect=fake_get):
        events, ok = feed.fetch_feeds()
    assert len(events) == 2  # lastweek + nextweek carry data
    assert ok == 2           # the empty thisweek feed is NOT counted → no prune


def test_run_once_does_not_prune_on_incomplete_fetch(monkeypatch):
    # End-to-end guard: when a feed comes back empty (ok < len(FEED_URLS)),
    # run_once must NOT prune, so a transiently-missing week is not wiped.
    import backend.economic_calendar_refresh as refresh
    from backend.tests.conftest import TestSession
    db = TestSession()
    try:
        early = _raw("Week Open", "USD", "2026-06-01T00:00:00+00:00")
        mid = _raw("Mid Event", "EUR", "2026-06-04T12:00:00+00:00")
        late = _raw("Week Close", "USD", "2026-06-07T23:00:00+00:00")
        # Complete poll seeds the full week (ok == 3 → prune on, nothing stale).
        monkeypatch.setattr(refresh, "fetch_feeds", lambda: ([early, mid, late], 3))
        refresh.run_once(db)
        assert db.query(EconomicEvent).count() == 3

        # Incomplete poll: middle feed empty (ok == 2). 'mid' is absent but its
        # time is bracketed by early/late — pruning MUST stay off so it survives.
        monkeypatch.setattr(refresh, "fetch_feeds", lambda: ([early, late], 2))
        refresh.run_once(db)
        assert db.query(EconomicEvent).count() == 3  # mid NOT deleted
    finally:
        db.close()


def test_refresh_run_once_ingests(monkeypatch):
    from backend.tests.conftest import TestSession
    import backend.economic_calendar_refresh as refresh

    monkeypatch.setattr(refresh, "fetch_feeds", lambda: ([_SAMPLE[0], _SAMPLE[2]], 3))
    db = TestSession()
    try:
        written = refresh.run_once(db)
        assert written == 2
        assert db.query(EconomicEvent).count() == 2
    finally:
        db.close()


def test_refresh_thread_is_noop_under_pytest():
    import backend.economic_calendar_refresh as refresh
    refresh.start_refresh_thread()  # pytest guard → returns without starting
    assert refresh._thread is None


def _seed(db):
    from backend.models import EconomicEvent
    rows = [
        EconomicEvent(event_key="k1", title="NFP", currency="USD", impact="high",
                      event_time_utc=datetime(2026, 6, 5, 12, 30, tzinfo=timezone.utc)),
        EconomicEvent(event_key="k2", title="ECB Rate", currency="EUR", impact="high",
                      event_time_utc=datetime(2026, 6, 6, 11, 45, tzinfo=timezone.utc)),
        EconomicEvent(event_key="k3", title="Retail Sales", currency="USD", impact="low",
                      event_time_utc=datetime(2026, 6, 7, 12, 30, tzinfo=timezone.utc)),
    ]
    db.add_all(rows); db.commit()


def test_events_endpoint_is_public_and_filters(client):
    from backend.tests.conftest import TestSession
    db = TestSession(); _seed(db); db.close()

    # No auth header — must still work.
    r = client.get("/api/economic-calendar/events",
                   params={"from": "2026-06-01T00:00:00Z", "to": "2026-06-30T00:00:00Z"})
    assert r.status_code == 200
    assert len(r.json()) == 3
    assert r.headers.get("cache-control", "").startswith("public")

    r2 = client.get("/api/economic-calendar/events",
                    params={"from": "2026-06-01T00:00:00Z", "to": "2026-06-30T00:00:00Z",
                            "currencies": "USD", "impact": "high"})
    titles = [e["title"] for e in r2.json()]
    assert titles == ["NFP"]  # USD + high only, ordered by time


def test_events_endpoint_orders_by_time(client):
    from backend.tests.conftest import TestSession
    db = TestSession(); _seed(db); db.close()
    r = client.get("/api/economic-calendar/events",
                   params={"from": "2026-06-01T00:00:00Z", "to": "2026-06-30T00:00:00Z"})
    times = [e["event_time_utc"] for e in r.json()]
    assert times == sorted(times)


def test_events_endpoint_rate_limited(client):
    params = {"from": "2026-06-01T00:00:00Z", "to": "2026-06-30T00:00:00Z"}
    last = None
    for _ in range(125):
        last = client.get("/api/economic-calendar/events", params=params)
    assert last.status_code == 429
    assert "Retry-After" in last.headers
