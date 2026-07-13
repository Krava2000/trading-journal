# Backtest Timezone Picker — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a per-account timezone dropdown to the Backtest page so the chart axis, crosshair, "current time" readout, and history table render in the chosen IANA zone instead of hard-coded UTC.

**Architecture:** Label-only reformatting — candle `time` stays UTC unix-seconds everywhere (no coordinate math touched). A new `displayTz` state in `BacktestWorkspace` (localStorage `backtest:tz:<accountId>`, default `"UTC"`) flows down as a prop to the picker and the four display surfaces, each of which formats via `Intl.DateTimeFormat` / date-fns-tz with that zone. `TZ_PRESETS` and two small pure format helpers move into a shared `lib/timezones.ts`.

**Tech Stack:** Next.js 16 (App Router), React, TypeScript, lightweight-charts 5.2.0, date-fns 4.1.0 + date-fns-tz 3.2.0, Jest, Tailwind, @base-ui/react Select.

## Global Constraints

- **Do NOT shift candle timestamps.** All `candle.time` values, `timeToCoordinate` calls, drawings, and `BacktestSession` persistence stay in UTC. Only display formatting changes.
- **`displayTz` is a view preference, not trading state.** It is NOT added to `BacktestSession` and is NOT cleared by Reset.
- **The picker is available even in `readOnly`/demo mode** (unlike order controls) — it only changes how times are displayed.
- **Account model untouched** — no DB column, no PATCH, no change to `Account.timezone`.
- **Russian UI copy: no dev-slang / англицизмы.** New key uses "Часовой пояс".
- **No commits between tasks.** Per the user's standing preference, implement all tasks, verify, then a single commit is made only when the user explicitly asks. The per-task gate is typecheck + lint (+ jest for Task 1), not a commit.
- **Python/commands:** frontend only — run everything from `frontend/`.

---

### Task 1: Shared `lib/timezones.ts` — presets + format helpers

**Files:**
- Create: `frontend/lib/timezones.ts`
- Modify: `frontend/app/dashboard/accounts/page.tsx` (remove local `TZ_PRESETS`, import from the new module)
- Test: `frontend/__tests__/timezones.test.ts`

**Interfaces:**
- Produces:
  - `interface TimezonePreset { v: string; label: string }`
  - `const TZ_PRESETS: TimezonePreset[]` — leads with `{ v: "UTC", ... }`.
  - `tzWallClock(ms: number, tz?: string): string` → `"YYYY-MM-DD HH:mm"` in `tz` (24h, locale-independent; empty/undefined tz ⇒ UTC).
  - `tzShortOffset(ms: number, tz?: string, locale?: string): string` → e.g. `"GMT-5"`; returns `"UTC"` for the UTC zone.

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/timezones.test.ts`:

```ts
import { tzWallClock, tzShortOffset, TZ_PRESETS } from "@/lib/timezones";

// Fixed UTC instants. WINTER = EST (no DST); SUMMER = EDT (DST active) in NY.
const WINTER = Date.parse("2026-01-15T00:00:00Z");
const SUMMER = Date.parse("2026-07-15T00:00:00Z");

describe("tzWallClock", () => {
  test("UTC instant renders unchanged under UTC", () => {
    expect(tzWallClock(WINTER, "UTC")).toBe("2026-01-15 00:00");
  });
  test("New York winter = UTC-5 (previous day 19:00)", () => {
    expect(tzWallClock(WINTER, "America/New_York")).toBe("2026-01-14 19:00");
  });
  test("New York summer = UTC-4 — DST resolved per-instant", () => {
    expect(tzWallClock(SUMMER, "America/New_York")).toBe("2026-07-14 20:00");
  });
  test("empty tz falls back to UTC", () => {
    expect(tzWallClock(WINTER, "")).toBe("2026-01-15 00:00");
  });
});

