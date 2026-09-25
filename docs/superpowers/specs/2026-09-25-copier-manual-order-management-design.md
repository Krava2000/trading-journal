# Copier: manual order management from the positions panel

Date: 2026-09-25
Status: approved (owner decisions taken in-session, then "делай")

Builds on: `2026-07-12-copier-cascade-multimaster-design.md` (node tree, one
process per node, per-edge queues, `CopierPositionMap` states) and
`2026-07-13-copier-missed-panel-live-positions-design.md` (heartbeat
positions/pendings, the admin "Positions" panel, "missed = full divergence").

## Problem

The admin "Positions" panel of a node is read-only. To move a copy's entry,
tighten a stop, delete a pending or (partially) close a position on one
account, the admin has to open that account's terminal by hand. The copier
already owns a live, logged-in terminal per account — it should be able to
do it from the panel.

## Owner decisions

1. **Scope**: pending orders — modify price / SL / TP (+ the limit price of a
   stop-limit), delete. Positions — modify SL / TP, close fully, close
   partially.
2. **Master (root) is view-only.** The root stays on its investor
   (read-only) password; the copier never sends an order to a root. The
   panel shows the root's orders without actions and says to change them in
   the trader's own terminal (the copier propagates them as today).
3. **The master overwrites a manual edit.** A manual price/SL/TP change on a
   copy holds until the master next changes that order; then the copier
   sends its full price/SL/TP as today. No sticky "manual" flag.
4. **A manual close/delete is intentional.** A copy removed by hand from the
   panel is marked `dismissed`: it never resurfaces in Missed and is never
   re-copied, even while the master still holds the trade (a deleted
   pending whose master later fills does not surface either).

## Design

### A. Transport: the existing command queue

The router still never imports MetaTrader5 and the daemon still owns every
terminal (one terminal per node process). The admin action is a
`CopierCommand` row that the target node's own process executes in its loop,
between copy events — so a manual order and a copy order can never hit one
terminal concurrently.

```
Positions panel ──POST /admin/copier/nodes/{id}/order-action──▶ router
   (validate; 404 unknown node; 400 root / netting)
      ──▶ copier_commands: cmd="order_action",
                           args={node_id, action, ticket, …, by: admin_id}
      ──▶ node_{id} process picks it up (≤1 s) ──▶ its own terminal
      ──▶ copier_commands.result + copier_log row
      ──▶ immediate extra heartbeat → the panel shows the new state
```

Rejected alternatives: the router sending to the terminal itself (breaks the
"router never imports MetaTrader5" rule and would attach a second process to
a terminal already bound to the node process); a direct HTTP/socket channel
into the daemon (new network entry into a process that trades real accounts,
plus a supervisor→node routing layer, to save ~1 s).

- **One command, four actions**: `order_action` with
  `action ∈ {pending_modify, pending_delete, position_modify, position_close}`.
