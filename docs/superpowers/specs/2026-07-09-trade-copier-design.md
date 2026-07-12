# Admin Trade Copier (MT5 master → slaves) — Design Spec

- **Date:** 2026-07-09
- **Status:** Approved design, pending implementation plan
- **Feature flag:** `COPIER_ENABLED` (default off; daemon exits immediately when unset)

## 1. Goal

A one-way trade mirror for the admin's own accounts, running on the production
VPS. The admin trades the **master** MT5 account manually from any device
(phone, desktop — irrelevant: the broker server relays everything to the
terminal on the VPS). The copier watches the master and replays every action
onto N **slave** MT5 accounts:

- position opened → same-direction market order on each slave, SL/TP copied
- SL/TP modified → modified on slaves
- partial close → same fraction closed on slaves
- position closed → closed on slaves
- pending order placed / modified / deleted → mirrored on slaves

The dashboard admin panel gets a **configuration + monitoring** page: slave
credentials, per-slave risk %, symbol mapping, global kill switch, live status,
copy log. **Trades are never entered through the UI** — the copier's only
input is what happens on the master account.

## 2. Non-goals (v1)

- **No user-facing copier.** Admin-only tooling; no multi-tenancy, no
  `PlanGate`, nothing visible to regular users. (Tables are designed cleanly
  enough that a future user-facing copy-trading feature could grow from them,
  but nothing ships for users now.)
- **No trade entry / manual order placement via the admin UI.** The existing
  `/dashboard/trading` page is unrelated and untouched.
- **No alerts** (email/Telegram/push). All errors surface in the admin page
  (status cards + log + unmapped-symbols list). A single no-op
  `notify_admin(event, detail)` hook is left in the code as the future wiring
  point — the notification channel will be decided later.
- **No netting accounts.** v1 requires hedging mode on master and all slaves;
  a netting account fails validation with a clear error at connect time.
- **No backfill.** Positions opened while the copier was down/disabled are
  never copied retroactively (late entries are worse than no entries). They are
  listed as "missed" in the admin page.
- **No cross-machine copying.** Master and slave terminals all live on the
  same VPS (the MetaTrader5 Python package is local-IPC only).
- **MT5 only.** The Python package does not speak MT4.
- **No reverse/inverse copying, no per-symbol filters.** Everything the master
  does is copied to every enabled slave. (Filters are a cheap v2 if ever
  needed.)

## 3. Resolved decisions

| Question | Decision |
|---|---|
| Scale | 3–5 slaves at start. One portable terminal per account → RAM upgrade to 8 GB is a rollout prerequisite. |
| Brokers | Master and slaves on **different brokers** → symbol mapping (auto-suffix + explicit table) ships in v1. |
| Scope of copying | Positions **and** pending orders. |
| Volume rule | Per-slave `risk_pct` (integer, 100 = 1:1): `slave_vol = master_vol × risk_pct/100 × contract_size_ratio`, snapped to the slave symbol's volume step. |
| Event source | **Approach A** — Python polling watcher (~300 ms) against the master terminal. An MQL5 sender EA (instant events) remains a drop-in upgrade path; everything downstream of the event queue is source-agnostic. |
| Process model | Separate daemon process tree, one process per terminal (the MetaTrader5 package binds one terminal per Python process). Zero contact with the user-sync terminal and the backend's shared `mt5` module. |
| Master access | Investor (read-only) password — the copier physically cannot trade the master. |
| Backend ↔ daemon | Postgres only: config tables, command queue, status/heartbeat, log. No HTTP/IPC between backend and daemon. |
| Alerts | Out of scope; `notify_admin()` no-op stub only. |
| Account mode | Hedging required everywhere (checked via `account_info().margin_mode`). |

## 4. Architecture

### 4.1 Terminal infrastructure

Portable MT5 installs on the prod VPS, fully isolated from the user-sync
terminal:

```
C:\mt5_copier\master\terminal64.exe   ← investor password, read-only
C:\mt5_copier\slave_1\terminal64.exe  ← trade password, AutoTrading ON
C:\mt5_copier\slave_2\terminal64.exe  ...
```

