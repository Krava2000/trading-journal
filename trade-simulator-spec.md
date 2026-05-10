# Trade Simulator — Feature Spec

Two phases: Trade Replay (review past trades on chart) → Trade Simulator (practice trading on historical data).

Pro plan only.

---

## Phase 1: Trade Replay

### Overview

User clicks a trade in their journal → a chart opens showing the price action around that trade. Entry, exit, SL, TP are marked on the chart. User can play through the candles to see how the trade developed in context — from before entry to after exit.

### User Flow

1. User opens a trade (from trades list, calendar, or analytics)
2. Clicks "Replay" button (new button in TradeModal or trade detail)
3. Chart opens (modal or full page) showing candles for that instrument
4. Chart starts ~50 candles before the entry time (context)
5. Entry price → green horizontal line, SL → red line, TP → blue line
6. Entry point marked with an arrow/marker on the candle
7. Exit point marked similarly
8. User can:
   - Play forward candle by candle (auto-advance with speed control)
   - Pause at any point
   - Scrub/drag to jump to any point in the range
   - Zoom in/out
8. Chart loads candles from entry - 50 candles to exit + 20 candles (shows what happened after)

### Timeframe Selection

Default timeframe based on trade duration:
- Trade < 30 min → M1
- Trade < 4 hours → M5
- Trade < 1 day → M15
- Trade < 1 week → H1
- Trade > 1 week → H4

User can switch timeframe manually.

### Data Requirements

- Only need candles for the narrow window around the trade (~200-500 candles)
- Same Dukascopy data source as Phase 2
- Can fetch on-demand (no need to pre-cache all history)
- Cache fetched data for subsequent replays of the same instrument/period

### Frontend

- TradingView Lightweight Charts (same component reused in Phase 2)
- Dark theme matching the app
- Play/Pause + speed control (1x, 2x, 5x)
- Trade info overlay: symbol, direction, entry/exit prices, P&L, duration

### Backend

```
GET /simulator/candles?symbol=XAUUSD&timeframe=M15&from=2026-03-20T06:00&to=2026-03-20T18:00
```

Same endpoint used by Phase 2 later.

### Estimated Effort

| Component | Days |
|-----------|------|
| Data pipeline (Dukascopy fetch + cache for narrow windows) | 2 |
| Backend API (candles endpoint) | 1 |
| Chart component (Lightweight Charts + trade markers) | 2-3 |
| Play/pause + speed control | 1 |
| "Replay" button integration in TradeModal | 0.5 |
| Testing + polish | 1-2 |
| **Total** | **~8-10 days** |

### Why Phase 1 First

- Simpler — no trade placement UI, no simulation engine
- Immediately useful for journaling (visual review)
- Builds the chart component and data pipeline reused by Phase 2
- Ships a visible feature while Phase 2 is in development

---

## Phase 2: Trade Simulator

### Overview

A trade replay simulator where users practice trading on historical data. They pick an instrument and date, the chart shows candles up to that point, the user places entry/SL/TP, presses play, and the chart advances candle by candle until the trade hits SL, TP, or the user closes manually. Results are saved as trades in the journal and feed into all existing analytics (setup grades, AI analysis, discipline, etc.).

### User Flow

