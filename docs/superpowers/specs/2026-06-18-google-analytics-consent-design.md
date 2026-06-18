# Google Analytics 4 (no consent banner) — Design

**Date:** 2026-06-18
**Status:** Approved (design) — **revised**: cookie-consent banner dropped per user
decision ("давай сделаем но без банера про кукисы"). GA loads unconditionally,
mirroring the existing Yandex.Metrika.

**Author:** brainstormed with Claude

## Problem

The site has no Google Analytics. The only analytics today is **Yandex.Metrika**,
hardcoded in the root layout (`frontend/app/layout.tsx:79-89`) and loaded
unconditionally with no consent banner (and `webvisor: true`, i.e. session
recording). We want GA4 alongside it.

## Goal

Add **Google Analytics 4** to the whole site (landing, blog, dashboard, auth),
loaded the same way Yandex is — unconditionally, no consent banner. Correctly
track client-side (App Router SPA) navigations, not just the first page load.

## Decisions (locked)

- **No consent banner / no Consent Mode** — GA loads unconditionally, like Yandex.
- **Implementation:** raw `gtag.js` via `next/script` (`afterInteractive`),
  mirroring the existing Yandex block. Not `@next/third-parties`.
- **Measurement ID** from env `NEXT_PUBLIC_GA_ID` (`G-XXXXXXXX`). If unset, the
  `<Analytics>` component renders nothing (graceful no-op in dev / on missing env).
- **SPA pageviews:** config runs with `send_page_view: false`; a client effect
  fires `page_view` on every `usePathname()` / `useSearchParams()` change
  (including initial mount). Without this GA records only the first URL per visit,
  because App Router navigations don't reload the page.
- **Privacy policy:** update it to truthfully state analytics cookies are used
  (Google Analytics + Yandex.Metrika). The current text falsely claims none are
  used — already untrue due to Yandex; GA makes the fix mandatory.

## Design

### New files

- **`frontend/lib/gtag.ts`**
  - `export const GA_ID = process.env.NEXT_PUBLIC_GA_ID;`
  - `export function pageview(url)` → calls `window.gtag('event','page_view',…)`
    defensively (no-op if `window.gtag` absent). Gated on `window.gtag` presence,
    NOT on `GA_ID`, so it stays unit-testable; the component decides whether to
    mount based on `GA_ID`.
- **`frontend/components/Analytics.tsx`** — `"use client"` component.
  - Returns `null` when `GA_ID` is unset.
  - Renders the gtag.js loader `<Script>` + an inline config `<Script>`
    (`gtag('config', GA_ID, { send_page_view: false })`).
  - Inner `PageViewTracker` (wrapped in `<Suspense>` because `useSearchParams`
    requires it) fires `pageview()` on route change.

### Modified files

- **`frontend/app/layout.tsx`** — import and mount `<Analytics />` in `<body>`
  (next to the existing Yandex block). Yandex stays exactly as-is.
- **`frontend/lib/i18n.ts`** — add `privacy.s5analytics` (RU + EN) and rewrite
  `privacy.s6text` (RU + EN) to acknowledge analytics cookies.
- **`frontend/app/privacy/page.tsx`** — add one `<li>{t("privacy.s5analytics")}</li>`
  to the "Third-Party Services" section (it renders explicit `<li>` items).
- **`frontend/.env.local`** — `NEXT_PUBLIC_GA_ID=G-XXXXXXXX` (and the production
  env on the server). Document in `CLAUDE.md` env section.

### Out of scope

- No consent banner, no Consent Mode v2, no `store/consent.ts` (all dropped).
- Yandex.Metrika unchanged (ID stays hardcoded; loading unchanged).
- No custom GA events beyond `page_view`.
- No backend changes.

## Prerequisite (user, in parallel)

Create a GA4 property + Web data stream for `dnevnik.trade`
(GA → Admin → Data Streams → Web) and obtain the **Measurement ID** `G-XXXXXXXX`.
Code ships without it; tracking activates once the env var is set.

## Testing

- **Unit (jest):**
  - `lib/gtag.ts`: `pageview()` calls `window.gtag` with the right args; no-op /
    no throw when `window.gtag` is absent.
  - `components/Analytics.tsx`: with `GA_ID` set, renders the gtag.js `<Script>`
    (src contains the id) and `PageViewTracker` fires `pageview` with the current
    `pathname?search` on mount.
- **Type/lint:** `tsc` + eslint (CI parity).
- **Manual (preview):** with `NEXT_PUBLIC_GA_ID` set, `…/g/collect` request fires
  on load; a second fires on client navigation; the `_ga` cookie is set.
