import {
  computePnL,
  checkExit,
  checkLimitFill,
  aggregatePartialBar,
  computeEMA,
  computeSMA,
  loadSession,
  saveSession,
  clearSession,
  priceDigitsForSymbol,
  priceFormatForSymbol,
  type BacktestSession,
} from "@/lib/backtest";

describe("computePnL", () => {
  it("XAUUSD buy: 1 lot * 10 USD price move = $1000", () => {
    expect(computePnL("XAUUSD", "buy", 1850, 1860, 1)).toBeCloseTo(1000, 2);
  });

  it("XAUUSD sell: profit on price drop", () => {
    expect(computePnL("XAUUSD", "sell", 1860, 1850, 0.1)).toBeCloseTo(100, 2);
  });

  it("EURUSD buy: 1 lot * 100 pips = $1000", () => {
    expect(computePnL("EURUSD", "buy", 1.10, 1.11, 1)).toBeCloseTo(1000, 2);
  });

  it("BTCUSD buy: 1 lot per coin * $500 move = $500", () => {
    expect(computePnL("BTCUSD", "buy", 50000, 50500, 1)).toBeCloseTo(500, 2);
  });

  it("USDJPY sell: JPY P&L converted to USD via ~1/150", () => {
    // 100 pips on a sell from 150.00 → 149.00 on 0.1 lots
    // = (149 - 150) * -1 * 100_000 * 0.1 = 10_000 JPY ≈ $66.67
    const usd = computePnL("USDJPY", "sell", 150.0, 149.0, 0.1);
    expect(usd).toBeCloseTo(66.67, 1);
  });

  it("unknown symbol returns 0 — frontend never crashes on bad data", () => {
    expect(computePnL("UNKNOWN", "buy", 100, 110, 1)).toBe(0);
  });

  it("uses live rates when provided (overrides static fallback)", () => {
    // USDJPY: 100 pips buy from 150.00 → 151.00 on 0.1 lots
    // = (151 - 150) * 100_000 * 0.1 = 10_000 JPY.
    // Live rate: 1 USD = 140 JPY → 10_000 JPY = ~71.43 USD (vs static 1/150 = 66.67)
    const usd = computePnL("USDJPY", "buy", 150.0, 151.0, 0.1, { JPY: 140 });
    expect(usd).toBeCloseTo(71.43, 1);
  });

  it("falls back to static table when live rate missing for the quote currency", () => {
    const usd = computePnL("USDJPY", "buy", 150.0, 151.0, 0.1, { EUR: 0.92 });
    // No JPY rate provided → uses static 1/150
    expect(usd).toBeCloseTo(66.67, 1);
  });
});

describe("checkExit", () => {
  it("buy: TP hit when candle high reaches TP", () => {
    const r = checkExit("buy", { open: 1.10, high: 1.12, low: 1.09 }, undefined, 1.11);
    expect(r.hit).toBe("tp");
    expect(r.price).toBeCloseTo(1.11, 5);
  });

  it("buy: SL hit when candle low pierces SL", () => {
    const r = checkExit("buy", { open: 1.10, high: 1.105, low: 1.08 }, 1.09, undefined);
    expect(r.hit).toBe("sl");
    expect(r.price).toBeCloseTo(1.09, 5);
  });

  it("buy: SL takes priority over TP when both touched in one bar", () => {
    const r = checkExit("buy", { open: 1.10, high: 1.20, low: 1.05 }, 1.09, 1.15);
    expect(r.hit).toBe("sl");
  });

  it("sell: TP hit when candle low reaches TP", () => {
    const r = checkExit("sell", { open: 1.10, high: 1.11, low: 1.08 }, undefined, 1.09);
    expect(r.hit).toBe("tp");
    expect(r.price).toBeCloseTo(1.09, 5);
  });

  it("sell: SL hit when candle high pierces SL", () => {
    const r = checkExit("sell", { open: 1.10, high: 1.13, low: 1.09 }, 1.12, undefined);
    expect(r.hit).toBe("sl");
    expect(r.price).toBeCloseTo(1.12, 5);
  });

  it("buy: gap below SL fills at open, not SL", () => {
    // Candle opens at 1.05 with SL at 1.09 — fill at the worse price.
    const r = checkExit("buy", { open: 1.05, high: 1.06, low: 1.04 }, 1.09, undefined);
    expect(r.hit).toBe("sl");
    expect(r.price).toBeCloseTo(1.05, 5);
  });

  it("sell: gap above SL fills at open, not SL", () => {
    const r = checkExit("sell", { open: 1.15, high: 1.16, low: 1.14 }, 1.12, undefined);
    expect(r.hit).toBe("sl");
    expect(r.price).toBeCloseTo(1.15, 5);
  });

  it("no exit when neither level touched", () => {
    const r = checkExit("buy", { open: 1.10, high: 1.11, low: 1.09 }, 1.05, 1.15);
    expect(r.hit).toBe(null);
  });
});

