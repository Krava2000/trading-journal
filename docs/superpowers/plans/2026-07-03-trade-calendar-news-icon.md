# Trade Calendar High-Impact News Icon — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mark trade-calendar day cells that have high-impact economic news with a small red icon (bottom-right) + hover tooltip listing the events.

**Architecture:** Frontend-only. `TradeCalendar.tsx` fetches high-impact events for the visible month grid via the existing `useEconomicEvents()` hook, buckets them per tz-local day with a new pure helper in `lib/economicCalendar.ts`, and renders a `Megaphone` icon + shadcn Tooltip per day cell. No backend changes.

**Tech Stack:** Next.js 16 (App Router), TanStack Query, @base-ui tooltip, date-fns, jest (ts-jest, jsdom).

**Spec:** `docs/superpowers/specs/2026-07-03-trade-calendar-news-icon-design.md`

## Global Constraints

- **NO git commits during tasks.** The user's standing workflow: do everything → test everything → ONE commit at the end, and only after the user explicitly confirms. Never push.
- **Frontend only.** Do not touch `backend/` — the endpoint already supports `impact=high` + `from`/`to`.
- **RU copy without IT anglicisms:** tooltip header is «Новости с высоким влиянием» (consistent with existing `econ.filter.impact` = «Влияние»; NOT «импакт»).
- While developing run **focused tests** (`npm test -- economicCalendar`), not the full suite; full suite once in the final task.
- All paths below are relative to `F:\app`.

---

### Task 1: `bucketEventsByDay` helper (TDD)

**Files:**
- Test (modify — file already exists with helper tests; APPEND a new describe
  block, do not overwrite): `frontend/__tests__/economicCalendar.test.ts`
- Modify: `frontend/lib/economicCalendar.ts` (append at end of file)

**Interfaces:**
- Consumes: existing `tzDayKey(iso: string, tz: string): string` from the same file; `EconomicEvent` from `frontend/lib/types.ts` (`{ id: number; title: string; currency: string; impact: "low"|"medium"|"high"|"holiday"; event_time_utc: string; actual: string|null; forecast: string|null; previous: string|null }`).
- Produces: `bucketEventsByDay(events: EconomicEvent[], tz: string): Map<string, EconomicEvent[]>` — keys are `"yyyy-MM-dd"` in `tz`, each bucket sorted by `event_time_utc` ascending, no empty buckets. Task 2 imports it from `@/lib/economicCalendar`.

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/economicCalendar.test.ts`:

```ts
import { bucketEventsByDay } from "@/lib/economicCalendar";
import type { EconomicEvent } from "@/lib/types";

const ev = (id: number, iso: string): EconomicEvent => ({
  id,
  title: `Event ${id}`,
  currency: "USD",
  impact: "high",
  event_time_utc: iso,
  actual: null,
  forecast: null,
  previous: null,
});