1. User opens Simulator page
2. Selects instrument (from fixed list of ~10), timeframe (M1/M5/M15/H1/H4), and start date
3. Chart renders candles up to that date, then pauses
4. User clicks on chart to place entry price, drags SL and TP lines
5. User selects direction (Buy/Sell) and lot size
6. User presses Play — chart advances candle by candle
7. Speed control: 1x, 2x, 5x, 10x (how fast candles appear)
8. If candle high/low crosses SL → trade closed at loss. If crosses TP → closed at profit.
9. User can also close manually at any point (market close at current candle's close price)
10. Result screen shows P&L, R:R, duration
11. User can add setup, emotion, notes (same as TradeModal) and save
12. Trade saved to journal with `source="simulator"`, visible in trades list and analytics
13. User can start another simulation

## Supported Instruments (fixed list)

| Symbol | Dukascopy ID | Type |
|--------|-------------|------|
| XAUUSD | XAUUSD | Metal |
| EURUSD | EURUSD | Forex |
| GBPUSD | GBPUSD | Forex |
| USDJPY | USDJPY | Forex |
| GBPJPY | GBPJPY | Forex |
| BTCUSD | BTCUSD | Crypto |
| ETHUSD | ETHUSD | Crypto |
| US500 | USA500IDXUSD | Index |
| NAS100 | USATECHIDXUSD | Index |
| US30 | USA30IDXUSD | Index |

Note: Dukascopy symbol IDs need verification — check their symbol list before implementation.

## Supported Timeframes

M1, M5, M15, H1, H4. Data is stored as M1 candles on the server and resampled to the requested timeframe on the fly.

## Data Pipeline

### Source
Dukascopy free historical data (https://datafeed.dukascopy.com). Use an open-source library for fetching and parsing:
- Python: `duka` or `dukascopy` package
- Node: `dukascopy-node`

### Storage
- Pre-download M1 candle data for all 10 instruments
- Store as compressed files on disk or in database (CSV/Parquet per instrument per month)
- ~2-3 GB total for 10 instruments × 5 years of M1 data
- Daily cron job to download latest data (keeps instruments up to date)

### API Endpoint
```
GET /simulator/candles?symbol=XAUUSD&timeframe=M15&from=2026-01-01&to=2026-02-01
```
Returns OHLCV JSON array. Backend reads cached M1 data, resamples to requested timeframe, returns.

## Frontend

### Tech
- **TradingView Lightweight Charts** (open source, MIT license, npm: `lightweight-charts`)
- Renders candlestick chart with markers and horizontal lines

### Chart UI
- Candlestick chart (dark theme matching the app)
- Instrument + timeframe + date selector above the chart
- Play/Pause button + speed selector (1x, 2x, 5x, 10x)
- Candle counter: "Candle 145 / 500"

### Trade Placement
- Direction toggle: Buy / Sell
- Lot size input
- Click on chart to set entry price → horizontal green line
- Drag to set SL → horizontal red line below/above entry
- Drag to set TP → horizontal blue line above/below entry
- Shows live R:R ratio as user drags

### During Simulation
- New candle appears every N milliseconds (based on speed)
- Current P&L shown in real-time (floating label on chart)
- "Close Trade" button available at any time
- If SL/TP hit → auto-close with animation/highlight

### After Close
- Result overlay: P&L, R:R, duration (in candles and time), entry/exit prices
- Same fields as TradeModal: setup, emotion, notes, rule checks
- "Save to Journal" button
- "Try Again" / "New Simulation" button

## Backend

### New Models
No new models needed. Simulated trades use the existing `Trade` model with:
- `source = "simulator"`
- `account_id` → a dedicated virtual account (auto-created, named "Simulator")
- All other fields same as real trades

### New Endpoints

```
GET  /simulator/instruments          → list of supported instruments
GET  /simulator/candles              → OHLCV data (params: symbol, timeframe, from, to)
POST /simulator/save-trade           → save simulation result as Trade
```

### Data Download Script

```
python -m scripts.download_dukascopy --symbol XAUUSD --from 2021-01-01 --to 2026-04-28
```

Run once to bootstrap, then daily via cron for incremental updates.

## Database Changes

- Add `source` value "simulator" to existing `source` field on Trade model (already supports free-text, no migration needed)
- Optional: auto-create a "Simulator" account per user on first simulation

## Integration with Existing Features

- **Trades list**: simulated trades appear with a badge/tag "Simulator"
- **Analytics**: included in all analytics (setup grades, equity curve, discipline, etc.). User can filter by account to separate real vs simulated
- **AI Analysis**: AI sees simulated trades if the simulator account is selected
- **Calendar**: simulated trades show on calendar

## Out of Scope (v1)

- Custom instruments (only the fixed 10)
- Multiple open trades simultaneously
- Partial closes
- Commission/spread simulation (can add later as a fixed spread per instrument)
- Indicators on chart (users can analyze on TradingView, simulate here)
- Drawing tools

## Estimated Effort

| Component | Days |
|-----------|------|
| Data pipeline (Dukascopy download + cache + cron) | 2-3 |
| Symbol mapping + timeframe resampling | 1 |
| Backend API (candles + save) | 1-2 |
| Frontend chart (Lightweight Charts setup) | 3-4 |
| Trade placement UI (entry/SL/TP lines, direction, lots) | 2-3 |
| Simulation engine (play/pause, SL/TP hit detection) | 1 |
| Result screen + save to journal | 1-2 |
| Testing + polish | 2-3 |
| **Total** | **~15-20 days** |
