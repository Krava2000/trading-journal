import { useCallback } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuthStore } from "@/store/auth";
import api from "./api";
import { currencySymbol } from "./currencies";

// en-US grouping ("14,621.08") matches the number style used across the
// landing and blog; explicit locale keeps SSR and client output identical.
const fmtNum = (v: number, decimals: number): string =>
  v.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });

/** Where an amount comes from — REQUIRED on every call so no call site can
 *  silently assume dollars again:
 *   - a trade's value              → `t.currency` (the API returns its effective currency)
 *   - an /analytics field          → `analytics.currency` (the server converted it)
 *   - a sum built with convert()   → `currency` from this hook (identity)
 *   - a real dollar amount         → "USD"
 *  null/undefined convert as USD. */
export type SourceCurrency = string | null | undefined;

export function useExchangeRates() {
  return useQuery({
    queryKey: ["exchange-rates"],
    queryFn: () => api.get<Record<string, number>>("/exchange-rates").then((r) => r.data),
    staleTime: 1000 * 60 * 60, // 1h client-side cache
  });
}

export function useCurrency() {
  const user = useAuthStore((s) => s.user);
  const { data: rates } = useExchangeRates();
  const displayCurrency = user?.base_currency || "USD";
  const symbol = currencySymbol(displayCurrency);

  /** Convert an amount from sourceCurrency to the user's display currency */
  const convert = useCallback((amount: number, sourceCurrency: SourceCurrency): number => {
    const from = sourceCurrency || "USD";
    if (from === displayCurrency || !rates) return amount;
    // Convert: source → USD → display
    const toUsd = from === "USD" ? amount : amount / (rates[from] || 1);
    return displayCurrency === "USD" ? toUsd : toUsd * (rates[displayCurrency] || 1);
  }, [displayCurrency, rates]);

  /** Format with sign (+/-) and currency symbol */
  const format = useCallback((amount: number, sourceCurrency: SourceCurrency, decimals = 2): string => {
    const val = convert(amount, sourceCurrency);
    const sign = val >= 0 ? "+" : "-";
    return `${sign}${symbol}${fmtNum(Math.abs(val), decimals)}`;
  }, [convert, symbol]);

  /** Format without sign */
  const formatNoSign = useCallback((amount: number, sourceCurrency: SourceCurrency, decimals = 2): string => {
    const val = convert(amount, sourceCurrency);
    return `${symbol}${fmtNum(val, decimals)}`;
  }, [convert, symbol]);

  return { currency: displayCurrency, symbol, convert, format, formatNoSign, rates };
}
