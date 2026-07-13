"""drop_legacy_copier_tables_rename_indexes

Revision ID: e55a16e320d8
Revises: e2a212f3ff21
Create Date: 2026-07-13 13:25:12.594329

Follow-up cleanup promised by c15cade00001 (copier_cascade_nodes):

1. Drop the legacy flat tables `copier_master` / `copier_slaves`. c15cade00001
   migrated their data into `copier_nodes` and re-pointed every child FK
   (copier_position_map / copier_symbol_map) to copier_nodes, then kept the old
   tables "for one release (rollback safety)". Nothing references them anymore.
2. Rename the three indexes left with pre-cascade names. c15cade00001 renamed
   the columns (master_ticket -> parent_ticket, slave_id -> node_id) via
   alter_column, which on Postgres KEEPS the old index name — so the DB carries
   `ix_copier_log_master_ticket` / `ix_copier_log_slave_id` /
   `ix_copier_position_map_master_ticket` while models.py (index=True) expects
   `ix_copier_log_parent_ticket` / `ix_copier_log_node_id` /
   `ix_copier_position_map_parent_ticket`. That mismatch is what fails
   `alembic check` in CI.

Portable `DROP INDEX IF EXISTS` + `create_index` (not Postgres `ALTER INDEX
RENAME`) so this also runs on the SQLite chains in test_migrations /
test_copier_migrate_upgrade, whose hand-built legacy schema never created these
indexes (and whose SQLite batch rebuilds may drop them) — IF EXISTS tolerates
both. No application code imported (revision-file rule).
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'e55a16e320d8'
down_revision: Union[str, None] = 'e2a212f3ff21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1) Rename indexes to match the post-cascade column names / models.
    op.execute("DROP INDEX IF EXISTS ix_copier_log_master_ticket")
    op.create_index('ix_copier_log_parent_ticket', 'copier_log', ['parent_ticket'], unique=False)
    op.execute("DROP INDEX IF EXISTS ix_copier_log_slave_id")
    op.create_index('ix_copier_log_node_id', 'copier_log', ['node_id'], unique=False)
    op.execute("DROP INDEX IF EXISTS ix_copier_position_map_master_ticket")
    op.create_index('ix_copier_position_map_parent_ticket', 'copier_position_map',
                    ['parent_ticket'], unique=False)
    # 2) Drop the legacy flat tables (data already in copier_nodes; no inbound FK).
    op.drop_table('copier_slaves')
    op.drop_table('copier_master')


def downgrade() -> None:
    # Recreate the legacy tables verbatim from baebae2cc222 and restore the
    # pre-rename index names. Data is NOT restored — c15cade00001 is
    # forward-only (its downgrade raises), so a full downgrade past it is
    # unsupported anyway; this keeps THIS revision individually reversible.
    op.create_table(
        'copier_master',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('terminal_path', sa.String(), nullable=False),
        sa.Column('login', sa.BigInteger(), nullable=False),
        sa.Column('server', sa.String(), nullable=False),
        sa.Column('investor_password', sa.String(), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('auto_close_orphans', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'copier_slaves',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('terminal_path', sa.String(), nullable=False),
        sa.Column('login', sa.BigInteger(), nullable=False),
        sa.Column('server', sa.String(), nullable=False),
        sa.Column('password', sa.String(), nullable=False),
        sa.Column('risk_pct', sa.Integer(), server_default=sa.text('100'), nullable=False),
        sa.Column('deviation_points', sa.Integer(), server_default=sa.text('20'), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('margin_mode', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.execute("DROP INDEX IF EXISTS ix_copier_position_map_parent_ticket")
    op.create_index('ix_copier_position_map_master_ticket', 'copier_position_map',
                    ['parent_ticket'], unique=False)
    op.execute("DROP INDEX IF EXISTS ix_copier_log_node_id")
    op.create_index('ix_copier_log_slave_id', 'copier_log', ['node_id'], unique=False)
    op.execute("DROP INDEX IF EXISTS ix_copier_log_parent_ticket")
    op.create_index('ix_copier_log_master_ticket', 'copier_log', ['parent_ticket'], unique=False)
