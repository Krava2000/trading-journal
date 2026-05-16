# Trades Page — PnL Filter (Mode Picker) Design

**Date:** 2026-05-16
**Scope:** `/dashboard/trades` only
**Status:** Approved

## Problem

The trades table currently shows every closed trade regardless of magnitude. Noise trades, scratched break-evens, and trades the user doesn't care about clutter the view. A symmetric break-even filter already exists on the analytics page; the trades page needs its own filter with more flexibility — hide a break-even band, show only winners above a threshold, show only losers worse than a threshold, or filter by a PnL range.

## Goal

Add a small mode-driven filter to the trades page. Closed trades that fall outside the active mode's "keep" set are hidden by default. A footer toggle reveals them temporarily without losing the filter setting.

## Non-goals

- Touch any page other than `/dashboard/trades`.
- Share state with the analytics filter (each page is independent — confirmed during brainstorm).
- Persist the filter across reloads or devices.
- Affect open, cancelled, or missed trades. Anything with `profit_loss IS NULL` is always visible regardless of the filter.

## UX

A new "PnL filter" control sits in the trades page filter row alongside Account / Symbols / Date / Status. It has a mode dropdown plus context-aware numeric inputs:

| Mode | Inputs | Effect on closed trades |
|---|---|---|
| Off (default) | — | No rows hidden. |
| Hide break-even band | `±X` | Hide trades with `|PnL| < X`. |
| Min winner | `≥ X` | Hide trades with `PnL < X`. |
| Max loser | `≤ -Y` | Hide trades with `PnL > -Y`. |
| PnL range | `[min, max]` | Hide trades with `PnL < min` or `PnL > max`. |

Behavior details:

- Each mode keeps its own input values — switching modes doesn't clear earlier-typed numbers.
- All numeric inputs are prefixed with `useCurrency().symbol`.
- Input changes debounce 300ms before triggering a refetch.
- When the active mode hides at least one closed trade in the current scope, a footer link appears beneath the pagination bar:
  > "N trades hidden by PnL filter — Show"
- Clicking the link sets a `showHidden` toggle which makes the next request omit the filter params so the hidden rows reappear. The mode + values stay in the UI exactly as typed. The link flips to "Hide filtered trades" while expanded.
- Switching mode resets `showHidden` to `false` (deliberate user intent to filter differently).

State management: `useState` inside `TradesPageContent`. No Zustand, no localStorage, no DB persistence.

## Backend

### Endpoint

`GET /trades/` accepts three new optional query params:

```
?breakeven_threshold=5.00      (BE band mode)
?min_pnl=10.00                 (Min winner mode  OR  range mode)
?max_pnl=-10.00                (Max loser mode   OR  range mode)
```

All default to undefined. The backend has no concept of "modes" — it applies whichever params arrive. The frontend translates mode → params.

### Filter implementation

