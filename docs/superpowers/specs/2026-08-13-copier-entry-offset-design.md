# Copier: per-edge entry offset — design

Date: 2026-08-13
Status: approved (design walked through with the admin; "зеркальная" semantics
and node+symbol storage chosen explicitly)

## Problem

Spread differs across brokers, so a master's pending entry sometimes never
fills on a child node. Example: master sell limit on gold at 4010.00 — the
master's bid touches 4010.00 and fills, but the child broker's bid (wider
spread, lower basis) peaks at 4009.85 and the child's copy keeps resting.
The admin wants a manual per-edge knob: shift the child's entry by N price
units so the copy fills when the master does.

## Decision summary

- **Storage**: new column `entry_offset` (Float, NOT NULL, server_default "0")
  on `copier_symbol_map` — per (node, parent_symbol) edge, next to
  `normalize_price`. A price-unit value is inherently symbol-scaled ($0.20 on
  gold ≠ 0.20 on EURUSD), so it cannot live on the node. Auto-created rows
  (suffix auto-detection) get 0.
- **Semantics — mirror**: one number X = "how much easier to enter".
  Buy pendings: `price + X`; sell pendings: `price − X`. Side from the MT5
  pending type enum: even = buy (2, 4, 6), odd = sell (3, 5, 7). Negative X
  allowed (entry harder — child spread narrower than master's).
- **Applied in the executor only**, on the child side of the edge:
  - `_handle_pending_placed` and `_handle_pending_modified`: entry `price`
    shifts; for stop-limit orders `stoplimit` shifts by the same amount.
  - SL/TP are NOT shifted (see below).
  - Market copies (`position_opened`, `copy_missed`) untouched — master
    entered at market, child enters at market, there is no entry to move.
  - Additive with the normalize offset when both are configured on the edge
    (both are additive shifts; order is immaterial).
- **Fat-finger guard** (executor): |X| > `MAX_NORM_OFFSET_FRAC` (2%) of the
  master price → skip the copy, `log_event("copy_failed", ...)`,
  `notify_admin`. A misconfigured magnitude surfaces immediately instead of
  placing a wild order.
- **Plumbing**: `resolve_symbol_flag` returns
  `(local_symbol, normalize_price, entry_offset)` instead of a 2-tuple; all
  four executor call sites update (open/modify ignore the offset).
- **API**: `CopierSymbolMapIn.entry_offset: float = 0` (finite —
  `allow_inf_nan=False`, `ge=-1e6, le=1e6`); `GET /admin/copier/symbol-map`
  returns it; the upsert writes it.
- **UI** (SymbolMapEditor on the admin copier page): numeric "entry offset"
  field in the add-mapping form + an inline editable number input on each
  existing row (saved on Enter/blur via the same upsert; marks the row
  manual, same as the normalize toggle). Tuning is iterative — re-typing
  node+symbols per adjustment would be hostile.
- **Logging**: `copy_pending` / `copy_pending_modify` log rows include the
  applied SIGNED shift as `entry_shift` in the request JSON (deliberately not
  the column name: stored X is unsigned-semantic — 0.2 shifts a sell by
  −0.2), like `normalize_offset`.

## Why the sign flips by side (spread compensation, all pending types)

Sell orders — limit AND stop — trigger on the bid; a child broker with a
wider spread has its bid sitting lower, so sell prices shift down (−X) to
trigger at the same market moment as the master. Buy orders trigger on the
ask, which sits higher on the wider-spread child — buy prices shift up (+X).
The sign depends only on side, never on limit-vs-stop, which is exactly the
"mirror" semantics: for limits it means "fills when the master fills", for
stops "does not trigger before the master's does".

## Why SL/TP stay untouched

When the master's SL/TP fires the master position closes, the copier emits
`position_closed`, and the child closes at market — the child's own SL/TP
only matter as backup protection when the daemon is down, where a ±0.20
shift is immaterial. Keeping master levels verbatim (or normalize-translated
where that flag is on) preserves the stated risk levels.

## Migration

One Alembic autogen revision: add `entry_offset` Float NOT NULL
server_default "0" to `copier_symbol_map`. No backfill.

## Testing

- Executor: buy vs sell sign; stop-limit shifts both prices; modify path;
  X = 0 → request identical to today's (bit-for-bit); offset + normalize
  combined additive; 2% guard skips + logs + notifies; market open
  unaffected by a configured offset.
- Symbols: 3-tuple returns; auto-created row defaults to 0.
- Router: upsert round-trips `entry_offset`; list returns it; invalid
  (inf/nan/out-of-range) rejected.

## Out of scope

- Auto-compensation from live spread difference (possible future replacement
  for the manual knob).
- Separate offsets per direction.
- Offsets on market copies or SL/TP.
- Retro-adjusting resting copies: changing X re-prices an already-resting
  child pending only when the master next touches the order (offset applies
  on placed/modified events only) — by design, not a bug.
