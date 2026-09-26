"""
Binance Sync
Syncs accounts with Binance API credentials.
Supports USDM futures (linear perpetuals) — same as Bybit sync scope.
"""

import logging
import re
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta

from .sync_common import calc_session as _calc_session

logger = logging.getLogger("binance_sync")

DAYS_INITIAL = 180  # 6 months — covers most recent trading history

# How far before the income (close) window to scan userTrades for the matching
# OPENING fills. Opening fills carry no REALIZED_PNL, so a position opened before
# the income window (e.g. before last_synced on an incremental sync) would lose
# its real entry time and fall back to close_time. 60 days covers virtually all
# futures holding periods; longer holds fall back to close_time.
OPEN_FILL_LOOKBACK_DAYS = 60


# Sync status — same shape as bybit_sync / mt5_sync / ctrader_sync so
# /health/detailed can return all four uniformly.
_status_lock = threading.Lock()
sync_status: dict = {
    "state": "idle",            # "idle" | "syncing" | "error"
    "current_account": None,
    "accounts_done": 0,
    "accounts_total": 0,
    "error": None,
    "user_id": None,  # owner of the current/last run — /accounts/sync-status scopes details by it
}


def _update_status(**kwargs):
    with _status_lock:
        sync_status.update(kwargs)


def get_status() -> dict:
    with _status_lock:
        return dict(sync_status)


# ── Rate-limit / IP-ban guard (-1003) ─────────────────────────────────────
# Binance bans by IP, so every account synced from this server shares one
# ban — and any request sent while banned EXTENDS it. One sighting freezes
# all Binance API traffic process-wide until the ban expires.
_ban_lock = threading.Lock()
_ban_until_ms: int = 0

_BAN_UNTIL_RE = re.compile(r"banned until (\d{10,})")


class BinanceRateLimitError(Exception):
    """Binance -1003 (too many requests / IP ban) — aborts the sync run.

    ``code`` mirrors BinanceAPIException.code so safe_broker_error maps this
    to the same user-facing error without importing python-binance.
    """
    code = -1003

    def __init__(self, until_ms: int):
        self.until_ms = until_ms
        wait_s = max(0, until_ms - int(time.time() * 1000) + 999) // 1000
        super().__init__(f"Binance rate limit / IP ban active — retry in ~{wait_s}s")


def _record_rate_limit(exc: Exception) -> bool:
    """True if ``exc`` is Binance -1003; starts the global cooldown.

    Hard bans carry "banned until <ms>" in the message; a plain 429 variant
    doesn't, and gets a fixed backoff (keeping up the pace after a 429 is
    exactly what escalates it into an IP ban).
    """
    global _ban_until_ms
    if getattr(exc, "code", None) != -1003 and "-1003" not in str(exc):
        return False
    m = _BAN_UNTIL_RE.search(str(exc))
    until_ms = int(m.group(1)) if m else int(time.time() * 1000) + 60_000
    with _ban_lock:
        _ban_until_ms = max(_ban_until_ms, until_ms)
    return True


def _rate_limit_active_until() -> int:
    """Ban-expiry timestamp (ms) while the cooldown is active, else 0."""
    with _ban_lock:
        return _ban_until_ms if _ban_until_ms > int(time.time() * 1000) else 0


def _check_rate_limit_gate():
    until = _rate_limit_active_until()
    if until:
        raise BinanceRateLimitError(until)


def _abort_if_rate_limited(exc: Exception):
    """Convert a caught -1003 into an aborting BinanceRateLimitError."""
    if _record_rate_limit(exc):
        raise BinanceRateLimitError(_rate_limit_active_until()
                                    or int(time.time() * 1000)) from exc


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


