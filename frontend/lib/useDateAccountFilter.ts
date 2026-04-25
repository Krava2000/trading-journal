"use client";
import { useState } from "react";

// Shared state hook for the "date range + account" filter that the dashboard
// overview, calendar, analytics, and trades pages all duplicated. The hook
// owns three controlled strings and exposes:
//   - raw values for direct binding to inputs
//   - `params` with empty strings normalised to undefined (so it drops into
//     useAnalytics()/useTrades() as-is)
//   - `hasActive` for showing the "clear" button
//   - `clear()` to reset all three at once

export interface DateAccountFilter {
  accountId: string;
  setAccountId: (id: string) => void;
  fromDate: string;
  setFromDate: (d: string) => void;
  toDate: string;
  setToDate: (d: string) => void;
  hasActive: boolean;
  clear: () => void;
  /** Empty strings normalised to undefined — ready for query hooks. */
  params: {
    accountId: string | undefined;
    fromDate: string | undefined;
    toDate: string | undefined;
  };
}

export function useDateAccountFilter(): DateAccountFilter {
  const [accountId, setAccountId] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const hasActive = !!(fromDate || toDate || accountId);
  const clear = () => { setAccountId(""); setFromDate(""); setToDate(""); };
  return {
    accountId, setAccountId,
    fromDate, setFromDate,
    toDate, setToDate,
    hasActive,
    clear,
    params: {
      accountId: accountId || undefined,
      fromDate: fromDate || undefined,
      toDate: toDate || undefined,
    },
  };
}
