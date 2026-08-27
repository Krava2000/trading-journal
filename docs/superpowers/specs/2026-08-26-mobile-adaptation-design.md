# Mobile adaptation: phone-friendly frontend — design

Date: 2026-08-26
Status: approved (walked through with the owner; parity level, bottom nav,
card-based tables, PWA manifest, and foundation-first execution chosen
explicitly)

## Problem

The app must be fully usable from a phone on every page a regular user can
reach. Today the coverage is uneven: the dashboard shell has a working
mobile drawer and a few pages (landing, journal, overview, TradeCalendar)
carry real responsive work, but a survey of the whole frontend found:

- Pages with **zero** responsive handling: `dashboard/calendar` (pixel-sized
  resizable cards, mouse-only), `dashboard/trading` (528px of fixed side
  panels on a 375px viewport), all auth pages (card flush against screen
  edges), `EconomicCalendar` (event table clipped by `overflow-hidden`),
  `ai-free`, `privacy`, `terms`, `app/calendar`.
- The base `DialogContent` has no `max-h`/scroll — tall dialogs clip off
  both ends of the screen (~26 call sites affected); 4 dialogs override the
  mobile width guard via twMerge (`max-w-md` beats `max-w-[calc(100%-2rem)]`).
- The trades table renders ~19 nowrap columns; the Export/Import buttons are
  `hidden sm:inline-flex` with no mobile fallback — the features are
  unreachable from a phone.
- TradeModal's body is `grid grid-cols-4` → ~80px price inputs at 375px.
- Analytics' 8 pill tabs wrap into 4–5 rows (a previous tab-scroll attempt
  was reverted; dead `.tabs-scrollbar` CSS remains).
- Every Button size is 24–36px; journal toolbar buttons ~26px — all below
  the 44px touch minimum.
- Mouse-only drag interactions are dead on touch: calendar card resize,
  analytics chart resize, journal split divider, TipTap image resize,
  backtest drawing tools (39 mouse handlers).
- No `useIsMobile`/`useMediaQuery` primitive, no Sheet/Drawer component, no
  viewport config (`viewportFit`), no safe-area handling, no PWA manifest.

## Decision summary

- **Parity level: full.** Every user-facing feature must work from a phone,
  including trade entry, imports, live trading, and the backtest replay.
  Single deliberate exception: backtest **drawing tools** stay mouse-only in
  this pass (converting 39 handlers in the 2972-line `_chart.tsx` is a
  follow-up task); everything else on the backtest page must work on touch.
- **Navigation: bottom tab bar + existing drawer.** A fixed bottom bar
  (`md:hidden`) with Overview / Journal / Trades / Analytics / More. "More"
  opens the existing drawer — nav-item logic (paywall locks, badges, i18n)
  stays in one place.
- **Wide tables → cards on mobile.** Primary data tables (trades list,
  partner tables, economic-calendar events, calendar day/week dialogs)
  render as compact cards/rows under `md`; the desktop table markup is
  unchanged. Exception: the CSV import preview stays a scrollable table
  (cards make no sense for a file preview grid).
- **PWA manifest**, no service worker: `app/manifest.ts` + icons so "Add to
  Home Screen" yields a standalone app-like window. No offline mode, no
  push.
- **Execution: foundation-first.** Phase 1 builds shared primitives; pages
  are then swept in three waves. Systemic bugs are fixed once at the
  primitive level, not per page.

## Phase 1 — Foundation

### Viewport + PWA
- `app/layout.tsx`: add `export const viewport: Viewport` with
  `width: "device-width"`, `initialScale: 1`, `viewportFit: "cover"`
  (required for `env(safe-area-inset-*)` to be non-zero), and `themeColor`
  entries for light/dark.
- `app/manifest.ts` (Next metadata route): name/short_name DnevnikTrade,
  `display: "standalone"`, `start_url: "/dashboard"`, theme/background
  colors matching the dark theme, icons.
- Generate PNG icons from `app/icon.svg`: 192, 512, 512-maskable, plus
  `apple-touch-icon` (180). Store under `public/` (manifest icons) and
  `app/apple-icon.png` (Next convention).

### globals.css
- Safe-area utilities (Tailwind v4 `@utility`): `pb-safe`, `pt-safe`, and a
  combined bottom-nav padding helper.
- `-webkit-tap-highlight-color: transparent` on the root;
  `touch-action: manipulation` on buttons/links/inputs (kills double-tap
  zoom and the legacy tap delay).