- Launched with `/portable` so each keeps its own data dir.
- Slaves must have Algo Trading enabled (`order_send` otherwise fails with
  retcode 10027).
- Terminals need the interactive desktop session — same constraint and same
  startup pattern as the existing backend (started from the auto-logon RDP
  session).
- Master stays connected alongside the admin's phone/desktop logins — MT5
  allows concurrent sessions on one account. The master account may also keep
  existing on-demand journal sync via the shared user-sync terminal; the two
  never interact.
- RAM: ~200–400 MB per terminal (minimize: no charts, trimmed Market Watch).
  Master + 5 slaves ≈ 1.2–2.5 GB → **upgrade VPS 4 GB → 8 GB before enabling
  3+ slaves**.

### 4.2 Daemon process tree (`backend/copier/`)

Separate process started by its own `.bat` in the desktop session (like the
backend). Imports `backend.models` / `backend.database` for DB access; runs
under prod Python 3.12 (MT5 package requirement).

- **supervisor** (`supervisor.py`, entrypoint `python -m backend.copier`) —
  spawns and monitors children via `multiprocessing`; restarts crashed
  children with backoff; terminal watchdog (see 4.9); polls `copier_command`;
  refreshes config from DB every ~3 s and pushes it to children; writes
  heartbeats; daily housekeeping (prunes `copier_log` rows older than 90
  days).
- **watcher** (1 process) — `mt5.initialize(path=master)`; poll loop ~300 ms:
  `positions_get()` + `orders_get()` → diff against in-memory snapshot →
  events onto per-slave queues (fan-out).
- **executor** (1 process per slave) — `mt5.initialize(path=slave_n)`;
  consumes its queue; resolves symbol; computes volume; sends orders with
  retry; writes `copier_position_map` + `copier_log`.

Config changes (enable/disable, risk %, new slave) take effect without daemon
restart. Adding a slave spawns a new executor; a new terminal folder is
prepared manually once (login by hand the first time), path stored in DB.

### 4.3 Event model & diff engine

The diff engine is a **pure function** `(prev_snapshot, curr_snapshot) →
[events]` — no MT5 calls inside, fully unit-testable.

Snapshot: `{positions: {ticket: (symbol, type, volume, sl, tp, price_open)},
pendings: {ticket: (symbol, type, volume, price, sl, tp, stoplimit)}}`.

Events:

| Event | Detection |
|---|---|
| `position_opened` | ticket appears in positions |
| `position_closed` | ticket disappears (terminal confirmed connected) |
| `position_modified` | same ticket, sl/tp changed |
| `position_partial_close` | same ticket, volume decreased |
| `pending_placed` | ticket appears in pendings |
| `pending_modified` | same ticket, price/sl/tp/stoplimit changed |
| `pending_filled` | pending ticket disappears **and** a position with the same ticket appears (hedging: position ticket = opening order ticket) |
| `pending_deleted` | pending disappears, no matching position; `history_orders_get(ticket=…)` state distinguishes CANCELED/EXPIRED from FILLED as the fallback |

Guards:

- **Disconnect ≠ flat.** If `terminal_info().connected` is false or
  `account_info()` fails, the poll cycle is skipped entirely — an empty
  `positions_get()` on a disconnected terminal must never produce
  `position_closed` events (the classic copier disaster: "close everything on
  the slaves because the master terminal blinked").
- SL/TP modification debounce: 500 ms per ticket, latest state wins (a
  trailing stop dragged from the phone emits a storm of modifies; only the
  final one is sent to slaves).

### 4.4 Copy semantics

**Volume.** `slave_vol = master_vol × risk_pct/100 ×
(master_contract_size / slave_contract_size)`, then snap down to the slave
symbol's `volume_step`, clamp to `[volume_min, volume_max]`. Clamping is
logged with a `clamped` flag in `copier_log`. Contract-size normalization
keeps `risk_pct` an honest percentage of *risk* even when a slave broker's
contract spec differs.

**Open.** Market order, deviation configurable per slave (default 20 points).
SL/TP copied as absolute prices, rounded to the slave symbol's `digits`.
`type_filling` picked from the slave symbol's allowed filling modes (reuse the
retry pattern from `routers/trading.py`). `magic` = master ticket,
`comment` = `cp:<master_ticket>` — the mapping survives DB loss and enables
reconciliation.

