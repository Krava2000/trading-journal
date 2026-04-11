"""
MT5 Background Sync
Циклично синкает ВСЕ аккаунты с MT5 кредсами каждые 5 минут.
Переключается между аккаунтами поочерёдно.
"""

import asyncio
import logging
import threading
from datetime import datetime, timezone, timedelta

logger = logging.getLogger("mt5_sync")

CYCLE_INTERVAL = 30    # секунд между полными циклами
DAYS_INITIAL   = 365   # глубина истории при первом запуске

ORDER_STATE_CANCELED = 2
BUY_ORDER_TYPES = {0, 2, 4, 6}
ORDER_TYPE_NAMES = {
    0: "Buy Market", 1: "Sell Market",
    2: "Buy Limit",  3: "Sell Limit",
    4: "Buy Stop",   5: "Sell Stop",
    6: "Buy Stop Limit", 7: "Sell Stop Limit",
}

_stop_event        = threading.Event()
_force_sync_event  = threading.Event()   # немедленный запуск цикла
_sync_account_id: int | None = None      # if set, sync only this account
_main_loop: asyncio.AbstractEventLoop | None = None
_thread: threading.Thread | None = None
_status_lock       = threading.Lock()

sync_status: dict = {
    "state": "idle",          # idle | syncing | error
    "current_account": None,  # имя аккаунта который сейчас синкается
    "accounts_done": 0,
    "accounts_total": 0,
    "error": None,
    "account_errors": {},     # {account_id: "error message"}
}


def _update_status(**kwargs):
    """Thread-safe update of sync_status dict."""
    with _status_lock:
        sync_status.update(kwargs)


def get_status() -> dict:
    """Thread-safe read of sync_status dict."""
    with _status_lock:
        return dict(sync_status)


def set_loop(loop: asyncio.AbstractEventLoop):
    """Set the asyncio event loop for WebSocket notifications."""
    global _main_loop
    _main_loop = loop


# ── Helpers ────────────────────────────────────────────────────────────────────

def _group_deals(deals) -> tuple:
    """
    Returns (new_trades, close_updates).
    new_trades   — позиции у которых есть ENTRY_IN (вставляем/обновляем через upsert).
    close_updates — позиции только с ENTRY_OUT (обновляем существующий "open" трейд в БД).
    """
    import MetaTrader5 as mt5
    positions: dict = {}
    for deal in deals:
        if deal.type not in (mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL):
            continue
        pid = deal.position_id
        if pid not in positions:
            positions[pid] = {"open": None, "close": None}
        if deal.entry == mt5.DEAL_ENTRY_IN:
            positions[pid]["open"] = deal
        elif deal.entry == mt5.DEAL_ENTRY_OUT:
            positions[pid]["close"] = deal

    # Build order map for SL/TP (deals don't have sl/tp, orders do)
    order_map = {}  # order_ticket -> (sl, tp)
    for deal in deals:
        if hasattr(deal, 'order') and deal.order:
            # We'll populate this from history_orders later
            pass

    new_trades = []
    close_updates = []
    for pid, pos in positions.items():
        if pos["open"]:
            o, c = pos["open"], pos["close"]
            # Try to get SL/TP from the deal's order
            sl = None
            tp = None
            # Check if deal has sl/tp attributes (some brokers include them)
            if hasattr(o, 'sl') and o.sl:
                sl = o.sl
            if hasattr(o, 'tp') and o.tp:
                tp = o.tp
            # If close deal has sl/tp, prefer those (more recent)
            if c:
                if hasattr(c, 'sl') and c.sl:
                    sl = c.sl
                if hasattr(c, 'tp') and c.tp:
                    tp = c.tp

            new_trades.append({
                "symbol": o.symbol,
                "direction": "buy" if o.type == mt5.DEAL_TYPE_BUY else "sell",
                "status": "closed" if c else "open",
                "entry_price": o.price,
                "exit_price": c.price if c else None,
                "stop_loss": sl,
                "take_profit": tp,
                "lots": o.volume,
                "profit_loss": c.profit if c else None,
                "commission": (o.commission or 0) + (c.commission if c else 0),
                "swap": c.swap if c else 0,
                "open_time": datetime.fromtimestamp(o.time, tz=timezone.utc),
                "close_time": datetime.fromtimestamp(c.time, tz=timezone.utc) if c else None,
                "mt5_ticket": pid,
            })
        elif pos["close"]:
            # Только закрывающий дил — нужно обновить существующий "open" трейд
            c = pos["close"]
            close_updates.append({
                "mt5_ticket": pid,
                "exit_price": c.price,
                "close_time": datetime.fromtimestamp(c.time, tz=timezone.utc),
                "profit_loss": c.profit,
                "commission_extra": c.commission or 0,
                "swap": c.swap,
            })
    return new_trades, close_updates


