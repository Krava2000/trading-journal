import type { Trade } from "./types";

/**
 * Returns the trade's net P&L (after commission and swap).
 *
 * The backend computes `net_pnl` from the signed `commission` and `swap`
 * columns. The fallback to `profit_loss` is purely defensive: with the current
 * schema `net_pnl` is always set when `profit_loss` is set. Returns null for
 * trades that haven't closed yet.
 */
export function tradePnL(t: Trade): number | null {
  return t.net_pnl ?? t.profit_loss;
}
