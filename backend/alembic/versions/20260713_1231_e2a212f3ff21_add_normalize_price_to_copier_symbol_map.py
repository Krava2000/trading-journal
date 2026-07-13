"""add_normalize_price_to_copier_symbol_map

Revision ID: e2a212f3ff21
Revises: c15cade00001
Create Date: 2026-07-13 12:31:58.956498

Per-edge price-normalization flag for the copier symbol map: pending
price/stoplimit/SL/TP of flagged symbols are translated into the node
broker's quote basis (see docs/superpowers/specs/
2026-07-13-copier-price-normalizer-design.md).

NOTE: autogenerate also proposed dropping the legacy copier_master/
copier_slaves tables and renaming pre-cascade index names — unrelated
dev-DB drift, deliberately NOT part of this revision (one column only).
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'e2a212f3ff21'
down_revision: Union[str, None] = 'c15cade00001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('copier_symbol_map',
                  sa.Column('normalize_price', sa.Boolean(),
                            server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    op.drop_column('copier_symbol_map', 'normalize_price')
