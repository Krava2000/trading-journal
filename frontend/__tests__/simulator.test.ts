import { findEventCandleIndex } from "@/lib/simulator";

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
