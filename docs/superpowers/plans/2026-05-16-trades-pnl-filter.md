# Trades PnL Filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a 4-mode PnL filter (Off / Hide break-even band / Min winner / Max loser / PnL range) to the trades page. Closed trades outside the active mode's "keep" set are hidden by default; open/cancelled/missed stay visible regardless.

**Architecture:** Backend exposes three optional query params on `GET /trades/` — `breakeven_threshold`, `min_pnl`, `max_pnl` — applied with an `IS NULL` exemption so non-closed trades pass through. Frontend keeps mode + per-mode input values in local component state and translates the active mode into the right params. Hidden rows revealable via a footer toggle that omits the params from the next call. Independent from the analytics page filter.

**Tech Stack:** FastAPI + SQLAlchemy on the backend, Next.js + TanStack Query + Tailwind on the frontend. Backend tests with pytest.

**Spec:** [docs/superpowers/specs/2026-05-16-trades-pnl-filter-design.md](../specs/2026-05-16-trades-pnl-filter-design.md)

---

## File Map

**Backend:**
- Modify: [backend/schemas.py](../../../backend/schemas.py) — add `pnl_filter_excluded_count: int = 0` to `PaginatedTrades`.
- Modify: [backend/routers/trades.py](../../../backend/routers/trades.py) — accept the 3 new params on `get_trades`, apply them with `IS NULL` exemption, compute excluded count.
- Modify: [backend/tests/test_trades.py](../../../backend/tests/test_trades.py) — add tests for each mode + boundary + NULL-exemption.

**Frontend:**
- Modify: [frontend/lib/queries.ts](../../../frontend/lib/queries.ts) — extend `useTrades` and the trades cache key with 3 optional params. Extend `PaginatedTrades` interface with `pnl_filter_excluded_count`.
- Modify: [frontend/lib/i18n.ts](../../../frontend/lib/i18n.ts) — RU/EN keys for mode labels, input hints, footer link.
- Create: [frontend/app/dashboard/trades/PnlFilter.tsx](../../../frontend/app/dashboard/trades/PnlFilter.tsx) — the mode dropdown + per-mode inputs panel.
- Modify: [frontend/app/dashboard/trades/page.tsx](../../../frontend/app/dashboard/trades/page.tsx) — state for mode + 5 numeric inputs + `showHidden`; render `<PnlFilter />` in the filter row; pass params through to `useTrades`; render the footer "N hidden — Show" link.

---

## Task 1: Backend — extend PaginatedTrades schema

**Files:**
- Modify: `backend/schemas.py`

- [ ] **Step 1: Add the new field**

