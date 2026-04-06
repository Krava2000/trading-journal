"""
Bybit Background Sync
Циклично синкает аккаунты с Bybit API ключами каждые 5 минут.
Работает на любой ОС без MT5 терминала.
"""

import asyncio
import logging
import threading
from datetime import datetime, timezone, timedelta

logger = logging.getLogger("bybit_sync")

CYCLE_INTERVAL = 300   # секунд между полными циклами (5 минут)
DAYS_INITIAL   = 365   # глубина истории при первом запуске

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


def _fetch_closed_trades(session, account, date_from: datetime) -> list:
    """Получает закрытые позиции через Bybit API."""
    start_ms = int(date_from.timestamp() * 1000)
    trades = []
    cursor = None

    while True:
        params = {
            "category": "linear",
            "limit": 200,
            "startTime": start_ms,
        }
        if cursor:
            params["cursor"] = cursor

        resp = session.get_closed_pnl(**params)
        if resp["retCode"] != 0:
            raise RuntimeError(f"Bybit API error: {resp['retMsg']}")

        items = resp["result"].get("list", [])
        for item in items:
            direction = "buy" if item["side"] == "Buy" else "sell"
            open_time = datetime.fromtimestamp(int(item["createdTime"]) / 1000, tz=timezone.utc)
            close_time = datetime.fromtimestamp(int(item["updatedTime"]) / 1000, tz=timezone.utc)
            entry_price = float(item.get("avgEntryPrice") or item.get("entryPrice") or 0)
            exit_price = float(item.get("avgExitPrice") or item.get("exitPrice") or 0)
            qty = float(item.get("qty") or item.get("size") or 0)
            pnl = float(item.get("closedPnl") or 0)

            trades.append({
                "symbol": item["symbol"],
                "direction": direction,
                "status": "closed",
                "entry_price": entry_price,
                "exit_price": exit_price,
                "lots": qty,
                "profit_loss": pnl,
                "commission": 0.0,
                "swap": 0.0,
                "open_time": open_time,
                "close_time": close_time,
                "bybit_order_id": item.get("orderId") or str(item.get("positionIdx", "")),
            })

        cursor = resp["result"].get("nextPageCursor")
        if not cursor or not items:
            break

    return trades


def _upload_bybit_trades(db, account_id: int, trades: list) -> int:
    """Upsert трейдов по bybit_order_id."""
    from .models import Trade, TradeDirection, TradeStatus
    from .db_utils import upsert, count_existing

    if not trades:
        return 0

    rows = []
    for t in trades:
        order_id = t.get("bybit_order_id")
        if not order_id:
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
            "bybit_order_id": order_id,
        })

    if not rows:
        return 0

    order_ids = [r["bybit_order_id"] for r in rows]
    existing = count_existing(db, Trade, Trade.bybit_order_id, order_ids)
    upsert(db, Trade, rows, "bybit_order_id", ["status", "exit_price", "close_time", "profit_loss"])
    db.commit()
    return len(rows) - existing


def _sync_one(db, account, last_synced: dict) -> int:
    import time
    t0 = time.monotonic()
    name = account.name

    try:
        from pybit.unified_trading import HTTP
    except ImportError:
        logger.error(f"[Bybit][{name}] pybit not installed")
        raise RuntimeError("pybit не установлен. Выполни: pip install pybit")

    from .encryption import decrypt
    logger.info(f"[Bybit][{name}] Starting sync (account_id={account.id})")

    session = HTTP(
        testnet=account.bybit_testnet or False,
        api_key=decrypt(account.bybit_api_key),
        api_secret=decrypt(account.bybit_api_secret),
    )

    is_first = account.id not in last_synced
    date_from = (
        datetime.now(timezone.utc) - timedelta(days=DAYS_INITIAL)
        if is_first
        else last_synced[account.id] - timedelta(seconds=30)
    )
    now = datetime.now(timezone.utc)

    logger.info(f"[Bybit][{name}] Fetching trades: from={date_from.isoformat()} first_sync={is_first}")

    trades = _fetch_closed_trades(session, account, date_from)
    logger.info(f"[Bybit][{name}] Fetched {len(trades)} trades")

    new_count = _upload_bybit_trades(db, account.id, trades)

    # Обновляем баланс
    try:
        wallet = session.get_wallet_balance(accountType="UNIFIED")
        if wallet["retCode"] == 0:
            coins = wallet["result"]["list"][0].get("coin", [])
            usdt = next((c for c in coins if c["coin"] == "USDT"), None)
            if usdt:
                from .models import Account as AccountModel
                acc_obj = db.query(AccountModel).filter_by(id=account.id).first()
                if acc_obj:
                    acc_obj.current_balance = float(usdt.get("walletBalance", 0))
                    acc_obj.current_equity = float(usdt.get("equity", 0))
                    db.commit()
                    logger.info(f"[Bybit][{name}] Balance updated: {usdt.get('walletBalance', 0)}")
    except Exception as e:
        logger.warning(f"[Bybit][{name}] Failed to update balance: {e}")

    last_synced[account.id] = now
    elapsed = time.monotonic() - t0
    logger.info(f"[Bybit][{name}] Sync complete: +{new_count} trades in {elapsed:.1f}s")
    return new_count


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