- CSS variables for mobile chrome height — `--app-top` (mobile top bar) and
  `--app-bottom` (bottom nav + safe area), set to 0 at `md+`. Pages that
  today hardcode `h-[calc(100dvh-56px)]` (journal) switch to these vars.
- `.no-scrollbar` utility (hide scrollbar, keep scrolling) for horizontal
  tab/chip strips.
- Delete the dead `.tabs-scrollbar` block (remnant of the reverted analytics
  tab-scroll).

### Primitives
- `hooks/useIsMobile.ts`: `matchMedia("(max-width: 767px)")`-based, SSR-safe
  (returns false until mounted; consumers must not change server-rendered
  markup based on it — Tailwind classes handle layout, the hook only gates
  behavior like drag-resize handlers or split view).
- `components/ui/sheet.tsx`: bottom sheet built on `@base-ui/react` Dialog —
  slides from the bottom, rounded top, drag-handle indicator, safe-area
  bottom padding, `max-h-[85dvh]` with internal scroll. Used for mobile
  filters (trades), column picker, and any picker that outgrows a popover.
- `components/ui/dialog.tsx`:
  - Base `DialogContent` gains `max-h-[calc(100dvh-2rem)] overflow-y-auto`.
    Callers that already manage height (`flex flex-col` + inner scroller,
    e.g. TradeModal, import wizard) keep working — their own `max-h-*`
    wins via twMerge, and `overflow-y-auto` on the container is harmless
    when children scroll internally.
  - New `fullScreenOnMobile` boolean prop on `DialogContent` for complex
    forms: below `sm` the dialog becomes `inset-0 h-dvh w-screen
    max-w-none max-h-none rounded-none translate-x-0 translate-y-0 top-0
    left-0`. Used by TradeModal (and any dialog that proves cramped during
    verification).
  - Close button: `icon-sm` (28px) → 44px hit area via padding/pseudo-area
    without growing the visual glyph.
  - Fix the 4 width-overflow call sites (unprefixed `max-w-*` →
    `sm:max-w-*`): `dashboard/page.tsx:456`, `accounts/page.tsx:1322`,
    `backtest/_panels.tsx:134`, `ShareCardModal.tsx:114`.
- `components/ui/tabs.tsx`: `TabsList` becomes horizontally scrollable when
  it overflows (`overflow-x-auto no-scrollbar` + edge-fade mask), all
  variants. Fixes analytics (8 tabs) and partner in one place.
- Touch targets: targeted bumps only (journal toolbar, dialog close, bottom
  nav ≥48px rows). Global Button sizes are NOT changed — desktop density
  stays.
- `components/ui/date-picker.tsx`: add vertical clamp/flip (today the
  calendar can open off-screen at the bottom of a phone viewport).

## Phase 2 — Shell (`LayoutClient.tsx`)

- **BottomNav** component (`md:hidden`, fixed bottom, z above content, safe
  area padding): Overview `/dashboard`, Journal `/dashboard/journal`,
  Trades `/dashboard/trades`, Analytics `/dashboard/analytics`, More.
  - "More" opens the existing drawer (`setMobileOpen(true)`); no duplicated
    nav config.
  - Active tab highlighted with the accent color; unread-support badge dot
    shown on "More" when `unreadSupport > 0`.
  - Analytics tap for free users: the nav item is not plan-locked today
    (page self-gates) — same behavior, plain link.
- `<main>` gets bottom padding `pb-[var(--app-bottom)]` so content never
  hides behind the bar; the shell sets `--app-top`/`--app-bottom`.
