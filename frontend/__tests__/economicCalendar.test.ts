import { lookupExplainer } from "@/lib/economicEventExplainers";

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
