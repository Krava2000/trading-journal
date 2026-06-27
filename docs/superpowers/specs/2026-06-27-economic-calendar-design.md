# Economic Calendar — Design Spec

- **Date:** 2026-06-27
- **Status:** Approved design, pending implementation plan
- **Feature flag:** `ECONOMIC_CALENDAR_ENABLED` (default off until first deploy verified)

## 1. Goal

Add an economic-calendar feature that shows traders upcoming and recent
high-impact macro news (interest-rate decisions, CPI, NFP, PMI, GDP, etc.),
in the spirit of investing.com/economic-calendar and ftmo.com/en/calendar.

Two surfaces over one data store:

1. **Public, server-rendered page** at `/calendar` — crawlable, fast, open to
   anyone, with register CTAs. Primary purpose is SEO/acquisition: capture
   "экономический календарь" / "calendar" search intent and funnel visitors
   into the journal. RU is the priority market.
2. **Dashboard tab** at `/dashboard/economic-calendar` — the same calendar for
   logged-in users, defaulting to their account timezone.

## 2. Non-goals (v1)

- **No trade ↔ news linkage.** No "this trade was taken during red-folder news"
  flags, no discipline stats. (The ingestion daemon quietly accumulates history
  so this is *possible* later, but nothing trade-coupled ships in v1.)
- **No EN SEO.** EN is available only via the existing client-side language
  toggle. No `/en/calendar` route, no `hreflang`, no per-locale canonical. RU is
  always the priority; EN merely needs to exist as an option.
