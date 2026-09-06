"""One-time backfill of the Backtest candle store.

Run once after deploying the Backtest feature to populate
``backend/historical_data/`` with N years of OHLCV across every supported
symbol and timeframe. After that, the daily refresh daemon (TODO) keeps
the store up-to-date and the ``/simulator/backtest-candles`` endpoint
serves from disk.

Usage::

    python -m backend.historical_backfill                 # all symbols, all TFs, 5y
    python -m backend.historical_backfill --years 3
    python -m backend.historical_backfill --symbols XAUUSD,EURUSD
    python -m backend.historical_backfill --tfs M15,H1,H4,D1

Strategy
--------
For each ``(symbol, timeframe)``, slice the requested window into chunks
sized to what Dukascopy comfortably delivers (see
``historical_data.BACKFILL_CHUNK_DAYS``) and fetch+persist sequentially.
The parquet store dedups on ``time``, so re-running the script is safe —
it'll only fetch chunks that aren't already on disk, plus the trailing
edge for any incomplete day.

Resumability
------------
After each chunk's fetch, we check the on-disk range; if the chunk's end
is already covered we skip the fetch. So a backfill that crashes
half-way through can simply be re-run.

Expected runtime
----------------
M1 over 5 years per symbol ≈ 260 chunks of 7 days × ~3s/chunk = ~13min.
× 26 symbols = ~5.5 hours for M1 alone. Other TFs total roughly another
hour. Plan accordingly. Use ``--symbols`` to bring up a subset first.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd

from . import dukascopy_service as ds
from . import historical_data as hd

logger = logging.getLogger(__name__)


def backfill_pair(symbol: str, tf: str, years: int) -> None:
    """Backfill one ``(symbol, tf)`` pair for the trailing ``years`` years.

    Skips chunks already covered on disk. Logs progress per chunk so a
    long-running backfill is observable in the terminal.
    """
    end = datetime.now(tz=timezone.utc).replace(microsecond=0)
    start = end - timedelta(days=365 * years)
    chunk_days = hd.BACKFILL_CHUNK_DAYS.get(tf, 30)

    on_disk = hd.stored_range(symbol, tf)
    on_disk_end = on_disk[1] if on_disk else None

    cur = start
    chunk_no = 0
    while cur < end:
        chunk_end = min(cur + timedelta(days=chunk_days), end)
        chunk_no += 1
        # Skip chunks whose end is already on disk — the dedup would no-op
        # the merge anyway, but skipping saves the Dukascopy round-trip.
        if on_disk_end is not None and chunk_end <= on_disk_end:
            logger.info("[%s/%s] chunk %d already covered (≤ %s), skip",
                        symbol, tf, chunk_no, on_disk_end.isoformat())
            cur = chunk_end
            continue
        try:
            df = ds.fetch_native(symbol, tf, cur, chunk_end,
                                 backoff_sec=ds.DAEMON_BACKOFF_SEC)
        except Exception as e:
            logger.warning("[%s/%s] chunk %d fetch failed: %s", symbol, tf, chunk_no, e)
            cur = chunk_end
            continue
        if df is None or df.empty:
            logger.info("[%s/%s] chunk %d empty (%s → %s)",
                        symbol, tf, chunk_no, cur.isoformat(), chunk_end.isoformat())
            cur = chunk_end
            continue
        rows = hd.save_candles(symbol, tf, df)
        logger.info("[%s/%s] chunk %d: +%d new bars (file now has %d)",
                    symbol, tf, chunk_no, len(df), rows)
        cur = chunk_end


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill backtest candle store from Dukascopy.")
    parser.add_argument("--symbols", default="all",
                        help="Comma-separated symbols (default: all supported)")
    parser.add_argument("--tfs", default="all",
                        help="Comma-separated TFs from M1,M5,M15,H1,H4,D1 (default: all)")
    parser.add_argument("--years", type=int, default=5,
                        help="History depth in years (default: 5)")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    all_symbols = list(ds.SUPPORTED_INSTRUMENTS.keys())
    symbols = all_symbols if args.symbols == "all" else [s.strip().upper() for s in args.symbols.split(",")]
    unknown = [s for s in symbols if s not in all_symbols]
    if unknown:
        logger.error("Unknown symbols: %s", unknown)
        return 1

    all_tfs = list(ds.SUPPORTED_TIMEFRAMES)
    tfs = all_tfs if args.tfs == "all" else [t.strip().upper() for t in args.tfs.split(",")]
    unknown_tf = [t for t in tfs if t not in all_tfs]
    if unknown_tf:
        logger.error("Unknown timeframes: %s", unknown_tf)
        return 1

    logger.info("Backfill plan: %d symbols × %d TFs × %d years",
                len(symbols), len(tfs), args.years)
    started = datetime.now()
    for symbol in symbols:
        for tf in tfs:
            backfill_pair(symbol, tf, args.years)
    elapsed = datetime.now() - started
    logger.info("Backfill complete in %s", elapsed)
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    sys.exit(main())