describe("checkLimitFill", () => {
  it("buy limit fills at trigger when candle dips to it", () => {
    const fill = checkLimitFill("buy", { open: 1.12, high: 1.13, low: 1.10 }, 1.10);
    expect(fill).toBeCloseTo(1.10, 5);
  });

  it("buy limit fills at open when candle gapped below trigger", () => {
    const fill = checkLimitFill("buy", { open: 1.08, high: 1.09, low: 1.07 }, 1.10);
    expect(fill).toBeCloseTo(1.08, 5);
  });

  it("buy limit doesn't fill when candle stays above trigger", () => {
    const fill = checkLimitFill("buy", { open: 1.13, high: 1.14, low: 1.12 }, 1.10);
    expect(fill).toBe(null);
  });

  it("sell limit fills at trigger when candle rises to it", () => {
    const fill = checkLimitFill("sell", { open: 1.10, high: 1.15, low: 1.09 }, 1.15);
    expect(fill).toBeCloseTo(1.15, 5);
  });

  it("sell limit fills at open when candle gapped above trigger", () => {
    const fill = checkLimitFill("sell", { open: 1.18, high: 1.19, low: 1.17 }, 1.15);
    expect(fill).toBeCloseTo(1.18, 5);
  });

  it("sell limit doesn't fill when candle stays below trigger", () => {
    const fill = checkLimitFill("sell", { open: 1.10, high: 1.13, low: 1.09 }, 1.15);
    expect(fill).toBe(null);
  });
});

describe("aggregatePartialBar", () => {
  // M15 bars within the 13:00 H1: 13:00, 13:15, 13:30, 13:45.
  const m15 = [
    { time: 46800, open: 1.10, high: 1.11, low: 1.09, close: 1.105 }, // 13:00 → close 13:15
    { time: 47700, open: 1.105, high: 1.12, low: 1.10, close: 1.115 }, // 13:15 → close 13:30
    { time: 48600, open: 1.115, high: 1.13, low: 1.11, close: 1.125 }, // 13:30 → close 13:45
    { time: 49500, open: 1.125, high: 1.135, low: 1.12, close: 1.13 },  // 13:45 → close 14:00
  ];

  it("aggregates first M15 only when playhead is at 13:15", () => {
    const bar = aggregatePartialBar(m15, 46800, 47700);
    expect(bar).toEqual({ open: 1.10, high: 1.11, low: 1.09, close: 1.105 });
  });

  it("aggregates three M15 bars when playhead is at 13:45", () => {
    const bar = aggregatePartialBar(m15, 46800, 49500);
    expect(bar).toEqual({ open: 1.10, high: 1.13, low: 1.09, close: 1.125 });
  });

  it("returns null when no finer bar falls inside the partial range", () => {
    // playhead at the H1 open itself — no finer data yet.
    const bar = aggregatePartialBar(m15, 46800, 46800);
    expect(bar).toBe(null);
  });
});

describe("session storage", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("round-trips a position with a pending_close (retry payload)", () => {
    // Position has a stashed exit waiting to be saved. localStorage must
    // round-trip it intact — otherwise the user reloads the page and the
    // retry-on-next-advance behaviour silently breaks.
    const s: BacktestSession = {
      accountId: 99,
      symbol: "EURUSD",
      timeframe: "M5",
      periodStart: "",
      periodEnd: "",
      currentTime: 1735693200,
      openPositions: [
        {
          id: "p1",
          direction: "buy",
          entry_time: 1735689600,
          entry_price: 1.10,
          lots: 0.1,
          placed_at_time: 1735689000,
          pending_close: {
            exit_price: 1.105,
            close_time: 1735692000,
            reason: "hit_tp",
          },
        },
      ],
      pendingOrders: [],
      drawings: [],
      indicators: [],
    };
    saveSession(s);
    expect(loadSession(99)).toEqual(s);
  });

  it("round-trips a session with open and pending orders and drawings", () => {
    const s: BacktestSession = {
      accountId: 42,
      symbol: "XAUUSD",
      timeframe: "H1",
      periodStart: "2026-01-01T00:00:00Z",
      periodEnd: "2026-02-01T00:00:00Z",
      currentTime: 1735693200,
      openPositions: [
        {
          id: "abc",
          direction: "buy",
          entry_time: 1735689600,
          entry_price: 1850.5,
          lots: 0.1,
          sl: 1840,
          tp: 1860,
          placed_at_time: 1735686000,
        },
      ],
      pendingOrders: [
        {
          id: "lim1",
          direction: "buy",
          type: "limit",
          trigger_price: 1830,
          lots: 0.05,
          placed_at_time: 1735689600,
        },
      ],
      drawings: [
        {
          id: "draw1",
          type: "trendline",
          points: [
            { time: 1735689600, price: 1850 },
            { time: 1735693200, price: 1860 },
          ],
          color: "#3b82f6",
        },
      ],
      indicators: [
        {
          id: "ind1",
          type: "ema",
          period: 21,
          color: "#2962ff",
          enabled: true,
          thickness: 1.5,
        },
      ],
    };
    saveSession(s);
    const back = loadSession(42);
    expect(back).toEqual(s);
  });

  it("loadSession defaults drawings and indicators to [] for legacy sessions", () => {
    // Simulate an old payload saved before the drawings/indicators fields
    // existed — both must default to an empty array so consumers don't
    // have to null-check every access.
    const legacy = {
      accountId: 7,
      symbol: "EURUSD",
      timeframe: "M5",
      periodStart: "",
      periodEnd: "",
      currentTime: null,
      openPositions: [],
      pendingOrders: [],
    };
    window.localStorage.setItem(`backtest:7:state`, JSON.stringify(legacy));
    const back = loadSession(7);
    expect(back?.drawings).toEqual([]);
    expect(back?.indicators).toEqual([]);
  });

  it("returns null when nothing saved for that account", () => {
    expect(loadSession(99)).toBe(null);
  });

  it("clearSession removes only the matching account", () => {
    saveSession({
      accountId: 1, symbol: "EURUSD", timeframe: "M5",
      periodStart: "", periodEnd: "", currentTime: null,
      openPositions: [], pendingOrders: [],
    });
    saveSession({
      accountId: 2, symbol: "EURUSD", timeframe: "M5",
      periodStart: "", periodEnd: "", currentTime: null,
      openPositions: [], pendingOrders: [],
    });
    clearSession(1);
    expect(loadSession(1)).toBe(null);
    expect(loadSession(2)).not.toBe(null);
  });
});