Open [backend/schemas.py:298](../../../backend/schemas.py#L298). Change `PaginatedTrades`:

```python
class PaginatedTrades(BaseModel):
    items: List[TradeOut]
    total: int
    page: int
    pages: int
    # Count of closed trades hidden by the PnL filter (breakeven_threshold,
    # min_pnl, max_pnl) within the same account/symbol/date/status scope as
    # the main query. 0 when no PnL filter is active.
    pnl_filter_excluded_count: int = 0
```

- [ ] **Step 2: Verify schema parses**

Run from repo root:
```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal && python3 -c "from backend.schemas import PaginatedTrades; print(PaginatedTrades.model_fields['pnl_filter_excluded_count'])"
```

Expected: prints field info, no import errors.

- [ ] **Step 3: Commit**

```bash
git add backend/schemas.py
git commit -m "schemas: add pnl_filter_excluded_count to PaginatedTrades"
```

---

## Task 2: Backend — write failing tests for the PnL filter

**Files:**
- Modify: `backend/tests/test_trades.py`

- [ ] **Step 1: Append the new tests at the end of the file**

Append to [backend/tests/test_trades.py](../../../backend/tests/test_trades.py):

```python
# ---------------------------------------------------------------------------
# PnL filter (breakeven_threshold, min_pnl, max_pnl)
# ---------------------------------------------------------------------------

def _post_trade(client, auth_headers, account_id, symbol, pnl, status="closed", open_time="2026-01-02T10:00:00"):
    payload = {
        "account_id": account_id,
        "symbol": symbol,
        "direction": "buy",
        "entry_price": 1.10,
        "exit_price": 1.11 if pnl is None or pnl >= 0 else 1.09,
        "lots": 1.0,
        "profit_loss": pnl,
        "status": status,
        "open_time": open_time,
        "close_time": "2026-01-02T11:00:00" if status == "closed" else None,
    }
    resp = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert resp.status_code == 201, f"Failed to create trade: {resp.text}"
    return resp.json()


def test_pnl_filter_off_is_noop(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,  open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -4.0, open_time="2026-01-03T10:00:00")
    baseline = client.get("/api/trades/", headers=auth_headers).json()
    with_zero = client.get("/api/trades/?breakeven_threshold=0", headers=auth_headers).json()
    assert baseline["total"] == with_zero["total"] == 2
    assert with_zero["pnl_filter_excluded_count"] == 0


def test_pnl_filter_breakeven_band(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,   open_time="2026-01-02T10:00:00")  # excluded
    _post_trade(client, auth_headers, aid, "EURUSD", -4.0,  open_time="2026-01-03T10:00:00")  # excluded
    _post_trade(client, auth_headers, aid, "EURUSD", 10.0,  open_time="2026-01-04T10:00:00")  # shown
    _post_trade(client, auth_headers, aid, "EURUSD", -20.0, open_time="2026-01-05T10:00:00")  # shown
    data = client.get("/api/trades/?breakeven_threshold=5", headers=auth_headers).json()
    assert data["total"] == 2
    assert data["pnl_filter_excluded_count"] == 2
    pnls = sorted(t["profit_loss"] for t in data["items"])
    assert pnls == [-20.0, 10.0]


def test_pnl_filter_min_pnl_min_winner(client, auth_headers, account):
    """min_pnl=10 hides every closed trade with PnL < 10 (small winners + all losers)."""
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 5.0,   open_time="2026-01-02T10:00:00")  # excluded
    _post_trade(client, auth_headers, aid, "EURUSD", 15.0,  open_time="2026-01-03T10:00:00")  # shown
    _post_trade(client, auth_headers, aid, "EURUSD", -20.0, open_time="2026-01-04T10:00:00")  # excluded (loser)
    data = client.get("/api/trades/?min_pnl=10", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["items"][0]["profit_loss"] == 15.0


def test_pnl_filter_max_pnl_max_loser(client, auth_headers, account):
    """max_pnl=-10 hides every closed trade with PnL > -10 (small losers + all winners)."""
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 50.0,  open_time="2026-01-02T10:00:00")  # excluded (winner)
    _post_trade(client, auth_headers, aid, "EURUSD", -5.0,  open_time="2026-01-03T10:00:00")  # excluded (small loser)
    _post_trade(client, auth_headers, aid, "EURUSD", -15.0, open_time="2026-01-04T10:00:00")  # shown
    data = client.get("/api/trades/?max_pnl=-10", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["items"][0]["profit_loss"] == -15.0


def test_pnl_filter_range(client, auth_headers, account):
    """min_pnl=5, max_pnl=50 keeps only trades in [5, 50]."""
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,   open_time="2026-01-02T10:00:00")  # excluded (below)
    _post_trade(client, auth_headers, aid, "EURUSD", 10.0,  open_time="2026-01-03T10:00:00")  # shown
    _post_trade(client, auth_headers, aid, "EURUSD", 100.0, open_time="2026-01-04T10:00:00")  # excluded (above)
    data = client.get("/api/trades/?min_pnl=5&max_pnl=50", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 2
    assert data["items"][0]["profit_loss"] == 10.0


def test_pnl_filter_boundary_inclusive(client, auth_headers, account):
    """Trades exactly at the threshold are kept (>= / <=)."""
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 5.0,   open_time="2026-01-02T10:00:00")
    _post_trade(client, auth_headers, aid, "EURUSD", -5.0,  open_time="2026-01-03T10:00:00")
    # breakeven band: |pnl| >= 5 is shown
    be = client.get("/api/trades/?breakeven_threshold=5", headers=auth_headers).json()
    assert be["total"] == 2
    # min winner: pnl >= 5 is shown (the +5 stays, the -5 is hidden)
    mw = client.get("/api/trades/?min_pnl=5", headers=auth_headers).json()
    assert mw["total"] == 1 and mw["items"][0]["profit_loss"] == 5.0


def test_pnl_filter_negative_threshold_clamped(client, auth_headers, account):
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 3.0,  open_time="2026-01-02T10:00:00")
    data = client.get("/api/trades/?breakeven_threshold=-10", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 0


def test_pnl_filter_does_not_touch_open_trades(client, auth_headers, account):
    """Open trades have profit_loss=None and must always show regardless of filter."""
    aid = account["id"]
    _post_trade(client, auth_headers, aid, "EURUSD", 2.0,  open_time="2026-01-02T10:00:00")  # closed, excluded
    # Open trade (no exit_price, no profit_loss, status=open)
    open_payload = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy",
        "entry_price": 1.10, "lots": 1.0, "status": "open",
        "open_time": "2026-01-03T10:00:00",
    }
    resp = client.post("/api/trades/", json=open_payload, headers=auth_headers)
    assert resp.status_code == 201
    data = client.get("/api/trades/?breakeven_threshold=5", headers=auth_headers).json()
    # Closed noise trade hidden, open trade still visible
    assert data["total"] == 1
    assert data["pnl_filter_excluded_count"] == 1
    assert data["items"][0]["status"] == "open"
```

- [ ] **Step 2: Run the new tests and confirm they fail**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/backend && python3 -m pytest tests/test_trades.py -k "pnl_filter" -v
```

Expected: 8 tests FAIL — `pnl_filter_excluded_count` may be missing, query params silently ignored.

- [ ] **Step 3: Commit the failing tests**

```bash
git add backend/tests/test_trades.py
git commit -m "test: add failing tests for /trades/ PnL filter params"
```

---

## Task 3: Backend — implement the PnL filter

**Files:**
- Modify: `backend/routers/trades.py`

- [ ] **Step 1: Add the three params + clamp to the endpoint signature**

Open [backend/routers/trades.py:124](../../../backend/routers/trades.py#L124). Insert the new params after `to_date` and before `page`. The `NET_PNL` symbol is already imported at the top of the file (used by the analytics endpoint).

```python
@router.get("/", response_model=PaginatedTrades)
def get_trades(
    account_id: Optional[int] = Query(None),
    symbol: Optional[str] = Query(None),
    setup: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    is_missed: Optional[bool] = Query(None),
    include_cancelled: bool = Query(False),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    breakeven_threshold: float = Query(0.0, description="Hide closed trades with |NET_PNL| below this value. 0 = disabled."),
    min_pnl: Optional[float] = Query(None, description="Hide closed trades with NET_PNL below this value."),
    max_pnl: Optional[float] = Query(None, description="Hide closed trades with NET_PNL above this value."),
    page: int = Query(1, ge=1, le=100000),
    page_size: int = Query(15, ge=1, le=5000),
    sort_by: str = Query("open_time"),
    sort_dir: str = Query("desc"),
    db: Session = Depends(get_db),
    user: User = Depends(get_effective_user),
    user_account_ids: list[int] = Depends(get_user_account_ids),
):
    breakeven_threshold = max(0.0, breakeven_threshold)
```

The clamp line is the very first line of the function body.

- [ ] **Step 2: Apply the three filters before `total = base_q.count()`**

Find the line `total = base_q.count()` near [backend/routers/trades.py:174](../../../backend/routers/trades.py#L174). Insert the filter block ABOVE it but capture the pre-filter query for the excluded count:

```python
    if is_missed is not None:
        base_q = base_q.filter(Trade.is_missed.is_(is_missed))

    # Snapshot the query before PnL filters so we can count what they'd hide.
    pre_pnl_filter_q = base_q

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

    # Count closed trades the PnL filter just removed, within the same
    # account/symbol/date/status scope.
    pnl_filter_excluded_count = 0
    if breakeven_threshold > 0 or min_pnl is not None or max_pnl is not None:
        hide_clauses = []
        if breakeven_threshold > 0:
            hide_clauses.append(func.abs(NET_PNL) < breakeven_threshold)
        if min_pnl is not None:
            hide_clauses.append(NET_PNL < min_pnl)
        if max_pnl is not None:
            hide_clauses.append(NET_PNL > max_pnl)
        combined = hide_clauses[0]
        for c in hide_clauses[1:]:
            combined = combined | c
        pnl_filter_excluded_count = pre_pnl_filter_q.filter(
            Trade.profit_loss.isnot(None), combined
        ).count()

    total = base_q.count()
```

- [ ] **Step 3: Thread the excluded count through both return branches**

Find the empty-result branch near [backend/routers/trades.py:188](../../../backend/routers/trades.py#L188):

```python
    if not ids:
        return PaginatedTrades(items=[], total=total, page=page, pages=max(1, math.ceil(total / page_size)))
```

Replace with:

```python
    if not ids:
        return PaginatedTrades(
            items=[], total=total, page=page,
            pages=max(1, math.ceil(total / page_size)),
            pnl_filter_excluded_count=pnl_filter_excluded_count,
        )
```

Find the final `return PaginatedTrades(...)` near [backend/routers/trades.py:202](../../../backend/routers/trades.py#L202):

```python
    return PaginatedTrades(items=items, total=total, page=page, pages=max(1, math.ceil(total / page_size)))
```

Replace with:

```python
    return PaginatedTrades(
        items=items, total=total, page=page,
        pages=max(1, math.ceil(total / page_size)),
        pnl_filter_excluded_count=pnl_filter_excluded_count,
    )
```

- [ ] **Step 4: Run the failing tests and confirm they now pass**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/backend && python3 -m pytest tests/test_trades.py -k "pnl_filter" -v
```

Expected: all 8 `pnl_filter` tests PASS.

- [ ] **Step 5: Run the full trades + analytics test suites for regressions**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/backend && python3 -m pytest tests/test_trades.py tests/test_analytics_deep.py -v
```

Expected: all tests PASS (full suite was 28 analytics + N trades before changes).

- [ ] **Step 6: Commit**

```bash
git add backend/routers/trades.py
git commit -m "trades: PnL filter params (breakeven_threshold, min_pnl, max_pnl)"
```

---

## Task 4: Frontend — extend PaginatedTrades + useTrades

**Files:**
- Modify: `frontend/lib/queries.ts`

- [ ] **Step 1: Extend the interface**

Open [frontend/lib/queries.ts:6](../../../frontend/lib/queries.ts#L6). Change:

```typescript
export interface PaginatedTrades {
  items: Trade[];
  total: number;
  page: number;
  pages: number;
  pnl_filter_excluded_count: number;
}
```

- [ ] **Step 2: Extend `useTrades` signature**

Open [frontend/lib/queries.ts:179](../../../frontend/lib/queries.ts#L179). Replace the entire function:

```typescript
export function useTrades(
  accountId?: string,
  symbol?: string,
  page = 1,
  pageSize = 15,
  sortBy = "open_time",
  sortDir = "desc",
  status?: string,
  includeCancelled = false,
  fromDate?: string,
  toDate?: string,
  breakevenThreshold?: number,
  minPnl?: number,
  maxPnl?: number,
) {
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (symbol) params.set("symbol", symbol);
  if (status) params.set("status", status);
  if (includeCancelled) params.set("include_cancelled", "true");
  if (fromDate) params.set("from_date", fromDate);
  if (toDate) params.set("to_date", toDate);
  if (breakevenThreshold && breakevenThreshold > 0) params.set("breakeven_threshold", String(breakevenThreshold));
  if (minPnl !== undefined) params.set("min_pnl", String(minPnl));
  if (maxPnl !== undefined) params.set("max_pnl", String(maxPnl));
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  params.set("sort_by", sortBy);
  params.set("sort_dir", sortDir);

  return useQuery({
    queryKey: KEYS.trades(accountId, symbol, page, pageSize, sortBy, sortDir, status, includeCancelled, fromDate, toDate, breakevenThreshold ?? 0, minPnl ?? null, maxPnl ?? null),
    queryFn: () => api.get<PaginatedTrades>(`/trades/?${params}`).then((r) => r.data),
    staleTime: 1000 * 60,
  });
}
```

Note: `minPnl !== undefined` (not falsy-check) — `0` is a valid value and must be sent. `breakevenThreshold` only sends when `> 0` because 0 means disabled.

- [ ] **Step 3: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit
```

Expected: no new errors. Existing call sites still valid because the new params are optional.

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/queries.ts
git commit -m "queries: useTrades accepts PnL filter params"
```

---

## Task 5: Frontend — i18n keys

**Files:**
- Modify: `frontend/lib/i18n.ts`

- [ ] **Step 1: Add RU keys**

Open [frontend/lib/i18n.ts](../../../frontend/lib/i18n.ts). Grep for `"trades.cancelled"` — that is in the RU block. Add these lines right after it (the RU `trades.*` keys live around line 200-300):

```typescript
    "trades.pnlFilter": "Фильтр P&L",
    "trades.pnlFilterModeOff": "Выкл",
    "trades.pnlFilterModeBeBand": "Скрыть безубыток (±)",
    "trades.pnlFilterModeMinWinner": "Только прибыль ≥",
    "trades.pnlFilterModeMaxLoser": "Только убыток ≤ -",
    "trades.pnlFilterModeRange": "P&L в диапазоне",
    "trades.pnlFilterHidden": "Скрыто сделок: {count} — Показать",
    "trades.pnlFilterShown": "Скрыть фильтрованные сделки",
```

- [ ] **Step 2: Add EN keys**

Grep for the second occurrence of `"trades.cancelled"` (the EN block). Add right after it:

```typescript
    "trades.pnlFilter": "PnL filter",
    "trades.pnlFilterModeOff": "Off",
    "trades.pnlFilterModeBeBand": "Hide break-even (±)",
    "trades.pnlFilterModeMinWinner": "Min winner ≥",
    "trades.pnlFilterModeMaxLoser": "Max loser ≤ -",
    "trades.pnlFilterModeRange": "PnL range",
    "trades.pnlFilterHidden": "{count} trade(s) hidden — Show",
    "trades.pnlFilterShown": "Hide filtered trades",
```

- [ ] **Step 3: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit
```

Expected: no new errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/i18n.ts
git commit -m "i18n: trades PnL filter keys (RU/EN)"
```

---

## Task 6: Frontend — create the PnlFilter component

**Files:**
- Create: `frontend/app/dashboard/trades/PnlFilter.tsx`

- [ ] **Step 1: Write the component**

Create the file with this exact content:

```tsx
"use client";

import { useEffect, useRef, useState } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/useT";
import { useCurrency } from "@/lib/useCurrency";

export type PnlFilterMode = "off" | "be_band" | "min_winner" | "max_loser" | "range";

export type PnlFilterState = {
  mode: PnlFilterMode;
  beThreshold: number;   // magnitude, used by be_band
  minWinner: number;     // magnitude, used by min_winner
  maxLoser: number;      // magnitude (positive number), used by max_loser
  rangeMin: number;      // signed, used by range
  rangeMax: number;      // signed, used by range
};

export const DEFAULT_PNL_FILTER: PnlFilterState = {
  mode: "off",
  beThreshold: 0,
  minWinner: 0,
  maxLoser: 0,
  rangeMin: 0,
  rangeMax: 0,
};

type Props = {
  state: PnlFilterState;
  onChange: (next: PnlFilterState) => void;
};

// Small debounced numeric input. Keeps a local draft so typing "5.0" doesn't
// get clobbered to "5" while the parent state round-trips through a number.
function NumberField({
  value, onCommit, min,
}: { value: number; onCommit: (n: number) => void; min?: number }) {
  const [draft, setDraft] = useState(String(value));
  const focusedRef = useRef(false);

  useEffect(() => {
    if (!focusedRef.current) setDraft(String(value));
  }, [value]);

  useEffect(() => {
    const handle = setTimeout(() => {
      const parsed = parseFloat(draft);
      if (!Number.isFinite(parsed)) return;
      if (parsed !== value) onCommit(parsed);
    }, 300);
    return () => clearTimeout(handle);
  }, [draft, value, onCommit]);

  return (
    <Input
      type="number"
      inputMode="decimal"
      step="0.01"
      min={min}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onFocus={() => { focusedRef.current = true; }}
      onBlur={() => { focusedRef.current = false; }}
      className="w-24 h-9"
    />
  );
}

export function PnlFilter({ state, onChange }: Props) {
  const t = useT();
  const { symbol } = useCurrency();

  const setMode = (m: PnlFilterMode) => onChange({ ...state, mode: m });
  const setField = <K extends keyof PnlFilterState>(k: K, v: PnlFilterState[K]) =>
    onChange({ ...state, [k]: v });

  return (
    <div className="flex items-center gap-2 flex-wrap">
      <span className="text-sm text-muted-foreground whitespace-nowrap">{t("trades.pnlFilter")}:</span>
      <Select value={state.mode} onValueChange={(v) => setMode((v ?? "off") as PnlFilterMode)}>
        <SelectTrigger className="w-[200px] h-9">
          <SelectValue>{() => t(`trades.pnlFilterMode${state.mode === "off" ? "Off" : state.mode === "be_band" ? "BeBand" : state.mode === "min_winner" ? "MinWinner" : state.mode === "max_loser" ? "MaxLoser" : "Range"}`)}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="off" label={t("trades.pnlFilterModeOff")}>{t("trades.pnlFilterModeOff")}</SelectItem>
          <SelectItem value="be_band" label={t("trades.pnlFilterModeBeBand")}>{t("trades.pnlFilterModeBeBand")}</SelectItem>
          <SelectItem value="min_winner" label={t("trades.pnlFilterModeMinWinner")}>{t("trades.pnlFilterModeMinWinner")}</SelectItem>
          <SelectItem value="max_loser" label={t("trades.pnlFilterModeMaxLoser")}>{t("trades.pnlFilterModeMaxLoser")}</SelectItem>
          <SelectItem value="range" label={t("trades.pnlFilterModeRange")}>{t("trades.pnlFilterModeRange")}</SelectItem>
        </SelectContent>
      </Select>

      {state.mode === "be_band" && (
        <>
          <span className="text-sm text-muted-foreground">{symbol}</span>
          <NumberField value={state.beThreshold} min={0} onCommit={(v) => setField("beThreshold", v)} />
        </>
      )}
      {state.mode === "min_winner" && (
        <>
          <span className="text-sm text-muted-foreground">{symbol}</span>
          <NumberField value={state.minWinner} min={0} onCommit={(v) => setField("minWinner", v)} />
        </>
      )}
      {state.mode === "max_loser" && (
        <>
          <span className="text-sm text-muted-foreground">-{symbol}</span>
          <NumberField value={state.maxLoser} min={0} onCommit={(v) => setField("maxLoser", v)} />
        </>
      )}
      {state.mode === "range" && (
        <>
          <span className="text-sm text-muted-foreground">{symbol}</span>
          <NumberField value={state.rangeMin} onCommit={(v) => setField("rangeMin", v)} />
          <span className="text-sm text-muted-foreground">..</span>
          <NumberField value={state.rangeMax} onCommit={(v) => setField("rangeMax", v)} />
        </>
      )}
    </div>
  );
}

// Translates the active mode into the three API params for useTrades.
export function pnlFilterToParams(state: PnlFilterState): {
  breakevenThreshold?: number;
  minPnl?: number;
  maxPnl?: number;
} {
  switch (state.mode) {
    case "off":
      return {};
    case "be_band":
      return state.beThreshold > 0 ? { breakevenThreshold: state.beThreshold } : {};
    case "min_winner":
      return { minPnl: state.minWinner };
    case "max_loser":
      return { maxPnl: -state.maxLoser };
    case "range":
      return { minPnl: state.rangeMin, maxPnl: state.rangeMax };
  }
}
```

- [ ] **Step 2: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit
```

Expected: no new errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/app/dashboard/trades/PnlFilter.tsx
git commit -m "trades: PnlFilter component (mode dropdown + per-mode inputs)"
```

---

## Task 7: Frontend — wire the filter into the trades page

**Files:**
- Modify: `frontend/app/dashboard/trades/page.tsx`

- [ ] **Step 1: Add the import**

Open [frontend/app/dashboard/trades/page.tsx](../../../frontend/app/dashboard/trades/page.tsx). Near the existing local imports (around line 5), add:

```typescript
import { PnlFilter, pnlFilterToParams, DEFAULT_PNL_FILTER, type PnlFilterState } from "./PnlFilter";
```

- [ ] **Step 2: Add state**

Find the block of `useState` declarations in the trades page component (around line 1100, near `symbolFilter` and `accountFilter`). Add these two lines at the end of that block:

```typescript
  const [pnlFilter, setPnlFilter] = useState<PnlFilterState>(DEFAULT_PNL_FILTER);
  const [showHidden, setShowHidden] = useState(false);
```

- [ ] **Step 3: Wire into `useTrades`**

Find the `useTrades` call at [frontend/app/dashboard/trades/page.tsx:1176-1183](../../../frontend/app/dashboard/trades/page.tsx#L1176-L1183):

```typescript
  const { data, refetch } = useTrades(
    accountFilter || undefined,
    symbolFilterStr,
    page, pageSize, sortKey, sortDir,
    undefined, showCancelled,
    fromDate || undefined,
    toDate || undefined,
  );
```

Replace with:

```typescript
  const filterParams = showHidden ? {} : pnlFilterToParams(pnlFilter);
  const { data, refetch } = useTrades(
    accountFilter || undefined,
    symbolFilterStr,
    page, pageSize, sortKey, sortDir,
    undefined, showCancelled,
    fromDate || undefined,
    toDate || undefined,
    filterParams.breakevenThreshold,
    filterParams.minPnl,
    filterParams.maxPnl,
  );
```

- [ ] **Step 4: Render the filter in the filter row**

Find the filter row JSX. Look for the closing `</div>` at line 1635 — that's the end of the existing filter row's content (just before `(sortKey !== "open_time" ...` reset button). Insert the filter just BEFORE the reset button block, inside the filter row:

Find these lines around [frontend/app/dashboard/trades/page.tsx:1626-1634](../../../frontend/app/dashboard/trades/page.tsx#L1626-L1634):

```typescript
        {(sortKey !== "open_time" || sortDir !== "desc") && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => { setSortKey("open_time"); setSortDir("desc"); setPage(1); }}
          >
            {t("common.reset")}
          </Button>
        )}
