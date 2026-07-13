# Backtest timezone picker — design

Date: 2026-07-13
Status: approved (pending spec review)

## Problem

The Backtest page (`frontend/app/dashboard/backtest/`) renders every timestamp
in UTC with no way to change it. A trader who works in EET (typical MT5 broker
server time) or New York time has to translate every bar time in their head.
The rest of the app already displays trade times in the account's timezone, so
the backtester is the odd one out.

Four surfaces on the page currently hard-code UTC:

1. **Chart time axis** — `_chart.tsx` sets no `tickMarkFormatter`, so
   lightweight-charts falls back to its default UTC label formatting.
2. **Chart crosshair tooltip** — `_chart.tsx:518` builds `Intl.DateTimeFormat`
   with `timeZone: "UTC"` and reads `getUTCHours()`/`getUTCMinutes()`.
3. **"Current time" readout** — `_panels.tsx:478`
   (`new Date(currentTime*1000).toISOString()... + " UTC"`).
4. **History table "Open Time" column** — `_panels.tsx:879`
   (`h.open_time.slice(0,16).replace("T"," ")`, i.e. raw stored UTC ISO).

## Goal

Add a timezone dropdown to the backtest panel. Selecting a zone re-renders all
four surfaces in that zone. Default is UTC. The preference is remembered
per backtest account.

## Non-goals

- **TradeModal** (opened by clicking a history row) stays bound to the
  account's `account_timezone` (UTC for backtest accounts). It is a shared
  app-wide component; retimezoning it is a separate, larger change. Accepted
  minor inconsistency: the history *list* shows the picked zone, the trade
  *detail modal* shows account UTC.
- **Period start/end inputs** stay UTC-anchored. They select a date *window*;
  the exact zone of the day boundary is immaterial to picking a range.
- **The account model is untouched.** No new DB column, no PATCH. The picker is
  a pure client-side display preference.

## Approach: reformat labels, do NOT shift the data

Candle `time` stays UTC unix-seconds everywhere. All coordinate math — trade
entry/exit arrows, MFE/MAE zones, drawings, `extrapolateTimeForX`, the
`series.setData`/`update` feed, and `BacktestSession` persistence — is
unchanged. We change only how timestamps are *formatted for display*, using
`Intl.DateTimeFormat` with the chosen IANA zone (DST-correct per-timestamp).

Rejected alternative — shifting the timestamps fed to the chart by the zone
offset: it would require the identical offset in every place that calls
`timeToCoordinate(candle.time)` (arrows, zones, drawings, overlay), and it
would corrupt the absolute `time` values persisted in drawings/sessions when
the zone later changes. High blast radius for a cosmetic axis; label
reformatting is the standard lightweight-charts pattern and is already how the
crosshair works today.

### Known cosmetic limitation

lightweight-charts chooses tick *positions* (where a "day boundary" label
appears vs. an intraday time) from the UTC representation. With label-only
reformatting, a day-change label can land on the bar at UTC midnight rather
than local midnight. The label *text* is always correct and monotonic. This
matches the behavior of TradingView's own lightweight-charts timezone example
and is acceptable for a replay tool.

## State & persistence

- New state `displayTz: string` in `BacktestWorkspace` (`backtest/page.tsx`).
- Persisted in `localStorage` under `backtest:tz:<accountId>` — **per account**,
  mirroring the per-account model the ReplayModal already uses. SSR-guarded
  (`typeof window === "undefined"`) like the other localStorage reads in the file.
- Default `"UTC"`.
- **Independent of `BacktestSession`.** `displayTz` is a view preference, not
  trading state, so it lives in its own key and is NOT cleared by Reset (which
  wipes the session). Resetting a backtest must not silently throw away the
  user's chosen zone.
- `displayTz` flows down as a prop to: `SetupRow` (the picker),
  `BacktestChart`, `ControlsCard`, and `HistoryCard`.

## New shared module: `lib/timezones.ts`

`TZ_PRESETS` currently lives inside `accounts/page.tsx` (its only consumer).
Move it to `lib/timezones.ts` and import it from both the accounts page and the
new backtest picker — one curated list, no duplication. The list already leads
with `{ v: "UTC", label: "UTC (crypto / Binance / Bybit)" }`, so the UTC
default is covered for free. `accounts/page.tsx` deletes its local copy and
imports the shared one (behavior identical).

