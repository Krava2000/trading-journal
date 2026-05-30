/**
 * Backtest session state + per-instrument P&L math.
 *
 * Sessions live in `localStorage` keyed by the backtest account ID. Closed
 * trades are persisted via `POST /trades/` so the broker-style history table
 * survives reloads; open positions are pure client state until they hit
 * SL/TP or get manually closed.
 *
 * P&L is computed entirely on the client. The server stores whatever the
 * client sends — there's no truth-check, just dedup. Keeping a small lookup
 * table here (instead of asking the backend) means a fully offline replay
 * still produces correct numbers for the bar that just ticked over.
 */
import type { SimulatorTimeframe } from "./types";

/**
 * Native interval (seconds) per Dukascopy timeframe. Used to derive whether a
 * candle is "fully closed" relative to the playhead (close = time + interval),
 * and to step the playhead when the user clicks Next.
 */
export const TF_INTERVAL_SEC: Record<SimulatorTimeframe, number> = {
  M1: 60,
  M5: 5 * 60,
  M15: 15 * 60,
  H1: 60 * 60,
  H4: 4 * 60 * 60,
  D1: 24 * 60 * 60,
  W1: 7 * 24 * 60 * 60,
  // Calendar months are 28-31 days. We use a rounded ~30.44-day value so
  // playhead arithmetic doesn't drift across long backtests; the partial-bar
  // logic snaps to bar boundaries from the actual candle.time so this only
  // affects "is current bar fully closed?" comparisons — tolerable.
  MN1: 30 * 24 * 60 * 60 + 10 * 60 * 60,  // ≈ 30.44 days
};

interface OHLC { open: number; high: number; low: number; close: number }

/**
 * Build a partial-bar OHLC from a finer timeframe's already-revealed candles.
 *
 * Used when the user steps through fine candles and then switches to a coarser
 * TF — the candle that contains the playhead is only half-formed, and the
 * coarse TF's native OHLC would show data the user hasn't "lived through" yet.
 * Aggregating from the finer TF reflects the actual revealed price action.
 *
 * Returns null if the finer array has no candle inside the partial's range.
 */
export function aggregatePartialBar(
  finer: ReadonlyArray<{ time: number; open: number; high: number; low: number; close: number }>,
  partialStart: number,  // unix seconds — coarse candle's open time
  playhead: number,      // unix seconds — right edge of revealed timeline
): OHLC | null {
  let open: number | null = null;
  let close = 0;
  let high = -Infinity;
  let low = Infinity;
  // Binary-search the first candle with time >= partialStart instead of
  // scanning from index 0. ``finer`` is sorted ascending (backend guarantee),
  // and for M1 data it can hold tens of thousands of bars while the partial
  // window spans only one coarse bar — the from-zero scan was pure waste on
  // every (un-memoized) render, e.g. while dragging an SL/TP line.
  let lo = 0;
  let hi = finer.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (finer[mid].time < partialStart) lo = mid + 1;
    else hi = mid;
  }
  for (let i = lo; i < finer.length; i++) {
    const c = finer[i];
    if (c.time >= playhead) break;
    if (open == null) open = c.open;
    close = c.close;
    if (c.high > high) high = c.high;
    if (c.low < low) low = c.low;
  }
  if (open == null) return null;
  return { open, high, low, close };
}

export interface OpenPosition {
  id: string;
  direction: "buy" | "sell";
  entry_time: number;        // unix seconds — open time of the candle the fill happened on
  entry_price: number;
  lots: number;
  sl?: number;
  tp?: number;
  placed_at_time: number;     // open time of the candle the user clicked Place on — used for Prev-candle rewind
  // Set when an exit was triggered (SL/TP hit, or manual close) but the
  // ``POST /trades/`` save failed. The exit price + time + reason are
  // stashed here so the next ``advance`` retries the same save before
  // re-running checkExit against new bars — otherwise the bar that
  // actually breached SL/TP is forgotten and the position drifts.
  pending_close?: {
    exit_price: number;
    close_time: number;       // unix seconds
    reason: "hit_tp" | "hit_sl" | "manual_other";
  };
}

