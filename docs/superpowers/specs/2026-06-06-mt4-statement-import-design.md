# MT4 Statement Import — Design

**Date:** 2026-06-06
**Status:** Approved (pending spec review)

## Problem

Users have MetaTrader 4 account statements (and MT4-format statements produced by
forex simulators such as Soft4FX — byte-identical format) that they want to import
into the journal, both **when adding an account** and from the **trades import modal**.

The importer already accepts `.htm/.html` and routes them through `_rows_from_html`,
but the downstream parsing is **MT5-only** and silently drops every MT4 row. Concrete
mismatches (verified against a real sample, `Statement.htm`, account `61335902 - simulation`,
XAUUSD):

- MT4 header uses **`Item`** for the instrument; `_map_headers` only knows `Symbol` →
  `symbol` never maps → `_parse_positions_format` skips every row (`if not symbol: continue`).
- MT4 uses **`Size`** for volume; map only knows `Volume` → `lots` never maps.
- MT4 has **two columns both labelled `Price`** (open + close). `_map_headers` dedups
  keys, so the second `Price` is discarded → close price unreachable by name.
- MT4 crams **Closed Transactions / Open Trades / Working Orders / Summary** into one
  `<table>`, interleaved with a `balance` (initial-deposit) row, `[tp]/[sl]` annotation
  sub-rows, and totals rows — all of which would leak into the positions parser as junk.

Net effect: an MT4 statement currently bounces with `400 "Не найдено сделок"`.

## Scope

**In scope:** MT4 **HTML** statement (`.htm`/`.html`), **Closed Transactions** section only.

**Out of scope (decided):**
- Open Trades and Working Orders sections — skipped, but **counted** and reported back
  (`skipped` in the response) so nothing is dropped silently. Rationale: a static
  snapshot's open/pending rows never receive a close on a manual (non-synced) account;
  importing them as `open` would leave them open forever and pollute analytics.
- MT4 **XML** (SpreadsheetML) export — may be added later; not now.
- Changes to MT5 import behaviour.

## Approach

**Dedicated MT4 parser**, fingerprint-detected, wired as an early branch in
`import_csv` — mirroring the existing special-cased `_parse_ctrader_statement` and
`_parse_xlsx_mt5` paths.

*Rejected alternative:* extending `_map_headers` + `_parse_positions_format` with MT4
header aliases. The dual-`Price` header collision cannot be resolved by name, and the
single-table section interleaving would require positional logic anyway — so it ends up
being a dedicated parser regardless, while risking MT5 regressions. Not worth it.

## Components

### 1. `_is_mt4_statement(content: bytes) -> bool`  (backend/routers/trades.py)

Fingerprint on the decoded HTML text:
- `MetaQuotes` present (the `<meta name="generator">` tag), AND
- `Closed Transactions` section marker present, AND
- header markers `Item` and (`S / L` or `T / P`) present.

These markers are identical for real MT4 terminals and simulator exports, so both are
covered. Must be specific enough not to false-positive on MT5 HTML reports (which use
`Symbol`/`Volume` and `Positions`/`Deals` section names, not `Item`/`Closed Transactions`).

### 2. `_parse_mt4_statement(content: bytes, account_id: int) -> tuple[list[dict], int]`

Returns `(trades, skipped)`.

- Reuse `_rows_from_html(content)` → list of cell-lists (one `<td>` = one cell; colspan
  is **not** expanded, which helps us — annotation sub-rows stay short).
- Locate the `Closed Transactions:` section-title row, then the column-header row that
  follows it. Resolve column indices from that header; resolve the **two `Price`**
  columns positionally — 1st `Price` = open, 2nd `Price` = close.
- A row is a closed trade **iff** it has ≥14 cells **and** its `Type` cell ∈ {`buy`,`sell`}.
  This filter drops, automatically:
  - the `balance` row (initial deposit, `Type=balance`, ~5 cells),
  - `[tp]/[sl]` annotation sub-rows (colspan → ~3 cells),
  - the section totals row,
  - everything from `Open Trades:` / `Working Orders:` onward.
- `skipped` = count of rows in the Open Trades + Working Orders sections (data rows that
  look like positions/orders but fall outside Closed Transactions).
- Field mapping per trade dict:

  | MT4 column          | Trade field      | Notes |
  |---------------------|------------------|-------|
  | `Ticket`            | `mt4_ticket`     | int; dedup key — **own column**, NOT `mt5_ticket` (see note) |
  | `Item`              | `symbol`         | `.upper()` — MT4 emits `xauusd` |
  | `Type`              | `direction`      | `buy`/`sell` → `TradeDirection` |
  | `Size`              | `lots`           | `_parse_float` (strips space thousands-sep) |
  | `Price` (1st)       | `entry_price`    | open price |
  | `Price` (2nd)       | `exit_price`     | close price |
  | `S / L`             | `stop_loss`      | None if 0 |
  | `T / P`             | `take_profit`    | None if 0 |
  | `Open Time`         | `open_time`      | `_parse_mt5_date` (`YYYY.MM.DD HH:MM:SS`) |
  | `Close Time`        | `close_time`     | `_parse_mt5_date` |
  | `Commission`(+`Taxes`)| `commission`   | fold non-zero Taxes into commission |
  | `Swap`              | `swap`           | |
  | `Profit`            | `profit_loss`    | the trade P/L column (net of comm/swap is tracked separately) |
  | —                   | `status`         | `TradeStatus.closed` |
  | —                   | `source`         | `"import"` |

  Timestamps are stored as UTC wall-clock via `_parse_mt5_date` (`tzinfo=utc`), matching
  the existing MT5-HTML behaviour (account `timezone` governs display). MT4 server time is
  not normalized — consistent with the current MT5 path; out of scope to change here.

