/**
 * Pure-math helpers used by the backtest chart's drawing overlay.
 *
 * Kept in a separate file (not in ``_chart.tsx``) so unit tests can import
 * them without dragging the ``lightweight-charts`` runtime in. We rely on
 * ``import type`` for ``IChartApi`` — the only reference is for the
 * function signature, which TypeScript erases at compile time.
 */
import type { IChartApi } from "lightweight-charts";

/**
 * Convert a UNIX timestamp to a pixel x-coordinate on the chart, falling
 * back to linear interpolation from the visible range when ``time`` is
 * outside the data window.
 *
 * lightweight-charts' native ``timeToCoordinate`` returns null off-screen.
 * That's correct for "is this bar visible?" but wrong for drawings, which
 * need a usable pixel even for anchors that have scrolled out of view —
 * otherwise the user's trendline disappears the moment they pan.
 */
export function extrapolateXForTime(chart: IChartApi, time: number): number | null {
  const ts = chart.timeScale();
  const direct = ts.timeToCoordinate(time as never);
  if (direct != null) return direct;
  const vRange = ts.getVisibleRange();
  if (!vRange) return null;
  const t0 = Number(vRange.from);
  const t1 = Number(vRange.to);
  if (t1 === t0) return null;
  const x0 = ts.timeToCoordinate(vRange.from);
  const x1 = ts.timeToCoordinate(vRange.to);
  if (x0 == null || x1 == null) return null;
  const ratio = (time - t0) / (t1 - t0);
  return x0 + (x1 - x0) * ratio;
}

/**
 * Inverse of {@link extrapolateXForTime}: pixel x → UNIX timestamp, with
 * extrapolation outside the visible range. Used by the click handler so
 * clicking in the whitespace past the last bar still anchors a drawing.
 */
export function extrapolateTimeForX(chart: IChartApi, x: number): number | null {
  const ts = chart.timeScale();
  const direct = ts.coordinateToTime(x);
  if (direct != null) return Number(direct);
  const vRange = ts.getVisibleRange();
  if (!vRange) return null;
  const t0 = Number(vRange.from);
  const t1 = Number(vRange.to);
  const x0 = ts.timeToCoordinate(vRange.from);
  const x1 = ts.timeToCoordinate(vRange.to);
  if (x0 == null || x1 == null || x1 === x0) return null;
  const ratio = (x - x0) / (x1 - x0);
  return t0 + (t1 - t0) * ratio;
}
