"""Shared user/account deletion logic for admin user-delete and self-service
account-delete. Lives outside the routers so both call exactly one code path
and it can be tested against a production-like (no FK cascade) schema."""
from sqlalchemy import inspect as sa_inspect, text
from sqlalchemy.orm import Session

from .models import Account, Tag, Confluence, Rule, DailyNote, JournalTemplate
from . import upload_cleanup


def purge_user(db: Session, user) -> list:
    """Delete ``user`` and all of their data in the current transaction. Does NOT
    commit — the caller commits, then unlinks the returned uploaded-file paths.

    Confluences, Rules and Tags are deleted one object at a time via the ORM
    (not a bulk ``Query.delete()``) so their ``cascade="all, delete-orphan"``
    relationships remove the trade-link and checklist child rows explicitly.
    A bulk delete emits a single ``DELETE FROM <parent>`` and relies on a
    DB-level ON DELETE CASCADE — which legacy production databases do not have
    (they predate the model's ondelete="CASCADE" and there is no FK migration),
    so a bulk delete there raises a ForeignKeyViolation. The remaining tables
    (DailyNote/JournalTemplate) have no rows referencing them, so a bulk
    delete is safe and cheaper.
    """
    user_id = user.id

    # The Goals feature was removed but the legacy `goals` table may still exist
    # in production with a user_id FK lacking ON DELETE CASCADE — it would block
    # the user delete below. The ORM model is gone, so clear the user's rows via
    # raw SQL, but only when the table is actually present (it never is on fresh
    # DBs / the test schema). A real DB error here propagates rather than being
    # swallowed, so a failed cleanup can't silently re-surface as an FK 500.
    if sa_inspect(db.get_bind()).has_table("goals"):
        db.execute(text("DELETE FROM goals WHERE user_id = :uid"), {"uid": user_id})

    # Collect uploaded-file paths before the rows are deleted; unlink after commit.
    accounts = db.query(Account).filter(Account.user_id == user_id).all()
    trade_image_files = upload_cleanup.trade_image_paths_for_accounts(db, [a.id for a in accounts])

    # ORM-delete the parents that trade-link / checklist rows point at, so the
    # ORM cascade clears those children regardless of the DB's FK definition.
    for confluence in db.query(Confluence).filter(Confluence.user_id == user_id).all():
        db.delete(confluence)
    for rule in db.query(Rule).filter(Rule.user_id == user_id).all():
        db.delete(rule)
    for tag in db.query(Tag).filter(Tag.user_id == user_id).all():
        db.delete(tag)

    # Nothing references these; bulk delete is fine. JournalTemplate.user_id has
    # no ON DELETE CASCADE, so it must be removed before the final User delete.
    db.query(DailyNote).filter(DailyNote.user_id == user_id).delete()
    db.query(JournalTemplate).filter(JournalTemplate.user_id == user_id).delete()

    # Accounts cascade (via the ORM) to trades and their tag/confluence/rule/
    # image/setup-check link rows.
    for acc in accounts:
        db.delete(acc)
    db.delete(user)
    return trade_image_files
