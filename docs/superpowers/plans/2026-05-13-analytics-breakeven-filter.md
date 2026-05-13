# Analytics Break-Even Filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a session-local break-even threshold control at the bottom of the analytics page that excludes trades with `|NET_PNL| < threshold` from every aggregate on that page.

**Architecture:** One extra optional query param (`breakeven_threshold`) on `GET /trades/analytics`. The param appends a single SQL condition to the shared `pnl_filter`, so all aggregates (headline, by_symbol, by_hour, confluences, equity curve, heatmap, streaks, discipline, etc.) automatically respect it. Frontend keeps the value in local component state (no persistence) and passes it through `useAnalytics` to all four call sites. A new `BreakEvenFilter` component is rendered at the bottom of the overview tab. A badge near the headline stats shows how many trades were excluded.

**Tech Stack:** FastAPI + SQLAlchemy on the backend, Next.js + TanStack Query + Tailwind on the frontend. Backend tests with pytest, frontend with Jest.

**Spec:** [docs/superpowers/specs/2026-05-13-analytics-breakeven-filter-design.md](../specs/2026-05-13-analytics-breakeven-filter-design.md)

---

## File Map

**Backend:**
- Modify: [backend/routers/trades.py](../../../backend/routers/trades.py) — `get_analytics` endpoint signature + `pnl_filter` + new `excluded_breakeven_count`
- Modify: [backend/schemas.py](../../../backend/schemas.py) — add `excluded_breakeven_count: int` field on `AnalyticsSummary`
- Modify: [backend/tests/test_analytics_deep.py](../../../backend/tests/test_analytics_deep.py) — new tests for the threshold param

**Frontend:**
- Modify: [frontend/lib/types.ts](../../../frontend/lib/types.ts) — add `excluded_breakeven_count: number` on `Analytics` interface
- Modify: [frontend/lib/queries.ts](../../../frontend/lib/queries.ts) — extend `useAnalytics` and `KEYS.analytics` to accept `breakevenThreshold`
- Modify: [frontend/lib/i18n.ts](../../../frontend/lib/i18n.ts) — new translation keys
- Create: [frontend/app/dashboard/analytics/BreakEvenFilter.tsx](../../../frontend/app/dashboard/analytics/BreakEvenFilter.tsx) — the panel component
- Modify: [frontend/app/dashboard/analytics/AnalyticsContent.tsx](../../../frontend/app/dashboard/analytics/AnalyticsContent.tsx) — local state, prop drilling to `DurationPerfChart` and `PnlHeatmap`, render filter + excluded-count badge

---

## Task 1: Backend — extend AnalyticsSummary schema

**Files:**
- Modify: `backend/schemas.py`

- [ ] **Step 1: Add the new field**

Open [backend/schemas.py:307](../../../backend/schemas.py#L307). Add `excluded_breakeven_count` right after `missed_stats` (last field in the class):

```python
    missed_stats: Optional[dict] = None
    # Count of closed trades whose |NET_PNL| fell below the break-even
    # threshold the caller passed in. 0 when the threshold is disabled.
    excluded_breakeven_count: int = 0
```

- [ ] **Step 2: Verify the schema parses**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -c "from schemas import AnalyticsSummary; print(AnalyticsSummary.model_fields['excluded_breakeven_count'])"`

Expected: prints field info, no import errors.

- [ ] **Step 3: Commit**

```bash
git add backend/schemas.py
git commit -m "schemas: add excluded_breakeven_count to AnalyticsSummary"
```

---

## Task 2: Backend — write failing tests for the threshold param

**Files:**
- Modify: `backend/tests/test_analytics_deep.py`

- [ ] **Step 1: Add a fixture-style helper if needed and three tests at the bottom of the file**

Append to [backend/tests/test_analytics_deep.py](../../../backend/tests/test_analytics_deep.py):

```python
# ---------------------------------------------------------------------------
# Break-even threshold filter
# ---------------------------------------------------------------------------

def test_breakeven_threshold_zero_is_noop(client, auth_headers, account):
    """threshold=0 must produce the same response as omitting the param."""
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "long", 1.10, 1.11, 1, 3.0,  "2026-01-02T10:00:00"),
        make_trade(account["id"], "EURUSD", "long", 1.10, 1.09, 1, -4.0, "2026-01-03T10:00:00"),
        make_trade(account["id"], "EURUSD", "long", 1.10, 1.20, 1, 100.0, "2026-01-04T10:00:00"),
    ])
    baseline = client.get("/api/trades/analytics", headers=auth_headers).json()
    with_zero = client.get("/api/trades/analytics?breakeven_threshold=0", headers=auth_headers).json()
    assert baseline["total_trades"] == with_zero["total_trades"] == 3
    assert baseline["win_rate"] == with_zero["win_rate"]
    assert with_zero["excluded_breakeven_count"] == 0


