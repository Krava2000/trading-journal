"""add_economic_events

Revision ID: 5fc87e9a333b
Revises: f3c9a47b21d8
Create Date: 2026-06-27 15:49:28.108844
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '5fc87e9a333b'
down_revision: Union[str, None] = 'f3c9a47b21d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.create_table(
        'economic_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('event_key', sa.String(), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('currency', sa.String(length=8), nullable=False),
        sa.Column('impact', sa.String(length=16), nullable=False),
        sa.Column('event_time_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('actual', sa.String(), nullable=True),
        sa.Column('forecast', sa.String(), nullable=True),
        sa.Column('previous', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_economic_events_id'), 'economic_events', ['id'], unique=False)
    op.create_index(op.f('ix_economic_events_event_key'), 'economic_events', ['event_key'], unique=True)
    op.create_index('ix_econ_event_time_impact', 'economic_events', ['event_time_utc', 'impact'], unique=False)
    op.create_index('ix_econ_currency', 'economic_events', ['currency'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_econ_currency', table_name='economic_events')
    op.drop_index('ix_econ_event_time_impact', table_name='economic_events')
    op.drop_index(op.f('ix_economic_events_event_key'), table_name='economic_events')
    op.drop_index(op.f('ix_economic_events_id'), table_name='economic_events')
    op.drop_table('economic_events')
