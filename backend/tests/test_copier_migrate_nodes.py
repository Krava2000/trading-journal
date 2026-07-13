from sqlalchemy import text
from backend.copier.migrate_nodes import migrate_to_nodes

def _make_old_tables(bind):
    # The test DB is a FILE (conftest: sqlite:///./test_trading.db) and reset_db
    # only drops Base.metadata tables — these legacy shapes aren't in metadata,
    # so DROP-first or a second `pytest` run hits "table already exists" /
    # duplicate PKs (review Mi5).
    for t in ("copier_master", "copier_slaves"):
        bind.execute(text(f"DROP TABLE IF EXISTS {t}"))
    bind.execute(text("""CREATE TABLE copier_master (id INTEGER PRIMARY KEY, terminal_path TEXT,
        login BIGINT, server TEXT, investor_password TEXT, enabled BOOLEAN, auto_close_orphans BOOLEAN)"""))
    bind.execute(text("""CREATE TABLE copier_slaves (id INTEGER PRIMARY KEY, name TEXT, terminal_path TEXT,
        login BIGINT, server TEXT, password TEXT, risk_pct INTEGER, deviation_points INTEGER,
        enabled BOOLEAN, margin_mode TEXT)"""))

def test_migrate_builds_tree_and_is_idempotent(db_session):
    bind = db_session.connection()
    _make_old_tables(bind)
    bind.execute(text("INSERT INTO copier_master VALUES (1,'C:/mt/A/terminal64.exe',100,'S','inv',1,0)"))
    bind.execute(text("INSERT INTO copier_slaves VALUES (1,'B','C:/mt/B/terminal64.exe',200,'S','trB',50,20,1,'hedging')"))
    bind.execute(text("INSERT INTO copier_slaves VALUES (2,'C','C:/mt/C/terminal64.exe',300,'S','trC',100,20,0,NULL)"))
    db_session.commit()
    # Session.commit() ends the transaction and releases the Connection that
    # db_session.connection() handed back above (Connection.closed becomes
    # True — confirmed empirically: further .execute() raises
    # ResourceClosedError, silently swallowed by migrate_nodes._has_rows's
    # broad except, which would make migrate_to_nodes look like a no-op
    # "skipped" run instead of actually migrating). Re-acquire a live bind;
    # this is file-backed SQLite so the just-committed rows are still there.
    bind = db_session.connection()

    r1 = migrate_to_nodes(bind)
    rows = {row.name: row for row in bind.execute(text(
        "SELECT id, parent_id, name, password, risk_pct FROM copier_nodes")).mappings()}
    # legacy copier_master has no `name` column (here and on the real
    # baebae2cc222 schema) — migrate_to_nodes hardcodes the root's name to
    # "master" (see migrate_nodes.py). The 'C:/mt/A/...' terminal_path is
    # just mnemonic flavor matching the B/C slave-name pattern, not a name
    # source.
    assert rows["master"]["parent_id"] is None and rows["master"]["password"] == "inv"  # root = investor pw
    assert rows["B"]["parent_id"] == rows["master"]["id"] and rows["B"]["password"] == "trB"
    assert rows["B"]["id"] == 1 and rows["C"]["id"] == 2                            # slave ids preserved
    assert rows["B"]["risk_pct"] == 50
    ctrl = bind.execute(text("SELECT armed FROM copier_control WHERE id=1")).scalar()
    assert ctrl in (0, False)                                                       # disarmed on migrate
    r2 = migrate_to_nodes(bind)                                                     # idempotent
    assert r2["skipped"] is True
    assert bind.execute(text("SELECT COUNT(*) FROM copier_nodes")).scalar() == 3
