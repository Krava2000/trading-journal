import { parseFeedNumber } from "@/lib/economicCalendar";
import { lookupExplainer } from "@/lib/economicEventExplainers";
import { compareActual } from "@/lib/economicCalendar";

describe("parseFeedNumber", () => {
  it("parses units and percents", () => {
    expect(parseFeedNumber("190K")).toBe(190000);
    expect(parseFeedNumber("1.5M")).toBe(1500000);
    expect(parseFeedNumber("2.3%")).toBe(2.3);
    expect(parseFeedNumber("-8.6%")).toBe(-8.6);
    expect(parseFeedNumber("3.50")).toBe(3.5);
  });
  it("returns null for empty/non-numeric", () => {
    expect(parseFeedNumber("")).toBeNull();
    expect(parseFeedNumber(null)).toBeNull();
    expect(parseFeedNumber("Speech")).toBeNull();
  });
  it("does not misfire the M multiplier on compound strings", () => {
    expect(parseFeedNumber("2.5 m/m")).toBe(2.5);
  });
});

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
