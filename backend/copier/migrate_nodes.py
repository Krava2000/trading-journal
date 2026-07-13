"""Idempotent one-shot data migration: copier_master + copier_slaves ->
copier_nodes tree + copier_control. DB-agnostic (Postgres prod, SQLite dev).
Called from the Alembic revision AND runnable standalone on prod:
    python -m backend.copier.migrate_nodes
Structural DDL (create tables, rename child columns) lives in the Alembic
revision; this module only moves DATA and is safe to re-run."""
import logging
from datetime import datetime, timezone
from sqlalchemy import inspect as sa_inspect, text

logger = logging.getLogger(__name__)


def _has_rows(bind, table: str) -> bool:
    """True if `table` exists and has at least one row. Existence is checked
    via inspection rather than a broad try/except around the SELECT, so a
    genuine query error (e.g. a real connectivity/permission problem) now
    propagates instead of being silently swallowed and misread as "no legacy
    tables"."""
    if not sa_inspect(bind).has_table(table):
        return False   # table absent -> nothing to read
    return bind.execute(text(f"SELECT 1 FROM {table} LIMIT 1")).first() is not None


def migrate_to_nodes(bind) -> dict:
    """Populate copier_nodes/copier_control from the legacy tables. Idempotent:
    if copier_nodes already has rows, or there is no legacy master, do nothing."""
    if _has_rows(bind, "copier_nodes"):
        return {"skipped": True, "reason": "copier_nodes already populated"}
    # Guard the legacy read too (review I3): a fresh create_all DB (or the
    # standalone runbook fallback) has copier_nodes but NO copier_master — an
    # unguarded SELECT would raise OperationalError and abort the upgrade.
    if not _has_rows(bind, "copier_master"):
        return {"skipped": True, "reason": "no legacy tables"}
    master = bind.execute(text(
        "SELECT id, terminal_path, login, server, investor_password, enabled, "
        "auto_close_orphans FROM copier_master WHERE id=1")).mappings().first()
    if master is None:
        return {"skipped": True, "reason": "no legacy master"}

    slaves = list(bind.execute(text(
        "SELECT id, name, terminal_path, login, server, password, risk_pct, "
        "deviation_points, enabled, margin_mode FROM copier_slaves ORDER BY id")).mappings())
    # Root id must not collide with the preserved slave ids (child tables'
    # renamed node_id already equals the old slave_id).
    max_slave = max((s["id"] for s in slaves), default=0)
    root_id = max_slave + 1
    # created_at/updated_at are bound explicitly rather than left to the
    # column's server_default: that default is `sa.text('now()')` (Postgres
    # syntax, baked in by the Alembic revision to match this repo's existing
    # convention) — SQLite has no now() function and raises
    # "unknown function: now()" the instant an INSERT omits the column and
    # SQLite has to evaluate the default itself. Binding a value here sidesteps
    # the default on both dialects instead of relying on dialect-specific SQL.
    now = datetime.now(timezone.utc)

    bind.execute(text(
        "INSERT INTO copier_nodes (id, parent_id, name, terminal_path, login, server, "
        "password, risk_pct, deviation_points, enabled, auto_close_orphans, margin_mode, "
        "created_at, updated_at) "
        "VALUES (:id, NULL, :name, :tp, :login, :server, :pw, 100, 20, :en, :aco, NULL, :now, :now)"),
        {"id": root_id, "name": "master", "tp": master["terminal_path"],
         "login": master["login"], "server": master["server"],
         "pw": master["investor_password"], "en": bool(master["enabled"]),
         "aco": bool(master["auto_close_orphans"]), "now": now})
    for s in slaves:
        bind.execute(text(
            "INSERT INTO copier_nodes (id, parent_id, name, terminal_path, login, server, "
            "password, risk_pct, deviation_points, enabled, auto_close_orphans, margin_mode, "
            "created_at, updated_at) "
            "VALUES (:id, :parent, :name, :tp, :login, :server, :pw, :risk, :dev, :en, false, :mm, :now, :now)"),
            {"id": s["id"], "parent": root_id, "name": s["name"], "tp": s["terminal_path"],
             "login": s["login"], "server": s["server"], "pw": s["password"],
             "risk": s["risk_pct"], "dev": s["deviation_points"], "en": bool(s["enabled"]),
             "mm": s["margin_mode"], "now": now})
    # Global switch disarmed on migrate — arming is a deliberate post-deploy step.
    bind.execute(text("INSERT INTO copier_control (id, armed, updated_at) VALUES (1, false, :now)"),
                 {"now": now})
    # Postgres: explicit-id inserts do NOT advance the SERIAL sequence, so the
    # first router-created node would collide on the PK (review C3). Resync it.
    # SQLite uses rowid (max+1) so this is Postgres-only.
    if bind.dialect.name == "postgresql":
        bind.execute(text("SELECT setval(pg_get_serial_sequence('copier_nodes','id'), "
                          "(SELECT MAX(id) FROM copier_nodes))"))
    logger.info("copier migrate_to_nodes: root=%s, %d children", root_id, len(slaves))
    return {"skipped": False, "root_id": root_id, "children": len(slaves)}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from ..database import engine
    with engine.begin() as conn:
        print(migrate_to_nodes(conn))