- **Command TTL 15 s.** A command that trades — `order_action`, and (review
  fix) the existing `close_orphans` / `copy_missed` — older than
  `TRADE_COMMAND_TTL_S = 15` when a node process reaches it is marked
  `error: expired` and never executed — a "close position" clicked while the
  daemon was down must not fire on the next restart an hour later. Age =
  daemon UTC clock − `created_at` (DB `now()`); the daemon, API and DB share
  one host (the supervisor's staleness watchdog makes the same assumption).
  A row whose args JSON is not an object is marked `error` instead of
  wedging the loop; `prune_log` also prunes command rows older than 90 days.
- **Command cadence 1 s** (`COMMAND_POLL_S`) instead of piggy-backing on the
  3 s house-keeping tick. `process_commands` returns how many commands it
  handled; a non-zero count forces the heartbeat on the same loop pass, so
  the panel sees the result ~1–2 s after the click.
- **Arm/enable do not gate manual actions.** They are the admin's direct
  intent, not copying. The node process runs `process_commands` whether or
  not the copier is armed or the node enabled.
- **No schema change, no migration**: `CopierCommand.cmd` and
  `CopierPositionMap.state` are plain strings (`dismissed` is a new value).

### B. Daemon: `backend/copier/manual.py`

New module (executor.py is already ~1 100 lines) with
`order_action(mt5, db, node, args) -> dict`, dispatched from
`process_commands`. Every path returns a result dict: `{"ok": True, …}` or
`{"error": "…", "retcode"?: int}`; the command row gets status `done` /
`error` accordingly.

**Guards, in order (any failure → error result, nothing sent):**
1. `node.parent_id is None` → "master account is view-only" (defence in
   depth; the router already refuses).
2. Terminal connected and `account_info().login == node.login` — the same
   guard as `snapshot_from_mt5`: never act on a terminal a human re-logged
   into another account.
3. Fresh read of the ticket: `orders_get(ticket=)` for pending actions,
   `positions_get(ticket=)` for position actions. `None` → "terminal error —
   nothing done" (never guess). Empty → "order/position no longer exists".
   For pendings only types 2..7 count (a transient market order is not a
   pending).
4. `symbol_info(symbol)` must be readable (rounding needs digits/tick size).

Prices from the admin are tick-snapped with the executor's `_snap_price`
(falls back to digit rounding when the tick size is unknown). Any modify
field absent in args (`price` / `stoplimit` / `sl` / `tp`) = keep the LIVE
value; `sl`/`tp` `0` = remove. The UI sends only the fields the admin
changed, so a concurrent master change to an untouched field is never
reverted by a stale prefill (review fix).

| action | MT5 request |
|---|---|
| `pending_modify` | `TRADE_ACTION_MODIFY`, `order`, `price`, `sl`, `tp`; stop-limit (type 6/7) also `stoplimit` (args value, else the live `price_stoplimit`). `type_time` and `expiration` are taken from the live order so a manual edit never turns a timed order into GTC. |
| `pending_delete` | `TRADE_ACTION_REMOVE`, `order` |
| `position_modify` | `TRADE_ACTION_SLTP`, `position`, `symbol`, `sl`, `tp` |
| `position_close` | `TRADE_ACTION_DEAL` opposite side, `position`, `volume`, price = bid (closing a buy) / ask (closing a sell), `deviation` = node's `deviation_points`, `magic` = the position's magic, `comment` = `cp:manual`, IOC (FOK fallback via `send_with_retry`) |

All requests go through `send_with_retry`. Success = `DONE` (10009); for the
modify actions `NO_CHANGES` (10025) is a success with note "no changes"; for
`position_close` `DONE_PARTIAL` (10010) counts as filled and the actual
`result.volume` is used. Anything else → error with the retcode and the
broker's comment.

**Close volume**: absent, or ≥ the live volume → full close. Otherwise
snapped DOWN to `volume_step`; below `volume_min` → error, nothing sent.

**Bookkeeping (decision 4)** — after a successful `pending_delete` or a
**full** `position_close`, re-read the ticket: only if the node
authoritatively holds neither a position nor an order under it (both reads
return empty, not `None`) do all of this node's `open`/`orphan` map rows with
`node_ticket == ticket` (either kind) flip to `dismissed`. MT5's local trade
cache can lag `order_send`'s DONE reply, so the re-read retries up to 6× at
0.25 s before concluding the ticket is still live. Otherwise the rows
are left untouched — a partially-filled pending's live position, or an IPC
hiccup, must never lose tracking of real exposure (worst case the trade later
shows in Missed). A **partial** close updates `node_volume` of the open
position rows to the remaining volume. Modifications touch no rows (decision
3).

`dismissed` is inert everywhere by construction: every copier path filters
`open` / `orphan` / `missed` explicitly (`_map_row`, reconcile, orphans,
copy_missed), and `_handle_open` / `_handle_pending_placed` already skip any
existing non-`missed` row, so a dismissed copy is never re-placed. The one
change: `scan_missed` treats a `dismissed` row of either kind like an `open`
one — it exempts `(child, ticket)` from missed creation and reflagging.

**Cascade**: an action on an intermediate node changes that node's terminal;
its watcher-half diffs the change and fans it out to its children exactly
like a trader's manual change (only while armed + enabled — the watcher only
runs then). While disarmed/disabled nothing cascades; on re-arm the
reconcile marks the children's copies of a removed order `orphan` (Orphans
panel → Close orphans), and a modified order keeps the children's old levels
until the next change.

**Audit**: every executed or rejected action writes a `copier_log` row
`manual_<action>` (error text on failure), `request` = the sent MT5 request +
`by` (admin user id), `parent_ticket` = the map row's parent ticket when the
order is a copy. An expired command logs `manual_expired`.

**Heartbeat**: `_live_state` pendings also carry `stoplimit`
(`price_stoplimit`) so the edit form can prefill it.

### C. API

`POST /admin/copier/nodes/{node_id}/order-action`, admin-only, body
`CopierOrderActionIn`:

| field | rule |
|---|---|
| `action` | one of the four |
| `ticket` | int ≥ 1 |
| `price` | > 0; `pending_modify` only (which needs at least one of price / stoplimit / sl / tp) |
| `stoplimit` | > 0; `pending_modify` only |
| `sl`, `tp` | ≥ 0 (0 = remove); modify actions only; `position_modify` needs at least one |
| `volume` | > 0; `position_close` only (absent = full) |

