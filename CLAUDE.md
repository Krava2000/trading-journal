# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

### Backend
```bash
# Run (from f:/app root — NOT from backend/ subdirectory)
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload

# Install dependencies (activate venv first if using one). requirements.lock is the
# pinned, reproducible set (what prod installs); requirements.txt holds the floors.
pip install -r backend/requirements.lock
# Optional cTrader client — ONLY where CTRADER_ENABLED=true (it hard-pins old
# Twisted/pyOpenSSL/protobuf/requests with known CVEs, so it's kept out of the lock)
pip install -r backend/requirements-ctrader.txt
# Re-lock after editing requirements.txt (Python 3.13):
pip install pip-tools && pip-compile --no-strip-extras --annotation-style=line --upgrade --output-file backend/requirements.lock backend/requirements.txt

# Run backend tests
cd backend && pytest
```

### Frontend
```bash
cd frontend

npm run dev       # development server
npm run build     # production build (required before npm start)
npm start         # production server
npm run lint      # lint
npm test          # jest unit tests
npm run test:watch
```

### Python interpreter
Always use `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe` — the system Python 3.14 at `C:\Python314` does not have uvicorn/project deps installed.

### Stop processes (Windows)
```powershell
taskkill //F //IM python.exe //T
taskkill //F //IM node.exe //T
```

## Architecture

### Stack
- **Backend**: FastAPI + SQLAlchemy + PostgreSQL (`localhost:5432/trading_journal`)
- **Frontend**: Next.js 16 (App Router) + TanStack Query + Tailwind CSS + shadcn/ui (@base-ui/react primitives)
- **Auth**: JWT tokens in httpOnly cookie, sliding session (60min + auto-refresh)
- **Real-time**: WebSocket at `/ws?token=...` — backend pushes `{type:"update", resource:"all"}` to invalidate TanStack Query cache on the frontend
- **Billing**: Stripe Checkout + webhooks for subscription management
- **UI Components**: `frontend/components/ui/` — shadcn/ui components built on @base-ui/react (dialog, select, tabs, button, input, etc.)
- **Theming**: Dark/light mode + accent color picker (blue, green, orange, red, rose, violet, yellow, neutral) via CSS custom properties + `accent-*` classes in `globals.css`. State in `store/theme.ts` (Zustand + persist)
- **i18n**: Full RU/EN with 340+ translation keys, `useT()` hook

### Backend structure (`backend/`)