def _upload_trades(db, account_id: int, trades: list) -> int:
    """Upsert трейдов. При конфликте по mt5_ticket обновляет данные закрытия."""
    from .models import Trade, TradeDirection, TradeStatus
    from .db_utils import upsert, count_existing
    if not trades:
        return 0
    rows = [
        {
            "account_id": account_id,
            "symbol": t["symbol"],
            "direction": TradeDirection(t["direction"]),
            "status": TradeStatus(t["status"]),
            "entry_price": t["entry_price"],
            "exit_price": t["exit_price"],
            "stop_loss": t.get("stop_loss"),
            "take_profit": t.get("take_profit"),
            "lots": t["lots"],
            "profit_loss": t["profit_loss"],
            "commission": t["commission"],
            "swap": t["swap"],
            "open_time": t["open_time"],
            "close_time": t["close_time"],
            "mt5_ticket": t["mt5_ticket"],
        }
        for t in trades if t["mt5_ticket"] is not None
    ]
    if not rows:
        return 0
    tickets = [r["mt5_ticket"] for r in rows]
    existing = count_existing(db, Trade, Trade.mt5_ticket, tickets)
    upsert(db, Trade, rows, "mt5_ticket", ["status", "exit_price", "close_time", "profit_loss", "commission", "swap", "stop_loss", "take_profit"])
    db.commit()
    return len(rows) - existing


def _apply_close_updates(db, updates: list) -> int:
    """Обновляет open-трейды которые теперь закрыты (только ENTRY_OUT в окне синка)."""
    from .models import Trade, TradeStatus
    from sqlalchemy import func as sa_func
    if not updates:
        return 0
    count = 0
    for u in updates:
        n = (
            db.query(Trade)
            .filter(Trade.mt5_ticket == u["mt5_ticket"], Trade.status == TradeStatus.open)
            .update({
                "status": TradeStatus.closed,
                "exit_price": u["exit_price"],
                "close_time": u["close_time"],
                "profit_loss": u["profit_loss"],
                "commission": sa_func.coalesce(Trade.commission, 0) + u["commission_extra"],
                "swap": u["swap"],
            })
        )
        count += n
    db.commit()
    return count


def _get_cancelled_orders(mt5, date_from: datetime) -> list:
    orders = mt5.history_orders_get(date_from, datetime.now(timezone.utc) + timedelta(hours=4))
    if not orders:
        return []
    result = []
    for o in orders:
        if o.state != ORDER_STATE_CANCELED:
            continue
        result.append({
            "symbol": o.symbol,
            "direction": "buy" if o.type in BUY_ORDER_TYPES else "sell",
            "status": "cancelled",
            "entry_price": o.price_open,
            "exit_price": None,
            "stop_loss": o.sl if o.sl else None,
            "take_profit": o.tp if o.tp else None,
            "lots": o.volume_initial,
            "profit_loss": None,
            "commission": 0,
            "swap": 0,
            "open_time": datetime.fromtimestamp(o.time_setup, tz=timezone.utc),
            "close_time": None,
            "setup": ORDER_TYPE_NAMES.get(o.type, f"Type {o.type}"),
            "mt5_ticket": o.ticket,
        })
    return result


