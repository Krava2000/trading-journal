import {
  findEventCandleIndex,
  minTimeframe,
  tfIndex,
  TF_ORDER,
  planBacktestChunks,
} from "@/lib/simulator";

const at = (...times: number[]) => times.map((t) => ({ time: t }));

describe("findEventCandleIndex", () => {
  it("returns the candle whose timestamp matches the event exactly", () => {
    const candles = at(100, 200, 300, 400);
    expect(findEventCandleIndex(candles, 200)).toBe(1);
    expect(findEventCandleIndex(candles, 400)).toBe(3);
  });

  it("returns the candle that contains an event between candle starts", () => {
    // Event at 250 falls inside the candle that started at 200 (M1-style).
    const candles = at(100, 200, 300, 400);
    expect(findEventCandleIndex(candles, 250)).toBe(1);
    expect(findEventCandleIndex(candles, 199)).toBe(0);
  });

  it("returns -1 when the event predates every candle", () => {
    const candles = at(100, 200, 300);
    expect(findEventCandleIndex(candles, 50)).toBe(-1);
  });

  it("returns the last index when the event is past every candle", () => {
    const candles = at(100, 200, 300);
    expect(findEventCandleIndex(candles, 999)).toBe(2);
  });

  it("returns -1 for an empty candles array", () => {
    expect(findEventCandleIndex([], 100)).toBe(-1);
  });
});

describe("minTimeframe", () => {
  const HOUR = 60 * 60 * 1000;
  const DAY = 24 * HOUR;

  it.each([
    [30 * 60 * 1000, "M1"],   // 30 min scalp
    [HOUR,           "M1"],   // 1h
    [2 * HOUR - 1,   "M1"],   // just under 2h
    [2 * HOUR,       "M5"],   // exactly 2h crosses into M5
    [3 * HOUR,       "M5"],
    [5 * HOUR,       "M15"],
    [11 * HOUR,      "M15"],
    [12 * HOUR,      "H1"],
    [DAY,            "H1"],
    [3 * DAY,        "H1"],
    [7 * DAY - 1,    "H1"],   // just under one week
    [7 * DAY,        "H4"],   // one week and beyond
    [30 * DAY,       "H4"],
  ])("returns the right minimum TF for %ims", (ms, expected) => {
    expect(minTimeframe(ms)).toBe(expected);
  });

  it("never picks D1 — D1 is opt-in only", () => {
    // No reasonable trade duration should force D1 as the minimum;
    // it's available in the dropdown above H4 by convention.
    for (const ms of [HOUR, DAY, 30 * DAY, 365 * DAY]) {
      expect(minTimeframe(ms)).not.toBe("D1");
    }
  });
});

describe("tfIndex / TF_ORDER", () => {
  it("orders TFs from finest to coarsest", () => {
    expect(TF_ORDER).toEqual(["M1", "M5", "M15", "H1", "H4", "D1", "W1", "MN1"]);
  });

  it("returns ascending indices for coarser TFs", () => {
    expect(tfIndex("M1")).toBeLessThan(tfIndex("M5"));
    expect(tfIndex("M5")).toBeLessThan(tfIndex("M15"));
    expect(tfIndex("M15")).toBeLessThan(tfIndex("H1"));
    expect(tfIndex("H1")).toBeLessThan(tfIndex("H4"));
    expect(tfIndex("H4")).toBeLessThan(tfIndex("D1"));
  });
});

describe("planBacktestChunks", () => {
  // CHUNK_MONTHS = 3 → chunks step from each calendar-month-start to the
  // 1st of the month 3 months later. The first chunk's ``from`` is the raw
  // input; every interior chunk lands on a quarter boundary.

  it("non-chunked timeframe returns a single chunk verbatim", () => {
    const out = planBacktestChunks("2020-01-01T00:00:00.000Z", "2025-01-01T00:00:00.000Z", "H1");
    expect(out).toEqual([
      { from: "2020-01-01T00:00:00.000Z", to: "2025-01-01T00:00:00.000Z" },
    ]);
  });

  it("aligned 5-year M1 window produces exactly 20 quarter-aligned chunks", () => {
    const out = planBacktestChunks(
      "2020-01-01T00:00:00.000Z",
      "2025-01-01T00:00:00.000Z",
      "M1",
    );
    expect(out).toHaveLength(20);
    expect(out[0]).toEqual({
      from: "2020-01-01T00:00:00.000Z",
      to: "2020-04-01T00:00:00.000Z",
    });
    expect(out[1]).toEqual({
      from: "2020-04-01T00:00:00.000Z",
      to: "2020-07-01T00:00:00.000Z",
    });
    expect(out[out.length - 1]).toEqual({
      from: "2024-10-01T00:00:00.000Z",
      to: "2025-01-01T00:00:00.000Z",
    });
  });

  it("non-aligned start: only the first chunk's ``from`` is non-quarter; rest snap to month-1", () => {
    const out = planBacktestChunks(
      "2020-01-15T00:00:00.000Z",
      "2020-09-01T00:00:00.000Z",
      "M5",
    );
    expect(out).toEqual([
      { from: "2020-01-15T00:00:00.000Z", to: "2020-04-01T00:00:00.000Z" },
      { from: "2020-04-01T00:00:00.000Z", to: "2020-07-01T00:00:00.000Z" },
      { from: "2020-07-01T00:00:00.000Z", to: "2020-09-01T00:00:00.000Z" },
    ]);
  });

  it("adjacent windows reuse interior chunk keys (cache-reuse claim)", () => {
    // Both windows differ only in their start day; the two interior chunks
    // should share identical {from, to} pairs so TanStack Query reuses them.
    const a = planBacktestChunks(
      "2020-01-15T00:00:00.000Z",
      "2020-09-01T00:00:00.000Z",
      "M1",
    );
    const b = planBacktestChunks(
      "2020-01-20T00:00:00.000Z",
      "2020-09-01T00:00:00.000Z",
      "M1",
    );
    expect(a.slice(1)).toEqual(b.slice(1));
  });

  it("sub-quarter window returns a single chunk", () => {
    const out = planBacktestChunks(
      "2020-01-15T00:00:00.000Z",
      "2020-02-10T00:00:00.000Z",
      "M15",
    );
    expect(out).toEqual([
      { from: "2020-01-15T00:00:00.000Z", to: "2020-02-10T00:00:00.000Z" },
    ]);
  });

  it("from === to falls back to a single (empty) chunk — backend will reject, not us", () => {
    const out = planBacktestChunks(
      "2020-01-01T00:00:00.000Z",
      "2020-01-01T00:00:00.000Z",
      "M1",
    );
    expect(out).toEqual([
      { from: "2020-01-01T00:00:00.000Z", to: "2020-01-01T00:00:00.000Z" },
    ]);
  });
});