**Modify.** `TRADE_ACTION_SLTP` with the debounced final values.

**Partial close.** Close the same *fraction* on the slave (recomputed from the
slave's actual volume, snapped to step).

**Close.** Market close of the mapped slave position. If the slave position is
already gone (its own SL/TP filled first on the slave broker's feed) — mark
the mapping closed, log `already_closed`, not an error.

**Pendings.** Place the same order type at the same absolute price (+SL/TP,
volume rule as above). Modify/delete mirrored. On `pending_filled` on the
master: if the slave's copied pending already filled naturally, just re-key
the mapping from pending to position; otherwise wait up to 10 s for the
slave's own fill, then delete the slave pending and enter at market
(fill-sync). Stop-limit orders copy both prices.

**Restart / re-enable reconciliation.** On startup (and on global re-enable)
the watcher snapshots current master state without emitting events. Master
positions with no `copier_position_map` row → recorded as `missed` (listed in
admin UI, never copied). Mapped slave positions whose master side is gone →
**orphans**: listed in the admin UI with a "close orphans" button
(`copier_command`); no automatic closing by default (`auto_close_orphans`
flag exists, default off).

**Kill switch.** Global `enabled=false` stops event emission; executors finish
in-flight actions and idle. Re-enable = reconciliation semantics above.
Per-slave `enabled=false` pauses only that executor with the same
no-backfill rule.

### 4.5 Symbol resolution

Per slave, in order:

1. Explicit `copier_symbol_map` row (`EURUSD → EURUSD.r`).
2. Exact same name exists and is tradable on the slave → use it.
3. Auto-suffix scan: `symbols_get("EURUSD*")` with exactly one tradable
   candidate → use it and **persist** it into `copier_symbol_map`
   (`source='auto'`) so resolution is stable and visible.
4. Zero or multiple candidates → the trade is **not copied**; a
   `symbol_unmapped` error row goes to `copier_log` and the symbol appears in
   the admin "needs mapping" list. Deliberate: skipping is safer than
   guessing the wrong instrument.

### 4.6 Data model (new tables)

All new tables — added to `models.py` + autogenerated Alembic revision.
(Transition state per CLAUDE.md: new *tables* are covered by `create_all` on
prod until Phase C — only ALTERs on existing tables need the raw-DDL block in
`main.py`; this feature has none.)

- **`copier_master`** — singleton config row: `terminal_path`, `login`,
  `server`, `investor_password` (Fernet `EncryptedString`), `enabled`,
  `auto_close_orphans` (default false).
- **`copier_slave`** — `name`, `terminal_path`, `login`, `server`, `password`
  (encrypted), `risk_pct` (int, 100 = 1:1), `deviation_points` (default 20),
  `enabled`, `margin_mode` (validated hedging), timestamps.
- **`copier_symbol_map`** — `slave_id`, `master_symbol`, `slave_symbol`,
  `source` (`manual`/`auto`); unique `(slave_id, master_symbol)`.
- **`copier_position_map`** — `master_ticket`, `slave_id`, `slave_ticket`,
  `kind` (`position`/`pending`), `state` (`open`/`closed`/`orphan`/`missed`),
  `master_volume`, `slave_volume`, timestamps; unique
  `(slave_id, master_ticket, kind)`.
- **`copier_log`** — `event`, `master_ticket`, `slave_id` (nullable for
  master-side entries), `action`, `request` (JSON), `retcode`, `error`,
  `latency_ms`, `clamped`, `created_at`. Retention: prune rows older than 90
  days in the daemon's housekeeping tick.
- **`copier_command`** — queue from admin UI to daemon: `cmd`
  (`test_connection`/`close_orphans`/`resync_slave`), `args` (JSON), `status`
  (`pending`/`running`/`done`/`error`), `result` (JSON), timestamps.
- **`copier_status`** — heartbeat per component (`component`, `last_beat`,
  `state`, `detail` JSON: connected, equity, open count, last copy latency).

### 4.7 Backend API (`routers/copier.py`)

Admin-only (same guard as `routers/admin.py`). Pure DB reads/writes — the
router never touches MT5.

- `GET/PUT /admin/copier/master` — config (password write-only, masked on read
  like `accounts.py`).
- `GET/POST/PUT/DELETE /admin/copier/slaves` — CRUD + per-slave enable.
- `GET/POST/DELETE /admin/copier/symbol-map`.
- `POST /admin/copier/toggle` — global kill switch.
- `GET /admin/copier/status` — heartbeats + open mappings + orphans/missed +
  unmapped symbols.
- `GET /admin/copier/log` — paginated, filter by slave/errors-only.
- `POST /admin/copier/command` — enqueue `test_connection` / `close_orphans` /
  `resync_slave`; `GET /admin/copier/command/{id}` for the result.

### 4.8 Admin UI (`app/admin/copier/`)

One page, TanStack polling (`refetchInterval` 3 s on status; log on demand):

- Status cards: master (connected, equity, positions, last beat) + each slave
  (connected, risk %, open copies, last latency, error count last 24 h).
- Prominent global kill switch; per-slave toggles.
- Slave editor (creds, risk %, deviation), symbol-mapping table with the
  "needs mapping" queue, orphans/missed panels with the close-orphans action.
- Copy log table: time, event, symbol, master→slave tickets, action, retcode,
  latency; errors-only filter.
- RU/EN strings through the usual `i18n.ts` keys (admin-only page, RU
  priority).

### 4.9 Failure handling & watchdog

- Executor `order_send` retry: up to 3 attempts on transient retcodes
  (requote, price-off, no-prices), then log an `error` row. No infinite
  retries — a failed copy is visible in the log/status, not silently retried
  into a stale market.
- Supervisor watchdog per terminal: heartbeat gap or wedged IPC (the known
  `-10005` failure mode) → `mt5.shutdown()`, kill the terminal process by
  path, relaunch, re-initialize — reusing the force-kill recovery approach
  from `config.py` / `mt5_sync.py`.
- Crashed child processes restart with exponential backoff; crash-looping is
  visible in `copier_status.state`.
- `notify_admin(event, detail)` — no-op stub called at every failure point;
  future notification channel plugs in here.

## 5. Testing

- **Unit (pure, no MT5):** diff engine (all event types, disconnect guard,
  debounce), volume math (risk %, contract-size ratio, step snap, min/max
  clamp), symbol resolution order, reconciliation classification
  (missed/orphan).
- **Integration (mocked `mt5` module, `test_sync.py` style):** open→copy,
  modify→debounced modify, partial close fraction, close vs already-closed,
  pending place/modify/delete/fill-sync, restart reconciliation, kill switch,
  netting rejection, unmapped-symbol skip.
- **Router tests:** admin guard, password masking, command queue.
- Focused tests per changed area (house rule), not the full suite.

## 6. Rollout

1. **Phase 0:** VPS RAM upgrade to 8 GB; prepare portable terminals, log them
   in manually once.
2. **Phase 1 (observe):** daemon live with watcher in log-only mode (no
   executors) for a few days — verify event stream correctness in the admin
   page against real trading.
3. **Phase 2 (demo):** one slave = free broker demo account for ~a week;
   verify semantics incl. partial closes and pending fills.
4. **Phase 3:** real slaves one at a time, small `risk_pct` first.

## 7. Estimate

6–9 focused days: daemon skeleton + diff engine 2–3; executors + copy
semantics 2; API + admin UI 2; tests + hardening 1–2. Plus the RAM upgrade
(~10 min downtime, ~+$20/mo).