### 3. Wiring in `import_csv`  (backend/routers/trades.py)

Add an early branch (alongside the cTrader/xlsx special cases, before the generic
HTML/XML/CSV header-detection path):

```
if _is_mt4_statement(content):
    trades, skipped = _parse_mt4_statement(content, account_id)
    # drop rows missing a NOT NULL field (mirror the generic MT5 path) -> 400 if none
    # set user_id, currency, source, session on each
    # upsert dedup by ["user_id", "mt4_ticket"]  (re-import of same file → 0 new)
    # db.commit()
    return {"ok": True, "imported": inserted, "total": len(trades), "skipped": skipped}
```

Dedup uses the **dedicated `mt4_ticket` column** (composite unique `(user_id, mt4_ticket)`),
mirroring the per-broker dedup-column pattern, so re-importing the same statement inserts 0
new rows and refreshes mutable close fields.

**Dedup column — design change from the original spec (driven by review).** The first draft
reused `mt5_ticket`. That is unsafe: MT4 and MT5 ticket spaces overlap (both start from small
sequential integers), and the constraint is `(user_id, mt5_ticket)` — so a user importing both
an MT5 account and an MT4 statement could have MT4 ticket #2 silently collide with MT5 ticket
#2 and overwrite it. Fix: a new `mt4_ticket BigInteger` column + `UniqueConstraint(user_id,
mt4_ticket)`, matching how every other broker gets its own dedup column (`bybit_order_id`,
`binance_trade_id`, `ctrader_deal_id`, …). Added to `models.py`, the `_trade_cols` migration
list, and the composite-unique-index list in `main.py`.

### 3a. Shared `_parse_float` — NBSP thousands separator (review fix)

MetaTrader statements often render the thousands separator as `&nbsp;` (`1&nbsp;062.60`),
which `html.parser` decodes to `\xa0`. `_parse_float` previously stripped ASCII space only,
so such numbers parsed to `None`. Now it strips `\xa0` as well (cTrader's number parser already
did this). Shared helper — benefits all import parsers; strictly additive.

### 4. Frontend — Add Account  (frontend/app/dashboard/accounts/page.tsx)

- Widen the file picker `accept` at line 1039 from `.csv,.xlsx,.xls` to
  `.csv,.xlsx,.xls,.html,.htm,.xml` (align with the trades modal).
- Update the upload-zone label / helper text to mention HTML statements.
- No flow changes: create-account → immediate `POST /trades/import-csv` → fallback to
  manual mapper on 400 already exists and works once the backend recognizes MT4.

### 5. Frontend — Trades import modal  (frontend/app/dashboard/trades/page.tsx)

- Already accepts `.html/.htm` and POSTs to `import-csv`; no logic change.
- Update format-help text to mention MT4; add RU/EN i18n keys for any new strings.

## Data flow

```
file (.htm) ─▶ import_csv ─▶ _is_mt4_statement? ─yes─▶ _parse_mt4_statement
                                                          │ (Closed only; skip rest)
                                                          ▼
                                       upsert dedup on (user_id, mt5_ticket)
                                                          ▼
                                   {ok, imported, total, skipped} ─▶ UI toast
```

Account-creation path is the same endpoint with `account_id` of the just-created manual
account.

## Error handling

- Malformed / unrecognized file → existing generic path still raises
  `400 "Не удалось распознать заголовки"`; account-creation flow falls back to manual mapper.
- `_is_mt4_statement` must be conservative (all markers required) to avoid hijacking MT5
  HTML reports.
- Rows missing any NOT-NULL field (`symbol`, `direction`, `entry_price`, `lots`,
  `open_time`) are dropped defensively (same guard as the generic path) so a partial/odd
  row can't 500 the insert.
- Plan import limits (`enforce_import_limits`) applied as in other paths.

## Testing (focused)

New backend pytest (extend `backend/tests/test_binance_import.py` or new
`test_mt4_import.py`), using the real `Statement.htm` content as a fixture:

- imports exactly **20** closed trades; `total == 20`.
- `symbol == "XAUUSD"` (uppercased) for all.
- spot-checks: ticket 2 = sell, entry 3365.275, exit 3340.096, profit 302.15;
  ticket 18 = buy, profit 1304.12; ticket 15 = buy, lots 1.00.
- `commission`/`swap` parsed separately; `profit_loss` = Profit column.
- `balance` row, `[tp]/[sl]` sub-rows, and Summary totals are **not** imported.
- Open Trades / Working Orders skipped; `skipped` reflects the 1 working order (ticket 23).
- re-import of same file → `imported == 0` (dedup on `mt5_ticket`).
- `_is_mt4_statement` returns False for an MT5 HTML report sample (no MT5 regression).

## Known limitations / follow-ups

- **English-language statements only.** `_is_mt4_statement` and the section detector key off
  English markers (`Closed Transactions`, `Item`, `S / L`, …). A localized MT4 terminal exports
  localized headers (e.g. Russian), which would fail detection and fall through to the generic
  parser → a clean `400`, not a crash. Adding locale support needs the exact localized header
  strings (don't guess) — gather a real RU/other sample first. Flagged by review; deferred
  pending a decision + sample.
- MT4 XML (SpreadsheetML) export.
- Importing Open Trades / Working Orders.
- Normalizing MT4 broker-server time to the account timezone (shared with MT5 path).
- Numeric range validation (lots > 0, price > 0) is delegated to the data source, consistent
  with the other import parsers (MT5/Binance/Bybit do not range-check either); the required-field
  filter prevents NOT-NULL crashes.
