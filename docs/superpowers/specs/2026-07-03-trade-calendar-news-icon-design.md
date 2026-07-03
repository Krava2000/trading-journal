# Trade Calendar — High-Impact News Icon — Design Spec

- **Date:** 2026-07-03
- **Status:** Approved design, pending implementation plan
- **Depends on:** Economic calendar feature (2026-06-27) — `economic_events` table,
  `/economic-calendar/events` endpoint, `useEconomicEvents()` hook, `lib/economicCalendar.ts`

## 1. Goal

Mark trade-calendar day cells that have (or will have) **high-impact** economic
news with a small red icon in the bottom-right corner of the cell, with a hover
tooltip listing that day's events. Lets the trader correlate good/bad days with
red-folder news at a glance, and see upcoming news days in the current month.

This is the first (deliberately minimal) step of the "trade ↔ news linkage"
direction that the economic-calendar spec listed as a v1 non-goal. Still no
per-trade flags and no discipline stats — day-level visual marker only.

## 2. Non-goals

- **No historical backfill.** The feed serves the current week only; the DB
  accumulates history from ~2026-06-27 onward. Months before that show no
  icons. Explicitly accepted by the user.
- **No per-trade "taken during news" flags** and no analytics/discipline
  integration.
- **No currency filtering by the user's traded symbols.** Any high-impact event
  in any currency triggers the icon (currency is visible in the tooltip).
- **No medium/low impact.** High only.
- **No backend changes.** The public endpoint already supports
  `impact=high` + `from`/`to` (70-day window cap covers the ≤42-day month grid).
- **No icon in the weekly-stats sidebar or month header.** Day cells only.

## 3. Resolved decisions

| Question | Decision |
|---|---|
| Interaction | Icon + hover tooltip listing the day's high-impact events. Cell click behavior unchanged (still opens the day-trades dialog; a click on the icon bubbles to the cell — acceptable). |
| Which events | All currencies, `impact=high` only. |
| History | From now on only; no backfill. |
| Where | Inside `TradeCalendar.tsx` (approach A) — automatically covers both usages: dashboard overview + `/dashboard/calendar` page (and the demo account, which reuses the same pages). |
| Icon | lucide `Megaphone`, ~11px, `text-red-500`, `absolute bottom-0.5 right-0.5 sm:bottom-1 sm:right-1`. Rendered only for in-month days. |
| Timezone | Same rule as the dashboard economic-calendar page: first account with a `timezone` → browser zone → `"UTC"`. Used for both day bucketing and tooltip times. |
| Future days | Icons appear on future in-month days too (feed contains the upcoming week) — planning value. |
| Plan gating | None. Endpoint is public; icons visible on free plan and demo. |

## 4. Architecture

Everything lives in the frontend; one component and one lib file change.

### 4.1 Data fetch (inside `TradeCalendar`)

`TradeCalendar` already computes `days` — the visible grid
(`startOfWeek(startOfMonth) … endOfWeek(endOfMonth)`, max 42 days). Add:

```ts
const { data: events = [] } = useEconomicEvents({
  from: addDays(days[0], -1).toISOString(),
  to: addDays(days[days.length - 1], 2).toISOString(), // grid end is start-of-day → +1d to cover it, ±1d pad
  impact: "high",
});
```

The window is padded ±1 day: grid bounds are browser-local midnights while
day bucketing runs in the account timezone, so an event within a few hours of
midnight on the first/last grid day could otherwise fall outside the fetch
window. 42+3 days is still well under the endpoint's 70-day cap.

- TanStack Query caches per window (`staleTime` 5 min); month navigation issues
  one small request per month view; both calendar surfaces share the cache.
- Query error or empty result ⇒ no icons; nothing else in the component is
  affected.
- Works in both controlled (calendar page) and uncontrolled (dashboard
  overview) month modes because `days` follows `currentMonth` in both.

