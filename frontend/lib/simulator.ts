import { useQuery, useQueryClient } from "@tanstack/react-query";
import api from "./api";
import {
  CandlesResponse,
  ReplayResolveResult,
  SimulatorInstrument,
  SimulatorTimeframe,
} from "./types";

/** Smallest timeframe that's still useful for a trade of the given duration.
 *
 * A 1-week trade rendered as M1 would mean ~10k bars of barely-visible
 * candles — neither informative nor cheap to fetch. Thresholds tighten on
 * the short end (M1 reserved for genuinely fast scalps) and gradually
 * coarsen until multi-day swings are H4-only.
 *
 * Both ReplayModal (dropdown filter, default selection) and any future
 * Phase 2 simulator picker should funnel through this so the rules stay
 * in one place.
 */
export function minTimeframe(durationMs: number): SimulatorTimeframe {
  const hours = durationMs / 3_600_000;
  if (hours < 2)      return "M1";
  if (hours < 5)      return "M5";
  if (hours < 12)     return "M15";
  if (hours < 24 * 7) return "H1";
  return "H4";
}

/** TFs ordered finest → coarsest. Compare positions via ``indexOf``. */
export const TF_ORDER: SimulatorTimeframe[] = ["M1", "M5", "M15", "H1", "H4", "D1", "W1", "MN1"];

export function tfIndex(tf: SimulatorTimeframe): number {
  return TF_ORDER.indexOf(tf);
}


/** Index of the candle that *contains* an event timestamp.
 *
 * Used by both ReplayModal (to anchor the playback slider) and TradeChart
 * (to anchor the entry/exit markers and zone rectangles). Both must use
 * the same convention or they end up off-by-one against each other —
 * the slider lands on candle N while the entry arrow draws on N+1.
 *
 * Convention: the candle whose ``time`` is the *latest* still <= ``eventTime``.
 * For an M1 candle at 12:00:00, an event at 12:00:30 falls inside it — the
 * candle is "contained the entry", so it's the answer. Returns ``-1`` if
 * ``eventTime`` predates every candle in the array.
 *
 * Caller assumes ``candles`` is sorted ascending by ``time`` (which the
 * backend guarantees).
 */
export function findEventCandleIndex(
  candles: { time: number }[],
  eventTime: number,
): number {
  let idx = -1;
  for (let i = 0; i < candles.length; i++) {
    if (candles[i].time <= eventTime) idx = i;
    else break;
  }
  return idx;
}

// Simulator/Replay data is global to all users (same Dukascopy cache),
// so we don't prefix cache keys with student_id like other resources.
export const SIM_KEYS = {
  instruments: () => ["simulator", "instruments"],
  resolve: (symbol: string) => ["simulator", "resolve", symbol],
  candles: (symbol: string, tf: SimulatorTimeframe, from: string, to: string) => [
    "simulator",
    "candles",
    symbol,
    tf,
    from,
    to,
  ],
  // Backtest candles come from a different endpoint (disk-backed) so they
  // need their own cache namespace — otherwise a Replay fetch and a Backtest
  // fetch for the same window would collide and overwrite each other.
  backtestCandles: (symbol: string, tf: SimulatorTimeframe, from: string, to: string) => [
    "simulator",
    "backtest-candles",
    symbol,
    tf,
    from,
    to,
  ],
  // Per-chunk cache used by ``useBacktestCandles`` when it splits an M1
  // window into calendar-month sub-fetches. Keeping a distinct prefix from
  // ``backtestCandles`` avoids a footgun where a single-chunk outer fetch
  // and its only chunk share the same key — that'd let the inner
  // ``fetchQuery`` collide with the outer query that's currently calling it.
  backtestChunk: (symbol: string, tf: SimulatorTimeframe, from: string, to: string) => [
    "simulator",
    "backtest-chunk",
    symbol,
    tf,
    from,
    to,
  ],
};

export function useSimulatorInstruments(enabled = true) {
  return useQuery({
    queryKey: SIM_KEYS.instruments(),
    queryFn: () =>
      api.get<SimulatorInstrument[]>("/simulator/instruments").then((r) => r.data),
    staleTime: 1000 * 60 * 60, // hour — list is hard-coded server-side
    enabled,
  });
}

