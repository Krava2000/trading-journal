"""Per-node symbol resolution: explicit map -> exact name -> suffix scan.

Different brokers suffix the same instrument differently (EURUSD, EURUSD.r,
EURUSDm). Ambiguity is NEVER guessed: zero or 2+ candidates -> None, the
caller skips the copy and surfaces the symbol in the admin "needs mapping"
list. A unique auto-detected suffix is persisted so behavior is stable and
auditable."""
import logging

from ..models import CopierSymbolMap

logger = logging.getLogger(__name__)

_TRADE_MODE_DISABLED = 0  # mt5.SYMBOL_TRADE_MODE_DISABLED


def resolve_symbol_flag(db, mt5, node_id: int, parent_symbol: str) -> tuple[str, bool, float] | None:
    """(local_symbol, normalize_price, entry_offset) for this edge, or None
    when unmapped. Flags/offset are carried only by an explicit map row —
    exact-name and auto-suffix resolutions default to (False, 0.0) (the admin
    flags an edge by creating/editing its row, identity rows included)."""
    row = (db.query(CopierSymbolMap)
             .filter_by(node_id=node_id, parent_symbol=parent_symbol)
             .first())
    if row:
        return row.local_symbol, bool(row.normalize_price), float(row.entry_offset or 0.0)

    info = mt5.symbol_info(parent_symbol)
    if info is not None and info.trade_mode != _TRADE_MODE_DISABLED:
        return parent_symbol, False, 0.0

    candidates = [s for s in (mt5.symbols_get(f"{parent_symbol}*") or ())
                  if s.trade_mode != _TRADE_MODE_DISABLED]
    if len(candidates) != 1:
        logger.warning("symbol_unmapped node=%s %s -> %d candidates",
                       node_id, parent_symbol, len(candidates))
        return None

    resolved = candidates[0].name
    db.add(CopierSymbolMap(node_id=node_id, parent_symbol=parent_symbol,
                           local_symbol=resolved, source="auto"))
    db.commit()
    logger.info("symbol auto-mapped node=%s %s -> %s", node_id, parent_symbol, resolved)
    return resolved, False, 0.0


def resolve_symbol(db, mt5, node_id: int, parent_symbol: str) -> str | None:
    res = resolve_symbol_flag(db, mt5, node_id, parent_symbol)
    return res[0] if res is not None else None
