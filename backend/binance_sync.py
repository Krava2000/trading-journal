"""
Binance Sync
Syncs accounts with Binance API credentials.
Supports USDM futures (linear perpetuals) — same as Bybit sync scope.
"""

import asyncio
import logging
import time
import threading
from datetime import datetime, timezone, timedelta

logger = logging.getLogger("binance_sync")

DAYS_INITIAL = 180  # 6 months — covers most recent trading history


def _notify(user_id: int, resource: str = "all"):
    from .ws_manager import manager
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    asyncio.run_coroutine_threadsafe(
        manager.notify_user(user_id, {"type": "update", "resource": resource}),
        loop,
    )


def _fetch_futures_trades(client, date_from: datetime) -> list:
    """Fetch closed USDM futures trades from Binance using orders + income."""
    start_ms = int(date_from.timestamp() * 1000)
    trades = []

    try:
        # 1. Get income history (PnL entries) to know which symbols had activity
        income = client.futures_income_history(
            incomeType="REALIZED_PNL",
            startTime=start_ms,
            limit=1000,
        )
        symbols = set()
        for item in income:
            if item.get("symbol"):
                symbols.add(item["symbol"])
        logger.info(f"[Futures] Found {len(income)} income entries across {len(symbols)} symbols: {symbols}")

        if not symbols:
            return trades

        # 2. Get commissions
        comm_map: dict[str, float] = {}
        try:
            commissions = client.futures_income_history(
                incomeType="COMMISSION",
                startTime=start_ms,
                limit=1000,
            )
            for c in commissions:
                sym = c.get("symbol", "")
                ts = int(c["time"])
                key = f"{sym}_{ts // 60000}"
                comm_map[key] = comm_map.get(key, 0) + abs(float(c.get("income", 0)))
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

        # 4. Fetch userTrades (chunked by 7 days — API limit) to get prices & qty
        #    Build a map: symbol+minute -> {price, qty, side} for closing fills
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        chunk_7d = 7 * 24 * 60 * 60 * 1000 - 1000
        trade_details: dict[str, dict] = {}  # minute_key -> {price, qty, side}

        for symbol in symbols:
            try:
                chunk_start = start_ms
                count = 0
                while chunk_start < now_ms:
                    chunk_end = min(chunk_start + chunk_7d, now_ms)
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
                        if key not in trade_details:
                            trade_details[key] = {"price": float(t["price"]), "qty": float(t["qty"]), "side": t["side"]}
                        else:
                            trade_details[key]["qty"] += float(t["qty"])
                        count += 1
                    chunk_start = chunk_end
                logger.info(f"[Futures] {symbol}: {count} closing fills from userTrades")
            except Exception as e:
                logger.warning(f"[Futures] Failed to fetch userTrades for {symbol}: {e}")

        # 5. Build final trades from pnl_groups enriched with trade_details
        for key, g in pnl_groups.items():
            if abs(g["pnl"]) < 1.0:
                continue
            ts_dt = datetime.fromtimestamp(g["ts"] / 1000, tz=timezone.utc)
            commission = comm_map.get(key, 0)
            details = trade_details.get(key)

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
                    entry_price = round(entry_price, 2)
                else:
                    entry_price = 0
            else:
                exit_price = 0
                entry_price = 0
                lots = 0
                direction = "buy" if g["pnl"] > 0 else "sell"

            trades.append({
                "symbol": g["symbol"],
                "direction": direction,
                "status": "closed",
                "entry_price": entry_price,
                "exit_price": exit_price,
                "lots": lots,
                "profit_loss": round(g["pnl"], 2),
                "commission": round(commission, 2),
                "swap": 0.0,
                "open_time": ts_dt,
                "close_time": ts_dt,
                "binance_trade_id": f"f_inc_{g['tran_id']}",
            })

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
    from .db_utils import upsert, count_existing

    if not trades:
        return 0

    rows = []
    for t in trades:
        trade_id = t.get("binance_trade_id")
        if not trade_id:
            continue
        rows.append({
            "account_id": account_id,
            "symbol": t["symbol"],
            "direction": TradeDirection(t["direction"]),
            "status": TradeStatus(t["status"]),
            "entry_price": t["entry_price"],
            "exit_price": t["exit_price"],
            "lots": t["lots"],
            "profit_loss": t["profit_loss"],
            "commission": t["commission"],
            "swap": t["swap"],
            "open_time": t["open_time"],
            "close_time": t["close_time"],
            "binance_trade_id": trade_id,
        })

    if not rows:
        return 0

    trade_ids = [r["binance_trade_id"] for r in rows]
    existing = count_existing(db, Trade, Trade.binance_trade_id, trade_ids)
    upsert(db, Trade, rows, "binance_trade_id", ["status", "exit_price", "close_time", "profit_loss", "commission"])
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

    from .encryption import decrypt

    logger.info(f"[Binance][{name}] Starting sync (account_id={account.id}, days={days})")

    api_key = decrypt(account.binance_api_key)
    api_secret = decrypt(account.binance_api_secret)
    testnet = account.binance_testnet or False

    client = Client(api_key, api_secret, testnet=testnet)

    if days:
        date_from = datetime.now(timezone.utc) - timedelta(days=days)
    elif account.id in last_synced:
        date_from = last_synced[account.id] - timedelta(seconds=30)
    else:
        date_from = datetime.now(timezone.utc) - timedelta(days=DAYS_INITIAL)

    logger.info(f"[Binance][{name}] Fetching trades: from={date_from.isoformat()} first_sync={is_first}")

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
    from .database import SessionLocal
    from .models import Account

    logger.info(f"[Binance] Starting sync for {len(account_ids)} account(s): {account_ids}, days={days}")
    last_synced: dict = {}

    for aid in account_ids:
        db = SessionLocal()
        try:
            account = db.query(Account).filter(Account.id == aid).first()
            if not account:
                logger.warning(f"[Binance] Account id={aid} not found, skipping")
                continue
            new = _sync_one(db, account, last_synced, days=days)
            _notify(account.user_id, "all")
        except Exception as e:
            logger.error(f"[Binance][{account.name if account else aid}] FAILED: {e}", exc_info=True)
        finally:
            db.close()

    logger.info(f"[Binance] Finished sync")