/** Ask the backend whether a given broker-side symbol can be replayed.
 * Frontend uses this to decide whether to render the Replay button at all,
 * so the call short-circuits with `enabled=false` when no symbol is supplied. */
export function useReplayResolve(symbol: string | null | undefined) {
  return useQuery({
    queryKey: SIM_KEYS.resolve(symbol ?? ""),
    queryFn: () =>
      api
        .get<ReplayResolveResult>("/simulator/resolve", { params: { symbol } })
        .then((r) => r.data),
    enabled: !!symbol,
    staleTime: Infinity, // mapping is deterministic and never changes
    retry: false,        // a 403 just means "no Pro" — don't burn retries on it
  });
}

/** ISO-8601 strings keep the cache key human-readable in devtools. The
 * backend tolerates timezone-naive datetimes (treats them as UTC). */
export function useSimulatorCandles(params: {
  symbol: string | null;
  timeframe: SimulatorTimeframe;
  from: string | null;
  to: string | null;
  enabled?: boolean;
}) {
  const { symbol, timeframe, from, to, enabled = true } = params;
  return useQuery({
    queryKey: SIM_KEYS.candles(symbol ?? "", timeframe, from ?? "", to ?? ""),
    queryFn: () =>
      api
        .get<CandlesResponse>("/simulator/candles", {
          params: { symbol, timeframe, from, to },
        })
        .then((r) => r.data),
    enabled: enabled && !!symbol && !!from && !!to,
    staleTime: 1000 * 60 * 5,
  });
}

/** Number of calendar months per chunk for intraday-TF backtest fetches.
 * Bigger chunks = fewer round-trips (less HTTP overhead, fewer parquet-open
 * costs on the backend); smaller chunks = more cache reuse across adjacent
 * windows + lower per-request payload. 3 months is a balance — keeps each
 * request well under Cloudflare's edge timeout even for M1 (~130k bars per
 * quarter) while cutting chunk count by 3x vs. monthly.
 *
 * Changing this value invalidates existing TanStack Query caches for
 * ``backtestChunk`` keys: chunks built with the old boundary won't be hit
 * by lookups built with the new boundary, so the first backtest after a
 * deploy refetches every chunk cold. Steady-state recovers after one pass. */
const CHUNK_MONTHS = 3;

/** Split a [from, to] window into ``CHUNK_MONTHS``-aligned sub-windows.
 *
 * Intraday TFs (M1/M5/M15) over wide windows produce enough rows that a
 * single response approaches Cloudflare's 100s edge timeout — even M5 over
 * 5 years is ~360k bars and ~20MB of JSON. Splitting along calendar
 * boundaries keeps each request small AND lets adjacent windows (e.g. user
 * nudges start by 1 day) reuse all interior chunks from cache — only the
 * partial edge chunks refetch.
 */
function splitByCalendarChunks(fromIso: string, toIso: string): Array<{ from: string; to: string }> {
  const start = new Date(fromIso);
  const end = new Date(toIso);
  if (!(start < end)) return [{ from: fromIso, to: toIso }];

  const chunks: Array<{ from: string; to: string }> = [];
  let cur = start;
  while (cur < end) {
    const nextChunkStart = new Date(Date.UTC(cur.getUTCFullYear(), cur.getUTCMonth() + CHUNK_MONTHS, 1));
    const chunkEnd = nextChunkStart < end ? nextChunkStart : end;
    chunks.push({ from: cur.toISOString(), to: chunkEnd.toISOString() });
    cur = chunkEnd;
  }
  return chunks;
}

/** Timeframes that get chunked. H1+ generates few enough bars per year that
 * a single request stays well under the edge timeout, so chunking them just
 * adds HTTP overhead without buying anything. */
const CHUNKED_TIMEFRAMES = new Set<SimulatorTimeframe>(["M1", "M5", "M15"]);

export function planBacktestChunks(
  from: string,
  to: string,
  timeframe: SimulatorTimeframe,
): Array<{ from: string; to: string }> {
  if (!CHUNKED_TIMEFRAMES.has(timeframe)) return [{ from, to }];
  return splitByCalendarChunks(from, to);
}

