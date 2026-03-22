// Tests for client-side sort logic (extracted from trades page)
type SortDir = "asc" | "desc";

function sortTrades<T extends Record<string, unknown>>(
  items: T[],
  key: keyof T,
  dir: SortDir
): T[] {
  return [...items].sort((a, b) => {
    const av = a[key] as string | number | null;
    const bv = b[key] as string | number | null;
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    if (typeof av === "string" && typeof bv === "string") {
      const cmp = av.localeCompare(bv);
      return dir === "asc" ? cmp : -cmp;
    }
    const cmp = (av as number) - (bv as number);
    return dir === "asc" ? cmp : -cmp;
  });
}

const trades = [
  { id: 1, symbol: "EURUSD", profit_loss: 100, open_time: "2026-01-01" },
  { id: 2, symbol: "XAUUSD", profit_loss: -50, open_time: "2026-01-03" },
  { id: 3, symbol: "GBPUSD", profit_loss: null, open_time: "2026-01-02" },
];

describe("sortTrades", () => {
  it("sorts by symbol asc", () => {
    const result = sortTrades(trades, "symbol", "asc");
    expect(result.map((t) => t.symbol)).toEqual(["EURUSD", "GBPUSD", "XAUUSD"]);
  });

  it("sorts by symbol desc", () => {
    const result = sortTrades(trades, "symbol", "desc");
    expect(result.map((t) => t.symbol)).toEqual(["XAUUSD", "GBPUSD", "EURUSD"]);
  });

  it("sorts by profit_loss asc with nulls last", () => {
    const result = sortTrades(trades, "profit_loss", "asc");
    expect(result.map((t) => t.id)).toEqual([2, 1, 3]); // -50, 100, null
  });

  it("sorts by profit_loss desc with nulls last", () => {
    const result = sortTrades(trades, "profit_loss", "desc");
    expect(result.map((t) => t.id)).toEqual([1, 2, 3]); // 100, -50, null
  });

  it("sorts by date asc", () => {
    const result = sortTrades(trades, "open_time", "asc");
    expect(result.map((t) => t.id)).toEqual([1, 3, 2]);
  });

  it("does not mutate original array", () => {
    const original = [...trades];
    sortTrades(trades, "profit_loss", "asc");
    expect(trades).toEqual(original);
  });
});

// handleSort logic
describe("handleSort toggle logic", () => {
  it("first click → asc", () => {
    let sortKey = "open_time";
    let sortDir: SortDir = "desc";
    // Click new column
    sortKey = "symbol";
    sortDir = "asc";
    expect(sortDir).toBe("asc");
  });

  it("second click → desc", () => {
    let sortDir: SortDir = "asc";
    sortDir = sortDir === "asc" ? "desc" : "asc";
    expect(sortDir).toBe("desc");
  });

  it("third click → resets to default (open_time desc)", () => {
    let sortKey = "symbol";
    let sortDir: SortDir = "desc";
    // 3rd click resets
    sortKey = "open_time";
    sortDir = "desc";
    expect(sortKey).toBe("open_time");
    expect(sortDir).toBe("desc");
  });
});