In `get_trades` ([backend/routers/trades.py:124](../../../backend/routers/trades.py#L124)), after the existing status / cancelled / missed filters but before counting `total`:

```python
breakeven_threshold = max(0.0, breakeven_threshold or 0.0)

if breakeven_threshold > 0:
    base_q = base_q.filter(
        Trade.profit_loss.is_(None) | (func.abs(NET_PNL) >= breakeven_threshold)
    )
if min_pnl is not None:
    base_q = base_q.filter(
        Trade.profit_loss.is_(None) | (NET_PNL >= min_pnl)
    )
if max_pnl is not None:
    base_q = base_q.filter(
        Trade.profit_loss.is_(None) | (NET_PNL <= max_pnl)
    )
```

The `Trade.profit_loss.is_(None) | ...` clause exempts open, cancelled, and missed trades from every filter — per spec they're never touched.

### Response shape

Add `pnl_filter_excluded_count: int = 0` to `PaginatedTrades` in [backend/schemas.py](../../../backend/schemas.py). Counts closed trades hidden by the active PnL filter, within the same account / symbol / date / status scope as the main query. Computed via a single parallel count query that mirrors `base_q` before the PnL filter is applied but with the inverse PnL predicate. Skipped (returns 0) when all three params are at their defaults.

```python
pnl_filter_excluded_count = 0
if breakeven_threshold > 0 or min_pnl is not None or max_pnl is not None:
    hide_clauses = []
    if breakeven_threshold > 0:
        hide_clauses.append(func.abs(NET_PNL) < breakeven_threshold)
    if min_pnl is not None:
        hide_clauses.append(NET_PNL < min_pnl)
    if max_pnl is not None:
        hide_clauses.append(NET_PNL > max_pnl)
    if hide_clauses:
        combined = hide_clauses[0]
        for c in hide_clauses[1:]:
            combined = combined | c
        pnl_filter_excluded_count = pre_pnl_filter_q.filter(
            Trade.profit_loss.isnot(None), combined
        ).count()
```

`pre_pnl_filter_q` is `base_q` as it stood right before the three PnL filter blocks were applied — so the count respects all other active filters (account, symbol, date, status) but not the PnL filter itself.

## Frontend

### Files touched

- Modify: [frontend/lib/types.ts](../../../frontend/lib/types.ts) — add `pnl_filter_excluded_count: number` to `PaginatedTrades`.
- Modify: [frontend/lib/queries.ts](../../../frontend/lib/queries.ts) — extend `useTrades` and `KEYS.trades` to accept `breakevenThreshold`, `minPnl`, `maxPnl`.
- Modify: [frontend/lib/i18n.ts](../../../frontend/lib/i18n.ts) — RU/EN keys for mode labels, input hints, and the footer link.
- Create: [frontend/app/dashboard/trades/PnlFilter.tsx](../../../frontend/app/dashboard/trades/PnlFilter.tsx) — the panel with mode dropdown and context-aware inputs.
- Modify: [frontend/app/dashboard/trades/page.tsx](../../../frontend/app/dashboard/trades/page.tsx) — local state for mode + three threshold values + `showHidden`; wire into `useTrades`; render the footer "N hidden — Show" link.

### Component contract

```typescript
type FilterMode = "off" | "be_band" | "min_winner" | "max_loser" | "range";

type PnlFilterState = {
  mode: FilterMode;
  beThreshold: number;        // for be_band
  minWinner: number;          // for min_winner
  maxLoser: number;           // for max_loser (positive number, frontend negates before sending as max_pnl)
  rangeMin: number;
  rangeMax: number;
};

type PnlFilterProps = {
  state: PnlFilterState;
  onChange: (next: PnlFilterState) => void;
};
```

The page derives the three API params from the active mode:

| Mode | breakevenThreshold | minPnl | maxPnl |
|---|---|---|---|
| off | — | — | — |
| be_band | `beThreshold` | — | — |
| min_winner | — | `minWinner` | — |
| max_loser | — | — | `-maxLoser` |
| range | — | `rangeMin` | `rangeMax` |

When `showHidden=true`, the page passes all three as `undefined` so the filter is bypassed.

### Input constraints

- `beThreshold`, `minWinner`, `maxLoser` use `min=0` on the HTML input — they represent magnitudes. Frontend negates `maxLoser` to produce `max_pnl`.
- `rangeMin` and `rangeMax` are signed — no `min` constraint.
- If a user enters `rangeMin > rangeMax`, the backend honors the impossible condition (every closed trade is hidden, `pnl_filter_excluded_count` reports the full closed count). The frontend does not block the submission — the footer "N hidden — Show" link still works to reveal everything.

### Mode change resets `showHidden`

Whenever the user picks a new mode from the dropdown, `setShowHidden(false)` so the new filter applies immediately. Typing into an input while a mode is active does NOT reset `showHidden` — only mode changes do.

## What does NOT change

- `GET /trades/analytics` — unchanged (analytics keeps its existing symmetric ±X filter).
- All other endpoints and pages.
- Open / cancelled / missed trades visibility logic — they continue to be governed by `include_cancelled` and `is_missed` params only.

## Testing

### Backend

- All three params unset → identical response to current behavior (regression).
- `breakeven_threshold=5` with a mix of trades hides only closed trades in `(-5, +5)`. Open / cancelled / missed all still visible.
- `min_pnl=10` hides closed trades with `PnL < 10`; open / cancelled untouched.
- `max_pnl=-10` hides closed trades with `PnL > -10`; open / cancelled untouched.
- `min_pnl=5, max_pnl=50` (range) hides closed trades with `PnL < 5 OR > 50`.
- `breakeven_threshold=-5` clamped to 0 (no filter).
- `total` and `pages` reflect the filtered count.
- `pnl_filter_excluded_count` reports the right number for each mode, including 0 when all params are default.
- `pnl_filter_excluded_count` respects other active filters (account_id, symbol, date range) — counts within scope, not across the whole table.

### Frontend

- Selecting each mode shows the right inputs and hides the others.
- Switching modes preserves earlier input values.
- The footer link only appears when `pnl_filter_excluded_count > 0`.
- Clicking the footer link toggles `showHidden`, which omits the filter from the API call.
- Switching mode while `showHidden=true` resets it to `false`.

## Rollout

Single PR. No DB migration. No feature flag. Independent from the analytics filter.
