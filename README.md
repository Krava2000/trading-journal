# Trading Journal (DnevnikTrade)

A web-based trading journal & analytics platform: auto-import your trades from MetaTrader 5, Bybit, Binance and cTrader (or any CSV/XLSX), then turn them into professional analytics, an emotion-aware journal, a rules/confluence system, a risk calculator, and AI-powered analysis. Full RU/EN.

## Features

- **Trade management** — CRUD, CSV/XLSX/ZIP import (auto-detects MT5/Binance/Bybit), export, screenshots, A+/A/B/C grading
- **Broker sync (on-demand)** — MetaTrader 5, Bybit (USDM futures), Binance (futures), cTrader (OAuth); concurrent triggers for the same account are coalesced
- **Analytics** — equity curve, win rate, profit factor, P&L by instrument, P&L heatmap (day × hour), Monte Carlo, streaks, time-of-day, discipline (rules / emotions / session)
- **Calendar** — monthly P&L calendar with resizable charts and weekly stats
- **Journal** — rich-text daily notes (TipTap) with images, mood tracking, split-view compare, autosave
- **Rules & confluences** — define trading rules + setups, track follow-through per trade
- **Risk calculator** — position sizing by % of balance or fixed USD, multi-instrument
- **Simulator / backtest** — chart-replay engine over a historical candle store
- **AI** — AI trade/diary analysis and an AI mentor that reads your own data
- **Mentor mode** — share read-only access to a student's data via token links
- **Billing** — Stripe Checkout + webhooks, plus a crypto option (USDT TRC-20); Free (1 account) vs Pro
- **Multi-currency** — display in USD / EUR / GBP with live FX rates
- **Per-account timezone** — display & aggregation in each account's IANA timezone
- **Localization** — RU/EN switcher; dark/light mode + accent colors

## Tech stack

| Layer | Tech |
|-------|------|
| Backend | FastAPI + SQLAlchemy + PostgreSQL (SQLite for local/tests) |
| Frontend | Next.js 16 (App Router) + TanStack Query + Tailwind CSS + shadcn/ui (@base-ui/react) |
| Auth | JWT in an httpOnly cookie, sliding session (60 min + auto-refresh) |
| Real-time | WebSocket push → TanStack Query cache invalidation |
| Editor | TipTap (ProseMirror) with a custom resizable-image extension |
| Billing | Stripe (Checkout + webhooks) + crypto (USDT TRC-20) |

## Quick start

### Prerequisites
- Python 3.13+, Node.js 18+
- PostgreSQL (or SQLite for local dev)

### Backend (run from the repo root, not `backend/`)
```bash
# Reproducible install (what prod runs): the lock pins every transitive package
pip install -r backend/requirements.lock
# Only if CTRADER_ENABLED=true on this box — see backend/requirements-ctrader.txt
# pip install -r backend/requirements-ctrader.txt

# backend/.env
cat > backend/.env << 'EOF'
DATABASE_URL=postgresql://user:pass@localhost:5432/trading_journal
SECRET_KEY=your-secret-key
ENCRYPTION_KEY=your-fernet-key   # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
EOF

python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

### Frontend
```bash
cd frontend
npm install
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm run dev
```
Open http://localhost:3000

### Mac (SQLite) — one command
```bash
chmod +x start-mac.sh && ./start-mac.sh
```
Auto-creates a venv, installs deps, builds the frontend, and starts both servers on SQLite (no PostgreSQL needed).

## Project structure

```
backend/
├── main.py            # FastAPI app, lifespan (background daemons), startup migrations
├── models.py          # SQLAlchemy ORM
├── schemas.py         # Pydantic schemas
├── auth.py            # JWT (httpOnly cookie) + rate limiting
├── encryption.py      # Fernet encryption for broker credentials
├── mt5_sync.py / bybit_sync.py / binance_sync.py / ctrader_sync.py   # on-demand broker sync
├── sync_guard.py      # coalesces concurrent syncs of the same account
└── routers/           # trades, accounts, journal, rules, confluences, tags, trading,
                       # auth, subscription, stripe_billing, crypto_billing, mentor,
                       # partner, ai_analysis, ai_mentor, emotions, ctrader_oauth,
                       # simulator, tickets, admin, ws, health

frontend/
├── app/dashboard/     # trades, analytics, calendar, journal, rules, confluences,
│                      # accounts, calculator, trading, backtest, billing, mentor,
│                      # partner, settings, support, guide, ai-free, ...
├── components/        # TradeModal, TradeCalendar, ChartModal, ui/ (shadcn)
├── lib/               # api.ts, queries.ts, types.ts, i18n.ts, useCurrency.ts, tradeTime.ts
└── store/             # auth, theme, lang, mentor (Zustand)
```

## Environment variables

### `backend/.env`
| Variable | Description |
|----------|-------------|
| `DATABASE_URL` | PostgreSQL (or SQLite) connection string |
| `SECRET_KEY` | JWT signing secret |
| `ENCRYPTION_KEY` | Fernet key for encrypting broker credentials |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_*` | Stripe billing |
| `SMTP_*` | Email (verification, password reset) |
| `GOOGLE_CLIENT_ID` | Google OAuth |

See `CLAUDE.md` for the full list (backups, cTrader, Google Drive, etc.).

### `frontend/.env.local`
| Variable | Description |
|----------|-------------|
| `NEXT_PUBLIC_API_URL` | Backend URL (e.g. `http://localhost:8000`) |

## CI

GitHub Actions (`.github/workflows/ci.yml`): backend pytest + frontend tsc + eslint on every push/PR to `master`.

## License

Private project.