def _upload_cancelled(db, account_id: int, orders: list) -> int:
    from .models import Trade, TradeDirection, TradeStatus
    from .db_utils import insert_ignore
    if not orders:
        return 0
    rows = [
        {
            "account_id": account_id,
            "symbol": o["symbol"],
            "direction": TradeDirection(o["direction"]),
            "status": TradeStatus.cancelled,
            "entry_price": o["entry_price"],
            "exit_price": None,
            "stop_loss": o["stop_loss"],
            "take_profit": o["take_profit"],
            "lots": o["lots"],
            "profit_loss": None,
            "commission": 0,
            "swap": 0,
            "open_time": o["open_time"],
            "close_time": None,
            "setup": o["setup"],
            "mt5_ticket": o["mt5_ticket"],
        }
        for o in orders if o["mt5_ticket"] is not None
    ]
    if not rows:
        return 0
    count = insert_ignore(db, Trade, rows, "mt5_ticket")
    db.commit()
    return count


def _notify(user_id: int, resource: str = "all"):
    if _main_loop is None:
        return
    from .ws_manager import manager
    asyncio.run_coroutine_threadsafe(
        manager.notify_user(user_id, {"type": "update", "resource": resource}),
        _main_loop,
    )


# ── Sync one account ───────────────────────────────────────────────────────────


def _kill_mt5():
    """Kill MT5 terminal process."""
    import subprocess
    try:
        subprocess.run(["taskkill", "/F", "/IM", "terminal64.exe", "/T"],
                       capture_output=True, timeout=5)
    except Exception:
        pass


def _find_mt5_exe() -> str | None:
    """Find terminal64.exe path on the system."""
    import glob
    patterns = [
        r"C:\Program Files\MetaTrader 5\terminal64.exe",
        r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe",
        r"C:\Users\*\AppData\Roaming\MetaQuotes\Terminal\*\terminal64.exe",
        r"C:\MetaTrader 5\terminal64.exe",
        r"C:\Program Files\*MetaTrader*\terminal64.exe",
        r"C:\Program Files (x86)\*MetaTrader*\terminal64.exe",
    ]
    for pattern in patterns:
        matches = glob.glob(pattern)
        if matches:
            return matches[0]
    return None


