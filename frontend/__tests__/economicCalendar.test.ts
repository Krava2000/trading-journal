import { lookupExplainer } from "@/lib/economicEventExplainers";
import { compareActual } from "@/lib/economicCalendar";

describe("lookupExplainer", () => {
  it("finds an exact match (RU)", () => {
    const e = lookupExplainer("Non-Farm Employment Change", "ru");
    expect(e).not.toBeNull();
    expect(e!.what.length).toBeGreaterThan(10);
  });

  it("falls back by family across frequency suffixes", () => {
    // "CPI m/m" and "CPI y/y" share the CPI-family explainer.
    const mm = lookupExplainer("CPI m/m", "ru");
    const yy = lookupExplainer("CPI y/y", "ru");
    expect(mm).not.toBeNull();
    expect(yy).not.toBeNull();
    expect(mm!.what).toEqual(yy!.what);
  });

  it("returns null for unknown events", () => {
    expect(lookupExplainer("Totally Unknown Indicator", "ru")).toBeNull();
  });
});

describe("compareActual", () => {
  it("greens when actual beats forecast numerically", () => {
    expect(compareActual("190K", "180K")).toBe("up");
    expect(compareActual("1%", "0.7%")).toBe("up");
  });
  it("reds when actual misses forecast", () => {
    expect(compareActual("4.0%", "4.1%")).toBe("down");
  });
  it("neutral when equal or non-numeric or empty", () => {
    expect(compareActual("2.1%", "2.1%")).toBe("neutral");
    expect(compareActual(null, "1%")).toBe("neutral");
    expect(compareActual("Speech", "")).toBe("neutral");
  });
});
