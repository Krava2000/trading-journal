import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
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
