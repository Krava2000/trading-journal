"""
Bybit Background Sync
Циклично синкает аккаунты с Bybit API ключами каждые 5 минут.
Работает на любой ОС без MT5 терминала.
"""

import asyncio
import logging
import time
import threading
from datetime import datetime, timezone, timedelta

from .sync_common import calc_session as _calc_session

logger = logging.getLogger("bybit_sync")

CYCLE_INTERVAL = 30    # секунд между полными циклами
DAYS_INITIAL   = 180   # глубина истории при первом запуске

_stop_event        = threading.Event()
_force_sync_event  = threading.Event()
_main_loop: asyncio.AbstractEventLoop | None = None
_thread: threading.Thread | None = None
_status_lock       = threading.Lock()

sync_status: dict = {
    "state": "idle",
    "current_account": None,
    "accounts_done": 0,
    "accounts_total": 0,
    "error": None,
}


def _update_status(**kwargs):
    with _status_lock:
        sync_status.update(kwargs)


def get_status() -> dict:
    with _status_lock:
        return dict(sync_status)


def _notify(user_id: int, resource: str = "all"):
    if _main_loop is None:
        return
    from .ws_manager import manager
    asyncio.run_coroutine_threadsafe(
        manager.notify_user(user_id, {"type": "update", "resource": resource}),
        _main_loop,
    )


def _fetch_closed_trades(session, date_from: datetime) -> list:
    """Fetch closed positions via Bybit get_closed_pnl (with commission).
    Chunked by 30 days — Bybit API may return incomplete results for large windows."""
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = int(date_from.timestamp() * 1000)
    chunk_7d = 7 * 24 * 60 * 60 * 1000 - 1000  # 7 days minus 1s (API limit)

    all_trades = []
    seen_ids = set()
    chunk_start = start_ms

    while chunk_start < now_ms:
        chunk_end = min(chunk_start + chunk_7d, now_ms)
        trades = _fetch_closed_pnl_chunk(session, chunk_start, chunk_end)
        for t in trades:
            oid = t["bybit_order_id"]
            if oid not in seen_ids:
                seen_ids.add(oid)
                all_trades.append(t)
        chunk_start = chunk_end

    logger.info(f"[Bybit] Fetched {len(all_trades)} closed trades")
    return all_trades


def _fetch_closed_pnl_chunk(session, start_ms: int, end_ms: int) -> list:
    """Fetch one time chunk of closed PnL results."""
    trades = []
    cursor = None

    while True:
        params = {
            "category": "linear",
            "limit": 100,
            "startTime": start_ms,
            "endTime": end_ms,
        }
        if cursor:
            params["cursor"] = cursor

        resp = session.get_closed_pnl(**params)
        if resp["retCode"] != 0:
            raise RuntimeError(f"Bybit API error: {resp['retMsg']}")

        items = resp["result"].get("list", [])
        for item in items:
            # side = closing side: Buy closes a SHORT, Sell closes a LONG
            direction = "sell" if item["side"] == "Buy" else "buy"
            open_time = datetime.fromtimestamp(int(item["createdTime"]) / 1000, tz=timezone.utc)
            close_time = datetime.fromtimestamp(int(item["updatedTime"]) / 1000, tz=timezone.utc)
            entry_price = float(item.get("avgEntryPrice") or item.get("entryPrice") or 0)
            exit_price = float(item.get("avgExitPrice") or item.get("exitPrice") or 0)
            qty = float(item.get("qty") or item.get("size") or 0)
            pnl = float(item.get("closedPnl") or 0)
            # Commission from openFee + closeFee (available in closed PnL response).
            # Stored negative (cost) so net PnL = profit_loss + commission + swap works
            # consistently with MT5/cTrader/manual entries.
            commission = -(abs(float(item.get("openFee") or 0)) + abs(float(item.get("closeFee") or 0)))

            trades.append({
                "symbol": item["symbol"],
                "direction": direction,
                "status": "closed",
                "entry_price": entry_price,
                "exit_price": exit_price,
                "lots": qty,
                "profit_loss": round(pnl, 2),
                "commission": round(commission, 2),
                "swap": 0.0,
                "stop_loss": None,
                "take_profit": None,
                "open_time": open_time,
                "close_time": close_time,
                "bybit_order_id": item.get("orderId") or str(item.get("createdTime", "")),
            })

        cursor = resp["result"].get("nextPageCursor")
        if not cursor or not items:
            break

    return trades


