from datetime import datetime, timezone
from backend.models import EconomicEvent
from backend.schemas import EconomicEventOut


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
