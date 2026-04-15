"""cTrader sync engine.

Background thread that polls every active cTrader account every
``settings.CTRADER_SYNC_INTERVAL_MINUTES`` minutes, pulls new closed deals,
reconstructs ``Trade`` rows from them and upserts into the DB scoped by
``(user_id, ctrader_deal_id)``.

Protocol-level work is delegated to :mod:`backend.ctrader_client`; this
module only owns orchestration, grouping and persistence.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime, timedelta, timezone


def _calc_session(open_time) -> str | None:
    if not open_time:
        return None
    h = open_time.hour
    if h < 6: return "night"
    if h < 12: return "morning"
    if h < 17: return "day"
    return "evening"
from typing import Optional

from sqlalchemy import and_
from sqlalchemy.orm import Session

from . import ctrader_oauth
from .config import settings
from .database import SessionLocal
from .db_utils import upsert
from .models import Account, Trade, TradeDirection, TradeStatus

logger = logging.getLogger(__name__)

# Per-account high-water mark so subsequent runs only fetch deltas. Keyed by
# our internal ``Account.id`` so multi-account sync cycles stay independent.
_LAST_SYNC: dict[int, datetime] = {}

# Default backfill window on first sync for an account — one year is plenty
# for a trade journal and still fits within the paged-response budget.
_INITIAL_BACKFILL = timedelta(days=365)

# Main-loop async event loop reference (set from main.lifespan). Used so the
# thread can poke the WebSocket manager after inserts.
_main_loop: Optional[asyncio.AbstractEventLoop] = None


def set_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _main_loop
    _main_loop = loop


# ── Deal → Trade reconstruction ───────────────────────────────────────────────

def _group_deals_into_trades(
    deals: list,
    symbols: dict[int, str],
    account_id: int,
    user_id: int,
    currency: str,
) -> list[dict]:
    """Build DB-ready Trade dicts from a list of ``DealRecord``.

    Strategy: iterate *closing* deals only — each one carries its own
    ``closePositionDetail`` with the entry price, swap and gross profit, which
    is everything we need. This also maps partial closes naturally: each
    partial close becomes its own ``Trade`` row sharing the same
    ``position_id`` but distinct ``ctrader_deal_id``.
    """
    trades: list[dict] = []

    # Opening deals supply the true open_time — without them, the close time
    # would double as entry, which isn't true for overnight trades.
    opens_by_position: dict[str, int] = {}  # position_id -> earliest open timestamp
    for d in deals:
        if d.close_position_entry_price is None:
            opens_by_position.setdefault(d.position_id, d.created_timestamp_ms)
            if d.created_timestamp_ms < opens_by_position[d.position_id]:
                opens_by_position[d.position_id] = d.created_timestamp_ms

    for d in deals:
        if d.close_position_entry_price is None:
            continue  # opening deals are already captured via opens_by_position

        # Volume is in units — divide by 100 like Spotware does in the UI.
        # For symbols priced in index points the factor is still 100; volume
        # here should be treated as "lots * 100_000" per Spotware docs, but
        # dividing by the same constant as their own UI keeps our numbers
        # consistent with what the trader sees.
        lots = (d.close_position_lots or d.filled_volume or d.volume) / 100.0

        open_ms = opens_by_position.get(d.position_id, d.created_timestamp_ms)
        open_dt = datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc)
        close_dt = datetime.fromtimestamp(d.created_timestamp_ms / 1000, tz=timezone.utc)

        # Invert the closing trade's side to recover the original position
        # direction: a SELL deal closes a BUY position, and vice versa.
        direction = "sell" if d.trade_side == "BUY" else "buy"

        # Spotware stores monetary amounts as cents-of-quote-currency for
        # commission/profit/swap. Account-currency values are already in the
        # deposit currency so we divide by 100 once.
        commission = d.commission / 100.0
        swap = d.swap / 100.0
        profit_loss = d.gross_profit / 100.0

        symbol = symbols.get(d.symbol_id) or f"symbol#{d.symbol_id}"

        trades.append({
            "account_id": account_id,
            "user_id": user_id,
            "symbol": symbol,
            "direction": TradeDirection(direction),
            "status": TradeStatus.closed,
            "entry_price": d.close_position_entry_price,
            "exit_price": d.execution_price,
            "lots": lots,
            "profit_loss": round(profit_loss, 2),
            "commission": round(commission, 2),
            "swap": round(swap, 2),
            "open_time": open_dt,
            "close_time": close_dt,
            "currency": currency,
            "source": "sync",
            "ctrader_deal_id": d.deal_id,
            "session": _calc_session(open_dt),
        })
    return trades


# ── Upload ───────────────────────────────────────────────────────────────────

def _upload_trades(db: Session, account_id: int, user_id: int, rows: list[dict]) -> int:
    """Upsert by ``(user_id, ctrader_deal_id)``. Returns the number of
    *genuinely new* rows — re-runs with the same deals return 0."""
    if not rows:
        return 0
    deal_ids = [r["ctrader_deal_id"] for r in rows]
    existing = (
        db.query(Trade)
        .filter(and_(Trade.user_id == user_id, Trade.ctrader_deal_id.in_(deal_ids)))
        .count()
    )
    upsert(
        db, Trade, rows, ["user_id", "ctrader_deal_id"],
        ["exit_price", "close_time", "profit_loss", "commission", "swap",
         "status", "stop_loss", "take_profit"],
    )
    db.commit()
    return len(rows) - existing


def _notify(user_id: int) -> None:
    """Fire a WebSocket cache-invalidation notice. Mirrors the pattern used
    by MT5/Bybit/Binance sync modules."""
    if _main_loop is None:
        return
    try:
        from .ws_manager import ws_manager
        asyncio.run_coroutine_threadsafe(
            ws_manager.broadcast_to_user(user_id, {"type": "update", "resource": "all"}),
            _main_loop,
        )
    except Exception:
        logger.debug("WS notify failed", exc_info=True)


# ── Per-account sync ─────────────────────────────────────────────────────────

def _sync_one(db: Session, account: Account) -> int:
    """Pull deltas for one account. Returns number of new trades inserted.

    Never raises for expected conditions (invalid tokens, offline broker) —
    those are logged and the loop moves on. Unexpected exceptions propagate so
    ``_loop`` can log and continue.
    """
    if account.ctrader_needs_reauth:
        logger.debug("cTrader acc=%s needs_reauth, skipping", account.id)
        return 0

    try:
        access_token = ctrader_oauth.refresh_if_needed(db, account)
    except ctrader_oauth.NeedsReauthError:
        logger.warning("cTrader acc=%s refresh failed, flagged needs_reauth", account.id)
        return 0

    now = datetime.now(timezone.utc)
    from_ts = _LAST_SYNC.get(account.id, now - _INITIAL_BACKFILL)

    # Import lazily so tests don't pull Twisted unless they need it.
    from .ctrader_client import CTraderClient, CTraderError

    try:
        with CTraderClient(
            access_token=access_token,
            account_id=account.ctrader_account_id,
            host_type=settings.CTRADER_HOST_TYPE,
        ) as c:
            symbols = c.list_symbols()
            deals = c.list_deals(from_ts, now)
    except CTraderError as e:
        logger.warning("cTrader sync failed for acc=%s: %s", account.id, e)
        return 0

    rows = _group_deals_into_trades(
        deals, symbols,
        account_id=account.id, user_id=account.user_id,
        currency=account.currency or "USD",
    )
    new_count = _upload_trades(db, account.id, account.user_id, rows)

    # Advance the watermark to the latest deal we actually saw. If there
    # weren't any, move it to "now" anyway so we don't re-scan the whole
    # backfill window each cycle.
    latest_ms = max((d.created_timestamp_ms for d in deals), default=0)
    _LAST_SYNC[account.id] = datetime.fromtimestamp(latest_ms / 1000, tz=timezone.utc) if latest_ms else now

    if new_count:
        logger.info("[ctrader] acc=%s deals=%d new=%d", account.id, len(deals), new_count)
        _notify(account.user_id)
    return new_count


# ── Loop ─────────────────────────────────────────────────────────────────────

def _active_accounts(db: Session) -> list[Account]:
    return (
        db.query(Account)
        .filter(
            Account.is_active.is_(True),
            Account.ctrader_account_id.isnot(None),
            Account.ctrader_refresh_token.isnot(None),
        )
        .all()
    )


def _run_once() -> None:
    db = SessionLocal()
    try:
        for acc in _active_accounts(db):
            try:
                _sync_one(db, acc)
            except Exception:
                logger.exception("cTrader sync crashed for acc=%s", acc.id)
    finally:
        db.close()


def start_sync_loop(stop_event: threading.Event | None = None) -> threading.Thread | None:
    """Start the background sync daemon. No-op when feature-flagged off.

    Returns the thread handle (for tests to ``join`` if they start it) or
    ``None`` when disabled.
    """
    if not settings.CTRADER_ENABLED:
        logger.info("cTrader sync disabled (CTRADER_ENABLED=false)")
        return None

    stop = stop_event or threading.Event()
    interval_sec = max(60, settings.CTRADER_SYNC_INTERVAL_MINUTES * 60)

    def _loop() -> None:
        # Small stagger so we don't thrash the DB the very instant the app boots.
        if stop.wait(5):
            return
        while not stop.is_set():
            t0 = time.monotonic()
            try:
                _run_once()
            except Exception:
                logger.exception("cTrader sync cycle failed")
            # Subtract elapsed to keep a roughly constant period.
            wait = max(1.0, interval_sec - (time.monotonic() - t0))
            if stop.wait(wait):
                break

    t = threading.Thread(target=_loop, daemon=True, name="ctrader-sync")
    t.start()
    return t
