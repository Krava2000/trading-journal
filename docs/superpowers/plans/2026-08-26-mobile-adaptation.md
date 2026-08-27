# Mobile Adaptation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every user-facing page of the DnevnikTrade frontend fully usable from a phone (375×812 baseline), per the approved spec `docs/superpowers/specs/2026-08-26-mobile-adaptation-design.md`.

**Architecture:** Foundation-first. Tasks 1–7 build shared primitives (viewport/PWA, safe-area CSS, `useIsMobile`, Sheet, dialog base fix, scrollable tabs, date-picker clamp). Task 8 adds the bottom nav to the shell. Tasks 9–17 sweep pages in three waves on top of those primitives. Task 18 is the full browser verification sweep. Desktop (md+) markup and behavior must not change.

**Tech Stack:** Next.js 16 App Router, Tailwind v4 (CSS-first config in `app/globals.css`), @base-ui/react 1.3.0, TanStack Query/Table, recharts, lightweight-charts, TipTap, jest + @testing-library/react (tests live in `frontend/__tests__/`).

## Global Constraints

- **NO git commits during execution.** Owner's standing rule: batch everything → verify → ONE commit at the end, only when the owner asks. Ignore any per-task commit habit.
- All commands run from `F:\app\frontend` unless stated otherwise (`npm run lint`, `npx tsc --noEmit`, `npm test`).
- Every new user-visible string goes through i18n: add BOTH the RU key (top block of `lib/i18n.ts`, RU starts ~line 5) and the EN key (EN block starts ~line 1906). Never hardcode Russian/English text in JSX.
- Never use `new Date(trade.open_time)` for display/bucketing — use `fmtTradeTime` / `toAccountTime` from `lib/tradeTime` (project rule from CLAUDE.md).
- Desktop-regression rule: changes must be scoped with mobile-first Tailwind (`max-sm:`, or base-classes-plus-`sm:`/`md:` overrides) so md+ renders exactly as before. When in doubt, screenshot desktop before/after.
- `cn()` is `twMerge`: a caller's unprefixed utility REPLACES a conflicting base utility. This is why width-overflow fixes change `max-w-md` → `sm:max-w-md` (restores the base `max-w-[calc(100%-2rem)]` on mobile).
- Tailwind v4: breakpoints are default (sm 640 / md 768 / lg 1024). `max-sm:` = `@media (max-width: 639.9px)`. New utilities are declared with `@utility` in `globals.css`.
- Browser verification uses the in-app browser: `preview_start` with a `.claude/launch.json` entry for `npm run dev` (port 3000), `resize_window` preset `mobile` (375×812). Backend must run too for authenticated pages: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000` from `F:\app`.

---

### Task 1: Viewport export + PWA manifest + icons

**Files:**
- Modify: `frontend/app/layout.tsx`
- Create: `frontend/app/manifest.ts`
- Create: `frontend/scripts/generate-icons.mjs`
- Create (generated): `frontend/public/icon-192.png`, `frontend/public/icon-512.png`, `frontend/public/icon-maskable-512.png`, `frontend/app/apple-icon.png`

**Interfaces:**
- Produces: `/manifest.webmanifest` route (Next metadata route), `<meta name="viewport" ... viewport-fit=cover>`, `themeColor` metas. Later tasks rely on `viewportFit: "cover"` for `env(safe-area-inset-*)` to be non-zero.

- [ ] **Step 1: Add the viewport export to `app/layout.tsx`**

After the existing `metadata` export (line 37), add:

```tsx
import type { Metadata, Viewport } from "next";   // extend the existing type-only import on line 1

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#e8ebf1" },
    { media: "(prefers-color-scheme: dark)", color: "#1c1c1c" },
  ],
};
```

(`#1c1c1c` ≈ `oklch(0.11 0 0)` — the dark `--background`; `#e8ebf1` ≈ the light `#dde3ed`/`oklch(0.92)` family.)

- [ ] **Step 2: Create `app/manifest.ts`**

```tsx
import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "DnevnikTrade — Дневник трейдера",
    short_name: "DnevnikTrade",
    description: "Дневник трейдера и журнал сделок с AI-анализом",
    start_url: "/dashboard",
    display: "standalone",
    background_color: "#1c1c1c",
    theme_color: "#1c1c1c",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
```

- [ ] **Step 3: Install sharp and create the icon generation script**

Run: `npm i -D sharp` (from `frontend/`).

Create `frontend/scripts/generate-icons.mjs`:

```js
// Rasterizes app/icon.svg into the PNG icon set for the PWA manifest +
// apple-touch-icon. Rerun after changing icon.svg:  node scripts/generate-icons.mjs
import sharp from "sharp";
import { readFileSync } from "node:fs";

const svg = readFileSync(new URL("../app/icon.svg", import.meta.url));

// Plain icons — transparent-corner rounded square straight from the SVG.
await sharp(svg, { density: 300 }).resize(192, 192).png().toFile("public/icon-192.png");
await sharp(svg, { density: 300 }).resize(512, 512).png().toFile("public/icon-512.png");
await sharp(svg, { density: 300 }).resize(180, 180).png().toFile("app/apple-icon.png");

// Maskable: the safe zone is the inner 80% circle, so render the logo at 80%
// on a full-bleed background matching the icon's gradient start color.
const inner = await sharp(svg, { density: 300 }).resize(410, 410).png().toBuffer();
await sharp({ create: { width: 512, height: 512, channels: 4, background: "#4338ca" } })
  .composite([{ input: inner, gravity: "centre" }])
  .png()
  .toFile("public/icon-maskable-512.png");

console.log("icons generated");
```

- [ ] **Step 4: Generate the icons**

Run: `node scripts/generate-icons.mjs` (from `frontend/`).
Expected: `icons generated`; the 4 PNG files exist (`ls public/icon-*.png app/apple-icon.png`).

- [ ] **Step 5: Verify**

Run: `npm run lint` → no new errors. `npx tsc --noEmit` → clean.
Start the dev server, open `http://localhost:3000/manifest.webmanifest` → JSON with the 3 icons; view page source of `/` → `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">` and two `theme-color` metas and an `apple-touch-icon` link.

---

### Task 2: globals.css mobile foundation

**Files:**
- Modify: `frontend/app/globals.css`

**Interfaces:**
- Produces: `.app-shell` scope class defining `--app-top` / `--app-bottom` (0 on md+, real chrome heights below md); `no-scrollbar` utility; global tap-highlight/touch-action resets. Tasks 8, 13, 16 consume the CSS vars; tasks 6, 9, 13, 16 use `no-scrollbar`.

- [ ] **Step 1: Delete the dead `.tabs-scrollbar` block**

Remove lines 125–162 (`/* Horizontal scrollbar for tab strips … */` through the last `html.light .tabs-scrollbar::-webkit-scrollbar-thumb:hover` rule). Grep first to confirm it is referenced nowhere: `grep -r "tabs-scrollbar" frontend/app frontend/components frontend/lib` → only globals.css.

- [ ] **Step 2: Add mobile foundation CSS**

Append to `globals.css` (after the `@layer base` block at 246–256):

```css
/* ─── Mobile foundation ────────────────────────────────────────────────────── */
@layer base {
  html {
    -webkit-tap-highlight-color: transparent;
  }
  /* Kill the legacy tap delay / accidental double-tap zoom on controls. */
  button, [role="button"], a, input, select, textarea, label {
    touch-action: manipulation;
  }
}

/* Mobile chrome heights for the dashboard shell. Pages inside the shell size
   full-height layouts with calc(100dvh - var(--app-top) - var(--app-bottom))
   instead of hardcoding the top-bar/bottom-nav pixel heights. 0 on md+. */
.app-shell {
  --app-top: 0px;
  --app-bottom: 0px;
}
@media (max-width: 767px) {
  .app-shell {
    --app-top: 56px; /* mobile top bar */
    --app-bottom: calc(56px + env(safe-area-inset-bottom)); /* bottom nav */
  }
}

/* Hide the scrollbar but keep scrolling — horizontal tab/chip strips. */
@utility no-scrollbar {
  scrollbar-width: none;
  &::-webkit-scrollbar {
    display: none;
  }
}
```

- [ ] **Step 3: Verify**

Run: `npm run lint` and load any page in the dev server — no visual change expected yet (the vars are inert until consumed). Check DevTools that `.app-shell` rules compile (search the served CSS for `--app-top`).

---

### Task 3: `useIsMobile` hook (+ unit test)

**Files:**
- Create: `frontend/hooks/useIsMobile.ts`
- Test: `frontend/__tests__/useIsMobile.test.tsx`