def _discover_server(server: str, name: str) -> bool:
    """Auto-discover unknown MT5 broker server by launching terminal,
    opening 'Open an Account' dialog via File menu, searching for broker,
    and letting MetaQuotes download the server config (.srv file)."""
    import subprocess
    import time
    import ctypes

    try:
        import pyautogui
        pyautogui.FAILSAFE = False
    except ImportError:
        logger.warning(f"[{name}] pyautogui not installed — cannot auto-discover servers. "
                       "Install with: pip install pyautogui")
        return False

    exe = _find_mt5_exe()
    if not exe:
        logger.warning(f"[{name}] Cannot find terminal64.exe for server discovery")
        return False

    # Extract company name from server string (e.g. "Exness-MT5Trial16" → "Exness")
    company = server.split("-")[0] if "-" in server else server
    logger.info(f"[{name}] Discovering server '{server}' (searching for '{company}')...")

    _kill_mt5()
    time.sleep(2)

    user32 = ctypes.windll.user32

    try:
        # Launch MT5 normally
        subprocess.Popen([exe])
        logger.info(f"[{name}] Waiting for MT5 to start...")
        time.sleep(12)

        # Check if "Open an Account" dialog appeared automatically
        dialog = user32.FindWindowW(None, "Open an Account")

        if not dialog:
            # Dialog didn't appear — open it via File menu
            logger.info(f"[{name}] Opening 'Open an Account' dialog via File menu...")

            # Find MT5 main window (title contains "MetaTrader" or class "MetaQuotes")
            # Bring it to foreground by finding any visible window
            # Use EnumWindows to find MT5 window
            mt5_hwnd = _find_mt5_window(user32)
            if mt5_hwnd:
                user32.SetForegroundWindow(mt5_hwnd)
                time.sleep(0.5)

            # Alt+F to open File menu
            pyautogui.hotkey("alt", "f")
            time.sleep(1)

            # Navigate to "Open an Account" — try pressing 'a' key
            # (menu accelerator for "Open an Account")
            pyautogui.press("a")
            time.sleep(0.5)

            # If that didn't work, try pressing Enter (in case 'a' selected the item)
            # Wait for dialog
            time.sleep(3)
            dialog = user32.FindWindowW(None, "Open an Account")

            if not dialog:
                # Try alternative: navigate with arrow keys
                logger.info(f"[{name}] Retrying with arrow key navigation...")
                pyautogui.press("escape")  # close menu if still open
                time.sleep(0.5)
                pyautogui.hotkey("alt", "f")
                time.sleep(1)
                # Press down arrow several times to find "Open an Account"
                for i in range(8):
                    pyautogui.press("down")
                    time.sleep(0.15)
                    pyautogui.press("enter")
                    time.sleep(1)
                    dialog = user32.FindWindowW(None, "Open an Account")
                    if dialog:
                        break
                    # If wrong item opened something else, escape and retry
                    pyautogui.press("escape")
                    time.sleep(0.3)
                    pyautogui.hotkey("alt", "f")
                    time.sleep(0.5)

        if not dialog:
            dialog = user32.FindWindowW(None, "Open an Account")

        if not dialog:
            logger.error(f"[{name}] Could not open 'Open an Account' dialog")
            _kill_mt5()
            time.sleep(2)
            return False

        logger.info(f"[{name}] 'Open an Account' dialog found, searching for '{company}'...")

        # Bring dialog to foreground
        user32.SetForegroundWindow(dialog)
        time.sleep(0.5)

        # Navigate to search field: Shift+Tab from list → button → search field
        pyautogui.hotkey("shift", "tab")
        time.sleep(0.2)
        pyautogui.hotkey("shift", "tab")
        time.sleep(0.2)

        # Clear field and type company name
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.1)
        pyautogui.typewrite(company, interval=0.03)
        time.sleep(0.5)

        # Tab to "Find your company" button and press it
        pyautogui.press("tab")
        time.sleep(0.3)
        pyautogui.press("enter")

        # Wait for MetaQuotes directory search + server config download
        logger.info(f"[{name}] Searching MetaQuotes directory for '{company}'...")
        time.sleep(20)

        # Close dialog
        pyautogui.press("escape")
        time.sleep(2)

        _kill_mt5()
        time.sleep(3)

        logger.info(f"[{name}] Server discovery completed for '{server}'")
        return True

    except Exception as e:
        logger.error(f"[{name}] Server discovery failed: {e}")
        _kill_mt5()
        time.sleep(2)
        return False


def _find_mt5_window(user32) -> int:
    """Find the MT5 main window handle."""
    import ctypes
    from ctypes import wintypes

    result = [0]

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd, lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if "MetaTrader" in title or "terminal" in title.lower():
                if user32.IsWindowVisible(hwnd):
                    result[0] = hwnd
                    return False  # stop enumeration
        return True

    user32.EnumWindows(enum_cb, 0)
    return result[0]


