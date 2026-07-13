"""copier_cascade_nodes

Revision ID: c15cade00001
Revises: baebae2cc222
Create Date: 2026-07-12 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from backend.copier.migrate_nodes import migrate_to_nodes

revision: str = 'c15cade00001'
down_revision: Union[str, None] = 'baebae2cc222'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('copier_nodes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('parent_id', sa.Integer(), sa.ForeignKey('copier_nodes.id', ondelete='RESTRICT'), nullable=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('terminal_path', sa.String(), nullable=False),
        sa.Column('login', sa.BigInteger(), nullable=False),
        sa.Column('server', sa.String(), nullable=False),
        sa.Column('password', sa.String(), nullable=False),   # EncryptedString renders as String
        sa.Column('risk_pct', sa.Integer(), server_default=sa.text('100'), nullable=False),
        sa.Column('deviation_points', sa.Integer(), server_default=sa.text('20'), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('auto_close_orphans', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('margin_mode', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_copier_nodes_parent', 'copier_nodes', ['parent_id'])
    op.create_table('copier_control',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('armed', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    # DATA first (populate copier_nodes preserving slave ids) so the re-pointed
    # FKs below resolve.
    migrate_to_nodes(op.get_bind())
    # Child tables: rename columns, swap the unique constraint, and RE-POINT the
    # FK from copier_slaves -> copier_nodes. Executable, NOT a note (review C1):
    # a node created after the migration gets a copier_nodes id absent from
    # copier_slaves, so a stale FK would reject its first copier_position_map /
    # copier_symbol_map insert — the headline "add a node" feature would be
    # broken on day one. All ops INSIDE batch_alter_table so the revision runs on
    # SQLite too (batch rebuilds the table) — review I4. The naming_convention
    # arg lets batch drop the FK by a deterministic name on BOTH backends (this
    # repo has no global MetaData naming_convention — CLAUDE.md KNOWN DEBT); it
    # equals Postgres's own default `<table>_<col>_fkey`, so the same name works
    # on prod. Verify with `\d copier_position_map` before applying to prod.
    #
    # Each renamed table needs TWO batch blocks, not one (found + verified via
    # standalone repro while strengthening the C1 test — see
    # test_copier_migrate_upgrade.py's negative FK probe). On SQLite, batch
    # "recreate" tracks a pending column rename under its PRE-rename dict key
    # (Alembic's own comment: "we keep referring to the renamed column by its
    # old key"), while create_foreign_key/create_unique_constraint build their
    # constraint against a brand-new Column keyed by the POST-rename name given
    # below. In one block those keys never match, so the table-rebuild step
    # silently drops the constraint being "created" — no exception, the column
    # rename and the drop_constraint still succeed, only the new FK/unique
    # constraint goes missing. Splitting into two blocks forces a fresh
    # reflection between them, so the second block sees the already-renamed
    # column under a matching key. Postgres is unaffected (ALTER TABLE there
    # never needs "recreate"), but this revision must be structurally correct
    # on SQLite too (dev/CI use it via `alembic upgrade head` on a disposable
    # DB) — confirmed via PRAGMA foreign_key_list + an actual bad-FK insert
    # probe before and after this split.
    _fk = {"fk": "%(table_name)s_%(column_0_name)s_fkey"}
    with op.batch_alter_table('copier_symbol_map', schema=None, naming_convention=_fk) as b:
        b.alter_column('slave_id', new_column_name='node_id')
        b.alter_column('master_symbol', new_column_name='parent_symbol')
        b.alter_column('slave_symbol', new_column_name='local_symbol')
        b.drop_constraint('copier_symbol_map_slave_id_fkey', type_='foreignkey')
        b.drop_constraint('uq_copier_symmap', type_='unique')
    with op.batch_alter_table('copier_symbol_map', schema=None, naming_convention=_fk) as b:
        b.create_unique_constraint('uq_copier_symmap', ['node_id', 'parent_symbol'])
        b.create_foreign_key('fk_copier_symmap_node', 'copier_nodes', ['node_id'], ['id'], ondelete='CASCADE')
    with op.batch_alter_table('copier_position_map', schema=None, naming_convention=_fk) as b:
        b.alter_column('slave_id', new_column_name='node_id')
        b.alter_column('master_ticket', new_column_name='parent_ticket')
        b.alter_column('slave_ticket', new_column_name='node_ticket')
        b.alter_column('master_volume', new_column_name='parent_volume')
        b.alter_column('slave_volume', new_column_name='node_volume')
        b.drop_constraint('copier_position_map_slave_id_fkey', type_='foreignkey')
        b.drop_constraint('uq_copier_posmap', type_='unique')
    with op.batch_alter_table('copier_position_map', schema=None, naming_convention=_fk) as b:
        b.create_unique_constraint('uq_copier_posmap', ['node_id', 'parent_ticket', 'kind'])
        b.create_foreign_key('fk_copier_posmap_node', 'copier_nodes', ['node_id'], ['id'], ondelete='CASCADE')
    with op.batch_alter_table('copier_log', schema=None) as b:
        b.alter_column('slave_id', new_column_name='node_id')     # copier_log.node_id has no FK
        b.alter_column('master_ticket', new_column_name='parent_ticket')
    # Legacy copier_master / copier_slaves tables are LEFT in place for one
    # release (rollback safety); a follow-up cleanup revision drops them.


def downgrade() -> None:
    raise NotImplementedError("cascade copier migration is forward-only; restore from backup")