#### Core
- `main.py` — FastAPI app. Broker syncs (MT5/Bybit/Binance) are **on-demand** (user-triggered), not background threads. Lifespan starts the background daemons: `db_backup`, `ctrader_sync` (optional poll loop, feature-flagged via `CTRADER_ENABLED`), `subscription_expiry`, `demo_reseed`, `partner_promotion`, `historical_refresh`, `economic_calendar_refresh`. No startup DDL — the schema is managed by Alembic (see the Database migrations section; prod runs `alembic upgrade head` in `backend.bat` before uvicorn). At import it blocks on `_wait_for_db` (retries with backoff so a transient boot-time DB outage doesn't crash the process); `create_all` runs only behind an opt-in `DB_AUTO_CREATE=1` flag for local/one-off environments
- `models.py` — SQLAlchemy ORM (see Models section below)
- `schemas.py` — Pydantic schemas with validators. `TradeOut` has `@field_validator` to flatten `TradeConfluence` join objects
- `config.py` — Settings from `.env`: DATABASE_URL, SECRET_KEY, ENCRYPTION_KEY, STRIPE_* prices, SMTP_*, CORS_ORIGINS, GOOGLE_CLIENT_ID, TRUSTED_PROXIES, CLIENT_IP_HEADERS, REQUIRE_EMAIL_VERIFICATION, UNVERIFIED_ACCOUNT_TTL_DAYS
- `database.py` — SQLAlchemy engine + session factory
- `auth.py` — JWT creation/validation (PyJWT, HS256 only), password hashing (bcrypt), rate limiter, demo user detection
- `encryption.py` — Fernet symmetric encryption for sensitive fields (`mt5_password`, `bybit_api_key`, `bybit_api_secret`, `binance_api_key`, `binance_api_secret`). `decrypt()` tolerates unencrypted legacy values
- `db_utils.py` — `upsert()`, `insert_ignore()`, `count_existing()` — DB-agnostic helpers (PostgreSQL + SQLite)
- `currencies.py` — The pickable currencies (`SUPPORTED` = USD/EUR/GBP/CNY) and their symbols, mirrored by `frontend/lib/currencies.ts` (keep identical). `effective_currency()`: a trade's P&L currency is `trade.currency` when set, else its account's (NULL means "same as the account")
- `fx_rates.py` — FX rates per 1 USD from open.er-api.com: 24h cache, one retry per 5 min, `FALLBACK_RATES` until the first fetch, warmed at startup. Serves `/api/exchange-rates` (every provider code) and the server-side conversion; `factor(src, dst, rates)` treats stablecoins/unknown codes as USD
- `ws_manager.py` — Per-user WebSocket connection registry + broadcast
- `email_service.py` — Email verification sender (Gmail SMTP)
- `ai_client.py` — The one Claude call behind AI analysis + AI mentor: `AI_MODEL` (`claude-haiku-5-5`), `ask_claude(system, user_msg, effort=)`. Haiku 5.5 rejects non-default `temperature`/`top_p`/`top_k` (400) and thinks adaptively by default, so text is picked by block type, `effort` is the depth knob (per-endpoint constants in the routers), and `stop_reason: "refusal"` / no-text replies raise `AIResponseError`
- `demo_seed.py` — Seeds demo user with realistic trades, confluences, rules, daily notes
- `db_backup.py` — Daily DB backup daemon: at local midnight dumps the DB (`pg_dump -Fc` for Postgres, file copy for SQLite) to a temp dir, uploads to Google Drive, then deletes the local copy. Drive must be configured (`GDRIVE_BACKUP_ENABLED` + folder + creds) or the daemon stays idle with a warning. Catch-up dump runs on startup when the latest Drive backup is >24h old. `pg_dump` must be on PATH or override via `PG_DUMP_PATH`
- `gdrive_backup.py` — Drive upload + retention. Uses OAuth refresh-token (preferred — uploads counted against the human's Drive quota) or a service-account JSON (Workspace Shared Drives only). Files older than `GDRIVE_KEEP_DAYS` (default 7) are pruned on Drive at the end of each backup cycle, but the newest 3 of each kind (.dump/.db/.zip) are always kept so failing dumps can't prune Drive to nothing. Drive failures are logged and never propagated

#### Sync engines
- `mt5_sync.py` — On-demand sync (user-triggered): MT5 terminal polling, deal history, auto SL/TP matching from orders, incremental sync with ID-first pagination; serialized on a shared terminal lock
- `bybit_sync.py` — On-demand sync: Bybit Exchange REST API (USDM futures), closed PnL history, commission tracking
- `binance_sync.py` — On-demand sync: Binance Futures API, income-based trade reconstruction, SL/TP order matching, dedup by `binance_trade_id`
- `ctrader_sync.py` / `ctrader_client.py` / `ctrader_oauth.py` — cTrader Open API integration. OAuth 2.0 + protobuf over TCP/TLS (server-to-server, no terminal). Sync thread polls every `CTRADER_SYNC_INTERVAL_MINUTES`, pulls deals, groups closing deals (each fill = one `Trade` by `ctrader_deal_id`), upserts per-user. Tokens are Fernet-encrypted; refresh tokens rotate on each use. Spotware answers a failed request with `ProtoOAErrorRes` under the request's own clientMsgId — `CTraderClient._send` raises it as `CTraderApiError(code, description)` and every reply goes through `_parse_response` (payloadType check), never a bare `ParseFromString`; codes in `REAUTH_ERROR_CODES` (dead token / account gone) make the sync flag `ctrader_needs_reauth`, anything else is a logged, retried-next-cycle `CTraderError`. Feature-flagged via `CTRADER_ENABLED` — default off until a Spotware app is registered and `CTRADER_CLIENT_ID/SECRET` are in `.env`

#### Copier
- `copier/` — Admin-only trade copier, generalised from a flat master→slaves
  mirror into a **tree of accounts** ("chains"): a node can be both a slave
  (of its parent) and a master (of its own children), so a trade cascades down
  the tree. Standalone daemon `python -m backend.copier` (NOT in the FastAPI
  lifespan): a supervisor spawns **one `run_node` process per `CopierNode`**,
  each bound to that node's own portable terminal (the MetaTrader5 package
  binds one terminal per process). A node runs the watcher-half (poll its own
  terminal → diff → fan out to children) if it has children, and/or the
  executor-half (drain its parent's queue → apply to its own terminal) if it
  has a parent — root = watcher-half only (investor password, read-only),
  leaf = executor-half only (trade password), intermediate = both halves in
  one loop against one terminal. Transport is one in-memory `mp.Queue` **per
  tree edge**, wired by the supervisor; a node process is retired and
  respawned when its parent, connection, or child set drifts from what it was
  spawned with. Backend ↔ daemon communicate ONLY via DB tables (`copier_*`):
  `CopierNode` (self-referential `parent_id`, NULL = root) replaces the old
  `CopierMaster`+`CopierSlave`; `CopierControl` is a singleton global arm
  switch (`armed=false` freezes every node — no apply, no emit) layered on top
  of each node's own `enabled` flag — copying needs BOTH armed and enabled.
  Per-edge price normalization: `copier_symbol_map.normalize_price` translates
  pending price/stoplimit/SL/TP by the live quote offset (node mid − parent
  mid, capped at 2%) and market-copy SL/TP as distances from `price_open`
  anchors; the fill-sync forced market entry was removed — a lagging node
  pending keeps resting and is resolved by resting-pending fallbacks (see
  docs/superpowers/specs/2026-07-13-copier-price-normalizer-design.md).
  Per-edge manual entry offset: `copier_symbol_map.entry_offset` shifts child
  pending entries with mirror semantics (X>0 = easier fill: buys +X, sells −X;
  stop-limit shifts both prices; SL/TP and market copies untouched; guarded at
  2% of master price; spec:
  docs/superpowers/specs/2026-08-13-copier-entry-offset-design.md).
  Per-node reconcile (`reconcile_children`) is re-scoped to a node's **direct
  children only**, never a global query (an unscoped query would orphan and
  close live positions in unrelated subtrees). Status heartbeats are
  node-keyed (`node_<id>`, plus `supervisor`) and carry the node's live
  positions/pendings for the admin "Positions" view (null = terminal
  unreadable, never an empty list). Missed = full divergence: `scan_missed`
  runs at startup reconcile AND every 30s in the watcher (60s monotonic
  first-seen age gate) — a live master position with no live child row (open
  position or resting pending) flags/reflags `missed`; stale missed rows
  auto-close. Admin `copy_missed` command (parent-executed, needs
  armed+enabled) re-emits synthetic `position_opened` events with fresh
  terminal data onto the target child queue; `_handle_open` fills a missed
  row in place instead of skipping it (spec:
  docs/superpowers/specs/2026-07-13-copier-missed-panel-live-positions-design.md).
  Manual order management (admin Positions panel, per non-root node): modify/
  delete pendings, modify SL/TP and (partially) close positions via an
  `order_action` command that the node's OWN process executes
  (`copier/manual.py`, 1 s command tick). Every command that trades
  (`order_action`, `close_orphans`, `copy_missed`) expires unexecuted after
  `TRADE_COMMAND_TTL_S` = 15 s. Root = view-only (router 400 + daemon
  guard), netting refused. The UI sends only the fields the admin changed
  (absent = keep the live value). A copy closed/deleted by hand becomes
  `dismissed` (exempt from Missed, never re-copied); a manual edit is
  overwritten by the master's next change; a change on an intermediate node
  cascades via its watcher. Every action is audited in copier_log as
  `manual_<action>` with `by` = admin id (spec:
  docs/superpowers/specs/2026-09-25-copier-manual-order-management-design.md).
  Feature-flagged
  `COPIER_ENABLED` (default off). Router `routers/copier.py` is admin-only and
  never imports MetaTrader5. Copier terminals are portable installs under
  C:\mt5_copier\ — fully isolated from the user-sync terminal; copier code
  never calls `taskkill /IM terminal64.exe` (kills by exe path only).
  Spec: docs/superpowers/specs/2026-07-12-copier-cascade-multimaster-design.md
  (supersedes the flat-topology
  docs/superpowers/specs/2026-07-09-trade-copier-design.md). Prod
  migration/runbook: plans/copier_prod_launch.md.

#### Routers (`backend/routers/`)
- `accounts.py` — Account CRUD, encrypt/decrypt API keys, mask on read (first 4 + last 4), sync triggers (`connect-mt5`, `connect-binance`, `connect-bybit`, `sync-all`) dispatched through `sync_guard` (concurrent triggers for the same account are coalesced), plan-based account limits
- `trades.py` — Server-side paginated trades, analytics endpoint (stats, equity curve, by_symbol, confluences, streaks, time_stats, discipline), symbol list, CSV/XLSX/ZIP import (MT5 + Binance + Bybit formats), trade images, filtering by account/symbol/date/status
- `trading.py` — MT5 live order placement (market/limit/stop), position monitoring, pending orders
- `auth.py` — Register, login, logout, email verification, password reset, rate limiting (5 attempts/5min)
- `subscription.py` — User subscription query, auto-creates free plan if missing
- `stripe_billing.py` — Stripe Checkout sessions, webhook handler, invoice sync, portal links
- `journal.py` — Daily notes with mood (1-5), image upload, month filtering, latest date query
- `confluences.py` — Trade confluence/setup CRUD (Order Block, FVG, BOS, etc.) + per-setup checklist items: partial PATCH (rename keeps position), `PUT /{id}/checks/order` bulk reorder (rewrites `order_index` 0..n-1), add without `order_index` appends
- `rules.py` — Trading rules CRUD with drag-reorder, per-trade rule checks
- `tags.py` — User-scoped tag CRUD
- `mentor.py` — Mentor link generation (token + password), mentor-student connections, view student data
- `admin.py` — Admin dashboard stats, user list/detail, subscription management, ticket management
- `tickets.py` — Support tickets with statuses, threaded messages, unread tracking
- `partner.py` — Referral/partner program: referral links, commission accrual (14-day hold), payout requests
- `crypto_billing.py` — Crypto subscription payments (USDT TRC-20), payment-confirmation workflow
- `ai_analysis.py` — AI-generated trade/diary analysis (cached, type `stats` | `diary`)
- `ai_mentor.py` — AI mentor Q&A over the user's own trades/rules/notes
- `emotions.py` — User-defined custom emotion labels (CRUD)
- `ctrader_oauth.py` — cTrader OAuth connect/callback + account reconnection
- `simulator.py` — Backtest/replay engine (candle store + chart replay) for strategy testing
- `ws.py` — WebSocket endpoint, auth via cookie or query param (the old unauthenticated `/internal/notify` route was removed)
- `health.py` — Root-mounted `/health` liveness/readiness check (degraded mode reports `db: down` on DB outage)

### Models (`backend/models.py`)
- **User** — email, username, hashed_password, is_verified, is_admin, stripe_customer_id, base_currency (USD/EUR/GBP/CNY — see currencies.py)
- **Account** — MT5/Bybit/Binance credentials (encrypted), cTrader OAuth tokens (access + refresh, encrypted) with `ctrader_account_id` + `ctrader_needs_reauth` flag, prop firm tracking (max_drawdown, profit_target)
- **Trade** — symbol, direction, status (open/closed/cancelled), prices, SL/TP, lots, P&L, commission, swap, MFE, timeframe, entry_quality, exit_reason, market_context, session, classification, source. Denormalized `user_id` for per-user dedup scope. Dedup IDs: `mt5_ticket`, `bybit_order_id`, `binance_trade_id`, `quik_trade_num`, `ctrader_deal_id`, `external_id` (user-mapped for unsupported brokers) — each unique per `(user_id, id)` so two users can hold the same broker ticket, and one user re-importing to two of their own accounts still dedups
- **Tag** / **TradeTag** — User-scoped tags for trades
- **Confluence** / **TradeConfluence** — Named trade setups with colors
- **TradeImage** — Screenshots attached to trades
- **Rule** / **TradeRuleCheck** — Trading rules with order_index, per-trade rule following
- **DailyNote** — Date-keyed journal entries with mood (1-5) and HTML content
- **Subscription** — plan (free/pro), status, period dates, manual_override
- **MentorLink** / **MentorConnection** — Mentor-student token-secured access
- **SupportTicket** / **TicketMessage** — Support tickets with conversation history
- **FeatureRequest** — Feature request tracking (new/reviewed/planned/done)
- **UserActiveDay** — One row per user per UTC day; powers admin active-user stats
- **ConfluenceCheckItem** / **TradeSetupCheck** — Confluence checklist sub-items + per-trade follow-through
- **CustomEmotion** — User-defined emotion labels for trades/journal
- **JournalTemplate** — Reusable journal-entry templates, saved per user
- **CryptoPayment** — Crypto subscription payments (USDT TRC-20) with status workflow
- **PartnerCommission** / **PartnerPayout** — Referral commissions (14-day hold) and payout requests
- **AIAnalysis** / **AIMentorMessage** — Cached AI trade/diary analysis + AI-mentor Q&A history
- **ImportTemplate** — Saved column-mapping templates for CSV/XLSX import (auto-suggested on re-upload)

### Frontend structure (`frontend/`)

#### State management (`store/`)
- `auth.ts` — User login/logout, fetch current user (Zustand + persist)
- `lang.ts` — Language selection RU/EN (persisted)
- `theme.ts` — Dark/light mode + accent color (persisted)
- `mentor.ts` — Mentor viewing mode: `student_id` for viewing another user's data

#### Libraries (`lib/`)
- `api.ts` — Axios instance, base URL from `NEXT_PUBLIC_API_URL`, auto-attaches JWT, redirects to `/login` on 401
- `queries.ts` — All TanStack Query hooks (`useTrades`, `useAccounts`, `useAnalytics`, `useJournal`, `useRules`, `useMySubscription`, etc.). `useTrades` returns `PaginatedTrades {items, total, page, pages}`
- `types.ts` — TypeScript interfaces matching backend Pydantic schemas
- `i18n.ts` — 340+ translation keys for RU/EN
- `useT.ts` — `useT()` hook for translations with param interpolation
- `currencies.ts` — Currency registry (codes, symbols, `currencyLabel` → "CNY (¥)"), mirrors `backend/currencies.py`; every currency picker renders from it
- `useCurrency.ts` — `useCurrency()` hook: `format(amount, sourceCurrency)` → "+$123.45", `formatNoSign()`, `convert()`, `symbol`, `currency`. The source currency is REQUIRED (see Currency conversion below). Fetches exchange rates from `/exchange-rates` (cached 1h). Used across all dashboard pages
- `queryClient.ts` — Configured TanStack Query client

#### Dashboard pages (`app/dashboard/`)
- `page.tsx` — Overview: key stats cards, daily P&L chart, equity curve, drawdown, time/duration performance, recent trades, account cards
- `trades/` — Full trades table with customizable columns (persisted in localStorage), filtering, sorting, pagination, CSV/XLSX/ZIP import modal (auto-detects MT5/Binance/Bybit format), export
- `analytics/` — Multi-tab: overview stats, P&L by instrument, equity curve, Monte Carlo sim, P&L heatmap, confluences breakdown, streaks, day-of-week stats, discipline (class/rules/emotion/entry quality/session)
- `calendar/` — Trade calendar with resizable charts (daily P&L, equity, drawdown, time performance), weekly stats sidebar, day/week detail dialogs
- `journal/` — Daily journal with TipTap WYSIWYG editor (headings, formatting, lists, images via drag/paste), mood tracker, split-pane compare (Ctrl+click), autosave
- `accounts/` — Account management with platform picker (MT5/Binance/Bybit/Manual), sync status, credential management
- `calculator/` — Position size calculator with risk modes (% of balance / fixed USD), multi-instrument support
- `trading/` — MT5 live trading: account/symbol selector, order types, volume/risk calculator, SL/TP modes (pips/price/USD), real-time quotes
- `rules/` — Trading rules management with drag-to-reorder
- `confluences/` — Confluence management with color picker
- `settings/` — User settings: base currency, theme, accent color, language
- `billing/` — Stripe subscription management, plan selection
- `mentor/` — Mentor link generation, student list
- `support/` — Support tickets (max 3 open per category)
- `guide/` — In-app educational guide
- `cancelled/` — Cancelled trades view
- `partner/` — Partner program: referral link, commission/earnings, payout requests
- `backtest/` — Backtest accounts + chart-replay simulator
- `ai-free/` — Free-tier AI analysis preview
- `feature-request/` — Submit / track feature requests

#### Other pages
- `app/page.tsx` — Landing page with features, pricing, FAQ
- `app/admin/` — Admin panel: stats dashboard, user management, ticket management, feature requests
- `app/demo/` — Demo account view (read-only)
- Auth pages: `login/`, `register/`, `forgot-password/`, `reset-password/`, `verify-email/`
- `app/mentor/connect/[token]/` — Student join mentor link
- `privacy/`, `terms/` — Legal pages

#### Key components (`components/`)
- `TradeModal.tsx` — Trade create/edit modal with full field support
- `TradeCalendar.tsx` — Calendar view of trades with day/week statistics
- `ChartModal.tsx` — Expandable chart overlay
- `PlanGate.tsx` — Plan feature gate (free vs pro)
- `ResizableImage.tsx` — TipTap resizable image extension for journal
- `ui/` — shadcn/ui components: button, card, dialog, input, label, select, switch, table, tabs, badge, separator, tooltip, date-picker, calendar

### Key patterns

**Pagination**: `GET /trades/` uses `page` + `page_size` (not `limit`/`offset`). Date-scope large requests with `from_date`/`to_date` (filter by `open_time`) — unscoped `page_size=2000`/`5000` fetches are the old pattern and should be avoided for new code.

**Analytics-first on dashboards**: for aggregates (daily P&L, equity curve, drawdown, Monte Carlo PnLs, day×hour heatmap, duration scatter) call `useAnalytics()` and read the pre-computed fields (`daily_pnl`, `equity_curve`, `closed_pnls`, `pnl_heatmap`, `duration_perf`, etc). Do NOT pull full closed-trade lists just to re-aggregate on the client. Per-trade series (`equity_curve`, `dd_series`, `time_perf`, `duration_perf`) are server-downsampled to ≤1000 points; `closed_pnls` to ≤500. Scalar aggregates (`max_dd`, `streaks`, `avg_r`) are computed from the full data BEFORE downsample — use those for exact values rather than re-deriving from the sampled series.

**Calendar/month scoping**: calendar page and dashboard calendar widget scope their `useTrades` call to the visible month padded ±10 days (covers partial weeks on neighbouring months + overnight trades). Charts on those pages derive from `/analytics`, not from the scoped trade list. Month changes refetch only the scoped list.

**`TradeCalendar` controlled/uncontrolled**: component has optional `currentMonth`/`onMonthChange` props. When supplied, the parent controls the month and can scope its data fetch to match (calendar page, dashboard overview). When omitted, the component manages month internally and auto-jumps to the latest trade (legacy behavior). Isolating month state in a subcomponent prevents top charts from re-rendering when the user navigates months.

**Cache invalidation flow**: MT5/Bybit/Binance sync completes → `_notify(user_id)` → WebSocket message → frontend `queryClient.invalidateQueries({queryKey:["trades"]})`.

**Sensitive fields**: `mt5_password`, `bybit_api_key`, `bybit_api_secret`, `binance_api_key`, `binance_api_secret` are Fernet-encrypted in DB. `ENCRYPTION_KEY` must be set in `backend/.env`. `decrypt()` is called in sync threads before use, never in API responses.

**MT5 vs Bybit MT5**: Bybit offers two separate products — Bybit Exchange (crypto, has REST API) and Bybit MT5 (CFD/forex broker using MetaTrader). The Bybit sync only works with Bybit Exchange accounts. Bybit MT5 CFD accounts require MT5 sync.

**Trade import (CSV/XLSX/ZIP)**: Auto-detects format by headers. Binance: fills grouped by Order ID, entry price calculated from P&L, UTC offset from filename or user selector. Bybit: Transaction Log with Type=TRADE/Action=CLOSE fills grouped by OrderId. Both use dual dedup: exchange-specific ID (re-import) + fuzzy match by symbol+time±120s+pnl±5% (API-synced trades). All imported trades marked `source="import"`.

**Currency conversion**: money is converted per trade into the display currency ON THE SERVER. `/trades/analytics` and the `/trades/` P&L filters/sort take `?currency=` (default: the requester's `base_currency`; 422 if unsupported) and use `analytics_helpers.build_fx_scope()` — a trade converts from `trade.currency`, else its account's currency (NULL = "same as the account"); stablecoins/unknown codes as USD; current rate, not trade-date. `AnalyticsSummary.currency` names the currency of every money field; `TradeOut.currency` is the trade's effective currency. AI stats convert the same way into the user's `base_currency`. Frontend: `useCurrency().convert/format/formatNoSign` and `<PnLBadge sourceCurrency>` take a REQUIRED source — `t.currency` for a trade, `analytics.currency` for an /analytics field, the hook's `currency` for a value already converted client-side, `"USD"` only for real dollars. `useAnalytics`/`useTrades` send the display currency and key their cache on it.

**Trade timestamps & timezone**: `Trade.open_time` / `close_time` are stored as UTC in the DB. Every account has an IANA `timezone` field (default `"UTC"`). Display, datetime-local input, and aggregations (`/analytics` by_hour / by_day / daily_pnl) all run through that account TZ — same model as TradeZella/Tradervue. On the frontend, **never** call `new Date(trade.open_time)` for display or bucketing; use `toAccountTime` / `fmtTradeTime` / `tradeLocalParts` from `lib/tradeTime`. The TradeModal `<input type="datetime-local">` reads/writes wall-clock in the selected account's TZ via `utcIsoToWallClock` / `wallClockToUtcIso` (replaces the old `+"Z"` hack). `.getTime()` for sorts and absolute UTC range comparisons (`from_date`/`to_date` filters) remain fine — those don't care about TZ. Backend analytics buckets each trade in its own account's TZ via `zoneinfo` (see `analytics_endpoint` in `routers/trades.py`); SQLite returns DateTime(timezone=True) values as naive UTC, so the loop re-attaches `timezone.utc` before `astimezone()`. ReplayModal still has the legacy localStorage `brokerTzMin` offset as a fallback for historical MT5 data — to be retired in a follow-up.

**Mentor mode**: Mentors generate token+password links. Students connect via `/mentor/connect/[token]`. Mentor views student data through `get_effective_user()` which resolves `student_id` param. Frontend `store/mentor.ts` tracks viewing state.

**Plans**: `free` (1 account, limited features) and `pro` (unlimited). Subscription managed via Stripe or manual override. `PlanGate` component gates premium features on frontend.

### Database migrations (Alembic)
Schema history lives in Alembic (`backend/alembic/`); inspect it with
`alembic -c backend/alembic.ini history` — do not trust prose summaries of the
revision chain, they go stale.

**TRANSITION COMPLETE:** Phase C of `plans/alembic_migrations.md` has shipped
(commit `5cb19f4`) — the legacy raw-DDL block in `backend/main.py` is gone
(main.py carries no `ALTER TABLE`/`ADD COLUMN` block at all anymore). Prod
applies `alembic upgrade head` in `backend.bat` before uvicorn starts,
guarded by errorlevel so a failed migration never starts the app on a wrong
schema. A schema change now goes to ONE place only: `models.py` + an
autogenerated Alembic revision. There is no second place to mirror it.

- Add/alter a column: edit `backend/models.py`, then
  `alembic -c backend/alembic.ini revision --autogenerate -m "verb_object"`.
- ALWAYS review the generated file. Composite/partial indexes and
  `CREATE INDEX CONCURRENTLY` are not fully autogenerated — write by hand.
  `EncryptedString` columns render as `sa.String()` (a `render_item` hook in
  `env.py`) — revision files must never import application code.
- Apply: `alembic -c backend/alembic.ini upgrade head`. Roll back one:
  `... downgrade -1`. Current rev: `... current`. Drift check: `... check`.
- Which DB gets which command:
  - Fresh/empty DB → `upgrade head`.
  - Existing dev DB built pre-cutover (`create_all`/legacy DDL, already
    head-shaped, no `alembic_version` table) → `alembic stamp head` once,
    then normal `upgrade head` afterwards. `create_all` itself is now
    opt-in via `DB_AUTO_CREATE=1` — tests are unaffected, `conftest.py`
    builds its own schema on its own engine.
  - Prod's own one-time cutover (Phase B, stamp-then-upgrade from the
    pre-Alembic baseline) already happened; the historical runbook is
    archived in `plans/alembic_migrations.md` Task 8 for reference if a
    similar cutover is ever needed elsewhere (e.g. a new environment
    seeded from an old dump).
- `alembic.ini` must stay ASCII-only — configparser reads it in the OS locale
  encoding (cp1252 on Windows); non-ASCII comments break every command. Linux
  CI won't catch a violation; it detonates only on Windows (dev + prod).
- KNOWN DEBT: no MetaData naming_convention yet (deferred — prod has Postgres
  default constraint names; adopt in a maintenance window). The 8 per-user dedup
  uniques are unique INDEXES (not constraints) to match prod.

### Environment files
- `backend/.env` — `DATABASE_URL`, `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `ENCRYPTION_KEY`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_PRO_PLUS_6`, `STRIPE_PRICE_PRO_PLUS_12`, `SMTP_*`, `GOOGLE_CLIENT_ID`, `BACKUP_ENABLED`, `PG_DUMP_PATH`, `GDRIVE_BACKUP_ENABLED`, `GDRIVE_FOLDER_ID`, `GDRIVE_KEEP_DAYS`, `GDRIVE_OAUTH_CLIENT_ID`, `GDRIVE_OAUTH_CLIENT_SECRET`, `GDRIVE_OAUTH_REFRESH_TOKEN` (or legacy `GDRIVE_SERVICE_ACCOUNT_JSON`), `CTRADER_ENABLED`, `CTRADER_CLIENT_ID`, `CTRADER_CLIENT_SECRET`, `CTRADER_REDIRECT_URI`, `CTRADER_HOST_TYPE`
- `frontend/.env.local` — `NEXT_PUBLIC_API_URL=http://localhost:8000`, `NEXT_PUBLIC_GA_ID` (GA4 measurement id, optional — Google Analytics disabled if unset)

### Security
- **Auth**: httpOnly cookie (not localStorage), sliding session (60min + auto-refresh). `User.is_active=False` is enforced in `get_current_user`, `get_user_from_token` (WS), `login`, Google sign-in and the sliding refresh; admin deactivation also stamps `password_changed_at` so live tokens die immediately
- **Password reset**: reset links are one-shot — a token whose `iat` predates `password_changed_at` is rejected (`token_invalidated_by_password_change`)
- **Google sign-in into a never-verified password account** rotates that password and marks the account verified (pre-hijacking defense, `_upsert_google_user`)
- **Email verification is mandatory** (`REQUIRE_EMAIL_VERIFICATION`, default true): `login`, `get_current_user`, WS auth and the sliding refresh reject a password account whose address was never confirmed (403/401 `email_not_verified`; the login/register pages offer a resend). Admins and the demo identity are exempt. `POST /auth/resend-verification` is public (by `email`/`username`, per-IP limited, never reveals whether the account exists). `unverified_cleanup` daemon purges never-verified accounts that hold no data and no billing trail (Stripe customer, non-free subscription, crypto payment, partner commissions) after `UNVERIFIED_ACCOUNT_TTL_DAYS` (30). Set the flag to false only on a dev box without SMTP
- **Session token lives ONLY in the httpOnly cookie** — `/auth/login`, `/auth/google`, `/auth/demo` return `{ok: true}`, never the JWT. Tests read it from `resp.cookies["access_token"]`
- **Rate limiting**: 5 login attempts per 5 min per IP (in-memory); per-endpoint limiters in `rate_limit.py`. The shared demo identity is NOT exempt — it is keyed per client IP (`rate_limit_key`, `GlobalRateLimitMiddleware`); `/auth/demo` itself is per-IP limited
- **Client IP** (`rate_limit.client_ip`): forwarding headers are honoured only when the TCP peer is in `TRUSTED_PROXIES` (default loopback = nginx); preference `CLIENT_IP_HEADERS` (`CF-Connecting-IP` first — the site is behind Cloudflare — then `X-Forwarded-For` read right-to-left skipping trusted hops, then `X-Real-IP`). Anything else is keyed on the socket peer. nginx must set `X-Real-IP`/`X-Forwarded-For` from `$remote_addr` and the origin must accept traffic only from Cloudflare — see `docs/security-audit-2026-09-03.md` § nginx
- **CSRF**: JSON endpoints rely on content-type + SameSite=Lax; the two bodiless POSTs (`/auth/demo`, `/auth/logout`) additionally reject a foreign `Origin` (`_reject_cross_site`)
- **Validation**: password min 8 chars, username min 3, entry_price/lots > 0; journal `date` path is `YYYY-MM-DD`; import `currency`/`tz_offset` bounded; `OrderRequest` bounds volume/deviation/comment
- **CORS**: explicit method list, `allow_credentials=True`
- **Tags scoped to user**: `user_id` column + migration; legacy global tags (`user_id IS NULL`) are readable but only own tags are deletable
- **Demo user**: read-only mode enforced via `check_not_demo(user)` — including `/auth/me`, feature requests, tags, billing checkout/portal; admin cannot grant `is_admin`/`is_partner` to it
- **cTrader OAuth callback** identifies the user ONLY by the single-use `state` (URL param or the `ctrader_oauth_state` cookie set by `/authorize`) — never by the session cookie
- **CSP** (`frontend/proxy.ts`): strict nonce+hash policy on `/dashboard` and `/admin` (those layouts are `force-dynamic` so Next nonces its scripts; our inline snippets live in `lib/inline-scripts.ts` and are allowed by SHA-256 hash — never inline a new `<script>` elsewhere), relaxed `'unsafe-inline'` policy on the prerendered public pages
- **MT5 live trading** (`routers/trading.py`): every login→order_send runs under `mt5_sync._terminal_lock` and re-verifies the account (`_terminal_session`) — the terminal is process-global and `login()` switches it for everyone
- **Sync status** (`/accounts/sync-status`): engines stamp `user_id` on their global status dict; the router hides `current_account`/errors that belong to another user
- **Headers**: API adds `X-Content-Type-Options: nosniff` (`SecurityHeadersMiddleware`); Next adds HSTS + Permissions-Policy (`next.config.ts`)
- **Audit**: see `docs/security-audit-2026-09-03.md` for the findings, what was fixed and what remains

### CI/CD
- `.github/workflows/ci.yml` — GitHub Actions: backend pytest + frontend tsc + eslint (blocking) + Alembic drift check + an advisory `dependency-audit` job (`pip-audit`, `npm audit --omit=dev`; `continue-on-error`, so a fresh unfixable CVE never blocks merges but stays visible) on push/PR to master

### CORS
`main.py` allows `http://localhost:3000` and `https://dnevnik.trade`. Add the production domain here when deploying.
