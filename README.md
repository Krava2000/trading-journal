# Trading Journal

Personal trading journal for tracking, analyzing, and improving your trading performance. Supports MT5 and Bybit Exchange auto-sync.

## Features

- **Trade Management** — CRUD, MT5 xlsx import, CSV export with all fields
- **Auto-Sync** — Background sync from MetaTrader 5 and Bybit Exchange accounts
- **Analytics** — Equity curve, win rate, profit factor, confluence combo-analysis, streaks, time-of-day analysis
- **Calendar** — Visual calendar view with daily P&L
- **Journal** — Rich text daily notes (TipTap editor) with inline image support, split-view for comparing two days
- **Rules & Checklist** — Define trading rules, check compliance per trade
- **Goals** — Monthly/weekly goals with progress tracking
- **Position Calculator** — Risk-based position size calculator
- **Trade Classification** — Grade trades A+/A/B/C/miss/discarded
- **Bot Training Data** — Timeframe, entry quality, exit reason, market context, session fields for future ML analysis
- **Photo Attachments** — Drag & drop screenshots to trades and journal entries
- **Dark / Light Mode** + accent color picker (8 colors)
- **Confluence Management** — Create and manage trade confluences/setups
- **Live Trading** — MT5 order placement interface
- **Cancelled Orders** — Separate view for cancelled/expired orders
- **Full Backup** — Export/import all data + images as ZIP (works across SQLite ↔ PostgreSQL)
- **Multilanguage** — RU/EN switcher (340+ translation keys)
- **P&L Heatmap** — Day × hour grid with color-coded P&L
- **Monte Carlo Simulation** — 500 equity projections with percentile bands
- **CI/CD** — GitHub Actions: backend tests + frontend typecheck on every push

## Tech Stack

| Layer | Tech |
|-------|------|
| Backend | FastAPI + SQLAlchemy + PostgreSQL (or SQLite) |
| Frontend | Next.js 16 (App Router) + TanStack Query + Tailwind CSS + shadcn/ui |
| Auth | JWT (localStorage + Bearer header) |
| Real-time | WebSocket push for cache invalidation |
| Editor | TipTap (ProseMirror) with custom resizable image extension |

## Quick Start

### Prerequisites

- Python 3.13+
- Node.js 18+
- PostgreSQL (or SQLite for local dev)

### Backend

```bash
# Install dependencies
pip install -r backend/requirements.txt

# Create backend/.env
cat > backend/.env << EOF
DATABASE_URL=postgresql://user:pass@localhost:5432/trading_journal
SECRET_KEY=your-secret-key
ENCRYPTION_KEY=your-fernet-key
EOF

# Run
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

### Frontend

```bash
cd frontend

# Install dependencies
npm install

# Create .env.local
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local

# Run
npm run dev
```

Open http://localhost:3000

### Mac (SQLite) — One Command

```bash
chmod +x start-mac.sh && ./start-mac.sh
```

This auto-creates a venv, installs deps, builds frontend, and starts both servers. Uses SQLite (no PostgreSQL needed). Auto-rebuilds frontend when source files change.

### Docker — Development

```bash
cp .env.example .env   # edit with your passwords/keys
docker compose up --build
```

Three containers: PostgreSQL 16 + Backend + Frontend. Open http://localhost:3000.

### Docker — Production (with Nginx + SSL)

```bash
cp .env.example .env   # set DOMAIN, strong keys
# Get SSL certificate:
DOMAIN=yourdomain.com EMAIL=you@email.com ./ssl/init-ssl.sh
# Start everything:
docker compose -f docker-compose.prod.yml up -d --build
```

Four containers: PostgreSQL + Backend + Frontend + Nginx (HTTP→HTTPS redirect, SSL termination, WebSocket proxy). Certbot auto-renews certificates.

## Project Structure

```
backend/
├── main.py              # FastAPI app, lifespan, DB migrations
├── models.py            # SQLAlchemy ORM models
├── schemas.py           # Pydantic request/response schemas
├── auth.py              # JWT authentication
├── mt5_sync.py          # MT5 background sync thread
├── bybit_sync.py        # Bybit Exchange sync thread
├── encryption.py        # Fernet encryption for API keys
├── routers/
│   ├── trades.py        # Trades CRUD, xlsx import, CSV export
│   ├── accounts.py      # Account management
│   ├── journal.py       # Daily notes + image upload
│   ├── rules.py         # Trading rules + per-trade checks
│   ├── goals.py         # Goals with computed progress
│   ├── confluences.py   # Trade confluences/setups
│   ├── tags.py          # Trade tags
│   ├── trading.py       # MT5 order placement
│   └── ws.py            # WebSocket endpoint
└── uploads/             # User-uploaded images (gitignored)

frontend/
├── app/
│   ├── dashboard/
│   │   ├── trades/      # Trade list with sorting, filtering, export
│   │   ├── analytics/   # Charts, confluences, streaks, time analysis
│   │   ├── calendar/    # Monthly calendar view
│   │   ├── journal/     # Rich text journal with split-view
│   │   ├── rules/       # Trading rules management
│   │   ├── goals/       # Goals tracking
│   │   ├── calculator/  # Position size calculator
│   │   ├── accounts/    # Account management
│   │   ├── confluences/ # Confluence management
│   │   ├── trading/     # MT5 order placement
│   │   └── cancelled/   # Cancelled orders
│   └── login/, register/
├── components/
│   ├── ui/              # shadcn/ui components (@base-ui/react)
│   ├── TradeModal.tsx   # Trade edit modal
│   ├── ResizableImage.tsx # TipTap image extension with resize
│   └── TradeCalendar.tsx
├── lib/
│   ├── api.ts           # Axios instance with JWT
│   ├── queries.ts       # TanStack Query hooks
│   └── types.ts         # TypeScript interfaces
└── store/
    ├── auth.ts          # Zustand auth store
    └── theme.ts         # Zustand theme store
```

## Environment Variables

### Backend (`backend/.env`)
| Variable | Description |
|----------|-------------|
| `DATABASE_URL` | PostgreSQL or SQLite connection string |
| `SECRET_KEY` | JWT signing secret |
| `ENCRYPTION_KEY` | Fernet key for encrypting MT5/Bybit credentials |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT token lifetime (default: 10080 = 7 days) |

### Frontend (`frontend/.env.local`)
| Variable | Description |
|----------|-------------|
| `NEXT_PUBLIC_API_URL` | Backend URL (default: `http://localhost:8000`) |

## License

Private project.
