# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

### Backend
```bash
# Run (from f:/app root — NOT from backend/ subdirectory)
C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload

# Install dependencies (activate venv first if using one)
pip install -r backend/requirements.txt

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
- **Auth**: JWT tokens stored in `localStorage`, sent via `Authorization: Bearer` header
- **Real-time**: WebSocket at `/ws?token=...` — backend pushes `{type:"update", resource:"all"}` to invalidate TanStack Query cache on the frontend
- **UI Components**: `frontend/components/ui/` — shadcn/ui components built on @base-ui/react (dialog, select, tabs, button, input, etc.)
- **Theming**: Dark/light mode + accent color picker (blue, green, orange, red, rose, violet, yellow, neutral) via CSS custom properties + `accent-*` classes in `globals.css`. State in `store/theme.ts` (Zustand + persist)

### Backend structure (`backend/`)
- `main.py` — FastAPI app, lifespan starts `mt5_sync` and `bybit_sync` background threads, runs DB column migrations on startup via raw `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`
- `models.py` — SQLAlchemy ORM: `User → Account → Trade`, plus `Tag`, `TradeTag`, `Confluence`, `TradeConfluence`, `TradeImage`, `Rule`, `TradeRuleCheck`. Account→Trade has `cascade="all, delete-orphan"` + `ondelete="CASCADE"` on FK
- `schemas.py` — Pydantic schemas. `TradeOut` has a `@field_validator` to flatten `TradeConfluence` join objects into `Confluence` objects
- `encryption.py` — Fernet symmetric encryption for sensitive fields (`mt5_password`, `bybit_api_key`, `bybit_api_secret`). `decrypt()` is tolerant of unencrypted legacy values
- `mt5_sync.py` — Background thread syncing MT5 accounts. Uses **ID-first pagination** pattern. `_group_deals()` returns `(new_trades, close_updates)` to handle both new positions and close-only deals in incremental windows
- `bybit_sync.py` — Background thread syncing Bybit Exchange API accounts (linear/inverse perpetuals only — NOT Bybit MT5/CFD accounts)
- `routers/accounts.py` — Encrypts sensitive fields on write, masks `bybit_api_key` on read (first 4 + last 4 chars)
- `routers/trades.py` — Server-side pagination via `GET /?page=&page_size=&sort_by=&sort_dir=`. Uses ID-first pagination to avoid SQLAlchemy `joinedload` + `LIMIT` bug. `GET /analytics` accepts `account_id`, `symbol` (comma-separated for multi-select), `from_date`, `to_date` — all filters apply to every sub-query (stats, equity curve, by_symbol, confluences, streaks, time_stats). Trades list also supports comma-separated `symbol` param
- `routers/trading.py` — MT5 order placement endpoints
- `ws_manager.py` — Per-user WebSocket connection registry
- `routers/backup.py` — Full data export (ZIP with JSON + images) and import with duplicate detection
- `backup_scheduler.py` — Optional daily backup thread (not enabled by default)

### Frontend structure (`frontend/`)
- `lib/i18n.ts` — 340+ translation keys for RU/EN
- `lib/useT.ts` — `useT()` hook for translations with param interpolation
- `store/lang.ts` — Zustand persisted language store (RU/EN switcher)
- `lib/api.ts` — Axios instance, base URL from `NEXT_PUBLIC_API_URL`, auto-attaches JWT, redirects to `/login` on 401
- `lib/queries.ts` — All TanStack Query hooks (`useTrades`, `useAccounts`, `useAnalytics`). `useTrades` returns `PaginatedTrades {items, total, page, pages}` — not a raw array. `useAnalytics(accountId?, symbol?, fromDate?, toDate?)` returns full analytics object
- `lib/types.ts` — TypeScript interfaces matching backend Pydantic schemas
- `app/dashboard/` — All dashboard pages use TanStack Query hooks (not raw `api.get`) so WebSocket cache invalidations propagate automatically
- `providers/` — TanStack Query provider wrapping the app

### Key patterns

**Pagination**: `GET /trades/` uses `page` + `page_size` (not `limit`/`offset`). All pages requesting large datasets use `page_size=2000` or `page_size=5000`.

**Cache invalidation flow**: MT5/Bybit sync completes → `_notify(user_id)` → WebSocket message → frontend `queryClient.invalidateQueries({queryKey:["trades"]})`. The accounts page also explicitly invalidates after polling `sync-status` to handle cases where WS notification fires before clients reconnect.

**Sensitive fields**: `mt5_password`, `bybit_api_key`, `bybit_api_secret` are Fernet-encrypted in DB. `ENCRYPTION_KEY` must be set in `backend/.env`. `decrypt()` is called in sync threads before use, never in API responses.

**MT5 vs Bybit MT5**: Bybit offers two separate products — Bybit Exchange (crypto, has REST API) and Bybit MT5 (CFD/forex broker using MetaTrader). The Bybit sync only works with Bybit Exchange accounts. Bybit MT5 CFD accounts require MT5 sync.

### Environment files
- `backend/.env` — `DATABASE_URL`, `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `ENCRYPTION_KEY`
- `frontend/.env.local` — `NEXT_PUBLIC_API_URL=http://localhost:8000`

### Security
- **Auth**: httpOnly cookie (not localStorage), sliding session (60min + auto-refresh)
- **Rate limiting**: 5 login attempts per 5 min per IP (in-memory)
- **Validation**: password min 8 chars, username min 3, entry_price/lots > 0
- **CORS**: explicit method list, `allow_credentials=True`
- **Tags scoped to user**: `user_id` column + migration

### CI/CD
- `.github/workflows/ci.yml` — GitHub Actions: backend pytest + frontend tsc + eslint on push/PR to master

### Docker
- `docker-compose.yml` — PostgreSQL 16 + backend + frontend, healthchecks
- `backend/Dockerfile` — Python 3.13 slim
- `frontend/Dockerfile` — multi-stage build with `output: "standalone"`
- `.env.example` — template for DB_PASSWORD, SECRET_KEY, ENCRYPTION_KEY
- Run: `cp .env.example .env && docker compose up --build`
- WSL2 memory limit: `~/.wslconfig` set to 2GB

### CORS
`main.py` allows `http://localhost:3000` and `https://yourdomain.com`. Add the production domain here when deploying.
