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
from typing import Optional

from sqlalchemy import and_
from sqlalchemy.orm import Session

from . import ctrader_oauth
from .config import settings
from .database import SessionLocal
from .sync_common import calc_session as _calc_session
from .db_utils import upsert
from .models import Account, Trade, TradeDirection, TradeStatus

logger = logging.getLogger(__name__)

# Per-account high-water mark so subsequent runs only fetch deltas. Keyed by
# our internal ``Account.id`` so multi-account sync cycles stay independent.
_LAST_SYNC: dict[int, datetime] = {}

# Earliest opening-deal timestamp (ms) per ``(account_id, position_id)`` seen
# across cycles. A position held across a sync boundary closes in a later window
# than its open deal, so without this its open_time would collapse to the close
# time. Keyed by account because Spotware position_ids are per-trading-account
# (two accounts can share id "1"), mirroring ``_LAST_SYNC``'s scoping. Lives for
# the process lifetime; on restart the initial 90-day backfill repopulates it.
_OPEN_TIMES: dict[tuple[int, str], int] = {}

# Status snapshot exposed via /accounts/sync-status so the UI's poll loop
# knows when a manually-triggered cTrader sync is in flight.
_status_lock = threading.Lock()
sync_status: dict = {
    "state": "idle",
    "current_account": None,
    "accounts_done": 0,
    "accounts_total": 0,
    "error": None,
    "user_id": None,  # owner of the current/last run — /accounts/sync-status scopes details by it
}


def _update_status(**kwargs) -> None:
    with _status_lock:
        sync_status.update(kwargs)


def get_status() -> dict:
    with _status_lock:
        return dict(sync_status)

# Default backfill window on first sync for an account. 90 days ≈ 13 week-
# chunks against Spotware's paged DealList API — large enough to cover most
# trader journals, small enough that occasional Deferred timeouts on live
# hosts don't derail the whole cycle. Subsequent cycles pick up the delta via
# `_LAST_SYNC`, so true deep-history is just "keep hitting Sync".
_INITIAL_BACKFILL = timedelta(days=90)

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
    tz: str = "UTC",
    sl_tp_map: dict[str, tuple[float | None, float | None]] | None = None,
    symbol_details: dict[int, dict] | None = None,
    known_open_times: dict[str, int] | None = None,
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

        # Spotware's ProtoOADeal.volume is in cents of the symbol's base unit
        # (e.g. 1/100 oz for XAUAUD). symbol.lotSize is "base-unit-cents per
        # 1 lot", so lots = volume / lotSize. For partial closes we prefer
        # close_position_lots (the slice that was actually closed by this
        # deal) — for full closes and simple opens it matches volume.
        lot_size = (symbol_details or {}).get(d.symbol_id, {}).get("lotSize") or 0
        raw_vol = d.close_position_lots or d.filled_volume or d.volume or 0
        lots = raw_vol / lot_size if lot_size else raw_vol / 100.0

        # Prefer the open deal in this window; else a remembered open from an
        # earlier cycle; else (genuinely unknown) the close time as last resort.
        open_ms = (
            opens_by_position.get(d.position_id)
            or (known_open_times or {}).get(d.position_id)
            or d.created_timestamp_ms
        )
        open_dt = datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc)
        close_dt = datetime.fromtimestamp(d.created_timestamp_ms / 1000, tz=timezone.utc)

        # Invert the closing trade's side to recover the original position
        # direction: a SELL deal closes a BUY position, and vice versa.
        direction = "sell" if d.trade_side == "BUY" else "buy"

        # Spotware scales monetary amounts by a per-message moneyDigits exponent
        # (real = protocol / 10**moneyDigits). commission rides the deal's digits;
        # grossProfit/swap come from closePositionDetail with its own. Hardcoding
        # /100 corrupted P&L for accounts whose moneyDigits != 2.
        commission = d.commission / (10 ** d.money_digits)
        swap = d.swap / (10 ** d.close_money_digits)
        profit_loss = d.gross_profit / (10 ** d.close_money_digits)

        symbol = symbols.get(d.symbol_id) or f"symbol#{d.symbol_id}"
        sl, tp = (sl_tp_map or {}).get(d.position_id, (None, None))

        trades.append({
            "account_id": account_id,
            "user_id": user_id,
            "symbol": symbol,
            "direction": TradeDirection(direction),
            "status": TradeStatus.closed,
            "entry_price": d.close_position_entry_price,
            "exit_price": d.execution_price,
            "stop_loss": sl,
            "take_profit": tp,
            "lots": lots,
            "profit_loss": round(profit_loss, 2),
            "commission": round(commission, 2),
            "swap": round(swap, 2),
            "open_time": open_dt,
            "close_time": close_dt,
            "currency": currency,
            "source": "sync",
            "ctrader_deal_id": d.deal_id,
            "session": _calc_session(open_dt, tz),
        })
    return trades