export type BacktestChunkProgress = { loaded: number; total: number };

/** Disk-backed candle fetch for the Backtest page. Unlike
 * ``useSimulatorCandles`` (which hits the capped Replay endpoint), this
 * goes against the parquet store, so M1 over a 5-year window is fair
 * game. Long ``staleTime`` because historical bars never change once
 * they're written.
 *
 * Intraday TFs (M1/M5/M15) fetch the window in calendar-month chunks (see
 * ``planBacktestChunks``) — a single wide-window request used to 504 at
 * Cloudflare's edge; chunked-and-merged stays under the per-request budget
 * and lets adjacent backtests reuse already-cached months. The outer query
 * still caches the merged result under the full-window key, so
 * ``computePartialBar`` (which reads finer-TF cache by the same window
 * key) keeps working unchanged. */
export function useBacktestCandles(params: {
  symbol: string | null;
  timeframe: SimulatorTimeframe;
  from: string | null;
  to: string | null;
  enabled?: boolean;
  /** Called after each chunk completes with cumulative progress. The
   * workspace uses this to render a "loading N of M" overlay. Fires once
   * with ``{loaded: total, total}`` even for single-chunk fetches so the
   * UI can hide the indicator on completion. */
  onChunkProgress?: (progress: BacktestChunkProgress) => void;
}) {
  const { symbol, timeframe, from, to, enabled = true, onChunkProgress } = params;
  const qc = useQueryClient();
  return useQuery({
    queryKey: SIM_KEYS.backtestCandles(symbol ?? "", timeframe, from ?? "", to ?? ""),
    queryFn: async ({ signal }) => {
      const chunks = planBacktestChunks(from!, to!, timeframe);
      // Fire an immediate "0 of N" so the user sees the chunk count the
      // moment the spinner appears — without this they'd stare at a bare
      // spinner for the full duration of chunk 1 (which is the slow one on
      // cold parquet reads), defeating most of the point of chunking.
      onChunkProgress?.({ loaded: 0, total: chunks.length });
      const results: CandlesResponse[] = [];
      for (let i = 0; i < chunks.length; i++) {
        if (signal.aborted) throw new DOMException("aborted", "AbortError");
        const c = chunks[i];
        // ``fetchQuery`` keeps each chunk under its own key so a neighbouring
        // window (different edges, same interior months) reuses these reads.
        // ``staleTime: Infinity`` on the inner call would be ideal but the
        // wrapper's 24h staleTime is enough; historical bars don't change.
        const data = await qc.fetchQuery({
          queryKey: SIM_KEYS.backtestChunk(symbol!, timeframe, c.from, c.to),
          queryFn: () =>
            api
              .get<CandlesResponse>("/simulator/backtest-candles", {
                params: { symbol, timeframe, from: c.from, to: c.to },
                signal,
              })
              .then((r) => r.data),
          staleTime: 1000 * 60 * 60 * 24,
        });
        results.push(data);
        onChunkProgress?.({ loaded: i + 1, total: chunks.length });
      }
      // Boundary candles (e.g. 2024-04-01T00:00:00 when chunk1 is Mar→Apr 1
      // and chunk2 is Apr 1→May) appear in BOTH adjacent chunks because the
      // backend's window filter is inclusive on both ends. lightweight-charts
      // asserts strict-ascending time order in setData, so we dedupe by
      // ``time`` here. Chunks are individually sorted and concatenated in
      // order, so a single-pass equal-to-previous check is sufficient.
      const merged: CandlesResponse["candles"] = [];
      let prevTime = Number.NEGATIVE_INFINITY;
      for (const r of results) {
        for (const c of r.candles) {
          if (c.time === prevTime) continue;
          merged.push(c);
          prevTime = c.time;
        }
      }
      return {
        symbol: results[0]?.symbol ?? symbol!,
        timeframe,
        candles: merged,
      } satisfies CandlesResponse;
    },
    enabled: enabled && !!symbol && !!from && !!to,
    staleTime: 1000 * 60 * 60 * 24, // 24h — historical bars are immutable
  });
}