describe("computeSMA", () => {
  it("returns nulls before the window is full, then rolling averages", () => {
    const closes = [1, 2, 3, 4, 5];
    expect(computeSMA(closes, 3)).toEqual([null, null, 2, 3, 4]);
  });

  it("handles empty input", () => {
    expect(computeSMA([], 5)).toEqual([]);
  });

  it("all-null if period > length", () => {
    expect(computeSMA([1, 2], 5)).toEqual([null, null]);
  });
});

describe("computeEMA", () => {
  it("seeds with SMA of first `period` closes, then exponentially smooths", () => {
    // EMA(3) over [1,2,3,4,5]: seed = (1+2+3)/3 = 2; k = 2/(3+1) = 0.5
    // bar 3: 4*0.5 + 2*0.5 = 3
    // bar 4: 5*0.5 + 3*0.5 = 4
    const out = computeEMA([1, 2, 3, 4, 5], 3);
    expect(out).toEqual([null, null, 2, 3, 4]);
  });

  it("returns all-null when fewer closes than period", () => {
    expect(computeEMA([1, 2], 5)).toEqual([null, null]);
  });
});

describe("priceDigitsForSymbol", () => {
  // Table-driven: one row per branch + a representative from each asset class.
  // Catches silent drift if someone adjusts a pipSize in INSTRUMENT_SPECS for
  // P&L reasons and accidentally changes display precision.
  it.each([
    // Forex non-JPY → 5 digits (pipette display)
    ["EURUSD", 5],
    ["GBPUSD", 5],
    ["AUDUSD", 5],
    ["USDCAD", 5],
    ["USDCHF", 5],
    ["EURGBP", 5],
    // JPY-quote forex → 3 digits
    ["USDJPY", 3],
    ["EURJPY", 3],
    ["GBPJPY", 3],
    ["CHFJPY", 3],
    // Metals
    ["XAUUSD", 2],
    ["XAGUSD", 3],
    // Crypto
    ["BTCUSD", 2],
    ["ETHUSD", 2],
    // Indices
    ["US500", 2],
    ["NAS100", 2],
    ["US30", 2],
    ["GER40", 2],
    // Unknown → safe forex default
    ["UNKNOWN", 5],
    ["", 5],
  ])("priceDigitsForSymbol(%s) === %i", (sym, expected) => {
    expect(priceDigitsForSymbol(sym)).toBe(expected);
  });
});

describe("priceFormatForSymbol", () => {
  it("pairs precision with matching minMove (EURUSD: 5 / 0.00001)", () => {
    expect(priceFormatForSymbol("EURUSD")).toEqual({
      type: "price",
      precision: 5,
      minMove: 0.00001,
    });
  });

  it("USDJPY: 3 / 0.001", () => {
    expect(priceFormatForSymbol("USDJPY")).toEqual({
      type: "price",
      precision: 3,
      minMove: 0.001,
    });
  });

  it("XAUUSD: 2 / 0.01", () => {
    expect(priceFormatForSymbol("XAUUSD")).toEqual({
      type: "price",
      precision: 2,
      minMove: 0.01,
    });
  });
});