export type OrderType = "market" | "limit";

/** Minimal chart-side payload for a closed trade — the chart needs only
 *  entry/exit times + prices + a win/loss flag to render arrows and the
 *  dashed connector. Times are unix seconds (UTC) so they share the same
 *  scale as ``candle.time``. ``pnl`` drives the connector color (green
 *  for profit, red for loss, neutral for flat). */
export interface ClosedTradeMark {
  id: string;
  direction: "buy" | "sell";
  entry_time: number;
  entry_price: number;
  exit_time: number;
  exit_price: number;
  pnl: number;
}

export interface PendingOrder {
  id: string;
  direction: "buy" | "sell";
  type: OrderType;            // "limit" only for now — market orders fill immediately and skip the pending list
  trigger_price: number;
  lots: number;
  sl?: number;
  tp?: number;
  placed_at_time: number;
}

/**
 * User-drawn chart annotation. Anchored to ``time`` (unix sec) + ``price``
 * so the drawing follows the same bar through TF switches — switching from
 * H1 to M15 doesn't move a trendline relative to the price action.
 *
 * ``points.length`` depends on type:
 *  - 1: horizontal, text
 *  - 2: trendline, rectangle, fib
 */
export interface DrawingPoint {
  time: number;
  price: number;
}

export type DrawingType =
  | "trendline"
  | "horizontal"
  | "rectangle"
  | "fib"
  | "text"
  | "volumeProfile";

/** Per-level config for a fibonacci retracement drawing. ``value`` is the
 * ratio (0..2.618), ``enabled`` controls whether the level renders, and
 * ``color`` is the line + label color. Stored per-drawing so the user can
 * customize each fib independently of the defaults. */
export interface FibLevelConfig {
  value: number;
  enabled: boolean;
  color: string;
}

/** Default fib levels — first 7 enabled, extensions (1.272+) disabled.
 * Colors loosely follow TradingView's defaults for visual familiarity.
 *
 * Frozen so a buggy renderer that mutates ``level.color`` in place can't
 * silently poison the shared default for every other uncustomized fib.
 * The dialog still always clones via ``.map(l => ({...l}))`` before
 * editing — this is belt-and-suspenders. */
export const FIB_LEVEL_DEFAULTS: ReadonlyArray<Readonly<FibLevelConfig>> = Object.freeze([
  Object.freeze({ value: 0,     enabled: true,  color: "#787b86" }),
  Object.freeze({ value: 0.236, enabled: true,  color: "#f23645" }),
  Object.freeze({ value: 0.382, enabled: true,  color: "#ff9800" }),
  Object.freeze({ value: 0.5,   enabled: true,  color: "#4caf50" }),
  Object.freeze({ value: 0.618, enabled: true,  color: "#089981" }),
  Object.freeze({ value: 0.786, enabled: true,  color: "#00bcd4" }),
  Object.freeze({ value: 1,     enabled: true,  color: "#787b86" }),
  Object.freeze({ value: 1.272, enabled: false, color: "#2962ff" }),
  Object.freeze({ value: 1.414, enabled: false, color: "#9c27b0" }),
  Object.freeze({ value: 1.618, enabled: false, color: "#e91e63" }),
  Object.freeze({ value: 2.618, enabled: false, color: "#795548" }),
]);

export interface Drawing {
  id: string;
  type: DrawingType;
  points: DrawingPoint[];
  color?: string;
  text?: string;
  /** Per-drawing fib levels override. Only meaningful for ``type: "fib"``.
   * When undefined, the renderer falls back to ``FIB_LEVEL_DEFAULTS``. */
  fibLevels?: FibLevelConfig[];
  /** Stroke width in CSS pixels for line / rectangle / horizontal / fib
   * (applied to every fib level). Undefined → renderer default (1.5). */
  thickness?: number;
  /** Font size in CSS pixels for ``type: "text"``. Undefined → 12. */
  fontSize?: number;
  /** Per-drawing volume-profile config — only meaningful for
   * ``type: "volumeProfile"``. Undefined → renderer uses defaults. */
  volumeProfile?: VolumeProfileConfig;
}

