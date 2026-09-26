"""SQL expression helpers shared across analytics endpoints."""
from dataclasses import dataclass

from sqlalchemy import Float, case, cast, func, literal, or_

from . import fx_rates
from .models import Account, Trade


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


@dataclass(frozen=True)
class FxScope:
    """Converts the trades of one request into a single target currency.

    A trade's P&L currency is its own ``currency`` when set (non-empty), else its
    account's (currencies.effective_currency). build_fx_scope() resolves one
    factor per account and per explicit trade currency; factor_expr() inlines
    them as a SQL CASE, so aggregate queries need no join to ``accounts``. When
    every factor is 1.0 (the common all-USD case) every accessor returns its
    input unchanged — the SQL is exactly what it was before conversion existed."""
    currency: str                    # target (display) currency
    by_account: dict[int, float]     # trades with NULL/"" currency: factor by account_id
    by_code: dict[str, float]        # trades with an explicit currency: factor by code
    default: float                   # anything unmapped converts as USD

    @property
    def is_identity(self) -> bool:
        return all(f == 1.0 for f in (*self.by_account.values(), *self.by_code.values()))

    def row_factor(self, trade_currency: str | None, account_id: int) -> float:
        """Python twin of factor_expr() for per-row loops."""
        if not trade_currency:
            return self.by_account.get(account_id, self.default)
        return self.by_code.get(trade_currency, self.default)

    def account_factor(self, account_id: int) -> float:
        """Factor for an amount in the account's own currency (e.g. its deposit)."""
        return self.by_account.get(account_id, self.default)

    def factor_expr(self):
        by_acct = (case(self.by_account, value=Trade.account_id, else_=self.default)
                   if self.by_account else literal(self.default))
        by_code = (case(self.by_code, value=Trade.currency, else_=self.default)
                   if self.by_code else literal(self.default))
        inherits = or_(Trade.currency.is_(None), Trade.currency == "")
        return cast(case((inherits, by_acct), else_=by_code), Float)

    def scale(self, expr):
        """``expr`` (a money column or expression) converted into ``currency``."""
        return expr if self.is_identity else expr * self.factor_expr()

    @property
    def pnl(self):
        """NET_PNL converted into ``currency`` (the spec's converted_net_pnl)."""
        return self.scale(NET_PNL)


def build_fx_scope(db, account_ids, to_currency: str) -> FxScope:
    """FxScope converting the trades of ``account_ids`` into ``to_currency``.
    Two small queries: the accounts' currencies and the distinct explicit trade
    currencies among their trades."""
    rates = fx_rates.get_rates()
    ids = list(account_ids or [])
    by_account: dict[int, float] = {}
    by_code: dict[str, float] = {}
    if ids:
        for aid, cur in db.query(Account.id, Account.currency).filter(Account.id.in_(ids)).all():
            by_account[aid] = fx_rates.factor(cur or "USD", to_currency, rates)
        codes = (
            db.query(Trade.currency)
            .filter(Trade.account_id.in_(ids), Trade.currency.isnot(None), Trade.currency != "")
            .distinct()
            .all()
        )
        for (code,) in codes:
            by_code[code] = fx_rates.factor(code, to_currency, rates)
    return FxScope(
        currency=to_currency,
        by_account=by_account,
        by_code=by_code,
        default=fx_rates.factor("USD", to_currency, rates),
    )
