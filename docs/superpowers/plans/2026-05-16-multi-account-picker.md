# Multi-Account Picker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the single-select account picker with a grouped multi-select (Реальные / Бэк-тест) across analytics, dashboard, calendar, trades, and cancelled pages. AI panel's separate account picker is removed; the global picker drives AI generation too.

**Architecture:** Backend `account_id` query params accept CSV. Empty selection preserves the existing "all real accounts, no backtest" default. New shared `AccountMultiSelect` component reuses the grouping/checkbox pattern. `useDateAccountFilter` switches from a single string to a `Set<string>`; pages that maintain their own `accountFilter` state migrate in lockstep.

**Tech Stack:** FastAPI + SQLAlchemy on the backend; Next.js + TanStack Query + Tailwind on the frontend.

---

## File Map

**Backend:**
- Modify: [backend/routers/trades.py](../../../backend/routers/trades.py) — extend `account_id` parsing on `get_user_account_ids`, `/trades/`, `/trades/analytics`, `/trades/symbols`. Add helper `_parse_account_ids_csv`.
- Modify: [backend/tests/test_trades.py](../../../backend/tests/test_trades.py) — new tests for CSV parsing on list endpoint.
- Modify: [backend/tests/test_analytics_deep.py](../../../backend/tests/test_analytics_deep.py) — new test for CSV on analytics endpoint.

**Frontend:**
- Create: [frontend/components/AccountMultiSelect.tsx](../../../frontend/components/AccountMultiSelect.tsx) — new shared component.
- Modify: [frontend/lib/useDateAccountFilter.ts](../../../frontend/lib/useDateAccountFilter.ts) — `accountId: string` → `accountIds: Set<string>`; expose CSV in `params`.
- Modify: [frontend/app/dashboard/analytics/AnalyticsContent.tsx](../../../frontend/app/dashboard/analytics/AnalyticsContent.tsx) — swap `<Select>` for `<AccountMultiSelect>`. Pass global selection as `initialAccountIds` to `useAIFilter`.
- Modify: [frontend/app/dashboard/page.tsx](../../../frontend/app/dashboard/page.tsx) — swap account `<Select>`. Two consumer call sites already use `filter.params.accountId`.
- Modify: [frontend/app/dashboard/calendar/page.tsx](../../../frontend/app/dashboard/calendar/page.tsx) — local `accountFilter` state → `accountFilters: Set<string>`. Swap `<Select>`.
- Modify: [frontend/app/dashboard/trades/page.tsx](../../../frontend/app/dashboard/trades/page.tsx) — local `accountFilter` state → `accountFilters: Set<string>`. Swap `<Select>`.
- Modify: [frontend/app/dashboard/cancelled/page.tsx](../../../frontend/app/dashboard/cancelled/page.tsx) — same shape change.
- Modify: [frontend/app/dashboard/analytics/AIFilterPanel.tsx](../../../frontend/app/dashboard/analytics/AIFilterPanel.tsx) — remove account picker UI; `selectedAccountIds` becomes a derived prop seeded from outside.

---

## Task 1: Backend — CSV parser helper

**Files:**
- Modify: `backend/routers/trades.py`

- [ ] **Step 1: Add the CSV parser helper near the existing `get_user_account_ids`**

Open [backend/routers/trades.py](../../../backend/routers/trades.py). Just above the existing `get_user_account_ids` function (around line 57), add:

```python
def _parse_account_ids_csv(raw: Optional[str]) -> Optional[list[int]]:
    """Parse a `?account_id=12,15,18` CSV into a deduplicated list of ints.

    Returns None when the param is absent or empty after parsing. Silently
    drops non-integer tokens so a malformed CSV doesn't 500 — the caller
    falls back to "all accounts" in that case, matching the empty-param
    semantics. Capped at 100 IDs to defend against pathological inputs.
    """
    if not raw:
        return None
    seen: set[int] = set()
    out: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            v = int(token)
        except ValueError:
            continue
        if v in seen:
            continue
        seen.add(v)
        out.append(v)
        if len(out) >= 100:
            break
    return out or None
```

- [ ] **Step 2: Verify import doesn't break**

Run:
```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal && python3 -c "from backend.routers.trades import _parse_account_ids_csv; print(_parse_account_ids_csv('1,2,3'), _parse_account_ids_csv(''), _parse_account_ids_csv(None), _parse_account_ids_csv('1,abc,2,,3'))"
```

Expected: `[1, 2, 3] None None [1, 2, 3]`

- [ ] **Step 3: Commit**

```bash
git add backend/routers/trades.py
git commit -m "trades: CSV account-id parser helper"
```

---

## Task 2: Backend — extend `get_user_account_ids` dependency

**Files:**
- Modify: `backend/routers/trades.py`

- [ ] **Step 1: Change the param type and resolution logic**