def _reconstruct_segments(fills: list) -> list:
    """Reconstruct round-trip position segments from raw userTrades fills.

    Replays signed quantity (BUY = +, SELL = −) chronologically and emits an
    ``{"open_ms", "close_ms"}`` segment each time the running net position returns
    to zero (or flips through zero — a reversal closes the old position and opens
    a new one at the same fill). ``open_ms`` is when the position first left zero.

    Pairing each entry with its OWN exit by net position — not by realizedPnl —
    makes this immune to the failure modes of the earlier FIFO-fill matching:
    a breakeven close (realizedPnl == 0) is still a position-reducing fill here,
    and an opening fill belonging to a position whose close fell outside the
    income window simply nets back to zero inside its own segment instead of being
    stolen by a later trade. A position already open when the swept window starts
    can't be reconstructed (we never saw its entry) and produces no segment — the
    caller then falls back to close_time.
    """
    EPS = 1e-9
    segments = []
    position = 0.0
    seg_open = None
    for f in sorted(fills, key=lambda x: (x["time"], x.get("id", 0))):
        signed = f["qty"] if f["side"] == "BUY" else -f["qty"]
        if abs(position) < EPS:
            # Opening a fresh position.
            seg_open = f["time"]
            position = signed
            continue
        new_pos = position + signed
        if (position > 0 and new_pos > EPS) or (position < 0 and new_pos < -EPS):
            # Same side — scaling in, or a partial reduce that stays open.
            position = new_pos
            continue
        # Reached zero or flipped through it → this fill closes the segment.
        segments.append({"open_ms": seg_open, "close_ms": f["time"]})
        if abs(new_pos) < EPS:
            position = 0.0
            seg_open = None
        else:
            # Reversal: the remainder opens a new position at this same fill.
            position = new_pos
            seg_open = f["time"]
    return segments


