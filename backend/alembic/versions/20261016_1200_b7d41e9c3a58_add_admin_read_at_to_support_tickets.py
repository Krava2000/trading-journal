"""add_admin_read_at_to_support_tickets

Revision ID: b7d41e9c3a58
Revises: 9c1e5a7d2f40
Create Date: 2026-10-16 12:00:00.000000

Admin-side unread tracking for support tickets / feature requests, mirroring
user_read_at: a ticket is unread for the admins while a user message is newer
than admin_read_at. Backfill = the ticket's latest admin message, so on deploy
the badge counts exactly the tickets still waiting for an answer (never
answered, or the user wrote after our last reply) instead of every old ticket.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'b7d41e9c3a58'
down_revision: Union[str, None] = '9c1e5a7d2f40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('support_tickets',
                  sa.Column('admin_read_at', sa.DateTime(timezone=True), nullable=True))
    op.execute(
        "UPDATE support_tickets SET admin_read_at = ("
        "SELECT MAX(m.created_at) FROM ticket_messages m "
        "WHERE m.ticket_id = support_tickets.id AND m.sender = 'admin')"
    )


def downgrade() -> None:
    op.drop_column('support_tickets', 'admin_read_at')