The module also owns the display-format helpers so all call sites format
identically. Each helper memoizes its `Intl.DateTimeFormat` instances (keyed by
zone+locale+shape) — the crosshair formatter is invoked on every pointer move,
so per-call allocation must be avoided.

- `tzWallClock(ms: number, tz: string): string` → `"YYYY-MM-DD HH:mm"`, built
  from `formatToParts` (locale-independent, 24h). Used by the "current time"
  readout and the history table so those stay tabular/sortable-looking.
- `tzShortOffset(ms: number, tz: string, locale: string): string` → e.g.
  `"GMT+2"`, via `timeZoneName: "shortOffset"`. Used as the suffix on the
  "current time" readout (replaces the literal `" UTC"`).
- `tzFormat(ms, tz, locale, opts): string` → thin memoized wrapper over
  `Intl.DateTimeFormat` for the locale-aware month/weekday strings the crosshair
  and axis need.

## Component changes

### `lib/i18n.ts`
Add key `backtest.timezone`: RU **"Часовой пояс"** (plain Russian, no
dev-slang per project convention), EN **"Timezone"**.

### `_panels.tsx` — `SetupRow`
Add the picker: a `Select` bound to `displayTz` / `onChangeDisplayTz`, options
from `TZ_PRESETS`, placed next to the symbol/period controls. It is a pure view
preference, so it is **available even in `readOnly`/demo mode** (unlike the
order controls) — a demo viewer can still switch how times are displayed.
New props: `displayTz`, `onChangeDisplayTz`.

### `_chart.tsx` — `BacktestChart`
New prop `displayTz: string`.
- Crosshair `timeFormatter` effect (currently deps `[lang]`): add `displayTz`
  to deps; build the weekday/date/clock parts with `timeZone: displayTz`
  instead of `"UTC"` (drop the `getUTCHours`/`getUTCMinutes` path in favor of
  a tz-aware time formatter).
- Add a `tickMarkFormatter` (`timeScale` option, applied in the same effect)
  that switches on `TickMarkType` (imported from `lightweight-charts`):
  Year → year, Month → short month, DayOfMonth → day number, Time → `HH:mm`,
  TimeWithSeconds → `HH:mm:ss` — all in `displayTz` via the `lib/timezones`
  helpers. This is what makes the axis labels (not just the crosshair) follow
  the zone.

### `_panels.tsx` — `ControlsCard`
New prop `displayTz`. Replace `_panels.tsx:478` with
`tzWallClock(currentTime*1000, displayTz)` + `" "` + `tzShortOffset(...)`.

### `_panels.tsx` — `HistoryCard`
New prop `displayTz`. Replace `_panels.tsx:879`
(`h.open_time.slice(0,16)...`) with `tzWallClock(Date.parse(h.open_time), displayTz)`.

### `page.tsx` — `BacktestWorkspace`
- Add `displayTz` state + localStorage load/persist (`backtest:tz:<accountId>`).
- Pass `displayTz` (+ setter for SetupRow) into `SetupRow`, `BacktestChart`,
  `ControlsCard`, `HistoryCard`.

## Testing

One focused unit test (`frontend/__tests__/`) for `lib/timezones` formatting:
- A known UTC instant in winter formats to the expected `America/New_York`
  wall-clock at GMT-5, and a summer instant at GMT-4 — proving DST is handled
  per-timestamp rather than by a fixed offset.
- A UTC instant formats unchanged under `tz="UTC"`.

No chart-render test — the formatting logic is fully covered by the helper test,
and the wiring is prop plumbing.

## Files touched

- `frontend/lib/timezones.ts` — **new** (presets moved here + format helpers).
- `frontend/app/dashboard/accounts/page.tsx` — import `TZ_PRESETS` from the new
  module; delete the local copy.
- `frontend/lib/i18n.ts` — `backtest.timezone` (RU/EN).
- `frontend/app/dashboard/backtest/page.tsx` — `displayTz` state + plumbing.
- `frontend/app/dashboard/backtest/_panels.tsx` — picker in `SetupRow`;
  `displayTz` in `ControlsCard` + `HistoryCard`.
- `frontend/app/dashboard/backtest/_chart.tsx` — tz-aware crosshair +
  `tickMarkFormatter`.
- `frontend/__tests__/timezones.test.ts` — **new**.