def _ensure_mt5_ready(mt5, login: int, password: str, server: str, name: str) -> bool:
    """Ensure MT5 terminal is running, connected, and logged into the right account.
    Uses native timeout parameters. Kills and restarts terminal if stuck.
    If server is unknown, attempts auto-discovery via MetaQuotes directory."""
    import time

    INIT_TIMEOUT = 3000    # ms
    LOGIN_TIMEOUT = 3000   # ms

    # Attempt 1: connect to running terminal
    logger.info(f"[{name}] Connecting to MT5 terminal...")
    ok = mt5.initialize(timeout=INIT_TIMEOUT)

    if ok:
        # Check if terminal is actually connected (not stuck on dialog)
        ti = mt5.terminal_info()
        if ti and ti.connected:
            # Terminal is live — just login to switch account
            logger.info(f"[{name}] Terminal connected, logging in...")
            if mt5.login(login, password=password, server=server, timeout=LOGIN_TIMEOUT):
                logger.info(f"[{name}] Login OK")
                return True
            logger.warning(f"[{name}] Login failed: {mt5.last_error()}")
        else:
            logger.warning(f"[{name}] Terminal not connected (dialog?), will restart")

    # Attempt 2: kill terminal and restart with credentials
    logger.info(f"[{name}] Killing MT5 terminal for clean restart...")
    try:
        mt5.shutdown()
    except Exception:
        pass
    _kill_mt5()
    time.sleep(2)

    logger.info(f"[{name}] Starting MT5 with credentials (login={login}, server={server})...")
    ok = mt5.initialize(login=login, password=password, server=server, timeout=5000)
    if not ok:
        err = mt5.last_error()
        logger.warning(f"[{name}] MT5 initialize failed: {err}")

        # Attempt 3: server might be unknown — try auto-discovery
        if server:
            logger.info(f"[{name}] Attempting server auto-discovery...")
            try:
                mt5.shutdown()
            except Exception:
                pass
            if _discover_server(server, name):
                # Retry after discovery
                logger.info(f"[{name}] Retrying connection after server discovery...")
                ok = mt5.initialize(login=login, password=password, server=server, timeout=8000)
                if not ok:
                    logger.error(f"[{name}] MT5 still failed after discovery: {mt5.last_error()}")
                    return False
            else:
                return False
        else:
            logger.error(f"[{name}] No server specified, cannot discover")
            return False

    # Verify connection
    ti = mt5.terminal_info()
    if not ti or not ti.connected:
        logger.warning(f"[{name}] Terminal started but not connected, waiting...")
        time.sleep(3)
        ti = mt5.terminal_info()

    if not ti or not ti.connected:
        logger.error(f"[{name}] Terminal still not connected after restart")
        return False

    logger.info(f"[{name}] Terminal ready after restart")
    return True


