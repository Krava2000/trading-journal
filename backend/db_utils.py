"""
Database-agnostic helpers (работают с PostgreSQL и SQLite).
"""
from sqlalchemy.orm import Session


def _as_cols(conflict_column) -> list:
    """Accept a single column name or a list of names (for composite keys)."""
    return conflict_column if isinstance(conflict_column, (list, tuple)) else [conflict_column]


def _uniform_rows(Model, rows: list) -> list:
    """Normalize heterogeneous key sets for a multi-row INSERT...VALUES.

    SQLAlchemy takes the column list from the FIRST row: a later row missing
    one of those keys raises CompileError when the column has no default
    (the 2026-08-05 Binance-sync prod crash on ``trades.notes``), and a key
    absent from the first row is silently dropped for every row that does
    carry it. Fill missing keys with None — but only for columns WITHOUT a
    default, so SQLAlchemy's per-row default handling stays intact.
    """
    union: set = set()
    for r in rows:
        union.update(r)
    if all(len(r) == len(union) for r in rows):
        return rows
    cols = Model.__table__.columns
    fill = {k for k in union
            if k in cols and cols[k].default is None and cols[k].server_default is None}
    out = []
    for r in rows:
        missing = fill.difference(r)
        out.append({**r, **dict.fromkeys(missing)} if missing else r)
    return out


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

    stmt = _insert(Model).values(_uniform_rows(Model, rows))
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

    stmt = _insert(Model).values(_uniform_rows(Model, rows)).on_conflict_do_nothing(index_elements=_as_cols(conflict_column))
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