// ── Volume profile ───────────────────────────────────────────────────────────

/** Per-drawing settings for a fixed-range volume profile. Persisted in the
 * Drawing payload so toggling buy/sell split or moving Value Area boundary
 * sticks across reloads. */
export interface VolumeProfileConfig {
  /** Number of horizontal price buckets (rows in the histogram). */
  rows: number;
  /** Fraction of total volume that defines the Value Area (e.g. 0.7 = 70%). */
  valueAreaPct: number;
  /** Show the buy/sell color split inside each row. False = single color bars. */
  showBuySellSplit: boolean;
  /** Width of the histogram relative to the range rectangle's width (0..1). */
  widthPct: number;
}

export const VOLUME_PROFILE_DEFAULTS: Readonly<VolumeProfileConfig> = Object.freeze({
  rows: 50,
  valueAreaPct: 0.7,
  showBuySellSplit: true,
  widthPct: 0.35,
});

export const VOLUME_PROFILE_ROW_MIN = 10;
export const VOLUME_PROFILE_ROW_MAX = 200;

/** One row of a computed volume profile. ``price`` is the row's MID-price;
 * ``priceLow``/``priceHigh`` are the row's bucket bounds. ``buy``/``sell`` are
 * the volume attributed to bullish/bearish candles (close>=open vs close<open)
 * for that bucket. ``total`` = buy + sell. */
export interface VolumeProfileRow {
  priceLow: number;
  priceHigh: number;
  price: number;
  buy: number;
  sell: number;
  total: number;
}

export interface VolumeProfileResult {
  rows: VolumeProfileRow[];
  /** Index into ``rows`` of the bucket carrying max volume (Point of Control). */
  pocIndex: number;
  /** Index of the lowest-price row in the Value Area. */
  valLowIndex: number;
  /** Index of the highest-price row in the Value Area. */
  valHighIndex: number;
  /** Max(row.total) across all rows — for normalizing the histogram width. */
  maxRowVolume: number;
  /** Sum of all volume in the range — useful for debugging / display. */
  totalVolume: number;
  /** Inclusive price bounds of the histogram (min low / max high in range). */
  priceLow: number;
  priceHigh: number;
}

/** Compute a fixed-range volume profile from OHLCV candles.
 *
 * Algorithm:
 *  1. Filter candles whose open-time falls within [timeStart, timeEnd]
 *     (inclusive on both ends — matches the visual range the user drew).
 *  2. Find priceLow = min(candle.low), priceHigh = max(candle.high) across
 *     the filtered range. Slice that range into ``rows`` equal-height buckets.
 *  3. For each candle, distribute its ``volume`` uniformly across the
 *     buckets that overlap [candle.low, candle.high]. Each bucket receives
 *     ``volume * (overlap / candle_range)``. If the candle is a doji
 *     (high == low), the whole volume goes into the single bucket that
 *     contains that price.
 *  4. Buy/sell split: a candle's whole volume is attributed to ``buy`` if
 *     close >= open, else ``sell``. This is the standard approximation
 *     (TradingView's "Up/Down Volume" split on single-source data).
 *  5. POC = argmax(row.total). Value Area expands outward from the POC,
 *     each step picking whichever adjacent row (above or below the current
 *     band) carries more volume, until the band's cumulative volume crosses
 *     ``valueAreaPct * totalVolume``.
 *
 * Returns empty rows + zero indices when no candles in range or rows < 1.
 */