# ── Cancelled-order trades ────────────────────────────────────────────────────

def _build_cancelled_trades(
    orders: list,
    symbols: dict[int, str],
    account_id: int,
    user_id: int,
    currency: str,
    tz: str = "UTC",
    symbol_details: dict[int, dict] | None = None,
    position_entry_prices: dict[str, float] | None = None,
) -> list[dict]:
    """Turn cancelled/expired orders into ``status=cancelled`` Trade rows.

    These orders never filled (no deal, no P&L) — the trader still wants to
    see them in the journal so *filtered-by-cancelled* mirrors the broker's
    Order History. The submitted price becomes ``entry_price``; there's no
    exit.
    """
    out: list[dict] = []
    for o in orders:
        if o.order_status not in ("CANCELLED", "EXPIRED", "REJECTED"):
            continue
        lot_size = (symbol_details or {}).get(o.symbol_id, {}).get("lotSize") or 0
        raw_vol = o.volume or 0
        lots = raw_vol / lot_size if lot_size else raw_vol / 100.0
        # STOP_LOSS_TAKE_PROFIT order type is a bracket attached to an open
        # position — stopPrice = SL level, limitPrice = TP level, and there
        # is no submitted entry. We recover the entry from the position's
        # opening deal so the row still fits our non-nullable entry_price.
        is_bracket = o.order_type == "STOP_LOSS_TAKE_PROFIT"
        if is_bracket:
            sl = o.stop_price or o.stop_loss
            tp = o.limit_price or o.take_profit
            entry = (position_entry_prices or {}).get(o.position_id)
        else:
            sl = o.stop_loss
            tp = o.take_profit
            entry = o.limit_price or o.stop_price
        if not entry:
            # MARKET orders cancelled mid-fill and orphan brackets with no
            # traceable position entry — nothing meaningful to render.
            continue
        direction = "buy" if o.trade_side == "BUY" else "sell"
        open_dt = datetime.fromtimestamp(o.created_timestamp_ms / 1000, tz=timezone.utc) if o.created_timestamp_ms else datetime.now(timezone.utc)
        out.append({
            "account_id": account_id,
            "user_id": user_id,
            "symbol": symbols.get(o.symbol_id) or f"symbol#{o.symbol_id}",
            "direction": TradeDirection(direction),
            "status": TradeStatus.cancelled,
            "entry_price": entry,
            "exit_price": None,
            "stop_loss": sl,
            "take_profit": tp,
            "lots": lots,
            "profit_loss": 0.0,
            "commission": 0.0,
            "swap": 0.0,
            "open_time": open_dt,
            "close_time": open_dt,
            "currency": currency,
            "source": "sync",
            "ctrader_order_id": o.order_id,
            "session": _calc_session(open_dt, tz),
        })
    return out


def _upload_cancelled_trades(db: Session, account_id: int, user_id: int, rows: list[dict]) -> int:
    if not rows:
        return 0
    order_ids = [r["ctrader_order_id"] for r in rows]
    existing = (
        db.query(Trade)
        .filter(and_(Trade.user_id == user_id, Trade.ctrader_order_id.in_(order_ids)))
        .count()
    )
    # stop_loss / take_profit intentionally excluded — preserve user's
    # manual edits in the journal. SL/TP are still written on first INSERT.
    upsert(
        db, Trade, rows, ["user_id", "ctrader_order_id"],
        ["entry_price", "lots", "status"],
    )
    db.commit()
    return len(rows) - existing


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
    # stop_loss / take_profit intentionally excluded — preserve user's
    # manual edits in the journal. SL/TP are still written on first INSERT.
    upsert(
        db, Trade, rows, ["user_id", "ctrader_deal_id"],
        ["exit_price", "close_time", "profit_loss", "commission", "swap",
         "status", "lots", "entry_price"],
    )
    db.commit()
    return len(rows) - existing


