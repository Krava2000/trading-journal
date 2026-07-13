# Copier: live positions view + Missed panel rework

Date: 2026-07-13
Status: approved (design discussed in-session; "missed = full divergence"
semantics confirmed by owner)

Builds on: `2026-07-12-copier-cascade-multimaster-design.md` (node tree,
per-edge queues, `CopierPositionMap` states) and
`2026-07-13-copier-price-normalizer-design.md` (normalize flag on market
opens = SL/TP distance translation off `price_open`).

## Problem

1. **No way to see what an account actually holds.** The admin page shows
   heartbeat state and `open_copies` (a DB count), but not the live
   positions/pendings on a node's terminal. Verifying "did the copy really
   land / what is this account holding right now" requires opening the
   terminal by hand.

2. **The Missed panel is broken by design.** Missed rows are created in
   exactly one place — `reconcile_children`, which runs only when the
   watcher's `state.prev is None` (process start, re-arm, >90 s reconnect).
   Consequences:
   - A copy that fails while the copier is running (symbol unmapped at the
     time, terminal error, volume rounds to 0) never appears in Missed —
     the master position exists, the child has nothing, the panel shows 0.
   - A position closed on the child only (manual close, child-side SL hit)
     never appears anywhere: `reconcile_node_positions` flips the row to
     `closed` and the divergence is invisible.
   - Missed rows are never cleaned up: when the master position closes, the
     row stays `missed` forever.
   - A missed row permanently blocks copying that ticket: `_handle_open`
     treats ANY existing row as "already handled".
   - There is no action to copy the missed trades.

## Decisions (owner-confirmed)

- **Missed = full divergence**: any live master position with no live
  tracked copy on an enabled child — including copies that existed and were
  closed on the child only. A deliberately-closed-on-child trade WILL
  resurface as missed ~30–60 s later while the master still holds it; that
  is accepted (the panel is a divergence report).
- Missed remains **positions-only** (master pendings absent on a child are
  out of scope).
- No schema changes; no Alembic migration. Daemon restart required to pick
  up the new code.

## Design

### A. Live positions in the heartbeat

The router must never import MetaTrader5, so the daemon publishes and the
router only reads. Each node already beats every `HOUSE_S` (3 s) with a
detail JSON; extend it:

- `node.py`: new helper `_live_state(mt5, login)` — guards exactly like
  `snapshot_from_mt5` (terminal connected AND `account_info().login ==
  login`; any `positions_get()`/`orders_get()` returning `None` → give up)
  and returns `(positions, pendings)` compact lists or `None`:
  - positions: `{ticket, symbol, type, volume, price_open, price_current,
    sl, tp, profit}`
  - pendings (order types 2..7 only, mirroring snapshot filtering):
    `{ticket, symbol, type, volume, price, sl, tp}`
- Beat detail gains `"positions": [...] | null, "pendings": [...] | null` —
  `null` means "unreadable right now", never an empty list (an empty list
  means "flat", the classic copier-disaster distinction).
- `/status` passes detail through unchanged — no router change for this
  part.
- UI (`app/admin/copier/page.tsx`): a **Positions** button on each node row
  (with a live count when known) toggles an expanded row underneath showing
  a positions table + pendings table, fed by the existing 3 s
  `useCopierStatus` polling. When the component heartbeat is stale, show a
  "daemon down — data as of <last_beat>" note instead of pretending the
  data is live.

### B. Continuous missed detection

New pure function in `reconcile.py`:

```
scan_missed(db, snap, all_child_ids, enabled_child_ids,
            eligible_tickets=None) -> None
```

Per ENABLED child, for each master position ticket in `snap.positions`:
- Skip if the child has a LIVE (`state="open"`) row of kind `position` OR
  kind `pending` for that ticket. The pending exemption also fixes a real
  pre-existing bug: a resting child pending (designed lag state since the
  forced market entry was removed) would otherwise be flagged missed, and
  the missed row would later collide with `_rekey_filled_pending` when the
  pending fills (the belt-and-suspenders path would close the pending row
  and strand the live position).
- Skip if `eligible_tickets` is given and the ticket is not in it (age
  gate, see below). `None` = every ticket is eligible (startup semantics).
- Existing `kind="position"` row in state `closed` → flip to `missed`,
  refresh `parent_volume` (owner decision: full divergence). State
  `missed` → just refresh `parent_volume` (master may have partially
  closed). State `orphan` → leave untouched (owned by the orphan flow /
  close_orphans; flipping could fight it).
- No row at all → insert `state="missed"` with symbol + parent_volume.

Cleanup, for ALL children (incl. disabled): any `state="missed"` row whose
`parent_ticket` is gone from `snap.positions` → `state="closed"`.

Call sites:
1. `reconcile_children` (startup / re-arm, unchanged orphan logic) calls
   `scan_missed(..., eligible_tickets=None)` — at that moment the child
   queues are flushed/idle so there are no in-flight opens; age 0 is
   correct and matches today's behaviour.
2. `watch_step` runs it periodically every `MISSED_SCAN_S = 30.0` on the
   fresh snapshot it just diffed (watcher-half only — armed node with
   children).

