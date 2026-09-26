/** Currencies a user can pick — as an account's currency or as the display
 *  currency in Settings. Mirrors SUPPORTED/SYMBOLS in backend/currencies.py;
 *  keep the two lists identical (adding a currency is one line in each file). */
export const CURRENCIES = [
  { code: "USD", symbol: "$" },
  { code: "EUR", symbol: "€" },
  { code: "GBP", symbol: "£" },
  { code: "CNY", symbol: "¥" },
] as const;

const SYMBOLS: Record<string, string> = Object.fromEntries(CURRENCIES.map((c) => [c.code, c.symbol]));

/** Symbol to prefix an amount with. A code outside the list (e.g. a cTrader
 *  deposit currency such as "CHF") renders as the code plus a space — never as
 *  a misleading "$". */
export function currencySymbol(code: string | null | undefined): string {
  const c = (code || "USD").toUpperCase();
  return SYMBOLS[c] ?? `${c} `;
}

/** Picker label, e.g. "CNY (¥)". */
export function currencyLabel(code: string): string {
  const sym = SYMBOLS[code];
  return sym ? `${code} (${sym})` : code;
}
