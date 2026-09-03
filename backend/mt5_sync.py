"""
MT5 sync — on-demand only.
Syncs the requested accounts when a user triggers it (sync_accounts_now);
the process-wide MT5 terminal is serialized on _terminal_lock. No background loop.
"""

import asyncio
import logging
import threading
from datetime import datetime, timezone, timedelta

from .sync_common import calc_session as _calc_session
from .config import settings

logger = logging.getLogger("mt5_sync")

DAYS_INITIAL   = 365   # глубина истории при первом запуске

ORDER_STATE_CANCELED = 2
BUY_ORDER_TYPES = {0, 2, 4, 6}
ORDER_TYPE_NAMES = {
    0: "Buy Market", 1: "Sell Market",
    2: "Buy Limit",  3: "Sell Limit",
    4: "Buy Stop",   5: "Sell Stop",
    6: "Buy Stop Limit", 7: "Sell Stop Limit",
}

_main_loop: asyncio.AbstractEventLoop | None = None
_status_lock       = threading.Lock()
# The MetaTrader5 module drives ONE process-wide terminal whose active login is
# switched per account. All sync work (background loop + on-demand triggers)
# must hold this lock so two runs can't drive the terminal at once — otherwise
# one run's login switch / shutdown corrupts another run's deal fetch.
_terminal_lock     = threading.Lock()

