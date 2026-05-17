/**
 * Trade timestamp helpers — single source of truth for converting between
 * the UTC ISO strings stored in the API and the account-local wall-clock
 * that gets displayed/edited.
 *
 * Rule: every place that displays or buckets a trade timestamp MUST go
 * through these helpers. Do NOT call `new Date(trade.open_time)` directly —
 * that applies the *browser*'s TZ, which is wrong (the user wants to see
 * the time in their broker's TZ, like Tradervue/TradeZella).
 *
 * Exception: `.getTime()` comparisons against absolute UTC instants
 * (sorting, range filters) are fine — those don't care about TZ.
 */
import { format as fmt } from "date-fns";
import { toZonedTime, fromZonedTime } from "date-fns-tz";
import type { Trade } from "@/lib/types";

const safeTz = (tz?: string): string => tz || "UTC";

/**
 * Convert a UTC ISO timestamp + IANA tz to a JS `Date` whose UTC fields
 * represent the zone-local wall-clock. After this, calling `date-fns`'s
 * `format`, or `.getHours()` / `.getDay()`, produces zone-local results
 * regardless of the browser's TZ.
 */
export function toAccountTime(utcIso: string, tz?: string): Date {
  return toZonedTime(utcIso, safeTz(tz));
}

/**
 * Format a trade timestamp in its account's timezone.
 * `which="open"` (default) reads `open_time`; `"close"` reads `close_time`
 * (returns `""` if close_time is null).
 */
export function fmtTradeTime(
  t: Pick<Trade, "open_time" | "close_time" | "account_timezone">,
  pattern: string,
  which: "open" | "close" = "open"
): string {
  const iso = which === "close" ? t.close_time : t.open_time;
  if (!iso) return "";
  return fmt(toAccountTime(iso, t.account_timezone), pattern);
}

/**
 * Account-local date parts of a trade's `open_time`. Use for filters and
 * heatmap bucketing where you previously called `.getHours()` / `.getDay()`
 * on a raw `new Date(trade.open_time)`.
 */
export function tradeLocalParts(
  t: Pick<Trade, "open_time" | "account_timezone">
): { hour: number; day: number; date: string } {
  const d = toAccountTime(t.open_time, t.account_timezone);
  return { hour: d.getHours(), day: d.getDay(), date: fmt(d, "yyyy-MM-dd") };
}

/**
 * Convert a wall-clock string from an `<input type="datetime-local">`
 * (format `"YYYY-MM-DDTHH:mm"`) plus a TZ into a real-UTC ISO. This is the
 * inverse of `utcIsoToWallClock` and replaces the `+ "Z"` hack that
 * previously labelled wall-clock as UTC.
 */
export function wallClockToUtcIso(localStr: string, tz?: string): string {
  return fromZonedTime(localStr, safeTz(tz)).toISOString();
}

/**
 * Convert a UTC ISO + IANA tz to a `"YYYY-MM-DDTHH:mm"` string suitable for
 * `<input type="datetime-local">`. Replaces `t.open_time.slice(0, 16)`,
 * which was correct only when account TZ equalled storage convention.
 */
export function utcIsoToWallClock(iso: string, tz?: string): string {
  return fmt(toAccountTime(iso, tz), "yyyy-MM-dd'T'HH:mm");
}
