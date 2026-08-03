"""End-to-end structural test for the c15cade00001 (copier_cascade_nodes)
revision: seeds the legacy (pre-cascade) copier_* schema in a disposable
SQLite DB, runs the REAL `alembic upgrade` through the copier revisions, and
proves the child-table FK was re-pointed from copier_slaves to copier_nodes
(review C1) — the exact thing a stale FK would reject on a brand-new node's
first position-map row.

This is the riskiest artifact in the copier-cascade rewrite (a destructive
restructure of a live real-money DB), so it exercises the actual Alembic
revision file rather than just migrate_to_nodes's data half (covered by
test_copier_migrate_nodes.py)."""
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import (
    BigInteger, Boolean, Column, DateTime, Float, ForeignKeyConstraint,
    Integer, MetaData, String, Table, Text, UniqueConstraint,
    create_engine, text,
)
from sqlalchemy.exc import IntegrityError

# Path from the file, not cwd: this repo's tests run from both backend/ and
# repo root. Same pattern as test_migrations.py's ALEMBIC_INI.
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def _build_legacy_schema(engine):
    """Mirrors the copier_master/copier_slaves/copier_position_map/
    copier_symbol_map/copier_log shape created by the baebae2cc222 revision
    (the prior head) — the tables c15cade00001 actually touches. (baebae2cc222
    also creates copier_commands/copier_status, but c15cade00001's upgrade()
    never references either, so they're intentionally left out here — they'd
    be inert scaffolding.) FKs are left unnamed (as baebae2cc222 leaves them)
    so this genuinely exercises the naming_convention-based drop_constraint in
    the batch_alter_table calls, not a hand-picked name that happens to
    already match.

    Deliberately dropped vs. the real revision: `server_default=text('now()')`
    on the timestamp columns. Postgres has now(); SQLite doesn't, so any
    INSERT below that omits one of those columns would raise
    "unknown function: now()" the moment SQLite evaluates the default. The
    real baebae2cc222 revision is never exercised by an actual INSERT in
    test_migrations.py (table-existence check only), so this never surfaces
    there. None of it matters here: the columns stay nullable and
    c15cade00001's batch_alter_table calls never touch created_at/updated_at."""
    meta = MetaData()
    Table(
        "copier_master", meta,
        Column("id", Integer, primary_key=True),
        Column("terminal_path", String, nullable=False),
        Column("login", BigInteger, nullable=False),
        Column("server", String, nullable=False),
        Column("investor_password", String, nullable=False),
        Column("enabled", Boolean, nullable=False, server_default=text("false")),
        Column("auto_close_orphans", Boolean, nullable=False, server_default=text("false")),
        Column("updated_at", DateTime(timezone=True)),
    )
    Table(
        "copier_slaves", meta,
        Column("id", Integer, primary_key=True),
        Column("name", String, nullable=False),
        Column("terminal_path", String, nullable=False),
        Column("login", BigInteger, nullable=False),
        Column("server", String, nullable=False),
        Column("password", String, nullable=False),
        Column("risk_pct", Integer, nullable=False, server_default=text("100")),
        Column("deviation_points", Integer, nullable=False, server_default=text("20")),
        Column("enabled", Boolean, nullable=False, server_default=text("false")),
        Column("margin_mode", String, nullable=True),
        Column("created_at", DateTime(timezone=True)),
        Column("updated_at", DateTime(timezone=True)),
    )
    Table(
        "copier_position_map", meta,
        Column("id", Integer, primary_key=True),
        Column("master_ticket", BigInteger, nullable=False),
        Column("slave_id", Integer, nullable=False),
        Column("slave_ticket", BigInteger, nullable=True),
        Column("kind", String, nullable=False),
        Column("state", String, nullable=False, server_default=text("'open'")),
        Column("symbol", String, nullable=True),
        Column("master_volume", Float, nullable=True),
        Column("slave_volume", Float, nullable=True),
        Column("created_at", DateTime(timezone=True)),
        Column("updated_at", DateTime(timezone=True)),
        ForeignKeyConstraint(["slave_id"], ["copier_slaves.id"], ondelete="CASCADE"),
        UniqueConstraint("slave_id", "master_ticket", "kind", name="uq_copier_posmap"),
    )
    Table(
        "copier_symbol_map", meta,
        Column("id", Integer, primary_key=True),
        Column("slave_id", Integer, nullable=False),
        Column("master_symbol", String, nullable=False),
        Column("slave_symbol", String, nullable=False),
        Column("source", String, nullable=False, server_default=text("'manual'")),
        ForeignKeyConstraint(["slave_id"], ["copier_slaves.id"], ondelete="CASCADE"),
        UniqueConstraint("slave_id", "master_symbol", name="uq_copier_symmap"),
    )
    Table(
        "copier_log", meta,
        Column("id", Integer, primary_key=True),
        Column("event", String, nullable=False),
        Column("master_ticket", BigInteger, nullable=True),
        Column("slave_id", Integer, nullable=True),
        Column("symbol", String, nullable=True),
        Column("action", String, nullable=True),
        Column("request", Text, nullable=True),
        Column("retcode", Integer, nullable=True),
        Column("error", Text, nullable=True),
        Column("latency_ms", Integer, nullable=True),
        Column("clamped", Boolean, nullable=False, server_default=text("false")),
        Column("created_at", DateTime(timezone=True)),
    )
    meta.create_all(engine)