sync_status: dict = {
    "state": "idle",          # idle | syncing | error
    "current_account": None,  # имя аккаунта который сейчас синкается
    "accounts_done": 0,
    "accounts_total": 0,
    "error": None,
    "account_errors": {},     # {account_id: {code, message, params?}}
    "user_id": None,          # owner of the current/last run — /accounts/sync-status scopes details by it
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
    # Sort by time so open_time/close_time and the SL/TP "latest wins" below are
    # deterministic regardless of the order history_deals_get returns them in.
    sorted_deals = sorted(
        (d for d in deals if d.type in (mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL)),
        key=lambda d: d.time,
    )
    positions: dict = {}
    for deal in sorted_deals:
        pos = positions.setdefault(deal.position_id, {"opens": [], "closes": []})
        if deal.entry == mt5.DEAL_ENTRY_IN:
            pos["opens"].append(deal)
        elif deal.entry == mt5.DEAL_ENTRY_OUT:
            pos["closes"].append(deal)

    def _vwap(fills):
        vol = sum(f.volume for f in fills)
        price = (sum(f.price * f.volume for f in fills) / vol) if vol else fills[-1].price
        # The division leaves binary floating-point noise (e.g. 30297.69 stored
        # as 30297.689999999995). Round it off before persisting; 8 dp keeps full
        # precision for FX/indices/metals/crypto while stripping the artifact.
        return round(price, 8)

    new_trades = []
    close_updates = []
    for pid, pos in positions.items():
        opens, closes = pos["opens"], pos["closes"]
        if opens:
            o0 = opens[0]
            total_open_vol = sum(o.volume for o in opens)
            total_close_vol = sum(c.volume for c in closes)
            # Fully closed only once the closes cover the opened volume. A
            # partial close (still net long/short) stays "open" until the rest
            # of the position is closed on a later sync — the 365-day re-pull
            # then regroups all fills and reports the full close.
            fully_closed = bool(closes) and total_close_vol >= total_open_vol - 1e-9

            # SL/TP: take the last (most recent) fill that carries one; some
            # brokers attach sl/tp to deals, most don't (filled from orders).
            sl = tp = None
            for d in (*opens, *closes):
                if getattr(d, "sl", None):
                    sl = d.sl
                if getattr(d, "tp", None):
                    tp = d.tp

            if fully_closed:
                exit_price = _vwap(closes)
                profit_loss = sum(c.profit for c in closes)
                close_time = datetime.fromtimestamp(max(c.time for c in closes), tz=timezone.utc)
                commission = sum(o.commission or 0 for o in opens) + sum(c.commission or 0 for c in closes)
                swap = sum(o.swap or 0 for o in opens) + sum(c.swap or 0 for c in closes)
            else:
                exit_price = None
                profit_loss = None
                close_time = None
                commission = sum(o.commission or 0 for o in opens)
                swap = sum(o.swap or 0 for o in opens)

            new_trades.append({
                "symbol": o0.symbol,
                "direction": "buy" if o0.type == mt5.DEAL_TYPE_BUY else "sell",
                "status": "closed" if fully_closed else "open",
                "entry_price": _vwap(opens),
                "exit_price": exit_price,
                "stop_loss": sl,
                "take_profit": tp,
                "lots": total_open_vol,
                "profit_loss": profit_loss,
                "commission": commission,
                "swap": swap,
                "open_time": datetime.fromtimestamp(min(o.time for o in opens), tz=timezone.utc),
                "close_time": close_time,
                "mt5_ticket": pid,
            })
        elif closes:
            # Только закрывающие дилы — нужно обновить существующий "open" трейд.
            # Суммируем все закрытия позиции в одно обновление.
            close_updates.append({
                "mt5_ticket": pid,
                "exit_price": _vwap(closes),
                "close_time": datetime.fromtimestamp(max(c.time for c in closes), tz=timezone.utc),
                "profit_loss": sum(c.profit for c in closes),
                "commission_extra": sum(c.commission or 0 for c in closes),
                "swap": sum(c.swap or 0 for c in closes),
            })
    return new_trades, close_updates


def _upload_trades(db, account_id: int, trades: list) -> int:
    """Upsert трейдов. При конфликте по mt5_ticket обновляет данные закрытия."""
    from .models import Trade, TradeDirection, TradeStatus
    from .db_utils import upsert, get_account_user_id, get_account_timezone
    from sqlalchemy import and_
    if not trades:
        return 0
    user_id = get_account_user_id(db, account_id)
    acct_tz = get_account_timezone(db, account_id)
    rows = [
        {
            "account_id": account_id,
            "user_id": user_id,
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
            "session": _calc_session(t.get("open_time"), acct_tz),
        }
        for t in trades if t["mt5_ticket"] is not None
    ]
    if not rows:
        return 0
    tickets = [r["mt5_ticket"] for r in rows]
    existing = (
        db.query(Trade)
        .filter(and_(Trade.user_id == user_id, Trade.mt5_ticket.in_(tickets)))
        .count()
    )
    # stop_loss / take_profit intentionally excluded — preserve user's
    # manual edits in the journal. SL/TP are still written on first INSERT.
    upsert(db, Trade, rows, ["user_id", "mt5_ticket"],
           ["status", "exit_price", "close_time", "profit_loss", "commission", "swap"])
    db.commit()
    return len(rows) - existing


def _apply_close_updates(db, account_id: int, updates: list) -> int:
    """Обновляет open-трейды которые теперь закрыты (только ENTRY_OUT в окне синка).

    Scoped to the synced account — mt5_ticket is no longer globally unique
    (only unique per (user_id, ticket)), so without the account filter this
    could match another user's trade with the same ticket.
    """
    from .models import Trade, TradeStatus
    from sqlalchemy import func as sa_func
    if not updates:
        return 0
    count = 0
    for u in updates:
        n = (
            db.query(Trade)
            .filter(Trade.account_id == account_id,
                    Trade.mt5_ticket == u["mt5_ticket"],
                    Trade.status == TradeStatus.open)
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


def _backfill_close_data(mt5, db, account_id: int, name: str):
    """Mark trades as closed if MT5 has a closing deal we missed.

    Some brokers/configurations return close deals with entry types other
    than DEAL_ENTRY_OUT (e.g. INOUT, OUT_BY, or non-standard values), which
    the main sync silently drops. This backfill catches those cases by
    checking open trades in the DB against the wider deal history in MT5.

    Only updates trades currently in status=open. User-edited closed trades
    are never touched.
    """
    from .models import Trade, TradeStatus

    open_trades = (
        db.query(Trade)
        .filter(
            Trade.account_id == account_id,
            Trade.status == TradeStatus.open,
            Trade.mt5_ticket.isnot(None),
        )
        .all()
    )
    if not open_trades:
        return

    # Fetch deals over wide range to find any closing deals we missed
    wide_from = datetime.now(timezone.utc) - timedelta(days=365)
    wide_to = datetime.now(timezone.utc) + timedelta(hours=4)
    deals = mt5.history_deals_get(wide_from, wide_to)
    if not deals:
        return

    # Aggregate ALL closing deals per position (any non-IN entry type), so a
    # position closed in several fills is summed rather than reduced to one.
    close_agg: dict = {}
    for d in sorted(deals, key=lambda x: x.time):
        if d.type not in (mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL):
            continue
        if d.entry == mt5.DEAL_ENTRY_IN:
            continue  # skip opening deals
        if not d.position_id:
            continue
        a = close_agg.setdefault(d.position_id, {
            "vol": 0.0, "profit": 0.0, "commission": 0.0, "swap": 0.0,
            "exit_num": 0.0, "last_time": d.time,
        })
        a["vol"] += d.volume
        a["profit"] += d.profit
        a["commission"] += d.commission or 0
        a["swap"] += d.swap or 0
        a["exit_num"] += d.price * d.volume     # for volume-weighted exit
        a["last_time"] = max(a["last_time"], d.time)

    fixed = 0
    for trade in open_trades:
        a = close_agg.get(trade.mt5_ticket)
        if not a:
            continue
        # Don't close a position whose closing deals don't cover the opened
        # volume — it's a genuine partial close, still net open (matches
        # _group_deals). Only enforce when we know the opened volume.
        if (trade.lots or 0) > 0 and a["vol"] < (trade.lots or 0) - 1e-9:
            continue
        trade.status = TradeStatus.closed
        trade.exit_price = (a["exit_num"] / a["vol"]) if a["vol"] else trade.exit_price
        trade.close_time = datetime.fromtimestamp(a["last_time"], tz=timezone.utc)
        trade.profit_loss = a["profit"]
        trade.commission = (trade.commission or 0) + a["commission"]
        trade.swap = a["swap"]
        fixed += 1

    if fixed:
        db.commit()
        logger.info(f"[{name}] Backfilled close data for {fixed} trades")


def _backfill_sl_tp(mt5, db, account_id: int, name: str):
    """Fill in missing SL/TP for trades that were synced without them.

    Fetches orders over a wide date range (365 days) and matches by
    position_id.  Only writes to NULL fields — never overwrites user edits.
    """
    from .models import Trade
    from sqlalchemy import or_

    missing = (
        db.query(Trade)
        .filter(
            Trade.account_id == account_id,
            Trade.mt5_ticket.isnot(None),
            or_(Trade.stop_loss.is_(None), Trade.take_profit.is_(None)),
        )
        .all()
    )
    if not missing:
        return

    # Fetch orders over wide range to find the original SL/TP
    wide_from = datetime.now(timezone.utc) - timedelta(days=365)
    wide_to = datetime.now(timezone.utc) + timedelta(hours=4)
    orders = mt5.history_orders_get(wide_from, wide_to)
    if not orders:
        return

    # Build map: position_id → (sl, tp), last non-zero value wins
    order_map: dict[int, tuple[float | None, float | None]] = {}
    for o in sorted(orders, key=lambda x: x.time_setup):
        pid = o.position_id
        if not pid:
            continue
        prev_sl, prev_tp = order_map.get(pid, (None, None))
        order_map[pid] = (
            o.sl if o.sl else prev_sl,
            o.tp if o.tp else prev_tp,
        )

    filled = 0
    for trade in missing:
        sl_tp = order_map.get(trade.mt5_ticket)
        if not sl_tp:
            continue
        sl, tp = sl_tp
        changed = False
        if trade.stop_loss is None and sl:
            trade.stop_loss = sl
            changed = True
        if trade.take_profit is None and tp:
            trade.take_profit = tp
            changed = True
        if changed:
            filled += 1

    if filled:
        db.commit()
        logger.info(f"[{name}] Backfilled SL/TP for {filled} trades")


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
    from .db_utils import insert_ignore, get_account_user_id, get_account_timezone
    if not orders:
        return 0
    user_id = get_account_user_id(db, account_id)
    acct_tz = get_account_timezone(db, account_id)
    rows = [
        {
            "account_id": account_id,
            "user_id": user_id,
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
            "session": _calc_session(o["open_time"], acct_tz),
        }
        for o in orders if o["mt5_ticket"] is not None
    ]
    if not rows:
        return 0
    count = insert_ignore(db, Trade, rows, ["user_id", "mt5_ticket"])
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
    """Force-kill the user-sync MT5 terminal.

    Kills ONLY the user-sync terminal, by its EXE PATH (``MT5_TERMINAL_PATH``),
    so a sync recovery never nukes the admin trade-copier's portable terminals
    that run alongside on the same box (each under its own ``C:\\mt5_copier\\...``
    path). Before the copier existed there was a single terminal and killing by
    image name was safe; now ``taskkill /IM terminal64.exe`` would take the
    copier's terminals down too (path-scoped comparison mirrors
    ``copier.terminal.kill_terminal``: normalized, case-insensitive).

    Falls back to image-name kill only when no terminal path is configured
    (legacy single-terminal boxes without ``MT5_TERMINAL_PATH`` — no copier
    expected there)."""
    import subprocess
    path = (settings.MT5_TERMINAL_PATH or "").strip()
    try:
        if path:
            safe = path.replace("'", "''")
            ps = ("Get-Process terminal64 -ErrorAction SilentlyContinue | "
                  "Where-Object { $_.Path -and "
                  f"([System.IO.Path]::GetFullPath($_.Path) -ieq [System.IO.Path]::GetFullPath('{safe}')) }} | "
                  "Stop-Process -Force")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, timeout=15)
        else:
            logger.warning("_kill_mt5: MT5_TERMINAL_PATH not set — killing terminal64 by "
                           "image name; if the trade-copier runs on this box its terminals "
                           "will be killed too. Set MT5_TERMINAL_PATH to scope the kill.")
            subprocess.run(["taskkill", "/F", "/IM", "terminal64.exe", "/T"],
                           capture_output=True, timeout=5)
    except Exception:
        pass


def _verify_account(mt5, login: int, name: str) -> bool:
    """Confirm the terminal is actually logged into the requested account.
    ``login()`` can report success without switching (stale attach / broker
    hiccup); ``terminal_info().connected`` only proves broker connectivity, not
    account identity. Without this guard the sync could fetch another account's
    deal history and cross-attribute it."""
    ai = mt5.account_info()
    if not ai or ai.login != login:
        logger.error(f"[{name}] Wrong account after login: got {getattr(ai, 'login', None)}, want {login}")
        return False
    return True


def _mt5_init_kwargs(timeout_ms: int, login: int = None, password: str = None, server: str = None) -> dict:
    """Build mt5.initialize() kwargs.

    - MT5_TERMINAL_PATH (when set) is passed so a relaunch after a force-kill is
      DETERMINISTIC (otherwise a relaunch after a wedge is unreliable and has
      needed a manual restart over RDP).
    - login/password/server (when given) make initialize() connect to THAT
      account programmatically. Used for the post-kill restart so the fresh
      terminal connects straight to the intended account instead of auto-relogging
      into whatever (possibly broken) account was last used — which was popping a
      stuck login dialog and re-wedging every restart.

    Unset path + no creds == exactly the previous behavior (just the timeout)."""
    kwargs = {"timeout": timeout_ms}
    path = (settings.MT5_TERMINAL_PATH or "").strip()
    if path:
        kwargs["path"] = path
    if login is not None:
        kwargs["login"] = login
        kwargs["password"] = password
        kwargs["server"] = server
    return kwargs


def _ensure_mt5_ready(mt5, login: int, password: str, server: str, name: str) -> bool:
    """Ensure MT5 terminal is running, connected, and logged into the right account.

    A login failure on a CONNECTED terminal NEVER force-kills the shared terminal:
    that is an account-/broker-specific problem (broker server down, wrong creds),
    and the force-kill + relaunch is both futile and harmful — the relaunched
    terminal auto-relogs into the same bad account, re-pops the stuck login dialog,
    and re-wedges (the cascade). We skip the account instead. The force-kill restart
    is reserved for genuine terminal-level problems (couldn't attach / not
    connected), and it reconnects PROGRAMMATICALLY to the intended account."""
    import time

    INIT_TIMEOUT = 10000   # ms — attaching to a running terminal; 3s was too
    LOGIN_TIMEOUT = 10000  # ms   tight and forced needless force-kill restarts

    # Attempt 1: connect to running terminal
    logger.info(f"[{name}] Connecting to MT5 terminal...")
    ok = mt5.initialize(**_mt5_init_kwargs(INIT_TIMEOUT))

    if ok:
        # Check if terminal is actually connected (not stuck on dialog)
        ti = mt5.terminal_info()
        if ti and ti.connected:
            # Terminal is live — just login to switch account. Retry the login
            # once in-place (no kill) to ride out a transient blip.
            logger.info(f"[{name}] Terminal connected, logging in...")
            for login_attempt in range(2):
                if mt5.login(login, password=password, server=server, timeout=LOGIN_TIMEOUT):
                    if _verify_account(mt5, login, name):
                        logger.info(f"[{name}] Login OK")
                        return True
                    logger.warning(f"[{name}] Login reported success but wrong account, will restart")
                    break  # terminal-state weirdness → fall through to restart
                if login_attempt == 0:
                    logger.warning(f"[{name}] Login failed ({mt5.last_error()}), retrying in-place...")
                    time.sleep(2)
            else:
                # Both login attempts failed on a CONNECTED terminal — an
                # account-/broker-specific failure (broker server down for THIS
                # account, or wrong credentials), NOT a terminal problem. Do NOT
                # force-kill the shared terminal: a mid-run kill cascades into the
                # other accounts, and even for a single account the kill+restart
                # is futile — the relaunch auto-relogs into the same bad account,
                # re-pops the stuck login dialog, and re-wedges. Skip the account.
                logger.warning(f"[{name}] Login failed on a connected terminal; skipping account (terminal left untouched, no restart)")
                return False
        else:
            logger.warning(f"[{name}] Terminal not connected (dialog?), will restart")

    # Attempt 2: kill terminal and restart, then switch account. Reserved for
    # genuine terminal-level problems (couldn't attach / not connected), not a
    # single account that won't authorize.
    logger.info(f"[{name}] Killing MT5 terminal for clean restart...")
    try:
        mt5.shutdown()
    except Exception:
        pass
    _kill_mt5()
    time.sleep(2)

    # Boot the terminal AND connect to this account in one programmatic step:
    # initialize(login=, password=, server=) launches a clean terminal and
    # authorizes the INTENDED account directly — so the relaunch can't auto-relog
    # into a previously-wedged account and re-pop the stuck login dialog (which is
    # what made every restart fail). A cold launch after a force-kill routinely
    # needs >5s to spin up + open the IPC pipe, hence the generous 30s timeout and
    # a second attempt.
    logger.info(f"[{name}] Starting MT5 terminal + connecting account {login}...")
    ok = False
    for attempt in range(2):
        ok = mt5.initialize(**_mt5_init_kwargs(30000, login=login, password=password, server=server))
        if ok:
            break
        logger.warning(f"[{name}] initialize() attempt {attempt + 1} failed: {mt5.last_error()}, retrying...")
        time.sleep(3)
    if not ok:
        logger.error(f"[{name}] MT5 initialize+connect failed after restart: {mt5.last_error()}")
        return False

    # Verify the terminal actually connected to the broker for this account.
    ti = mt5.terminal_info()
    if not ti or not ti.connected:
        logger.warning(f"[{name}] Logged in but not connected yet, waiting...")
        time.sleep(3)
        ti = mt5.terminal_info()
    if not ti or not ti.connected:
        logger.error(f"[{name}] Terminal still not connected after restart")
        return False

    if not _verify_account(mt5, login, name):
        return False

    logger.info(f"[{name}] Terminal ready after restart")
    return True


def _wait_history_ready(mt5, name: str, max_wait_s: float = 10.0, poll_s: float = 0.5) -> bool:
    """Wait for MT5's deal cache to stop growing after a login switch.

    Returns ``True`` if we observed the cache stabilize, ``False`` if we
    timed out or had to skip (older module without ``history_deals_total``,
    broker error). Callers can use the return value to decide whether the
    classic "empty-list, retry once" safety net is still warranted.

    Background: after ``_ensure_mt5_ready`` switches the terminal to a
    different login, the terminal pulls history from the broker passively.
    ``history_deals_get`` doesn't trigger that pull — it just returns
    whatever is currently in the local cache. For recent positions this
    is often the ENTRY_IN deal without the matching ENTRY_OUT, so
    ``_group_deals`` inserts them with ``status=open`` and the calendar
    (which filters on ``close_time``) keeps them hidden until the *next*
    sync flips them to ``closed``.

    We poll ``history_deals_total`` over a wide range as a cheap proxy
    for "cache has stopped growing" — same local store, so the count is
    just a free signal we can sample while we wait out the passive pull.
    Three matching samples (~1.5s) is our heuristic for "done."
    """
    import time
    wide_from = datetime(2000, 1, 1, tzinfo=timezone.utc)
    wide_to = datetime.now(timezone.utc) + timedelta(hours=4)
    try:
        prev = mt5.history_deals_total(wide_from, wide_to)
    except Exception as e:
        logger.warning(f"[{name}] history_deals_total unavailable, skipping warm-up: {e}")
        return False
    stable = 0
    elapsed = 0.0
    while elapsed < max_wait_s:
        time.sleep(poll_s)
        elapsed += poll_s
        try:
            cur = mt5.history_deals_total(wide_from, wide_to)
        except Exception:
            cur = prev
        if cur == prev:
            stable += 1
            if stable >= 3:
                logger.info(f"[{name}] History ready: {cur} deals (stable after {elapsed:.1f}s)")
                return True
        else:
            stable = 0
            prev = cur
    logger.warning(f"[{name}] History warm-up timed out at {prev} deals after {max_wait_s}s")
    return False


def _find_initial_deposit(mt5, name: str) -> float | None:
    """Ищет самый ранний deal с type=BALANCE и profit>0 за всю историю.
    Это первый депозит на счёт. Возвращает сумму или None, если не найдено."""
    date_from = datetime(2000, 1, 1, tzinfo=timezone.utc)
    date_to = datetime.now(timezone.utc) + timedelta(hours=4)
    deals = mt5.history_deals_get(date_from, date_to)
    if not deals:
        logger.warning(f"[{name}] history_deals_get returned nothing for full-history lookup")
        return None
    balance_deals = [
        d for d in deals
        if d.type == mt5.DEAL_TYPE_BALANCE and (d.profit or 0) > 0
    ]
    if not balance_deals:
        return None
    first = min(balance_deals, key=lambda d: d.time)
    return float(first.profit)


def _sync_one(mt5, db, account, last_synced: dict) -> int:
    """Логинится в MT5 под аккаунтом и синкает его. Возвращает кол-во новых записей."""
    import time
    from .models import Account as AccountModel

    t0 = time.monotonic()
    name = account.name
    login = account.mt5_login

    logger.info(f"[{name}] Starting sync for MT5 #{login}")

    # mt5_password is auto-decrypted by EncryptedString on load — plaintext here.
    password = account.mt5_password
    server = account.mt5_server or ""

    if not _ensure_mt5_ready(mt5, login, password, server, name):
        # _ensure_mt5_ready failing almost always means this account can't authorize
        # (deactivated/deleted by the broker, wrong login/password, or a bad server) —
        # the shared terminal itself is typically up. Surface account-level guidance,
        # not a misleading "terminal not connected". "authorization failed" is the
        # phrase safe_broker_error maps to mt5_auth_failed.
        raise RuntimeError(f"MT5 authorization failed for {name} — check login, password and server")

    info = mt5.account_info()
    if not info:
        err = mt5.last_error()
        logger.error(f"[{name}] account_info() FAILED: {err}")
        raise RuntimeError(f"No account info: {err}")
    logger.info(f"[{name}] Account: balance={info.balance}, equity={info.equity}, server={info.server}")

    # Wait for MT5 to finish streaming history after the login switch.
    warmup_ok = _wait_history_ready(mt5, name)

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

    # Fallback for older MetaTrader5 modules without history_deals_total: if
    # warm-up was skipped/timed out AND the first fetch came back empty,
    # give the terminal a couple seconds and try once more. The empty-list
    # case on a first sync is almost always a cold cache, not a genuinely
    # empty account.
    if is_first and not deal_list and not warmup_ok:
        time.sleep(2)
        deals = mt5.history_deals_get(date_from, date_to)
        deal_list = list(deals) if deals else []
        logger.info(f"[{name}] Deals refetched after fallback sleep: {len(deal_list)}")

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
    new_trades += _apply_close_updates(db, account.id, close_updates)

    # Backfill missing close data for trades whose close deal had unrecognized entry type
    _backfill_close_data(mt5, db, account.id, name)

    # Backfill missing SL/TP from order history (wide date range)
    _backfill_sl_tp(mt5, db, account.id, name)

    cancelled = _get_cancelled_orders(mt5, date_from)
    new_cancelled = _upload_cancelled(db, account.id, cancelled)

    # Обновляем баланс + initial_balance при первом синке
    acc_obj = db.query(AccountModel).filter_by(id=account.id).first()
    if acc_obj:
        acc_obj.current_balance = info.balance
        acc_obj.current_equity = info.equity
        if not acc_obj.initial_balance or acc_obj.initial_balance == 0:
            initial = _find_initial_deposit(mt5, name)
            if initial is None:
                initial = info.balance
                logger.info(f"[{name}] No BALANCE deal found, fallback initial_balance = {initial}")
            else:
                logger.info(f"[{name}] Found initial deposit from history: {initial}")
            acc_obj.initial_balance = initial
        db.commit()

    last_synced[account.id] = now
    elapsed = time.monotonic() - t0
    total = new_trades + new_cancelled
    logger.info(f"[{name}] Sync complete: +{new_trades} trades, +{new_cancelled} cancelled in {elapsed:.1f}s")
    return total


# ── Public API ─────────────────────────────────────────────────────────────────


def sync_accounts_now(account_ids: list[int], user_id: int = 0):
    """Sync specific accounts immediately. _ensure_mt5_ready handles terminal lifecycle."""
    import sentry_sdk
    from .observability import set_sentry_component
    set_sentry_component("mt5_sync")

    try:
        import MetaTrader5 as mt5
    except ImportError:
        logger.warning("MetaTrader5 not installed, skipping sync")
        return

    from .database import SessionLocal
    from .models import Account

    last_synced: dict = {}

    # Serialize over the single shared MT5 terminal: block until any in-flight
    # sync (another user, a double-click, or sync-all overlapping a connect)
    # releases it. Without this two runs switch the terminal login under each
    # other and cross-attribute deals to the wrong account.
    with _terminal_lock:
        logger.info(f"[sync] Starting sync for {len(account_ids)} account(s): {account_ids}")
        _update_status(state="syncing", current_account="starting...", accounts_done=0, accounts_total=len(account_ids), account_errors={}, user_id=user_id or None)

        for i, aid in enumerate(account_ids):
            db = SessionLocal()
            try:
                account = db.query(Account).filter(Account.id == aid).first()
                if not account:
                    logger.warning(f"[sync] Account id={aid} not found, skipping")
                    continue
                _update_status(state="syncing", current_account=account.name, accounts_done=i, accounts_total=len(account_ids), user_id=user_id or account.user_id)
                _sync_one(mt5, db, account, last_synced)
                _notify(user_id or account.user_id, "all")
            except Exception as e:
                logger.error(f"[sync] [{account.name if account else aid}] FAILED: {e}", exc_info=True)
                sentry_sdk.capture_exception(e)
                from .safe_errors import safe_broker_error
                with _status_lock:
                    sync_status["account_errors"][aid] = safe_broker_error(e, "mt5")
                _notify(user_id or (account.user_id if account else 0), "accounts")
            finally:
                db.close()

        try:
            mt5.shutdown()
        except Exception:
            pass

        logger.info(f"[sync] Finished")
        _update_status(state="idle", current_account=None)
