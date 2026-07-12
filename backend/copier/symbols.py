"""Per-slave symbol resolution: explicit map -> exact name -> suffix scan.

Different brokers suffix the same instrument differently (EURUSD, EURUSD.r,
EURUSDm). Ambiguity is NEVER guessed: zero or 2+ candidates -> None, the
caller skips the copy and surfaces the symbol in the admin "needs mapping"
list. A unique auto-detected suffix is persisted so behavior is stable and
auditable."""
import logging

from ..models import CopierSymbolMap

logger = logging.getLogger(__name__)

_TRADE_MODE_DISABLED = 0  # mt5.SYMBOL_TRADE_MODE_DISABLED


def resolve_symbol(db, mt5, slave_id: int, master_symbol: str) -> str | None:
    row = (db.query(CopierSymbolMap)
             .filter_by(slave_id=slave_id, master_symbol=master_symbol)
             .first())
    if row:
        return row.slave_symbol

    info = mt5.symbol_info(master_symbol)
    if info is not None and info.trade_mode != _TRADE_MODE_DISABLED:
        return master_symbol

    candidates = [s for s in (mt5.symbols_get(f"{master_symbol}*") or ())
                  if s.trade_mode != _TRADE_MODE_DISABLED]
    if len(candidates) != 1:
        logger.warning("symbol_unmapped slave=%s %s -> %d candidates",
                       slave_id, master_symbol, len(candidates))
        return None

    resolved = candidates[0].name
    db.add(CopierSymbolMap(slave_id=slave_id, master_symbol=master_symbol,
                           slave_symbol=resolved, source="auto"))
    db.commit()
    logger.info("symbol auto-mapped slave=%s %s -> %s", slave_id, master_symbol, resolved)
    return resolved
