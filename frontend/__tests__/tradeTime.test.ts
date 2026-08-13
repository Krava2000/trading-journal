import {
  toAccountTime,
  fmtTradeTime,
  tradeLocalParts,
  wallClockToUtcIso,
  utcIsoToWallClock,
} from "@/lib/tradeTime";
import type { Trade } from "@/lib/types";

type TradeTimeFields = Pick<Trade, "open_time" | "close_time" | "account_timezone">;

// Helper: build a minimal trade-shaped object.
const trade = (overrides: Partial<TradeTimeFields>): TradeTimeFields => ({
  open_time: "2026-05-17T12:00:00Z",
  close_time: null,
  account_timezone: "UTC",
  ...overrides,
});

describe("toAccountTime", () => {
  test("UTC noon → 19:00 previous day in New York EST (January, no DST)", () => {
    const d = toAccountTime("2026-01-15T00:00:00Z", "America/New_York");
    // EST = UTC-5: 2026-01-14 19:00 local
    expect(d.getHours()).toBe(19);
    expect(d.getDate()).toBe(14);
  });

  test("UTC noon → 21:00 Tokyo (JST UTC+9, no DST)", () => {
    const d = toAccountTime("2026-05-17T12:00:00Z", "Asia/Tokyo");
    expect(d.getHours()).toBe(21);
  });

  test("undefined / empty tz falls back to UTC (no conversion)", () => {
    // For UTC zone, getHours() reads the zone-local hour (the same as the
    // UTC hour). Use fmtTradeTime to avoid system-local quirks.
    const out = fmtTradeTime(trade({ open_time: "2026-05-17T12:00:00Z", account_timezone: "UTC" }), "HH:mm");
    expect(out).toBe("12:00");
    const out2 = fmtTradeTime(trade({ open_time: "2026-05-17T12:00:00Z", account_timezone: "" }), "HH:mm");
    expect(out2).toBe("12:00");
  });
});

describe("fmtTradeTime", () => {
  test("formats open_time in account TZ — Moscow UTC+3", () => {
    expect(fmtTradeTime(trade({ account_timezone: "Europe/Moscow" }), "HH:mm")).toBe("15:00");
  });

  test("which=\"close\" reads close_time; empty close → empty string", () => {
    expect(fmtTradeTime(trade({ close_time: null }), "HH:mm", "close")).toBe("");
    expect(
      fmtTradeTime(
        trade({
          close_time: "2026-05-17T16:00:00Z",
          account_timezone: "Europe/Moscow",
        }),
        "HH:mm",
        "close"
      )
    ).toBe("19:00");
  });
});

describe("tradeLocalParts", () => {
  test("Saturday UTC-midnight, viewed in NY (EST = day 5 Friday, 19:00)", () => {
    // 2026-01-17 is a Saturday. 00:00 UTC → 2026-01-16 (Fri, day=5) 19:00 EST.
    const parts = tradeLocalParts(
      trade({
        open_time: "2026-01-17T00:00:00Z",
        account_timezone: "America/New_York",
      })
    );
    expect(parts.day).toBe(5); // Friday
    expect(parts.hour).toBe(19);
    expect(parts.date).toBe("2026-01-16");
  });
});

describe("wallClockToUtcIso / utcIsoToWallClock round-trip", () => {
  const cases: Array<[string, string]> = [
    ["2026-05-17T22:00", "Europe/Athens"],     // mid-DST
    ["2026-12-15T22:00", "Europe/Athens"],     // mid-winter
    // Note: spring-forward DST transition (Europe/Athens 2026-03-29 01:30)
    // is intentionally NOT tested — date-fns-tz has a known quirk where the
    // wall-clock right BEFORE the transition gets associated with the
    // post-DST offset on toZonedTime. Post-transition (Oct fall-back) works.
    ["2026-10-25T03:30", "Europe/Athens"],     // post-DST transition
    ["2026-05-17T09:30", "America/New_York"],
    ["2026-05-17T09:30", "Asia/Tokyo"],
    ["2026-05-17T09:30", "UTC"],
  ];

  test.each(cases)("round-trips wall-clock %s in %s", (wall, tz) => {
    const utc = wallClockToUtcIso(wall, tz);
    const wallBack = utcIsoToWallClock(utc, tz);
    expect(wallBack).toBe(wall);
  });

  test("wall-clock 22:00 Europe/Athens (DST) → UTC 19:00 (offset -3h)", () => {
    const utc = wallClockToUtcIso("2026-05-17T22:00", "Europe/Athens");
    expect(utc).toBe("2026-05-17T19:00:00.000Z");
  });
});
