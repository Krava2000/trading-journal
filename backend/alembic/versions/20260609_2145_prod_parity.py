"""prod_parity — доводит прод-схему (baseline) до текущего models.py.

Прод копился сырыми `ADD COLUMN` без дефолтов/ограничений, поэтому после
baseline остаются известные дельты (все проверены diff-ом против дампа
прод-схемы от 2026-06-09):

1. Серверные дефолты у 9 колонок (сырой ADD COLUMN их не ставил, а отсутствие
   server_default уже приводило к багу — см. NULL-булевы при raw INSERT).
2. NOT NULL у users.is_partner / users.commission_percent / trades.is_missed
   (на проде данные уже без NULL — бэкафиллы ниже только страховка).
3. ix_trades_user_id, ix_trades_external_id (в models index=True, на проде
   колонки добавлялись без индексов; trades ~6.5k строк — мгновенно).
4. FK trades.user_id → users(id) ON DELETE CASCADE (колонку добавили raw DDL
   без REFERENCES; сирот на проде нет — проверено).
5. DROP мёртвой goals (фича удалена в dfecd47, 0 строк на проде).

Revision ID: f3c9a47b21d8
Revises: 6754edee5c3b
Create Date: 2026-06-09 21:45:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'f3c9a47b21d8'
down_revision: Union[str, None] = '6754edee5c3b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Защитные бэкафиллы перед SET NOT NULL: на дампе от 2026-06-09 NULL-ов
    # нет, это страховка от дрейфа данных между сверкой и выкатом.
    op.execute("UPDATE users SET is_partner = false WHERE is_partner IS NULL")
    op.execute("UPDATE users SET commission_percent = 30.0 WHERE commission_percent IS NULL")
    op.execute("UPDATE trades SET is_missed = false WHERE is_missed IS NULL")

    with op.batch_alter_table('users') as b:
        b.alter_column('is_verified', existing_type=sa.Boolean(),
                       server_default=sa.text('false'), existing_nullable=True)
        b.alter_column('is_admin', existing_type=sa.Boolean(),
                       server_default=sa.text('false'), existing_nullable=True)
        b.alter_column('is_partner', existing_type=sa.Boolean(),
                       nullable=False, existing_server_default=sa.text('false'))
        b.alter_column('commission_percent', existing_type=sa.Float(),
                       nullable=False, existing_server_default=sa.text('30.0'))
        b.alter_column('base_currency', existing_type=sa.String(),
                       server_default='USD', existing_nullable=True)
        b.alter_column('has_viewed_tutorial', existing_type=sa.Boolean(),
                       server_default=sa.text('false'), existing_nullable=True)

    with op.batch_alter_table('accounts') as b:
        b.alter_column('bybit_testnet', existing_type=sa.Boolean(),
                       server_default=sa.text('false'), existing_nullable=True)
        b.alter_column('binance_testnet', existing_type=sa.Boolean(),
                       server_default=sa.text('false'), existing_nullable=True)

    with op.batch_alter_table('subscriptions') as b:
        b.alter_column('manual_override', existing_type=sa.Boolean(),
                       server_default=sa.text('false'), existing_nullable=True)

    with op.batch_alter_table('support_tickets') as b:
        b.alter_column('category', existing_type=sa.String(),
                       server_default='support', existing_nullable=True)

    with op.batch_alter_table('ai_mentor_messages') as b:
        b.alter_column('is_visible', existing_type=sa.Boolean(),
                       server_default=sa.text('true'), existing_nullable=True)

    with op.batch_alter_table('trades') as b:
        b.alter_column('is_missed', existing_type=sa.Boolean(),
                       nullable=False, existing_server_default=sa.text('false'))
        b.create_foreign_key('trades_user_id_fkey', 'users',
                             ['user_id'], ['id'], ondelete='CASCADE')

    op.create_index(op.f('ix_trades_user_id'), 'trades', ['user_id'], unique=False)
    op.create_index(op.f('ix_trades_external_id'), 'trades', ['external_id'], unique=False)

    op.drop_index(op.f('ix_goals_id'), table_name='goals')
    op.drop_table('goals')


def downgrade() -> None:
    op.create_table('goals',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('account_id', sa.Integer(), nullable=True),
    sa.Column('title', sa.String(), nullable=False),
    sa.Column('period', sa.String(), nullable=False),
    sa.Column('period_type', sa.String(), nullable=False),
    sa.Column('target_type', sa.String(), nullable=False),
    sa.Column('target_value', sa.Float(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
    sa.ForeignKeyConstraint(['account_id'], ['accounts.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_goals_id'), 'goals', ['id'], unique=False)

    op.drop_index(op.f('ix_trades_external_id'), table_name='trades')
    op.drop_index(op.f('ix_trades_user_id'), table_name='trades')

    with op.batch_alter_table('trades') as b:
        b.drop_constraint('trades_user_id_fkey', type_='foreignkey')
        b.alter_column('is_missed', existing_type=sa.Boolean(),
                       nullable=True, existing_server_default=sa.text('false'))

    with op.batch_alter_table('ai_mentor_messages') as b:
        b.alter_column('is_visible', existing_type=sa.Boolean(),
                       server_default=None, existing_nullable=True)

    with op.batch_alter_table('support_tickets') as b:
        b.alter_column('category', existing_type=sa.String(),
                       server_default=None, existing_nullable=True)

    with op.batch_alter_table('subscriptions') as b:
        b.alter_column('manual_override', existing_type=sa.Boolean(),
                       server_default=None, existing_nullable=True)

    with op.batch_alter_table('accounts') as b:
        b.alter_column('binance_testnet', existing_type=sa.Boolean(),
                       server_default=None, existing_nullable=True)
        b.alter_column('bybit_testnet', existing_type=sa.Boolean(),
                       server_default=None, existing_nullable=True)

    with op.batch_alter_table('users') as b:
        b.alter_column('has_viewed_tutorial', existing_type=sa.Boolean(),
                       server_default=None, existing_nullable=True)
        b.alter_column('base_currency', existing_type=sa.String(),
                       server_default=None, existing_nullable=True)
        b.alter_column('commission_percent', existing_type=sa.Float(),
                       nullable=True, existing_server_default=sa.text('30.0'))
        b.alter_column('is_partner', existing_type=sa.Boolean(),
                       nullable=True, existing_server_default=sa.text('false'))
        b.alter_column('is_admin', existing_type=sa.Boolean(),
                       server_default=None, existing_nullable=True)
        b.alter_column('is_verified', existing_type=sa.Boolean(),
                       server_default=None, existing_nullable=True)
