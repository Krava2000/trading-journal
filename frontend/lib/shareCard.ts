import { Trade } from "@/lib/types";

export interface ShareShow {
  date: boolean;
  direction: boolean;
  amount: boolean;
  r: boolean;
  prices: boolean;
  lots: boolean;
  setups: boolean;
}

export const DEFAULT_SHARE_PREFS: ShareShow = {
  date: true, direction: true, amount: true, r: true,
  prices: true, lots: true, setups: true,
};

const PREFS_KEY = "shareCardPrefs";

export function loadSharePrefs(): ShareShow {
  if (typeof window === "undefined") return { ...DEFAULT_SHARE_PREFS };
  try {
    const raw = window.localStorage.getItem(PREFS_KEY);
    if (!raw) return { ...DEFAULT_SHARE_PREFS };
    return { ...DEFAULT_SHARE_PREFS, ...(JSON.parse(raw) as Partial<ShareShow>) };
  } catch {
    return { ...DEFAULT_SHARE_PREFS };
  }
}

export function saveSharePrefs(prefs: ShareShow): void {
  if (typeof window === "undefined") return;
  try { window.localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch { /* ignore quota */ }
}

/** Eligible to share: a saved, closed trade that has an exit and a result. */
export function canShareTrade(trade: Trade | null | undefined): trade is Trade {
  if (!trade || !trade.id) return false;
  if (trade.status !== "closed") return false;
  if (trade.exit_price == null) return false;
  return (trade.net_pnl ?? trade.profit_loss) != null;
}

/** Realized R-multiple. Null when SL is missing or risk is zero. */
export function computeR(
  trade: Pick<Trade, "direction" | "entry_price" | "exit_price" | "stop_loss">,
): number | null {
  const { entry_price: entry, exit_price: exit, stop_loss: stop, direction } = trade;
  if (exit == null || stop == null) return null;
  const risk = Math.abs(entry - stop);
  if (risk === 0) return null;
  const reward = direction === "buy" ? exit - entry : entry - exit;
  return reward / risk;
}

/** Price-move percent (privacy fallback when R is unavailable). Null without an exit. */
export function computePricePct(
  trade: Pick<Trade, "direction" | "entry_price" | "exit_price">,
): number | null {
  const { entry_price: entry, exit_price: exit, direction } = trade;
  if (exit == null || entry === 0) return null;
  const move = direction === "buy" ? (exit - entry) / entry : (entry - exit) / entry;
  return move * 100;
}

export function formatR(r: number): string {
  return `${r >= 0 ? "+" : "-"}${Math.abs(r).toFixed(1)}R`;
}

export function formatPct(p: number): string {
  return `${p >= 0 ? "+" : "-"}${Math.abs(p).toFixed(2)}%`;
}

/** e.g. "XAUUSD_2026-06-19_dnevniktrade.png". Date from the close_time UTC date part. */
export function shareFileName(symbol: string, closeTimeIso: string | null): string {
  const datePart = closeTimeIso ? closeTimeIso.slice(0, 10) : "trade";
  const safeSymbol = symbol.replace(/[^A-Za-z0-9.]+/g, "") || "trade";
  return `${safeSymbol}_${datePart}_dnevniktrade.png`;
}
