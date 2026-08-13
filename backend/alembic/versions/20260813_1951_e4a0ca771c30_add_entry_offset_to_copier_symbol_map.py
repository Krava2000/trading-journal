"""add_entry_offset_to_copier_symbol_map

Revision ID: e4a0ca771c30
Revises: 507c92def905
Create Date: 2026-08-13 19:51:43.276322

Per-edge manual entry offset for the copier symbol map: child pending entry
price (+ stoplimit) shifts by the stored X with mirror semantics — buys +X,
sells -X, X>0 = easier fill (cross-broker spread compensation). SL/TP and
market copies are never shifted. See docs/superpowers/specs/
2026-08-13-copier-entry-offset-design.md.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'e4a0ca771c30'
down_revision: Union[str, None] = '507c92def905'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('copier_symbol_map',
                  sa.Column('entry_offset', sa.Float(),
                            server_default=sa.text('0'), nullable=False))


def downgrade() -> None:
    op.drop_column('copier_symbol_map', 'entry_offset')