export function computeVolumeProfile(
  candles: ReadonlyArray<{ time: number; open: number; high: number; low: number; close: number; volume: number }>,
  timeStart: number,
  timeEnd: number,
  rows: number,
  valueAreaPct: number = 0.7,
  // Hook for future "use tick-count when volume == 0" fallback. Not wired up
  // for MVP — keeping the signature stable means we can add it without
  // touching call sites.
): VolumeProfileResult {
  const empty: VolumeProfileResult = {
    rows: [],
    pocIndex: 0,
    valLowIndex: 0,
    valHighIndex: 0,
    maxRowVolume: 0,
    totalVolume: 0,
    priceLow: 0,
    priceHigh: 0,
  };
  const tLo = Math.min(timeStart, timeEnd);
  const tHi = Math.max(timeStart, timeEnd);
  if (rows < 1 || tHi <= tLo) return empty;
  // Find price bounds and inrange candles in one pass.
  let priceLow = Infinity;
  let priceHigh = -Infinity;
  const inRange: Array<{ low: number; high: number; volume: number; bullish: boolean }> = [];
  for (const c of candles) {
    if (c.time < tLo || c.time > tHi) continue;
    if (c.low < priceLow) priceLow = c.low;
    if (c.high > priceHigh) priceHigh = c.high;
    inRange.push({
      low: c.low,
      high: c.high,
      volume: c.volume,
      bullish: c.close >= c.open,
    });
  }
  if (inRange.length === 0 || !Number.isFinite(priceLow) || !Number.isFinite(priceHigh)) {
    return empty;
  }
  // Degenerate (all flat) — collapse to one bucket.
  if (priceHigh === priceLow) {
    let buy = 0;
    let sell = 0;
    for (const c of inRange) {
      if (c.bullish) buy += c.volume;
      else sell += c.volume;
    }
    const total = buy + sell;
    return {
      rows: [{ priceLow, priceHigh, price: priceLow, buy, sell, total }],
      pocIndex: 0,
      valLowIndex: 0,
      valHighIndex: 0,
      maxRowVolume: total,
      totalVolume: total,
      priceLow,
      priceHigh,
    };
  }
  const bucketHeight = (priceHigh - priceLow) / rows;
  const bucketsBuy = new Array<number>(rows).fill(0);
  const bucketsSell = new Array<number>(rows).fill(0);
  for (const c of inRange) {
    const candleRange = c.high - c.low;
    // Doji-style bar — pin all volume to the bucket containing the price.
    if (candleRange <= 0) {
      const idx = Math.min(rows - 1, Math.max(0, Math.floor((c.low - priceLow) / bucketHeight)));
      if (c.bullish) bucketsBuy[idx] += c.volume;
      else bucketsSell[idx] += c.volume;
      continue;
    }
    // Find bucket index span this candle touches.
    const loIdx = Math.max(0, Math.floor((c.low - priceLow) / bucketHeight));
    const hiIdx = Math.min(rows - 1, Math.floor((c.high - priceLow) / bucketHeight));
    for (let i = loIdx; i <= hiIdx; i++) {
      const bLo = priceLow + i * bucketHeight;
      const bHi = bLo + bucketHeight;
      const overlap = Math.min(c.high, bHi) - Math.max(c.low, bLo);
      if (overlap <= 0) continue;
      const share = c.volume * (overlap / candleRange);
      if (c.bullish) bucketsBuy[i] += share;
      else bucketsSell[i] += share;
    }
  }
  const out: VolumeProfileRow[] = new Array(rows);
  let pocIdx = 0;
  let maxRowVolume = 0;
  let totalVolume = 0;
  for (let i = 0; i < rows; i++) {
    const bLo = priceLow + i * bucketHeight;
    const bHi = bLo + bucketHeight;
    const buy = bucketsBuy[i];
    const sell = bucketsSell[i];
    const total = buy + sell;
    out[i] = { priceLow: bLo, priceHigh: bHi, price: (bLo + bHi) / 2, buy, sell, total };
    if (total > maxRowVolume) {
      maxRowVolume = total;
      pocIdx = i;
    }
    totalVolume += total;
  }
  return {
    rows: out,
    pocIndex: pocIdx,
    ...computeValueArea(out, pocIdx, totalVolume, valueAreaPct),
    maxRowVolume,
    totalVolume,
    priceLow,
    priceHigh,
  };
}

/** Expand a Value Area band outward from the POC: each step picks the
 * denser of the two adjacent rows (or extends to the only available side
 * at the band's edge) and adds it to the band. Stops once cumulative
 * volume crosses ``valueAreaPct * totalVolume``. The TradingView/Sierra
 * convention is "next-two-rows on the denser side"; we use the simpler
 * "next-one-row" form here which matches most volume-profile libraries
 * and is visually indistinguishable at typical row counts. */
