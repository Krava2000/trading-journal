# Cascade Multi-Master Copier ("chains") — Design Spec

- **Date:** 2026-07-12
- **Status:** Approved design (revised after Fable design review 2026-07-12), pending implementation plan
- **Feature flag:** `COPIER_ENABLED` (unchanged; daemon exits immediately when unset)
- **Supersedes the topology of:** `docs/superpowers/specs/2026-07-09-trade-copier-design.md`
  (single master → flat slaves). The event/copy semantics, symbol mapping,
  volume math, debouncing, None-guards and terminal infrastructure of that spec
  are **carried over**; the master/slave shape becomes a tree, and a handful of
  functions that secretly assumed a single master/flat-slaves layout must change
  (see §6.1 C1 and §11).

## 1. Goal

Generalise the admin copier from **one master → N flat slaves** to a **tree of
accounts** ("chains"), where an account can be both a slave (of its parent) and
a master (of its own children). A trade cascades down the tree.

Concrete target topology (the admin's stated case):

```
A  (root master)
└─ B  (slave of A  +  master of C, D, G)
   ├─ C
   ├─ D
   └─ G
```

Required behaviour:

- A trade the admin makes on **A** reaches **B, C, D, G** (it copies A→B, then
  cascades B→C/D/G).
- A change the admin makes **by hand on B** (open / modify SL·TP / partial /
  close / pending) reaches **C, D, G** — but **never** flows up to A.
- Node B is a **full master** to its children: C/D/G mirror the **entire state
  of B** (whatever is open on B — both trades relayed in from A and B's own
  manual trades). Explicit user choice ("Всё на счёте C").

Everything else about the copier (admin-only, monitoring page, per-node risk %,
symbol mapping, no trade entry via UI, hedging-only, no backfill) is unchanged
from the 2026-07-09 spec.

## 2. Non-goals (v1 of the cascade)

- **No fan-in.** Each account has **exactly one** upstream master (one
  `parent_id`). An account cannot copy from two masters at once. This is a graph
  invariant, not just a UI restriction — it removes all "whose action wins on
  this terminal" conflicts and keeps a node's terminal single-writer.
- **No cycles.** A → B → A (or any longer loop) is rejected at config time. A
  single-parent graph is not automatically acyclic, so cycle detection is still
  required (§6.2).
- **No upward or sideways propagation.** Events travel parent → child only. B's
  changes never reach A; siblings never see each other.
- **No cross-machine copying, MT5 only, hedging only, no backfill, no external
  alerts.** Inherited verbatim from the 2026-07-09 spec.
- **No change to the per-event copy handlers.** Open/modify/partial/close/pending
  handling, symbol resolution, and volume math are reused as-is; this spec
  changes *who copies whom*, *how the processes are wired*, and the small set of
  functions that assumed a single-master/flat-slave world (§11).

## 3. Resolved decisions

| Question | Decision |
|---|---|
| Graph shape | **Tree / forest.** Each node has ≤1 parent (`parent_id`), any number of children. No fan-in. |
| Cycles | **Forbidden**, checked at config write time by walking the parent chain (including the self-parent case). |
| Intermediate node semantics | **Full master.** A node's children mirror its *entire* terminal state (relayed-in + own manual trades). The watcher-half does not distinguish origin. |
| Process model | **One process per node** (`run_node`), bound to that node's one terminal. Intermediate nodes run the watcher-half **and** executor-half against the same terminal in one loop, with the blocking-op guard in §6.1. |
| Inter-process transport | **In-memory `mp.Queue`, per edge** (unchanged mechanism, generalised to "each parent → its children"). Backend ↔ daemon still Postgres-only. |
| `enabled` semantics | Per node, **gates whichever halves the node has**: a disabled node neither applies incoming events nor emits to its children (freezes the subtree from that node down). See I2 / §6.1. |
| Global kill switch | **New singleton `CopierControl.armed` flag.** When disarmed, every node freezes (no apply, no emit) — this replaces the old "disable the master" global stop that the per-node model loses. |
| Password per node | One `password` column, meaning derived from `parent_id IS NULL` (root = investor/read-only recommended, non-root = trade). **Structural guarantee:** the root has no executor-half, so the copier never sends an order on a root regardless of its password. The connect-time capability check is therefore an **advisory** (REVISED during local testing — the probe reads `account_info().trade_allowed`, an account-level flag that false-positives on a tradeable account under a legit investor login, so a hard block wrongly refused valid roots), not a refuse-to-run. |
| Identity uniqueness | Carried forward per node (I3): no two nodes may share `terminal_path` or `login+server`; a node's `login+server` must differ from its parent's (and any ancestor's). |
| Risk % | Relative to the **direct** parent; compounds multiplicatively down the chain, **computed from each hop's actual snapped/clamped fill** (self-consistent with "children mirror the parent's real state"). Per-hop volume-step snapping and `volume_min` clamping cause drift from the naive product and can over-risk deep leaves — surfaced, see I8 / §7. |
| Depth | Arbitrary; no hard cap (YAGNI). Latency is additive per hop (~0.6 s/level, see M10), not correctness-affecting. |
| Data model | **Replace** `CopierMaster`(singleton) + `CopierSlave`(flat) with a single self-referential `CopierNode`; child tables gain `node_id`/`parent_ticket` keys. |
| Delete a node with children | **Blocked** with a clear error ("reparent or delete child accounts first") — never silently orphan a subtree. Deleting a leaf also drops its `node_<id>` status row and triggers the parent's respawn (M13). |
| RAM cost | Same as the flat model: **one terminal per account**. A 5-account tree = 5 terminals, identical to 1-master-4-slaves. No extra cost beyond the already-planned 16 GB upgrade. |

## 4. Why the node model (not the alternatives)

The central constraint is unchanged: **the MetaTrader5 Python package binds one
terminal per process.** An intermediate node's terminal must be both *read* (as
a master, to mirror to its children) and *written* (as a slave, to receive its
parent's trades).

- **Chosen — unified node process.** One process per account owns that account's
  one terminal and runs both halves. One terminal per account → RAM-minimal,
  arbitrary depth for free, and most of the existing daemon (diff, volume,
  debounce, symbols, terminal, None-guards, staleness, and — after a mechanical
  rename — `reconcile_slave_positions`) reused. Cost: merge watcher+executor into
  one loop, re-scope the master-side `reconcile` (§6.1 C1), new data model,
  migrate the live prod config. **Verified reusable:** `diff`, `volume`,
  `debounce`, `events`, `symbols`, `reconcile_slave_positions` do not assume a
  singleton master. **Verified NOT reusable as-is:** the master-side `reconcile`
  in `watcher.py` (global query — see §6.1 C1).
- **Rejected — independent per-edge copiers (two terminals per intermediate
  node).** Keep today's engine and run several instances; B registered twice
  (slave on a trade terminal, master on a second investor terminal, both logged
  into the same account). Avoids the code merge but needs **two terminals per
  intermediate node** → RAM doubles per chain level, plus dual-login fragility
  and read-lag. Dealbreaker on a RAM-constrained VPS.
- **Rejected — flatten the tree.** Make A the direct master of B, C, D, G. Loses
  the core requirement (B's *own* manual trades must reach C/D/G) and/or
  reintroduces fan-in and double-copying. Does not satisfy the goal.

## 5. Data model

Replace the two config tables with one self-referential table. The current prod
config (1 master + a few slaves) is a strict special case: root + one level of
children.

### 5.1 `CopierNode` (replaces `CopierMaster` + `CopierSlave`)

| Column | Type | Notes |
|---|---|---|
| `id` | PK | |
| `parent_id` | FK → `copier_nodes.id`, nullable | **NULL = root.** `ondelete` is **not** CASCADE — deleting a node with children is blocked in the router (§6.2). |
| `name` | String | every node has one (master previously had none) |
| `terminal_path` | String | portable terminal exe; unique across nodes (§6.2) |
| `login` | BigInteger | |
| `server` | String | `login+server` unique across nodes, differs from ancestors (§6.2) |
| `password` | EncryptedString | investor for root, trade for non-root; **capability-verified at connect** (§6.2 I5) |
| `risk_pct` | Integer, default 100 | relative to direct parent; ignored for root |
| `deviation_points` | Integer, default 20 | non-root only |
| `enabled` | Boolean, default false | gates both halves of this node (§6.1 I2) |
| `auto_close_orphans` | Boolean, default false | **per-node now.** Stays default-false and is only safe once the C1 reconcile re-scoping lands, since it acts on orphan rows (§11 N16). |
| `margin_mode` | String, nullable | filled at connect; netting blocks copying |
| `created_at`, `updated_at` | timestamps | |

### 5.2 `CopierControl` (new — global kill switch)

Singleton (`id=1`), `armed` Boolean (default false). When `armed=false` the
whole daemon freezes: every node's executor-half applies nothing and every
watcher-half emits nothing. Replaces the global-stop capability the flat model
got from `master.enabled` (I2). The supervisor and nodes read it each config
refresh.

### 5.3 Re-keyed child tables

Renamed for clarity since the model is being rewritten anyway:

- **`CopierSymbolMap`** — `slave_id → node_id`, `master_symbol → parent_symbol`.
  Each non-root node maps *its parent's* symbols to its own broker's symbols.
  Unique `(node_id, parent_symbol)`.
- **`CopierPositionMap`** — `slave_id → node_id`, `master_ticket → parent_ticket`,
  `slave_ticket → node_ticket`. Each non-root node keeps its own mirror memory
  **relative to its parent**. Unique `(node_id, parent_ticket, kind)`; `state`
  values (open / closed / orphan / missed) unchanged. FK on `node_id` stays
  `ondelete=CASCADE` (deleting a node removes its own mirror rows — distinct from
  the parent-child delete guard).
- **`CopierLog`** — add `node_id` (the node that acted); `master_ticket` becomes
  `parent_ticket`. Because a node's watcher-half **and** executor-half now both
  log under the same `node_id`, "observed" vs "applied" can no longer be told
  apart by `node_id` alone — the UI and `/status` must disambiguate by event kind
  (M12). Root watcher "observe" entries (previously `slave_id=NULL`) are
  attributed to the root's `node_id`.
- **`CopierStatus`** — heartbeat component string becomes `node_<id>` (plus
  `supervisor`). Same staleness / `daemon_alive` logic already built.
- **`CopierCommand`** — unchanged shape; `args` reference `node_id`
  (`resync_node`, `close_orphans`, `test_connection`).

## 6. Architecture

### 6.1 Process & queue model

**One process per node**, `run_node`, bound to that node's terminal. The
supervisor builds the tree from `CopierNode`, creates **one inbound `mp.Queue`
per node**, and wires edges: a node's process is handed its own inbound queue
(as consumer) and a `{child_id: child_inbound_queue}` dict (as producer).

```
run_node(node_id, inbound_queue_or_None, {child_id: queue}, stop_event):
    ensure_ready(mt5, ...)                 # investor pw if root else trade pw
    verify credential capability           # root: cannot trade; non-root: can (I5)
    if non-root and netting: drain-and-discard forever   # unchanged
    if non-root: reconcile_slave_positions(...)   # STARTUP slave-side reconcile (M9)
    if inbound_queue: flush inbound_queue         # drop events queued while down — no stale replay (I7)
    loop until stop_event:
        armed = CopierControl.armed and node.enabled          # global + per-node gate (I2)
        # executor-half (only if node has a parent): ALWAYS drain so the queue
        # cannot grow unbounded; apply only when armed, else discard — same as
        # today's `queue.get` then `if not enabled: continue` (executor.py:774)
        if inbound: drain NON-BLOCKING, bounded batch → handle_event(...) if armed else discard   # M10
        # watcher-half (only if node has children)
        if armed: poll_cycle(own terminal) → diff vs prev → fan-out to child queues + log
        else:     prev = None (re-arm goes through reconcile, never replays); emit nothing   # matches disable today
        # periodic (every ~30s)
        if node has parent:   reconcile_slave_positions(node)              # own vs parent memory (cleanup, ungated)
        if node has children and armed: reconcile(node, snapshot, enabled_children)  # RE-SCOPED, see C1
        housekeeping: expire_all, process_commands, beat("node_<id>")   # EVERY cycle (I6)
        sleep 0.3s
```

Role by tree position: **Root (A)** = watcher-half only, investor pw, read-only,
never trades. **Leaf (C/D/G)** = executor-half only, trade pw. **Intermediate
(B)** = both halves, same terminal, one process, trade pw.

The cascade is emergent and **self-correcting**: B's executor-half applies A's
event to B's terminal; on the next cycle B's watcher-half diffs B's terminal and
fans out to C/D/G. Because `state.prev` only advances on a clean poll, a
transient read failure never loses a cascade event. ~0.6 s per hop (M10).

**Critical — C1: the master-side `reconcile` must be re-scoped, it is NOT reused
unchanged.** Today `reconcile` (`watcher.py:52`) queries **all** `state="open"`
position-map rows globally and orphans any whose ticket is absent from the single
terminal snapshot; the "missed" branch uses **all** enabled slaves
(`watcher.py:106`). In a multi-node daemon, node B's watcher-half snapshot is
B's terminal, but the global query also returns **B's own** rows
(`node_id=B, parent_ticket=A_ticket`), whose parent tickets are A's — absent from
B's snapshot → every one flipped to `orphan` → eligible for `close_orphans` →
**live positions on B (and, by cascade, C/D/G) get closed. Money loss.** The
node-model `reconcile` MUST filter `CopierPositionMap` to `node_id IN (this
node's direct children)` and take `enabled_child_ids`, never the global set. The
already-scoped `reconcile_slave_positions` (`executor.py:601`) is fine after the
rename.

**Two real code changes vs today's executor:**
1. **Non-blocking bounded drain (M10).** Replace the current blocking
   `queue.get(timeout=0.3)` (`executor.py:771`) with a bounded batch of
   `get_nowait` so the watcher-half of the same process is not starved. Batch
   bound: a small fixed cap (e.g. 64) per cycle; debounce already collapses
   modify-storms upstream, so unbounded pile-up is unlikely, but the cap is
   explicit.
2. **Blocking-op guard (I6).** No single executor-half operation may block the
   loop anywhere near the supervisor's `STALE_AFTER_S=30`. `_handle_pending_filled`
   waits up to `FILL_SYNC_TIMEOUT_S=10.0` (`executor.py:474`) and `send_with_retry`
   sleeps across 3 attempts (`executor.py:30`) — in two separate processes today
   these overlap watching harmlessly, but merged they freeze the watcher-half and
   the heartbeat. Fill-sync must be **spread across loop cycles** (state-machine)
   or capped well below the staleness threshold, and `beat("node_<id>")` must
   refresh every cycle regardless of executor-half progress, or the supervisor's
   watchdog will `kill_terminal` mid-fill.

**Startup queue flush (I7).** On (re)start a node **drains and discards** its
inbound queue before entering the loop. The supervisor's queues persist across a
child respawn (`supervisor.py:126`), so while an intermediate node is down its
parent keeps `q.put`-ing; without a flush the node would, on recovery, replay
opens the parent has since closed — real (if transient) market exposure at stale
prices, then cascaded into the subtree. This mirrors the watcher's existing
`DISCONNECT_REARM_S` re-arm, which only guarded the *outbound* direction.

Reused unchanged: `diff.py`, `events.py`, `volume.py`, `debounce.py`,
`symbols.py`, `terminal.py`, `dblog.py`, `reconcile_slave_positions`, all
None-guards, and the supervisor's staleness watchdog.

### 6.2 Config, validation, UI

Router (`routers/copier.py`, admin-only, never imports MetaTrader5) — CRUD over
nodes with `parent_id`. **Validation on every write:**

1. `parent_id` (if set) refers to an existing node.
2. **No cycle:** walk the parent chain starting from the chosen parent; if it
   reaches the node being edited, reject. This also covers the self-parent case
   `parent_id == id` (the walk starts at self). Single-parent ≠ acyclic, so this
   check is mandatory (N15).
3. Fan-in structurally impossible (one `parent_id` column).
4. **Identity uniqueness (I3, carried from `_validate_slave_identity`/
   `_validate_master_identity`, `copier.py:46-82`):** reject a node whose
   `terminal_path` collides with any other node's, or whose `login+server`
   collides with any other node's (would double-copy the same real account), or
   whose `login+server` equals its parent's / any ancestor's (self-copy loop the
   node-id cycle check cannot see). These guards operate on **real accounts**,
   not node ids.
5. **Password capability (I5):** on connect, probe the credential — a root's must
   be verified unable to place orders (read-only source guarantee), a non-root's
   verified able. Reparenting that flips root-ness clears the verification and
   requires re-entry + re-probe before the node may be enabled.
6. **Delete guard:** deleting a node that still has children returns 4xx with a
   clear message. Deleting a leaf also removes its `node_<id>` `CopierStatus` row
   (avoid a phantom card, as `copier.py:182` does today) and triggers the
   parent's child-set-changed respawn (§6.3, M13).

New/changed endpoints: a **tree** read (nodes + edges + per-node status) for the
UI; per-node status; `resync_node`/`close_orphans` keyed by `node_id`; a global
arm/disarm toggle for `CopierControl`.

UI (`frontend/app/admin/copier/page.tsx`) — from "master card + slave list" to a
**tree view**: each node shows name/login/server, `enabled` toggle, `risk %`,
status badge (reusing the `stale` / `DAEMON DOWN` indication already built),
symbol maps; the observe/apply log split now keys off event kind, not
`slave_id`. Add-node picks a parent from existing nodes; root shows an investor-
password field, non-root a trade-password field. A prominent global
arm/disarm control replaces the old master kill switch. `lib/queries.ts` types
gain the tree shape.

### 6.3 Supervisor respawn triggers (generalised)

A node process is retired + respawned when its frozen spawn-time config goes
stale — the "multiprocessing spawn copies its args" problem the current watcher
already handles, now per node:

- its connection `(terminal_path, login, server)` changed;
- its **parent changed** (it must consume from a different inbound queue);
- its **child set changed** (its watcher-half fans out to a frozen queue set — a
  child added at runtime would otherwise never receive events).

Adding a child respawns the intermediate node; the respawn resets its watcher
`prev=None` → reconcile pass, so the intermediate's already-open positions are
recorded `missed` for the new child and **not** back-copied (consistent with the
no-backfill rule), and its executor-half is momentarily stalled during respawn
(M11). Mid-session node additions do not sync existing exposure.

## 7. Error handling & edge cases

All existing guards apply per node and are reused: None-guards (`positions_get()`
`None` ≠ "everything closed"; never mass-close on an IPC error / empty read);
netting node disabled with a heartbeat-keeping drain loop; long outage / wedged
terminal → reconcile re-arm + wedge self-heal via `ensure_ready`.

Cascade-specific:

- **Subtree isolation, both directions.** *Downward:* if B is offline/stopped,
  C/D/G receive no new events and their existing positions are **left untouched**
  (a row is orphaned only when its *parent ticket* is readable-and-absent, which
  "B's process is down" is not) — covered by the re-scoped C1 reconcile plus the
  never-close-on-silence None-guards. *Inbound:* a recovering node **flushes**
  its queued events instead of replaying them (I7, §6.1). The earlier claim that
  the existing design "fully covers" the outage case was wrong for the inbound
  direction; the startup flush closes it.
- **Cycle prevention** at config time (§6.2) — a copy loop would be catastrophic
  (infinite re-copy).
- **Risk drift / over-risk (I8).** Compounding is computed from each hop's actual
  snapped fill, so it is self-consistent but drifts from the naive product:
  `compute_slave_volume` snaps down to step and, if below `volume_min`, clamps
  **up** to `volume_min` with `clamped=True` (`volume.py:19`). Down a chain this
  can silently over-risk a leaf whose `volume_min` exceeds the compounded target,
  or collapse tiny volumes to `copy_failed`. The per-hop `clamped` flag must be
  surfaced prominently in the UI, and the node should warn when a child's
  compounded target is below its `volume_min` (guaranteed over-risk).
- **Depth:** arbitrary; only additive latency, no correctness impact.

## 8. Migration (live prod config)

Prod currently runs the raw-DDL block in `main.py` on **every** boot, not Alembic
(CLAUDE.md TRANSITION STATE), and that block must be idempotent
(`ADD COLUMN IF NOT EXISTS`-style). A `CopierMaster→node` data copy plus
`slave_id→node_id` / `master_ticket→parent_ticket` restructure is **not**
idempotent as a naive one-shot mirrored into that block — it would re-run or
error every boot (I4). Approach:

- **Structural DDL:** additive and guarded. `CREATE TABLE IF NOT EXISTS
  copier_nodes` and `copier_control`; on the child tables **add** `node_id` /
  `parent_ticket` / `parent_symbol` columns `IF NOT EXISTS` (do not rename in
  place). Old `slave_id` / `master_ticket` columns are retained through the
  transition and dropped in a later cleanup (Phase-C-style), so every boot is
  idempotent. Mirror this in both `models.py`+Alembic and the `main.py` raw block
  per the transition rule.
- **Data backfill:** a **one-shot, guarded** step (run once during the
  maintenance window with the daemon stopped — a documented migration script,
  not the every-boot block): insert the root node from `CopierMaster` and child
  nodes from `CopierSlave` (`WHERE NOT EXISTS`), preserving
  `risk_pct`/`deviation_points`/`enabled`/`margin_mode` and the passwords, then
  backfill child-table `node_id` from the old `slave_id` mapping. The root's
  password is the old `investor_password`; children's is the old `password`.
- **Prerequisite:** confirm the actual prod copier schema state first (the copier
  is deployed to prod and was live-tested, but the exact table provenance —
  raw-DDL vs `create_all` — must be checked before the restructure lands).
- **Verified during planning (resolves the Prerequisite above):** the copier
  tables (`copier_master`, `copier_slaves`, and the new `copier_nodes`/
  `copier_control`) are Alembic/`create_all`-managed, **not** in `main.py`'s
  raw-DDL block — `main.py` carries no copier DDL at all (the raw ALTER-TABLE
  block was removed repo-wide by the Phase C cutover of
  `plans/alembic_migrations.md`; schema now flows through
  `alembic upgrade head`). The cascade migration is one Alembic revision,
  `c15cade00001` (`down_revision='baebae2cc222'`), which runs the structural
  DDL (create `copier_nodes`/`copier_control`, rename + re-point the child-table
  FKs from `copier_slaves` to `copier_nodes`) and then calls the idempotent
  `migrate_to_nodes` for the data half — both applied together by
  `alembic upgrade head`. A standalone `python -m backend.copier.migrate_nodes`
  also exists for a manual prod run, but it is the **DATA half only** (safe to
  re-run; no-ops if `copier_nodes` is already populated or no legacy tables
  exist) — it does **not** create tables or rename/re-point columns, so running
  it without the Alembic revision first leaves the schema unmigrated.
- **Password capability re-check (I5):** after backfill, each node must pass the
  §6.2 connect-time capability probe before it can be enabled.

## 9. Testing

- **Reused:** the ~144 focused tests on pure functions (diff, volume, debounce,
  symbols, `reconcile_slave_positions`) stay essentially unchanged.
- **New unit tests:**
  - tree validation — cycle detection (incl. self-parent), parent-exists,
    identity-uniqueness (terminal_path / login+server / ancestor collision),
    delete-with-children guard;
  - **re-scoped `reconcile` (C1)** — a node's reconcile touches only its direct
    children's rows and never orphans its own or other subtrees' rows;
  - supervisor per-edge queue wiring — each parent fans out to exactly its
    children; respawn on parent-change / child-set-change;
  - node-loop behaviour — non-blocking bounded drain then one watcher poll
    (neither half starves), heartbeat refreshes even during a long fill-sync
    (I6), startup queue flush discards stale events (I7);
  - global kill — `CopierControl.armed=false` freezes apply + emit on every node;
  - data migration — master+slaves → node tree, child-table `node_id` backfill.
- **Live run:** on the local stand (`F:\mt5_copier`), build a 3-level chain
  A→B→C from the portable terminals and verify (a) a trade on A cascades to B
  then C, (b) a manual change on B reaches C but not A, (c) risk % compounds as
  expected and `clamped` surfaces, (d) stopping B's process then restarting it
  does **not** replay stale A-events, (e) disarming the global switch freezes
  everything.

## 10. Effort, risk, rollout

- **Effort:** medium-large, high reuse but with the C1 reconcile rewrite, the
  merged-loop blocking-op handling (I6), the global-kill + capability-probe
  additions, and the tree UI as the substantive new work.
- **Top risks:** (1) **C1** — re-scoping reconcile correctly (money-loss if
  wrong); (2) the merged node loop's blocking-op / heartbeat interaction (I6);
  (3) migrating the live prod config idempotently under the raw-DDL transition
  (I4); (4) the password-capability guarantee surviving reparents (I5).
- **RAM:** unchanged from the flat model — one terminal per account. No extra
  cost beyond the planned 16 GB upgrade.
- **Rollout:** behind `COPIER_ENABLED`; global switch **disarmed** on first
  deploy; prod schema (additive DDL) + one-shot guarded data backfill in a
  maintenance window with the daemon stopped; re-verify on the local stand first.

## 11. Review findings incorporated (Fable design review, 2026-07-12)

- **C1 (Critical) — reconcile mass-orphans other subtrees.** The master-side
  `reconcile` is a **global** query; reused as-is it would orphan and then close
  live positions across unrelated subtrees. Spec now mandates per-node
  child-scoping (§4, §6.1, §9). This was the one blocker.
- **I2 — lost global kill / ambiguous `enabled`.** Added `CopierControl.armed`
  global switch (§5.2) and defined per-node `enabled` to gate both halves (§3,
  §6.1).
- **I3 — dropped identity-uniqueness guards.** Carried forward per node (§6.2.4).
- **I4 — non-idempotent migration under the every-boot raw-DDL block.** Reworked
  to additive guarded DDL + a one-shot guarded backfill in the maintenance window
  (§8).
- **I5 — password-column collapse loses read-only-source safety + reparent
  hazard.** Kept one column but added a connect-time capability probe and
  reparent re-validation (§3, §6.2.5, §8).
- **I6 — merged loop blocks on 10 s fill-sync / retries.** Blocking-op guard:
  spread fill-sync across cycles, heartbeat every cycle (§6.1).
- **I7 — stale-event replay on respawn.** Startup queue flush (§6.1, §7).
- **I8 — risk compounding drift / `volume_min` over-risk.** Documented; surface
  `clamped` and warn on sub-`volume_min` targets (§3, §7).
- **Minor/Nit:** M9 startup slave reconcile, M10 ~0.6 s/hop + bounded drain, M11
  no-backfill on node add, M12 log attribution by event kind, M13 delete cleanup
  + parent respawn, N14 `Event.ticket` comment, N15 self-parent cycle, N16
  `auto_close_orphans` default-false gated behind C1 — all folded into §5–§7.
- **Not blockers, confirmed sound:** the one-terminal-per-process → unified
  `run_node` bet; the self-correcting "apply→re-observe→re-emit" cascade
  (`state.prev` only advances on clean poll); `diff`/`volume`/`debounce`/
  `events`/`reconcile_slave_positions` are genuinely master-agnostic; the cycle
  check is correct.
