import { parseFeedNumber, asUtc, tzDayKey, tzTime, bucketEventsByDay } from "@/lib/economicCalendar";
import { lookupExplainer } from "@/lib/economicEventExplainers";
import { compareActual } from "@/lib/economicCalendar";
import type { EconomicEvent } from "@/lib/types";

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

  it("resolves leading release-stage qualifiers", () => {
    // "Flash GDP q/q" / "Prelim GDP q/q" should reach the GDP family entry.
    const gdp = lookupExplainer("GDP q/q", "ru")!;
    expect(lookupExplainer("Flash GDP q/q", "ru")?.what).toEqual(gdp.what);
    expect(lookupExplainer("Prelim GDP q/q", "ru")?.what).toEqual(gdp.what);
  });

  it("resolves country-prefixed national releases", () => {
    // "German Prelim CPI m/m" → strip country + qualifier + suffix → CPI.
    const cpi = lookupExplainer("CPI y/y", "ru")!;
    expect(lookupExplainer("German Prelim CPI m/m", "ru")?.what).toEqual(cpi.what);
    expect(lookupExplainer("French Flash Services PMI", "ru")).not.toBeNull();
  });

  it("prefers the more specific candidate over the generic root", () => {
    // "German Flash Manufacturing PMI" → strip country → "Flash Manufacturing
    // PMI" (a distinct key) must win over the further-stripped generic
    // "Manufacturing PMI". Guards the specificity ordering in candidateKeys.
    const flash = lookupExplainer("Flash Manufacturing PMI", "ru")!;
    const generic = lookupExplainer("Manufacturing PMI", "ru")!;
    expect(flash.what).not.toEqual(generic.what); // the two keys really differ
    expect(lookupExplainer("German Flash Manufacturing PMI", "ru")?.what).toEqual(flash.what);
    // An exact key beginning with a country word still resolves.
    expect(lookupExplainer("German ifo Business Climate", "ru")).not.toBeNull();
  });

  it("returns null for unknown events", () => {
    expect(lookupExplainer("Totally Unknown Indicator", "ru")).toBeNull();
  });
});

describe("asUtc", () => {
  it("appends Z to naive (offset-less) timestamps", () => {
    expect(asUtc("2026-06-05T12:30:00")).toBe("2026-06-05T12:30:00Z");
  });
  it("leaves offset/zone-bearing timestamps untouched", () => {
    expect(asUtc("2026-06-05T12:30:00Z")).toBe("2026-06-05T12:30:00Z");
    expect(asUtc("2026-06-05T12:30:00+00:00")).toBe("2026-06-05T12:30:00+00:00");
    expect(asUtc("2026-06-05T08:30:00-04:00")).toBe("2026-06-05T08:30:00-04:00");
  });
});

describe("tzDayKey / tzTime (DST-aware bucketing)", () => {
  it("buckets a naive UTC timestamp by the target zone, not browser-local", () => {
    // 02:30 UTC is still the previous calendar day in Los Angeles.
    expect(tzDayKey("2026-06-27T02:30:00", "America/Los_Angeles")).toBe("2026-06-26");
    expect(tzTime("2026-06-27T02:30:00", "America/Los_Angeles")).toBe("19:30");
  });
  it("applies DST: the same UTC instant shifts EST↔EDT", () => {
    expect(tzTime("2026-01-09T12:30:00Z", "America/New_York")).toBe("07:30"); // EST UTC-5
    expect(tzTime("2026-06-09T12:30:00Z", "America/New_York")).toBe("08:30"); // EDT UTC-4
  });
  it("crosses the date line per zone", () => {
    expect(tzDayKey("2026-06-10T02:00:00Z", "America/New_York")).toBe("2026-06-09");
    expect(tzDayKey("2026-06-10T02:00:00Z", "Asia/Tokyo")).toBe("2026-06-10");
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

describe("bucketEventsByDay", () => {
  const ev = (id: number, iso: string): EconomicEvent => ({
    id,
    title: `Event ${id}`,
    currency: "USD",
    impact: "high",
    event_time_utc: iso,
    actual: null,
    forecast: null,
    previous: null,
  });

  it("buckets by tz-local day: 23:30 UTC is the next day in Moscow (UTC+3)", () => {
    const events = [ev(1, "2026-07-01T23:30:00Z"), ev(2, "2026-07-01T12:00:00Z")];

    const utc = bucketEventsByDay(events, "UTC");
    expect(utc.get("2026-07-01")?.map((e) => e.id)).toEqual([2, 1]);
    expect(utc.get("2026-07-02")).toBeUndefined();

    const msk = bucketEventsByDay(events, "Europe/Moscow");
    expect(msk.get("2026-07-01")?.map((e) => e.id)).toEqual([2]);
    expect(msk.get("2026-07-02")?.map((e) => e.id)).toEqual([1]);
  });

  it("sorts each bucket by event time ascending", () => {
    const events = [
      ev(1, "2026-07-01T15:00:00Z"),
      ev(2, "2026-07-01T08:30:00Z"),
      ev(3, "2026-07-01T12:00:00Z"),
    ];
    const m = bucketEventsByDay(events, "UTC");
    expect(m.get("2026-07-01")?.map((e) => e.id)).toEqual([2, 3, 1]);
  });

  it("treats naive timestamps (dev SQLite) as UTC", () => {
    // No trailing Z — must still parse as UTC via asUtc, not browser-local.
    const m = bucketEventsByDay([ev(1, "2026-07-01T23:30:00")], "Europe/Moscow");
    expect(m.get("2026-07-02")?.map((e) => e.id)).toEqual([1]);
  });

  it("returns an empty map for empty input", () => {
    expect(bucketEventsByDay([], "UTC").size).toBe(0);
  });
});
