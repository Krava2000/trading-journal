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
 * Convert a UNIX timestamp to a pixel x-coordinate on the chart.
 *
 * We deliberately use linear interpolation against the visible range
 * rather than ``ts.timeToCoordinate(time)`` directly. ``timeToCoordinate``
 * snaps to whole bars: a drawing whose stored time falls between two bars
 * (perfectly valid during a smooth drag) returns null, and rendering
 * silently drops the anchor. Linear interp also gives sub-bar precision so
 * a continuously-dragged shape moves continuously instead of stepping by
 * one bar at a time.
 *
 * Falls back to the native call only when the visible range is missing
 * (initial paint before chart is sized).
 */
export function extrapolateXForTime(chart: IChartApi, time: number): number | null {
  const ts = chart.timeScale();
  const vRange = ts.getVisibleRange();
  if (!vRange) return ts.timeToCoordinate(time as never);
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
 * Inverse of {@link extrapolateXForTime}: pixel x → UNIX timestamp.
 *
 * Always linear-interpolates rather than calling ``coordinateToTime``.
 * The native function snaps to the bar nearest the pixel, which makes
 * fine-grained horizontal drag visibly jerky (the cursor moves smoothly
 * but the "time" stays fixed until it crosses a bar boundary, then jumps
 * one full bar). Linear interp produces a continuous time and the
 * drawing tracks the cursor pixel-by-pixel.
 */
export function extrapolateTimeForX(chart: IChartApi, x: number): number | null {
  const ts = chart.timeScale();
  const vRange = ts.getVisibleRange();
  if (!vRange) {
    const direct = ts.coordinateToTime(x);
    return direct == null ? null : Number(direct);
  }
  const t0 = Number(vRange.from);
  const t1 = Number(vRange.to);
  const x0 = ts.timeToCoordinate(vRange.from);
  const x1 = ts.timeToCoordinate(vRange.to);
  if (x0 == null || x1 == null || x1 === x0) return null;
  const ratio = (x - x0) / (x1 - x0);
  return t0 + (t1 - t0) * ratio;
}