All floats finite and bounded (1e9 prices, 1e6 lots). 404 unknown node; 400
for a root ("master account is view-only — change its orders in your own
terminal") and for a `netting` node (its process never runs commands).
Response `{id, status}`; the UI polls the existing
`GET /admin/copier/command/{id}`.

### D. UI (`/admin/copier`)

The Positions panel moves out of the 880-line `page.tsx` into
`app/admin/copier/PositionsPanel.tsx`; the helpers both files need
(`extractErrorDetail`, `fmtNum`, type labels, command polling) move into
`app/admin/copier/shared.ts`.

- **Non-root node**: an actions column. Position rows: `SL/TP` (inline
  editor: SL, TP) and `Close` (inline: volume prefilled with the full
  volume; a smaller value = partial). Pending rows: `Edit` (inline: price,
  SL, TP, + limit price for stop-limits) and `Delete`. Empty SL/TP = none.
  Stop-limit rows show `stop → limit` in the price cell.
- **Root node**: no actions; a line "Master account — view only. Change its
  orders in your own terminal; the copier propagates them."
- **Confirmation**: `Close` and `Delete` ask `confirm()` with the order
  (`Close 0.5 of 1 lots XAUUSD buy #123 on "FN-1" at market?`; lots are shown
  with every significant decimal, and a partial close notes that the volume
  is rounded down to the symbol's lot step). When the node has
  sub-accounts, every confirm (and a line in the panel) says they follow the
  change while the copier is armed and they are enabled.
- **Changed fields only**: an editor remembers the live levels it opened
  with and sends only what differs; an untouched Save reports "Nothing
  changed" and sends nothing.
- **In flight**: one action per panel at a time; buttons disabled; the row
  shows `sending…`, then `done` / `no changes` / `closed X — Y lots still
  open` / the error text. The panel stays mounted (only hidden) when
  collapsed, so the lock and the result survive collapse/expand. Polling:
  every 1 s up to 20 s (TTL + margin). Still `pending` after that → "Not
  executed: the account's process did not pick it up within 15 s (daemon or
  terminal down); it expired and will not run." Still `running` → "Still
  running on the terminal — check the positions and the copy log." If the
  verdict cannot be read after a successful POST → "Queued, but its result
  could not be read — check the positions and the copy log before retrying"
  (never a plain failure: a retry could double a partial close).
- Actions are disabled while the node's heartbeat is stale (daemon down) —
  the command would only expire.
- Client-side validation mirrors the API (finite numbers, price > 0,
  volume > 0; a volume ≥ the live one is sent as a full close); the API
  remains the authority.
- An inline editor keeps its own state across the 3 s status refetch and
  disappears if its order disappears (filled/removed meanwhile).

## Out of scope

- Changing a live order's volume (MT5 cannot modify it; would need
  delete + re-place).
- Actions on the master; bulk actions across accounts.
- Placing new orders from the panel.
- Netting accounts (the copier does not run them).

## Testing

- `test_copier_manual.py` (new, MagicMock mt5 + SQLite session, the house
  pattern): request shape per action; keep-vs-remove SL/TP; stop-limit and
  `type_time`/`expiration` carry-over; 10025 no-changes; full/partial close
  (bid/ask side, step snap, below-min refusal, 10010 actual volume); every
  guard (root, disconnected, wrong login, `None` read, gone ticket, market
  order, no symbol info) sends nothing; failure retcode leaves rows alone;
  bookkeeping incl. the partially-filled-pending and `None` re-read cases;
  audit rows with `by`.
- `process_commands`: `order_action` dispatch → `done`/`error` status, TTL
  expiry sends nothing and logs `manual_expired`, return count.
- `scan_missed`: dismissed position row and dismissed pending row both
  exempt their ticket. `_handle_open` skips a dismissed row.
- `_live_state` carries `stoplimit`.
- Router: validation matrix (422), 404, 400 root / netting, enqueued args
  incl. `node_id` + `by`, non-admin 403 sweep.
- Frontend: `tsc --noEmit` + ESLint; jest for the form builders / verdict
  mapping, and a React Testing Library test of the panel (actions vs root
  view-only, stale lock, prefill, confirm + cascade text, validation,
  refusal) — the page itself sits behind the admin login.
- Stand checklist (demo accounts, BTC on weekends): edit a child pending →
  terminal shows the new price; master modifies → the edit is overwritten;
  delete a child pending → master fills → nothing in Missed; partial then
  full close of a child position; action on an intermediate cascades to its
  children; kill the daemon, click, restart after 15 s → nothing executes.

Deploy: backend restart + frontend build + **copier daemon restart** (the
node processes load the new code only on spawn).