function computeValueArea(
  rows: ReadonlyArray<VolumeProfileRow>,
  pocIndex: number,
  totalVolume: number,
  valueAreaPct: number,
): { valLowIndex: number; valHighIndex: number } {
  if (rows.length === 0) return { valLowIndex: 0, valHighIndex: 0 };
  const target = totalVolume * valueAreaPct;
  let low = pocIndex;
  let high = pocIndex;
  let acc = rows[pocIndex].total;
  while (acc < target && (low > 0 || high < rows.length - 1)) {
    const above = high < rows.length - 1 ? rows[high + 1].total : -1;
    const below = low > 0 ? rows[low - 1].total : -1;
    if (above < 0 && below < 0) break;
    if (above >= below) {
      high++;
      acc += rows[high].total;
    } else {
      low--;
      acc += rows[low].total;
    }
  }
  return { valLowIndex: low, valHighIndex: high };
}

/** Discrete thickness options the settings dialog exposes. Stored as
 * floats so the renderer can use them directly without a lookup table. */
export const DRAWING_THICKNESS_OPTIONS = [1, 1.5, 2, 3, 4] as const;
export const DEFAULT_DRAWING_THICKNESS = 1.5;

/** Discrete font-size options for the text label dialog. */
export const TEXT_FONT_SIZE_OPTIONS = [10, 12, 14, 16, 20, 24, 32] as const;
export const DEFAULT_TEXT_FONT_SIZE = 12;

// ── Indicators ───────────────────────────────────────────────────────────────

export type IndicatorType = "ema" | "sma";

export interface Indicator {
  id: string;
  type: IndicatorType;
  /** Length in bars on the current timeframe — matches TradingView semantics.
   * Switching TFs recomputes against the new candles (the indicator does not
   * track a time-equivalent length). */
  period: number;
  color: string;
  /** Whether the indicator renders on the chart. Toggled by the dialog
   * checkbox; kept as a field (not separate state) so the on/off flip
   * persists with the rest of the indicator's config. */
  enabled: boolean;
  thickness?: number;
}

export const DEFAULT_INDICATOR_PERIOD = 14;
export const INDICATOR_PERIOD_MIN = 1;
export const INDICATOR_PERIOD_MAX = 500;

// A palette of contrasting colors so newly-added indicators don't all
// start the same color. The chart's drawing palette is reused — same
// look, fewer distinct constants to keep in sync.
export const INDICATOR_DEFAULT_COLORS = [
  "#2962ff", // blue
  "#ff9800", // orange
  "#089981", // teal
  "#e91e63", // pink
  "#9c27b0", // purple
  "#00bcd4", // cyan
  "#ffc107", // amber
] as const;

/** Simple moving average over candle closes.
 *
 * For each index i ≥ period-1, returns the mean of closes[i-period+1..i].
 * Indices before period-1 are null (no full window yet). Returns ``[]`` for
 * an empty input. ``period`` is clamped to ≥ 1 by the caller via the
 * dialog's input validation. */
