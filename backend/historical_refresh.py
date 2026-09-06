"""Background daemon that keeps the Backtest candle store current.

On boot it identifies any gap between what's on disk and the target window
[``TARGET_START_YEAR``-01-01, yesterday], fetches the missing bars from
Dukascopy in chunks, and saves them via ``historical_data.save_candles``.
After the full cycle it sleeps ``REFRESH_INTERVAL_SEC`` (24h) and repeats —
that's the daily "add today's bars" loop.

Refresh state (why restarts don't re-download)
----------------------------------------------
The parquet outer min/max alone can't tell "missing" from "the source has
nothing there": an index whose history starts Jan 2 (Jan 1 holiday) shows a
permanent head gap, and a W1/MN1 file always trails ``target_end`` until
the current period completes. Deriving gaps purely from the file therefore
re-fetched those dead ranges on every cycle — every backend restart
re-downloaded bars that were already on disk.

``{STORAGE_DIR}/refresh_state.json`` fixes that: per ``(symbol, tf)`` it
records ``checked_until`` (the target_end the tail was last checked
against — at most one tail fetch per pair per day, so a restart minutes
after a completed cycle fetches nothing) and ``head_checked_to`` +
``head_floor`` (the head was probed down to TARGET_START; the source's
first bar is head_floor — don't probe again unless TARGET_START moves
earlier or someone trims the stored head). State only advances after an
error-free pass, and a missing/corrupt file just means one full re-check —
the daemon can never be permanently disabled by it.

Why a background thread (and not a cron job)
-------------------------------------------
- One deploy unit, no external scheduler needed.
- Same pattern as ``db_backup`` — a single daemon thread started from the
  FastAPI lifespan, killed when the process dies.
- The first run on a fresh deploy is the heavy one (8 years × 26 symbols ×
  6 TFs, many hours). Subsequent runs only fetch the trailing day's bars,
  so they're fast and harmless to restart.

Ordering
--------
We iterate timeframes coarsest-first (D1 → M1) so the user sees *some*
data on the chart quickly. D1 over 8 years fits in one Dukascopy call
(~2900 bars); M1 takes the longest by far (millions of bars across all
symbols), so it's last.

Disable for tests
-----------------
Set ``HISTORICAL_REFRESH_DISABLED=1`` (or ``HISTORICAL_DATA_DIR=...`` to a
test path) to skip the daemon. We also short-circuit when pytest is the
entry point so the test suite doesn't try to fetch from Dukascopy.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import dukascopy_service as ds
from . import historical_data as hd

logger = logging.getLogger(__name__)

# Cover ~8 years of history. Adjustable if storage becomes a concern.
TARGET_START = datetime(2018, 1, 1, tzinfo=timezone.utc)
REFRESH_INTERVAL_SEC = 24 * 60 * 60  # daily refresh after the initial backfill

# Coarsest → finest. Finer TFs are the long pole; doing MN1/W1/D1 first
# means the chart has *something* to render while M1 backfill is still
# grinding (MN1 over 8 years is ~100 bars — finishes instantly).
_TF_ORDER_COARSE_FIRST = ["MN1", "W1", "D1", "H4", "H1", "M15", "M5", "M1"]

_stop_event = threading.Event()
_thread: threading.Thread | None = None


def _target_end() -> datetime:
    """Yesterday's midnight UTC — bars up to here should be on disk.
    Today's still-forming bar is intentionally excluded; Dukascopy
    publishes it incomplete and re-fetching it daily would cause noise."""
    today_midnight = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0,
    )
    return today_midnight - timedelta(seconds=1)


# ── Refresh state (see module docstring) ──────────────────────────────────────

_STATE_FILENAME = "refresh_state.json"


def _state_path() -> Path:
    # Resolved at call time so tests that repoint hd.STORAGE_DIR are honored.
    return hd.STORAGE_DIR / _STATE_FILENAME


def _load_state() -> dict:
    """Read the state file; any problem (missing, corrupt, wrong shape)
    degrades to ``{}`` — i.e. behave like a first boot and re-check
    everything once. The daemon must never be wedged by its own state."""
    try:
        raw = json.loads(_state_path().read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        logger.warning("Refresh state unreadable (%s); re-checking everything", e)
        return {}


def _save_state(state: dict) -> None:
    """Atomic-ish write (tmp + rename), mirroring save_candles. State is an
    optimization — a failed write is logged, never raised."""
    try:
        path = _state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        tmp.replace(path)
    except Exception as e:
        logger.warning("Failed to write refresh state: %s", e)


def _parse_iso(value) -> datetime | None:
    """Lenient ISO parse for state fields — garbage returns None, which
    reads as 'never checked' and triggers a (harmless) re-check."""
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _gaps_for(symbol: str, tf: str, target_end: datetime,
              pair_state: dict) -> list[tuple[datetime, datetime, str]]:
    """Return ``(start, end, kind)`` ranges in ``[TARGET_START, yesterday]``
    still worth fetching, where kind is ``head``/``tail``/``full``.

    Two kinds of gap:
    - **Head**: stored range starts later than TARGET_START. Happens on
      first run (no data yet) or when the user manually trims history.
      Probed at most once per TARGET_START (``head_checked_to``): if the
      source's history simply begins later (``head_floor``), the range is
      permanently empty and re-fetching it every cycle is pure waste.
    - **Tail**: stored range ends before yesterday. Happens daily — every
      24h cycle picks up the latest bar. Checked at most once per
      ``target_end`` (``checked_until``): W1/MN1 trail by design while the
      current period forms, so without that memory every restart re-fetched
      the newest already-stored bar.
    Both are fetched in one daemon pass.
    """
    rng = hd.stored_range(symbol, tf)
    checked_until = _parse_iso(pair_state.get("checked_until"))
    head_checked_to = _parse_iso(pair_state.get("head_checked_to"))
    head_floor = _parse_iso(pair_state.get("head_floor"))
    if rng is None:
        # Nothing on disk. Full backfill — but at most one attempt per
        # target_end, so an instrument the source has no data for at all
        # costs one probe per day, not one per restart.
        if checked_until is not None and target_end <= checked_until:
            return []
        return [(TARGET_START, target_end, "full")]
    lo, hi = rng
    gaps: list[tuple[datetime, datetime, str]] = []
    # 1-day slack so we don't refetch when we're already within yesterday.
    if lo > TARGET_START + timedelta(days=1):
        head_done = (
            head_checked_to is not None
            and head_checked_to <= TARGET_START      # window didn't move earlier
            and head_floor is not None
            and lo <= head_floor + timedelta(days=1)  # head wasn't trimmed since
        )
        if not head_done:
            gaps.append((TARGET_START, lo, "head"))
    if hi + timedelta(days=1) < target_end and (
        checked_until is None or target_end > checked_until
    ):
        gaps.append((hi, target_end, "tail"))
    return gaps


def _fill_gap(symbol: str, tf: str, start: datetime, end: datetime) -> tuple[int, bool]:
    """Iterate the gap in TF-appropriate chunks, fetching + persisting each.
    Returns ``(bars_saved, ok)`` — ok is False when any chunk errored or the
    stop event interrupted, so the caller doesn't record the range as
    checked and the next cycle retries it. Empty fetches are ok=True: "the
    source has nothing here" is exactly what's worth remembering. Logs
    per-chunk so a multi-hour backfill is observable in the server log."""
    chunk_days = hd.BACKFILL_CHUNK_DAYS.get(tf, 30)
    cur = start
    saved = 0
    had_error = False
    while cur < end:
        if _stop_event.is_set():
            return saved, False
        chunk_end = min(cur + timedelta(days=chunk_days), end)
        try:
            df = ds.fetch_native(symbol, tf, cur, chunk_end,
                                 backoff_sec=ds.DAEMON_BACKOFF_SEC)
        except Exception as e:
            logger.warning("[%s/%s] fetch failed (%s → %s): %s",
                           symbol, tf, cur.date(), chunk_end.date(), e)
            had_error = True
            cur = chunk_end
            continue
        if df is None or df.empty:
            cur = chunk_end
            continue
        try:
            rows = hd.save_candles(symbol, tf, df)
        except Exception as e:
            logger.warning("[%s/%s] save failed (%s → %s): %s",
                           symbol, tf, cur.date(), chunk_end.date(), e)
            had_error = True
            cur = chunk_end
            continue
        saved += len(df)
        logger.info("[%s/%s] +%d bars (%s → %s, file=%d total)",
                    symbol, tf, len(df), cur.date(), chunk_end.date(), rows)
        cur = chunk_end
    return saved, not had_error


def _any_backtest_account_exists(session_factory=None) -> bool:
    """Cheap DB check: is there any user with at least one backtest account?
    No point hammering Dukascopy for ~5h of M1 backfill if nobody uses the
    feature yet. Once the first backtest account is created, the daemon
    starts filling on its next cycle.

    ``session_factory`` is injectable for tests; the daemon passes None to
    use the live ``SessionLocal``."""
    try:
        if session_factory is None:
            from .database import SessionLocal
            session_factory = SessionLocal
        from .models import Account
        db = session_factory()
        try:
            return db.query(Account).filter(Account.is_backtest.is_(True)).first() is not None
        finally:
            db.close()
    except Exception as e:
        # If the DB check itself fails, err on the side of running so we
        # don't permanently disable the daemon on a transient connection blip.
        logger.warning("Backtest-account presence check failed (%s); running anyway", e)
        return True


def _run_cycle() -> None:
    """One full pass over every ``(symbol, tf)`` pair."""
    if not _any_backtest_account_exists():
        logger.info("Historical refresh: no backtest accounts exist; skipping cycle")
        return
    symbols = list(ds.SUPPORTED_INSTRUMENTS.keys())
    logger.info("Historical refresh start: %d symbols × %d TFs",
                len(symbols), len(_TF_ORDER_COARSE_FIRST))
    started = datetime.now()
    state = _load_state()
    for tf in _TF_ORDER_COARSE_FIRST:
        for symbol in symbols:
            if _stop_event.is_set():
                return
            # Per-pair target_end: a multi-hour backfill can cross midnight,
            # and pairs processed after it should check the fresh day.
            target_end = _target_end()
            key = f"{symbol}/{tf}"
            raw = state.get(key)
            pair_state = dict(raw) if isinstance(raw, dict) else {}
            gaps = _gaps_for(symbol, tf, target_end, pair_state)
            dirty = False
            for (gap_start, gap_end, kind) in gaps:
                _, ok = _fill_gap(symbol, tf, gap_start, gap_end)
                if not ok:
                    continue  # errored/interrupted — leave the range eligible
                if kind in ("tail", "full"):
                    pair_state["checked_until"] = target_end.isoformat()
                if kind in ("head", "full"):
                    # Whatever lo the file has now IS the source's floor for
                    # this window — remember it so the dead range below it
                    # isn't re-probed every cycle.
                    rng_after = hd.stored_range(symbol, tf)
                    pair_state["head_checked_to"] = TARGET_START.isoformat()
                    pair_state["head_floor"] = (
                        rng_after[0].isoformat() if rng_after else None
                    )
                dirty = True
            if dirty:
                # Persist per pair, not per cycle: the initial backfill runs
                # for hours and a crash shouldn't forget finished pairs.
                state[key] = pair_state
                _save_state(state)
    elapsed = datetime.now() - started
    logger.info("Historical refresh complete in %s", elapsed)


def _loop() -> None:
    while not _stop_event.is_set():
        try:
            _run_cycle()
        except Exception:
            logger.exception("Historical refresh cycle crashed")
        _stop_event.wait(REFRESH_INTERVAL_SEC)


def _is_test_context() -> bool:
    """Skip the daemon under pytest — tests would otherwise spam Dukascopy
    and create rogue parquet files in the dev store."""
    return "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") is not None


def start_refresh_thread() -> None:
    """Start the daemon thread. No-op if disabled or already running."""
    global _thread
    if os.environ.get("HISTORICAL_REFRESH_DISABLED") == "1":
        logger.info("Historical refresh daemon disabled via env")
        return
    if _is_test_context():
        return
    if _thread is not None and _thread.is_alive():
        return
    _stop_event.clear()
    _thread = threading.Thread(
        target=_loop, name="historical-refresh", daemon=True,
    )
    _thread.start()
    logger.info("Historical refresh daemon started "
                "(target: %s → yesterday)", TARGET_START.date())


def stop_refresh_thread() -> None:
    """Tell the daemon to exit at the next stop check. Used by tests."""
    _stop_event.set()
    if _thread is not None:
        _thread.join(timeout=2)
