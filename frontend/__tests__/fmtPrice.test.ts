import { fmtPrice, fmtQty } from "@/lib/utils";

// Reproduces the calendar day-detail bug: a stored MT5 price like
// 30297.689999999995 (binary floating-point noise from a VWAP division)
// must render as the clean 30297.69, not the raw noisy double.
describe("fmtPrice — strips binary floating-point noise", () => {
  it("cleans the NAS100 entry price from the bug report", () => {
    expect(fmtPrice(30297.689999999995)).toBe("30297.69");
  });

  it("cleans the NAS100 exit price, keeping the real third decimal", () => {
    expect(fmtPrice(30311.245999999996)).toBe("30311.246");
  });

  it("leaves an already-clean price untouched (min 2 decimals)", () => {
    expect(fmtPrice(4478.57)).toBe("4478.57");
    expect(fmtPrice(4497.1)).toBe("4497.10");
  });

  it("preserves genuine forex precision", () => {
    expect(fmtPrice(1.23456)).toBe("1.23456");
  });

  it("returns an em dash for null/undefined", () => {
    expect(fmtPrice(null)).toBe("—");
    expect(fmtPrice(undefined)).toBe("—");
  });

  it("returns an em dash for NaN/Infinity instead of rendering them raw", () => {
    expect(fmtPrice(NaN)).toBe("—");
    expect(fmtPrice(Infinity)).toBe("—");
    expect(fmtPrice(-Infinity)).toBe("—");
  });

  it("renders sub-1e-7 crypto prices as decimals, never exponential", () => {
    expect(fmtPrice(0.0000001)).toBe("0.0000001");
    expect(fmtPrice(0.00000001)).toBe("0.00000001");
  });

  it("preserves an 8-decimal price on a high-value asset (no 12-sigfig clipping)", () => {
    expect(fmtPrice(67234.12345678)).toBe("67234.12345678");
  });
});

describe("fmtQty — strips noise, keeps natural decimals (no forced 2dp)", () => {
  it("cleans a noisy summed volume", () => {
    expect(fmtQty(0.8300000000000001)).toBe("0.83");
  });

  it("leaves whole and clean volumes as-is", () => {
    expect(fmtQty(2)).toBe("2");
    expect(fmtQty(20)).toBe("20");
    expect(fmtQty(0.5)).toBe("0.5");
    expect(fmtQty(3.32)).toBe("3.32");
  });

  it("returns an em dash for null/undefined/NaN/Infinity", () => {
    expect(fmtQty(null)).toBe("—");
    expect(fmtQty(NaN)).toBe("—");
    expect(fmtQty(Infinity)).toBe("—");
  });

  it("renders a sub-1e-7 quantity as a decimal, never exponential", () => {
    expect(fmtQty(0.0000001)).toBe("0.0000001");
  });
});