```

Insert ABOVE that block:

```typescript
        <PnlFilter
          state={pnlFilter}
          onChange={(next) => {
            if (next.mode !== pnlFilter.mode) setShowHidden(false);
            setPnlFilter(next);
            setPage(1);
          }}
        />
```

The `if (next.mode !== ...)` check implements the spec rule "Switching mode resets `showHidden` to false". Typing into an input keeps the same mode, so `showHidden` is not reset.

- [ ] **Step 5: Render the "N hidden — Show" footer link**

Find the table footer near [frontend/app/dashboard/trades/page.tsx:1732](../../../frontend/app/dashboard/trades/page.tsx#L1732) — the `{/* DataTable footer */}` comment. Insert this block on the line just BEFORE that comment:

```tsx
      {pnlFilter.mode !== "off" && (showHidden || (data?.pnl_filter_excluded_count ?? 0) > 0) && (
        <div className="mt-2 text-xs text-muted-foreground">
          <button
            type="button"
            className="underline hover:no-underline"
            onClick={() => setShowHidden((v) => !v)}
          >
            {showHidden
              ? t("trades.pnlFilterShown")
              : t("trades.pnlFilterHidden").replace("{count}", String(data?.pnl_filter_excluded_count ?? 0))}
          </button>
        </div>
      )}