describe("bucketEventsByDay", () => {
  it("buckets by tz-local day: 23:30 UTC is the next day in Moscow (UTC+3)", () => {
    const events = [ev(1, "2026-07-01T23:30:00Z"), ev(2, "2026-07-01T12:00:00Z")];

    const utc = bucketEventsByDay(events, "UTC");
    expect(utc.get("2026-07-01")?.map((e) => e.id)).toEqual([2, 1]);
    expect(utc.get("2026-07-02")).toBeUndefined();

    const msk = bucketEventsByDay(events, "Europe/Moscow");
    expect(msk.get("2026-07-01")?.map((e) => e.id)).toEqual([2]);
    expect(msk.get("2026-07-02")?.map((e) => e.id)).toEqual([1]);
  });

  it("sorts each bucket by event time ascending", () => {
    const events = [
      ev(1, "2026-07-01T15:00:00Z"),
      ev(2, "2026-07-01T08:30:00Z"),
      ev(3, "2026-07-01T12:00:00Z"),
    ];
    const m = bucketEventsByDay(events, "UTC");
    expect(m.get("2026-07-01")?.map((e) => e.id)).toEqual([2, 3, 1]);
  });

  it("treats naive timestamps (dev SQLite) as UTC", () => {
    // No trailing Z — must still parse as UTC via asUtc, not browser-local.
    const m = bucketEventsByDay([ev(1, "2026-07-01T23:30:00")], "Europe/Moscow");
    expect(m.get("2026-07-02")?.map((e) => e.id)).toEqual([1]);
  });

  it("returns an empty map for empty input", () => {
    expect(bucketEventsByDay([], "UTC").size).toBe(0);
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run (PowerShell): `cd frontend; npm test -- economicCalendar`
Expected: FAIL — TS2305 `Module '"@/lib/economicCalendar"' has no exported member 'bucketEventsByDay'`.

- [ ] **Step 3: Implement the helper**

Append to `frontend/lib/economicCalendar.ts` (after `IMPACT_COLOR`):

```ts
/** Bucket events into tz-local day keys ("yyyy-MM-dd" → events sorted by time
 *  ascending). Days without events get no key. Used by the trade calendar's
 *  high-impact news markers. */
export function bucketEventsByDay(
  events: EconomicEvent[],
  tz: string,
): Map<string, EconomicEvent[]> {
  const m = new Map<string, EconomicEvent[]>();
  for (const e of events) {
    const k = tzDayKey(e.event_time_utc, tz);
    const bucket = m.get(k);
    if (bucket) bucket.push(e);
    else m.set(k, [e]);
  }
  for (const bucket of m.values()) {
    bucket.sort((a, b) => a.event_time_utc.localeCompare(b.event_time_utc));
  }
  return m;
}
```

(`EconomicEvent` and `tzDayKey` are already imported/defined in this file — no new imports needed.)

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd frontend; npm test -- economicCalendar`
Expected: PASS, 4 tests. **Do not commit** (single commit at the very end).

---

### Task 2: Icon + tooltip in `TradeCalendar` + i18n keys

**Files:**
- Modify: `frontend/lib/i18n.ts` (2 keys × 2 locales)
- Modify: `frontend/components/TradeCalendar.tsx`

**Interfaces:**
- Consumes: `bucketEventsByDay` (Task 1), existing `tzTime(iso, tz): string` from `@/lib/economicCalendar`, `useEconomicEvents({from, to, impact})` from `@/lib/queries`, `Tooltip`/`TooltipTrigger`/`TooltipContent`/`TooltipProvider` from `@/components/ui/tooltip`, `t(key, params?: Record<string, string | number>)` from `useT()`.
- Produces: user-visible feature; no downstream consumers.

- [ ] **Step 1: Add i18n keys**

In `frontend/lib/i18n.ts`, RU section — after the line `"calendar.dragToReorder": "Перетащи для перестановки",` (~line 955) insert:

```ts
    "calendar.newsHighImpact": "Новости с высоким влиянием",
    "calendar.newsMore": "+{n} ещё",
```

EN section — after the line `"calendar.dragToReorder": "Drag to reorder",` (~line 2856) insert:

```ts
    "calendar.newsHighImpact": "High-impact news",
    "calendar.newsMore": "+{n} more",
```

- [ ] **Step 2: Extend imports in `TradeCalendar.tsx`**

The date-fns import (lines 5–8) gains `addDays`; the lucide import (line 10) gains `Megaphone`:

```tsx
import {
  format, startOfMonth, endOfMonth, startOfWeek, endOfWeek,
  eachDayOfInterval, isSameMonth, isSameDay, addMonths, subMonths, addDays,
} from "date-fns";
import { ru, enUS } from "date-fns/locale";
import { ChevronLeft, ChevronRight, Lock, Megaphone } from "lucide-react";
```

After the existing `import { useCurrency } from "@/lib/useCurrency";` line add:

```tsx
import { useEconomicEvents } from "@/lib/queries";
import { bucketEventsByDay, tzTime } from "@/lib/economicCalendar";
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from "@/components/ui/tooltip";
```

- [ ] **Step 3: Fetch + bucket events inside the component**

In `TradeCalendar`, directly AFTER the `days` useMemo (the one computing `eachDayOfInterval({ start, end })`, lines ~128–132), insert:

```tsx
  // High-impact economic news for the visible grid — a small red marker in the
  // day cells. The fetch window is padded ±1 day: grid bounds are browser-local
  // midnights while bucketing is account-tz, so an event within a few hours of
  // midnight could otherwise fall outside the window. 42+3 days stays well
  // under the endpoint's 70-day cap. Errors or an empty table ⇒ no icons.
  const { data: newsEvents = [] } = useEconomicEvents({
    from: addDays(days[0], -1).toISOString(),
    to: addDays(days[days.length - 1], 2).toISOString(),
    impact: "high",
  });

  // Same default-tz rule as the economic-calendar page: first account with a
  // timezone, else the browser zone. Used for day bucketing and tooltip times.
  const newsTz = useMemo(
    () =>
      accounts.find((a) => a.timezone)?.timezone ||
      Intl.DateTimeFormat().resolvedOptions().timeZone ||
      "UTC",
    [accounts],
  );

  const newsByDay = useMemo(
    () => bucketEventsByDay(newsEvents, newsTz),
    [newsEvents, newsTz],
  );
```

- [ ] **Step 4: Wrap the days grid in a TooltipProvider**

One provider around the whole grid so hovering across days shares the open
delay (same pattern as `TradeModal.tsx`, which uses `delay={120}`). The
dashboard layout's provider has `delay=0` — instant tooltips would flicker
while moving the mouse over the calendar, hence the local override. Change
(lines ~199 and ~251):

```tsx
            {/* Days grid */}
            <TooltipProvider delay={120}>
            <div className="grid grid-cols-7">
              {days.map((day, idx) => {
                ...unchanged...
              })}
            </div>
            </TooltipProvider>
```

(Keep the inner content's indentation as-is; only add the two wrapper lines.)

- [ ] **Step 5: Render the icon + tooltip in the day cell**

Inside the `days.map` callback, after `const hasTrades = stats.tradeCount > 0;` (line ~204) add:

```tsx
                const dayNews = inMonth ? newsByDay.get(format(day, "yyyy-MM-dd")) : undefined;
```

Then, inside the cell `<div>`, immediately AFTER the closing of the stats block
(`{hasTrades && inMonth && ( <div className="space-y-0"> … </div> )}`, lines
~237–247) and BEFORE the cell's closing `</div>`, add:

```tsx
                    {dayNews && (
                      <Tooltip>
                        <TooltipTrigger
                          aria-label={t("calendar.newsHighImpact")}
                          className="absolute bottom-0.5 right-0.5 sm:bottom-1 sm:right-1 text-red-500"
                        >
                          <Megaphone size={11} />
                        </TooltipTrigger>
                        <TooltipContent side="top" className="flex-col items-start gap-0.5">
                          <span className="font-semibold">{t("calendar.newsHighImpact")}</span>
                          {dayNews.slice(0, 8).map((e) => (
                            <span key={e.id} className="tabular-nums">
                              {tzTime(e.event_time_utc, newsTz)} · {e.currency} · {e.title}
                            </span>
                          ))}
                          {dayNews.length > 8 && (
                            <span className="opacity-70">
                              {t("calendar.newsMore", { n: dayNews.length - 8 })}
                            </span>
                          )}
                        </TooltipContent>
                      </Tooltip>
                    )}
```

Notes for the implementer:
- The cell div already has `relative` in its className — the absolute icon anchors to it.
- Do NOT add `stopPropagation` on the trigger: a click on the icon must bubble to the cell and open the day-trades dialog (decided in the spec).
- `TooltipTrigger` renders a `<button>`; the cell is a `div` with `onClick`, so nesting is valid HTML.
- Buckets are never empty (helper guarantees), so `{dayNews && …}` is a sufficient guard.

- [ ] **Step 6: Type-check and lint**

Run: `cd frontend; npx tsc --noEmit; npm run lint`
Expected: no new errors (pre-existing warnings, if any, are out of scope).

- [ ] **Step 7: Focused test sanity**

Run: `cd frontend; npm test -- economicCalendar`
Expected: still PASS. **Do not commit.**

---

### Task 3: Full verification, live preview proof, single user-gated commit

**Files:** none created; possibly `backend/.env` toggled locally for test data (NOT committed).

- [ ] **Step 1: Full frontend test suite**

Run: `cd frontend; npm test`
Expected: all suites pass (`utils.test.ts` + `economicCalendar.test.ts`).

- [ ] **Step 2: Ensure dev DB has high-impact events**

The ingest daemon is feature-flagged and OFF by default. Check `backend/.env`
for `ECONOMIC_CALENDAR_ENABLED=true`; add it if missing. Start the backend
(from `F:\app`, NOT from `backend/`):

```
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

The daemon ingests immediately on boot. Verify:
`curl "http://localhost:8000/economic-calendar/events?impact=high"` → non-empty JSON array (events for the current week).

- [ ] **Step 3: Preview verification (dev server + browser tools)**

Start the frontend dev server via the preview tools, log in, and check on
`/dashboard` (overview calendar) AND `/dashboard/calendar`:

1. Current month: red `Megaphone` icon bottom-right ONLY on days that have
   high-impact events (expect days from ~Jun 28 onward incl. upcoming days;
   May/June-before-28 must have none).
2. Hover the icon → tooltip shows the header + `HH:mm · CUR · Title` rows,
   time-sorted.
3. Click a day WITH trades and an icon → the day-trades dialog still opens.
4. An icon in the rightmost (Saturday) column → tooltip stays inside the
   viewport (portal/positioner flips it).
5. Previous months (e.g. May) → no icons, no console errors, no failed
   requests other than an empty `200 []`.
6. Take a screenshot as proof for the user.

- [ ] **Step 4: Report results and STOP for commit approval**

Show the user: test output summary + screenshot. Propose the single commit:

```
git add frontend/lib/economicCalendar.ts frontend/lib/i18n.ts frontend/components/TradeCalendar.tsx frontend/__tests__/economicCalendar.test.ts
git commit -m "feat(calendar): high-impact news icon in trade calendar day cells"
```

**Only run it after the user explicitly says to commit.** Never push.