def test_breakeven_threshold_excludes_small_trades(client, auth_headers, account):
    """trades with |pnl| strictly below threshold are excluded everywhere."""
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "long",  1.10, 1.11, 1,   3.0, "2026-01-02T10:00:00"),  # excluded
        make_trade(account["id"], "EURUSD", "long",  1.10, 1.09, 1,  -4.0, "2026-01-03T10:00:00"),  # excluded
        make_trade(account["id"], "EURUSD", "long",  1.10, 1.20, 1,  10.0, "2026-01-04T10:00:00"),  # win
        make_trade(account["id"], "EURUSD", "short", 1.10, 1.15, 1, -20.0, "2026-01-05T10:00:00"),  # loss
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=5", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["winning_trades"] == 1
    assert data["losing_trades"] == 1
    assert data["win_rate"] == 50.0
    assert data["excluded_breakeven_count"] == 2
    # P&L totals exclude noise trades too
    assert data["total_profit_loss"] == -10.0


def test_breakeven_threshold_boundary_value_included(client, auth_headers, account):
    """A trade with |pnl| exactly == threshold is NOT excluded."""
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "long",  1.10, 1.11, 1,  5.0, "2026-01-02T10:00:00"),  # exactly +5 → kept
        make_trade(account["id"], "EURUSD", "short", 1.10, 1.15, 1, -5.0, "2026-01-03T10:00:00"),  # exactly -5 → kept
        make_trade(account["id"], "EURUSD", "long",  1.10, 1.11, 1,  4.99, "2026-01-04T10:00:00"), # excluded
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=5", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["excluded_breakeven_count"] == 1