def _fetch_futures_trades(client, date_from: datetime) -> list:
    """Fetch closed USDM futures trades from Binance using orders + income."""
    _check_rate_limit_gate()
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
            _abort_if_rate_limited(e)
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

        # userTrades are scanned back further than the income window so the
        # OPENING fill (no income) of a position closed inside the window is
        # still fetched — see OPEN_FILL_LOOKBACK_DAYS.
        open_lookback_ms = OPEN_FILL_LOOKBACK_DAYS * 24 * 60 * 60 * 1000
        open_lookback_min = OPEN_FILL_LOOKBACK_DAYS * 24 * 60
        trades_start_ms = max(0, start_ms - open_lookback_ms)

        def _fetch_symbol_data(symbol: str):
            """Fetch userTrades + SL/TP orders for one symbol.

            Keeps EVERY fill: closing fills (realizedPnl != 0) feed ``details``
            (exit price/qty/side per minute) and ALL fills feed net-position
            reconstruction (see _reconstruct_segments) so each entry pairs with
            its own exit. Chunks within OPEN_FILL_LOOKBACK_DAYS before a close are
            scanned; far/empty chunks net to zero position and are safely skipped.
            """
            details = {}
            all_fills = []
            seen_ids = set()  # dedup across chunk boundaries / fromId overruns
            count = 0

            # 4a. userTrades — 7-day chunks (each call's startTime..endTime span is
            # < 7d, the API limit) with fromId pagination INSIDE a chunk so a window
            # holding >1000 fills isn't silently truncated (4b paginates likewise).
            trade_mins = trade_minutes_by_symbol.get(symbol, set())
            chunk_start = trades_start_ms
            while chunk_start < now_ms:
                # Stop promptly once ANY parallel worker recorded a ban —
                # requests sent while banned extend the ban.
                _check_rate_limit_gate()
                chunk_end = min(chunk_start + chunk_7d, now_ms)
                chunk_min_start = chunk_start // 60000
                chunk_min_end = chunk_end // 60000
                # Keep a chunk if it overlaps [m - lookback, m] for some close
                # minute m — it may hold the close or a contributing entry fill.
                if not any(chunk_min_start <= m and chunk_min_end >= m - open_lookback_min
                           for m in trade_mins):
                    chunk_start = chunk_end
                    continue
                last_id = None
                while True:
                    params = {"symbol": symbol, "limit": 1000}
                    if last_id is None:
                        params["startTime"] = chunk_start
                        params["endTime"] = chunk_end
                    else:
                        # fromId ignores the time window, so we bound it manually.
                        params["fromId"] = last_id + 1
                    try:
                        batch = client.futures_account_trades(**params)
                    except Exception as e:
                        _abort_if_rate_limited(e)
                        logger.warning(f"[Futures] Failed to fetch userTrades for {symbol} chunk: {e}")
                        break
                    if not batch:
                        break
                    for t in batch:
                        ts = int(t["time"])
                        if ts > chunk_end:
                            continue  # fromId overran the chunk; a later chunk covers it
                        tid = int(t.get("id", 0))
                        if tid and tid in seen_ids:
                            continue
                        if tid:
                            seen_ids.add(tid)
                        all_fills.append({"time": ts, "side": t["side"], "qty": float(t["qty"]), "id": tid})
                        if float(t.get("realizedPnl", 0)) != 0:
                            key = f"{symbol}_{ts // 60000}"
                            if key not in details:
                                details[key] = {"price": float(t["price"]), "qty": float(t["qty"]), "side": t["side"]}
                            else:
                                details[key]["qty"] += float(t["qty"])
                            count += 1
                    if len(batch) < 1000:
                        break
                    if int(batch[-1]["time"]) > chunk_end:
                        break  # paginated past the chunk window
                    last_id = int(batch[-1]["id"])
                chunk_start = chunk_end

            segments = _reconstruct_segments(all_fills)
            logger.info(f"[Futures] {symbol}: {count} closing fills, {len(all_fills)} fills, {len(segments)} segments")

            # 4b. SL/TP orders (chunked by 7 days, skip chunks with no trades)
            symbol_orders = []
            trade_mins = trade_minutes_by_symbol.get(symbol, set())
            chunk_start = orders_start_ms
            while chunk_start < now_ms:
                _check_rate_limit_gate()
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
                    _abort_if_rate_limited(e)
                    logger.warning(f"[Futures] Failed to fetch orders for {symbol} chunk: {e}")
                chunk_start = chunk_end

            if symbol_orders:
                symbol_orders.sort(key=lambda x: x["time"])
                logger.info(f"[Futures] {symbol}: {len(symbol_orders)} SL/TP orders found")

            return symbol, details, symbol_orders, segments

        segments_by_symbol: dict[str, list] = {}  # symbol -> [{open_ms, close_ms}]

        # Run symbols in parallel (max 3 to respect Binance rate limits)
        with ThreadPoolExecutor(max_workers=min(3, len(symbols))) as pool:
            futures = {pool.submit(_fetch_symbol_data, sym): sym for sym in symbols}
            for future in as_completed(futures):
                try:
                    sym, details, sym_orders, sym_segments = future.result()
                    trade_details.update(details)
                    if sym_orders:
                        sl_tp_orders[sym] = sym_orders
                    if sym_segments:
                        segments_by_symbol[sym] = sym_segments
                except BinanceRateLimitError:
                    raise
                except Exception as e:
                    logger.warning(f"[Futures] Symbol fetch failed: {e}")

        # 5. Build final trades from pnl_groups enriched with trade_details + SL/TP.
        # Oldest close first for stable output order.
        for key, g in sorted(pnl_groups.items(), key=lambda kv: kv[1]["ts"]):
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

            # open_time = entry of the net-position segment that closed in this
            # trade's minute. Income only marks the close; the segment carries the
            # paired entry time. Falls back to close time when no segment matches
            # (position opened before the swept window, or a partial close that
            # never returned the position to zero).
            open_dt = ts_dt
            g_minute = g["ts"] // 60000
            best = None
            for seg in segments_by_symbol.get(g["symbol"], []):
                if seg["close_ms"] // 60000 != g_minute or seg["open_ms"] >= g["ts"]:
                    continue
                if best is None or abs(seg["close_ms"] - g["ts"]) < abs(best["close_ms"] - g["ts"]):
                    best = seg
            if best is not None:
                open_dt = datetime.fromtimestamp(best["open_ms"] / 1000, tz=timezone.utc)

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
                "open_time": open_dt,
                "close_time": ts_dt,
                "binance_trade_id": f"f_inc_{g['tran_id']}",
            }
            if needs_review:
                trade_data["notes"] = "[Auto-sync] Direction unknown - please verify"
            trades.append(trade_data)

    except BinanceRateLimitError:
        raise
    except Exception as e:
        # -1003 must NOT be swallowed into a silent 0-trade "success":
        # abort the sync so the user sees an honest rate-limit error and the
        # cooldown gate blocks further requests until the ban expires.
        _abort_if_rate_limited(e)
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
            # P&L is USDT whatever currency the user picked for the account.
            # Set on INSERT only (not in the update-set below), so a manual
            # edit survives re-syncs.
            "currency": "USDT",
            "session": _calc_session(t.get("open_time"), acct_tz),
            # Always present so every row shares one key set — a mixed set
            # (some rows with notes, some without) crashes the multi-row
            # VALUES compile for defaultless columns.
            "notes": t.get("notes"),
        }
        rows.append(row)

    if not rows:
        return 0

    trade_ids = [r["binance_trade_id"] for r in rows]
    existing = (
        db.query(Trade)
        .filter(and_(Trade.user_id == user_id, Trade.binance_trade_id.in_(trade_ids)))
        .count()
    )
    # stop_loss / take_profit / open_time / session are written on first INSERT
    # then preserved across re-syncs (NOT in the update-set) so manual journal
    # edits win — matching bybit_sync. Rows an earlier sync stored with
    # open_time == close_time are corrected separately by _backfill_open_times,
    # which only touches still-broken rows.
    upsert(db, Trade, rows, ["user_id", "binance_trade_id"],
           ["status", "exit_price", "close_time", "profit_loss", "commission"])
    db.commit()
    return len(rows) - existing


