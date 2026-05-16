"use client";
import { useState } from "react";

// Shared state hook for the "date range + account" filter that the dashboard
// overview, calendar, analytics, and trades pages all duplicated. The hook
// owns three pieces of state and exposes:
//   - raw values for direct binding to inputs
//   - `params` with empty strings normalised to undefined and the account
//     set serialized to CSV (so it drops into useAnalytics()/useTrades() as-is)
//   - `hasActive` for showing the "clear" button
//   - `clear()` to reset everything at once

export interface DateAccountFilter {
  accountIds: Set<string>;
  setAccountIds: (ids: Set<string>) => void;
  fromDate: string;
  setFromDate: (d: string) => void;
  toDate: string;
  setToDate: (d: string) => void;
  hasActive: boolean;
  clear: () => void;
  /** Empty values normalised to undefined; account set serialized to CSV. */
  params: {
    accountId: string | undefined;
    fromDate: string | undefined;
    toDate: string | undefined;
  };
}

/** Parse the CSV form of `accountIds` back into a number array. Used by
 *  consumers that need numeric IDs (e.g., seeding `useAIFilter` from the
 *  page-level account scope). Tolerates undefined / malformed tokens. */
export function parseAccountIdCsv(csv: string | undefined): number[] {
  if (!csv) return [];
  return csv.split(",").map((s) => parseInt(s, 10)).filter((n) => Number.isFinite(n));
}

export function useDateAccountFilter(): DateAccountFilter {
  const [accountIds, setAccountIds] = useState<Set<string>>(new Set());
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const hasActive = !!(fromDate || toDate || accountIds.size > 0);
  const clear = () => { setAccountIds(new Set()); setFromDate(""); setToDate(""); };
  const accountCsv = accountIds.size > 0 ? [...accountIds].join(",") : undefined;
  return {
    accountIds, setAccountIds,
    fromDate, setFromDate,
    toDate, setToDate,
    hasActive,
    clear,
    params: {
      accountId: accountCsv,
      fromDate: fromDate || undefined,
      toDate: toDate || undefined,
    },
  };
}
