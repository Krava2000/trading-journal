import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** Round away binary floating-point representation noise — e.g. a VWAP-derived
 *  price stored as 30297.689999999995 becomes 30297.69 — while preserving any
 *  genuine precision. 15 significant figures is the round-trip precision of an
 *  IEEE-754 double, so noise (which appears past the 15th digit) is stripped
 *  without truncating real values (an 8-decimal price like 67234.12345678 is
 *  kept intact). */
function denoise(n: number): number {
  return parseFloat(n.toPrecision(15));
}

/** Plain fixed-point decimal string for n with trailing zeros trimmed. Unlike
 *  String(n) it never falls back to exponential notation ("1e-7"), which some
 *  crypto markets' sub-cent prices and lots would otherwise hit. */
function plainDecimal(n: number): string {
  const s = String(n);
  if (!s.includes("e") && !s.includes("E")) return s;
  return n.toFixed(20).replace(/0+$/, "").replace(/\.$/, "");
}

/** Clean decimal string of a possibly-noisy number — denoised, never
 *  exponential. Used to pre-fill numeric form inputs. */
export function denoiseStr(n: number): string {
  return plainDecimal(denoise(n));
}

/** Format an instrument price with at least 2 decimals; preserves higher
 *  precision when the underlying number has it (forex 4–5 digits, crypto).
 *  Strips floating-point noise so raw doubles never reach the screen. */
export function fmtPrice(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  const s = denoiseStr(n);
  const decimals = (s.split(".")[1] || "").length;
  return decimals >= 2 ? s : Number(s).toFixed(2);
}

/** Format a trade quantity/volume (lots). Strips floating-point noise but,
 *  unlike fmtPrice, keeps the natural number of decimals — 2 stays "2",
 *  0.5 stays "0.5" — so clean volumes are never padded to 2dp. */
export function fmtQty(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return denoiseStr(n);
}

export function chartDateFormatters(dates: string[]) {
  // Expects ISO YYYY-MM-DD strings, sorted chronologically.
  // Multi-year detection compares first vs last only — passing an unsorted
  // array can mis-classify and drop the year off the axis ticks.
  const parse = (raw: unknown) => typeof raw === "string"
    ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw)
    : null;
  const firstYear = parse(dates[0])?.[1];
  const lastYear = parse(dates[dates.length - 1])?.[1];
  const multiYear = Boolean(firstYear && lastYear && firstYear !== lastYear);
  return {
    tick: (iso: string) => {
      const m = parse(iso);
      if (!m) return iso;
      return multiYear ? `${m[3]}.${m[2]}.${m[1].slice(2)}` : `${m[3]}.${m[2]}`;
    },
    label: (raw: unknown) => {
      const m = parse(raw);
      if (!m) return typeof raw === "string" ? raw : "";
      return `${m[3]}.${m[2]}.${m[1]}`;
    },
  };
}
