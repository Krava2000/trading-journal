# Analytics Break-Even Filter — Design

**Date:** 2026-05-13
**Scope:** `/dashboard/analytics` page only
**Status:** Approved

## Problem

The analytics dashboard classifies every closed trade with `NET_PNL > 0` as a win and `NET_PNL < 0` as a loss. Tiny noise trades and scratched break-even exits (e.g. ±$0.50) are counted as full losses, which distorts win rate and other classification metrics for active traders.

## Goal

Let the user define a "break-even threshold" — an absolute dollar amount in base currency below which a trade is treated as noise and excluded from analytics on this page.

## Non-goals

- Affect any page other than `/dashboard/analytics` (dashboard overview, trades table, calendar, journal keep raw classification).
- Persist the setting across sessions.
- Handle mixed-currency accounts with per-account threshold conversion. The threshold is compared directly against the broker-reported `NET_PNL` in the account currency. Accepted as a v1 limitation.
- Touch the Missed Trades tab (missed trades have no PnL).

## UX

A new panel rendered at the bottom of [AnalyticsContent.tsx](frontend/app/dashboard/analytics/AnalyticsContent.tsx), below the P&L heatmap.

**Panel contents:**

- Label: "Break-even filter" (i18n key, RU/EN)
- Number input: "Treat trades within ± $X as break-even" with helper text "0 disables the filter"
- Currency symbol prefix from `useCurrency().symbol`
- Default value: `0` (filter disabled)
- Live update — input value debounced ~300ms before triggering analytics refetch
- When the filter is active (threshold > 0), a small badge near the headline stats shows "**N trades excluded**" so the user can see the impact

**State:**

- Local `useState` inside `AnalyticsContent`, no Zustand store, no localStorage, no DB persistence
- Resets to 0 on page reload

## Backend

### Endpoint change

`GET /trades/analytics` accepts a new optional query param:

```
?breakeven_threshold=5.00
```

- Type: `float`, default `0.0`, clamped to `>= 0`
- `0` = disabled (no-op)

### Filter implementation

In `backend/routers/trades.py` around line 265:

```python
pnl_filter = acct_filter + [Trade.profit_loss.isnot(None)]
if breakeven_threshold and breakeven_threshold > 0:
    pnl_filter.append(func.abs(NET_PNL) >= breakeven_threshold)
```

Every aggregate computed in this endpoint (headline summary, by_symbol, confluences, streaks, time_stats by_hour/by_day, equity_curve, drawdown, monte carlo `closed_pnls`, long/short split, profit factor, avg win, avg loss, avg RR, discipline buckets, duration_perf, time_perf) is built off `pnl_filter`. A single addition propagates everywhere — no per-widget changes required.

### New response field

Add `excluded_breakeven_count: int` to `AnalyticsSummary` (Pydantic schema in [backend/schemas.py](backend/schemas.py)). Computed via a parallel count query before applying the threshold filter:

```python
excluded_breakeven_count = 0
if breakeven_threshold > 0:
    excluded_breakeven_count = db.query(func.count()).filter(
        *acct_filter,
        Trade.profit_loss.isnot(None),
        func.abs(NET_PNL) < breakeven_threshold,
    ).scalar() or 0
```

When threshold is `0`, return `0`.

### Edge case: trades exactly at threshold

`func.abs(NET_PNL) >= breakeven_threshold` includes trades whose absolute PnL equals the threshold. Only trades strictly inside the band are excluded.

## Frontend

### Files touched

- [frontend/app/dashboard/analytics/AnalyticsContent.tsx](frontend/app/dashboard/analytics/AnalyticsContent.tsx) — add local state, pass threshold to `useAnalytics`, render badge near headline stats, render new filter panel at the bottom.
- [frontend/lib/queries.ts](frontend/lib/queries.ts) — extend `useAnalytics` filters type with optional `breakeven_threshold?: number`; pass through to query params; include in queryKey for proper cache separation.
- [frontend/lib/types.ts](frontend/lib/types.ts) — add `excluded_breakeven_count: number` to `AnalyticsSummary` interface.
- [frontend/lib/i18n.ts](frontend/lib/i18n.ts) — new translation keys for label, helper text, badge.
- New file: `frontend/app/dashboard/analytics/BreakEvenFilter.tsx` — the panel component (input + label + helper text).

### Component contract

```typescript
type BreakEvenFilterProps = {
  value: number;            // current threshold in base currency
  onChange: (n: number) => void;  // already debounced by parent or by component
  excludedCount: number;    // for inline "N excluded" hint inside the panel
};
```

The debounce lives inside `BreakEvenFilter` (e.g. `useDebouncedCallback` pattern) so `AnalyticsContent` just receives the settled value and feeds it into the query.

### Currency

Threshold input uses `useCurrency().symbol` for the prefix. The numeric value is treated as base currency in the UI but passed through to the backend as-is and compared against account-currency `NET_PNL`. Documented limitation (see Non-goals).

## What does NOT change

- `GET /trades/` and the trades table — unchanged.
- Dashboard overview win rate — unchanged.
- Calendar daily P&L / win rate — unchanged.
- Journal, goals, rules, confluences pages — unchanged.
- Missed Trades tab — unaffected (missed trades have `profit_loss IS NULL`).

## Testing

### Backend

- `breakeven_threshold=0` or omitted → identical response to current behavior (regression test).
- `breakeven_threshold=5` with seed data containing trades at +$3, -$4, +$10, -$20 → only +$10 and -$20 counted; `excluded_breakeven_count == 2`.
- Trade with exact ±$5 PnL → included as win/loss (boundary test).
- Confluences / by_symbol / time_stats win rates respect the filter.
- Negative threshold → clamped to 0 server-side (treated as disabled).

### Frontend

- Typing in the filter triggers exactly one refetch after debounce settles.
- Badge appears only when threshold > 0 and `excluded_breakeven_count > 0`.
- Setting threshold back to 0 restores raw analytics.

## Rollout

Single PR. No DB migration. No feature flag.
