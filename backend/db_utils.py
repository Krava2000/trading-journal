"""
Database-agnostic helpers (работают с PostgreSQL и SQLite).
"""
from sqlalchemy.orm import Session


def upsert(db: Session, Model, rows: list, conflict_column: str, update_fields: list) -> None:
    """INSERT OR UPDATE — работает с PostgreSQL и SQLite."""
    if not rows:
        return
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as _insert
    else:
        from sqlalchemy.dialects.sqlite import insert as _insert

    stmt = _insert(Model).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[conflict_column],
        set_={f: getattr(stmt.excluded, f) for f in update_fields},
    )
    db.execute(stmt)


def insert_ignore(db: Session, Model, rows: list, conflict_column: str) -> int:
    """INSERT OR IGNORE — возвращает кол-во вставленных строк."""
    if not rows:
        return 0
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as _insert
    else:
        from sqlalchemy.dialects.sqlite import insert as _insert

    stmt = _insert(Model).values(rows).on_conflict_do_nothing(index_elements=[conflict_column])
    result = db.execute(stmt)
    return result.rowcount


def count_existing(db: Session, Model, column, values: list) -> int:
    """COUNT(*) WHERE column IN (values) — работает с обоими DB."""
    if not values:
        return 0
    return db.query(Model).filter(column.in_(values)).count()
