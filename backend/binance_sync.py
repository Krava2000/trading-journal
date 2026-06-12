"""
Binance Sync
Syncs accounts with Binance API credentials.
Supports USDM futures (linear perpetuals) — same as Bybit sync scope.
"""

import logging
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta

from .sync_common import calc_session as _calc_session

logger = logging.getLogger("binance_sync")

DAYS_INITIAL = 180  # 6 months — covers most recent trading history


# Sync status — same shape as bybit_sync / mt5_sync / ctrader_sync so
# /health/detailed can return all four uniformly.
_status_lock = threading.Lock()
sync_status: dict = {
    "state": "idle",            # "idle" | "syncing" | "error"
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
    # Runs in a worker thread with no running event loop, so asyncio.get_running_loop()
    # would raise and the notify would be dropped — frontend cache never invalidates.
    # Delegate to notify_user_sync, which dispatches onto the persisted main loop
    # (set in main.lifespan), matching bybit_sync/mt5_sync.
    from .ws_manager import notify_user_sync
    notify_user_sync(user_id, {"type": "update", "resource": resource})


def _match_sl_tp(symbol: str, close_ts_ms: int, direction: str, orders: list):
    """Match SL/TP orders to a trade by symbol, side, and time proximity.

    Logic: SL/TP orders are on the closing side (SELL for longs, BUY for shorts).
    We find the closest unmatched STOP_MARKET and TAKE_PROFIT_MARKET orders
    that were created before or near the trade's close time.
    """
    if not orders:
        return None, None

    # For long: SL/TP orders close with SELL. For short: with BUY.
    target_side = "SELL" if direction == "buy" else "BUY"

    sl_price = None
    tp_price = None

    # Find closest unmatched orders created before close (+1 min tolerance)
    candidates = [
        o for o in orders
        if not o["matched"]
        and o["side"] == target_side
        and o["time"] <= close_ts_ms + 60000
    ]

    # Walk from most recent backward — closest match first
    for o in reversed(candidates):
        if o["type"] == "STOP_MARKET" and sl_price is None:
            sl_price = o["stopPrice"]
            o["matched"] = True
        elif o["type"] == "TAKE_PROFIT_MARKET" and tp_price is None:
            tp_price = o["stopPrice"]
            o["matched"] = True
        if sl_price is not None and tp_price is not None:
            break

    return sl_price, tp_price


def _fetch_futures_trades(client, date_from: datetime) -> list:
    """Fetch closed USDM futures trades from Binance using orders + income."""
    start_ms = int(date_from.timestamp() * 1000)
    trades = []

    try:
        # 1. Get income history (PnL entries) with pagination to know which symbols had activity
        income = []
        cursor_time = start_ms
        while True:
            batch = client.futures_income_history(
                incomeType="REALIZED_PNL",
                startTime=cursor_time,
                limit=1000,
            )
            if not batch:
                break
            income.extend(batch)
            if len(batch) < 1000:
                break
            # Move cursor to last item's time + 1ms to avoid duplicates
            cursor_time = int(batch[-1]["time"]) + 1
            if cursor_time >= int(datetime.now(timezone.utc).timestamp() * 1000):
                break

        symbols = set()
        for item in income:
            if item.get("symbol"):
                symbols.add(item["symbol"])
        logger.info(f"[Futures] Found {len(income)} income entries across {len(symbols)} symbols: {symbols}")

        if not symbols:
            return trades

        # 2. Get commissions (with pagination)
        comm_map: dict[str, float] = {}
        try:
            commissions = []
            cursor_time = start_ms
            while True:
                batch = client.futures_income_history(
                    incomeType="COMMISSION",
                    startTime=cursor_time,
                    limit=1000,
                )
                if not batch:
                    break
                commissions.extend(batch)
                if len(batch) < 1000:
                    break
                cursor_time = int(batch[-1]["time"]) + 1
                if cursor_time >= int(datetime.now(timezone.utc).timestamp() * 1000):
                    break

            for c in commissions:
                sym = c.get("symbol", "")
                ts = int(c["time"])
                key = f"{sym}_{ts // 60000}"
                # Stored negative (cost) so net PnL = profit_loss + commission + swap
                # works consistently. Binance reports COMMISSION income negative
                # already, but normalize via -abs() in case any entry comes positive.
                comm_map[key] = comm_map.get(key, 0) - abs(float(c.get("income", 0)))
            logger.info(f"[Futures] Fetched {len(commissions)} commission entries")
        except Exception as e:
            logger.warning(f"[Futures] Failed to fetch commissions: {e}")

        # 3. Group income by symbol + minute
        pnl_groups: dict[str, dict] = {}
        for item in income:
            pnl = float(item.get("income", 0))
            if pnl == 0:
                continue
            sym = item.get("symbol", "UNKNOWN")
            ts = int(item["time"])
            key = f"{sym}_{ts // 60000}"
            if key not in pnl_groups:
                pnl_groups[key] = {"symbol": sym, "pnl": 0.0, "ts": ts, "tran_id": item.get("tranId", str(ts))}
            pnl_groups[key]["pnl"] += pnl
            if ts < pnl_groups[key]["ts"]:
                pnl_groups[key]["ts"] = ts

        # 4. Fetch userTrades + orders per symbol (parallel, chunked by 7 days)
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        chunk_7d = 7 * 24 * 60 * 60 * 1000 - 1000
        trade_details: dict[str, dict] = {}  # minute_key -> {price, qty, side}
        sl_tp_orders: dict[str, list] = {}   # symbol -> [{type, stopPrice, side, time}]

        # Collect trade timestamps per symbol for smart order chunk skipping
        trade_minutes_by_symbol: dict[str, set] = {}
        for item in income:
            sym = item.get("symbol")
            if sym:
                trade_minutes_by_symbol.setdefault(sym, set()).add(int(item["time"]) // 60000)

        max_orders_lookback = 89 * 24 * 60 * 60 * 1000
        orders_start_ms = max(start_ms, now_ms - max_orders_lookback)

        def _fetch_symbol_data(symbol: str):
            """Fetch userTrades + SL/TP orders for one symbol."""
            details = {}
            count = 0

            # 4a. userTrades (chunked by 7 days, skip chunks with no trades)
            # income (REALIZED_PNL) is produced BY these closing fills, so a 7-day
            # window with no income minutes holds no pnl!=0 fill — skip it instead
            # of firing a REST call (weight 5) that returns an empty list. Same
            # skip 4b already applies to the orders loop.
            trade_mins = trade_minutes_by_symbol.get(symbol, set())
            chunk_start = start_ms
            while chunk_start < now_ms:
                chunk_end = min(chunk_start + chunk_7d, now_ms)
                chunk_min_start = chunk_start // 60000
                chunk_min_end = chunk_end // 60000
                if not any(chunk_min_start <= m <= chunk_min_end for m in trade_mins):
                    chunk_start = chunk_end
                    continue
                try:
                    user_trades = client.futures_account_trades(
                        symbol=symbol,
                        startTime=chunk_start,
                        endTime=chunk_end,
                        limit=1000,
                    )
                    for t in user_trades:
                        pnl = float(t.get("realizedPnl", 0))
                        if pnl == 0:
                            continue
                        ts = int(t["time"])
                        key = f"{symbol}_{ts // 60000}"
                        if key not in details:
                            details[key] = {"price": float(t["price"]), "qty": float(t["qty"]), "side": t["side"]}
                        else:
                            details[key]["qty"] += float(t["qty"])
                        count += 1
                except Exception as e:
                    logger.warning(f"[Futures] Failed to fetch userTrades for {symbol} chunk: {e}")
                chunk_start = chunk_end

            logger.info(f"[Futures] {symbol}: {count} closing fills from userTrades")

            # 4b. SL/TP orders (chunked by 7 days, skip chunks with no trades)
            symbol_orders = []
            trade_mins = trade_minutes_by_symbol.get(symbol, set())
            chunk_start = orders_start_ms
            while chunk_start < now_ms:
                chunk_end = min(chunk_start + chunk_7d, now_ms)
                # Skip chunks where no trades happened (no income in this 7-day window)
                chunk_min_start = chunk_start // 60000
                chunk_min_end = chunk_end // 60000
                has_trades = any(chunk_min_start <= m <= chunk_min_end for m in trade_mins)
                if not has_trades:
                    chunk_start = chunk_end
                    continue
                try:
                    # Paginate through orders using orderId
                    last_order_id = None
                    while True:
                        params = {
                            "symbol": symbol,
                            "startTime": chunk_start,
                            "endTime": chunk_end,
                            "limit": 500,
                        }
                        if last_order_id:
                            params["orderId"] = last_order_id + 1
                        orders = client.futures_get_all_orders(**params)
                        if not orders:
                            break
                        for o in orders:
                            otype = o.get("origType") or o.get("type", "")
                            if otype in ("STOP_MARKET", "TAKE_PROFIT_MARKET"):
                                stop_price = float(o.get("stopPrice", 0))
                                if stop_price > 0:
                                    symbol_orders.append({
                                        "type": otype,
                                        "stopPrice": stop_price,
                                        "side": o["side"],
                                        "time": int(o["time"]),
                                        "matched": False,
                                    })
                        if len(orders) < 500:
                            break
                        last_order_id = int(orders[-1]["orderId"])
                except Exception as e:
                    logger.warning(f"[Futures] Failed to fetch orders for {symbol} chunk: {e}")
                chunk_start = chunk_end

            if symbol_orders:
                symbol_orders.sort(key=lambda x: x["time"])
                logger.info(f"[Futures] {symbol}: {len(symbol_orders)} SL/TP orders found")

            return symbol, details, symbol_orders

        # Run symbols in parallel (max 3 to respect Binance rate limits)
        with ThreadPoolExecutor(max_workers=min(3, len(symbols))) as pool:
            futures = {pool.submit(_fetch_symbol_data, sym): sym for sym in symbols}
            for future in as_completed(futures):
                try:
                    sym, details, sym_orders = future.result()
                    trade_details.update(details)
                    if sym_orders:
                        sl_tp_orders[sym] = sym_orders
                except Exception as e:
                    logger.warning(f"[Futures] Symbol fetch failed: {e}")

        # 5. Build final trades from pnl_groups enriched with trade_details + SL/TP
        for key, g in pnl_groups.items():
            # Skip only truly zero PnL (rounding artifacts), keep all real trades including micro-scalps
            if abs(g["pnl"]) < 0.01:
                continue
            ts_dt = datetime.fromtimestamp(g["ts"] / 1000, tz=timezone.utc)
            commission = comm_map.get(key, 0)
            details = trade_details.get(key)

            needs_review = False
            if details:
                exit_price = details["price"]
                lots = round(details["qty"], 6)
                # Closing side: BUY closes a SHORT, SELL closes a LONG
                is_long = details["side"] == "SELL"
                direction = "buy" if is_long else "sell"
                # Calculate entry from exit + pnl
                if lots > 0:
                    if is_long:
                        entry_price = exit_price - (g["pnl"] / lots)
                    else:
                        entry_price = exit_price + (g["pnl"] / lots)
                    # 8 dp, not 2: sub-dollar coins (DOGE/XRP/SHIB...) lose all
                    # precision at 2 decimals. exit_price is unrounded — match it.
                    entry_price = round(entry_price, 8)
                else:
                    entry_price = 0
            else:
                # No trade details available — can't determine direction from PnL alone
                # (a losing long and winning short both have opposite PnL signs)
                # Default to "buy" and flag for user review
                exit_price = 0
                entry_price = 0
                lots = 0
                direction = "buy"
                needs_review = True
                logger.warning(f"[Futures] No trade details for {g['symbol']} at {ts_dt}, defaulting direction to 'buy'")

            # Match SL/TP orders to this trade
            stop_loss, take_profit = _match_sl_tp(
                g["symbol"], g["ts"], direction, sl_tp_orders.get(g["symbol"], [])
            )

            trade_data = {
                "symbol": g["symbol"],
                "direction": direction,
                "status": "closed",
                "entry_price": entry_price,
                "exit_price": exit_price,
                "lots": lots,
                "profit_loss": round(g["pnl"], 2),
                "commission": round(commission, 2),
                "swap": 0.0,
                "stop_loss": stop_loss,
                "take_profit": take_profit,
                "open_time": ts_dt,
                "close_time": ts_dt,
                "binance_trade_id": f"f_inc_{g['tran_id']}",
            }
            if needs_review:
                trade_data["notes"] = "[Auto-sync] Direction unknown - please verify"
            trades.append(trade_data)

    except Exception as e:
        logger.error(f"[Futures] Failed to fetch trades: {e}", exc_info=True)

    logger.info(f"[Futures] Fetched {len(trades)} trades")
    return trades


def _fetch_closed_trades(client, date_from: datetime) -> list:
    """Fetch futures trades only (spot disabled for now)."""
    return _fetch_futures_trades(client, date_from)


def _upload_trades(db, account_id: int, trades: list) -> int:
    """Upsert trades by binance_trade_id."""
    from .models import Trade, TradeDirection, TradeStatus
    from .db_utils import upsert, get_account_user_id, get_account_timezone
    from sqlalchemy import and_

    if not trades:
        return 0

    user_id = get_account_user_id(db, account_id)
    acct_tz = get_account_timezone(db, account_id)
    rows = []
    for t in trades:
        trade_id = t.get("binance_trade_id")
        if not trade_id:
            continue
        row = {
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
            "binance_trade_id": trade_id,
            "session": _calc_session(t.get("open_time"), acct_tz),
        }
        if t.get("notes"):
            row["notes"] = t["notes"]
        rows.append(row)

    if not rows:
        return 0

    trade_ids = [r["binance_trade_id"] for r in rows]
    existing = (
        db.query(Trade)
        .filter(and_(Trade.user_id == user_id, Trade.binance_trade_id.in_(trade_ids)))
        .count()
    )
    # stop_loss / take_profit intentionally excluded — preserve user's
    # manual edits in the journal. SL/TP are still written on first INSERT.
    upsert(db, Trade, rows, ["user_id", "binance_trade_id"],
           ["status", "exit_price", "close_time", "profit_loss", "commission"])
    db.commit()
    return len(rows) - existing


def _sync_one(db, account, last_synced: dict, days: int = None) -> int:
    t0 = time.monotonic()
    name = account.name

    try:
        from binance.client import Client
    except ImportError:
        logger.error(f"[Binance][{name}] python-binance not installed")
        raise RuntimeError("python-binance not installed. Run: pip install python-binance")

    logger.info(f"[Binance][{name}] Starting sync (account_id={account.id}, days={days})")

    # Binance creds auto-decrypted by EncryptedString on load.
    testnet = account.binance_testnet or False
    client = Client(account.binance_api_key, account.binance_api_secret, testnet=testnet)

    if days:
        date_from = datetime.now(timezone.utc) - timedelta(days=days)
    elif account.id in last_synced:
        date_from = last_synced[account.id] - timedelta(seconds=30)
    else:
        date_from = datetime.now(timezone.utc) - timedelta(days=DAYS_INITIAL)

    logger.info(f"[Binance][{name}] Fetching trades: from={date_from.isoformat()}")

    trades = _fetch_closed_trades(client, date_from)
    logger.info(f"[Binance][{name}] Fetched {len(trades)} trades")

    new_count = _upload_trades(db, account.id, trades)

    # Update balance
    try:
        futures_account = client.futures_account()
        from .models import Account as AccountModel
        acc_obj = db.query(AccountModel).filter_by(id=account.id).first()
        if acc_obj:
            acc_obj.current_balance = float(futures_account.get("totalWalletBalance", 0))
            acc_obj.current_equity = float(futures_account.get("totalMarginBalance", 0))
            db.commit()
            logger.info(f"[Binance][{name}] Balance updated: {futures_account.get('totalWalletBalance', 0)}")
    except Exception as e:
        logger.warning(f"[Binance][{name}] Failed to update balance: {e}")

    last_synced[account.id] = datetime.now(timezone.utc)
    elapsed = time.monotonic() - t0
    logger.info(f"[Binance][{name}] Sync complete: +{new_count} trades in {elapsed:.1f}s")
    return new_count


def sync_accounts_now(account_ids: list[int], days: int = None):
    """Sync specific Binance accounts immediately. Called from API endpoint."""
    import sentry_sdk
    from .observability import set_sentry_component
    set_sentry_component("binance_sync")

    from .database import SessionLocal
    from .models import Account

    logger.info(f"[Binance] Starting sync for {len(account_ids)} account(s): {account_ids}, days={days}")
    _update_status(state="syncing", accounts_total=len(account_ids), accounts_done=0, error=None, current_account=None)
    last_synced: dict = {}
    err: str | None = None

    for i, aid in enumerate(account_ids):
        db = SessionLocal()
        try:
            account = db.query(Account).filter(Account.id == aid).first()
            if not account:
                logger.warning(f"[Binance] Account id={aid} not found, skipping")
                continue
            _update_status(current_account=account.name, accounts_done=i)
            new = _sync_one(db, account, last_synced, days=days)
            _notify(account.user_id, "all")
        except Exception as e:
            logger.error(f"[Binance][{account.name if account else aid}] FAILED: {e}", exc_info=True)
            sentry_sdk.capture_exception(e)
            err = str(e)
        finally:
            db.close()

    logger.info(f"[Binance] Finished sync")
    _update_status(state="error" if err else "idle", current_account=None, accounts_done=len(account_ids), error=err)
