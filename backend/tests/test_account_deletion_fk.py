"""Account/user deletion must succeed even on the legacy production schema,
where the trade-link / checklist FKs were created WITHOUT ON DELETE CASCADE
(the models gained ondelete="CASCADE" later and there is no FK migration).

The regular test DB (conftest) builds its schema from the current models, so its
FKs DO carry the cascade — that masks the prod failure. These tests deliberately
rebuild a no-cascade schema to reproduce production and prove the deletion does
not depend on a DB-level cascade.
"""
import contextlib
from datetime import datetime, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base
from backend.models import (
    User, Account, Trade, Tag, Confluence, Rule, ConfluenceCheckItem,
    TradeConfluence, TradeRuleCheck, TradeTag, TradeSetupCheck,
    TradeDirection, TradeStatus,
)
from backend.user_deletion import purge_user


@contextlib.contextmanager
def no_cascade_engine():
    """In-memory SQLite whose FK constraints have their ON DELETE clause stripped,
    mimicking the legacy prod schema. Restores the model metadata afterwards."""
    saved = []
    for table in Base.metadata.tables.values():
        for constraint in table.constraints:
            od = getattr(constraint, "ondelete", None)
            if od is not None:
                saved.append((constraint, od))
                constraint.ondelete = None
        for fk in table.foreign_keys:
            if fk.ondelete is not None:
                saved.append((fk, fk.ondelete))
                fk.ondelete = None
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi, _rec):
        cur = dbapi.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    try:
        Base.metadata.create_all(eng)
        yield eng
    finally:
        eng.dispose()
        for obj, od in saved:
            obj.ondelete = od


def _seed_linked_user(db, email="t@t.com", username="t"):
    """A user whose single trade carries a confluence (with a checklist item used
    on the trade), a rule check, and a tag — every trade-linked join row."""
    u = User(email=email, username=username, hashed_password="x")
    db.add(u); db.flush()
    acc = Account(user_id=u.id, name="A", initial_balance=10000.0)
    db.add(acc); db.flush()
    tr = Trade(account_id=acc.id, user_id=u.id, symbol="EURUSD",
               direction=TradeDirection.buy, status=TradeStatus.closed,
               entry_price=1.1, lots=0.1,
               open_time=datetime(2026, 1, 1, tzinfo=timezone.utc))
    db.add(tr); db.flush()
    conf = Confluence(user_id=u.id, name="FVG")
    rule = Rule(user_id=u.id, name="No FOMO")
    tag = Tag(user_id=u.id, name="Scalp")
    db.add_all([conf, rule, tag]); db.flush()
    ci = ConfluenceCheckItem(confluence_id=conf.id, name="entry confirmed")
    db.add(ci); db.flush()
    db.add_all([
        TradeConfluence(trade_id=tr.id, confluence_id=conf.id),
        TradeRuleCheck(trade_id=tr.id, rule_id=rule.id, followed=True),
        TradeTag(trade_id=tr.id, tag_id=tag.id),
        TradeSetupCheck(trade_id=tr.id, check_item_id=ci.id, followed=True),
    ])
    db.commit()
    return u.id


_ALL = (User, Account, Trade, Confluence, Rule, Tag, ConfluenceCheckItem,
        TradeConfluence, TradeRuleCheck, TradeTag, TradeSetupCheck)


def test_purge_user_succeeds_without_db_cascade():
    with no_cascade_engine() as eng:
        db = sessionmaker(bind=eng)()
        uid = _seed_linked_user(db)

        purge_user(db, db.get(User, uid))
        db.commit()  # must NOT raise a ForeignKeyViolation

        for model in _ALL:
            assert db.query(model).count() == 0, f"{model.__name__} rows left behind"
        db.close()


def test_purge_user_leaves_other_users_intact():
    with no_cascade_engine() as eng:
        db = sessionmaker(bind=eng)()
        victim = _seed_linked_user(db, email="a@a.com", username="a")
        keep = _seed_linked_user(db, email="b@b.com", username="b")

        purge_user(db, db.get(User, victim))
        db.commit()

        assert db.get(User, keep) is not None
        # The survivor keeps their confluence/rule/tag and all link rows.
        assert db.query(Confluence).filter(Confluence.user_id == keep).count() == 1
        assert db.query(Rule).filter(Rule.user_id == keep).count() == 1
        assert db.query(Tag).filter(Tag.user_id == keep).count() == 1
        assert db.query(TradeConfluence).count() == 1
        assert db.query(TradeRuleCheck).count() == 1
        assert db.query(TradeTag).count() == 1
        db.close()