- **No alerts** (email/push reminders before an event).
- **No "add to calendar" / .ics export** (the Actions column in FTMO's UI).
- **No crypto/earnings/dividend calendars.** Forex-macro events only (what the
  source feed provides).
- **No RU translation of event names.** Event titles render in English in both
  locales (the feed is English-only; auto-translating indicator names is risky
  and out of scope). Only the curated *explainers* are in RU.

## 3. Resolved decisions

| Question | Decision |
|---|---|
| Scope | Standalone reference calendar, public page + dashboard tab. No journal integration in v1. |
| Data source | ForexFactory weekly JSON feeds via `faireconomy.media` CDN (free, no key). Verified live 2026-06-27. Same source FTMO uses. |
| Storage model | **Approach A** — background daemon → `economic_event` DB table → read from our DB (mirrors the existing `historical_refresh` pattern). |
| SEO market | RU-primary, single URL. EN via client toggle only. |
| Event names | English-only (from feed), in both locales. |
| Explainers | Curated **RU** content asset in the repo; EN optional/fallback. |
| Plan gating | **Free for everyone.** No `PlanGate` — gating an in-app copy of a publicly-free tool would be incoherent. |
| Default filter | Impact = **High** on by default; Medium/Low/Holiday toggles available. |

## 4. Architecture

Reuses three established codebase patterns: the **background daemon** started
from the FastAPI lifespan (`historical_refresh`, `db_backup`), the **feature
flag** gate (`CTRADER_ENABLED`), and the **server-component-owns-metadata +
client-island** SSR pattern (landing `page.tsx` → `LandingClient`; blog
`generateMetadata`).

### 4.1 Data source & ingestion daemon

New module `backend/economic_calendar_refresh.py`:

- Started from `main.py` lifespan alongside the other daemons, behind
  `ECONOMIC_CALENDAR_ENABLED`. Short-circuits under pytest (same guard style as
  `historical_refresh`: `HISTORICAL_REFRESH_DISABLED`/pytest entrypoint check).
- Polls three feeds every ~30 min:
  - `https://nfs.faireconomy.media/ff_calendar_lastweek.json`
  - `https://nfs.faireconomy.media/ff_calendar_thisweek.json`
  - `https://nfs.faireconomy.media/ff_calendar_nextweek.json`
- Feed event shape (verified): `title`, `country` (currency code, e.g. `USD`),
  `impact` (`Low`/`Medium`/`High`/`Holiday`), `date` (ISO 8601 with US-Eastern
  offset, e.g. `2026-06-21T21:00:00-04:00`), `forecast`, `previous`, and
  `actual` (populated once the event releases).
- **Timezone normalization:** parse the offset-aware `date` and store as **UTC**
  (matches the rest of the app — all timestamps are UTC in DB, rendered per
  viewer TZ). Never store the wall-clock string.
- **Dedup / upsert key:** the feed has no event ID, so compute a stable
  `event_key = sha1(f"{country}|{title}|{event_time_utc.isoformat()}")`. Upsert
  on `event_key` (reuse `db_utils.upsert`). Re-polls update
  `actual`/`forecast`/`previous` in place (a previously-empty `actual` fills in
  after release).
- **History accumulation:** past events are never deleted. Each `lastweek` poll
  persists the prior week's events + final actuals permanently, so the table
  grows into a real history dataset over time (substrate for future
  trade-linkage and for SEO depth).
- All network/parse failures are logged and swallowed (never crash the daemon or
  the app), same posture as `gdrive_backup`/`historical_refresh`.

### 4.2 Data model

New `EconomicEvent` in `backend/models.py`:

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `event_key` | String, unique index | dedup hash |
| `title` | String | English, from feed |
| `currency` | String(8), index | e.g. `USD` |
| `impact` | String(16), index | `low`/`medium`/`high`/`holiday` (normalized lowercase) |
| `event_time_utc` | DateTime(timezone=True), index | UTC |
| `actual` | String, nullable | feed value (kept as string — feed is unitful, e.g. `"3.5%"`) |
| `forecast` | String, nullable | |
| `previous` | String, nullable | |
| `created_at` | DateTime | |
| `updated_at` | DateTime | bumped on each upsert |

Composite index on `(event_time_utc, impact)` to serve the common window+impact
query. No `user_id` — this is global shared reference data, not per-user.

**Migration (per the transition-state rule in CLAUDE.md):** the column/table
must land in BOTH (1) `models.py` + an autogenerated Alembic revision, AND
(2) the raw `CREATE TABLE IF NOT EXISTS` / DDL block in `main.py`. A
revision-only change is invisible on prod. Review the generated revision; add
the composite index by hand if autogenerate misses it.

### 4.3 Explainers (curated RU content asset)

The feed has no descriptions. Explainers are a repo-managed asset, not DB data.

- File: `backend/economic_event_explainers.py` (or a JSON it loads), a dict
  keyed by a **normalized event key** → `{ "ru": {...}, "en": {...} }`, where
  each locale has `what` (что это), `why` (почему важно для трейдера),
  `effect` (обычное влияние на валюту).
- **Key normalization:** lookup is two-tier:
  1. exact `title` match;
  2. fallback by *family* — strip trailing frequency/qualifier suffixes
     (` m/m`, ` y/y`, ` q/q`, ` q/q p`, ` (QoQ)`, etc.) and match the root
     indicator, so `CPI m/m` and `CPI y/y` share one explainer but
     `Core CPI` stays distinct.
- Served as part of the events API response (`explainer` field per event,
  locale-selected) OR shipped to the client as a static map keyed by normalized
  title — decide in the plan; leaning **client-side static map** so the public
  HTML stays cacheable and explainers don't bloat every row server-side.
- **Initial coverage:** Claude drafts RU explainers for the ~50 most common
  recurring high-impact events (rate decisions for major central banks, CPI/Core
  CPI, NFP & employment change, unemployment rate, PMIs (ISM/flash mfg & svc),
  GDP, retail sales, PPI, central-bank speeches). Vlad reviews/edits. Unmapped
  events simply render no explainer panel.
- **Register:** explainers are written in a **neutral, factual reference voice**
  (like investing.com's "What is it / Why traders care / Usual effect"), NOT in
  the marketing/blog content voice. Concise and informational.

### 4.4 Backend API

New router `backend/routers/economic_calendar.py`, mounted at
`/economic-calendar`:

- `GET /economic-calendar/events?from=<iso>&to=<iso>&currencies=USD,EUR&impact=high,medium`
  — **public, unauthenticated** read. Returns events in the window, ordered by
  `event_time_utc`. `currencies`/`impact` optional CSV filters. A sane default
  window cap (e.g. max ±60 days) to bound query size.
- **Rate limiting:** because it's unauthenticated and publicly exposed, wrap it
  with an IP-based limiter (reuse `backend/rate_limit.py`; the global per-user
  backstop only covers authenticated traffic). Cache-friendly headers
  (`Cache-Control: public, max-age=...`) since the data only changes on the
  ~30-min poll.
- No write endpoints. Ingestion is daemon-only.

### 4.5 Public page (the SEO surface)

`frontend/app/calendar/page.tsx` (server component) + `CalendarClient.tsx`
(client island), following the landing-page split exactly:

- **Server component** fetches the current window server-side and renders the
  full event table **into the HTML** (rows present in the initial response — the
  SEO non-negotiable; an empty `<div>` hydrated by JS ranks for nothing).
- `export const metadata` (or `generateMetadata`) with RU-localized
  title/description, `alternates.canonical = https://dnevnik.trade/calendar`,
  OpenGraph (`locale: ru_RU`), matching the blog's pattern.
- **JSON-LD** structured data: an `ItemList`/`Event` block for the visible
  events, to compete for rich results.
- **Register CTAs** woven in (header band + inline), tasteful: e.g. «Веди
  журнал сделок по этим событиям — бесплатно →» linking to `/register`.
- **Source attribution** footer: "Source: ForexFactory" (matches FTMO; supports
  the attribution-based legal posture).
- **Client island** owns interactivity: day tabs (week view), impact color
  chips (Holiday/Low/Medium/High, High default-on), currency/instrument filter,
  timezone selector, "Today" jump, expand-row-for-explainer, live "actual"
  coloring. **Coloring rule (matches FTMO/investing, no currency-direction
  semantics):** parse `actual` and `forecast` to numbers (strip `%`/`K`/`M`/`B`
  units); green when `actual > forecast`, red when `actual < forecast`, neutral
  when equal or either is non-numeric/empty. We deliberately do NOT infer "good
  for the currency" — that's indicator-specific and error-prone.
- **Timezone for public/unregistered users:** browser-detected IANA TZ
  (`Intl.DateTimeFormat().resolvedOptions().timeZone`) as default + a manual TZ
  dropdown (FTMO shows `Europe/Vienna`; we auto-detect).

### 4.6 Dashboard tab

`frontend/app/dashboard/economic-calendar/page.tsx`:

- New nav item in `toolItems` (`frontend/app/dashboard/layout.tsx`), e.g.
  between `calculator` and `guide`. Needs an icon + `nav.economicCalendar` i18n
  key. **No `requiredPlan`** (free).
- Reuses the same `CalendarClient` component as the public page.
- **Timezone default = the user's account timezone** (their existing per-account
  IANA TZ model) instead of browser TZ; still switchable.
- Remembered filters via localStorage (same approach as the trades-table column
  persistence).

> Naming note: there is already a `/dashboard/calendar` (the **trade** calendar —
> P&L by day). To avoid confusion the new tab is **`economic-calendar`** with the
> label «Календарь новостей» / "Economic Calendar".

### 4.7 i18n

- UI chrome (column headers, filter labels, impact names, CTAs, TZ selector,
  empty/loading states) added to `frontend/lib/i18n.ts` for RU + EN via
  `useT()`, RU-primary.
- Event **titles**: English in both locales (§2).
- Explainers: RU authored; EN optional (fall back to RU or hide if no EN).

## 5. Testing strategy

- **Backend unit tests** (`backend/` pytest):
  - Feed parser: given a sample feed JSON fixture, produces correctly
    normalized `EconomicEvent` rows (UTC conversion from `-04:00` offset, impact
    lowercased, `event_key` stable & deterministic).
  - Upsert idempotency: re-ingesting the same feed twice yields no duplicates;
    an `actual` that appears on the second poll updates the existing row.
  - Explainer lookup: exact-match and family-fallback (`CPI m/m` → CPI family;
    `Core CPI m/m` distinct); unmapped title returns none.
  - API: window/currency/impact filters return the right subset; window cap
    enforced; rate-limit triggers.
  - Daemon is disabled under pytest (no network in tests; feed parsing tested
    against fixtures only).
- **Frontend** (`npm test` / tsc + eslint): CalendarClient renders rows from a
  mocked API, impact filter toggles, TZ switch re-renders times. SSR page test
  optional.

## 6. Open questions / future

- Explainers served via API vs static client map — decide in the plan
  (leaning static client map for cacheability).
- Whether to expand the ingest window beyond ±1 week feeds later (FF also
  publishes month feeds) — defer; lastweek/thisweek/nextweek covers v1.
- Future: trade ↔ news linkage + a discipline stat ("win rate during
  high-impact news"), enabled by the accumulated history. Out of scope now.

## 7. Files touched (anticipated)

**Backend**
- `backend/economic_calendar_refresh.py` (new daemon)
- `backend/economic_event_explainers.py` (new content asset)
- `backend/routers/economic_calendar.py` (new router)
- `backend/models.py` (`EconomicEvent`)
- `backend/schemas.py` (`EconomicEventOut`)
- `backend/main.py` (lifespan start + raw DDL block + router include + flag)
- `backend/config.py` (`ECONOMIC_CALENDAR_ENABLED`)
- `backend/alembic/versions/*` (new revision)
- `backend/tests/test_economic_calendar.py` (new)

**Frontend**
- `frontend/app/calendar/page.tsx` + `CalendarClient.tsx` (public, SSR + island)
- `frontend/app/dashboard/economic-calendar/page.tsx` (dashboard tab)
- `frontend/app/dashboard/layout.tsx` (nav item)
- `frontend/lib/queries.ts` (`useEconomicEvents` hook)
- `frontend/lib/types.ts` (`EconomicEvent` interface)
- `frontend/lib/i18n.ts` (RU/EN keys)
- `frontend/components/...` (shared calendar table/row components as needed)