def _fetch_sl_tp_from_orders(session, date_from: datetime) -> dict:
    """Fetch order history to get SL/TP prices.
    Returns {symbol: [{sl, tp, side, time}]} for matching by symbol+time.
    """
    start_ms = int(date_from.timestamp() * 1000)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    chunk_7d = 7 * 24 * 60 * 60 * 1000 - 1000
    orders_by_symbol: dict[str, list] = {}

    chunk_start = start_ms
    while chunk_start < now_ms:
        chunk_end = min(chunk_start + chunk_7d, now_ms)
        cursor = None

        while True:
            params = {
                "category": "linear",
                "startTime": chunk_start,
                "endTime": chunk_end,
                "limit": 50,
            }
            if cursor:
                params["cursor"] = cursor

            try:
                resp = session.get_order_history(**params)
                if resp["retCode"] != 0:
                    logger.warning(f"[Bybit] Order history error: {resp['retMsg']}")
                    break
            except Exception as e:
                logger.warning(f"[Bybit] Failed to fetch order history: {e}")
                break

            items = resp["result"].get("list", [])
            for o in items:
                sl = o.get("stopLoss")
                tp = o.get("takeProfit")
                sl_val = float(sl) if sl and float(sl) > 0 else None
                tp_val = float(tp) if tp and float(tp) > 0 else None
                if sl_val or tp_val:
                    symbol = o.get("symbol", "")
                    orders_by_symbol.setdefault(symbol, []).append({
                        "sl": sl_val,
                        "tp": tp_val,
                        "side": o.get("side", ""),
                        "time": int(o.get("createdTime", 0)),
                        "matched": False,
                    })

            cursor = resp["result"].get("nextPageCursor")
            if not cursor or not items:
                break

        chunk_start = chunk_end

    # Sort by time per symbol
    total = 0
    for sym in orders_by_symbol:
        orders_by_symbol[sym].sort(key=lambda x: x["time"])
        total += len(orders_by_symbol[sym])
    if total:
        logger.info(f"[Bybit] Found {total} orders with SL/TP across {len(orders_by_symbol)} symbols")
    return orders_by_symbol


def _match_sl_tp(trade: dict, orders: list):
    """Match SL/TP orders to a trade by side and time proximity."""
    if not orders:
        return None, None

    close_ms = int(trade["close_time"].timestamp() * 1000)
    sl = None
    tp = None
    matched_orders = []

    for o in reversed(orders):
        if o["matched"]:
            continue
        if o["time"] > close_ms + 60000:
            continue

        # Take SL if we need it and order has it
        if o.get("sl") and sl is None:
            sl = o["sl"]
            matched_orders.append(o)

        # Take TP if we need it and order has it
        if o.get("tp") and tp is None:
            tp = o["tp"]
            if o not in matched_orders:
                matched_orders.append(o)

        # Found both — done
        if sl is not None and tp is not None:
            break

    # Mark all used orders as matched
    for o in matched_orders:
        o["matched"] = True

    return sl, tp


def _upload_bybit_trades(db, account_id: int, trades: list) -> int:
    """Upsert trades by bybit_order_id."""
    from .models import Trade, TradeDirection, TradeStatus
    from .db_utils import upsert, get_account_user_id
    from sqlalchemy import and_

    if not trades:
        return 0

    user_id = get_account_user_id(db, account_id)
    rows = []
    for t in trades:
        order_id = t.get("bybit_order_id")
        if not order_id:
            continue
        rows.append({
            "account_id": account_id,
            "user_id": user_id,
            "symbol": t["symbol"],
            "direction": TradeDirection(t["direction"]),
            "status": TradeStatus(t["status"]),
            "entry_price": t["entry_price"],
            "exit_price": t["exit_price"],
            "lots": t["lots"],
            "profit_loss": t["profit_loss"],
            "commission": t["commission"],
            "swap": t["swap"],
            "stop_loss": t.get("stop_loss"),
            "take_profit": t.get("take_profit"),
            "open_time": t["open_time"],
            "close_time": t["close_time"],
            "bybit_order_id": order_id,
            "session": _calc_session(t.get("open_time")),
        })

    if not rows:
        return 0

    order_ids = [r["bybit_order_id"] for r in rows]
    existing = (
        db.query(Trade)
        .filter(and_(Trade.user_id == user_id, Trade.bybit_order_id.in_(order_ids)))
        .count()
    )
    # stop_loss / take_profit intentionally excluded — preserve user's
    # manual edits in the journal. SL/TP are still written on first INSERT.
    upsert(db, Trade, rows, ["user_id", "bybit_order_id"], [
        "status", "exit_price", "close_time", "profit_loss", "commission",
    ])
    db.commit()
    return len(rows) - existing