def _sync_one(mt5, db, account, last_synced: dict) -> int:
    """Логинится в MT5 под аккаунтом и синкает его. Возвращает кол-во новых записей."""
    import time
    from .models import Account as AccountModel
    from .encryption import decrypt

    t0 = time.monotonic()
    name = account.name
    login = account.mt5_login

    logger.info(f"[{name}] Starting sync for MT5 #{login}")

    password = decrypt(account.mt5_password)
    server = account.mt5_server or ""

    if not _ensure_mt5_ready(mt5, login, password, server, name):
        raise RuntimeError(f"Could not connect to MT5 terminal for {name}")

    info = mt5.account_info()
    if not info:
        err = mt5.last_error()
        logger.error(f"[{name}] account_info() FAILED: {err}")
        raise RuntimeError(f"No account info: {err}")
    logger.info(f"[{name}] Account: balance={info.balance}, equity={info.equity}, server={info.server}")

    is_first = account.id not in last_synced
    date_from = (
        datetime.now(timezone.utc) - timedelta(days=DAYS_INITIAL)
        if is_first
        else last_synced[account.id] - timedelta(seconds=30)
    )
    now = datetime.now(timezone.utc)
    date_to = now + timedelta(hours=4)

    logger.info(f"[{name}] Fetching deals: from={date_from.isoformat()} to={date_to.isoformat()} first_sync={is_first}")

    deals = mt5.history_deals_get(date_from, date_to)
    deal_list = list(deals) if deals else []
    logger.info(f"[{name}] Deals fetched: {len(deal_list)}")

    trades, close_updates = _group_deals(deal_list)

    # Enrich trades with SL/TP from history orders
    orders = mt5.history_orders_get(date_from, date_to)
    if orders:
        order_map = {}
        for o in orders:
            pid = o.position_id
            if pid and (o.sl or o.tp):
                order_map[pid] = (o.sl if o.sl else order_map.get(pid, (None, None))[0],
                                  o.tp if o.tp else order_map.get(pid, (None, None))[1])
        enriched = 0
        for t in trades:
            ticket = t["mt5_ticket"]
            if ticket in order_map:
                sl, tp = order_map[ticket]
                if sl and not t.get("stop_loss"):
                    t["stop_loss"] = sl
                if tp and not t.get("take_profit"):
                    t["take_profit"] = tp
                enriched += 1
        if enriched:
            logger.debug(f"[{name}] Enriched {enriched} trades with SL/TP from orders")

    logger.info(f"[{name}] Grouped: new_trades={len(trades)}, close_updates={len(close_updates)}")

    new_trades = _upload_trades(db, account.id, trades)
    new_trades += _apply_close_updates(db, close_updates)

    cancelled = _get_cancelled_orders(mt5, date_from)
    new_cancelled = _upload_cancelled(db, account.id, cancelled)

    # Обновляем баланс + initial_balance при первом синке
    acc_obj = db.query(AccountModel).filter_by(id=account.id).first()
    if acc_obj:
        acc_obj.current_balance = info.balance
        acc_obj.current_equity = info.equity
        if not acc_obj.initial_balance or acc_obj.initial_balance == 0:
            acc_obj.initial_balance = info.balance
            logger.info(f"[{name}] Set initial_balance = {info.balance}")
        db.commit()

    last_synced[account.id] = now
    elapsed = time.monotonic() - t0
    total = new_trades + new_cancelled
    logger.info(f"[{name}] Sync complete: +{new_trades} trades, +{new_cancelled} cancelled in {elapsed:.1f}s")
    return total


# ── Main sync loop ─────────────────────────────────────────────────────────────

def _sync_loop():
    try:
        import MetaTrader5 as mt5
    except ImportError:
        _update_status(state="error", current_account=None, accounts_done=0, accounts_total=0, error="MetaTrader5 не установлен")
        return

    from .database import SessionLocal
    from .models import Account

    last_synced: dict = {}   # account.id -> datetime последнего синка
    initialized = False

    while not _stop_event.is_set():
        # Initialize MT5 once, then keep connection open
        if not initialized:
            # Try bare initialize first
            if mt5.initialize():
                initialized = True
                logger.info("MT5 initialized successfully")
            else:
                # Bare init failed — try with each known account's login
                logger.warning(f"MT5 bare initialize failed: {mt5.last_error()}, trying with account logins...")
                from .encryption import decrypt
                db2 = SessionLocal()
                try:
                    all_accs = db2.query(Account).filter(
                        Account.mt5_login.isnot(None),
                        Account.mt5_password.isnot(None),
                        Account.is_active == True,
                    ).all()
                finally:
                    db2.close()

                for acc in all_accs:
                    try:
                        pwd = decrypt(acc.mt5_password)
                        if mt5.initialize(login=acc.mt5_login, password=pwd, server=acc.mt5_server or ""):
                            initialized = True
                            logger.info(f"MT5 initialized with account #{acc.mt5_login}")
                            break
                    except Exception:
                        pass

                if not initialized:
                    _update_status(state="error", error="MT5 unavailable", current_account=None)
                    logger.warning("MT5 initialize failed with all accounts, retry in 30s")
                    _force_sync_event.wait(timeout=30)
                    _force_sync_event.clear()
                    continue

        global _sync_account_id
        target_id = _sync_account_id
        _sync_account_id = None

        db = SessionLocal()
        try:
            q = db.query(Account).filter(
                Account.mt5_login.isnot(None),
                Account.mt5_password.isnot(None),
                Account.is_active == True,
            )
            if target_id:
                q = q.filter(Account.id == target_id)
            accounts = q.order_by(Account.id.asc()).all()
        finally:
            db.close()

        total = len(accounts)
        _update_status(state="syncing" if total else "idle", current_account=None, accounts_done=0, accounts_total=total, error=None, account_errors={})

        for i, account in enumerate(accounts):
            if _stop_event.is_set():
                break

            _update_status(current_account=account.name)
            logger.info(f"Sync [{i+1}/{total}]: {account.name} (MT5 #{account.mt5_login}, user_id={account.user_id})")

            db = SessionLocal()
            try:
                new = _sync_one(mt5, db, account, last_synced)
                _notify(account.user_id, "all")
            except Exception as e:
                logger.error(f"[{account.name}] Sync FAILED: {e}", exc_info=True)
                with _status_lock:
                    sync_status["account_errors"][account.id] = str(e)
                _update_status(error=f"{account.name}: {e}")
                _notify(account.user_id, "accounts")
            finally:
                db.close()

            _update_status(accounts_done=i + 1)

        _update_status(state="idle", current_account=None)

        # Ждём 5 минут или принудительного запуска
        _force_sync_event.wait(timeout=CYCLE_INTERVAL)
        _force_sync_event.clear()

    mt5.shutdown()
    _update_status(state="idle", current_account=None, accounts_done=0, accounts_total=0, error=None)
    logger.info("MT5 синк остановлен")


