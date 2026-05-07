"""SQL expression helpers shared across analytics endpoints."""
from sqlalchemy import func

from .models import Trade


# Net P&L = gross + signed commission + signed swap. commission/swap are stored
# negative when they're costs (see bybit_sync, binance_sync, the import paths,
# and the startup migration that flips legacy abs() values), so addition yields
# the realized P&L the trader actually saw on their account. Used by every
# aggregate in /analytics so winners/losers, streaks, equity curve, and totals
# all reflect fees instead of raw gross.
NET_PNL = (
    Trade.profit_loss
    + func.coalesce(Trade.commission, 0)
    + func.coalesce(Trade.swap, 0)
)
