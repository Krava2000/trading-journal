"""Background daemon that keeps the Backtest candle store current.

On boot it identifies any gap between what's on disk and the target window
[``TARGET_START_YEAR``-01-01, yesterday], fetches the missing bars from
Dukascopy in chunks, and saves them via ``historical_data.save_candles``.
After the full cycle it sleeps ``REFRESH_INTERVAL_SEC`` (24h) and repeats —
that's the daily "add today's bars" loop.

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

import logging
import os
import sys
import threading
from datetime import datetime, timedelta, timezone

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


def _gaps_for(symbol: str, tf: str) -> list[tuple[datetime, datetime]]:
    """Return ranges in ``[TARGET_START, yesterday]`` not yet on disk.

    Two kinds of gap:
    - **Head**: stored range starts later than TARGET_START. Happens on
      first run (no data yet) or when the user manually trims history.
    - **Tail**: stored range ends before yesterday. Happens daily — every
      24h cycle picks up the latest bar.
    Both are fetched in one daemon pass.
    """
    target_end = _target_end()
    rng = hd.stored_range(symbol, tf)
    if rng is None:
        return [(TARGET_START, target_end)]
    lo, hi = rng
    gaps: list[tuple[datetime, datetime]] = []
    # 1-day slack so we don't refetch when we're already within yesterday.
    if lo > TARGET_START + timedelta(days=1):
        gaps.append((TARGET_START, lo))
    if hi + timedelta(days=1) < target_end:
        gaps.append((hi, target_end))
    return gaps


def _fill_gap(symbol: str, tf: str, start: datetime, end: datetime) -> int:
    """Iterate the gap in TF-appropriate chunks, fetching + persisting each.
    Returns total bars saved. Logs per-chunk so a multi-hour backfill is
    observable in the server log."""
    chunk_days = hd.BACKFILL_CHUNK_DAYS.get(tf, 30)
    cur = start
    saved = 0
    while cur < end:
        if _stop_event.is_set():
            return saved
        chunk_end = min(cur + timedelta(days=chunk_days), end)
        try:
            df = ds.fetch_native(symbol, tf, cur, chunk_end)
        except Exception as e:
            logger.warning("[%s/%s] fetch failed (%s → %s): %s",
                           symbol, tf, cur.date(), chunk_end.date(), e)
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
            cur = chunk_end
            continue
        saved += len(df)
        logger.info("[%s/%s] +%d bars (%s → %s, file=%d total)",
                    symbol, tf, len(df), cur.date(), chunk_end.date(), rows)
        cur = chunk_end
    return saved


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
    for tf in _TF_ORDER_COARSE_FIRST:
        for symbol in symbols:
            if _stop_event.is_set():
                return
            gaps = _gaps_for(symbol, tf)
            for (gap_start, gap_end) in gaps:
                _fill_gap(symbol, tf, gap_start, gap_end)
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