# ── Public API ─────────────────────────────────────────────────────────────────

def start(loop: asyncio.AbstractEventLoop):
    global _main_loop, _thread, _stop_event
    _main_loop = loop
    _stop_event.clear()
    _thread = threading.Thread(target=_sync_loop, daemon=True, name="mt5-sync")
    _thread.start()
    logger.info("MT5 синк запущен")


def sync_accounts_now(account_ids: list[int], user_id: int = 0):
    """Sync specific accounts immediately. _ensure_mt5_ready handles terminal lifecycle."""
    try:
        import MetaTrader5 as mt5
    except ImportError:
        logger.warning("MetaTrader5 not installed, skipping sync")
        return

    from .database import SessionLocal
    from .models import Account

    last_synced: dict = {}

    logger.info(f"[sync] Starting sync for {len(account_ids)} account(s): {account_ids}")
    _update_status(state="syncing", current_account="starting...", accounts_done=0, accounts_total=len(account_ids), account_errors={})

    for i, aid in enumerate(account_ids):
        db = SessionLocal()
        try:
            account = db.query(Account).filter(Account.id == aid).first()
            if not account:
                logger.warning(f"[sync] Account id={aid} not found, skipping")
                continue
            _update_status(state="syncing", current_account=account.name, accounts_done=i, accounts_total=len(account_ids))
            _sync_one(mt5, db, account, last_synced)
            _notify(user_id or account.user_id, "all")
        except Exception as e:
            logger.error(f"[sync] [{account.name if account else aid}] FAILED: {e}", exc_info=True)
            with _status_lock:
                sync_status["account_errors"][aid] = str(e)
            _notify(user_id or (account.user_id if account else 0), "accounts")
        finally:
            db.close()

    try:
        mt5.shutdown()
    except Exception:
        pass

    logger.info(f"[sync] Finished")
    _update_status(state="idle", current_account=None)


def force_sync():
    """Немедленно запускает следующий цикл синка всех аккаунтов."""
    global _sync_account_id
    _sync_account_id = None
    _force_sync_event.set()


def force_sync_account(account_id: int):
    """Немедленно запускает синк одного конкретного аккаунта."""
    global _sync_account_id
    _sync_account_id = account_id
    _force_sync_event.set()


def stop():
    global _thread
    _stop_event.set()
    _force_sync_event.set()   # разблокируем ожидание
    if _thread and _thread.is_alive():
        _thread.join(timeout=15)
    _thread = None