def _backfill_open_times(db, account_id: int, trades: list) -> int:
    """One-time correction for trades a previous sync stored with
    open_time == close_time (before net-position reconstruction existed).

    Updates open_time/session ONLY on rows that are STILL open_time == close_time,
    so correctly-synced trades and manual user edits (open_time != close_time) are
    never touched, and same-instant scalps (legitimately equal) reconstruct to the
    same value — a no-op. Idempotent: once fixed, a row no longer matches the guard.
    """
    from .models import Trade
    from .db_utils import get_account_user_id, get_account_timezone
    from sqlalchemy import and_

    if not trades:
        return 0

    user_id = get_account_user_id(db, account_id)
    acct_tz = get_account_timezone(db, account_id)
    fixed = 0
    for t in trades:
        bid = t.get("binance_trade_id")
        ot, ct = t.get("open_time"), t.get("close_time")
        if not bid or ot is None or ct is None or ot == ct:
            continue  # reconstruction found no distinct entry time — nothing to fix
        fixed += (
            db.query(Trade)
            .filter(and_(
                Trade.user_id == user_id,
                Trade.binance_trade_id == bid,
                Trade.open_time == Trade.close_time,
            ))
            .update({"open_time": ot, "session": _calc_session(ot, acct_tz)},
                    synchronize_session=False)
        )
    if fixed:
        db.commit()
        logger.info(f"[Binance] Backfilled open_time on {fixed} trade(s) for account {account_id}")
    return fixed


