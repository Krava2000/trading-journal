// Service shutdown: DnevnikTrade closes on SHUTDOWN_DATE (last working day).
// PURCHASES_DISABLED mirrors backend `settings.PURCHASES_ENABLED = False`
// (backend/config.py) — the server refuses checkout / crypto submit on its own,
// this flag only hides the buttons. Keep the two in step.
export const SHUTDOWN_DATE = "2026-11-30";
export const PURCHASES_DISABLED: boolean = true;

/** Local calendar day of `d` as "YYYY-MM-DD". */
export function localDayKey(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Whole calendar days from `now` (local) to the shutdown day; 0 on the day itself or after. */
export function daysUntilShutdown(now: Date): number {
  const [y, m, d] = SHUTDOWN_DATE.split("-").map(Number);
  const end = Date.UTC(y, m - 1, d);
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.max(0, Math.round((end - today) / 86_400_000));
}
