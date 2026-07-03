import { startOfWeek, endOfWeek, addDays, format } from "date-fns";
import type { EconomicEvent } from "./types";

/** Event timestamps are UTC, but the dev SQLite path can serialize them without
 *  an offset (naive), and `new Date("2026-06-05T12:30:00")` would then be read
 *  as browser-local. Append "Z" when no offset/zone marker is present so parsing
 *  is always UTC. Prod (Postgres/Pydantic) emits an explicit offset or trailing
 *  "Z", so this is a no-op there — it only matters on the dev SQLite path. */
export function asUtc(iso: string): string {
  return /[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z";
}

/** YYYY-MM-DD for an event instant in a given IANA timezone (DST-aware) — used
 *  to bucket events into calendar days. Re-buckets when the tz changes. */
export function tzDayKey(iso: string, tz: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date(asUtc(iso)));
}

/** HH:mm (24h) for an event instant in a given IANA timezone (DST-aware). */
export function tzTime(iso: string, tz: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: tz, hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(new Date(asUtc(iso)));
}

/** The calendar's fetch window + day-tab anchor: the current week ±1 week of
 *  accumulated history (the feed serves only the current week), Monday-aligned.
 *  `from`/`to`
 *  are absolute ISO bounds; `weekStartStr` is "yyyy-MM-dd" of this week's Monday
 *  (passed to the component so SSR and the first client render agree). */
export function economicCalendarWindow(now: Date): {
  from: string;
  to: string;
  weekStartStr: string;
} {
  const monday = startOfWeek(now, { weekStartsOn: 1 });
  const sunday = endOfWeek(now, { weekStartsOn: 1 });
  return {
    from: addDays(monday, -7).toISOString(),
    to: addDays(sunday, 7).toISOString(),
    weekStartStr: format(monday, "yyyy-MM-dd"),
  };
}

/** Parse a feed value like "190K", "1.2%", "-8.6%", "3.50" into a number.
 *  Returns null for non-numeric/empty. */
export function parseFeedNumber(v: string | null | undefined): number | null {
  if (!v) return null;
  const cleaned = v.replace(/,/g, "");
  const m = cleaned.match(/-?\d+(\.\d+)?/);
  if (!m) return null;
  let n = parseFloat(m[0]);
  const suffix = cleaned.slice((m.index ?? 0) + m[0].length).trim();
  if (/^k%?$/i.test(suffix)) n *= 1_000;
  else if (/^m%?$/i.test(suffix)) n *= 1_000_000;
  else if (/^b%?$/i.test(suffix)) n *= 1_000_000_000;
  return Number.isFinite(n) ? n : null;
}

/** FTMO/investing-style coloring: pure numeric compare, no currency-direction
 *  semantics. Green if actual > forecast, red if <, neutral otherwise. */
export function compareActual(
  actual: string | null | undefined,
  forecast: string | null | undefined,
): "up" | "down" | "neutral" {
  const a = parseFeedNumber(actual);
  const f = parseFeedNumber(forecast);
  if (a === null || f === null) return "neutral";
  if (a > f) return "up";
  if (a < f) return "down";
  return "neutral";
}

export const IMPACT_COLOR: Record<EconomicEvent["impact"], string> = {
  high: "#ef4444",
  medium: "#f59e0b",
  low: "#eab308",
  holiday: "#6b7280",
};

/** Bucket events into tz-local day keys ("yyyy-MM-dd" → events sorted by time
 *  ascending). Days without events get no key. Used by the trade calendar's
 *  high-impact news markers. */
export function bucketEventsByDay(
  events: EconomicEvent[],
  tz: string,
): Map<string, EconomicEvent[]> {
  const m = new Map<string, EconomicEvent[]>();
  for (const e of events) {
    const k = tzDayKey(e.event_time_utc, tz);
    const bucket = m.get(k);
    if (bucket) bucket.push(e);
    else m.set(k, [e]);
  }
  for (const bucket of m.values()) {
    bucket.sort((a, b) => a.event_time_utc.localeCompare(b.event_time_utc));
  }
  return m;
}