def test_upgrade_repoints_child_fk_to_nodes(tmp_path, monkeypatch):
    dbpath = tmp_path / "mig.db"
    url = f"sqlite:///{dbpath}"
    eng = create_engine(url)
    _build_legacy_schema(eng)
    with eng.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        c.execute(text(
            "INSERT INTO copier_master (id, terminal_path, login, server, investor_password, "
            "enabled, auto_close_orphans) VALUES (1, 'C:/mt/A/terminal64.exe', 100, 'S', 'inv', 1, 0)"
        ))
        c.execute(text(
            "INSERT INTO copier_slaves (id, name, terminal_path, login, server, password, "
            "risk_pct, deviation_points, enabled, margin_mode) VALUES "
            "(1, 'B', 'C:/mt/B/terminal64.exe', 200, 'S', 'trB', 50, 20, 1, 'hedging')"
        ))
        c.execute(text(
            "INSERT INTO copier_position_map (master_ticket, slave_id, slave_ticket, kind, state) "
            "VALUES (555, 1, 777, 'position', 'open')"
        ))
        # Alembic's own convention for its bookkeeping table — stamp straight
        # to the prior head so `upgrade head` below runs exactly the one new
        # revision instead of replaying the whole chain from <base>.
        c.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL, "
                       "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"))
        c.execute(text("INSERT INTO alembic_version VALUES ('baebae2cc222')"))
    eng.dispose()

    # env.py resolves its URL as `os.getenv("ALEMBIC_DATABASE_URL") or
    # settings.DATABASE_URL` and unconditionally calls
    # config.set_main_option("sqlalchemy.url", ...) with that — settings.
    # DATABASE_URL is backend/.env's real dev Postgres DB. Setting
    # ALEMBIC_DATABASE_URL is the ONLY way to redirect `command.upgrade` at
    # the disposable SQLite file instead; cfg.set_main_option(...) alone
    # would be silently overwritten. Same pattern as test_migrations.py's
    # upgraded_sqlite fixture.
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    cfg = Config(str(ALEMBIC_INI))
    # Pinned to the last copier revision, NOT "head": this disposable DB
    # holds only the copier tables, so it can run exactly the copier
    # revisions (c15cade00001..e55a16e320d8). "head" is a moving target —
    # the first later revision touching a non-copier table (507c92def905's
    # UPDATE on trades) explodes on this partial schema. Full-chain
    # upgrade-to-head coverage lives in test_migrations.py.
    command.upgrade(cfg, "e55a16e320d8")

    eng2 = create_engine(url)
    with eng2.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        n = c.execute(text("SELECT COUNT(*) FROM copier_nodes")).scalar()
        assert n == 2                                   # root + former slave
        # The money assertion: a NEW node (id absent from copier_slaves) can take
        # a copier_position_map row — proves node_id now FKs copier_nodes, not
        # copier_slaves (review C1).
        # created_at/updated_at supplied explicitly: the real revision's DDL
        # (Step 9, matching this repo's existing sa.text('now()') convention
        # for Postgres) leaves them server_default=now(), which SQLite can't
        # evaluate (no now() builtin) — same reasoning as migrate_nodes.py.
        # Irrelevant to what this test actually verifies (the FK re-point).
        c.execute(text(
            "INSERT INTO copier_nodes (id, parent_id, name, terminal_path, login, "
            "server, password, risk_pct, deviation_points, enabled, auto_close_orphans, "
            "created_at, updated_at) "
            "VALUES (99, NULL, 'new', 'C:/mt/new/t.exe', 999, 'S', 'p', 100, 20, 0, 0, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ))
        c.execute(text(
            "INSERT INTO copier_position_map (parent_ticket, node_id, kind, state) "
            "VALUES (1, 99, 'position', 'open')"
        ))   # must NOT raise FK error

    # Negative FK probe (tightens review C1): a node_id absent from
    # copier_nodes must be REJECTED. If the FK had merely been dropped
    # (instead of re-pointed from copier_slaves to copier_nodes), this insert
    # would silently succeed instead of raising — this is what actually
    # proves the FK's target, not just that inserts for valid ids work.
    # Isolated in its own transaction (its own `with eng2.begin()`) so the
    # expected failure propagates out of the block and SQLAlchemy performs a
    # clean rollback, leaving eng2 healthy for the next block.
    with pytest.raises(IntegrityError):
        with eng2.begin() as c:
            c.execute(text("PRAGMA foreign_keys=ON"))
            c.execute(text(
                "INSERT INTO copier_position_map (parent_ticket, node_id, kind, state) "
                "VALUES (1, 987654, 'position', 'open')"
            ))

    # Data-survival: the row seeded into the legacy copier_position_map
    # BEFORE the upgrade (master_ticket=555, slave_id=1, slave_ticket=777—
    # see the seed above) must still exist after the batch rebuild, readable
    # via the renamed columns (parent_ticket, node_id, node_ticket).
    with eng2.begin() as c:
        c.execute(text("PRAGMA foreign_keys=ON"))
        row = c.execute(text(
            "SELECT parent_ticket, node_id, node_ticket FROM copier_position_map "
            "WHERE parent_ticket=555"
        )).mappings().first()
        assert row is not None
        assert row["node_id"] == 1 and row["node_ticket"] == 777

    eng2.dispose()