describe("tzShortOffset", () => {
  test("UTC zone → 'UTC'", () => {
    expect(tzShortOffset(WINTER, "UTC")).toBe("UTC");
  });
  test("New York winter → GMT-5", () => {
    expect(tzShortOffset(WINTER, "America/New_York")).toBe("GMT-5");
  });
  test("New York summer → GMT-4 (DST)", () => {
    expect(tzShortOffset(SUMMER, "America/New_York")).toBe("GMT-4");
  });
});

describe("TZ_PRESETS", () => {
  test("leads with UTC so the default is always present", () => {
    expect(TZ_PRESETS[0].v).toBe("UTC");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx jest __tests__/timezones.test.ts`
Expected: FAIL — `Cannot find module '@/lib/timezones'`.

- [ ] **Step 3: Create the module**

Create `frontend/lib/timezones.ts`:

```ts
/**
 * Shared timezone presets + display-format helpers.
 *
 * Used by the accounts page (broker-TZ picker) and the backtest page
 * (display-TZ picker). Values are IANA zone names so DST is handled
 * per-instant — that's why a single entry covers both winter/summer offsets.
 */
import { format } from "date-fns";
import { toZonedTime } from "date-fns-tz";

export interface TimezonePreset {
  v: string;
  label: string;
}

// Curated broker/display timezones. GMT±N (region / known brokers).
export const TZ_PRESETS: TimezonePreset[] = [
  { v: "UTC",                 label: "UTC (crypto / Binance / Bybit)" },
  { v: "Europe/Athens",       label: "GMT+2/+3 (MT5 EET — большинство MT5-брокеров)" },
  { v: "Europe/Moscow",       label: "GMT+3 (Moscow, без перехода)" },
  { v: "Europe/Kiev",         label: "GMT+2/+3 (Kyiv)" },
  { v: "Europe/London",       label: "GMT+0/+1 (London)" },
  { v: "Europe/Berlin",       label: "GMT+1/+2 (Central Europe)" },
  { v: "America/New_York",    label: "GMT-5/-4 (New York — OANDA, NinjaTrader)" },
  { v: "America/Chicago",     label: "GMT-6/-5 (Chicago — CME)" },
  { v: "America/Los_Angeles", label: "GMT-8/-7 (US Pacific)" },
  { v: "America/Sao_Paulo",   label: "GMT-3 (São Paulo)" },
  { v: "Asia/Dubai",          label: "GMT+4 (Dubai)" },
  { v: "Asia/Karachi",        label: "GMT+5 (Karachi)" },
  { v: "Asia/Bangkok",        label: "GMT+7 (Bangkok / Jakarta)" },
  { v: "Asia/Singapore",      label: "GMT+8 (Singapore / HK / China)" },
  { v: "Asia/Tokyo",          label: "GMT+9 (Tokyo / Seoul)" },
  { v: "Australia/Sydney",    label: "GMT+10/+11 (Sydney)" },
  { v: "Pacific/Auckland",    label: "GMT+12/+13 (Auckland)" },
];

const safeTz = (tz?: string): string => tz || "UTC";

/**
 * UTC-ms → "YYYY-MM-DD HH:mm" wall-clock in the given IANA zone (24h,
 * locale-independent). Uses the same date-fns-tz round-trip as lib/tradeTime,
 * so it is correct regardless of the runtime's own timezone.
 */
export function tzWallClock(ms: number, tz?: string): string {
  return format(toZonedTime(new Date(ms), safeTz(tz)), "yyyy-MM-dd HH:mm");
}

/**
 * Short GMT-offset label for a zone at a given instant, e.g. "GMT-5".
 * DST-correct because it is resolved at `ms`. The UTC zone returns "UTC"
 * (engines render it as "GMT" otherwise, which reads worse for crypto users).
 */
export function tzShortOffset(ms: number, tz?: string, locale = "en-US"): string {
  const zone = safeTz(tz);
  if (zone === "UTC") return "UTC";
  const parts = new Intl.DateTimeFormat(locale, {
    timeZone: zone,
    timeZoneName: "shortOffset",
  }).formatToParts(ms);
  return parts.find((p) => p.type === "timeZoneName")?.value ?? "UTC";
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npx jest __tests__/timezones.test.ts`
Expected: PASS (all 8 tests).

- [ ] **Step 5: Point the accounts page at the shared module**

In `frontend/app/dashboard/accounts/page.tsx`, delete the local comment + array (lines 41–62):

```ts
// Curated broker timezones, styled to match the picker in ReplayModal:
// GMT±N (region / known brokers). Values are IANA names so DST is handled
// automatically — that's why winter/summer offsets appear as a single entry.
const TZ_PRESETS: Array<{ v: string; label: string }> = [
  { v: "UTC",                 label: "UTC (crypto / Binance / Bybit)" },
  ... through ...
  { v: "Pacific/Auckland",    label: "GMT+12/+13 (Auckland)" },
];
```

Then add to the existing import block near the top of the file (alongside the other `@/lib/...` imports):

```ts
import { TZ_PRESETS } from "@/lib/timezones";
```

(The rest of the accounts page is unchanged — it already references `TZ_PRESETS` the same way.)

- [ ] **Step 6: Typecheck + lint gate**

Run: `cd frontend && npx tsc --noEmit && npm run lint`
Expected: no errors (accounts page compiles against the imported `TZ_PRESETS`; the `.v`/`.label` shape is identical).

---

### Task 2: `displayTz` state + panel picker + i18n key

**Files:**
- Modify: `frontend/lib/i18n.ts` (add `backtest.timezone` RU + EN)
- Modify: `frontend/app/dashboard/backtest/_panels.tsx` (`SetupRow`: import presets, add picker + props)
- Modify: `frontend/app/dashboard/backtest/page.tsx` (`BacktestWorkspace`: `displayTz` state + persistence, pass to `SetupRow`)

**Interfaces:**
- Consumes: `TZ_PRESETS` from `@/lib/timezones` (Task 1).
- Produces:
  - `SetupRow` gains props `displayTz: string` and `onChangeDisplayTz: (v: string) => void`.
  - `BacktestWorkspace` holds `displayTz` state (localStorage `backtest:tz:<accountId>`, default `"UTC"`) — consumed by Tasks 3 & 4.

- [ ] **Step 1: Add the i18n key (RU)**

In `frontend/lib/i18n.ts`, after the RU line `"backtest.currentClose": "Текущий close",` add:

```ts
    "backtest.timezone": "Часовой пояс",
```

- [ ] **Step 2: Add the i18n key (EN)**

In `frontend/lib/i18n.ts`, after the EN line `"backtest.currentClose": "Current close",` add:

```ts
    "backtest.timezone": "Timezone",
```

- [ ] **Step 3: Import `TZ_PRESETS` into `_panels.tsx`**

In `frontend/app/dashboard/backtest/_panels.tsx`, add to the imports (near `import { useT } from "@/lib/useT";`):

```ts
import { TZ_PRESETS } from "@/lib/timezones";
```

- [ ] **Step 4: Add the picker props to `SetupRow`**

In `_panels.tsx`, extend the `SetupRow` destructure and its prop type. Add `displayTz` + `onChangeDisplayTz` to both. The destructure (currently ending `...onReset, readOnly,`) becomes:

```ts
  onReset,
  readOnly,
  displayTz,
  onChangeDisplayTz,
}: {
```

and the type block gains (after `onReset: () => void;`):

```ts
  // Display timezone for on-page timestamps — a pure view preference, so the
  // picker stays enabled even in readOnly/demo mode.
  displayTz: string;
  onChangeDisplayTz: (v: string) => void;
}) {
```

- [ ] **Step 5: Render the picker in `SetupRow`**

In `_panels.tsx`, immediately after the `periodEnd` `<div className="space-y-1">…</div>` block (the one ending right before `{!readOnly && <Button onClick={onStart}>…`), insert:

```tsx
      <div className="space-y-1">
        <Label className="text-xs">{t("backtest.timezone")}</Label>
        <Select value={displayTz} onValueChange={(v) => v && onChangeDisplayTz(v)}>
          <SelectTrigger className="w-64">
            <SelectValue>
              {(v) => TZ_PRESETS.find((z) => z.v === v)?.label ?? v}
            </SelectValue>
          </SelectTrigger>
          <SelectContent>
            {TZ_PRESETS.map((z) => (
              <SelectItem key={z.v} value={z.v} label={z.label}>
                {z.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
```

(`Select`, `SelectContent`, `SelectItem`, `SelectTrigger`, `SelectValue` are already imported in `_panels.tsx`. The picker is intentionally NOT gated by `readOnly`.)

- [ ] **Step 6: Add `displayTz` state to `BacktestWorkspace`**

In `frontend/app/dashboard/backtest/page.tsx`, after the `locked` state (`const [locked, setLocked] = useState<boolean>(stored?.locked ?? false);`), add:

```ts
  // Display timezone for every on-page timestamp (chart axis, crosshair,
  // current-time readout, history table). Pure view preference — deliberately
  // NOT part of BacktestSession, so a Reset keeps the user's chosen zone.
  // Persisted per account. Default UTC (matches the raw candle time base).
  const [displayTz, setDisplayTz] = useState<string>(() => {
    if (typeof window === "undefined") return "UTC";
    return window.localStorage.getItem(`backtest:tz:${account.id}`) || "UTC";
  });
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(`backtest:tz:${account.id}`, displayTz);
  }, [account.id, displayTz]);
```

- [ ] **Step 7: Pass `displayTz` into `SetupRow`**

In `page.tsx`, in the `<SetupRow ... />` JSX (currently ending `onReset={reset}`), add:

```tsx
        displayTz={displayTz}
        onChangeDisplayTz={setDisplayTz}
```

- [ ] **Step 8: Typecheck + lint gate**

Run: `cd frontend && npx tsc --noEmit && npm run lint`
Expected: no errors. (Chart/Controls/History are untouched this task — they still render UTC; that is corrected in Tasks 3–4.)

---

### Task 3: Consume `displayTz` in the readout + history table

**Files:**
- Modify: `frontend/app/dashboard/backtest/_panels.tsx` (`ControlsCard`, `HistoryCard`)
- Modify: `frontend/app/dashboard/backtest/page.tsx` (pass `displayTz` to both cards)

**Interfaces:**
- Consumes: `displayTz` from `BacktestWorkspace` (Task 2); `tzWallClock`, `tzShortOffset` from `@/lib/timezones` (Task 1).
- Produces: `ControlsCard` and `HistoryCard` each gain a `displayTz: string` prop.

- [ ] **Step 1: Import the format helpers into `_panels.tsx`**

Extend the Task-2 import so it reads:

```ts
import { TZ_PRESETS, tzShortOffset, tzWallClock } from "@/lib/timezones";
```

- [ ] **Step 2: Add `displayTz` to `ControlsCard`**

In `_panels.tsx`, add `displayTz` to the `ControlsCard` destructure (after `readOnly,`) and to its prop type (after `readOnly?: boolean;`):

```ts
  displayTz: string;
```

- [ ] **Step 3: Format the "current time" readout in the chosen zone**

In `ControlsCard`, replace the current-time block:

```tsx
      {currentTime != null && (
        <div className="text-xs">
          <span className="text-muted-foreground">{t("backtest.currentTime")}: </span>
          <span className="tabular-nums">
            {new Date(currentTime * 1000).toISOString().replace("T", " ").slice(0, 16)} UTC
          </span>
        </div>
      )}
```

with:

```tsx
      {currentTime != null && (
        <div className="text-xs">
          <span className="text-muted-foreground">{t("backtest.currentTime")}: </span>
          <span className="tabular-nums">
            {tzWallClock(currentTime * 1000, displayTz)} {tzShortOffset(currentTime * 1000, displayTz)}
          </span>
        </div>
      )}
```

- [ ] **Step 4: Add `displayTz` to `HistoryCard`**

In `_panels.tsx`, add `displayTz` to the `HistoryCard` destructure (after `rowsClickable = !readOnly,`) and to its prop type (after the `rowsClickable?: boolean;` doc block):

```ts
  displayTz: string;
```

- [ ] **Step 5: Format the history "Open Time" column in the chosen zone**

In `HistoryCard`, replace the open-time cell:

```tsx
                <TableCell className="tabular-nums text-xs">
                  {h.open_time.slice(0, 16).replace("T", " ")}
                </TableCell>
```

with:

```tsx
                <TableCell className="tabular-nums text-xs">
                  {tzWallClock(Date.parse(h.open_time), displayTz)}
                </TableCell>
```

- [ ] **Step 6: Pass `displayTz` from `page.tsx`**

In `page.tsx`, add `displayTz={displayTz}` to the `<ControlsCard ... />` JSX (e.g. after `readOnly={effectiveReadOnly}`) and to the `<HistoryCard ... />` JSX (e.g. after `rowsClickable={!readOnly}`).

- [ ] **Step 7: Typecheck + lint gate**

Run: `cd frontend && npx tsc --noEmit && npm run lint`
Expected: no errors.

---

### Task 4: Consume `displayTz` in the chart (axis + crosshair)

**Files:**
- Modify: `frontend/app/dashboard/backtest/_chart.tsx` (`BacktestChartProps` + the localization effect)
- Modify: `frontend/app/dashboard/backtest/page.tsx` (pass `displayTz` to `BacktestChart`)

**Interfaces:**
- Consumes: `displayTz` from `BacktestWorkspace` (Task 2).
- Produces: `BacktestChart` renders its time axis + crosshair in `displayTz`.

- [ ] **Step 1: Import `TickMarkType`**

In `_chart.tsx`, add `TickMarkType` to the existing `lightweight-charts` import (the block that already imports `Time`, `UTCTimestamp`, `isBusinessDay`, `isUTCTimestamp`):

```ts
  Time,
  TickMarkType,
  UTCTimestamp,
```

- [ ] **Step 2: Add the `displayTz` prop**

In `_chart.tsx`, add to `BacktestChartProps` (after `readOnly?: boolean;`):

```ts
  // Display timezone (IANA) for the time axis + crosshair. Candle times stay
  // UTC — only the rendered labels shift. Defaults handled by the parent.
  displayTz: string;
```

and add `displayTz` to the destructured params of `BacktestChart` (e.g. after `readOnly = false,`):

```ts
  displayTz,
```

- [ ] **Step 3: Rewrite the localization effect to honor `displayTz` (axis + crosshair)**

In `_chart.tsx`, replace the entire crosshair `timeFormatter` effect (the `useEffect` that builds `weekdayFmt`/`dateFmt`, defines `formatTime`, and calls `chart.applyOptions({ localization: { locale, timeFormatter: formatTime } })`, deps `[lang]`) with:

```tsx
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const locale = lang === "ru" ? "ru-RU" : "en-US";
    const tz = displayTz || "UTC";
    // Built once per (lang, tz) change and closed over by the formatters —
    // lightweight-charts calls tickMarkFormatter for every tick on every
    // repaint, so per-call Intl allocation must be avoided.
    const weekdayFmt = new Intl.DateTimeFormat(locale, { weekday: "short", timeZone: tz });
    const dateFmt = new Intl.DateTimeFormat(locale, {
      day: "2-digit", month: "short", year: "2-digit", timeZone: tz,
    });
    const clockFmt = new Intl.DateTimeFormat(locale, {
      hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: tz,
    });
    const secFmt = new Intl.DateTimeFormat(locale, {
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: tz,
    });
    const yearFmt = new Intl.DateTimeFormat(locale, { year: "numeric", timeZone: tz });
    const monthFmt = new Intl.DateTimeFormat(locale, { month: "short", timeZone: tz });
    const dayFmt = new Intl.DateTimeFormat(locale, { day: "2-digit", month: "short", timeZone: tz });

    // lightweight-charts Time is UTCTimestamp (number) | BusinessDay | string.
    // Backtest only feeds numeric times; the other branches are defensive.
    const toMs = (time: Time): number | null => {
      if (isUTCTimestamp(time)) return (time as number) * 1000;
      if (isBusinessDay(time)) return Date.UTC(time.year, time.month - 1, time.day);
      const ms = Date.parse(time as string);
      return Number.isNaN(ms) ? null : ms;
    };

    // Crosshair tooltip: "Mon · 07 Jan 26 · 14:00" (clock only for intraday).
    const formatTime = (time: Time): string => {
      const ms = toMs(time);
      if (ms == null) return String(time);
      const base = `${weekdayFmt.format(ms)} · ${dateFmt.format(ms)}`;
      return isUTCTimestamp(time) ? `${base} · ${clockFmt.format(ms)}` : base;
    };

    // Axis tick labels: granularity is chosen by lightweight-charts via
    // tickMarkType; we just render the corresponding piece in `tz`.
    const tickMarkFormatter = (time: Time, tickMarkType: TickMarkType): string => {
      const ms = toMs(time);
      if (ms == null) return "";
      switch (tickMarkType) {
        case TickMarkType.Year: return yearFmt.format(ms);
        case TickMarkType.Month: return monthFmt.format(ms);
        case TickMarkType.DayOfMonth: return dayFmt.format(ms);
        case TickMarkType.TimeWithSeconds: return secFmt.format(ms);
        case TickMarkType.Time: return clockFmt.format(ms);
        default: return clockFmt.format(ms);
      }
    };

    chart.applyOptions({
      localization: { locale, timeFormatter: formatTime },
      timeScale: { tickMarkFormatter },
    });
  }, [lang, displayTz]);
```

- [ ] **Step 4: Pass `displayTz` from `page.tsx`**

In `page.tsx`, add `displayTz={displayTz}` to the `<BacktestChart ... />` JSX (e.g. after `symbol={symbol}`).

- [ ] **Step 5: Typecheck + lint gate**

Run: `cd frontend && npx tsc --noEmit && npm run lint`
Expected: no errors.

- [ ] **Step 6: Full jest run (no regressions)**

Run: `cd frontend && npx jest`
Expected: PASS, including the new `timezones.test.ts`.

---

## Manual verification (after Task 4)

Drive the real page via the browser preview:

1. Start the frontend dev server; open `/dashboard/backtest` (Pro account).
2. Start a session on any instrument. Note a bar's crosshair time and the "Time" readout — both should read `… UTC`.
3. Switch the new **Часовой пояс / Timezone** dropdown to `America/New_York`.
   - Chart time axis labels, crosshair tooltip, and the "Time" readout shift by the NY offset; the readout suffix reads `GMT-5`/`GMT-4`.
   - The History table "Open Time" column shifts by the same offset.
   - Candles do NOT move (only labels change).
4. Reload the page → the zone is still `America/New_York` (persisted per account).
5. Reset the session → the zone preference is retained (not wiped).
6. Switch accounts → each account remembers its own zone independently.

## Commit (deferred)

Per the user's standing preference, do NOT commit between tasks. After all tasks pass and manual verification is done, make a single commit **only when the user asks**:

```bash
git add frontend/lib/timezones.ts frontend/__tests__/timezones.test.ts \
        frontend/app/dashboard/accounts/page.tsx frontend/lib/i18n.ts \
        frontend/app/dashboard/backtest/page.tsx \
        frontend/app/dashboard/backtest/_panels.tsx \
        frontend/app/dashboard/backtest/_chart.tsx \
        docs/superpowers/specs/2026-07-13-backtest-timezone-picker-design.md \
        docs/superpowers/plans/2026-07-13-backtest-timezone-picker.md
git commit -m "feat(backtest): per-account display timezone picker"
```
