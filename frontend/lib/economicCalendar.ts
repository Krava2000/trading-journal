import type { EconomicEvent } from "./types";

/** Parse a feed value like "190K", "1.2%", "-8.6%", "3.50" into a number.
 *  Returns null for non-numeric/empty. */
export function parseFeedNumber(v: string | null | undefined): number | null {
  if (!v) return null;
  const m = v.replace(/,/g, "").match(/-?\d+(\.\d+)?/);
  if (!m) return null;
  let n = parseFloat(m[0]);
  if (/k\b/i.test(v)) n *= 1_000;
  else if (/m\b/i.test(v)) n *= 1_000_000;
  else if (/b\b/i.test(v)) n *= 1_000_000_000;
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