def _sync_one(db, account, last_synced: dict, days: int = None) -> int:
    t0 = time.monotonic()
    name = account.name

    try:
        from pybit.unified_trading import HTTP
    except ImportError:
        logger.error(f"[Bybit][{name}] pybit not installed")
        raise RuntimeError("pybit не установлен. Выполни: pip install pybit")

    logger.info(f"[Bybit][{name}] Starting sync (account_id={account.id})")

    # Bybit creds auto-decrypted by EncryptedString on load.
    session = HTTP(
        testnet=account.bybit_testnet or False,
        api_key=account.bybit_api_key,
        api_secret=account.bybit_api_secret,
    )

    if days:
        date_from = datetime.now(timezone.utc) - timedelta(days=min(days, 720))  # Bybit: max ~2 years
    elif account.id in last_synced:
        date_from = last_synced[account.id] - timedelta(seconds=30)
    else:
        date_from = datetime.now(timezone.utc) - timedelta(days=DAYS_INITIAL)
    now = datetime.now(timezone.utc)

    logger.info(f"[Bybit][{name}] Fetching trades: from={date_from.isoformat()}")

    # 1. Fetch closed PnL
    trades = _fetch_closed_trades(session, date_from)

    # 2. Fetch order history for SL/TP and match by symbol + time
    if trades:
        sl_tp_by_symbol = _fetch_sl_tp_from_orders(session, date_from)
        matched = 0
        for t in trades:
            symbol_orders = sl_tp_by_symbol.get(t["symbol"], [])
            sl, tp = _match_sl_tp(t, symbol_orders)
            if sl or tp:
                t["stop_loss"] = sl
                t["take_profit"] = tp
                matched += 1
        if matched:
            logger.info(f"[Bybit][{name}] Matched SL/TP for {matched} trades")

    logger.info(f"[Bybit][{name}] Fetched {len(trades)} trades")

    new_count = _upload_bybit_trades(db, account.id, trades)

    # Update balance
    try:
        wallet = session.get_wallet_balance(accountType="UNIFIED")
        if wallet["retCode"] == 0:
            w = wallet["result"]["list"][0]
            total_balance = float(w.get("totalWalletBalance", 0))
            total_equity = float(w.get("totalEquity", 0))
            from .models import Account as AccountModel
            acc_obj = db.query(AccountModel).filter_by(id=account.id).first()
            if acc_obj:
                acc_obj.current_balance = total_balance
                acc_obj.current_equity = total_equity
                if not acc_obj.initial_balance or acc_obj.initial_balance == 0:
                    acc_obj.initial_balance = total_balance
                    logger.info(f"[Bybit][{name}] Set initial_balance = {total_balance}")
                db.commit()
                logger.info(f"[Bybit][{name}] Balance updated: {total_balance} (equity: {total_equity})")
    except Exception as e:
        logger.warning(f"[Bybit][{name}] Failed to update balance: {e}")

    last_synced[account.id] = now
    elapsed = time.monotonic() - t0
    logger.info(f"[Bybit][{name}] Sync complete: +{new_count} trades in {elapsed:.1f}s")
    return new_count


def sync_accounts_now(account_ids: list[int], days: int = None):
    """Sync specific Bybit accounts immediately. Called from API endpoint."""
    import sentry_sdk
    from .observability import set_sentry_component
    set_sentry_component("bybit_sync")

    from .database import SessionLocal
    from .models import Account

    logger.info(f"[Bybit] Starting sync for {len(account_ids)} account(s): {account_ids}, days={days}")
    last_synced: dict = {}

    for aid in account_ids:
        db = SessionLocal()
        try:
            account = db.query(Account).filter(Account.id == aid).first()
            if not account:
                logger.warning(f"[Bybit] Account id={aid} not found, skipping")
                continue
            new = _sync_one(db, account, last_synced, days=days)
            _notify(account.user_id, "all")
        except Exception as e:
            logger.error(f"[Bybit][{account.name if account else aid}] FAILED: {e}", exc_info=True)
            sentry_sdk.capture_exception(e)
        finally:
            db.close()

    logger.info(f"[Bybit] Finished sync")


def _sync_loop():
    from .database import SessionLocal
    from .models import Account

    last_synced: dict = {}

    while not _stop_event.is_set():
        db = SessionLocal()
        try:
            accounts = db.query(Account).filter(
                Account.bybit_api_key.isnot(None),
                Account.bybit_api_secret.isnot(None),
                Account.is_active == True,
            ).order_by(Account.id.asc()).all()
        finally:
            db.close()

        total = len(accounts)
        _update_status(state="syncing" if total else "idle", current_account=None, accounts_done=0, accounts_total=total, error=None)

        for i, account in enumerate(accounts):
            if _stop_event.is_set():
                break

            _update_status(current_account=account.name)
            db = SessionLocal()
            try:
                new = _sync_one(db, account, last_synced)
                _notify(account.user_id, "all")
            except Exception as e:
                logger.error(f"[Bybit][{account.name}] Sync FAILED: {e}", exc_info=True)
                _update_status(error=f"{account.name}: {e}")
                _notify(account.user_id, "accounts")
            finally:
                db.close()

            _update_status(accounts_done=i + 1)

        _update_status(state="idle", current_account=None)

        _force_sync_event.wait(timeout=CYCLE_INTERVAL)
        _force_sync_event.clear()


def set_loop(loop: asyncio.AbstractEventLoop):
    """Set the asyncio event loop for WebSocket notifications."""
    global _main_loop
    _main_loop = loop


def start(loop: asyncio.AbstractEventLoop):
    global _main_loop, _thread, _stop_event
    _main_loop = loop
    _stop_event.clear()
    _thread = threading.Thread(target=_sync_loop, daemon=True, name="bybit-sync")
    _thread.start()
    logger.info("Bybit синк запущен")


def force_sync():
    _force_sync_event.set()


def stop():
    global _thread
    _stop_event.set()
    _force_sync_event.set()
    if _thread and _thread.is_alive():
        _thread.join(timeout=15)
    _thread = None