**Interfaces:**
- Produces: `useIsMobile(): boolean` — `true` below 768px. SSR-safe: returns `false` on the server and the first client render (no hydration mismatch). Consumers must use it ONLY to gate behavior (drag handlers, split view, stored sizes) — layout is done with Tailwind classes so server HTML is viewport-independent.

- [ ] **Step 1: Write the failing test**

`frontend/__tests__/useIsMobile.test.tsx`:

```tsx
import { renderHook, act } from "@testing-library/react";
import { useIsMobile } from "@/hooks/useIsMobile";

function mockMatchMedia(matches: boolean) {
  const listeners: Array<(e: { matches: boolean }) => void> = [];
  const mql = {
    matches,
    media: "(max-width: 767px)",
    addEventListener: (_: string, cb: (e: { matches: boolean }) => void) => listeners.push(cb),
    removeEventListener: (_: string, cb: (e: { matches: boolean }) => void) => {
      const i = listeners.indexOf(cb);
      if (i >= 0) listeners.splice(i, 1);
    },
  };
  window.matchMedia = jest.fn().mockReturnValue(mql) as unknown as typeof window.matchMedia;
  return { fire: (m: boolean) => listeners.forEach((cb) => cb({ matches: m })), listeners };
}

test("reports mobile when viewport is narrow", () => {
  mockMatchMedia(true);
  const { result } = renderHook(() => useIsMobile());
  expect(result.current).toBe(true);
});

test("reports desktop and reacts to changes", () => {
  const { fire } = mockMatchMedia(false);
  const { result } = renderHook(() => useIsMobile());
  expect(result.current).toBe(false);
  act(() => fire(true));
  expect(result.current).toBe(true);
});

test("unsubscribes on unmount", () => {
  const { listeners } = mockMatchMedia(false);
  const { unmount } = renderHook(() => useIsMobile());
  expect(listeners.length).toBe(1);
  unmount();
  expect(listeners.length).toBe(0);
});
```

- [ ] **Step 2: Run it — must fail**

Run: `npm test -- useIsMobile`
Expected: FAIL — cannot find module `@/hooks/useIsMobile`.

- [ ] **Step 3: Implement the hook**

`frontend/hooks/useIsMobile.ts`:

```tsx
"use client";
import { useSyncExternalStore } from "react";

const QUERY = "(max-width: 767px)"; // below Tailwind's md

function subscribe(cb: () => void) {
  const mql = window.matchMedia(QUERY);
  mql.addEventListener("change", cb);
  return () => mql.removeEventListener("change", cb);
}

const getSnapshot = () => window.matchMedia(QUERY).matches;
const getServerSnapshot = () => false;

/** True below 768px. False on the server / first client render — use only to
 *  gate BEHAVIOR (drag handlers, split panes, stored sizes), never to switch
 *  server-rendered markup: layout differences belong in Tailwind classes. */
export function useIsMobile(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
```

- [ ] **Step 4: Run the test — must pass**

Run: `npm test -- useIsMobile` → 3 passed. Then `npx tsc --noEmit` → clean.

---

### Task 4: Bottom Sheet component

**Files:**
- Create: `frontend/components/ui/sheet.tsx`

**Interfaces:**
- Produces: `Sheet` (root, props of base-ui `Dialog.Root`: `open`, `onOpenChange`), `SheetContent` (`{ title?: string; children; className? }`), `SheetTrigger`, `SheetClose`. Slides from the bottom, drag-handle indicator, `max-h-[85dvh]` internal scroll, safe-area bottom padding. Consumed by trades filters (Task 9) and available for any mobile picker.

- [ ] **Step 1: Create `components/ui/sheet.tsx`**

```tsx
"use client"

import * as React from "react"
import { Dialog as DialogPrimitive } from "@base-ui/react/dialog"

import { cn } from "@/lib/utils"

function Sheet({ ...props }: DialogPrimitive.Root.Props) {
  return <DialogPrimitive.Root data-slot="sheet" {...props} />
}

function SheetTrigger({ ...props }: DialogPrimitive.Trigger.Props) {
  return <DialogPrimitive.Trigger data-slot="sheet-trigger" {...props} />
}

function SheetClose({ ...props }: DialogPrimitive.Close.Props) {
  return <DialogPrimitive.Close data-slot="sheet-close" {...props} />
}

/** Bottom sheet: full-width panel sliding up from the bottom edge.
 *  Intended for mobile filter/picker surfaces; on md+ prefer Dialog. */
function SheetContent({
  className,
  children,
  title,
  ...props
}: DialogPrimitive.Popup.Props & { title?: string }) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Backdrop
        data-slot="sheet-overlay"
        className="fixed inset-0 isolate z-[80] bg-black/40 duration-150 data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0"
      />
      <DialogPrimitive.Popup
        data-slot="sheet-content"
        className={cn(
          "fixed inset-x-0 bottom-0 z-[80] flex max-h-[85dvh] flex-col rounded-t-2xl bg-popover text-sm text-popover-foreground ring-1 ring-foreground/10 outline-none duration-200",
          "pb-[env(safe-area-inset-bottom)]",
          "data-open:animate-in data-open:slide-in-from-bottom data-closed:animate-out data-closed:slide-out-to-bottom",
          className
        )}
        {...props}
      >
        {/* Drag-handle indicator (visual affordance; tap backdrop to close) */}
        <div className="mx-auto mt-2 h-1 w-9 shrink-0 rounded-full bg-muted-foreground/30" />
        {title && (
          <DialogPrimitive.Title className="px-4 pt-3 pb-1 font-heading text-base font-medium">
            {title}
          </DialogPrimitive.Title>
        )}
        <div className="flex-1 overflow-y-auto p-4">{children}</div>
      </DialogPrimitive.Popup>
    </DialogPrimitive.Portal>
  )
}

export { Sheet, SheetTrigger, SheetClose, SheetContent }
```

- [ ] **Step 2: Verify it compiles**

