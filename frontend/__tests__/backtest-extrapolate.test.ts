/**
 * Tests for the time/x extrapolation helpers used by the drawing overlay.
 *
 * Both helpers route through the chart's native ``timeToCoordinate`` for
 * exact-bar times, and interpolate in pixel space between bracketing
 * candle pixels for off-bar times. Tests mock the surface area they
 * touch — a fake chart whose ``timeToCoordinate`` snaps to a known set
 * of bar timestamps + a linear pixel scale.
 */
import { extrapolateTimeForX, extrapolateXForTime } from "@/lib/backtest-chart-helpers";

// Legacy-style chart for the candles-less path. ``timeToCoordinate`` does
// linear interp inside [t0, t1] and returns null outside — mirrors the
// real lightweight-charts behavior closely enough for the math we test.
function makeChart(t0: number, t1: number, x0: number, x1: number) {
  const ts = {
    getVisibleRange: () => ({ from: t0, to: t1 }),
    timeToCoordinate: (time: number | { valueOf(): number }) => {
      const n = Number(time);
      if (n === t0) return x0;
      if (n === t1) return x1;
      if (n < t0 || n > t1) return null;
      const ratio = (n - t0) / (t1 - t0);
      return x0 + (x1 - x0) * ratio;
    },
    coordinateToTime: (x: number) => {
      if (x < x0 || x > x1) return null;
      const ratio = (x - x0) / (x1 - x0);
      return t0 + (t1 - t0) * ratio;
    },
  };
  return { timeScale: () => ts } as unknown as Parameters<typeof extrapolateXForTime>[0];
}

// Bar-grid chart for the candles-aware path. ``timeToCoordinate`` snaps:
// returns a pixel for an exact bar time, null otherwise. The barSpacing
// is constant in pixel space regardless of wall-clock gaps between bars,
// matching how lightweight-charts compresses weekends / holidays.
function makeGapChart(opts: {
  candleTimes: number[];
  barSpacingPx: number;
  firstBarX: number;
}) {
  const { candleTimes, barSpacingPx, firstBarX } = opts;
  const idxByTime = new Map<number, number>(candleTimes.map((t, i) => [t, i]));
  const ts = {
    getVisibleRange: () => ({
      from: candleTimes[0],
      to: candleTimes[candleTimes.length - 1],
    }),
    timeToCoordinate: (time: number | { valueOf(): number }) => {
      const idx = idxByTime.get(Number(time));
      return idx == null ? null : firstBarX + idx * barSpacingPx;
    },
    coordinateToTime: () => null,
  };
  return {
    chart: { timeScale: () => ts } as unknown as Parameters<typeof extrapolateXForTime>[0],
    candles: candleTimes.map((t) => ({ time: t })),
  };
}

describe("extrapolateXForTime — legacy time-space (no candles)", () => {
  const chart = makeChart(1000, 2000, 100, 500);

  it("returns the in-range coordinate via the chart's native call", () => {
    expect(extrapolateXForTime(chart, 1500)).toBeCloseTo(300, 5);
  });

  it("returns null outside the visible window when no candles are supplied", () => {
    // Without ``candles`` the helper can't extrapolate — the chart's own
    // ``timeToCoordinate`` returns null and there's nothing else to fall
    // back on. Callers can pass candles to get a coordinate anyway.
    expect(extrapolateXForTime(chart, 500)).toBe(null);
    expect(extrapolateXForTime(chart, 3000)).toBe(null);
  });
});

