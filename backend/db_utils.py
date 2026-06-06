"""
Database-agnostic helpers (работают с PostgreSQL и SQLite).
"""
from sqlalchemy.orm import Session


def _as_cols(conflict_column) -> list:
    """Accept a single column name or a list of names (for composite keys)."""
    return conflict_column if isinstance(conflict_column, (list, tuple)) else [conflict_column]


def upsert(db: Session, Model, rows: list, conflict_column, update_fields: list) -> None:
    """INSERT OR UPDATE — works with PostgreSQL and SQLite.

    ``conflict_column`` may be a string or a list/tuple for composite-key upserts.
    """
    if not rows:
        return
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as _insert
    else:
        from sqlalchemy.dialects.sqlite import insert as _insert

    stmt = _insert(Model).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=_as_cols(conflict_column),
        set_={f: getattr(stmt.excluded, f) for f in update_fields},
    )
    db.execute(stmt)


def insert_ignore(db: Session, Model, rows: list, conflict_column) -> int:
    """INSERT OR IGNORE — returns number of inserted rows."""
    if not rows:
        return 0
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as _insert
    else:
        from sqlalchemy.dialects.sqlite import insert as _insert

    stmt = _insert(Model).values(rows).on_conflict_do_nothing(index_elements=_as_cols(conflict_column))
    result = db.execute(stmt)
    return result.rowcount


def get_account_user_id(db: Session, account_id: int) -> int | None:
    """Resolve the owner of an account. Cached lookup helpers can be added
    later if this ever shows up in profiles."""
    from .models import Account
    row = db.query(Account.user_id).filter(Account.id == account_id).first()
    return row[0] if row else None


def get_account_timezone(db: Session, account_id: int) -> str:
    """Resolve an account's IANA timezone (e.g. 'Europe/Athens'). Used to bucket
    a trade's session in the account's local time. Falls back to 'UTC'."""
    from .models import Account
    row = db.query(Account.timezone).filter(Account.id == account_id).first()
    return (row[0] if row else None) or "UTC"


def count_existing(db: Session, Model, column, values: list) -> int:
    """COUNT(*) WHERE column IN (values) — работает с обоими DB."""
    if not values:
        return 0
    return db.query(Model).filter(column.in_(values)).count()