def test_breakeven_threshold_negative_treated_as_disabled(client, auth_headers, account):
    """Negative threshold is clamped to 0 server-side."""
    _create_trades(client, auth_headers, [
        make_trade(account["id"], "EURUSD", "long", 1.10, 1.11, 1, 3.0,  "2026-01-02T10:00:00"),
        make_trade(account["id"], "EURUSD", "long", 1.10, 1.09, 1, -4.0, "2026-01-03T10:00:00"),
    ])
    data = client.get("/api/trades/analytics?breakeven_threshold=-10", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["excluded_breakeven_count"] == 0
```

- [ ] **Step 2: Run the new tests and verify they fail**

Run:
```
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_analytics_deep.py -k "breakeven_threshold" -v
```

Expected: all four tests FAIL — either because `excluded_breakeven_count` key is missing, or because the threshold param is silently ignored so counts are wrong.

- [ ] **Step 3: Commit the failing tests**

```bash
git add backend/tests/test_analytics_deep.py
git commit -m "test: add failing tests for /trades/analytics breakeven_threshold"
```

---

## Task 3: Backend — implement the threshold filter

**Files:**
- Modify: `backend/routers/trades.py`

- [ ] **Step 1: Add the param to the endpoint signature and clamp it**

Open [backend/routers/trades.py:231](../../../backend/routers/trades.py#L231). The current signature ends with `user_account_ids: list[int] = Depends(get_user_account_ids),`. Insert the new parameter just before the `db:` dependency so the order is `Query` args first, then `Depends`:

```python
@router.get("/analytics", response_model=AnalyticsSummary)
def get_analytics(
    account_id: Optional[int] = Query(None),
    symbol: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    breakeven_threshold: float = Query(0.0, description="Trades with |NET_PNL| below this value are excluded from all analytics. 0 = disabled."),
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
    user_account_ids: list[int] = Depends(get_user_account_ids),
):
```

Do NOT use `ge=0.0` — that would return 422 for negative values, but the spec says negative values should be treated as disabled. Instead, clamp inside the function body. Find the line `is_sqlite = engine.dialect.name == "sqlite"` (near the top of the function) and insert directly after it:

```python
    is_sqlite = engine.dialect.name == "sqlite"
    breakeven_threshold = max(0.0, breakeven_threshold or 0.0)
```

- [ ] **Step 2: Apply the threshold to `pnl_filter` and compute the excluded count**

Find the line `pnl_filter = acct_filter + [Trade.profit_loss.isnot(None)]` (around [backend/routers/trades.py:265](../../../backend/routers/trades.py#L265)). Replace with:

```python
    pnl_filter = acct_filter + [Trade.profit_loss.isnot(None)]

    # Count trades that fall inside the break-even band BEFORE we narrow
    # pnl_filter to exclude them. When the threshold is 0 the count is 0.
    excluded_breakeven_count = 0
    if breakeven_threshold > 0:
        excluded_breakeven_count = db.query(func.count()).filter(
            *acct_filter,
            Trade.profit_loss.isnot(None),
            func.abs(NET_PNL) < breakeven_threshold,
        ).scalar() or 0
        pnl_filter.append(func.abs(NET_PNL) >= breakeven_threshold)
```

- [ ] **Step 3: Pass the count through the empty-state response**

Find the empty branch around [backend/routers/trades.py:286](../../../backend/routers/trades.py#L286) (the `if total == 0:` block). Add `excluded_breakeven_count=excluded_breakeven_count,` to the `AnalyticsSummary(...)` call. The block ends with `missed_stats={...}` — append the new kwarg right after:

```python
        empty = AnalyticsSummary(
            total_trades=0, winning_trades=0, losing_trades=0,
            # ... (all existing kwargs unchanged) ...
            missed_stats={
                # ... unchanged ...
            },
            excluded_breakeven_count=excluded_breakeven_count,
        )
        return empty
```

- [ ] **Step 4: Pass the count through the non-empty response**

Find the final `return AnalyticsSummary(...)` (look for `win_rate=win_rate,` around [backend/routers/trades.py:952](../../../backend/routers/trades.py#L952)). Add `excluded_breakeven_count=excluded_breakeven_count,` to the kwargs (anywhere in the call is fine; put it next to `missed_stats=` for consistency).

- [ ] **Step 5: Run the new tests and verify they pass**

Run:
```
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_analytics_deep.py -k "breakeven_threshold" -v
```

Expected: all four `breakeven_threshold` tests PASS.

- [ ] **Step 6: Run the full analytics test suite to confirm no regressions**

Run:
```
cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_analytics_deep.py -v
```

Expected: all tests PASS.

- [ ] **Step 7: Commit**

```bash
git add backend/routers/trades.py
git commit -m "trades: add breakeven_threshold param to /analytics"
```

---

## Task 4: Frontend — extend Analytics type

**Files:**
- Modify: `frontend/lib/types.ts`

- [ ] **Step 1: Add the field**

Open [frontend/lib/types.ts:182](../../../frontend/lib/types.ts#L182). Add `excluded_breakeven_count` at the end of the `Analytics` interface, just before the closing `}`:

```typescript
  missed_stats: MissedStats | null;
  excluded_breakeven_count: number;
}
```

- [ ] **Step 2: Type-check**

Run: `cd frontend && npx tsc --noEmit`

Expected: no new errors (existing errors in other files, if any, are fine).

- [ ] **Step 3: Commit**

```bash
git add frontend/lib/types.ts
git commit -m "types: add excluded_breakeven_count to Analytics"
```

---

## Task 5: Frontend — extend useAnalytics to pass the threshold

**Files:**
- Modify: `frontend/lib/queries.ts`

- [ ] **Step 1: Extend the `KEYS.analytics` query key**

Open [frontend/lib/queries.ts:19](../../../frontend/lib/queries.ts#L19). Change the analytics key:

```typescript
  analytics: (accountId?: string, symbol?: string, fromDate?: string, toDate?: string, breakevenThreshold?: number) => ["analytics", _sid(), accountId, symbol, fromDate, toDate, breakevenThreshold ?? 0],
