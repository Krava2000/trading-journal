"""flip_positive_import_commissions

Data repair: the mapped CSV/XLSX import used to store the commission column
verbatim, while the system convention is commission-as-negative-cost
(net = profit_loss + commission + swap). Broker files usually list fees as
positive numbers, so mapped-imported trades ended up with inflated profits
and shrunken losses. The import now normalizes to -abs(); this flips the
rows already written with a positive sign.

Scope: source='import' only. Of the paths that write source='import'
(QUIK/Binance/Bybit/cTrader file imports and the mapped import), all except
the mapped import store commission <= 0, so a positive value can only be a
mapped-import row. Everything else is outside the WHERE: MT5 statement
imports and broker syncs leave source NULL (and carry native negative fees),
cTrader sync writes source='sync'.

Revision ID: 507c92def905
Revises: e55a16e320d8
Create Date: 2026-08-03 16:16:25.437737
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '507c92def905'
down_revision: Union[str, None] = 'e55a16e320d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.execute(
        "UPDATE trades SET commission = -commission "
        "WHERE source = 'import' AND commission > 0"
    )

def downgrade() -> None:
    # Irreversible data repair: after the flip these rows are
    # indistinguishable from correctly-imported negative commissions.
    pass