Find the existing function at [backend/routers/trades.py:57](../../../backend/routers/trades.py#L57) and replace it:

```python
def get_user_account_ids(
    user: User = Depends(get_effective_user),
    db: Session = Depends(get_db),
    account_id: Optional[str] = Query(None),
    include_backtest: bool = Query(False),
) -> list[int]:
    """Account IDs owned by the user. By default backtest accounts are
    excluded so global aggregates (Trades table, analytics, calendar) only
    reflect real trading. Opt-ins reverse the filter:
      - ``account_id=<csv>`` — explicit scope (single or comma-separated).
        When set, returns *all* the user's accounts so the endpoint's own
        ``account_id`` filter can land on any of them, including backtest.
      - ``include_backtest=true`` — keep backtest in the global "all" scope.
    """
    parsed_ids = _parse_account_ids_csv(account_id)
    q = db.query(Account.id).filter(Account.user_id == user.id)
    if parsed_ids is None and not include_backtest:
        q = q.filter(Account.is_backtest.is_(False))
    return [a.id for a in q.all()]
```

The key change: `account_id` is now `Optional[str]` (was `Optional[int]`), parsed via the new helper. When the CSV resolves to a non-empty list, we treat it as explicit scope and skip the backtest filter — same protection rule as before.

- [ ] **Step 2: Verify no syntax errors**

Run:
```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal && python3 -c "from backend.routers.trades import get_user_account_ids; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add backend/routers/trades.py
git commit -m "trades: get_user_account_ids accepts CSV account scope"
```

---

## Task 3: Backend — extend `/trades/symbols`

**Files:**
- Modify: `backend/routers/trades.py`

- [ ] **Step 1: Change the param type + apply CSV filter**

Find `@router.get("/symbols", ...)` around [backend/routers/trades.py:109](../../../backend/routers/trades.py#L109). Replace the signature + body:

```python
@router.get("/symbols", response_model=List[str])
def get_symbols(
    account_id: Optional[str] = Query(None),
    account_ids: list[int] = Depends(get_user_account_ids),
    user: User = Depends(get_effective_user),
    db: Session = Depends(get_db),
):
    """Return all distinct symbols, optionally filtered by account scope."""
    parsed = _parse_account_ids_csv(account_id)
    ids = parsed if parsed else account_ids
    # Trim to ids actually owned by the user (defense in depth — `account_ids`
    # already contains only owned IDs, but the CSV could have stale entries).
    owned = set(account_ids)
    ids = [i for i in ids if i in owned] or account_ids
    rows = db.query(Trade.symbol).filter(
        Trade.account_id.in_(ids),
    ).distinct().order_by(Trade.symbol).all()
    return [r[0] for r in rows]
```

Note: `account_ids` dependency still parses the same `account_id` query param, so the dependency-injected list and the parsed CSV are computed twice from the same input. That's fine — `get_user_account_ids` decides the "scope = these accounts" semantic, and we narrow further only if explicitly asked.

- [ ] **Step 2: Commit**

```bash
git add backend/routers/trades.py
git commit -m "trades: /symbols accepts CSV account_id"
```

---

## Task 4: Backend — extend `GET /trades/` (list)

**Files:**
- Modify: `backend/routers/trades.py`

- [ ] **Step 1: Change the param type and switch to CSV-aware filter**

Find the `get_trades` route at [backend/routers/trades.py:124](../../../backend/routers/trades.py#L124). Change the `account_id` parameter type:

```python
@router.get("/", response_model=PaginatedTrades)
def get_trades(
    account_id: Optional[str] = Query(None),
```

Then find the existing filter application a few lines below (around line 144):

```python
    base_q = db.query(Trade).filter(Trade.account_id.in_(user_account_ids))
    if account_id:
        base_q = base_q.filter(Trade.account_id == account_id)
```

Replace with:

```python
    base_q = db.query(Trade).filter(Trade.account_id.in_(user_account_ids))
    parsed_account_ids = _parse_account_ids_csv(account_id)
    if parsed_account_ids:
        base_q = base_q.filter(Trade.account_id.in_(parsed_account_ids))
```

- [ ] **Step 2: Commit**

```bash
git add backend/routers/trades.py
git commit -m "trades: GET /trades/ accepts CSV account_id"
```

---

## Task 5: Backend — extend `GET /trades/analytics`

**Files:**
- Modify: `backend/routers/trades.py`

- [ ] **Step 1: Change param type + filter logic**

Find `get_analytics` at [backend/routers/trades.py:274](../../../backend/routers/trades.py#L274). Change the param:

```python
@router.get("/analytics", response_model=AnalyticsSummary)
def get_analytics(
    account_id: Optional[str] = Query(None),
```

Then find the existing account filter application a few lines below (in the `acct_filter` build block):

```python
    acct_filter = [Trade.account_id.in_(user_account_ids)]
    if account_id:
        acct_filter.append(Trade.account_id == account_id)
```

Replace with:

```python
    acct_filter = [Trade.account_id.in_(user_account_ids)]
    parsed_account_ids = _parse_account_ids_csv(account_id)
    if parsed_account_ids:
        acct_filter.append(Trade.account_id.in_(parsed_account_ids))
```

- [ ] **Step 2: Commit**

```bash
git add backend/routers/trades.py
git commit -m "trades: analytics endpoint accepts CSV account_id"
```

---

## Task 6: Backend — failing tests for CSV scope

**Files:**
- Modify: `backend/tests/test_trades.py`

- [ ] **Step 1: Append CSV-scope tests at the end of the file**

Add the following block to the end of [backend/tests/test_trades.py](../../../backend/tests/test_trades.py):

```python


# ---------------------------------------------------------------------------
# Multi-account scope (account_id accepts CSV)
# ---------------------------------------------------------------------------

def test_get_trades_csv_account_filter(client, auth_headers, account):
    """account_id=A,B returns only trades from accounts A and B."""
    aid = account["id"]
    # Create a second account
    resp = client.post(
        "/api/accounts/",
        json={"name": "Second", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    aid2 = resp.json()["id"]
    # Create third account that should NOT appear in the filtered result
    resp = client.post(
        "/api/accounts/",
        json={"name": "Third", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    aid3 = resp.json()["id"]

    # One trade per account
    for acc in (aid, aid2, aid3):
        client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": acc, "symbol": f"SYM{acc}"}, headers=auth_headers)

    # Single-ID CSV (back-compat with old single-int format)
    single = client.get(f"/api/trades/?account_id={aid}", headers=auth_headers).json()
    assert single["total"] == 1

    # Two-ID CSV: only those two trades visible
    csv_two = client.get(f"/api/trades/?account_id={aid},{aid2}", headers=auth_headers).json()
    assert csv_two["total"] == 2
    returned_aids = {t["account_id"] for t in csv_two["items"]}
    assert returned_aids == {aid, aid2}

    # No filter: all three visible (back-compat default)
    all_trades = client.get("/api/trades/", headers=auth_headers).json()
    assert all_trades["total"] == 3


def test_get_trades_csv_silently_ignores_unowned_ids(client, auth_headers, account):
    """A CSV with one owned + one foreign ID returns only the owned trades."""
    aid = account["id"]
    client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": aid}, headers=auth_headers)
    data = client.get(f"/api/trades/?account_id={aid},99999", headers=auth_headers).json()
    assert data["total"] == 1
    assert data["items"][0]["account_id"] == aid


def test_get_trades_csv_malformed_falls_back_to_all(client, auth_headers, account):
    """`account_id=abc,xyz` parses to no valid IDs → treated as empty, all
    accounts visible (existing 'no filter' semantics)."""
    aid = account["id"]
    client.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": aid}, headers=auth_headers)
    data = client.get("/api/trades/?account_id=abc,xyz", headers=auth_headers).json()
    assert data["total"] == 1
```

- [ ] **Step 2: Run the tests and confirm they pass**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/backend && python3 -m pytest tests/test_trades.py -k "csv" -v
```

Expected: all 3 new tests PASS (implementation from Task 4 is already in place).

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_trades.py
git commit -m "test: CSV account-id scope on /trades/ endpoint"
```

---

## Task 7: Backend — analytics CSV scope test

**Files:**
- Modify: `backend/tests/test_analytics_deep.py`

- [ ] **Step 1: Append the analytics CSV test**

Add to the end of [backend/tests/test_analytics_deep.py](../../../backend/tests/test_analytics_deep.py):

```python


def test_analytics_csv_account_scope(client, auth_headers, account):
    """analytics?account_id=A,B aggregates over both accounts only."""
    aid = account["id"]
    resp = client.post(
        "/api/accounts/",
        json={"name": "Second", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    aid2 = resp.json()["id"]
    resp = client.post(
        "/api/accounts/",
        json={"name": "Third", "currency": "USD", "initial_balance": 1000},
        headers=auth_headers,
    )
    aid3 = resp.json()["id"]

    _create_trades(client, auth_headers, [
        make_trade(aid,  "EURUSD", "buy", 1.10, 1.20, 1, 100.0, "2026-01-02T10:00:00"),
        make_trade(aid2, "EURUSD", "buy", 1.10, 1.20, 1,  50.0, "2026-01-03T10:00:00"),
        make_trade(aid3, "EURUSD", "buy", 1.10, 1.20, 1, 999.0, "2026-01-04T10:00:00"),  # excluded
    ])

    data = client.get(f"/api/trades/analytics?account_id={aid},{aid2}", headers=auth_headers).json()
    assert data["total_trades"] == 2
    assert data["total_profit_loss"] == 150.0
```

- [ ] **Step 2: Run and confirm**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/backend && python3 -m pytest tests/test_analytics_deep.py -k "csv_account_scope" -v
```

Expected: PASS.

- [ ] **Step 3: Run full backend test suite for regressions**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/backend && python3 -m pytest tests/test_trades.py tests/test_analytics_deep.py -q
```

Expected: all green.

- [ ] **Step 4: Commit**

```bash
git add backend/tests/test_analytics_deep.py
git commit -m "test: CSV account-id scope on analytics endpoint"
```

---

## Task 8: Frontend — create `AccountMultiSelect` component

**Files:**
- Create: `frontend/components/AccountMultiSelect.tsx`

- [ ] **Step 1: Write the component**

Create the file with this exact content:

```tsx
"use client";

import { useRef, useState } from "react";
import { ChevronDown, Check } from "lucide-react";
import { useT } from "@/lib/useT";
import type { Account } from "@/lib/types";

type Props = {
  accounts: Account[];
  selected: Set<string>;
  onChange: (next: Set<string>) => void;
  className?: string;
};

/** Multi-select dropdown grouped by Real / Backtest. Empty selection
 *  semantically equals "all real accounts" — the backend default. Group
 *  headers act as bulk-toggle for that group. */
export function AccountMultiSelect({ accounts, selected, onChange, className }: Props) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const btnRef = useRef<HTMLDivElement>(null);

  const real = accounts.filter((a) => !a.is_backtest);
  const backtest = accounts.filter((a) => a.is_backtest);
  const flat = accounts.length <= 3;

  const filteredReal = real.filter((a) => a.name.toLowerCase().includes(search.toLowerCase()));
  const filteredBacktest = backtest.filter((a) => a.name.toLowerCase().includes(search.toLowerCase()));

  const toggle = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    onChange(next);
  };

  const toggleGroup = (group: Account[]) => {
    const ids = group.map((a) => String(a.id));
    const allOn = ids.every((i) => selected.has(i));
    const next = new Set(selected);
    if (allOn) ids.forEach((i) => next.delete(i));
    else ids.forEach((i) => next.add(i));
    onChange(next);
  };

  const labelText = () => {
    if (selected.size === 0) return t("filters.allAccounts");
    return accounts
      .filter((a) => selected.has(String(a.id)))
      .map((a) => a.name)
      .join(", ");
  };

  return (
    <div className={`relative ${className ?? ""}`} ref={btnRef}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-left flex items-center justify-between gap-2"
      >
        <span className={`truncate ${selected.size > 0 ? "text-foreground" : "text-muted-foreground"}`}>
          {labelText()}
        </span>
        <ChevronDown size={14} className="text-muted-foreground shrink-0" />
      </button>
      {open && btnRef.current && (() => {
        const rect = btnRef.current!.getBoundingClientRect();
        const spaceBelow = window.innerHeight - rect.bottom - 8;
        const spaceAbove = rect.top - 8;
        const flipUp = spaceBelow < 240 && spaceAbove > spaceBelow;
        const maxH = Math.max(160, Math.min(360, flipUp ? spaceAbove : spaceBelow));
        const posStyle = flipUp
          ? { bottom: window.innerHeight - rect.top + 4, left: rect.left, width: Math.max(rect.width, 220), maxHeight: maxH }
          : { top: rect.bottom + 4, left: rect.left, width: Math.max(rect.width, 220), maxHeight: maxH };
        return (
          <>
            <div className="fixed inset-0 z-[100]" onClick={() => { setOpen(false); setSearch(""); }} />
            <div className="fixed rounded-lg border border-border bg-popover shadow-xl z-[101] flex flex-col" style={posStyle}>
              {accounts.length > 7 && (
                <div className="p-1.5 border-b border-border shrink-0">
                  <input
                    autoFocus
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder={t("filters.searchAccount")}
                    className="w-full px-2.5 py-1.5 rounded-md bg-muted text-sm outline-none placeholder:text-muted-foreground"
                  />
                </div>
              )}
              <div className="overflow-y-auto p-1">
                {flat ? (
                  // Flat list for tiny account counts: no group headers.
                  accounts.map((a) => (
                    <Row key={a.id} account={a} checked={selected.has(String(a.id))} onClick={() => toggle(String(a.id))} />
                  ))
                ) : (
                  <>
                    {filteredReal.length > 0 && (
                      <>
                        <GroupHeader
                          label={t("filters.accountsReal")}
                          allOn={filteredReal.every((a) => selected.has(String(a.id)))}
                          onClick={() => toggleGroup(filteredReal)}
                        />
                        {filteredReal.map((a) => (
                          <Row key={a.id} account={a} checked={selected.has(String(a.id))} onClick={() => toggle(String(a.id))} indent />
                        ))}
                      </>
                    )}
                    {filteredBacktest.length > 0 && (
                      <>
                        <GroupHeader
                          label={t("filters.accountsBacktest")}
                          allOn={filteredBacktest.every((a) => selected.has(String(a.id)))}
                          onClick={() => toggleGroup(filteredBacktest)}
                        />
                        {filteredBacktest.map((a) => (
                          <Row key={a.id} account={a} checked={selected.has(String(a.id))} onClick={() => toggle(String(a.id))} indent />
                        ))}
                      </>
                    )}
                  </>
                )}
              </div>
            </div>
          </>
        );
      })()}
    </div>
  );
}

function GroupHeader({ label, allOn, onClick }: { label: string; allOn: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="w-full text-left px-2 py-1.5 text-xs font-semibold text-muted-foreground hover:bg-muted rounded-md flex items-center gap-2"
    >
      <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${allOn ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
        {allOn && <Check size={10} className="text-primary-foreground" />}
      </span>
      {label}
    </button>
  );
}

function Row({ account, checked, onClick, indent }: { account: Account; checked: boolean; onClick: () => void; indent?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full text-left ${indent ? "pl-7 pr-2" : "px-3"} py-1.5 rounded-md text-sm flex items-center gap-2 transition-colors ${checked ? "bg-primary/10 text-primary" : "text-foreground hover:bg-muted"}`}
    >
      <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${checked ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
        {checked && <Check size={10} className="text-primary-foreground" />}
      </span>
      <span className="truncate">{account.name}</span>
    </button>
  );
}
```

- [ ] **Step 2: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/components/AccountMultiSelect.tsx
git commit -m "components: AccountMultiSelect (grouped Real/Backtest dropdown)"
```

---

## Task 9: Frontend — i18n keys

**Files:**
- Modify: `frontend/lib/i18n.ts`

- [ ] **Step 1: Find the RU block and add three keys**

Open [frontend/lib/i18n.ts](../../../frontend/lib/i18n.ts) and locate the RU block (around line 140 where other `trades.*` keys live). Just after `"trades.cancelled":`, add a new group with three keys:

```typescript
    "filters.allAccounts": "Все счета",
    "filters.accountsReal": "Реальные",
    "filters.accountsBacktest": "Бэк-тест",
    "filters.searchAccount": "Поиск…",
```

- [ ] **Step 2: Find the EN block and add the same keys**

Locate the second occurrence of `"trades.cancelled":` (the EN block) and add right after it:

```typescript
    "filters.allAccounts": "All accounts",
    "filters.accountsReal": "Real",
    "filters.accountsBacktest": "Backtest",
    "filters.searchAccount": "Search…",
```

- [ ] **Step 3: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/i18n.ts
git commit -m "i18n: account multi-select keys (RU/EN)"
```

---

## Task 10: Frontend — migrate `useDateAccountFilter` to Set

**Files:**
- Modify: `frontend/lib/useDateAccountFilter.ts`

- [ ] **Step 1: Rewrite the file**

Replace the entire contents of [frontend/lib/useDateAccountFilter.ts](../../../frontend/lib/useDateAccountFilter.ts) with:

```typescript
"use client";
import { useState } from "react";

// Shared state hook for the "date range + account" filter that the dashboard
// overview, calendar, analytics, and trades pages all duplicated. The hook
// owns three pieces of state and exposes:
//   - raw values for direct binding to inputs
//   - `params` with empty strings normalised to undefined and the account
//     set serialized to CSV (so it drops into useAnalytics()/useTrades() as-is)
//   - `hasActive` for showing the "clear" button
//   - `clear()` to reset everything at once

export interface DateAccountFilter {
  accountIds: Set<string>;
  setAccountIds: (ids: Set<string>) => void;
  fromDate: string;
  setFromDate: (d: string) => void;
  toDate: string;
  setToDate: (d: string) => void;
  hasActive: boolean;
  clear: () => void;
  /** Empty values normalised to undefined; account set serialized to CSV. */
  params: {
    accountId: string | undefined;
    fromDate: string | undefined;
    toDate: string | undefined;
  };
}

export function useDateAccountFilter(): DateAccountFilter {
  const [accountIds, setAccountIds] = useState<Set<string>>(new Set());
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const hasActive = !!(fromDate || toDate || accountIds.size > 0);
  const clear = () => { setAccountIds(new Set()); setFromDate(""); setToDate(""); };
  const accountCsv = accountIds.size > 0 ? [...accountIds].join(",") : undefined;
  return {
    accountIds, setAccountIds,
    fromDate, setFromDate,
    toDate, setToDate,
    hasActive,
    clear,
    params: {
      accountId: accountCsv,
      fromDate: fromDate || undefined,
      toDate: toDate || undefined,
    },
  };
}
```

Key contract preservation: `params.accountId` is still a single `string | undefined` — now containing CSV instead of one ID — so existing call sites that read `filter.params.accountId` need no change.

- [ ] **Step 2: Type-check (expect 2 errors)**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit 2>&1 | head -20
```

Expected: two errors in files that read the old `accountId`/`setAccountId` properties — `app/dashboard/page.tsx` and `app/dashboard/analytics/AnalyticsContent.tsx`. These will be fixed in the next tasks.

- [ ] **Step 3: Commit**

```bash
git add frontend/lib/useDateAccountFilter.ts
git commit -m "useDateAccountFilter: switch accountId string to accountIds Set"
```

---

## Task 11: Frontend — analytics page swap

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx`

- [ ] **Step 1: Add the import**

Find the existing imports near the top of [frontend/app/dashboard/analytics/AnalyticsContent.tsx](../../../frontend/app/dashboard/analytics/AnalyticsContent.tsx). Add this line after the other component imports (around line 5-7):

```tsx
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
```

- [ ] **Step 2: Find the old `accountId` destructure + `<Select>` usage**

Search for `accountId, setAccountId` (likely around line 1078-1080):

```tsx
const { accountId, setAccountId, fromDate, setFromDate, toDate, setToDate } = filter;
```

Replace with:

```tsx
const { accountIds, setAccountIds, fromDate, setFromDate, toDate, setToDate } = filter;
```

- [ ] **Step 3: Replace the account `<Select>` JSX**

Find the existing account Select around line 1162-1170:

```tsx
<Select value={accountId || null} onValueChange={(v) => setAccountId(v === "all" ? "" : v ?? "")}>
  <SelectTrigger className="w-[140px] sm:w-[180px]">
    <SelectValue placeholder={t("analytics.allAccounts")}>{(value: string) => { const a = accounts.find(x => String(x.id) === value); return a ? a.name : t("analytics.allAccounts"); }}</SelectValue>
  </SelectTrigger>
  <SelectContent>
    <SelectItem value="all" label={t("analytics.allAccounts")}>{t("analytics.allAccounts")}</SelectItem>
    {accounts.map((acc) => <SelectItem key={acc.id} value={String(acc.id)}>{acc.name}</SelectItem>)}
  </SelectContent>
</Select>
```

Replace with:

```tsx
<AccountMultiSelect
  accounts={accounts}
  selected={accountIds}
  onChange={setAccountIds}
  className="w-[140px] sm:w-[260px]"
/>
```

- [ ] **Step 4: Update the local `accountId` const that some sections still reference**

Search for `const accountId = ` further down in the file. Around line 1094-1100 there's likely a derivation like:

```tsx
const accountId = filter.accountId;
```

or it's used directly via `filter.params.accountId`. The `filter.params.accountId` form is fine (already CSV-aware). Any direct `filter.accountId` read becomes:

```tsx
const accountId = filter.params.accountId;  // CSV string | undefined
```

Search the file for any remaining `filter.accountId` (the property, not `filter.params.accountId`) and replace with `filter.params.accountId`.

- [ ] **Step 5: Update `useAIFilter` seed to use CSV**

Find where `useAIFilter` is called (search `useAIFilter(`). It currently receives `initialAccountIds: number[]` from somewhere. Update the seed:

```tsx
const aiFilter = useAIFilter({
  initialAccountIds: filter.accountIds.size > 0
    ? [...filter.accountIds].map((s) => Number(s)).filter((n) => Number.isFinite(n))
    : [],
});
```

(Keep the rest of the surrounding code intact — this is only the `initialAccountIds` line.)

- [ ] **Step 6: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit 2>&1 | head -10
```

Expected: errors in the remaining unmigrated pages, but the analytics file should be clean.

- [ ] **Step 7: Commit**

```bash
git add frontend/app/dashboard/analytics/AnalyticsContent.tsx
git commit -m "analytics: account multi-select"
```

---

## Task 12: Frontend — dashboard overview page swap

**Files:**
- Modify: `frontend/app/dashboard/page.tsx`

- [ ] **Step 1: Add import**

Add to the existing imports near the top:

```tsx
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
```

- [ ] **Step 2: Update the destructure**

Find `const { accountId, setAccountId, ... } = filter;` (around line 40). Replace `accountId, setAccountId` with `accountIds, setAccountIds`:

```tsx
const { accountIds, setAccountIds, fromDate, setFromDate, toDate, setToDate } = filter;
```

- [ ] **Step 3: Find and replace the account `<Select>`**

Search for `<Select` after the destructure (overview page typically has the picker in its header). Replace the Select block with:

```tsx
<AccountMultiSelect
  accounts={accounts}
  selected={accountIds}
  onChange={setAccountIds}
  className="w-[140px] sm:w-[260px]"
/>
```

- [ ] **Step 4: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit 2>&1 | head -10
```

Expected: no errors in this file. Other pages still pending.

- [ ] **Step 5: Commit**

```bash
git add frontend/app/dashboard/page.tsx
git commit -m "dashboard: account multi-select"
```

---

## Task 13: Frontend — trades page swap

**Files:**
- Modify: `frontend/app/dashboard/trades/page.tsx`

The trades page maintains its own local `accountFilter` string state (it doesn't use `useDateAccountFilter`).

- [ ] **Step 1: Add import**

```tsx
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
```

- [ ] **Step 2: Change the state shape**

Find `const [accountFilter, setAccountFilter] = useState("");` around line 1105. Replace with:

```tsx
const [accountFilters, setAccountFilters] = useState<Set<string>>(new Set());
```

- [ ] **Step 3: Update the `useTrades` accountId derivation**

Find the existing `accountId: accountFilter || undefined,` in the `useTrades` options call. Replace with:

```tsx
accountId: accountFilters.size > 0 ? [...accountFilters].join(",") : undefined,
```

Note: `useTrades` already takes `accountId` as a string; the CSV is just a different string format that the backend now parses.

- [ ] **Step 4: Replace the `<Select>` JSX**

Find the account `<Select value={accountFilter || null} ...>` JSX in the filter row (around line 1586). Replace the whole `<Select>` element with:

```tsx
<AccountMultiSelect
  accounts={accounts}
  selected={accountFilters}
  onChange={(s) => { setAccountFilters(s); setPage(1); }}
  className="w-[140px] sm:w-[180px]"
/>
```

- [ ] **Step 5: Update useSymbols call**

Find `useSymbols(accountFilter || undefined)` and replace:

```tsx
useSymbols(accountFilters.size > 0 ? [...accountFilters].join(",") : undefined)
```

Also: the trades page has imports like CSV/XLSX that operate on a single account (TradeModal, ExportModal). Those single-account flows are unrelated to the filter and should NOT be migrated — they're per-trade scope, not per-view-scope. Leave their `accountId` props alone.

- [ ] **Step 6: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit 2>&1 | head -10
```

Expected: no errors in this file.

- [ ] **Step 7: Commit**

```bash
git add frontend/app/dashboard/trades/page.tsx
git commit -m "trades: account multi-select"
```

---

## Task 14: Frontend — calendar page swap

**Files:**
- Modify: `frontend/app/dashboard/calendar/page.tsx`

- [ ] **Step 1: Add import**

```tsx
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
```

- [ ] **Step 2: Find local account state**

The calendar page maintains its own `accountId` state. Search for `useState("")` near accounts/filters. Find:

```tsx
const [accountId, setAccountId] = useState("");
```

Replace with:

```tsx
const [accountIds, setAccountIds] = useState<Set<string>>(new Set());
```

- [ ] **Step 3: Update `useTrades` calls**

Find each `useTrades({ ... accountId: accountId || undefined, ... })` call site and replace the relevant property with:

```tsx
accountId: accountIds.size > 0 ? [...accountIds].join(",") : undefined,
```

There may be 1-3 such call sites. Update all of them.

- [ ] **Step 4: Replace the `<Select>` JSX**

Find the account `<Select>` in the filter row. Replace with:

```tsx
<AccountMultiSelect
  accounts={accounts}
  selected={accountIds}
  onChange={setAccountIds}
  className="w-[140px] sm:w-[200px]"
/>
```

- [ ] **Step 5: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit 2>&1 | head -10
```

Expected: no errors in this file.

- [ ] **Step 6: Commit**

```bash
git add frontend/app/dashboard/calendar/page.tsx
git commit -m "calendar: account multi-select"
```

---

## Task 15: Frontend — cancelled page swap

**Files:**
- Modify: `frontend/app/dashboard/cancelled/page.tsx`

- [ ] **Step 1: Add import**

```tsx
import { AccountMultiSelect } from "@/components/AccountMultiSelect";
```

- [ ] **Step 2: Change the state shape**

Find `const [accountFilter, setAccountFilter] = useState("");` (line 16). Replace:

```tsx
const [accountFilters, setAccountFilters] = useState<Set<string>>(new Set());
```

- [ ] **Step 3: Update the `useTrades` call**

Find `accountId: accountFilter || undefined,` in the `useTrades` options. Replace:

```tsx
accountId: accountFilters.size > 0 ? [...accountFilters].join(",") : undefined,
```

- [ ] **Step 4: Replace the `<Select>`**

Find the account Select around line 52. Replace with:

```tsx
<AccountMultiSelect
  accounts={accounts}
  selected={accountFilters}
  onChange={setAccountFilters}
  className="w-[140px] sm:w-[200px]"
/>
```

- [ ] **Step 5: Type-check + commit**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit 2>&1 | head -5
```

Expected: no errors in this file.

```bash
git add frontend/app/dashboard/cancelled/page.tsx
git commit -m "cancelled: account multi-select"
```

---

## Task 16: Frontend — remove AI panel's account picker

**Files:**
- Modify: `frontend/app/dashboard/analytics/AIFilterPanel.tsx`

- [ ] **Step 1: Remove account-related state from `useAIFilter`**

Open [frontend/app/dashboard/analytics/AIFilterPanel.tsx](../../../frontend/app/dashboard/analytics/AIFilterPanel.tsx).

The interface contract change: `selectedAccountIds` stays on the AIFilter type because the consuming AI hooks (`useGenerateAIAnalysis`, etc.) still need the CSV value for the backend call. BUT we drop the in-panel UI and the setter — callers seed via `useAIFilter({ initialAccountIds })` and never change it after.

In the interface declaration, drop `setSelectedAccountIds`:

```typescript
export interface AIFilter {
  filterMode: "all" | "filtered";
  setFilterMode: (m: "all" | "filtered") => void;
  dateFrom: string;
  setDateFrom: (s: string) => void;
  dateTo: string;
  setDateTo: (s: string) => void;
  selectedSymbols: string[];
  setSelectedSymbols: (s: string[]) => void;
  selectedAccountIds: number[];
  includeMissed: boolean;
  setIncludeMissed: (v: boolean) => void;
  buildParams: () => { date_from?: string; date_to?: string; symbol?: string; account_ids?: string; include_missed: boolean };
}
```

In the `useAIFilter` body, drop the `setSelectedAccountIds` setter from the returned object (the `useState` call stays — we still hold the value, just don't expose a setter):

```typescript
  return {
    filterMode, setFilterMode,
    dateFrom, setDateFrom,
    dateTo, setDateTo,
    selectedSymbols, setSelectedSymbols,
    selectedAccountIds,
    includeMissed, setIncludeMissed,
    buildParams,
  };
```

- [ ] **Step 2: Remove the in-panel account picker UI**

In the `AIFilterPanel` component body (after the date inputs in the "filtered" mode block), find and DELETE the entire account picker block — from `{accounts.length > 1 && (` down to its matching closing `)}` (the section around line 140-195). This is the block that renders the account dropdown button + popover.

Also delete the now-unused locals near the top of the component:

```tsx
const [acctOpen, setAcctOpen] = useState(false);
const [acctSearch, setAcctSearch] = useState("");
const acctBtnRef = useRef<HTMLDivElement>(null);
const { data: accounts = [] } = useAccounts();
```

Delete the helper functions too if they're no longer referenced:

```tsx
const toggleAccount = (id: number) => { ... };
const accountsLabel = ...;
```

Also delete the `useAccounts` import if no longer used.

- [ ] **Step 3: Type-check**

```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npx tsc --noEmit 2>&1 | head -10
```

Expected: no errors. The AI tabs will now use whatever `initialAccountIds` was passed when `useAIFilter` was constructed in `AnalyticsContent.tsx` (Task 11).

- [ ] **Step 4: Commit**

```bash
git add frontend/app/dashboard/analytics/AIFilterPanel.tsx
git commit -m "AIFilterPanel: remove account picker (global picker drives now)"
```

---

## Task 17: Manual end-to-end verification

- [ ] **Step 1: Start the stack**

Backend:
```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal && python3 -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend:
```
cd /Users/vladk/Desktop/CodeS/dnevnik_trade/trading-journal/frontend && npm run dev
```

- [ ] **Step 2: Verify each page**

- Open `/dashboard/analytics`: picker shows two groups (Реальные / Бэк-тест). Pick 2 accounts — headline stats reflect both.
- Tick the "Реальные" group header: all real accounts toggle on; click again — all toggle off.
- Open `/dashboard`: same picker; numbers match analytics for the same selection.
- Open `/dashboard/calendar`: same picker; calendar shows trades from selected accounts.
- Open `/dashboard/trades`: same picker; table filters to selected accounts; pagination respects the filter.
- Open `/dashboard/cancelled`: same picker; cancelled trades scoped.

- [ ] **Step 3: Verify backtest exclusion default**

Clear the picker on every page → "Все счета" shows. Backtest accounts must NOT appear in the data (current default protected).

- [ ] **Step 4: Verify AI flow**

On analytics, pick 2 accounts. Switch to "ИИ Анализ Сделок" tab. Hit generate. The AI panel's "Filtered" mode no longer shows an account picker (correctly removed). Generation runs over the 2 selected accounts.

- [ ] **Step 5: Verify reload behavior**

Pick accounts → reload. Selection resets to empty (session-only, by design — same as date filter).

- [ ] **Step 6: If anything misbehaves, fix and add a follow-up commit in the relevant earlier task.**

---

## Out of scope (not implemented in this plan)

- Persistence of the account selection across reloads.
- A separate "Преcет" feature (save the current selection as a named group).
- Migrating bulk-import / single-account-edit flows (TradeModal, ImportModal) — these are single-account by design.
- Mobile-specific layout adjustments to the new dropdown (current width should be fine; revisit if cramped).