Run: `npx tsc --noEmit` → clean. (`slide-in-from-bottom` / `slide-out-to-bottom` come from `tw-animate-css`, already imported in globals.css. If the animation classes don't exist under these names, check `node_modules/tw-animate-css/dist/*.css` for the exact names — the tw-animate-css convention is `slide-in-from-bottom` requiring a distance suffix like `slide-in-from-bottom-full`; use whichever compiles and visually slides.)

Visual check happens when Task 9 first mounts a Sheet.

---

### Task 5: Dialog base fix (max-h + scroll, `fullScreenOnMobile`, close hit area) + 4 width-overflow call sites

**Files:**
- Modify: `frontend/components/ui/dialog.tsx`
- Modify: `frontend/app/dashboard/page.tsx:456`
- Modify: `frontend/app/dashboard/accounts/page.tsx:1322`
- Modify: `frontend/app/dashboard/backtest/_panels.tsx:134`
- Modify: `frontend/components/ShareCardModal.tsx:114`

**Interfaces:**
- Produces: `DialogContent` accepts new optional `fullScreenOnMobile?: boolean`. Base gains `max-h-[calc(100dvh-2rem)] overflow-y-auto`. Callers that manage their own height (`max-h-[90vh] flex flex-col overflow-hidden`, e.g. TradeModal) keep working: twMerge lets their `max-h-*`, `flex`, `overflow-hidden` win over the base. Task 10 consumes `fullScreenOnMobile`.

- [ ] **Step 1: Patch `DialogContent` in `dialog.tsx`**

Replace the function (lines 42–81) with:

```tsx
function DialogContent({
  className,
  children,
  showCloseButton = true,
  fullScreenOnMobile = false,
  ...props
}: DialogPrimitive.Popup.Props & {
  showCloseButton?: boolean
  fullScreenOnMobile?: boolean
}) {
  return (
    <DialogPortal>
      <DialogOverlay />
      <DialogPrimitive.Popup
        data-slot="dialog-content"
        className={cn(
          "fixed top-1/2 left-1/2 z-[80] grid w-full max-w-[calc(100%-2rem)] max-h-[calc(100dvh-2rem)] overflow-y-auto -translate-x-1/2 -translate-y-1/2 gap-4 rounded-xl bg-popover p-4 text-sm text-popover-foreground ring-1 ring-foreground/10 duration-100 outline-none sm:max-w-sm data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95",
          fullScreenOnMobile &&
            "max-sm:top-0 max-sm:left-0 max-sm:h-dvh max-sm:max-h-dvh max-sm:w-screen max-sm:max-w-none max-sm:translate-x-0 max-sm:translate-y-0 max-sm:rounded-none",
          className
        )}
        {...props}
      >
        {children}
        {showCloseButton && (
          <DialogPrimitive.Close
            data-slot="dialog-close"
            render={
              <Button
                variant="ghost"
                className="absolute top-2 right-2 max-sm:size-9"
                size="icon-sm"
              />
            }
          >
            <XIcon
            />
            <span className="sr-only">Close</span>
          </DialogPrimitive.Close>
        )}
      </DialogPrimitive.Popup>
    </DialogPortal>
  )
}
```

Notes: `max-sm:size-9` (36px) widens the close hit area on phones only; `fullScreenOnMobile` classes are all `max-sm:`-scoped so ≥sm is untouched. IMPORTANT twMerge caveat: `fullScreenOnMobile` must stay compatible with callers that pass their own `w-[95vw] max-w-[95vw]` (TradeModal) — `max-sm:w-screen`/`max-sm:max-w-none` use different variants than the caller's unprefixed classes, so both survive the merge and the `max-sm:` ones win below sm by specificity of the media query. Verify visually in Task 10.

- [ ] **Step 2: Fix the 4 width-overflow call sites**

Each is a one-string edit (Read each file region first; exact old strings below from the survey):

1. `app/dashboard/page.tsx:456`: className `"max-w-md sm:max-w-md"` → `"sm:max-w-md"`.
2. `app/dashboard/accounts/page.tsx:1322`: className containing `max-w-lg` → `sm:max-w-lg`.
3. `app/dashboard/backtest/_panels.tsx:134`: className containing `max-w-md` → `sm:max-w-md`.
4. `components/ShareCardModal.tsx:114`: className containing `max-w-[460px]` → `sm:max-w-[460px]`.

- [ ] **Step 3: Verify**

`npm run lint` + `npx tsc --noEmit` clean. In the dev server at 375×812, open a previously-clipping tall dialog (accounts page → any credential dialog) → it now caps at viewport height and scrolls internally; no dialog is wider than the screen. Desktop (1280): dialogs unchanged.

---

### Task 6: Scrollable TabsList

**Files:**
- Modify: `frontend/components/ui/tabs.tsx`

**Interfaces:**
- Produces: all three `TabsList` variants scroll horizontally instead of overflowing (default/line) or wrapping into many rows (pills) below sm. No API change. Fixes analytics (8 pill tabs), partner, trading, calendar page tabs at once.

- [ ] **Step 1: Patch `tabsListVariants` and `TabsTrigger`**

In `tabs.tsx` replace the `tabsListVariants` definition (lines 26–40) with:

```tsx
const tabsListVariants = cva(
  // max-sm: the list becomes a single-row scroll strip instead of overflowing
  // the viewport (default/line) or wrapping into 4-5 rows (pills).
  "group/tabs-list inline-flex w-fit items-center justify-center rounded-lg p-[3px] text-muted-foreground group-data-horizontal/tabs:h-8 group-data-vertical/tabs:h-fit group-data-vertical/tabs:flex-col data-[variant=line]:rounded-none max-sm:max-w-full max-sm:justify-start max-sm:overflow-x-auto max-sm:no-scrollbar",
  {
    variants: {
      variant: {
        default: "bg-muted",
        line: "gap-1 bg-transparent",
        pills:
          "!h-auto flex w-full flex-wrap gap-2 !rounded-none !bg-transparent !p-0 max-sm:flex-nowrap max-sm:overflow-x-auto max-sm:pb-1",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
)
```

And in `TabsTrigger` (line 62), append one class to the FIRST `cn()` string argument (after `flex-1`): add `max-sm:flex-none` so triggers keep natural width inside the scroll strip:

```
"relative inline-flex h-[calc(100%-1px)] flex-1 max-sm:flex-none items-center justify-center gap-1.5 …(rest unchanged)…"
```

- [ ] **Step 2: Verify**

`npx tsc --noEmit` clean. Dev server at 375×812: `/dashboard/analytics` → the 8 pill tabs sit in ONE row that scrolls horizontally with a peeking next tab; `/dashboard/partner` → 3 tabs scroll instead of overflowing. Desktop: identical to before (all new classes are `max-sm:`).

---

### Task 7: DatePicker vertical clamp/flip

**Files:**
- Modify: `frontend/components/ui/date-picker.tsx:35-43`

- [ ] **Step 1: Patch `openCalendar`**

Replace the function (lines 35–43) with:

```tsx
  function openCalendar() {
    if (triggerRef.current) {
      const rect = triggerRef.current.getBoundingClientRect()
      const calWidth = 288 // approximate calendar width
      const calHeight = 340 // approximate calendar height
      const left = Math.min(rect.left, window.innerWidth - calWidth - 8)
      // Open below by default; flip above when there is no room below
      // (bottom half of a phone screen), and clamp to the viewport top.
      let top = rect.bottom + 4
      if (top + calHeight > window.innerHeight - 8) {
        top = Math.max(8, rect.top - calHeight - 4)
      }
      setPos({ top, left: Math.max(8, left) })
    }
    setOpen(true)
  }
```

- [ ] **Step 2: Verify**

At 375×812 open a DatePicker near the bottom of a page (trades filters after scrolling) → calendar opens ABOVE the trigger, fully visible. Near the top → opens below as before.

---

### Task 8: Shell — BottomNav, CSS vars, full-bleed top bar, drawer hardening

**Files:**
- Create: `frontend/components/BottomNav.tsx`
- Modify: `frontend/app/dashboard/LayoutClient.tsx`
- Modify: `frontend/lib/i18n.ts` (2 places)
- Test: `frontend/__tests__/BottomNav.test.tsx`

**Interfaces:**
- Consumes: `--app-bottom` var from Task 2; existing nav icon components from `components/navIcons`.
- Produces: `<BottomNav onMore={() => void} moreBadge={boolean} />` rendered by the shell below `md`. Shell root gets class `app-shell`; `<main>` gets `pb-[var(--app-bottom)]`. i18n key `nav.more`.

- [ ] **Step 1: i18n keys**

In `lib/i18n.ts`, RU block (next to `"nav.overview"` ~line 6) add: `"nav.more": "Ещё",` — EN block (~line 1907) add: `"nav.more": "More",`.

- [ ] **Step 2: Write the failing BottomNav test**

`frontend/__tests__/BottomNav.test.tsx`:

```tsx
import { render, screen, fireEvent } from "@testing-library/react";

const mockPathname = jest.fn(() => "/dashboard");
jest.mock("next/navigation", () => ({ usePathname: () => mockPathname() }));
jest.mock("next/link", () => {
  const Link = ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  );
  Link.displayName = "Link";
  return Link;
});

import BottomNav from "@/components/BottomNav";

test("renders 4 links + More button, marks active tab", () => {
  mockPathname.mockReturnValue("/dashboard/trades");
  render(<BottomNav onMore={() => {}} moreBadge={false} />);
  const links = screen.getAllByRole("link");
  expect(links.map((l) => l.getAttribute("href"))).toEqual([
    "/dashboard", "/dashboard/journal", "/dashboard/trades", "/dashboard/analytics",
  ]);
  expect(links[2].getAttribute("aria-current")).toBe("page");
  expect(links[0].getAttribute("aria-current")).toBeNull();
});

test("More button fires onMore", () => {
  mockPathname.mockReturnValue("/dashboard");
  const onMore = jest.fn();
  render(<BottomNav onMore={onMore} moreBadge={true} />);
  fireEvent.click(screen.getByRole("button"));
  expect(onMore).toHaveBeenCalledTimes(1);
});
```

Run: `npm test -- BottomNav` → FAIL (module not found).

- [ ] **Step 3: Create `components/BottomNav.tsx`**

```tsx
"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu } from "lucide-react";
import { NavOverview, NavJournal, NavTrades, NavAnalytics, type NavIconProps } from "@/components/navIcons";
import { useT } from "@/lib/useT";

type Item = { href: string; labelKey: string; icon: React.ComponentType<NavIconProps> };

const ITEMS: Item[] = [
  { href: "/dashboard", labelKey: "nav.overview", icon: NavOverview },
  { href: "/dashboard/journal", labelKey: "nav.journal", icon: NavJournal },
  { href: "/dashboard/trades", labelKey: "nav.trades", icon: NavTrades },
  { href: "/dashboard/analytics", labelKey: "nav.analytics", icon: NavAnalytics },
];

/** Fixed bottom tab bar, phones only (hidden md+). "More" opens the drawer —
 *  nav-item logic (locks, badges) stays single-sourced in LayoutClient. */
export default function BottomNav({ onMore, moreBadge }: { onMore: () => void; moreBadge: boolean }) {
  const pathname = usePathname();
  const t = useT();
  return (
    <nav
      aria-label={t("nav.more")}
      className="md:hidden fixed bottom-0 inset-x-0 z-[55] flex items-stretch border-t border-sidebar-border bg-sidebar pb-[env(safe-area-inset-bottom)]"
    >
      {ITEMS.map(({ href, labelKey, icon: Icon }) => {
        const active = pathname === href;
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`flex-1 flex flex-col items-center justify-center gap-1 h-14 text-[10px] font-medium transition-colors ${
              active ? "text-primary" : "text-sidebar-foreground/60"
            }`}
          >
            <Icon size={20} />
            <span className="truncate max-w-full px-1">{t(labelKey)}</span>
          </Link>
        );
      })}
      <button
        type="button"
        onClick={onMore}
        className="relative flex-1 flex flex-col items-center justify-center gap-1 h-14 text-[10px] font-medium text-sidebar-foreground/60"
      >
        <Menu size={20} />
        <span>{t("nav.more")}</span>
        {moreBadge && (
          <span className="absolute top-2 right-[calc(50%-16px)] w-2 h-2 rounded-full bg-red-500" aria-hidden />
        )}
      </button>
    </nav>
  );
}
```

Run: `npm test -- BottomNav` → PASS.

(z-note: the bar sits at `z-[55]` — BELOW the drawer overlay `z-[60]` and drawer `z-[70]`, so opening the drawer dims the bar like the rest of the page, and dialogs `z-[80]` cover it.)

- [ ] **Step 4: Integrate into `LayoutClient.tsx`**

All edits inside `DashboardLayoutClient`:

1. Import: `import BottomNav from "@/components/BottomNav";`
2. Root div (line 209): `className="flex h-screen overflow-hidden"` → `className="app-shell flex h-screen overflow-hidden"`.
3. `<main>` (line 401): append `pb-[var(--app-bottom)]` to its className.
4. Mobile top bar (line 403): make it full-bleed inside the padded main — className `"sticky top-0 z-50 flex md:hidden items-center gap-3 px-4 py-3 bg-sidebar border-b border-sidebar-border"` → `"sticky top-0 z-50 -mx-4 sm:-mx-6 flex md:hidden items-center gap-3 px-4 py-3 bg-sidebar border-b border-sidebar-border"`. Add to the hamburger `<button>`: `aria-label={t("nav.more")}` and `aria-expanded={mobileOpen}`.
5. After `</main>` (before the closing `</div>` of the root, line 454) insert:

```tsx
        <BottomNav onMore={() => setMobileOpen(true)} moreBadge={unreadSupport > 0 || unreadFeature > 0} />
```

6. Drawer hardening — add one effect near the existing route-change effect (line 127):

```tsx
  // Drawer a11y: lock body scroll while open, close on Escape.
  useEffect(() => {
    if (!mobileOpen) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMobileOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [mobileOpen]);
```

7. On the `<aside>` (line 228) add `role="dialog" aria-modal={mobileOpen || undefined}` via props (static attributes are fine — aside is a plain landmark on desktop; acceptable to add `aria-modal` only when mobileOpen).

- [ ] **Step 5: Verify**

Dev server at 375×812, logged in: bottom bar with Обзор/Дневник/Сделки/Аналитика/Ещё; active tab tinted accent; Ещё opens the drawer; body doesn't scroll behind the drawer; Escape closes it; page content is not hidden behind the bar when scrolled to the very bottom (padding var works); top bar background reaches both screen edges. Demo account: banner + top bar + bottom nav all visible without overlap. Desktop 1280: NO bottom bar, sidebar/collapse unchanged. `npm test` all green.

---

### Task 9: Trades page — mobile cards, filter sheet, Export/Import on mobile

**Files:**
- Modify: `frontend/app/dashboard/trades/page.tsx`
- Modify: `frontend/lib/i18n.ts` (add `trades.filters`)

**Interfaces:**
- Consumes: `Sheet`/`SheetContent` (Task 4).
- Produces: below `md` the trade list renders as tappable cards; filters live in a bottom sheet behind a "Фильтры" button; Export/Import buttons visible as icon buttons.

- [ ] **Step 1: i18n**

RU: `"trades.filters": "Фильтры",` EN: `"trades.filters": "Filters",` (place next to the other `trades.*` keys in each block).

- [ ] **Step 2: Unhide Export/Import on mobile**

Lines 1546–1564: on both buttons remove `hidden sm:inline-flex` from className, and wrap their text labels so only icons show on phones:

```tsx
<Upload size={15} /> <span className="hidden sm:inline">{t("trades.export")}</span>
…
<Download size={15} /> <span className="hidden sm:inline">{t("trades.importMt5")}</span>
```

- [ ] **Step 3: Move filters into a variable + render desktop row and mobile sheet**

Add state near the other `useState`s: `const [showFilters, setShowFilters] = useState(false);`
Import: `import { Sheet, SheetContent } from "@/components/ui/sheet";` and add `SlidersHorizontal` to the lucide import.

Extract the CURRENT contents of the filters row (lines 1581–1630: SymbolMultiSelect, AccountMultiSelect, cancelled checkbox, the DatePicker pair, PnlFilter, reset button — but NOT the column picker) into a JSX variable right before `return`:

```tsx
  const filterControls = (
    <>
      <SymbolMultiSelect … />                    {/* unchanged */}
      <AccountMultiSelect … className="w-[140px] sm:w-[200px] max-md:w-full" />
      <label …>…</label>                          {/* unchanged */}
      <div className="flex items-center gap-2 max-md:w-full">
        <DatePicker … className="w-36 max-md:flex-1" />
        <span className="text-muted-foreground text-sm">—</span>
        <DatePicker … className="w-36 max-md:flex-1" />
        {(fromDate || toDate) && ( … )}           {/* unchanged */}
      </div>
      <PnlFilter … />                             {/* unchanged */}
      {(sortKey !== "open_time" || sortDir !== "desc") && ( … )}  {/* unchanged */}
    </>
  );
```

Replace the filters row markup with:

```tsx
      {/* Filters — inline row on md+, bottom sheet on phones */}
      <div className="hidden md:flex gap-2 sm:gap-3 mb-4 flex-wrap items-center">
        {filterControls}
        {/* Column picker — desktop-only (configures table columns) */}
        <div className="relative ml-auto" ref={colPickerRef}>
          …existing column picker markup unchanged…
        </div>
      </div>
      <div className="md:hidden mb-3">
        <Button variant="outline" size="sm" onClick={() => setShowFilters(true)} className="gap-1.5">
          <SlidersHorizontal size={14} /> {t("trades.filters")}
        </Button>
      </div>
      <Sheet open={showFilters} onOpenChange={setShowFilters}>
        <SheetContent title={t("trades.filters")}>
          <div className="flex flex-col gap-3">{filterControls}</div>
        </SheetContent>
      </Sheet>
```

(The `max-md:w-full` / `max-md:flex-1` additions make the same controls stack full-width inside the sheet while keeping their desktop widths.)

- [ ] **Step 4: Mobile card list**

Wrap the existing table container: line 1656 `<div className="border border-border rounded-xl overflow-hidden bg-background">` → add `hidden md:block` to that className. After its closing `</div>` (line 1725), insert the mobile list:

```tsx
      {/* Mobile card list (fixed field set; the column picker governs the table only) */}
      <div className="md:hidden space-y-2">
        {trades.length === 0 ? (
          <p className="text-center py-12 text-muted-foreground text-sm">{t("trades.noTrades")}</p>
        ) : (
          trades.map((tr) => (
            <button
              key={tr.id}
              type="button"
              onClick={() => openEdit(tr)}
              className={`w-full text-left border border-border rounded-xl bg-background p-3 active:bg-muted/40 transition-colors ${
                tr.status === "cancelled" ? (tr.is_missed ? "opacity-70" : "opacity-50") : ""
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-sm flex items-center gap-2">
                  {tr.symbol}
                  <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                    tr.direction === "buy" ? "bg-blue-500/15 text-blue-400" : "bg-red-500/15 text-red-400"
                  }`}>
                    {tr.direction === "buy" ? t("trades.buy") : t("trades.sell")}
                  </span>
                </span>
                <span className={`font-bold text-sm ${
                  tr.net_pnl == null ? "text-muted-foreground" : tr.net_pnl >= 0 ? "text-green-400" : "text-red-400"
                }`}>
                  {tr.net_pnl != null ? fmtMoney(tr.net_pnl, tr.currency) : "—"}
                </span>
              </div>
              <div className="flex items-center justify-between mt-1 text-xs text-muted-foreground">
                <span>{fmtTradeTime(tr, "dd.MM.yy HH:mm")}</span>
                <span>{tr.lots != null ? `${tr.lots} lot` : ""}{tr.status === "open" ? ` · ${t("trades.statusOpen")}` : ""}</span>
              </div>
            </button>
          ))
        )}
      </div>
```

Wiring notes (Read the file's imports first and reuse what exists — do NOT invent new helpers):
- `fmtMoney` = whatever the P&L table column already uses to format money (the page imports `useCurrency`; use its `format` e.g. `const { format: fmtMoney } = useCurrency();` if not already destructured, matching how the `profit_loss` column cell renders).
- `fmtTradeTime` is already used by the date columns (import from `@/lib/tradeTime` if missing).
- `t("trades.statusOpen")` — grep i18n for the existing open-status key (`trades.open` or similar) and use THAT key; only add a new one if none exists.
- `openEdit` is the same handler the table row uses (line 1703).

- [ ] **Step 5: Compact pagination on phones**

In the DataTable footer (lines 1742–1781): hide the first/last-page buttons on phones — add `hidden sm:inline-flex` to the className of the `ChevronsLeft` and `ChevronsRight` buttons (keep prev/next always visible); add `hidden sm:inline` to the `{t("trades.rowsPerPage")}` span so on phones only the page-size Select shows.

- [ ] **Step 6: Verify**

375×812: `/dashboard/trades` shows cards; tap opens TradeModal; Фильтры opens the sheet, every control operable (symbol/account dropdowns render above the sheet — if a portal dropdown appears UNDER the sheet, raise its portal `zIndex` to 9999 like date-picker's); Export/Import icons present and functional. Desktop: table + inline filters + column picker exactly as before. `npm run lint`, `npx tsc --noEmit`.

---

### Task 10: TradeModal — fullscreen on phones + responsive grids

**Files:**
- Modify: `frontend/components/TradeModal.tsx`

- [ ] **Step 1: Full-screen below sm**

Line 512: add the prop —
`<DialogContent className="w-[95vw] max-w-[95vw] sm:max-w-4xl max-h-[90vh] flex flex-col overflow-hidden" showCloseButton={true} fullScreenOnMobile>`

- [ ] **Step 2: Responsive grids**

- Line 525: `grid grid-cols-4 gap-2 px-4 pb-4` → `grid grid-cols-2 sm:grid-cols-4 gap-2 px-4 pb-4`. (Account keeps `col-span-2` = full row on mobile; symbol/direction become a 2-up row; the 7 price inputs become 2-up; datetime fields `col-span-2` = full width on mobile — all automatic.)
- Line 620 (TZ hint): `col-span-4` → `col-span-2 sm:col-span-4`.
- Line 629: `grid grid-cols-5 gap-2` → `grid grid-cols-1 sm:grid-cols-5 gap-2`; its confluences child (line 631) `col-span-4` → `sm:col-span-4`.
- Scan the rest of the file for any other unprefixed `grid-cols-N` (grep `grid-cols` in the file) and apply the same `grid-cols-1/2 sm:grid-cols-N` treatment where N > 2; lines 923/973 are already `grid-cols-1 sm:grid-cols-2` — leave.

- [ ] **Step 3: Verify**

375×812: open Добавить сделку — modal is full-screen, all inputs ≥ half-width, датавремя full width, no horizontal scroll, save works. Desktop: identical layout to before (4-col grid, centered 95vw dialog).

---

### Task 11: Calendar page — mobile stack + TradeCalendar dialog card rows

**Files:**
- Modify: `frontend/app/dashboard/calendar/page.tsx`
- Modify: `frontend/components/TradeCalendar.tsx` (day + week dialogs)

**Interfaces:**
- Consumes: `useIsMobile` (Task 3).

- [ ] **Step 1: Gate pixel-resize in `ResizableCard` (calendar/page.tsx:97-189)**

Inside `ResizableCard` add `const isMobile = useIsMobile();` (import the hook at top of file). Then:
- Card `style` (lines 157–162) → ignore stored width on mobile:

```tsx
      style={{
        width: !isMobile && size.width ? size.width : undefined,
        flexShrink: !isMobile && size.width ? 0 : undefined,
        flex: !isMobile && size.width ? "none" : "1 1 0%",
        minWidth: isMobile ? 0 : 220,
      }}
```

- Resize handle div (line 180): add `hidden md:flex` to its className (was `flex`).
- Reset button (167): add `hidden md:inline-flex` to its className.
- Card also needs `w-full` behavior on mobile: append `max-md:w-full` to the Card className (line 156 `"relative"` → `"relative max-md:w-full"`).

- [ ] **Step 2: Stack the two rows**

- Line 372: `p-5 space-y-4` → `p-3 sm:p-5 space-y-4`.
- Line 374 (top row): `flex gap-4 items-start flex-wrap` → `flex flex-col md:flex-row gap-4 items-stretch md:items-start md:flex-wrap`.
- Line 417 (bottom row): `flex gap-4 items-start` → `flex flex-col lg:flex-row gap-4 items-stretch lg:items-start`.
- Line 428 (right chart column): `<div className="space-y-4" style={{ flexShrink: 0 }}>` → `<div className="space-y-4 w-full lg:w-auto" style={{ flexShrink: 0 }}>`.

- [ ] **Step 3: TradeCalendar day/week dialogs — card rows on phones**

In `TradeCalendar.tsx`, both dialogs (day: lines 383–428, week: 448–497): add `hidden md:table` to each `<table className="w-full text-sm">` → `className="w-full text-sm hidden md:table"`, and insert a mobile list right before each `<table>` inside the same `overflow-y-auto flex-1` div:

Day dialog version:

```tsx
            <div className="md:hidden space-y-2">
              {selectedDay?.trades.map((t) => (
                <button key={t.id} type="button" onClick={() => setEditTrade(t)}
                  className="w-full text-left border border-border rounded-lg p-3 active:bg-muted/40">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-sm flex items-center gap-2">
                      {t.symbol}
                      <Badge variant={t.direction === "buy" ? "default" : "destructive"} className="text-[10px]">
                        {t.direction.toUpperCase()}
                      </Badge>
                    </span>
                    <span className={`font-semibold text-sm ${
                      t.net_pnl == null ? "text-muted-foreground" : t.net_pnl >= 0 ? "text-green-500" : "text-red-500"
                    }`}>{t.net_pnl != null ? fmtAbs(t.net_pnl, t.currency) : "—"}</span>
                  </div>
                  <div className="text-xs text-muted-foreground mt-1">
                    {fmtPrice(t.entry_price)} → {fmtPrice(t.exit_price)} · {fmtQty(t.lots)}
                  </div>
                </button>
              ))}
            </div>
```

Week dialog version: same card, plus the date on the second line — prepend `{fmtTradeTime(t, "dd.MM", t.close_time ? "close" : "open")} · ` to the entry→exit line, and map over `selectedWeek?.trades`. (`fmtAbs`, `fmtPrice`, `fmtQty`, `fmtTradeTime`, `Badge` are already in scope in this file — see the table cells.)

- [ ] **Step 4: Verify**

375×812 `/dashboard/calendar`: everything stacks in one column (daily P&L → recent trades → equity → calendar → drawdown → time perf); no horizontal page scroll; no resize handles visible; month navigation works; tapping a day opens the dialog with card rows; tapping a row opens TradeModal. Desktop: drag-resize still works, stored sizes still apply, dialogs show tables.

---

### Task 12: Analytics — KPI grids, resize gating, filter widths

**Files:**
- Modify: `frontend/app/dashboard/analytics/AnalyticsContent.tsx`
- Modify: `frontend/app/dashboard/analytics/AIFilterPanel.tsx`
- Modify: `frontend/app/dashboard/analytics/MissedTab.tsx`

- [ ] **Step 1: KPI grids**

- Line 1235 and line 1253: `grid grid-cols-3 xl:grid-cols-6 gap-3` → `grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3`.
- Grep the file for other unprefixed `grid-cols-` (survey: `grid-cols-2 lg:grid-cols-4` at ~1439 is fine 2-up); fix any `grid-cols-3+` without a mobile fallback the same way.

- [ ] **Step 2: Gate the drag-resizable chart card**

The resizable Card component lives around lines 100–195 (drag corner `onMouseDown` at ~188). Add `const isMobile = useIsMobile();` inside that component (import at file top). Then:
- Card `style` (line 157): `style={{ width, maxWidth: "100%", boxSizing: "border-box" }}` → `style={{ width: isMobile ? "100%" : width, maxWidth: "100%", boxSizing: "border-box" }}`.
- The corner resize-handle div (the one with the `onMouseDown` at ~188): add `hidden md:block` (or `md:flex` matching its current display class) to its className.
- Height: where the component resolves the chart height for `children(height)`, cap it on mobile: `children(isMobile ? Math.min(height, 260) : height)`.

- [ ] **Step 3: AIFilterPanel + MissedTab widths**

- `AIFilterPanel.tsx` lines ~134–142: each `min-w-[120px]` / `min-w-[140px]` → `w-full sm:w-auto sm:min-w-[120px]` (respectively `sm:min-w-[140px]`), and make their parent row `flex flex-wrap gap-2`.
- `MissedTab.tsx` line ~459: `w-[200px]` → `w-full sm:w-[200px]`.

- [ ] **Step 4: Verify**

375×812 `/dashboard/analytics`: tabs scroll in one row (Task 6); Overview KPI cards 2-up and readable; charts fill width at fixed height, no resize handles; nothing forces page-level horizontal scroll (the root `overflow-x-auto` should have nothing to scroll). Check each tab (PRO tabs show upsell for free users — layout still sane). Desktop: resize/drag unchanged.

---

### Task 13: Journal — toolbar, split gating, image touch-resize, height vars

**Files:**
- Modify: `frontend/app/dashboard/journal/JournalContent.tsx`
- Modify: `frontend/components/ResizableImage.tsx`

- [ ] **Step 1: Toolbar touch targets + scroll strip (lines 42-66)**

In `Toolbar`: change the `btn` helper `p-1.5` → `p-2`, every icon `size={14}` → `size={16}`, and the container (line 48) `flex items-center gap-0.5 flex-wrap border-b border-border pb-2 mb-2` → `flex items-center gap-0.5 overflow-x-auto no-scrollbar border-b border-border pb-2 mb-2`. Add `shrink-0` to each `<button>`'s classes (append inside the `btn()` template string) and to the `<Separator>`s so the strip scrolls instead of squashing.

- [ ] **Step 2: Gate the split compare view**

In `JournalPage`: `const isMobile = useIsMobile();` (import the hook). The split-pane render (~lines 977–1005) is conditioned on `secondDate` — change the condition to `secondDate && !isMobile` for BOTH the `ResizeDivider` and the second `DayEditor` pane, and give the first pane its full width when the split is inactive (it already handles `secondDate === null`; the simplest correct edit: compute `const splitActive = secondDate !== null && !isMobile;` once and use `splitActive` everywhere the render currently checks `secondDate`).

- [ ] **Step 3: Height via shell vars**

Line 796: `h-[calc(100dvh-56px)] md:h-[calc(100vh-0px)]` → `h-[calc(100dvh-var(--app-top)-var(--app-bottom))] md:h-[calc(100vh-0px)]`.

- [ ] **Step 4: ResizableImage → pointer events**

In `components/ResizableImage.tsx` (mouse handlers at ~25, 41–42, 74): replace the resize-handle's `onMouseDown` with `onPointerDown`, and the window `mousemove`/`mouseup` listeners with `pointermove`/`pointerup`. In the pointer-down handler add `(e.target as HTMLElement).setPointerCapture?.(e.pointerId)` and `e.preventDefault()` (prevents the page scrolling while dragging the handle). Keep the math identical (`e.clientX` exists on PointerEvent). Also add `touch-action: none` to the handle element's style/className (`[touch-action:none]`) so the browser doesn't hijack the gesture.

- [ ] **Step 5: Verify**

375×812 `/dashboard/journal`: toolbar is one scrollable row with comfortably tappable buttons; editing works; no split view artifacts; the page fills exactly the space between top bar and bottom nav (no double scrollbars, nothing hidden). Insert an image (PRO/demo data) → resize by dragging its handle with touch emulation. Desktop: Ctrl+click split still works with the mouse divider.

---

### Task 14: Wave B (1) — Accounts, EconomicCalendar, Partner

**Files:**
- Modify: `frontend/app/dashboard/accounts/page.tsx`
- Modify: `frontend/components/EconomicCalendar.tsx`
- Modify: `frontend/app/dashboard/partner/page.tsx`

- [ ] **Step 1: Accounts grids**

Grep `grid-cols` in `accounts/page.tsx`. Fix the non-responsive ones (survey: lines ~825 `grid-cols-2`/`grid-cols-3`, ~998 and ~1081 `grid-cols-2`): Read each context; where the grid holds form fields/stat blocks wider than ~160px, prefix: `grid-cols-2` → `grid-cols-1 sm:grid-cols-2`, `grid-cols-3` → `grid-cols-1 sm:grid-cols-3`. Where the cells are small (icon pickers, 2 tiny stats) leave 2-up. Verify each touched dialog at 375px afterwards.

- [ ] **Step 2: EconomicCalendar — week strip + event rows**

Week strip (line 225 `grid grid-cols-7 gap-1.5 p-2`): compact the cells for phones — `gap-1.5 p-2` → `gap-1 p-1.5 sm:gap-1.5 sm:p-2`; on the day `<button>` (line 239) `px-2 py-1.5` → `px-1 py-1 sm:px-2 sm:py-1.5` and add `min-w-0`. If verification at 375px still clips, fall back to a scroll strip: `grid grid-cols-7` → `flex overflow-x-auto no-scrollbar snap-x` with `snap-start shrink-0 w-[52px]` cells.

Event table (line 306): `<table className="w-full text-sm">` → `<table className="w-full text-sm hidden md:table">`, and insert before it a mobile list rendered from the same `dayEvents`:

```tsx
          <div className="md:hidden">
            {dayEvents.map((e) => {
              const ex = lookupExplainer(e.title, lang);
              const open = expanded === e.id;
              const past = now ? new Date(asUtc(e.event_time_utc)).getTime() < now.getTime() : false;
              return (
                <div key={e.id} className={cn("border-b last:border-0", past && "opacity-70")}
                  style={{ boxShadow: `inset 3px 0 0 ${IMPACT_COLOR[e.impact]}` }}>
                  <button type="button" onClick={() => ex && setExpanded(open ? null : e.id)}
                    className="w-full px-3 py-2.5 text-left">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="flex items-center gap-2">
                        <span className="inline-flex rounded-md bg-muted px-1.5 py-0.5 font-semibold tabular-nums">{e.currency}</span>
                        <span className="tabular-nums text-muted-foreground">{tzTime(e.event_time_utc, tz)}</span>
                        {past && <span className="text-[10px] uppercase tracking-wide text-muted-foreground">{t("econ.expired")}</span>}
                      </span>
                      <span className="tabular-nums text-muted-foreground">
                        {e.forecast ?? "—"} / {e.previous ?? "—"}
                      </span>
                    </div>
                    <p className="mt-1 text-sm">{e.title}</p>
                  </button>
                  {open && ex && (
                    <div className="space-y-1 bg-muted/30 px-3 py-2.5 text-sm">
                      <p><span className="font-semibold">{t("econ.explainer.what")}:</span> {ex.what}</p>
                      <p><span className="font-semibold">{t("econ.explainer.why")}:</span> {ex.why}</p>
                      <p><span className="font-semibold">{t("econ.explainer.effect")}:</span> {ex.effect}</p>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
```

(All referenced helpers — `lookupExplainer`, `IMPACT_COLOR`, `tzTime`, `asUtc`, `cn`, `expanded`, `now`, `lang` — are already in scope; mirror the table's own row logic.) The forecast/previous header pair needs no i18n label on mobile (values with `/` separator, matching the table column order forecast→previous).

- [ ] **Step 3: Partner — tables → cards, input width**

For each of the 3 `TabsContent` tables (referrals 135–160, commissions 172–195, payouts 207–232): add `hidden md:block` to the existing `overflow-x-auto` wrapper div, and insert a sibling mobile list `md:hidden divide-y divide-border` where each row becomes:

- referrals: `<div className="p-3"><div className="flex justify-between"><span className="font-medium text-sm">{r.username}</span>{badge}</div><div className="text-xs text-muted-foreground mt-0.5">{r.masked_email} · {formatDate(r.registered_at)}</div></div>`
- commissions: line 1 `{c.referral_username}` + right-aligned `{formatUsd(c.commission_amount)}` (bold); line 2 `{formatDate(c.created_at)} · {t("partner.commissions.amountPaid")}: {formatUsd(c.amount_paid)}` + `<CommissionStatusBadge …/>`.
- payouts: line 1 `{formatUsd(p.amount)}` (bold) + `<PayoutStatusBadge …/>`; line 2 `{formatDate(p.requested_at)} · {p.method.replace("_", " ").toUpperCase()}`; line 3 (if `p.admin_note`) the note in `text-xs text-muted-foreground`.

Payout dialog input: grep `w-[240px]` in the file → `w-full`.

- [ ] **Step 4: Verify**

375×812: accounts dialogs single-column and scrollable; `/dashboard/economic-calendar` and public `/calendar` — week strip fits or scrolls, events readable as rows, explainer expands; `/dashboard/partner` — stats 2-up, tabs scroll, lists as cards. Desktop: tables everywhere as before.

---

### Task 15: Wave B (2) — Auth pages, landing, small pages, ShareCardModal

**Files:**
- Modify: `frontend/app/login/page.tsx`, `frontend/app/register/page.tsx`, `frontend/app/forgot-password/page.tsx`, `frontend/app/reset-password/page.tsx`, `frontend/app/verify-email/page.tsx`
- Modify: `frontend/app/LandingClient.tsx`
- Modify: `frontend/app/dashboard/cancelled/page.tsx`
- Modify: `frontend/app/privacy/page.tsx`, `frontend/app/terms/page.tsx`
- Modify: `frontend/app/dashboard/support/page.tsx`
- Modify: `frontend/components/ShareCardModal.tsx`

- [ ] **Step 1: Auth gutters**

In each of the 5 auth pages, the centering wrapper `className="min-h-screen flex items-center justify-center"` → `"min-h-screen flex items-center justify-center p-4"`. (login:54; find the same wrapper in register/forgot-password/reset-password; verify-email uses a different inner div — still add `p-4` to its outer flex wrapper.)

- [ ] **Step 2: Landing grids**

- Line ~385: `grid-cols-4` → `grid-cols-2 md:grid-cols-4`.
- Line ~608: `grid-cols-3` → `grid-cols-1 sm:grid-cols-3`.
Read the surrounding JSX first; if a grid is a tiny icon strip that fits at 4-up on 375px, leave it and note why in the task report.

- [ ] **Step 3: Small pages**

- `cancelled/page.tsx:44`: `flex gap-3 mb-4` → `flex flex-col sm:flex-row gap-3 mb-4`; line 58 AccountMultiSelect `w-[180px] sm:w-[220px]` → `w-full sm:w-[220px]`.
- `app/dashboard/page.tsx` (~line 288): the overview date-filter row (AccountMultiSelect `w-[140px] sm:w-[260px]` + two `w-[130px]` DatePickers) — ensure the containing flex row has `flex-wrap`; add it if missing so nothing overflows at 375px.
- Billing note: verified during planning — both hand-rolled payment modals (`billing/page.tsx:249`, `:395`) already use `w-[calc(100%-2rem)] max-w-md` (and the tall one has `max-h-[90vh] overflow-y-auto`), so NO edit is needed; just confirm at 375px in the Task 18 sweep.
- `privacy` + `terms` root: `px-6 py-16` → `px-4 py-10 sm:px-6 sm:py-16`.
- `support/page.tsx` empty-state `p-12` → `p-6 sm:p-12`.
- Quick grep across `app/dashboard/{calculator,rules,confluences,settings,mentor,feature-request,guide,ai-free}` for `grid-cols-[3-9]` without `sm:`/`md:` fallback and for `w-[\d{3}px]` without `sm:` — fix any hits with the standard pattern; these pages are expected to be near-clean.

- [ ] **Step 4: ShareCardModal preview scale**

Line ~139: the preview box `style={{ width: 360, height: 360 }}` scaling a 1080px `TradeShareCard` by `PREVIEW_W/1080` — make it container-relative: keep 360 as the cap but shrink with the viewport:

```tsx
  const [previewW, setPreviewW] = useState(360);
  const previewRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = previewRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setPreviewW(Math.min(360, el.clientWidth)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
```

Wrap the preview in `<div ref={previewRef} className="w-full flex justify-center">`, and use `previewW` in place of the hard 360 for the box size and the scale factor (`previewW / 1080`). Read the file fully before editing — variable names must match its existing `PREVIEW_W` usage (replace the constant with the state).

- [ ] **Step 5: Verify**

375×812: login/register cards have a visible gutter; landing scrolls with no horizontal overflow top to bottom; cancelled filters stack; privacy/terms readable; share-card dialog fits with a proportionally scaled preview. Desktop spot-check: landing sections unchanged at 1280.

---

### Task 16: Trading page — mobile single-column layout

**Files:**
- Modify: `frontend/app/dashboard/trading/page.tsx`
- Modify: `frontend/lib/i18n.ts` (add `trading.ticket`)

- [ ] **Step 1: i18n**

RU: `"trading.ticket": "Тикет",` EN: `"trading.ticket": "Ticket",`.

- [ ] **Step 2: Restructure the three panes**

Add state: `const [mobilePane, setMobilePane] = useState<"ticket" | "positions">("ticket");`

1. Root (line 295): `flex h-screen overflow-hidden` → `flex flex-col md:flex-row h-[calc(100dvh-var(--app-top)-var(--app-bottom))] md:h-screen overflow-hidden`.
2. Account aside (297): `w-52 bg-card border-r border-border flex flex-col p-3 gap-2 overflow-y-auto shrink-0` → `hidden md:flex w-52 bg-card border-r border-border flex-col p-3 gap-2 overflow-y-auto shrink-0`. Insert BEFORE it a mobile account strip:

```tsx
      {/* Mobile: horizontal account chips */}
      <div className="md:hidden flex gap-2 overflow-x-auto no-scrollbar border-b border-border bg-card p-2 shrink-0">
        {accounts.map(a => (
          <Button key={a.id} variant={acct?.id === a.id ? "default" : "outline"} size="sm"
            onClick={() => setAcct(a)} className="shrink-0">
            {a.name}
          </Button>
        ))}
        {accounts.length === 0 && <p className="text-xs text-muted-foreground px-1 py-1.5">{t("trading.noMt5")}</p>}
      </div>
```

3. Top bar (316): `px-5 py-2.5 flex items-center gap-5 shrink-0` → `px-3 sm:px-5 py-2 sm:py-2.5 flex items-center gap-3 sm:gap-5 flex-wrap shrink-0`. Favorites strip (351): `overflow-x-auto max-w-md` → `overflow-x-auto no-scrollbar max-w-[40vw] sm:max-w-md`. Bid/Ask (344–345): `text-lg` → `text-base sm:text-lg`.
4. Mobile pane switcher — insert directly under the top bar div (after its closing tag, before the `flex-1 flex overflow-hidden` div at 371):

```tsx
          {/* Mobile: Ticket | Positions switcher */}
          <div className="md:hidden flex border-b border-border bg-card shrink-0">
            {(["ticket", "positions"] as const).map(p => (
              <button key={p} type="button" onClick={() => setMobilePane(p)}
                className={`flex-1 py-2.5 text-sm font-medium border-b-2 transition-colors ${
                  mobilePane === p ? "border-primary text-foreground" : "border-transparent text-muted-foreground"
                }`}>
                {p === "ticket" ? t("trading.ticket") : `${t("trading.openPositions")} (${positions.length + pending.length})`}
              </button>
            ))}
          </div>
```

5. Ticket panel (373): `w-80 border-r border-border bg-card/50 flex flex-col overflow-y-auto shrink-0` → `` `${mobilePane === "ticket" ? "flex" : "hidden"} md:flex w-full md:w-80 md:border-r border-border bg-card/50 flex-col overflow-y-auto shrink-0` ``.
6. Positions pane (593): `flex-1 overflow-y-auto p-5 space-y-6` → `` `${mobilePane === "positions" ? "block" : "hidden"} md:block flex-1 overflow-y-auto p-3 sm:p-5 space-y-6` ``.

- [ ] **Step 3: Verify**

375×812 (needs an MT5 account on the dev DB — if none syncs locally, verify layout with the empty/no-account states, and the pane switcher with mocked data if feasible): account chips scroll; тикет форма full-width, все контролы доступны; переключение на Позиции показывает карточки позиций/ордеров; ордер-кнопка нажимается (не обязательно исполнять ордер). No horizontal scroll anywhere. Desktop: 3-pane layout pixel-identical.

---

### Task 17: Backtest — panels + chart mobile

**Files:**
- Modify: `frontend/app/dashboard/backtest/_panels.tsx`
- Modify: `frontend/app/dashboard/backtest/page.tsx`
- Modify: `frontend/app/dashboard/backtest/_chart.tsx`

- [ ] **Step 1: `_panels.tsx` widths + grids**

Read the file around each hit of `w-40|w-44|w-64|w-16|w-20|w-28|grid-cols-[2-9]` (survey lines: 210, 303, 313, 322, 461, 489, 743; grids 143, 587). Pattern: fixed-width form controls → `w-full sm:w-40` (etc.); `grid-cols-3`/`grid-cols-4` stat grids → `grid-cols-2 sm:grid-cols-3` / `grid-cols-2 sm:grid-cols-4`. Tiny numeric inputs (`w-16`/`w-20`) inside flex rows can stay if the row wraps — ensure their parent has `flex-wrap`.

- [ ] **Step 2: `page.tsx`**

`SelectTrigger className="w-56"` (line ~228) → `w-full sm:w-56`. Grep the file for other unprefixed fixed widths ≥ 200px and treat the same.

- [ ] **Step 3: `_chart.tsx` mobile chart**

- Import `useIsMobile`; inside the chart component get `const isMobile = useIsMobile();`.
- Chart Card (line ~1458 `style={{ height: chartHeight }}`) → `style={{ height: isMobile ? Math.min(chartHeight, 340) : chartHeight }}`.
- Bottom resize handle (line ~1742 `absolute left-0 right-0 bottom-0 h-2 cursor-ns-resize`): add `hidden md:block`.
- Drawing toolbar: locate the container that renders the drawing tool buttons (in `_drawing_ui.tsx` or where `_chart.tsx` mounts it) and add `hidden md:flex` (spec: tools are mouse-only this pass; don't advertise dead buttons on touch).
- lightweight-charts touch pan/zoom: verify the chart options do NOT disable `handleScroll`/`handleScale` (grep `handleScroll` in `_chart.tsx`; defaults enable touch). If explicitly disabled, enable the touch sub-options.

- [ ] **Step 4: Verify**

375×812 `/dashboard/backtest`: account grid stacks; open a backtest → chart fills width at ≤340px height, pans/zooms with touch emulation (drag = pan; pinch can't be emulated — verify wheel-zoom on desktop unchanged); replay controls tappable; no drawing toolbar on mobile; stats panels stack without overflow. Desktop: everything as before including drawing.

---

### Task 19: Admin shell + pages (scope added by owner; run BEFORE Task 18)

**Files:**
- Modify: `frontend/app/admin/LayoutClient.tsx`, `frontend/app/admin/users/page.tsx`, `frontend/app/admin/users/[id]/page.tsx`, `frontend/app/admin/tickets/page.tsx`, `frontend/app/admin/feature-requests/page.tsx`, `frontend/app/admin/storage/page.tsx`, `frontend/app/admin/crypto/page.tsx`

Admin rule: tables keep horizontal scroll (NO card conversion); drawer stays the only mobile nav (no BottomNav).

- [ ] **Step 1: Shell (`LayoutClient.tsx`)** — wrapper `:59` `h-screen` → `h-dvh`; keep aside as-is otherwise; add the dashboard-drawer hardening (body scroll-lock + Escape effect on `mobileOpen`, `aria-label`/`aria-expanded` on the hamburger `:105`, hamburger `p-1` → `p-2`, in-drawer X `:76` gets `p-2 -m-1`); `aria-modal={mobileOpen || undefined}` + conditional `role="dialog"` on the aside.
- [ ] **Step 2: users list** — `:228` email td → add `max-w-[180px] truncate` (keep full value in `title`); nothing else (the `min-w-[1100px]` scroll wrapper is the intended phone behavior).
- [ ] **Step 3: users/[id]** — `:102` and `:261` `grid grid-cols-2` → `grid grid-cols-1 sm:grid-cols-2` (+ any `col-span-2` → `sm:col-span-2`, e.g. `:270`); `:116` account-row left side gets `min-w-0` + `truncate` on the name.
- [ ] **Step 4: tickets + feature-requests** — filter rows (`tickets:186`, `feature-requests:113`) get `flex-wrap`; their parent `flex items-center justify-between` rows get `flex-wrap gap-2` where the select would collide; `feature-requests` roots `:32`/`:107` `p-6` → `p-3 sm:p-6`; message bodies (`tickets:103`, `feature-requests:69`) add `break-words`.
- [ ] **Step 5: storage** — `:54` `p-8` → `p-4 sm:p-8`; `:127` table gets `min-w-[640px]` (so it scrolls in its `:126` wrapper instead of crushing); `:142` email td `max-w-[180px] truncate`.
- [ ] **Step 6: crypto** — `:35` row's text div gets `min-w-0` (+ `truncate` on the `@username (email)` line, full value in `title`); `:69` reject row gets `flex-wrap`.
- [ ] **Step 7: verify** — `npx tsc --noEmit`, `npm run lint`, `npm test` all clean/green.

### Task 20: Admin copier page

**Files:**
- Modify: `frontend/app/admin/copier/page.tsx`

- [ ] **Step 1:** root `:821` `p-8` → `p-4 sm:p-8`.
- [ ] **Step 2:** positions table `:273` and pendings table `:302` — each nested inside `<td colSpan>` with NO scroll wrapper: wrap each `<table>` in `<div className="overflow-x-auto">…</div>`.
- [ ] **Step 3:** NodeForm `:207` `grid grid-cols-2 gap-3` → `grid grid-cols-1 sm:grid-cols-2 gap-3`; `col-span-2` at `:240`/`:241` → `sm:col-span-2`.
- [ ] **Step 4:** `:366` `{node.login} @ {node.server}` cell → add `break-all` (or `whitespace-normal break-all` if the cell inherits nowrap).
- [ ] **Step 5:** `:690` unmapped-symbols `.join(", ")` line → add `break-words`.
- [ ] **Step 6:** leave as-is, document in report: 6-button actions cell (scrolls with the table), native `confirm()` calls, hover-only titles, log table (already wrapped).
- [ ] **Step 7: verify** — `npx tsc --noEmit`, `npm run lint`, `npm test`.

### Task 18: Full verification sweep + fixups

**Files:** whatever the sweep uncovers (expect a tail of one-line class fixes).

- [ ] **Step 1: Static checks**

`npm run lint` → 0 errors. `npx tsc --noEmit` → clean. `npm test` → all suites green (incl. the 2 new ones).

- [ ] **Step 2: Mobile walk (375×812, dark theme, logged-in dev user)**

Ensure backend (uvicorn) + frontend dev server run; browser at `mobile` preset. Visit and screenshot EVERY page, checking: no horizontal body scroll, no clipped/overflowing dialog, primary actions reachable and tappable:
`/` (landing) · `/login` · `/register` · `/forgot-password` · `/reset-password` · `/dashboard` · `/dashboard/journal` · `/dashboard/trades` (+ open TradeModal, filters sheet, import wizard first screen, export dialog) · `/dashboard/analytics` (every tab) · `/dashboard/calendar` (+ day/week dialogs) · `/dashboard/accounts` (+ add-account dialogs) · `/dashboard/calculator` · `/dashboard/trading` · `/dashboard/rules` · `/dashboard/confluences` · `/dashboard/settings` · `/dashboard/billing` · `/dashboard/mentor` · `/dashboard/support` · `/dashboard/guide` · `/dashboard/cancelled` · `/dashboard/partner` (partner-enabled user or verify layout empty-state) · `/dashboard/backtest` (+ open a replay chart) · `/dashboard/ai-free` · `/dashboard/feature-request` · `/dashboard/economic-calendar` · `/calendar` · `/privacy` · `/terms` · demo flow (`/demo`) · admin (owner-scope addition): `/admin` · `/admin/users` (+ one user detail) · `/admin/tickets` · `/admin/feature-requests` · `/admin/storage` · `/admin/crypto` · `/admin/payouts` · `/admin/copier` (needs an is_admin login on the local DB — ask the owner for dev-admin credentials or have them log in in the preview pane).

- [ ] **Step 3: Light theme spot check**

Toggle light theme; re-check bottom nav, sheet, trades cards, economic calendar rows.

- [ ] **Step 4: Tablet + desktop regression**

768×1024: bottom nav GONE at md (768 is md — verify which side of the boundary the bar sits on; it must be hidden at ≥768), sidebar visible, tables back. 1280: full desktop walk of the 6 most-touched pages (trades, analytics, calendar, journal, trading, backtest) against pre-change behavior — resize handles, split view, column picker, drawing tools all work.

- [ ] **Step 5: Fix everything found, re-verify, report**

Fix-ups follow the same constraints. Final report to the owner: per-page screenshot set + list of changes; then WAIT for the owner's go-ahead for the single commit.
