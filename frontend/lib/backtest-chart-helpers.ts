/**
 * Pure-math helpers used by the backtest chart's drawing overlay.
 *
 * Kept in a separate file (not in ``_chart.tsx``) so unit tests can import
 * them without dragging the ``lightweight-charts`` runtime in. We rely on
 * ``import type`` for ``IChartApi`` — the only reference is for the
 * function signature, which TypeScript erases at compile time.
 */
import type { IChartApi } from "lightweight-charts";

/** Minimal candle shape: only the timestamp matters for time↔pixel mapping. */
type CandleTime = { time: number };

/**
 * Convert a UNIX timestamp to a pixel x-coordinate on the chart.
 *
 * Strategy: for any time the chart can map directly, defer to its native
 * ``timeToCoordinate``. For mid-bar / mid-gap times that the chart snaps
 * to bars and refuses (returns null), bracket the time between two known
 * candle bars and linearly interpolate **in pixel space** between their
 * ``timeToCoordinate`` results.
 *
 * Why pixel-space and not logical-space: ``logicalToCoordinate`` is fed
 * by the chart's internal data series, which lags one paint behind a
 * fresh ``setData`` call (e.g. right after the user switches timeframe).
 * Mixing a freshly-recomputed logical index with the chart's stale logical
 * scale dragged drawings far to the left when the TF changed. By only
 * asking the chart "where did you draw THIS specific bar?" we always get
 * a coordinate from the same data series the user is looking at — once
 * the chart updates, the bracketing bars relocate together and the
 * interpolated point follows. Weekend / holiday gaps are handled the
 * same way: adjacent visible bars are one bar-width apart in pixel space
 * regardless of how much wall-clock time the gap covers.
 *
 * ``candles`` should be the exact array fed into ``series.setData`` (so
 * ``visible`` in our backtest workspace, not the full pre-context array).
 * Without it the function falls back to the chart's native call alone,
 * which is fine for series whose timestamps land on bars.
 */
export function extrapolateXForTime(
  chart: IChartApi,
  time: number,
  candles?: ReadonlyArray<CandleTime>,
): number | null {
  const ts = chart.timeScale();
  // Fast path — exact-bar times.
  const direct = ts.timeToCoordinate(time as never);
  if (direct != null) return direct;
  if (!candles || candles.length < 2) return null;

  const n = candles.length;

  // Before the first known bar — extrapolate using the first two bars'
  // pixel positions (one bar-width is the chart's natural scale).
  if (time <= candles[0].time) {
    const x0 = ts.timeToCoordinate(candles[0].time as never);
    const x1 = ts.timeToCoordinate(candles[1].time as never);
    if (x0 == null || x1 == null) return null;
    const dt = candles[1].time - candles[0].time;
    if (dt === 0) return x0;
    return x0 + (x1 - x0) * (time - candles[0].time) / dt;
  }
  // Past the last known bar — same idea using the trailing pair. Used
  // mainly when a drawing's anchor sits past the current playhead (the
  // partial bar isn't fully formed yet) or for ghost previews during a
  // drag.
  if (time >= candles[n - 1].time) {
    const x0 = ts.timeToCoordinate(candles[n - 2].time as never);
    const x1 = ts.timeToCoordinate(candles[n - 1].time as never);
    if (x0 == null || x1 == null) return null;
    const dt = candles[n - 1].time - candles[n - 2].time;
    if (dt === 0) return x1;
    return x1 + (x1 - x0) * (time - candles[n - 1].time) / dt;
  }

  // Binary search: largest i with candles[i].time <= time.
  let lo = 0;
  let hi = n - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (candles[mid].time <= time) lo = mid;
    else hi = mid - 1;
  }
  // Interpolate between candles[lo] and candles[lo+1] in pixel space.
  const x0 = ts.timeToCoordinate(candles[lo].time as never);
  const x1 = ts.timeToCoordinate(candles[lo + 1].time as never);
  if (x0 == null || x1 == null) return null;
  const dt = candles[lo + 1].time - candles[lo].time;
  if (dt === 0) return x0;
  return x0 + (x1 - x0) * (time - candles[lo].time) / dt;
}

/**
 * Inverse: pixel x → UNIX timestamp. Symmetric to {@link extrapolateXForTime}
 * — we ask the chart for the pixel positions of bracketing bars and
 * interpolate the time in wall-clock space between them. This keeps the
 * round-trip ``extrapolateTimeForX(extrapolateXForTime(t)) ≈ t`` stable
 * even mid-frame after a timeframe change.
 */
export function extrapolateTimeForX(
  chart: IChartApi,
  x: number,
  candles?: ReadonlyArray<CandleTime>,
): number | null {
  const ts = chart.timeScale();
  if (!candles || candles.length < 2) {
    // Fall back to the chart's native call — bar-snapping, gap-aware,
    // good enough when no candles are provided (legacy callers).
    const direct = ts.coordinateToTime(x);
    return direct == null ? null : Number(direct);
  }

  const n = candles.length;
  // Snapshot known pixel positions of the first and last bars. If either
  // is null the chart hasn't laid out yet — bail and let the next paint
  // try again.
  const xFirst = ts.timeToCoordinate(candles[0].time as never);
  const xLast = ts.timeToCoordinate(candles[n - 1].time as never);
  if (xFirst == null || xLast == null) return null;

  // Pre-data extrapolation.
  if (x <= xFirst) {
    const xNext = ts.timeToCoordinate(candles[1].time as never);
    if (xNext == null || xNext === xFirst) return candles[0].time;
    const dt = candles[1].time - candles[0].time;
    return candles[0].time + (x - xFirst) / (xNext - xFirst) * dt;
  }
  // Post-data extrapolation.
  if (x >= xLast) {
    const xPrev = ts.timeToCoordinate(candles[n - 2].time as never);
    if (xPrev == null || xLast === xPrev) return candles[n - 1].time;
    const dt = candles[n - 1].time - candles[n - 2].time;
    return candles[n - 1].time + (x - xLast) / (xLast - xPrev) * dt;
  }

  // Binary search over candle pixel positions to find the bracketing
  // pair. Pixels are monotonic with bar index, so standard bisection
  // works; ``ts.timeToCoordinate`` is a constant-time native call so the
  // ~log2(n) probes are cheap even for thousand-bar sessions.
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    const xMid = ts.timeToCoordinate(candles[mid].time as never);
    if (xMid == null) return null;
    if (xMid <= x) lo = mid;
    else hi = mid;
  }
  const xLo = ts.timeToCoordinate(candles[lo].time as never);
  const xHi = ts.timeToCoordinate(candles[hi].time as never);
  if (xLo == null || xHi == null) return null;
  if (xHi === xLo) return candles[lo].time;
  const dt = candles[hi].time - candles[lo].time;
  return candles[lo].time + (x - xLo) / (xHi - xLo) * dt;
}
