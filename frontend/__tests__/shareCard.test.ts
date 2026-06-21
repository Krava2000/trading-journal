import {
  computeR, computePricePct, formatR, formatPct, canShareTrade,
  shareFileName, loadSharePrefs, saveSharePrefs, DEFAULT_SHARE_PREFS,
} from "@/lib/shareCard";
import type { Trade } from "@/lib/types";

const base: Trade = {
  id: 1, account_id: 1, account_timezone: "UTC", symbol: "XAUUSD",
  direction: "buy", status: "closed", entry_price: 1985.2, exit_price: 2001.3,
  stop_loss: 1979.0, take_profit: null, lots: 0.5, currency: "USD",
  profit_loss: 312.4, profit_loss_pips: null, commission: 0, swap: 0,
  net_pnl: 312.4, mfe: null, open_time: "2026-06-19T14:31:00Z",
  close_time: "2026-06-19T14:36:00Z", notes: null, setup: null, emotion: null,
  mt5_ticket: null, created_at: "", session: null, is_missed: false,
  missed_distance: null, missed_entry_zone: null, missed_outcome: null,
  tags: [], confluences: [], images: [],
};

describe("computeR", () => {
  it("buy: reward/risk", () => {
    expect(computeR(base)).toBeCloseTo((2001.3 - 1985.2) / (1985.2 - 1979.0), 2);
  });
  it("sell: direction-aware", () => {
    expect(computeR({ ...base, direction: "sell", entry_price: 100, exit_price: 90, stop_loss: 105 }))
      .toBeCloseTo((100 - 90) / (105 - 100), 2);
  });
  it("null without SL", () => {
    expect(computeR({ ...base, stop_loss: null })).toBeNull();
  });
  it("null when risk is zero", () => {
    expect(computeR({ ...base, stop_loss: 1985.2 })).toBeNull();
  });
});

describe("computePricePct", () => {
  it("buy move percent", () => {
    expect(computePricePct(base)).toBeCloseTo(((2001.3 - 1985.2) / 1985.2) * 100, 4);
  });
  it("null without exit", () => {
    expect(computePricePct({ ...base, exit_price: null })).toBeNull();
  });
});

describe("formatR / formatPct", () => {
  it("formats with sign", () => {
    expect(formatR(2.59)).toBe("+2.6R");
    expect(formatR(-1)).toBe("-1.0R");
    expect(formatPct(0.811)).toBe("+0.81%");
    expect(formatPct(-1.2)).toBe("-1.20%");
  });
});

describe("canShareTrade", () => {
  it("true for saved closed trade with result", () => {
    expect(canShareTrade(base)).toBe(true);
  });
  it("false for null / new / open / no exit / no result", () => {
    expect(canShareTrade(null)).toBe(false);
    expect(canShareTrade({ ...base, id: 0 } as Trade)).toBe(false);
    expect(canShareTrade({ ...base, status: "open" })).toBe(false);
    expect(canShareTrade({ ...base, exit_price: null })).toBe(false);
    expect(canShareTrade({ ...base, net_pnl: null, profit_loss: null })).toBe(false);
  });
});

describe("shareFileName", () => {
  it("symbol + date + suffix", () => {
    expect(shareFileName("XAUUSD", "2026-06-19T14:36:00Z")).toBe("XAUUSD_2026-06-19_dnevniktrade.png");
  });
  it("strips unsafe chars, handles null date", () => {
    expect(shareFileName("GER40.cash!", null)).toBe("GER40.cash_trade_dnevniktrade.png");
  });
});

describe("prefs persistence", () => {
  beforeEach(() => window.localStorage.clear());
  it("defaults when empty", () => {
    expect(loadSharePrefs()).toEqual(DEFAULT_SHARE_PREFS);
  });
  it("round-trips and merges missing keys", () => {
    saveSharePrefs({ ...DEFAULT_SHARE_PREFS, amount: false });
    expect(loadSharePrefs().amount).toBe(false);
    window.localStorage.setItem("shareCardPrefs", JSON.stringify({ lots: false }));
    const loaded = loadSharePrefs();
    expect(loaded.lots).toBe(false);
    expect(loaded.date).toBe(true);
  });
});
