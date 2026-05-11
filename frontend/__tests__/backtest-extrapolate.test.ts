/**
 * Tests for the time/x extrapolation helpers used by the drawing overlay.
 *
 * These functions take a real ``IChartApi`` instance in production. Here we
 * mock just the surface area they touch (``timeScale``, ``getVisibleRange``,
 * ``timeToCoordinate``, ``coordinateToTime``) — enough to drive the math
 * without spinning up an actual chart.
 */
import { extrapolateTimeForX, extrapolateXForTime } from "@/lib/backtest-chart-helpers";

// Build a fake chart whose visible range is [t0, t1] mapped to pixel [x0, x1].
// ``timeToCoordinate`` returns null outside [t0, t1] — that's the precondition
// the extrapolators are designed to recover from.
function makeChart(t0: number, t1: number, x0: number, x1: number) {
  const ts = {
    getVisibleRange: () => ({ from: t0, to: t1 }),
    timeToCoordinate: (time: number | { valueOf(): number }) => {
      const n = Number(time);
      if (n === t0) return x0;
      if (n === t1) return x1;
      if (n < t0 || n > t1) return null;
      // Inside the range: linear interp (real charts use bar spacing but
      // a linear stub is fine for the tests — extrapolation logic is what
      // we're verifying, not the in-range case).
      const ratio = (n - t0) / (t1 - t0);
      return x0 + (x1 - x0) * ratio;
    },
    coordinateToTime: (x: number) => {
      if (x < x0 || x > x1) return null;
      const ratio = (x - x0) / (x1 - x0);
      return t0 + (t1 - t0) * ratio;
    },
  };
  // Cast through unknown — we're not implementing the full IChartApi.
  return { timeScale: () => ts } as unknown as Parameters<typeof extrapolateXForTime>[0];
}

describe("extrapolateXForTime", () => {
  const chart = makeChart(1000, 2000, 100, 500);

  it("returns the in-range coordinate when time is within visible window", () => {
    // Halfway through: t=1500 → x = 100 + 0.5*(500-100) = 300
    expect(extrapolateXForTime(chart, 1500)).toBeCloseTo(300, 5);
  });

  it("extrapolates left of the visible window", () => {
    // t=500 (500 before t0). Ratio (500-1000)/(2000-1000) = -0.5
    // x = 100 + -0.5 * (500-100) = -100
    expect(extrapolateXForTime(chart, 500)).toBeCloseTo(-100, 5);
  });

  it("extrapolates right of the visible window", () => {
    // t=3000. Ratio = (3000-1000)/1000 = 2.0
    // x = 100 + 2 * 400 = 900
    expect(extrapolateXForTime(chart, 3000)).toBeCloseTo(900, 5);
  });

  it("returns null when visible range is degenerate (t0 == t1)", () => {
    const degenerate = makeChart(1000, 1000, 100, 500);
    expect(extrapolateXForTime(degenerate, 2000)).toBe(null);
  });
});

describe("extrapolateTimeForX", () => {
  const chart = makeChart(1000, 2000, 100, 500);

  it("returns the in-range time when pixel is within visible window", () => {
    expect(extrapolateTimeForX(chart, 300)).toBeCloseTo(1500, 5);
  });

  it("extrapolates left of the visible window", () => {
    // x=0 → ratio = (0-100)/(500-100) = -0.25 → t = 1000 + -0.25 * 1000 = 750
    expect(extrapolateTimeForX(chart, 0)).toBeCloseTo(750, 5);
  });

  it("extrapolates right of the visible window", () => {
    // x=700 → ratio = (700-100)/400 = 1.5 → t = 1000 + 1.5 * 1000 = 2500
    expect(extrapolateTimeForX(chart, 700)).toBeCloseTo(2500, 5);
  });

  it("returns null when the visible-range edges share an x coordinate", () => {
    const degenerate = makeChart(1000, 2000, 200, 200);
    expect(extrapolateTimeForX(degenerate, 300)).toBe(null);
  });
});