```

The `?? 0` normalization ensures that calling `useAnalytics(...)` without the new arg produces the same cache key as `useAnalytics(..., 0)`.

- [ ] **Step 2: Extend `useAnalytics` signature**

Replace the entire `useAnalytics` function at [frontend/lib/queries.ts:236](../../../frontend/lib/queries.ts#L236):

```typescript
export function useAnalytics(accountId?: string, symbol?: string, fromDate?: string, toDate?: string, breakevenThreshold?: number) {
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (symbol) params.set("symbol", symbol);
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  if (breakevenThreshold && breakevenThreshold > 0) params.set("breakeven_threshold", String(breakevenThreshold));
  const qs = params.toString();
  return useQuery({
    queryKey: KEYS.analytics(accountId, symbol, fromDate, toDate, breakevenThreshold),
    queryFn: () => api.get<Analytics>(`/trades/analytics${qs ? `?${qs}` : ""}`).then((r) => r.data),
    staleTime: 1000 * 60 * 5,
  });
}
```

- [ ] **Step 3: Type-check**

Run: `cd frontend && npx tsc --noEmit`

Expected: no new errors. Existing call sites are still valid because `breakevenThreshold` is optional.

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/queries.ts
git commit -m "queries: useAnalytics accepts breakevenThreshold param"
```

---

## Task 6: Frontend — add i18n keys

**Files:**
- Modify: `frontend/lib/i18n.ts`

- [ ] **Step 1: Add the keys in both languages**

Open [frontend/lib/i18n.ts](../../../frontend/lib/i18n.ts). Find the Russian block where other `"analytics.*"` keys live (around line 198) and add:

```typescript
    "analytics.breakevenTitle": "Фильтр безубытка",
    "analytics.breakevenHint": "Сделки в пределах ± этой суммы считаются шумом и исключаются из всей аналитики",
    "analytics.breakevenDisabled": "0 отключает фильтр",
    "analytics.breakevenExcluded": "Исключено сделок: {count}",
```

Find the English mirror of the analytics block and add:

```typescript
    "analytics.breakevenTitle": "Break-even filter",
    "analytics.breakevenHint": "Trades within ± this amount are treated as noise and excluded from all analytics",
    "analytics.breakevenDisabled": "0 disables the filter",
    "analytics.breakevenExcluded": "{count} trade(s) excluded",
```

Note: if you can't immediately find the English block, grep with `grep -n "analytics.overview" frontend/lib/i18n.ts` — the two occurrences are the RU and EN blocks.

- [ ] **Step 2: Type-check**

Run: `cd frontend && npx tsc --noEmit`

Expected: no new errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/lib/i18n.ts
git commit -m "i18n: add breakeven filter keys (RU/EN)"
```

---

## Task 7: Frontend — create the BreakEvenFilter component

**Files:**
- Create: `frontend/app/dashboard/analytics/BreakEvenFilter.tsx`

- [ ] **Step 1: Write the component**

Create the file with this exact content:

```tsx
"use client";