export function computeSMA(closes: ReadonlyArray<number>, period: number): Array<number | null> {
  const out: Array<number | null> = new Array(closes.length).fill(null);
  if (closes.length === 0 || period < 1) return out;
  let sum = 0;
  for (let i = 0; i < closes.length; i++) {
    sum += closes[i];
    if (i >= period) sum -= closes[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

/** Exponential moving average. Seeded with the SMA of the first ``period``
 * closes so the line matches what TradingView shows. Indices before
 * period-1 are null. */
export function computeEMA(closes: ReadonlyArray<number>, period: number): Array<number | null> {
  const out: Array<number | null> = new Array(closes.length).fill(null);
  if (closes.length === 0 || period < 1) return out;
  if (closes.length < period) return out;
  // Seed with SMA of the first ``period`` closes.
  let prev = 0;
  for (let i = 0; i < period; i++) prev += closes[i];
  prev /= period;
  out[period - 1] = prev;
  const k = 2 / (period + 1);
  for (let i = period; i < closes.length; i++) {
    prev = closes[i] * k + prev * (1 - k);
    out[i] = prev;
  }
  return out;
}

export interface BacktestSession {
  accountId: number;
  symbol: string;
  timeframe: SimulatorTimeframe;
  periodStart: string;        // ISO 8601
  periodEnd: string;
  // Time-anchored playhead. Storing the timestamp (not the candle index) keeps
  // the playhead correct when the user switches timeframes mid-backtest — a
  // March-15 04:00 anchor on H1 maps to the right D1/M1 candle without
  // manual recalculation.
  currentTime: number | null;
  openPositions: OpenPosition[];
  pendingOrders: PendingOrder[];
  // User drawings (trendlines, fib, etc.). Optional in the storage payload
  // for backward compatibility — old sessions saved without this field
  // load as ``undefined`` and ``loadSession`` defaults it to ``[]``.
  drawings?: Drawing[];
  // EMA/SMA overlays. Recomputed from the current TF's candles on the fly,
  // so we only persist their config (type/period/color/enabled/thickness).
  indicators?: Indicator[];
  // Set true when the account hit balance/equity ≤ 0 and the user picked
  // "Cancel" in the game-over dialog: trades are preserved but no further
  // trading is allowed until Reset. Persisted so a reload doesn't quietly
  // unlock the workspace.
  locked?: boolean;
}

/**
 * Contract size (in quote units per 1.0 lot) and pip size per instrument.
 *
 * P&L formula: `(exit - entry) * direction * contractSize * lots` for
 * USD-quote instruments. For JPY-quote pairs, the formula gives JPY P&L —
 * we divide by an approximate USDJPY rate (150) to express in USD.
 * This is an MVP simplification; a future revision can read live rates
 * from `/exchange-rates` for an exact figure.
 */
export const INSTRUMENT_SPECS: Record<
  string,
  { contractSize: number; pipSize: number; quote: "USD" | "JPY" | "EUR" | "GBP" | "CHF" | "AUD" | "CAD" }
> = {
  // Metals — 100 oz / 1.0 lot, pip = 0.01
  XAUUSD: { contractSize: 100, pipSize: 0.01, quote: "USD" },
  XAGUSD: { contractSize: 5000, pipSize: 0.001, quote: "USD" },
  // FX majors — 100k base units / 1.0 lot
  EURUSD: { contractSize: 100_000, pipSize: 0.0001, quote: "USD" },
  GBPUSD: { contractSize: 100_000, pipSize: 0.0001, quote: "USD" },
  USDJPY: { contractSize: 100_000, pipSize: 0.01, quote: "JPY" },
  AUDUSD: { contractSize: 100_000, pipSize: 0.0001, quote: "USD" },
  NZDUSD: { contractSize: 100_000, pipSize: 0.0001, quote: "USD" },
  USDCAD: { contractSize: 100_000, pipSize: 0.0001, quote: "CAD" },
  USDCHF: { contractSize: 100_000, pipSize: 0.0001, quote: "CHF" },
  // FX crosses — JPY quote uses pipSize 0.01
  EURJPY: { contractSize: 100_000, pipSize: 0.01, quote: "JPY" },
  GBPJPY: { contractSize: 100_000, pipSize: 0.01, quote: "JPY" },
  AUDJPY: { contractSize: 100_000, pipSize: 0.01, quote: "JPY" },
  NZDJPY: { contractSize: 100_000, pipSize: 0.01, quote: "JPY" },
  CADJPY: { contractSize: 100_000, pipSize: 0.01, quote: "JPY" },
  CHFJPY: { contractSize: 100_000, pipSize: 0.01, quote: "JPY" },
  EURGBP: { contractSize: 100_000, pipSize: 0.0001, quote: "GBP" },
  EURAUD: { contractSize: 100_000, pipSize: 0.0001, quote: "AUD" },
  EURCHF: { contractSize: 100_000, pipSize: 0.0001, quote: "CHF" },
  GBPCHF: { contractSize: 100_000, pipSize: 0.0001, quote: "CHF" },
  // Crypto — 1 coin / 1.0 lot
  BTCUSD: { contractSize: 1, pipSize: 1, quote: "USD" },
  ETHUSD: { contractSize: 1, pipSize: 0.1, quote: "USD" },
  // Indices — 1 index point per lot
  US500:  { contractSize: 1, pipSize: 0.1, quote: "USD" },
  NAS100: { contractSize: 1, pipSize: 0.1, quote: "USD" },
  US30:   { contractSize: 1, pipSize: 1, quote: "USD" },
  GER40:  { contractSize: 1, pipSize: 0.1, quote: "EUR" },
  EU50:   { contractSize: 1, pipSize: 0.1, quote: "EUR" },
};

// Static fallback used when live rates aren't available (loading, SSR, or
// /exchange-rates failed). Numbers reflect approximate ~2025 levels — good
// enough for ballpark P&L on a freshly-loaded page; real rates from the
// ``rates`` parameter take precedence and produce broker-correct numbers.
const QUOTE_TO_USD_FALLBACK: Record<string, number> = {
  USD: 1,
  JPY: 1 / 150,
  EUR: 1.08,
  GBP: 1.27,
  CHF: 1.12,
  AUD: 0.66,
  CAD: 0.73,
};

// Warn-once cache so unknown-instrument logs don't flood the console.
const _warnedUnknown = new Set<string>();

/**
 * Compute realised P&L in USD for a closed position.
 *
 * ``rates``: optional ``/exchange-rates`` response (``{EUR: 0.92, JPY: 150, …}`` —
 * each value is "currency per 1 USD"). When supplied, conversions use these
 * live rates; otherwise we fall back to the static table above. The static
 * fallback keeps the function pure for unit tests (no React Query dependency)
 * and lets the chart show *something* during the first paint before rates
 * resolve.
 */
export function computePnL(
  symbol: string,
  direction: "buy" | "sell",
  entry: number,
  exit: number,
  lots: number,
  rates?: Record<string, number> | null,
): number {
  const spec = INSTRUMENT_SPECS[symbol];
  if (!spec) {
    if (typeof console !== "undefined" && !_warnedUnknown.has(symbol)) {
      _warnedUnknown.add(symbol);
      console.warn(`[backtest] computePnL: unknown instrument ${symbol}, returning 0`);
    }
    return 0;
  }
  const sign = direction === "buy" ? 1 : -1;
  const grossInQuote = (exit - entry) * sign * spec.contractSize * lots;
  // ``rates[X]`` is X-per-USD; we want USD-per-X (reciprocal).
  const liveRate = rates && rates[spec.quote] && rates[spec.quote] > 0
    ? 1 / rates[spec.quote]
    : null;
  const quoteToUsd = liveRate ?? QUOTE_TO_USD_FALLBACK[spec.quote] ?? 1;
  return grossInQuote * quoteToUsd;
}

/**
 * Price-axis display digits for a symbol — derived from its pip size + quote
 * currency. Forex non-JPY uses 5 digits (pipettes), forex JPY uses 3, silver
 * (sub-cent pip) uses 3, and metals/indices/crypto with pip ≥ 0.1 use 2.
 * Unknown symbols default to 5 (safe for forex, the most common case where
 * the chart's default-2 looks broken).
 */
export function priceDigitsForSymbol(symbol: string): number {
  const spec = INSTRUMENT_SPECS[symbol];
  if (!spec) return 5;
  if (spec.pipSize === 0.0001) return 5;
  if (spec.pipSize === 0.01) return spec.quote === "JPY" ? 3 : 2;
  if (spec.pipSize === 0.001) return 3;
  // pipSize >= 0.1 → 2 digits (metals/indices/crypto). Covers every current
  // spec; the explicit final return handles future exotic pip values
  // (e.g. 0.05) by falling back to the unknown-symbol default.
  if (spec.pipSize >= 0.1) return 2;
  return 5;
}

/**
 * lightweight-charts ``priceFormat`` for the candle series. Pairs the digit
 * count with the matching ``minMove`` so the y-axis grid lines land on
 * sensible price increments (e.g. EURUSD ticks every 0.00001, not 0.01).
 */
export function priceFormatForSymbol(symbol: string): { type: "price"; precision: number; minMove: number } {
  const digits = priceDigitsForSymbol(symbol);
  return { type: "price", precision: digits, minMove: Math.pow(10, -digits) };
}

/**
 * Was the position closed during a candle?
 *
 * Buy positions hit SL when low ≤ SL and hit TP when high ≥ TP.
 * Sell positions are mirrored: SL when high ≥ SL, TP when low ≤ TP.
 *
 * Both touched in the same bar — conservative tie-break, SL wins. Real
 * brokers don't tell you the intra-bar order; assuming the loss happened
 * first matches real-world worst-case fills.
 *
 * Gap fills are honoured: if a buy's SL sits at 1.20 and the candle opens
 * at 1.15 (below SL), we fill at the open price, not at SL.
 */
export function checkExit(
  direction: "buy" | "sell",
  candle: { open: number; high: number; low: number },
  sl: number | undefined,
  tp: number | undefined,
): { hit: "sl" | "tp" | null; price: number } {
  if (direction === "buy") {
    const slHit = sl !== undefined && candle.low <= sl;
    const tpHit = tp !== undefined && candle.high >= tp;
    if (slHit && tpHit) {
      // SL takes priority on ambiguity.
      const fill = candle.open <= sl! ? candle.open : sl!;
      return { hit: "sl", price: fill };
    }
    if (slHit) return { hit: "sl", price: candle.open <= sl! ? candle.open : sl! };
    if (tpHit) return { hit: "tp", price: candle.open >= tp! ? candle.open : tp! };
    return { hit: null, price: 0 };
  } else {
    const slHit = sl !== undefined && candle.high >= sl;
    const tpHit = tp !== undefined && candle.low <= tp;
    if (slHit && tpHit) {
      const fill = candle.open >= sl! ? candle.open : sl!;
      return { hit: "sl", price: fill };
    }
    if (slHit) return { hit: "sl", price: candle.open >= sl! ? candle.open : sl! };
    if (tpHit) return { hit: "tp", price: candle.open <= tp! ? candle.open : tp! };
    return { hit: null, price: 0 };
  }
}

/**
 * Did a limit order get filled during this candle?
 *
 * Buy limit at P: fills when price drops to P (price <= P). If the candle
 * gapped open below P, fill at the open (better than P). Else fill at P.
 * Sell limit at P: mirrored — fills on price rising to P.
 *
 * Returns the fill price, or null if the trigger wasn't touched.
 */
export function checkLimitFill(
  direction: "buy" | "sell",
  candle: { open: number; high: number; low: number },
  triggerPrice: number,
): number | null {
  if (direction === "buy") {
    if (candle.open <= triggerPrice) return candle.open; // gap below trigger
    if (candle.low <= triggerPrice) return triggerPrice;
    return null;
  } else {
    if (candle.open >= triggerPrice) return candle.open; // gap above trigger
    if (candle.high >= triggerPrice) return triggerPrice;
    return null;
  }
}

const STORAGE_PREFIX = "backtest:";

function storageKey(accountId: number): string {
  return `${STORAGE_PREFIX}${accountId}:state`;
}

export function loadSession(accountId: number): BacktestSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(storageKey(accountId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as BacktestSession;
    // Older sessions don't have ``drawings`` / ``indicators`` fields — give
    // them empty arrays so consumers don't need to null-check everywhere.
    return {
      ...parsed,
      drawings: parsed.drawings ?? [],
      indicators: parsed.indicators ?? [],
    };
  } catch {
    return null;
  }
}

export function saveSession(session: BacktestSession): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(storageKey(session.accountId), JSON.stringify(session));
  } catch {
    // Quota exceeded — best-effort, no fallback.
  }
}

export function clearSession(accountId: number): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(storageKey(accountId));
  } catch {
    /* noop */
  }
}