- Mobile top bar: made full-bleed (escape `main`'s horizontal padding) so
  its background reaches the screen edges.
- Drawer hardening: body scroll-lock while open, Escape to close,
  `aria-expanded`/`aria-label` on the hamburger, `role="dialog"` +
  `aria-modal` on the aside when in drawer mode.
- Demo banner offsets keep working (banner + top bar + bottom nav must not
  overlap; verify on the demo account).

## Phase 3 — Wave A (daily-use pages)

### Trades (`dashboard/trades/page.tsx`)
- Below `md`: card list replaces the table. Card row: symbol + direction
  badge, colored P&L, open date/time (account TZ via `fmtTradeTime`),
  status/win indicator; tap opens the existing TradeModal edit flow.
  Desktop table markup unchanged (`hidden md:block` / `md:hidden` split).
- Filters move into a Sheet behind a "Filters" button on mobile. The
  column picker stays desktop-only — it configures table columns, and the
  mobile cards have a fixed field set.
- Export/Import become reachable on mobile (icon buttons or a row in the
  Filters sheet). The import wizard dialog already handles height; its
  preview table stays `overflow-x-auto`.
- Pagination: compact controls (prev/next + page indicator).

### TradeModal (`components/TradeModal.tsx`)
- Full-screen below `sm` (recipe from Phase 1).
- Body grids: `grid-cols-4` → `grid-cols-2 sm:grid-cols-4`; `grid-cols-5`
  (confluences/rating) → `grid-cols-2 sm:grid-cols-5`; the two
  `datetime-local` fields full-width on mobile.
- Image lightbox already viewport-relative — keep.

### Calendar page (`dashboard/calendar/page.tsx`)
- Below `md`: plain vertical stack — daily P&L, equity, drawdown, time
  charts full-width at fixed default heights; `TradeCalendar` full-width;
  weekly-stats column below the calendar. Pixel-persisted resize (width
  AND height) applies only at `md+`; resize handles hidden on touch.
- The bottom row loses its no-wrap flex so nothing overflows.
- Day/week dialogs: their raw `<table>`s become compact card rows on
  mobile (same fields as the trades card).

### Analytics (`dashboard/analytics/`)
- Tabs: fixed by the Phase-1 scrollable TabsList.
- KPI grids: `grid-cols-3 xl:grid-cols-6` → `grid-cols-2 sm:grid-cols-3
  xl:grid-cols-6`; audit `grid-cols-2 lg:grid-cols-4` blocks (2-up at 375px
  is acceptable for small stat cards; demote to 1-up only if content
  clips).
- Chart cards: drag-resize (mouse-only) disabled below `md` via
  `useIsMobile`; mobile uses fixed default heights.
- `AIFilterPanel`: `min-w-[120–140px]` → flexible/full-width rows on
  mobile; its portal dropdown already clamps vertically.
- The by-symbol table keeps `ui/table.tsx`'s built-in `overflow-x-auto`
  (narrow enough; not card-ified).
- Page root keeps `overflow-x-auto` only as a safety net; goal is nothing
  actually overflows.

### Journal (`dashboard/journal/JournalContent.tsx`)
- Toolbar: buttons to ≥40px visual / 44px hit area, single-row
  `overflow-x-auto no-scrollbar` strip instead of wrapping.
- Split compare view: not rendered below `md` (it is Ctrl+click-only
  anyway); `ResizeDivider` stays desktop.
- `ResizableImage.tsx`: `mousedown/mousemove/mouseup` → pointer events so
  image resize works with a finger (small, contained change).
- Height math switches to `--app-top`/`--app-bottom` vars.

### Overview (`dashboard/page.tsx`)
- Fix the one overflowing dialog (`:456`).
- Verify the date-filter row fits at 375px (two `w-[130px]` pickers + gap
  is borderline); allow wrap.

## Phase 4 — Wave B (secondary pages)

- **Accounts**: dialog `:1322` width fix (Phase 1 list); non-responsive
  `grid-cols-2/3` blocks → stack on mobile; the 9 dialogs inherit the base
  max-h fix; OAuth popup path untouched.
- **Billing**: the two hand-rolled `fixed inset-0` payment modals get
  `w-[calc(100%-2rem)] max-h-[85dvh] overflow-y-auto`.
- **Partner**: 3 tables → card rows on mobile; TabsList fixed by Phase 1;
  `w-[240px]` input → full-width on mobile.
- **Economic calendar** (`components/EconomicCalendar.tsx` — used by both
  `/dashboard/economic-calendar` and public `/calendar`): week strip
  `grid-cols-7` → horizontally scrollable snap strip on mobile; the event
  `<table>` (currently clipped by `overflow-hidden`) → card rows below
  `md` (time, currency+impact, event name, actual/forecast/previous).
- **Cancelled**: `w-[180/200/220px]` filters → `w-full sm:w-[…]` +
  `flex-wrap`.
- **Auth pages** (`login`, `register`, `forgot-password`, `reset-password`,
  `verify-email`): add `p-4` to the centering wrapper so the card gets a
  gutter. `GoogleSignInButton` verified at 343px content width.
- **Landing**: `grid-cols-4` (:385) → `grid-cols-2 md:grid-cols-4`;
  `grid-cols-3` (:608) → `grid-cols-1 sm:grid-cols-3` (verify against
  actual content).
- **Guide / AI-free / Privacy / Terms**: padding normalization
  (`px-4`/`py-8` mobile scale); no structural work.
- **Calculator / Rules / Confluences / Settings / Mentor / Support /
  Feature-request**: audit-level fixes only (a `grid-cols-2` here, a
  `p-12` empty state there); these pages are already `max-w-*` centered
  single columns.
- **ShareCardModal**: preview scales to container width on mobile instead
  of the hard 360px box.

## Phase 5 — Wave C (hard pages)

### Trading (`dashboard/trading/page.tsx`)
- Below `md`: single-column layout — account picker as a Select (or chip
  strip) on top; then a Tabs pair "Ticket | Positions"; ticket form
  full-width; positions as card rows. Desktop three-pane layout unchanged
  at `md+`.
- Order placement fully works from a phone (full parity requirement).
- The page's own `h-screen` accounts for `--app-top`/`--app-bottom`.

### Backtest (`dashboard/backtest/`)
- `page.tsx` account grid already responsive; `SelectTrigger w-56` →
  responsive.
- `_panels.tsx`: fixed widths (`w-40/44/64/16/20/28`) → flexible on
  mobile; `grid-cols-2/3/4` → responsive; the `max-w-md` dialog fixed in
  Phase 1.
- Chart: lightweight-charts ships touch pan/zoom — verify enabled; chart
  height gets a sane mobile default; the `h-2` bottom resize handle is
  desktop-only.
- Replay controls (play/pause/speed/step) reachable and ≥44px on mobile.
- **Drawing tools stay mouse-only** (deliberate; follow-up task:
  convert the 39 mouse handlers + `_drawing_ui.tsx` to pointer events).
  The drawing toolbar is hidden below `md` to avoid advertising dead
  buttons.

## i18n

New keys (both RU and EN) for: bottom nav labels (reuse existing `nav.*`
where possible; new `nav.more`), mobile filter sheet titles, any new
buttons. No key renames.

## Testing & verification

- Dev server via `.claude/launch.json` + in-app browser; emulate 375×812
  (mobile preset, touch emulation active) and walk EVERY page listed above:
  no horizontal body scroll, no clipped dialogs, all actions reachable.
  Screenshots per page for the final report. Spot-check 768 (tablet) and
  desktop for regressions (bottom nav hidden, tables back, resize handles
  back).
- Dark + light theme spot checks (bottom nav, sheet, cards).
- `npm run lint`, `npx tsc --noEmit`, `npm test` (existing 21 jest suites)
  must pass.
- New unit tests: only where cheap and stable — `useIsMobile` and BottomNav
  render/active-state; no snapshot sprawl.
- Single commit at the end after the owner reviews (project convention:
  batch commits, no auto-commit).

## Phase 6 — Admin panel (scope added 2026-08-27 by owner request)

The admin panel (`app/admin/`, 12 files / ~2600 lines, own shell separate
from the dashboard shell) becomes phone-friendly to the same "usable, no
breakage" standard, with one deliberate difference: dense admin tables KEEP
horizontal scroll inside their wrappers (no card conversion) — the admin is
the owner's own tooling, and 13-column data grids are better scrolled than
card-ified. No bottom nav for admin: its existing hand-rolled drawer (8 nav
items) remains the mobile navigation, hardened the same way as the
dashboard drawer.

- **Shell** (`admin/LayoutClient.tsx`): wrapper/main `h-screen` → dvh;
  drawer hardening (body scroll-lock, Escape, aria, ≥44px hamburger/close
  targets).
- **Pages**: root padding normalization (`p-8`/`p-6` → `p-4 sm:p-8` /
  `p-3 sm:p-6`); email/username cells get `max-w` + truncate; missing
  `overflow-x-auto`/`min-w` on tables added (storage, copier
  positions/pendings); filter-button rows wrap (tickets,
  feature-requests); message bubbles get `break-words`; unprefixed
  `grid-cols-2` form/info grids → `grid-cols-1 sm:grid-cols-2`; `min-w-0`
  on flex text children next to `shrink-0` links (crypto).
- **Copier page** (875 L) is its own implementation task: form grid,
  wrapper fixes for the nested positions/pendings tables, long
  `login @ server` strings, unmapped-symbols line wrap. Native `confirm()`
  dialogs stay (functional; styling off-pattern is pre-existing debt).
- Hover-only `title=` affordances on truncated admin cells are accepted
  residue on touch (16 sites) — admin-grade tradeoff, documented, not
  fixed in this pass.

## Out of scope

- Backtest drawing tools on touch (explicit follow-up).
- Service worker / offline / push notifications.
- Blog pages (`app/blog/`) — already have their own responsive layout.
- Redesigning desktop layouts or Button size scale.
- Landing `TiltGroup` mouse-tilt (decorative, hidden on mobile already).