Age gate for the periodic pass: an in-flight `position_opened` event (master
opened seconds ago, child hasn't applied yet) must not create a missed row —
that row would block `_handle_open`... except the flip logic in C makes it
copy anyway; still, we do not want transient noise rows. Broker server time
is unreliable (UTC+2/3 offsets), so age is tracked as **first-seen
monotonic**: `NodeState.missed_first_seen: dict[ticket, monotonic]` —
tickets present in the snapshot are recorded on first sight, pruned when
gone; `eligible_tickets = {t: seen ≥ MISSED_MIN_AGE_S (60 s)}`. Restart
resets the dict — harmless, the startup reconcile already ran with age 0.

### C. `copy_missed` command

Executed by the **parent** node process — it owns the authoritative live
master data and the queues to its children. Flow:

- Router: no new endpoint — the existing generic
  `POST /admin/copier/command` carries
  `{cmd: "copy_missed", args: {node_id: <parent id>, child_id: <child id>}}`
  (`child_id` optional → all children). The frontend resolves the parent
  from the tree.
- `process_commands(mt5, db, node, child_queues=None)` gains the
  `child_queues` param (run_node passes its own dict; leaves pass `{}`) and
  dispatches `copy_missed`.
- `copy_missed(mt5, db, node, child_queues, child_id=None) -> dict`:
  - Guards: global `CopierControl.armed` AND `node.enabled` (else
    `{"error": ...}` — matches "copying needs BOTH armed and enabled";
    without the guard the synthetic events would be either silently
    discarded by the child's drain gate or, worse for a disabled parent,
    actually applied even though the tree shows it idle).
  - `snapshot_from_mt5(mt5, node.login)` — `None` → `{"error": "terminal
    not readable"}` (login guard: never copy from a terminal a human
    re-logged into another account).
  - Targets: this node's children, `enabled` only, intersected with
    `child_id` when given; children without a wired queue are counted as
    skipped (supervisor respawn window).
  - For each `state="missed"` row of a target child: ticket still in
    `snap.positions` → synthesize
    `Event("position_opened", ticket, symbol, {type, volume, sl, tp,
    price_open, master_contract})` with FRESH terminal data (contract from
    `symbol_info`, `None`-guarded like `watch_step`'s enrichment), `put()`
    it on THAT child's queue only, log `copy_missed_emit`; ticket gone →
    row `state="closed"` (cleanup), counted.
  - Returns `{"enqueued": n, "cleaned": n, "skipped": n}`. The command
    completes when events are enqueued; fills show up via the normal
    copy_open/copy_failed log + the missed rows flipping out of the panel.
- Child side — `_handle_open` change: an existing row with
  `state="missed"` no longer short-circuits. The copy proceeds through the
  normal path (volume sizing, symbol map, normalize SL/TP distances off
  `price_open`, retries) and on success the MISSED ROW ITSELF is updated in
  place (`node_ticket`, `node_volume`, `state="open"`, refreshed
  `parent_volume`) — never a second insert (`uq_copier_posmap`). On failure
  the row stays `missed`: visible, fixable (e.g. add the symbol mapping),
  retryable. Any other existing state still logs `duplicate_open_skipped`.

Double-click safety: two queued `copy_missed` commands both synthesize
before the child drains → the child applies the first (row → `open`), the
second event hits the normal duplicate guard. Single executor process per
node — no intra-node concurrency.

### D. Router + frontend

- `/status`: missed entries gain `parent_volume` and `created_at` (display
  only; no schema change — both already exist on the row).
- `queries.ts`: `CopierLivePosition` / `CopierLivePending` interfaces;
  `CopierComponentDetail` gains `positions?/pendings?`; missed row type
  gains `parent_volume/created_at`.
- `page.tsx`:
  - Node rows: Positions toggle (A).
  - Missed section relabelled **"Missed — on master, absent on node"**,
    grouped per child; each entry enriched with direction/volume/price by
    looking the ticket up in the PARENT node's heartbeat positions (tree
    gives the parent; enrichment degrades to "—" when the daemon is down).
  - Per child: **"Copy N missed → <child>"** button — `confirm()`, then
    POST the command and poll `GET /command/{id}` (same pattern as
    Test/Resync), result text inline. Disabled while DISARMED with a title
    hint ("Arm the copier first").

## Not in scope

- Missed detection for master pendings.
- Orphan-flow changes (periodic orphaning would race in-flight closes; it
  stays startup-only).
- Auto-copy of missed trades without an explicit button press.

## Tests

- `test_copier_reconcile.py`: scan_missed — creates missed for never-copied
  ticket; reflags `closed` → `missed` and refreshes volume; leaves `orphan`
  untouched; exempts tickets with a live pending row; age gate excludes
  young tickets and includes old ones; cleanup flips missed → closed when
  the master ticket is gone (incl. disabled children); disabled children
  get no new missed rows. Existing reconcile tests must stay green
  (behaviour at startup unchanged apart from cleanup).
- `test_copier_executor.py`: `_handle_open` with a missed row copies and
  updates the row in place (no duplicate row, magic/comment intact);
  failure keeps the row missed; `copy_missed` — enqueues fresh-data events
  per target child only, cleans dead tickets, respects disarmed /
  parent-disabled / disabled-child / `child_id` filter / missing queue,
  login-guard returns error; `process_commands` dispatches copy_missed with
  queues.
- `test_copier_node.py`: beat detail carries positions/pendings (and `null`
  when unreadable / wrong login); watch_step triggers the periodic scan on
  the 30 s timer with the 60 s first-seen gate; first_seen pruned.
- `test_copier_router.py`: `/status` missed entries include
  `parent_volume`.
- Frontend: `tsc` + `eslint` (no dedicated copier page unit tests exist).

## Ops

- No migration. Restart the copier daemon (`copier.bat`) after deploy;
  backend restart picks up the router change. Local stand: F:\mt5_copier
  terminals (ACG master + FundedNext slave) can verify end-to-end.