```

The two-part condition matters: when `showHidden=true`, the API call omits the filter so the server returns `pnl_filter_excluded_count: 0`. We still want the "Hide filtered trades" button visible while expanded so the user can collapse back — the `showHidden ||` half keeps it visible in that case.

- [ ] **Step 6: Type-check + lint**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit && npm run lint
```

Expected: no new errors.

- [ ] **Step 7: Commit**

```bash
git add frontend/app/dashboard/trades/page.tsx
git commit -m "trades: wire PnlFilter into trades page + hidden-count toggle"
```

---

## Task 8: Manual end-to-end verification

- [ ] **Step 1: Start the stack**

Backend (from repo root):
```
python3 -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend (separate terminal):
```
cd frontend && npm run dev
```

- [ ] **Step 2: Open `/dashboard/trades` and confirm baseline**

With the filter at "Off" (default), the table looks identical to before this change. Note total count.

- [ ] **Step 3: Test mode "Hide break-even"**

Pick "Hide break-even (±)" and type `5`. Within ~300ms total count drops by the number of closed trades with `|PnL| < 5`. Footer shows "N trades hidden — Show". Click to reveal — table grows back to original size, link flips to "Hide filtered trades". Click again to collapse.

- [ ] **Step 4: Test mode "Min winner"**

Switch to "Min winner ≥" and type `10`. `showHidden` automatically resets to `false` (spec rule). Table now shows only trades with `PnL ≥ 10`. Verify cancelled / missed / open trades (if any in scope) are still visible.

- [ ] **Step 5: Test mode "Max loser"**

Switch to "Max loser ≤ -" and type `10`. Table shows only trades with `PnL ≤ -10`. Footer link still works.

- [ ] **Step 6: Test mode "PnL range"**

Switch to "PnL range" and type `5` and `50`. Table shows only trades in [5, 50]. Try `50` then `5` (inverted) — table shows 0 closed trades, footer link reveals all hidden.

- [ ] **Step 7: Switch mode preserves earlier inputs**

Switch back to "Hide break-even" — your earlier `5` is still in the input. Switch to "Min winner" — your earlier `10` is still there. Spec ✓.

- [ ] **Step 8: Pagination + sorting respect the filter**

Sort by PnL desc, navigate to page 2 (if any). Confirm only filtered trades appear; the hidden ones don't bleed in from later pages.

- [ ] **Step 9: Reload — filter resets to Off**

Hit refresh. Filter goes back to "Off" (session-only persistence by design).

- [ ] **Step 10: Other pages unaffected**

Visit `/dashboard/analytics` — its own break-even filter at the bottom is independent and still at 0. Dashboard overview, calendar, journal — unchanged.

If anything misbehaves, fix and add a follow-up commit in the relevant earlier task.

---

## Out of scope (not implemented in this plan)

- Persistence (DB or localStorage).
- Sharing state with the analytics filter.
- Affecting open / cancelled / missed trades (always visible).
- Frontend tests (none of the other dashboard pages have Jest coverage; backend pytest covers the data layer).
