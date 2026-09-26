"""stamp_trade_currency_backtest_crypto

Data repair for the multi-currency conversion (spec
docs/superpowers/specs/2026-09-26-multi-currency-cny-design.md): a trade with
currency NULL now converts in its ACCOUNT's currency. Two kinds of rows stored
NULL although their P&L is not in the account's currency:

- backtest trades: the simulator computes P&L in USD (computePnL) even on a
  EUR/RUB backtest account; the frontend now saves them with currency='USD';
- Binance/Bybit sync trades: P&L is USDT whatever currency the user picked for
  the account; the syncs now write currency='USDT' on insert.

Stamping them keeps the numbers these trades showed before (NULL used to
convert as USD). Idempotent: only NULL rows are touched.

Revision ID: 9c1e5a7d2f40
Revises: e4a0ca771c30
Create Date: 2026-09-26 17:08:44.540323
"""
from typing import Sequence, Union

from alembic import op

revision: str = '9c1e5a7d2f40'
down_revision: Union[str, None] = 'e4a0ca771c30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE trades SET currency = 'USD' "
        "WHERE currency IS NULL "
        "AND account_id IN (SELECT id FROM accounts WHERE is_backtest = true)"
    )
    op.execute(
        "UPDATE trades SET currency = 'USDT' "
        "WHERE currency IS NULL "
        "AND (binance_trade_id IS NOT NULL OR bybit_order_id IS NOT NULL)"
    )


def downgrade() -> None:
    # Irreversible data repair: stamped rows are indistinguishable from rows
    # written with an explicit currency, and the stamped values are correct.
    pass
