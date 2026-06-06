"""The one-off session backfill recomputes Trade.session in each trade's
ACCOUNT timezone (for rows written before the per-account-TZ fix)."""
from datetime import datetime

from backend.backfill_session import backfill
from backend.models import User, Account, Trade, TradeDirection, TradeStatus
from backend.tests.conftest import TestSession


def _trade(account_id, user_id, open_h, session):
    return Trade(
        account_id=account_id, user_id=user_id, symbol="EURUSD",
        direction=TradeDirection.buy, status=TradeStatus.closed,
        entry_price=1.1, exit_price=1.1, lots=0.1, profit_loss=1.0,
        open_time=datetime(2026, 1, 15, open_h, 0, 0), session=session,
    )


def test_backfill_recomputes_session_in_account_timezone(client, auth_headers):
    db = TestSession()
    user = db.query(User).filter(User.username == "trader").first()
    # UTC+9 account: 23:00 UTC = 08:00 local → should become "morning"
    tokyo = Account(user_id=user.id, name="JP", initial_balance=1, currency="USD", timezone="Asia/Tokyo")
    # UTC account: session must stay correct ("evening" for 23:00)
    utc = Account(user_id=user.id, name="UTC", initial_balance=1, currency="USD", timezone="UTC")
    db.add_all([tokyo, utc])
    db.flush()
    # both rows seeded with the OLD (UTC-derived) value "evening"
    db.add(_trade(tokyo.id, user.id, 23, "evening"))   # wrong for Tokyo → should flip
    db.add(_trade(utc.id, user.id, 23, "evening"))      # correct for UTC → unchanged
    db.commit()
    tokyo_id, utc_id = tokyo.id, utc.id
    db.close()

    db = TestSession()
    checked, updated = backfill(db)
    db.close()

    assert updated == 1, "only the non-UTC trade should change"
    db = TestSession()
    tk = db.query(Trade).filter(Trade.account_id == tokyo_id).first()
    uu = db.query(Trade).filter(Trade.account_id == utc_id).first()
    db.close()
    assert tk.session == "morning"   # 23:00 UTC → 08:00 Tokyo
    assert uu.session == "evening"   # unchanged

    # idempotent — a second run changes nothing
    db = TestSession()
    _, updated2 = backfill(db)
    db.close()
    assert updated2 == 0