describe("extrapolateXForTime — candle-aware (gap-aware pixel interp)", () => {
  // Five bars: 0..3 evenly spaced (60 s), then a 48 h "weekend" gap.
  const { chart, candles } = makeGapChart({
    candleTimes: [1000, 1060, 1120, 1180, 1240 + 172800],
    barSpacingPx: 20,
    firstBarX: 100,
  });

  it("snaps an exact pre-gap bar via the chart's native call", () => {
    expect(extrapolateXForTime(chart, 1180, candles)).toBeCloseTo(160, 5);
  });

  it("snaps an exact post-gap bar to one bar-width past the pre-gap one", () => {
    expect(extrapolateXForTime(chart, 1240 + 172800, candles)).toBeCloseTo(180, 5);
  });

  it("interpolates a mid-bar time in pixel space", () => {
    // 30 s into bar 1 → halfway between bars 1 and 2's pixels.
    expect(extrapolateXForTime(chart, 1090, candles)).toBeCloseTo(130, 5);
  });

  it("a mid-GAP time (a Saturday) lands BETWEEN the pre-gap and post-gap pixels, not 48 h to the right", () => {
    // The real weekend-gap bug. Saturday timestamp = halfway through the
    // 2-day gap. ``timeToCoordinate`` returns null (not an actual bar);
    // the helper brackets it between bars 3 and 4 — adjacent in pixel
    // space (one bar-width apart) — and interpolates the fraction.
    const mid = (1180 + (1240 + 172800)) / 2;
    const x = extrapolateXForTime(chart, mid, candles);
    // Between bar 3 (160) and bar 4 (180) → halfway = 170.
    expect(x).toBeCloseTo(170, 5);
  });

  it("extrapolates left of the first bar using the first-pair slope", () => {
    // 30 s before bar 0 → fractional logical index ≈ -0.5 → pixel = 100 - 10 = 90.
    expect(extrapolateXForTime(chart, 970, candles)).toBeCloseTo(90, 5);
  });

  it("extrapolates right of the last bar using the last-pair slope", () => {
    // 60s past the last bar — the last pair's dt is 172800 (the gap),
    // so 60s past = (60/172800) * (180-160) bar-widths past 180.
    const dt = 172800;
    const expected = 180 + 60 / dt * 20;
    expect(extrapolateXForTime(chart, 1240 + 172800 + 60, candles)).toBeCloseTo(expected, 5);
  });
});

describe("extrapolateTimeForX — legacy time-space (no candles)", () => {
  const chart = makeChart(1000, 2000, 100, 500);

  it("returns the in-range time when pixel is within visible window", () => {
    expect(extrapolateTimeForX(chart, 300)).toBeCloseTo(1500, 5);
  });

  it("returns null when chart can't map the pixel and no candles provided", () => {
    expect(extrapolateTimeForX(chart, 0)).toBe(null);
    expect(extrapolateTimeForX(chart, 700)).toBe(null);
  });
});

describe("extrapolateTimeForX — candle-aware", () => {
  const { chart, candles } = makeGapChart({
    candleTimes: [1000, 1060, 1120, 1180, 1240 + 172800],
    barSpacingPx: 20,
    firstBarX: 100,
  });

  it("maps the pixel of the post-gap bar back to its UTC time", () => {
    expect(extrapolateTimeForX(chart, 180, candles)).toBeCloseTo(1240 + 172800, 5);
  });

  it("inverts a mid-bar pixel to a mid-bar time", () => {
    // x=130 → between bars 1 (120) and 2 (140) → halfway → 1060 + 30 = 1090.
    expect(extrapolateTimeForX(chart, 130, candles)).toBeCloseTo(1090, 5);
  });

  it("inverts a mid-gap pixel (between bars 3 and 4) to a mid-gap timestamp", () => {
    // x=170 → halfway between bars 3 (160) and 4 (180) → midpoint of the
    // 2-day gap in wall-clock time.
    expect(extrapolateTimeForX(chart, 170, candles)).toBeCloseTo((1180 + (1240 + 172800)) / 2, 5);
  });
});

describe("round-trip", () => {
  const { chart, candles } = makeGapChart({
    candleTimes: [1000, 1060, 1120, 1180, 1240 + 172800],
    barSpacingPx: 20,
    firstBarX: 100,
  });

  it("round-trips an exact-bar time", () => {
    const t = 1120;
    const x = extrapolateXForTime(chart, t, candles);
    expect(x).not.toBeNull();
    expect(extrapolateTimeForX(chart, x as number, candles)).toBeCloseTo(t, 5);
  });

  it("round-trips a mid-bar time", () => {
    const t = 1090;
    const x = extrapolateXForTime(chart, t, candles);
    expect(x).not.toBeNull();
    expect(extrapolateTimeForX(chart, x as number, candles)).toBeCloseTo(t, 5);
  });

  it("round-trips a mid-gap time", () => {
    const t = (1180 + (1240 + 172800)) / 2;
    const x = extrapolateXForTime(chart, t, candles);
    expect(x).not.toBeNull();
    expect(extrapolateTimeForX(chart, x as number, candles)).toBeCloseTo(t, 5);
  });
});
