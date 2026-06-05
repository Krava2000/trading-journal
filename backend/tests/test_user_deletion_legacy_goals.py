"""Removing the Goals feature left the legacy `goals` table orphaned in prod
(no DROP migration). Its user_id FK has no ON DELETE CASCADE, so a user who still
has goal rows must have them cleared before the user is deleted — otherwise
account/admin deletion 500s with a ForeignKeyViolation. (The model is gone, so
the suite's metadata-rebuilt schema has no `goals` table — this test recreates
the legacy table to cover the real prod scenario.)
"""
from sqlalchemy import text

from backend.user_deletion import purge_user
from backend.models import User
from backend.tests.conftest import TestSession


def test_purge_user_succeeds_with_orphaned_legacy_goals_table(client, auth_headers):
    # A second user whose goal rows must survive — proves the DELETE is scoped.
    client.post("/api/auth/register", json={"email": "keeper@test.com", "username": "keeper", "password": "secret123"})
    db = TestSession()
    try:
        uid = db.query(User).filter(User.username == "trader").first().id
        keeper_uid = db.query(User).filter(User.username == "keeper").first().id
        db.execute(text(
            "CREATE TABLE IF NOT EXISTS goals "
            "(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), title TEXT)"
        ))
        db.execute(text("INSERT INTO goals (user_id, title) VALUES (:uid, 'legacy')"), {"uid": uid})
        db.execute(text("INSERT INTO goals (user_id, title) VALUES (:uid, 'keep')"), {"uid": keeper_uid})
        db.commit()
        db.close()

        db = TestSession()
        user = db.query(User).filter(User.id == uid).first()
        purge_user(db, user)
        db.commit()  # without the fix: IntegrityError from the leftover goals FK
        db.close()

        db = TestSession()
        assert db.query(User).filter(User.id == uid).first() is None
        assert db.execute(text("SELECT COUNT(*) FROM goals WHERE user_id = :uid"), {"uid": uid}).scalar() == 0
        # the other user's goal row is untouched
        assert db.execute(text("SELECT COUNT(*) FROM goals WHERE user_id = :uid"), {"uid": keeper_uid}).scalar() == 1
        db.close()
    finally:
        cleanup = TestSession()
        cleanup.execute(text("DROP TABLE IF EXISTS goals"))
        cleanup.commit()
        cleanup.close()