### 4.2 Day bucketing (new pure helper in `lib/economicCalendar.ts`)

```ts
/** Bucket events into tz-local day keys ("yyyy-MM-dd" → events sorted by time). */
export function bucketEventsByDay(events: EconomicEvent[], tz: string): Map<string, EconomicEvent[]>
```

- Uses the existing `tzDayKey` (DST-aware, handles the naive-UTC dev-SQLite
  quirk via `asUtc`).
- Sorts each bucket by `event_time_utc` ascending.
- The component calls it in a `useMemo` keyed on `[events, tz]`, then looks up
  `format(day, "yyyy-MM-dd")` per cell — same key scheme the trade `dayMap`
  already uses.

Timezone resolution in the component (mirrors
`app/dashboard/economic-calendar/page.tsx`):

```ts
const newsTz = accounts.find(a => a.timezone)?.timezone
  || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
```

`accounts` is already a prop of `TradeCalendar`.

### 4.3 Icon + tooltip rendering

In the day-cell JSX, after the stats block:

- Render when `inMonth && (newsByDay.get(key)?.length ?? 0) > 0`.
- `Megaphone` icon (lucide, already the project icon set), size 11,
  `text-red-500`, absolutely positioned bottom-right (`bottom-0.5 right-0.5
  sm:bottom-1 sm:right-1`). Does not collide with the free-plan `Lock`
  (top-right) or the stats text (left-aligned).
- Wrap the icon in the shadcn `Tooltip` from `components/ui/tooltip.tsx`
  (exports `Tooltip`/`TooltipTrigger`/`TooltipContent`/`TooltipProvider`;
  needs a `TooltipProvider` ancestor — add one locally around the icon).
  @base-ui portal + positioner handles viewport flipping on the rightmost
  column — the reason NOT to reuse the hand-rolled `group-hover` pattern the
  Lock uses. `TooltipTrigger` renders a `<button>`; the day cell is a `div`
  with `onClick`, so nesting is valid and the click bubbles to the cell as
  decided in §3.
- Tooltip content:
  - Header: i18n `calendar.newsHighImpact` — RU «Новости с высоким влиянием» /
    EN "High-impact news". (RU says «влияние», not «импакт», matching the
    existing `econ.filter.impact` copy and the no-anglicisms rule.)
  - One row per event, time-sorted: `15:30 · USD · Non-Farm Payrolls`
    (time via `tzTime(e.event_time_utc, newsTz)`; title is English-only by
    upstream design — same as the economic-calendar page).
  - Cap at 8 rows; overflow line via i18n `calendar.newsMore` — RU «+{n} ещё» /
    EN "+{n} more".
- SSR/hydration: both pages are client components; the query has no initial
  data, so server render and first client render both draw no icons — they
  appear when data arrives. No mismatch.

### 4.4 i18n

Two new keys (`calendar.newsHighImpact`, `calendar.newsMore`) in both locales
in `lib/i18n.ts`.

## 5. Error handling

| Failure | Behavior |
|---|---|
| `/economic-calendar/events` down / 429 | Query fails silently → calendar renders exactly as today, no icons. |
| Empty window (past months) | No icons. |
| Account without `timezone` | Falls back to browser zone, then UTC. |

## 6. Testing

- **Jest unit test** for `bucketEventsByDay`: events on both sides of a
  tz-local midnight bucket into different days for `Europe/Moscow` vs `UTC`;
  buckets are time-sorted; empty input → empty map.
- Manual/preview check: icon renders bottom-right, tooltip lists events, cell
  click still opens the day dialog, rightmost-column tooltip stays in viewport.
- Existing frontend tests must stay green (`npm test`).

## 7. Out of scope / future ideas

- Historical backfill from a paid/scraped source.
- Per-trade news-window flags and discipline analytics.
- Click-through from the icon to the economic-calendar page (only shows
  current week ±1, useless for past days — revisit if that page gets
  arbitrary-date navigation).
