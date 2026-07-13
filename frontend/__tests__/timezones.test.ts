import { tzWallClock, tzShortOffset, TZ_PRESETS } from "@/lib/timezones";

// Fixed UTC instants. WINTER = EST (no DST); SUMMER = EDT (DST active) in NY.
const WINTER = Date.parse("2026-01-15T00:00:00Z");
const SUMMER = Date.parse("2026-07-15T00:00:00Z");

describe("tzWallClock", () => {
  test("UTC instant renders unchanged under UTC", () => {
    expect(tzWallClock(WINTER, "UTC")).toBe("2026-01-15 00:00");
  });
  test("New York winter = UTC-5 (previous day 19:00)", () => {
    expect(tzWallClock(WINTER, "America/New_York")).toBe("2026-01-14 19:00");
  });
  test("New York summer = UTC-4 — DST resolved per-instant", () => {
    expect(tzWallClock(SUMMER, "America/New_York")).toBe("2026-07-14 20:00");
  });
  test("empty tz falls back to UTC", () => {
    expect(tzWallClock(WINTER, "")).toBe("2026-01-15 00:00");
  });
  test("accepts a UTC ISO string (offset-aware) — NY winter = UTC-5", () => {
    expect(tzWallClock("2026-01-15T00:00:00Z", "America/New_York")).toBe("2026-01-14 19:00");
  });
  test("empty / malformed input returns '' instead of throwing", () => {
    expect(tzWallClock("", "UTC")).toBe("");
    expect(tzWallClock("not-a-date", "UTC")).toBe("");
    expect(tzWallClock(Number.NaN, "UTC")).toBe("");
  });
});

describe("tzShortOffset", () => {
  test("UTC zone → 'UTC'", () => {
    expect(tzShortOffset(WINTER, "UTC")).toBe("UTC");
  });
  test("New York winter → GMT-5", () => {
    expect(tzShortOffset(WINTER, "America/New_York")).toBe("GMT-5");
  });
  test("New York summer → GMT-4 (DST)", () => {
    expect(tzShortOffset(SUMMER, "America/New_York")).toBe("GMT-4");
  });
});

describe("TZ_PRESETS", () => {
  test("leads with UTC so the default is always present", () => {
    expect(TZ_PRESETS[0].v).toBe("UTC");
  });
});
