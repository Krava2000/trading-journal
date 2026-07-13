/**
 * Shared timezone presets + display-format helpers.
 *
 * Used by the accounts page (broker-TZ picker) and the backtest page
 * (display-TZ picker). Values are IANA zone names so DST is handled
 * per-instant — that's why a single entry covers both winter/summer offsets.
 */
import { format } from "date-fns";
import { toZonedTime } from "date-fns-tz";

export interface TimezonePreset {
  v: string;
  label: string;
}

// Curated broker/display timezones. GMT±N (region / known brokers).
export const TZ_PRESETS: TimezonePreset[] = [
  { v: "UTC",                 label: "UTC (crypto / Binance / Bybit)" },
  { v: "Europe/Athens",       label: "GMT+2/+3 (MT5 EET — большинство MT5-брокеров)" },
  { v: "Europe/Moscow",       label: "GMT+3 (Moscow, без перехода)" },
  { v: "Europe/Kiev",         label: "GMT+2/+3 (Kyiv)" },
  { v: "Europe/London",       label: "GMT+0/+1 (London)" },
  { v: "Europe/Berlin",       label: "GMT+1/+2 (Central Europe)" },
  { v: "America/New_York",    label: "GMT-5/-4 (New York — OANDA, NinjaTrader)" },
  { v: "America/Chicago",     label: "GMT-6/-5 (Chicago — CME)" },
  { v: "America/Los_Angeles", label: "GMT-8/-7 (US Pacific)" },
  { v: "America/Sao_Paulo",   label: "GMT-3 (São Paulo)" },
  { v: "Asia/Dubai",          label: "GMT+4 (Dubai)" },
  { v: "Asia/Karachi",        label: "GMT+5 (Karachi)" },
  { v: "Asia/Bangkok",        label: "GMT+7 (Bangkok / Jakarta)" },
  { v: "Asia/Singapore",      label: "GMT+8 (Singapore / HK / China)" },
  { v: "Asia/Tokyo",          label: "GMT+9 (Tokyo / Seoul)" },
  { v: "Australia/Sydney",    label: "GMT+10/+11 (Sydney)" },
  { v: "Pacific/Auckland",    label: "GMT+12/+13 (Auckland)" },
];

const safeTz = (tz?: string): string => tz || "UTC";

/**
 * UTC instant → "YYYY-MM-DD HH:mm" wall-clock in the given IANA zone (24h,
 * locale-independent). Accepts an epoch in ms OR a UTC ISO string; the string
 * form routes through the same date-fns-tz parser as lib/tradeTime.toAccountTime
 * (so it respects the offset in the string), keeping trade-time display off the
 * forbidden raw `new Date(trade.open_time)` path. Invalid/empty input returns
 * "" instead of throwing — matches fmtTradeTime's guard so one malformed row
 * can't crash a whole table. Correct regardless of the runtime's own timezone.
 */
export function tzWallClock(input: number | string, tz?: string): string {
  const d = typeof input === "number" ? new Date(input) : input;
  const zoned = toZonedTime(d, safeTz(tz));
  return Number.isNaN(zoned.getTime()) ? "" : format(zoned, "yyyy-MM-dd HH:mm");
}

/**
 * Short GMT-offset label for a zone at a given instant, e.g. "GMT-5".
 * DST-correct because it is resolved at `ms`. The UTC zone returns "UTC"
 * (engines render it as "GMT" otherwise, which reads worse for crypto users).
 */
export function tzShortOffset(ms: number, tz?: string, locale = "en-US"): string {
  const zone = safeTz(tz);
  if (zone === "UTC") return "UTC";
  const parts = new Intl.DateTimeFormat(locale, {
    timeZone: zone,
    timeZoneName: "shortOffset",
  }).formatToParts(ms);
  return parts.find((p) => p.type === "timeZoneName")?.value ?? "UTC";
}
