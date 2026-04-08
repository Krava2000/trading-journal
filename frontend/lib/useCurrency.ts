import { useQuery } from "@tanstack/react-query";
import { useAuthStore } from "@/store/auth";
import api from "./api";

const SYMBOLS: Record<string, string> = { USD: "$", RUB: "₽", EUR: "€", GBP: "£" };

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
  const symbol = SYMBOLS[displayCurrency] || "$";

  /** Convert an amount from sourceCurrency to the user's display currency */
  function convert(amount: number, sourceCurrency?: string | null): number {
    const from = sourceCurrency || "USD";
    if (from === displayCurrency || !rates) return amount;
    // Convert: source → USD → display
    const toUsd = from === "USD" ? amount : amount / (rates[from] || 1);
    return displayCurrency === "USD" ? toUsd : toUsd * (rates[displayCurrency] || 1);
  }

  /** Format with sign (+/-) and currency symbol */
  function format(amount: number, sourceCurrency?: string | null, decimals = 2): string {
    const val = convert(amount, sourceCurrency);
    const sign = val >= 0 ? "+" : "";
    return `${sign}${symbol}${Math.abs(val).toFixed(decimals)}`;
  }

  /** Format without sign */
  function formatNoSign(amount: number, sourceCurrency?: string | null, decimals = 2): string {
    const val = convert(amount, sourceCurrency);
    return `${symbol}${val.toFixed(decimals)}`;
  }

  return { currency: displayCurrency, symbol, convert, format, formatNoSign, rates };
}