def _apply_balance(db, account_id: int, name: str, futures_account: dict) -> None:
    """Store the wallet/margin balance on the account.

    On the first sync of an account created without a deposit
    (initial_balance 0) the starting capital is implied: wallet balance minus
    the net P&L of the closed trades synced so far. Binance exposes no deposit
    ledger we read, and a 0 base leaves the account's P&L pulling the
    drawdown/equity curves with no capital behind it. A non-positive result
    (withdrawals larger than the history explains) is left unset rather than
    stored as garbage."""
    from sqlalchemy import func
    from .analytics_helpers import NET_PNL
    from .models import Account as AccountModel
    from .models import Trade

    acc_obj = db.query(AccountModel).filter_by(id=account_id).first()
    if not acc_obj:
        return
    wallet = float(futures_account.get("totalWalletBalance", 0))
    acc_obj.current_balance = wallet
    acc_obj.current_equity = float(futures_account.get("totalMarginBalance", 0))
    if not acc_obj.initial_balance:
        net = db.query(func.coalesce(func.sum(NET_PNL), 0.0)).filter(
            Trade.account_id == account_id,
            Trade.profit_loss.isnot(None),
            Trade.close_time.isnot(None),
        ).scalar()
        implied = round(wallet - float(net or 0), 2)
        if implied > 0:
            acc_obj.initial_balance = implied
            logger.info(f"[Binance][{name}] Set initial_balance = {implied} (wallet {wallet} - net P&L {float(net or 0):.2f})")
        else:
            logger.warning(f"[Binance][{name}] Cannot imply initial_balance: wallet {wallet} - net P&L {float(net or 0):.2f} <= 0")
    db.commit()
    logger.info(f"[Binance][{name}] Balance updated: {wallet}")


def _sync_one(db, account, last_synced: dict, days: int = None) -> int:
    t0 = time.monotonic()
    name = account.name

    # Fail fast while a -1003 IP ban is active: any request during the ban
    # extends it, and the ban covers every account behind this server's IP.
    _check_rate_limit_gate()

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

    # Correct any rows an earlier sync stored with open_time == close_time
    # (guarded — never clobbers correct rows or manual edits). Runs before the
    # upsert so the upsert (which excludes open_time) preserves the fix.
    _backfill_open_times(db, account.id, trades)
    new_count = _upload_trades(db, account.id, trades)

    # Update balance (+ imply the starting capital on the first sync)
    try:
        _apply_balance(db, account.id, name, client.futures_account())
    except Exception as e:
        # Trades are already saved — don't fail the sync, but do record a
        # -1003 so the next sync waits the ban out instead of extending it.
        _record_rate_limit(e)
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
    _update_status(state="syncing", accounts_total=len(account_ids), accounts_done=0, error=None, current_account=None, user_id=None)
    last_synced: dict = {}
    err: dict | None = None
    from .safe_errors import safe_broker_error

    for i, aid in enumerate(account_ids):
        db = SessionLocal()
        try:
            account = db.query(Account).filter(Account.id == aid).first()
            if not account:
                logger.warning(f"[Binance] Account id={aid} not found, skipping")
                continue
            _update_status(current_account=account.name, accounts_done=i, user_id=account.user_id)
            new = _sync_one(db, account, last_synced, days=days)
            _notify(account.user_id, "all")
        except BinanceRateLimitError as e:
            # IP-wide ban: the remaining accounts would hit the same wall,
            # and every extra request extends the ban — stop the whole run.
            logger.error(f"[Binance][{account.name if account else aid}] Rate-limited: {e} — skipping remaining accounts")
            sentry_sdk.capture_exception(e)
            err = safe_broker_error(e, "binance")
            break
        except Exception as e:
            logger.error(f"[Binance][{account.name if account else aid}] FAILED: {e}", exc_info=True)
            sentry_sdk.capture_exception(e)
            err = safe_broker_error(e, "binance")
        finally:
            db.close()

    logger.info(f"[Binance] Finished sync")
    _update_status(state="error" if err else "idle", current_account=None, accounts_done=len(account_ids), error=err)
