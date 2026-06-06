# MT4 Statement Import — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Import MetaTrader 4 HTML account statements (real terminal or forex-simulator exports) into the journal — from both the trades import modal and the add-account form.

**Architecture:** A dedicated, fingerprint-detected MT4 parser added to `backend/routers/trades.py`, wired as an early branch in `import_csv` (mirroring the existing cTrader/MT5-xlsx special cases). Only the *Closed Transactions* section is imported; Open/Working rows are counted and returned as `skipped`. Frontend change is limited to widening the add-account file picker to accept HTML and updating two i18n hints.

**Tech Stack:** FastAPI, SQLAlchemy, Python stdlib `html.parser` (already used by `_rows_from_html`), pytest (SQLite test DB), Next.js/TypeScript frontend, project i18n (`lib/i18n.ts`).

**Commit policy (project-specific, overrides skill default):** Do **NOT** commit between tasks. Implement everything, run the focused tests, then make **one** commit — and only after the user explicitly approves it (per the user's standing "no auto-commit" / "batch commits" rules). The per-task "Commit" steps from the writing-plans template are intentionally omitted.

---

## File Structure

- **Modify** `backend/routers/trades.py`
  - Add `_is_mt4_statement(content: bytes) -> bool` (detector) — near `_rows_from_html`.
  - Add `_parse_mt4_statement(content: bytes, account_id: int) -> tuple[list[dict], int]` (parser) — after `_parse_positions_format`.
  - Add an MT4 branch inside `import_csv`, between the xlsx-MT5 block (ends ~line 2815) and the generic HTML branch (`if fname.endswith(".html") ...`, ~line 2817).
- **Create** `backend/tests/test_mt4_import.py` — unit + endpoint tests.
- **Modify** `frontend/app/dashboard/accounts/page.tsx` — widen `accept` (line ~1039).
- **Modify** `frontend/lib/i18n.ts` — update `accounts.importChooseFile` (RU+EN) and `trades.importHint` (RU+EN).

---

## Task 1: MT4 statement detector (`_is_mt4_statement`)

**Files:**
- Modify: `backend/routers/trades.py` (add function near `_rows_from_html`, ~line 1708)
- Test: `backend/tests/test_mt4_import.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_mt4_import.py` with the shared fixture and detector tests:

```python
import io
import pytest

from backend.routers.trades import _is_mt4_statement, _parse_mt4_statement

# A representative MT4 statement: balance row, 2 closed trades (with [tp]/[sl]
# annotation sub-rows), a closed-totals row, an empty "Open Trades" section, one
# "Working Orders" pending order (ticket 23), then "Summary".
MT4_HTML = b"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN" "http://www.w3.org/TR/html4/strict.dtd">
<html><head>
<title>Statement: 61335902 - simulation</title>
<meta name="generator" content="MetaQuotes Software Corp.">
</head><body><div align=center>
<div style="font: 20pt Times New Roman"><b>Forex Simulator - XAUUSD</b></div><br>
<table cellspacing=1 cellpadding=3 border=0>
<tr align=left><td colspan=2><b>Account: 61335902</b></td><td colspan=2><b>Currency: USD</b></td></tr>
<tr align=left><td colspan=14><b>Closed Transactions:</b></td></tr>
<tr align=center bgcolor="#C0C0C0">
<td>Ticket</td><td>Open Time</td><td>Type</td><td>Size</td><td>Item</td>
<td>Price</td><td>S / L</td><td>T / P</td><td>Close Time</td>
<td>Price</td><td>Commission</td><td>Taxes</td><td>Swap</td><td>Profit</td></tr>
<tr align=right><td title="Initial deposit">0</td><td>2025.06.03 00:00:00</td><td>balance</td><td colspan=10 align=left>Initial deposit</td><td>10 000.00</td></tr>
<tr align=right><td title="[tp]">2</td><td>2025.06.03 08:49:33</td><td>sell</td><td>0.12</td><td>xauusd</td><td>3365.275</td><td>3373.496</td><td>3340.096</td><td>2025.06.03 17:00:12</td><td>3340.096</td><td>0.00</td><td>0.00</td><td>-1.50</td><td>302.15</td></tr>
<tr align=right><td colspan=9>&nbsp;</td><td>&nbsp;</td><td colspan=3>[tp]</td></tr>
<tr align=right><td title="[sl]">3</td><td>2025.06.04 01:03:29</td><td>buy</td><td>0.08</td><td>xauusd</td><td>3355.990</td><td>3368.551</td><td>3326.681</td><td>2025.06.04 04:37:04</td><td>3368.551</td><td>-0.80</td><td>0.00</td><td>0.00</td><td>-100.49</td></tr>
<tr align=right><td colspan=9>&nbsp;</td><td>&nbsp;</td><td colspan=3>[sl]</td></tr>
<tr align=right><td colspan=10>&nbsp;</td><td>-0.80</td><td>0.00</td><td>-1.50</td><td>201.66</td></tr>
<tr align=right><td colspan=12 align=right><b>Closed P/L:</b></td><td colspan=2 align=right><b>201.66</b></td></tr>
<tr align=left><td colspan=14><b>Open Trades:</b></td></tr>
<tr align=center bgcolor="#C0C0C0"><td>Ticket</td><td>Open Time</td><td>Type</td><td>Size</td><td>Item</td><td>Price</td><td>S / L</td><td>T / P</td><td>&nbsp;</td><td>Price</td><td>Commission</td><td>Taxes</td><td>Swap</td><td>Profit</td></tr>
<tr align=right><td colspan=13 align=center>No transactions</td></tr>
<tr align=left><td colspan=14><b>Working Orders:</b></td></tr>
<tr align=center bgcolor="#C0C0C0"><td>Ticket</td><td>Open Time</td><td>Type</td><td>Size</td><td>Item</td><td>Price</td><td>S / L</td><td>T / P</td><td colspan=2>Market Price</td><td colspan=4>&nbsp;</td></tr>
<tr align=right><td>23</td><td>2025.06.12 18:18:31</td><td>buy limit</td><td>0.07</td><td>xauusd</td><td>3372.119</td><td>3354.899</td><td>3423.461</td><td>&nbsp;</td><td>3425.516</td><td colspan=4>&nbsp;</td></tr>
<tr align=left><td colspan=14><b>Summary:</b></td></tr>
<tr align=right><td colspan=2><b>Deposit/Withdrawal:</b></td><td colspan=2>10 000.00</td></tr>
</table></div></body></html>"""

# An MT5 HTML report shares the MetaQuotes generator but uses "Positions"/"Symbol"
# section/column names and has no "Closed Transactions" section.
MT5_HTML = b"""<html><head><meta name="generator" content="MetaQuotes Software Corp."></head>
<body><table>
<tr><td>Positions</td></tr>
<tr><td>Time</td><td>Position</td><td>Symbol</td><td>Type</td><td>Volume</td><td>Price</td><td>S/L</td><td>T/P</td><td>Time</td><td>Price</td><td>Commission</td><td>Swap</td><td>Profit</td></tr>
<tr><td>2025.06.03 08:49:33</td><td>2</td><td>XAUUSD</td><td>sell</td><td>0.12</td><td>3365.275</td><td>0</td><td>0</td><td>2025.06.03 17:00:12</td><td>3340.096</td><td>0</td><td>0</td><td>302.15</td></tr>
</table></body></html>"""


def test_detects_mt4_statement():
    assert _is_mt4_statement(MT4_HTML) is True


def test_does_not_detect_mt5_html():
    assert _is_mt4_statement(MT5_HTML) is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_mt4_import.py -v`
Expected: ImportError / `cannot import name '_is_mt4_statement'` (and `_parse_mt4_statement`).

- [ ] **Step 3: Implement the detector**

In `backend/routers/trades.py`, immediately after `_rows_from_html` (after line ~1707), add:

```python
def _is_mt4_statement(content: bytes) -> bool:
    """Fingerprint a MetaTrader 4 account statement (real terminal or forex
    simulator export — the formats are byte-identical).

    MT4 differs from MT5 reports: one combined table with 'Closed Transactions'
    / 'Open Trades' / 'Working Orders' sections, an 'Item' column (not 'Symbol'),
    'Size' (not 'Volume'), and two 'Price' columns. The 'Closed Transactions'
    marker is the discriminator — MT5 reports use 'Positions'/'Deals' and never
    contain it, so this stays conservative and won't hijack MT5 HTML imports.
    """
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251", errors="replace")
    low = text.lower()
    return (
        "metaquotes" in low
        and "closed transactions" in low
        and "item" in low
        and ("s / l" in low or "t / p" in low)
    )
```

- [ ] **Step 4: Run tests to verify the detector tests pass**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_mt4_import.py::test_detects_mt4_statement tests/test_mt4_import.py::test_does_not_detect_mt5_html -v`
Expected: 2 passed. (`_parse_mt4_statement` import still missing → other tests not yet written.)

---

## Task 2: MT4 statement parser (`_parse_mt4_statement`)

**Files:**
- Modify: `backend/routers/trades.py` (add after `_parse_positions_format`, ~line 1852)
- Test: `backend/tests/test_mt4_import.py`

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_mt4_import.py`:

```python
def test_parses_two_closed_trades():
    trades, skipped = _parse_mt4_statement(MT4_HTML, account_id=1)
    assert len(trades) == 2
    by_ticket = {t["mt5_ticket"]: t for t in trades}

    t2 = by_ticket[2]
    assert t2["symbol"] == "XAUUSD"            # uppercased from 'xauusd'
    assert t2["direction"].value == "sell"
    assert t2["lots"] == 0.12
    assert t2["entry_price"] == 3365.275
    assert t2["exit_price"] == 3340.096
    assert t2["stop_loss"] == 3373.496
    assert t2["take_profit"] == 3340.096
    assert t2["swap"] == -1.5
    assert t2["commission"] == 0.0
    assert t2["profit_loss"] == 302.15
    assert t2["status"].value == "closed"

    t3 = by_ticket[3]
    assert t3["direction"].value == "buy"
    assert t3["commission"] == -0.8           # Commission + Taxes
    assert t3["profit_loss"] == -100.49


def test_skips_balance_subrows_and_summary():
    trades, _ = _parse_mt4_statement(MT4_HTML, account_id=1)
    # Only the 2 real closed trades — not the balance/deposit row, the [tp]/[sl]
    # annotation sub-rows, the totals row, or anything in Summary.
    assert len(trades) == 2
    assert all(t["mt5_ticket"] in (2, 3) for t in trades)


def test_skipped_counts_working_orders_only():
    _, skipped = _parse_mt4_statement(MT4_HTML, account_id=1)
    # Open Trades = "No transactions" (0); Working Orders = ticket 23 (1).
    assert skipped == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_mt4_import.py -k "parses or skips or skipped" -v`
Expected: FAIL — `cannot import name '_parse_mt4_statement'`.

- [ ] **Step 3: Implement the parser**

In `backend/routers/trades.py`, after `_parse_positions_format` (after line ~1851), add:

```python
def _parse_mt4_statement(content: bytes, account_id: int) -> tuple[list[dict], int]:
    """Parse the 'Closed Transactions' section of an MT4 HTML statement.

    The whole report is one <table> with several sections interleaved with a
    'balance' deposit row, '[tp]/[sl]' annotation sub-rows and totals rows.
    `_rows_from_html` does NOT expand colspan, so service rows come out short
    and are filtered by the ticket/type guards below.

    MT4 'Closed Transactions' column order (fixed across all builds):
      0 Ticket  1 Open Time  2 Type  3 Size  4 Item  5 Price(open)
      6 S/L  7 T/P  8 Close Time  9 Price(close)  10 Commission
      11 Taxes  12 Swap  13 Profit

    Returns (closed_trades, skipped) where `skipped` counts Open Trades +
    Working Orders rows that were intentionally not imported.
    """
    from ..models import TradeDirection, TradeStatus

    rows = _rows_from_html(content)
    if not rows:
        return [], 0

    def _section_of(row: list[str]) -> str | None:
        joined = " ".join(c.strip().lower() for c in row if c.strip())
        if joined.startswith("closed transactions"):
            return "closed"
        if joined.startswith("open trades"):
            return "open"
        if joined.startswith("working orders"):
            return "working"
        if joined.startswith("summary") or joined.startswith("details"):
            return "end"
        return None

    trades: list[dict] = []
    skipped = 0
    section: str | None = None

    for row in rows:
        sec = _section_of(row)
        if sec is not None:
            section = sec
            continue
        if section == "end":
            break
        if section not in ("closed", "open", "working"):
            continue  # account-header rows before the first section

        ticket_str = row[0].strip() if row else ""
        if not ticket_str.isdigit():
            continue  # column-header row, annotation sub-row, totals, blanks
        type_raw = row[2].strip().lower() if len(row) > 2 else ""
        if not type_raw or type_raw == "balance":
            continue  # initial-deposit balance row

        if section in ("open", "working"):
            skipped += 1
            continue

        # ── Closed trade ──
        if type_raw not in ("buy", "sell") or len(row) < 14:
            continue
        sl = _parse_float(row[6])
        tp = _parse_float(row[7])
        commission = (_parse_float(row[10]) or 0.0) + (_parse_float(row[11]) or 0.0)
        trades.append({
            "account_id": account_id,
            "symbol": row[4].strip().upper(),
            "direction": TradeDirection(type_raw),
            "status": TradeStatus.closed,
            "open_time": _parse_mt5_date(row[1]),
            "entry_price": _parse_float(row[5]),
            "stop_loss": sl if sl and sl != 0 else None,
            "take_profit": tp if tp and tp != 0 else None,
            "lots": _parse_float(row[3]),
            "close_time": _parse_mt5_date(row[8]),
            "exit_price": _parse_float(row[9]),
            "commission": commission,
            "swap": _parse_float(row[12]) or 0.0,
            "profit_loss": _parse_float(row[13]),
            "mt5_ticket": int(ticket_str),
        })

    return trades, skipped
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_mt4_import.py -v`
Expected: all 5 tests so far PASS.

---

## Task 3: Wire MT4 branch into `import_csv`

**Files:**
- Modify: `backend/routers/trades.py` (insert between line ~2815 and ~2817)
- Test: `backend/tests/test_mt4_import.py`

- [ ] **Step 1: Write the failing endpoint tests**

Append to `backend/tests/test_mt4_import.py`:

```python
class TestMt4ImportEndpoint:
    def test_import_mt4_html(self, client, auth_headers, account):
        resp = client.post(
            f"/api/trades/import-csv?account_id={account['id']}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["ok"] is True
        assert data["imported"] == 2
        assert data["total"] == 2
        assert data["skipped"] == 1

    def test_reimport_mt4_no_duplicates(self, client, auth_headers, account):
        acc_id = account["id"]
        first = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        assert first.json()["imported"] == 2
        second = client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        assert second.json()["imported"] == 0
        trades = client.get(f"/api/trades/?account_id={acc_id}&page_size=100", headers=auth_headers)
        assert trades.json()["total"] == 2

    def test_imported_trades_have_expected_fields(self, client, auth_headers, account):
        acc_id = account["id"]
        client.post(
            f"/api/trades/import-csv?account_id={acc_id}&currency=USD",
            files={"file": ("Statement.htm", io.BytesIO(MT4_HTML), "text/html")},
            headers=auth_headers,
        )
        items = client.get(f"/api/trades/?account_id={acc_id}&page_size=100", headers=auth_headers).json()["items"]
        symbols = {t["symbol"] for t in items}
        assert symbols == {"XAUUSD"}
        assert {t["source"] for t in items} == {"import"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_mt4_import.py::TestMt4ImportEndpoint -v`
Expected: FAIL — without the branch, the generic MT5 HTML path runs and returns `400 "Не удалось распознать заголовки"` (or imports 0), so the assertions fail.

- [ ] **Step 3: Insert the MT4 branch**

In `backend/routers/trades.py`, find the end of the xlsx-MT5 block (the `return {"ok": True, "imported": inserted, "total": len(trades)}` at ~line 2815) and the line that begins the generic HTML path (`if fname.endswith(".html") or fname.endswith(".htm") ...`, ~line 2817). Insert between them:

```python
    # ── MT4 HTML statement (real terminal or forex-simulator export) ────────
    # Detected by fingerprint, not extension, since simulators name the file
    # freely. Only Closed Transactions are imported; Open/Working rows are
    # reported via `skipped`.
    if _is_mt4_statement(content):
        trades, skipped = _parse_mt4_statement(content, account_id)
        if not trades:
            raise HTTPException(status_code=400, detail="Не найдено сделок в файле")
        from ..db_utils import upsert, get_account_user_id
        from ..models import Trade as TradeModel
        user_id = get_account_user_id(db, account_id)
        enforce_import_limits(db, user_id, len(trades))
        for t in trades:
            t["currency"] = import_currency
            t["user_id"] = user_id
            t.setdefault("source", "import")
            t["session"] = _calc_session(t.get("open_time"))
        with_ticket = [t for t in trades if t.get("mt5_ticket")]
        without_ticket = [t for t in trades if not t.get("mt5_ticket")]
        inserted = 0
        if with_ticket:
            from sqlalchemy import and_
            existing = (
                db.query(TradeModel)
                .filter(and_(TradeModel.user_id == user_id,
                             TradeModel.mt5_ticket.in_([t["mt5_ticket"] for t in with_ticket])))
                .count()
            )
            upsert(db, TradeModel, with_ticket, ["user_id", "mt5_ticket"],
                   ["exit_price", "close_time", "profit_loss", "commission", "swap", "status"])
            inserted += len(with_ticket) - existing
        inserted += _insert_ticketless_dedup(db, user_id, without_ticket)
        db.commit()
        return {"ok": True, "imported": inserted, "total": len(trades), "skipped": skipped}
```

- [ ] **Step 4: Run the full MT4 test file**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_mt4_import.py -v`
Expected: all tests PASS (8 total).

- [ ] **Step 5: Regression — existing import tests still pass**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_binance_import.py -v`
Expected: all PASS (no MT5/Binance/Bybit regression).

---

## Task 4: Frontend — accept HTML in the add-account file picker

**Files:**
- Modify: `frontend/app/dashboard/accounts/page.tsx` (line ~1039)
- Modify: `frontend/lib/i18n.ts` (lines ~573 and ~2332)

- [ ] **Step 1: Widen the accept attribute**

In `frontend/app/dashboard/accounts/page.tsx`, change the manual-import file input (line ~1039) from:

```tsx
                    accept=".csv,.xlsx,.xls"
```

to:

```tsx
                    accept=".csv,.xlsx,.xls,.html,.htm,.xml"
```

- [ ] **Step 2: Update the picker label (RU + EN)**

In `frontend/lib/i18n.ts`, RU (line ~573):

```ts
    "accounts.importChooseFile": "Выбрать файл (CSV, XLSX, HTML)",
```

EN (line ~2332):

```ts
    "accounts.importChooseFile": "Choose file (CSV, XLSX, HTML)",
```

- [ ] **Step 3: Verify TypeScript compiles**

Run: `cd frontend && npm run build` (or `npx tsc --noEmit`)
Expected: no type errors.

---

## Task 5: Frontend — mention MT4 in the trades import hint

**Files:**
- Modify: `frontend/lib/i18n.ts` (lines ~755 and ~2514)

(The trades modal already accepts `.html/.htm` and already renders `result.skipped` — no component change needed.)

- [ ] **Step 1: Update `trades.importHint` (RU + EN)**

In `frontend/lib/i18n.ts`, RU (line ~755):

```ts
    "trades.importHint": "MT5, MT4, Binance, Bybit, cTrader, QUIK — определяются автоматически",
```

EN (line ~2514):

```ts
    "trades.importHint": "MT5, MT4, Binance, Bybit, cTrader, QUIK — auto-detected",
```

- [ ] **Step 2: Verify lint passes**

Run: `cd frontend && npm run lint`
Expected: no new lint errors.

---

## Task 6: Final verification and commit

- [ ] **Step 1: Backend focused tests**

Run: `cd backend && C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest tests/test_mt4_import.py tests/test_binance_import.py -v`
Expected: all PASS.

- [ ] **Step 2: Frontend build + lint**

Run: `cd frontend && npm run build && npm run lint`
Expected: clean.

- [ ] **Step 3: Manual smoke (optional but recommended)**

Start the backend and frontend, add a Manual account with the real `C:\Users\Krava\Downloads\Statement.htm` attached, confirm 20 trades import and the success toast shows `skipped` for the 1 working order. Then re-import the same file from the trades modal and confirm 0 new.

- [ ] **Step 4: Commit — ONLY after the user explicitly approves**

Per the user's standing rules, do not commit automatically. When approved:

```bash
git add backend/routers/trades.py backend/tests/test_mt4_import.py frontend/app/dashboard/accounts/page.tsx frontend/lib/i18n.ts docs/superpowers/specs/2026-06-06-mt4-statement-import-design.md docs/superpowers/plans/2026-06-06-mt4-statement-import.md
git commit -m "feat(import): support MT4 HTML statement import (account add + trades modal)"
```

---

## Self-Review

**Spec coverage:**
- `_is_mt4_statement` detector — Task 1. ✔
- `_parse_mt4_statement` (Closed only, dual-Price positional, skip balance/sub-rows/summary, `skipped` count, symbol uppercase, Taxes folded into commission) — Task 2. ✔
- Wiring into `import_csv` with `(user_id, mt5_ticket)` dedup + `skipped` in response — Task 3. ✔
- Add-account picker accepts HTML + label update — Task 4. ✔
- Trades-modal hint mentions MT4 (modal already accepts HTML / renders skipped) — Task 5. ✔
- Tests: 20→here 2-trade fixture covering imported count, symbol, fields, comm/swap, balance/sub-row/summary skip, open/working skip count, re-import dedup, MT5 non-regression — Tasks 1-3 + Task 3 Step 5. ✔
- No-MT5-regression check — Task 3 Step 5. ✔

**Placeholder scan:** none — every code/step is concrete.

**Type/name consistency:** `_is_mt4_statement(content: bytes) -> bool` and `_parse_mt4_statement(content: bytes, account_id: int) -> tuple[list[dict], int]` used identically in tests and wiring. Trade-dict keys (`mt5_ticket`, `entry_price`, `exit_price`, `stop_loss`, `take_profit`, `lots`, `profit_loss`, `commission`, `swap`, `open_time`, `close_time`, `symbol`, `direction`, `status`, `source`, `session`, `currency`, `user_id`, `account_id`) match the existing xlsx-MT5 block and `Trade` model. Helpers reused: `_rows_from_html`, `_parse_float`, `_parse_mt5_date`, `_calc_session`, `_insert_ticketless_dedup`, `upsert`, `get_account_user_id`, `enforce_import_limits`.