def _notify(user_id: int) -> None:
    """Fire a WebSocket cache-invalidation notice. Mirrors the pattern used
    by MT5/Bybit/Binance sync modules."""
    if _main_loop is None:
        return
    try:
        from .ws_manager import manager
        asyncio.run_coroutine_threadsafe(
            manager.notify_user(user_id, {"type": "update", "resource": "all"}),
            _main_loop,
        )
    except Exception:
        logger.exception("WS notify failed")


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
    from .ctrader_client import CTraderClient, CTraderError, needs_reauth

    host_type = "live" if account.ctrader_is_live else "demo"
    try:
        with CTraderClient(
            access_token=access_token,
            account_id=account.ctrader_account_id,
            host_type=host_type,
        ) as c:
            symbols = c.list_symbols()
            deals = c.list_deals(from_ts, now)
            orders = c.list_orders(from_ts, now)
            sl_tp_map = c.sl_tp_map_from_orders(orders)
            sym_ids = list({d.symbol_id for d in deals} | {o.symbol_id for o in orders if o.symbol_id})
            details = c.symbol_details(sym_ids) if sym_ids else {}
            try:
                info = c.account_info()
                balance = info.get("balance")
                if isinstance(balance, (int, float)):
                    account.current_balance = float(balance)
                    db.commit()
            except Exception:
                logger.debug("cTrader account_info failed for acc=%s", account.id, exc_info=True)
    except CTraderError as e:
        if needs_reauth(e):
            # Spotware says the grant is dead (token invalid/expired, account
            # gone from the cTrader ID). Same flag refresh_if_needed sets: the
            # loop skips the account and the UI shows "reconnect" instead of
            # us hammering Spotware every cycle.
            account.ctrader_needs_reauth = True
            db.commit()
            logger.warning("cTrader acc=%s rejected by Spotware (%s), flagged needs_reauth", account.id, e)
            return 0
        logger.warning("cTrader sync failed for acc=%s: %s", account.id, e)
        return 0

    # Remember opening-deal times so a closing deal arriving in a later window
    # (after the watermark advanced past the open) can still recover open_time.
    # Scoped by account.id — position_ids are not unique across accounts.
    for d in deals:
        if d.close_position_entry_price is None:
            key = (account.id, d.position_id)
            prev = _OPEN_TIMES.get(key)
            if prev is None or d.created_timestamp_ms < prev:
                _OPEN_TIMES[key] = d.created_timestamp_ms

    known_open_times = {
        pid: ts for (aid, pid), ts in _OPEN_TIMES.items() if aid == account.id
    }
    rows = _group_deals_into_trades(
        deals, symbols,
        account_id=account.id, user_id=account.user_id,
        currency=account.currency or "USD",
        tz=account.timezone,
        sl_tp_map=sl_tp_map,
        symbol_details=details,
        known_open_times=known_open_times,
    )
    # Opening-deal entry price per position, used to anchor cancelled SL/TP
    # brackets (those have no submitted price of their own).
    position_entries = {
        d.position_id: d.close_position_entry_price
        for d in deals
        if d.close_position_entry_price is not None
    }
    cancelled_rows = _build_cancelled_trades(
        orders, symbols,
        account_id=account.id, user_id=account.user_id,
        currency=account.currency or "USD",
        tz=account.timezone,
        symbol_details=details,
        position_entry_prices=position_entries,
    )
    new_count = _upload_trades(db, account.id, account.user_id, rows)
    new_count += _upload_cancelled_trades(db, account.id, account.user_id, cancelled_rows)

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
    import sentry_sdk
    from .observability import set_sentry_component
    set_sentry_component("ctrader_sync")

    db = SessionLocal()
    try:
        for acc in _active_accounts(db):
            try:
                _sync_one(db, acc)
            except Exception as e:
                # Roll back so a session-deactivating error on this account
                # doesn't poison the shared session for every account after it.
                db.rollback()
                logger.exception("cTrader sync crashed for acc=%s", acc.id)
                sentry_sdk.capture_exception(e)
    finally:
        db.close()


def sync_accounts_now(account_ids: list[int]) -> None:
    """One-shot sync for a specific list of cTrader account IDs. Invoked by
    the manual "Sync now" button; runs in its own thread."""
    import sentry_sdk
    from .observability import set_sentry_component
    set_sentry_component("ctrader_sync")

    if not settings.CTRADER_ENABLED:
        logger.info("cTrader sync disabled — ignoring sync_accounts_now")
        return
    db = SessionLocal()
    try:
        accounts = (
            db.query(Account)
            .filter(Account.id.in_(account_ids), Account.ctrader_account_id.isnot(None))
            .all()
        )
        _update_status(state="syncing", accounts_total=len(accounts), accounts_done=0, error=None, user_id=None)
        err: dict | None = None
        for acc in accounts:
            _update_status(current_account=acc.id, user_id=acc.user_id)
            try:
                _sync_one(db, acc)
            except Exception as e:
                # Roll back so one account's failure doesn't poison the shared
                # session for the rest of the batch.
                db.rollback()
                logger.exception("cTrader manual sync crashed for acc=%s", acc.id)
                sentry_sdk.capture_exception(e)
                from .safe_errors import safe_broker_error
                err = safe_broker_error(e, "ctrader")
            _update_status(accounts_done=sync_status["accounts_done"] + 1)
        _update_status(state="error" if err else "idle", current_account=None, error=err)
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
            except Exception as e:
                logger.exception("cTrader sync cycle failed")
                import sentry_sdk
                sentry_sdk.capture_exception(e)
            # Subtract elapsed to keep a roughly constant period.
            wait = max(1.0, interval_sec - (time.monotonic() - t0))
            if stop.wait(wait):
                break

    t = threading.Thread(target=_loop, daemon=True, name="ctrader-sync")
    t.start()
    return t