import { useEffect, useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";

type Props = {
  value: number;
  onChange: (n: number) => void;
  excludedCount: number;
};

export function BreakEvenFilter({ value, onChange, excludedCount }: Props) {
  const t = useT();
  const { symbol } = useCurrency();

  // Local input state so typing feels instant; commit to parent on debounce.
  const [draft, setDraft] = useState<string>(String(value));

  // Keep draft in sync if the parent resets (e.g. external clear button later).
  useEffect(() => {
    setDraft(String(value));
  }, [value]);

  // Debounce parent updates by 300ms.
  useEffect(() => {
    const handle = setTimeout(() => {
      const parsed = parseFloat(draft);
      const next = Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
      if (next !== value) onChange(next);
    }, 300);
    return () => clearTimeout(handle);
  }, [draft, value, onChange]);

  return (
    <Card>
      <CardContent className="pt-6">
        <div className="flex flex-col gap-2">
          <Label className="text-sm font-semibold">{t("analytics.breakevenTitle")}</Label>
          <p className="text-xs text-muted-foreground">{t("analytics.breakevenHint")}</p>
          <div className="flex items-center gap-2">
            <span className="text-sm text-muted-foreground">{symbol}</span>
            <Input
              type="number"
              inputMode="decimal"
              min={0}
              step="0.01"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              className="w-32"
            />
            <span className="text-xs text-muted-foreground">{t("analytics.breakevenDisabled")}</span>
          </div>
          {value > 0 && excludedCount > 0 && (
            <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
              {t("analytics.breakevenExcluded").replace("{count}", String(excludedCount))}
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
```

- [ ] **Step 2: Type-check**

Run: `cd frontend && npx tsc --noEmit`

Expected: no new errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/app/dashboard/analytics/BreakEvenFilter.tsx
git commit -m "analytics: BreakEvenFilter panel component"
```

---

## Task 8: Frontend — wire the filter into AnalyticsContent

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx`

There are four `useAnalytics` call sites that need the threshold:
- Line 581 — inside `DurationPerfChart` (props-only component)
- Line 641 — inside `PnlHeatmap` (props-only component)
- Line 1092 — `analyticsAll` (page-level, no symbol/date)
- Line 1093 — `analytics` (page-level, with symbol/date)

We add `breakevenThreshold` as a prop to the two child components and pass the same state value to all four hook calls.

- [ ] **Step 1: Import the new component**

Open [frontend/app/dashboard/analytics/AnalyticsContent.tsx](../../../frontend/app/dashboard/analytics/AnalyticsContent.tsx). Find the existing import block (top of file). Add:

```tsx
import { BreakEvenFilter } from "./BreakEvenFilter";
```

- [ ] **Step 2: Add the threshold prop to `DurationPerfChart`**

Find the `DurationPerfChart` signature at [frontend/app/dashboard/analytics/AnalyticsContent.tsx:578](../../../frontend/app/dashboard/analytics/AnalyticsContent.tsx#L578) and change:

```tsx
function DurationPerfChart({ accountId, symbol, breakevenThreshold }: { accountId?: string; symbol?: string; breakevenThreshold: number }) {
  const { symbol: currSym, convert } = useCurrency();
  const t = useT();
  const { data: analytics } = useAnalytics(accountId, symbol, undefined, undefined, breakevenThreshold);
```

- [ ] **Step 3: Add the threshold prop to `PnlHeatmap`**

Find the `PnlHeatmap` signature at line 637 and change:

```tsx
function PnlHeatmap({ accountId, symbol, breakevenThreshold }: { accountId?: string; symbol?: string; breakevenThreshold: number }) {
  // ... existing hook calls ...
  const { data: analytics } = useAnalytics(accountId, symbol, undefined, undefined, breakevenThreshold);
```

- [ ] **Step 4: Add page-level state and pass it to both page-level hook calls**

Find `AnalyticsPageContent` at line 1070. Near the other `useState` declarations at the top of the function body (around line 1080 — `sortCol`, `sortDir`, etc.), add:

```tsx
  const [breakevenThreshold, setBreakevenThreshold] = useState<number>(0);
```

Then change the two `useAnalytics` calls at lines 1092-1093:

```tsx
  const { data: analyticsAll } = useAnalytics(filter.params.accountId, undefined, undefined, undefined, breakevenThreshold);
  const { data: analytics } = useAnalytics(filter.params.accountId, symbolFilterStr, filter.params.fromDate, filter.params.toDate, breakevenThreshold);
```

- [ ] **Step 5: Pass the threshold prop to both child components and render the filter**

Find the JSX at line 1430-1431:

```tsx
                <DurationPerfChart accountId={accountId || undefined} symbol={symbolFilterStr} />
                <PnlHeatmap accountId={accountId || undefined} symbol={symbolFilterStr} />
```

Replace with:

```tsx
                <DurationPerfChart accountId={accountId || undefined} symbol={symbolFilterStr} breakevenThreshold={breakevenThreshold} />
                <PnlHeatmap accountId={accountId || undefined} symbol={symbolFilterStr} breakevenThreshold={breakevenThreshold} />
                <BreakEvenFilter
                  value={breakevenThreshold}
                  onChange={setBreakevenThreshold}
                  excludedCount={analytics?.excluded_breakeven_count ?? 0}
                />
```

- [ ] **Step 6: Type-check**

Run: `cd frontend && npx tsc --noEmit`

Expected: no new errors. If you see `Property 'breakevenThreshold' is missing` errors, you missed one of the call sites — search the file for `<DurationPerfChart` and `<PnlHeatmap` to find any extra usages and pass the prop.

- [ ] **Step 7: Lint**

Run: `cd frontend && npm run lint`

Expected: no new errors.

- [ ] **Step 8: Commit**

```bash
git add frontend/app/dashboard/analytics/AnalyticsContent.tsx
git commit -m "analytics: wire BreakEvenFilter into the overview tab"
```

---

## Task 9: Manual end-to-end verification

- [ ] **Step 1: Start the stack**

Backend (from repo root):
```
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend (separate terminal):
```
cd frontend && npm run dev
```

- [ ] **Step 2: Log in and open `/dashboard/analytics`**

- [ ] **Step 3: Confirm baseline behavior**

With the threshold input at `0` (default), the headline win rate / total trades / equity curve must match the values you saw before this change. Use a known account where you remember the win rate.

- [ ] **Step 4: Type a non-zero threshold**

Type `5` in the filter input. Within ~300ms:
- Total trades should drop by the number of trades whose |PnL| < 5.
- The amber "N trades excluded" badge should appear in the panel.
- Win rate, profit factor, by-symbol breakdown, P&L heatmap, and confluences tab should all reflect the filtered population.

- [ ] **Step 5: Boundary test**

If you have a trade with PnL exactly +5 (or -5), confirm it is still counted (not excluded). Easiest check: pick the threshold equal to the smallest |PnL| in your account and confirm the count drops by zero.

- [ ] **Step 6: Reload the page**

Hit refresh. Threshold input should reset to `0` (session-only persistence, by design).

- [ ] **Step 7: Switch tabs**

Visit Confluences, Discipline, Streaks. All win-rate-bearing widgets should reflect the threshold while it is set.

- [ ] **Step 8: Smoke-test other pages**

Open dashboard overview and the trades table — their win-rate displays should be unaffected by the threshold (spec: analytics page only).

- [ ] **Step 9: Commit nothing (verification only)**

If everything works, the implementation is complete. If something is off, fix and add a follow-up commit in the relevant earlier task.

---

## Out of scope (not implemented in this plan)

- Persistence (DB or localStorage).
- Per-account-currency conversion of the threshold.
- Applying the filter on the dashboard overview, calendar, or trades table.
- Missed Trades tab — unaffected (missed trades have `profit_loss IS NULL`).
