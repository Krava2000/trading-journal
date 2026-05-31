# Per-User Text Storage Budget — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Meter per-user free-text storage (trade notes + daily-note content + journal templates), show it on the admin Storage page, and cap the cumulative per-user total to defend against TEXT-flooding abuse.

**Architecture:** A new isolated module `backend/text_budget.py` owns all byte-counting and budget enforcement. Manual-entry endpoints (journal note save, journal template create/update, trade create/update) call `enforce_text_budget()` before commit; sync and CSV/XLSX import are exempt. The admin `_calc_storage()` gains a per-user text-bytes aggregation. The frontend admin page shows a "Text" card + column (with over-budget highlight); the journal editor and TradeModal surface the 413 in the UI.

**Tech Stack:** FastAPI + SQLAlchemy (Postgres prod / SQLite tests), Pydantic v2, Next.js + TanStack Query, pytest, TypeScript.

---

## Project conventions (READ FIRST — override the skill defaults)

- **NO per-task commits.** Per the user's standing preference, do ALL tasks, then test, then **one** commit at the very end — and **only when the user explicitly asks**. The "Commit" steps the writing-plans skill normally emits are intentionally absent here; each task ends with a verification step instead.
- **Focused tests only.** Run the specific test file(s) for the changed area, not the full suite.
- **Python interpreter & cwd:** run pytest from the repo root `f:/app` so `from backend.main import app` resolves:
  `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/<file>.py -v`
- **Frontend checks:** from `f:/app/frontend`: `npx tsc --noEmit` and `npm run lint`.

## File Structure

- **Create** `backend/text_budget.py` — byte counting + budget enforcement (single responsibility).
- **Create** `backend/tests/test_text_budget.py` — unit + endpoint tests for the budget.
- **Modify** `backend/config.py` — add `USER_TEXT_BUDGET_MB` setting.
- **Modify** `backend/routers/journal.py` — enforce on note upsert + template create/update; lower per-row caps.
- **Modify** `backend/routers/trades.py` — enforce on trade create/update.
- **Modify** `backend/routers/admin.py` — add per-user text bytes to `_calc_storage`.
- **Modify** `backend/tests/test_input_limits.py` — add tests for lowered caps.
- **Modify** `frontend/app/admin/storage/page.tsx` — Text card + column + highlight.
- **Modify** `frontend/lib/i18n.ts` — add `textBudget.exceeded` (RU/EN).
- **Modify** `frontend/app/dashboard/journal/JournalContent.tsx` — surface 413 on save.
- **Modify** `frontend/components/TradeModal.tsx` — map 413 to translated message.

---

## Task 1: Config setting + `text_budget.py` core

**Files:**
- Modify: `backend/config.py` (Settings class, after `MAX_UPLOAD_SIZE_MB`)
- Create: `backend/text_budget.py`
- Test: `backend/tests/test_text_budget.py`

- [ ] **Step 1: Write the failing unit tests**

Create `backend/tests/test_text_budget.py`:

```python
"""Per-user cumulative text-storage budget: byte counting + enforcement."""
import pytest
from fastapi import HTTPException

from backend.tests.conftest import TestSession
from backend.models import User, Account, Trade, DailyNote, JournalTemplate
from backend.text_budget import current_text_bytes, enforce_text_budget


def _mk_user(db, username):
    u = User(email=f"{username}@t.com", username=username, hashed_password="x")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _mk_account(db, user_id):
    acc = Account(user_id=user_id, name="A", initial_balance=1000.0)
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return acc


def test_current_text_bytes_sums_all_sources():
    db = TestSession()
    try:
        u = _mk_user(db, "sumsrc")
        acc = _mk_account(db, u.id)
        db.add(Trade(account_id=acc.id, user_id=u.id, symbol="EURUSD",
                     direction="buy", notes="x" * 100))
        db.add(DailyNote(user_id=u.id, date="2026-01-01", content="y" * 50))
        db.add(JournalTemplate(user_id=u.id, name="t", content="z" * 30))
        db.commit()
        assert current_text_bytes(db, u.id) == 180
    finally:
        db.close()


def test_current_text_bytes_counts_utf8_bytes_not_chars():
    db = TestSession()
    try:
        u = _mk_user(db, "cyr")
        # each Cyrillic 'д' is 2 bytes in UTF-8 → 10 chars == 20 bytes
        db.add(DailyNote(user_id=u.id, date="2026-01-02", content="д" * 10))
        db.commit()
        assert current_text_bytes(db, u.id) == 20
    finally:
        db.close()


def test_current_text_bytes_is_per_user():
    db = TestSession()
    try:
        a = _mk_user(db, "owner")
        b = _mk_user(db, "other")
        db.add(DailyNote(user_id=b.id, date="2026-01-03", content="x" * 999))
        db.commit()
        assert current_text_bytes(db, a.id) == 0
    finally:
        db.close()


def test_enforce_allows_within_budget(monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    db = TestSession()
    try:
        u = _mk_user(db, "within")
        enforce_text_budget(db, u.id, old_bytes=0, new_bytes=500)  # no raise
    finally:
        db.close()


def test_enforce_blocks_over_budget(monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    db = TestSession()
    try:
        u = _mk_user(db, "over")
        with pytest.raises(HTTPException) as ei:
            enforce_text_budget(db, u.id, old_bytes=0, new_bytes=1500)
        assert ei.value.status_code == 413
    finally:
        db.close()


def test_enforce_allows_shrink_even_when_already_over(monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    db = TestSession()
    try:
        u = _mk_user(db, "shrink")
        db.add(DailyNote(user_id=u.id, date="2026-01-04", content="x" * 2000))
        db.commit()
        # already 2000 bytes (> 1000 budget); editing down to 1500 must pass
        enforce_text_budget(db, u.id, old_bytes=2000, new_bytes=1500)  # no raise
    finally:
        db.close()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'backend.text_budget'` (and `AttributeError` on `USER_TEXT_BUDGET_MB` once the import is added).

- [ ] **Step 3: Add the config setting**

In `backend/config.py`, add directly under `MAX_UPLOAD_SIZE_MB: int = 5`:

```python
    MAX_UPLOAD_SIZE_MB: int = 5
    # Cumulative cap on per-user free text (trade notes + daily-note content +
    # journal templates), in MB. Defends against TEXT-flooding abuse. Generous
    # enough that the heaviest legit user (~12 MB) never hits it.
    USER_TEXT_BUDGET_MB: int = 50
```

- [ ] **Step 4: Implement `text_budget.py`**

Create `backend/text_budget.py`:

```python
"""Per-user cumulative text-storage budget.

Caps the total bytes of user-written free text (trade notes, daily-note
content, journal-template content) to defend against TEXT-flooding abuse.
Per-row Pydantic ``max_length`` caps limit one row; this caps the SUM across
all of a user's rows. Enforced only on manual-entry endpoints — sync and
CSV/XLSX import are exempt (real broker data, not abuse).
"""
from fastapi import HTTPException
from sqlalchemy import func, cast, LargeBinary
from sqlalchemy.orm import Session

from .config import settings
from .models import Trade, DailyNote, JournalTemplate

# Computed at import. Tests monkeypatch this module attribute to a small value
# so they don't have to write 50 MB of text. Functions read it as a module
# global at call time, so monkeypatching backend.text_budget.TEXT_BUDGET_BYTES
# takes effect without re-importing.
TEXT_BUDGET_BYTES = settings.USER_TEXT_BUDGET_MB * 1024 * 1024

# (model, text column) — the three user-written free-text sources we meter.
_SOURCES = (
    (Trade, Trade.notes),
    (DailyNote, DailyNote.content),
    (JournalTemplate, JournalTemplate.content),
)


def _len_expr(col, dialect_name: str):
    """Byte length of a text column. ``octet_length`` on Postgres; on SQLite
    (dev/tests) ``length()`` counts characters, so cast to BLOB first to get
    true UTF-8 bytes — matters for Cyrillic (2 bytes/char)."""
    if dialect_name == "postgresql":
        return func.octet_length(col)
    return func.length(cast(col, LargeBinary))


def current_text_bytes(db: Session, user_id: int) -> int:
    """Total bytes of all metered text the user currently owns."""
    dialect = db.get_bind().dialect.name
    total = 0
    for model, col in _SOURCES:
        val = (
            db.query(func.coalesce(func.sum(_len_expr(col, dialect)), 0))
            .filter(model.user_id == user_id)
            .scalar()
        )
        total += int(val or 0)
    return total


def text_bytes_by_user(db: Session) -> dict[int, int]:
    """Map user_id -> total metered text bytes, for the admin storage view."""
    dialect = db.get_bind().dialect.name
    out: dict[int, int] = {}
    for model, col in _SOURCES:
        rows = (
            db.query(model.user_id, func.coalesce(func.sum(_len_expr(col, dialect)), 0))
            .group_by(model.user_id)
            .all()
        )
        for uid, by in rows:
            if uid is None:
                continue
            out[uid] = out.get(uid, 0) + int(by or 0)
    return out


def enforce_text_budget(db: Session, user_id: int, old_bytes: int, new_bytes: int) -> None:
    """Raise 413 if replacing ``old_bytes`` with ``new_bytes`` would push the
    user's total metered text over the budget. Shrinking or unchanged writes
    are always allowed, so a user already over budget can still trim content."""
    if new_bytes <= old_bytes:
        return
    projected = current_text_bytes(db, user_id) - old_bytes + new_bytes
    if projected > TEXT_BUDGET_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Text storage limit reached. Delete some notes or trade comments to continue.",
        )
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -v`
Expected: 6 passed.

---

## Task 2: Enforce budget on journal endpoints

**Files:**
- Modify: `backend/routers/journal.py` (`upsert_note` ~L141, `create_template` ~L211, `update_template` ~L224; import near L13-15)
- Test: `backend/tests/test_text_budget.py` (append endpoint tests)

- [ ] **Step 1: Append failing endpoint tests**

Append to `backend/tests/test_text_budget.py`:

```python
def test_journal_upsert_blocked_over_budget(client, auth_headers, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 100)
    r = client.put(
        "/api/journal/2026-04-01",
        json={"date": "2026-04-01", "content": "x" * 200, "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code == 413


def test_journal_upsert_within_budget_ok(client, auth_headers, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 1000)
    r = client.put(
        "/api/journal/2026-04-02",
        json={"date": "2026-04-02", "content": "<p>hi</p>", "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code in (200, 201)


def test_template_create_blocked_over_budget(client, auth_headers, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 50)
    r = client.post(
        "/api/journal/templates",
        json={"name": "T", "content": "x" * 100},
        headers=auth_headers,
    )
    assert r.status_code == 413
```

- [ ] **Step 2: Run to verify they fail**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -k "journal_upsert or template_create" -v`
Expected: the two "blocked" tests FAIL with 200/201 instead of 413.

- [ ] **Step 3: Add the import**

In `backend/routers/journal.py`, after the existing model import (line 13 `from ..models import DailyNote, JournalTemplate, User`), add:

```python
from ..text_budget import enforce_text_budget
```

- [ ] **Step 4: Enforce in `upsert_note`**

In `upsert_note`, after the line `note = db.query(DailyNote).filter(DailyNote.user_id == user.id, DailyNote.date == date).first()` and BEFORE the `if note:` block, insert:

```python
    old_bytes = len((note.content or "").encode("utf-8")) if note else 0
    enforce_text_budget(db, user.id, old_bytes, len(data.content.encode("utf-8")))
```

- [ ] **Step 5: Enforce in `create_template`**

In `create_template`, after the `if count >= 10:` guard block and BEFORE `tpl = JournalTemplate(...)`, insert:

```python
    enforce_text_budget(db, user.id, 0, len(data.content.encode("utf-8")))
```

- [ ] **Step 6: Enforce in `update_template`**

In `update_template`, after the `if not tpl:` 404 guard and BEFORE `tpl.name = data.name`, insert:

```python
    old_bytes = len((tpl.content or "").encode("utf-8"))
    enforce_text_budget(db, user.id, old_bytes, len(data.content.encode("utf-8")))
```

- [ ] **Step 7: Run to verify they pass**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -v`
Expected: all pass.

---

## Task 3: Enforce budget on trade endpoints

**Files:**
- Modify: `backend/routers/trades.py` (`create_trade` ~L344, `update_trade` ~L1378; import near L17)
- Test: `backend/tests/test_text_budget.py` (append)

- [ ] **Step 1: Append failing tests**

Append to `backend/tests/test_text_budget.py`:

```python
_TRADE = {
    "symbol": "EURUSD", "direction": "buy", "entry_price": 1.1, "exit_price": 1.2,
    "lots": 0.1, "profit_loss": 10.0, "open_time": "2026-01-15T10:00:00",
    "close_time": "2026-01-15T12:00:00", "status": "closed",
}


def test_trade_create_blocked_over_budget(client, auth_headers, account, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 50)
    payload = {**_TRADE, "account_id": account["id"], "notes": "x" * 100}
    r = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert r.status_code == 413


def test_trade_create_within_budget_ok(client, auth_headers, account, monkeypatch):
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 10_000)
    payload = {**_TRADE, "account_id": account["id"], "notes": "small note"}
    r = client.post("/api/trades/", json=payload, headers=auth_headers)
    assert r.status_code == 201


def test_trade_update_notes_blocked_over_budget(client, auth_headers, account, monkeypatch):
    tid = client.post(
        "/api/trades/",
        json={**_TRADE, "account_id": account["id"], "notes": "start"},
        headers=auth_headers,
    ).json()["id"]
    monkeypatch.setattr("backend.text_budget.TEXT_BUDGET_BYTES", 50)
    r = client.patch(f"/api/trades/{tid}", json={"notes": "x" * 200}, headers=auth_headers)
    assert r.status_code == 413
```

- [ ] **Step 2: Run to verify they fail**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -k trade -v`
Expected: the two "blocked" tests FAIL (201/200 instead of 413).

- [ ] **Step 3: Add the import**

In `backend/routers/trades.py`, after line 17 (`from ..schemas import ...`), add:

```python
from ..text_budget import enforce_text_budget
```

- [ ] **Step 4: Enforce in `create_trade`**

In `create_trade`, after `enforce_trade_limit(db, user.id, adding=1)` and BEFORE `tag_ids = data.tag_ids or []`, insert:

```python
    if data.notes:
        enforce_text_budget(db, user.id, 0, len(data.notes.encode("utf-8")))
```

- [ ] **Step 5: Enforce in `update_trade`**

In `update_trade`, after `update_data = data.model_dump(exclude_unset=True)` and BEFORE `tag_ids = update_data.pop(...)`, insert:

```python
    if "notes" in update_data:
        old_bytes = len((trade.notes or "").encode("utf-8"))
        new_bytes = len((update_data["notes"] or "").encode("utf-8"))
        enforce_text_budget(db, user.id, old_bytes, new_bytes)
```

> Note: CSV/XLSX import (`import-csv`, `import-mapped`) and the sync threads create `Trade` rows without calling `enforce_text_budget` — they remain exempt by design.

- [ ] **Step 6: Run to verify they pass**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -v`
Expected: all pass.

---

## Task 4: Lower per-row text caps (note + template) to 256 KB

**Files:**
- Modify: `backend/routers/journal.py` (`DailyNoteIn.content` L52, `TemplateIn.content` L197)
- Test: `backend/tests/test_input_limits.py` (append)

- [ ] **Step 1: Append failing tests**

Append to `backend/tests/test_input_limits.py`:

```python
def test_journal_content_rejected_at_lowered_cap(client, auth_headers):
    r = client.put(
        "/api/journal/2026-03-19",
        json={"date": "2026-03-19", "content": "x" * 262_145, "mood": 3},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_journal_template_rejected_when_too_long(client, auth_headers):
    r = client.post(
        "/api/journal/templates",
        json={"name": "T", "content": "x" * 262_145},
        headers=auth_headers,
    )
    assert r.status_code == 422
```

- [ ] **Step 2: Run to verify they fail**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_input_limits.py -k "lowered_cap or template_rejected" -v`
Expected: FAIL — 262_145 chars currently passes the 1_000_000 cap (got 200/201, not 422).

- [ ] **Step 3: Lower the caps**

In `backend/routers/journal.py`:
- `DailyNoteIn.content` (L52): change `content: str = Field(max_length=1_000_000)` → `content: str = Field(max_length=262_144)`
- `TemplateIn.content` (L197): change `content: str = Field(max_length=1_000_000)` → `content: str = Field(max_length=262_144)`

- [ ] **Step 4: Run to verify they pass**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_input_limits.py -v`
Expected: all pass (including the pre-existing `test_journal_content_rejected_when_too_long`, which uses 1_000_001 and still exceeds the new cap).

---

## Task 5: Admin storage — per-user text bytes

**Files:**
- Modify: `backend/routers/admin.py` (`_calc_storage` ~L679-762; models import L14-18)
- Test: `backend/tests/test_text_budget.py` (append)

- [ ] **Step 1: Append failing test**

Append to `backend/tests/test_text_budget.py`:

```python
def test_admin_storage_includes_text(client, auth_headers, account, admin_headers, monkeypatch):
    client.put(
        "/api/journal/2026-05-01",
        json={"date": "2026-05-01", "content": "<p>hello world</p>", "mood": 3},
        headers=auth_headers,
    )
    client.post(
        "/api/trades/",
        json={**_TRADE, "account_id": account["id"], "notes": "a trade note"},
        headers=auth_headers,
    )
    # Bust the module-level storage cache so we read fresh numbers.
    monkeypatch.setattr("backend.routers.admin._storage_cache", None)
    monkeypatch.setattr("backend.routers.admin._storage_cache_time", 0)

    r = client.get("/api/admin/storage", headers=admin_headers)
    assert r.status_code == 200
    data = r.json()
    assert data["text_total_bytes"] > 0
    assert "text_total_mb" in data
    assert data["text_budget_mb"] == 50
    trader = next(u for u in data["users"] if u["email"] == "trader@test.com")
    assert trader["text_bytes"] > 0
    assert "text_mb" in trader
```

- [ ] **Step 2: Run to verify it fails**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -k admin_storage -v`
Expected: FAIL with `KeyError: 'text_total_bytes'`.

- [ ] **Step 3: Import the model + helper**

In `backend/routers/admin.py`, add `JournalTemplate` to the models import (L14-18 block) and import the helper:

```python
from ..models import (
    User, Account, Trade, TradeImage, FeatureRequest, Subscription,
    SupportTicket, TicketMessage, Tag, Confluence, Rule, DailyNote, Goal,
    PartnerCommission, PartnerPayout, UserActiveDay, JournalTemplate,
)
```

Add near the other local imports at the top of the file (after `from ..ws_manager import notify_user_sync`):

```python
from ..text_budget import text_bytes_by_user
```

- [ ] **Step 4: Merge text bytes into `_calc_storage`**

In `_calc_storage`, immediately BEFORE the final `for u in user_map.values():` loop (the one that sets `journal_images_mb`/`total_bytes`), insert:

```python
    # Per-user free-text bytes (trade notes + daily notes + journal templates)
    text_map = text_bytes_by_user(db)
    text_total = 0
    for uid, u in user_map.items():
        tb = text_map.get(uid, 0)
        u["text_bytes"] = tb
        text_total += tb
```

Then, inside that final loop, after the existing `u["journal_images_mb"] = ...` line, add `text_mb` and fold text into the total. Change the loop body so it reads:

```python
    for u in user_map.values():
        u.setdefault("journal_images_bytes", 0)
        u.setdefault("journal_images_count", 0)
        u.setdefault("text_bytes", 0)
        u["trade_images_mb"] = round(u["trade_images_bytes"] / (1024 * 1024), 2)
        u["journal_images_mb"] = round(u["journal_images_bytes"] / (1024 * 1024), 2)
        u["text_mb"] = round(u["text_bytes"] / (1024 * 1024), 2)
        u["total_bytes"] = u["trade_images_bytes"] + u["journal_images_bytes"] + u["text_bytes"]
        u["total_mb"] = round(u["total_bytes"] / (1024 * 1024), 2)
```

- [ ] **Step 5: Add text totals to the result dict**

In the `result = {...}` dict in `_calc_storage`, add three keys:

```python
        "journal_untracked_count": journal_untracked_count,
        "text_total_bytes": text_total,
        "text_total_mb": round(text_total / (1024 * 1024), 2),
        "text_budget_mb": settings.USER_TEXT_BUDGET_MB,
    }
```

- [ ] **Step 6: Run to verify it passes**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py -v`
Expected: all pass.

- [ ] **Step 7: Run the admin test file too (guard against regressions)**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_admin.py -v`
Expected: all pass.

---

## Task 6: Frontend admin Storage page — Text card, column, highlight

**Files:**
- Modify: `frontend/app/admin/storage/page.tsx`

- [ ] **Step 1: Extend the interfaces + icon import**

Change the lucide import (L4) to include `FileText`:

```tsx
import { HardDrive, Image, BookOpen, FileText } from "lucide-react";
```

Add to `interface StorageUser` (after `journal_images_count`):

```tsx
  text_bytes: number;
  text_mb: number;
```

Add to `interface StorageData` (after `journal_untracked_count`):

```tsx
  text_total_bytes: number;
  text_total_mb: number;
  text_budget_mb: number;
```

- [ ] **Step 2: Include text in the grand total**

Change `grandTotalMb` (L44):

```tsx
  const grandTotalMb = totalTradeMb + data.journal_total_mb + data.text_total_mb;
```

- [ ] **Step 3: Make the summary grid 4-up and add the Text card**

Change the grid wrapper (L53) from `md:grid-cols-3` to `md:grid-cols-2 lg:grid-cols-4`. After the Journal Images `</Card>` (L97), add a 4th card:

```tsx
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-emerald-500/10 flex items-center justify-center">
                <FileText className="w-5 h-5 text-emerald-500" />
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Text</p>
                <p className="text-2xl font-bold">{formatSize(data.text_total_mb)}</p>
                <p className="text-xs text-muted-foreground">budget {data.text_budget_mb} MB/user</p>
              </div>
            </div>
          </CardContent>
        </Card>
```

- [ ] **Step 4: Add the Text column header**

In `<thead>`, after the `Journal Img` `<th>` (L114), add:

```tsx
                    <th className="p-3 text-right">Text</th>
```

- [ ] **Step 5: Add the Text cell with over-budget highlight**

In the `usersWithData.map` row, after the Journal Img `<td>` (closes at L132), add:

```tsx
                      <td className="p-3 text-right">
                        {(() => {
                          const ratio = data.text_budget_mb ? u.text_mb / data.text_budget_mb : 0;
                          const cls = ratio >= 1 ? "text-red-500 font-semibold" : ratio >= 0.8 ? "text-amber-500" : "";
                          return u.text_bytes > 0
                            ? <span className={cls}>{formatSize(u.text_mb)}</span>
                            : <span className="text-muted-foreground">—</span>;
                        })()}
                      </td>
```

- [ ] **Step 6: Add the Text total to the footer**

In `<tfoot>`, after the Journal Images total `<td>` (L141), add:

```tsx
                    <td className="p-3 text-right">{formatSize(data.text_total_mb)}</td>
```

- [ ] **Step 7: Verify types + lint**

Run (from `f:/app/frontend`): `npx tsc --noEmit` then `npm run lint`
Expected: no errors in `app/admin/storage/page.tsx`.

---

## Task 7: Frontend 413 UX — i18n + journal + TradeModal

**Files:**
- Modify: `frontend/lib/i18n.ts`
- Modify: `frontend/app/dashboard/journal/JournalContent.tsx`
- Modify: `frontend/components/TradeModal.tsx`

- [ ] **Step 1: Add the translation key**

In `frontend/lib/i18n.ts`, add to the `en` map:

```ts
  "textBudget.exceeded": "Text storage limit reached. Delete some notes or trade comments to continue.",
```

and to the `ru` map:

```ts
  "textBudget.exceeded": "Достигнут лимит текста. Удалите часть записей или комментариев к трейдам, чтобы продолжить.",
```

- [ ] **Step 2: Add `saveError` state to the journal editor**

In `JournalContent.tsx`, after `const [saved, setSaved] = useState(false);` (L265), add:

```tsx
  const [saveError, setSaveError] = useState("");
```

- [ ] **Step 3: Handle 413 in autosave**

Replace the `autoSaveRef.current` body (L336-344) so the mutation has a `.catch`:

```tsx
  autoSaveRef.current = () => {
    if (!editor || upsert.isPending) return;
    const html = editor.getHTML();
    const content = html === "<p></p>" ? "" : html;
    upsert.mutateAsync({ date, content, mood }).then(() => {
      setSaved(true);
      setSaveError("");
      setTimeout(() => setSaved(false), 2000);
    }).catch((e) => {
      if ((e as { response?: { status?: number } })?.response?.status === 413) {
        setSaveError(t("textBudget.exceeded"));
      }
    });
  };
```

- [ ] **Step 4: Handle 413 in manual save**

Replace `handleSave` (L431-438):

```tsx
  async function handleSave() {
    if (!editor) return;
    const html = editor.getHTML();
    const content = html === "<p></p>" ? "" : html;
    try {
      await upsert.mutateAsync({ date, content, mood });
      setSaved(true);
      setSaveError("");
      setTimeout(() => setSaved(false), 2000);
    } catch (e) {
      if ((e as { response?: { status?: number } })?.response?.status === 413) {
        setSaveError(t("textBudget.exceeded"));
      }
    }
  }
```

- [ ] **Step 5: Render the error next to the save button**

At L457 the save button label reads `{saved ? t("journal.saved") : upsert.isPending ? "..." : t("journal.save")}`. Immediately AFTER the closing `</Button>` of that save button, add:

```tsx
                {saveError && <span className="ml-2 text-xs text-red-500">{saveError}</span>}
```

(If exact placement is unclear, render it adjacent to the existing `saved` indicator so it shares the same toolbar row.)

- [ ] **Step 6: Map 413 in TradeModal**

In `frontend/components/TradeModal.tsx`, replace the catch block (L474-476):

```tsx
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 413) {
        setError(t("textBudget.exceeded"));
      } else {
        const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
        setError(typeof msg === "string" ? msg : t("modal.saveError"));
      }
    } finally {
```

- [ ] **Step 7: Verify types + lint**

Run (from `f:/app/frontend`): `npx tsc --noEmit` then `npm run lint`
Expected: no errors in the three modified files.

---

## Task 8: Final verification + single commit (only on user request)

- [ ] **Step 1: Run all changed-area backend tests**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_text_budget.py backend/tests/test_input_limits.py backend/tests/test_admin.py backend/tests/test_journal.py backend/tests/test_journal_templates.py backend/tests/test_trades.py -v`
Expected: all pass.

- [ ] **Step 2: Run frontend checks**

Run (from `f:/app/frontend`): `npx tsc --noEmit` then `npm run lint`
Expected: clean.

- [ ] **Step 3: Optionally document the env var**

Add to `backend/.env.example` (if present) under the upload settings: `USER_TEXT_BUDGET_MB=50` with a one-line comment. Mention in the PR/commit body that prod `.env` can override it.

- [ ] **Step 4: Report results to the user and ask before committing**

Summarize what changed and the test output. **Do NOT run `git commit` or `git push`** — wait for the user to explicitly ask. When asked, stage only the files listed in "File Structure" and make one commit.

---

## Self-Review

**Spec coverage:**
- Source fields (daily_notes.content, journal_templates.content, trades.notes) → Task 1 `_SOURCES`. ✓
- Byte measurement, dialect-aware → Task 1 `_len_expr` + Cyrillic test. ✓
- 50 MB budget via config → Task 1 setting + `TEXT_BUDGET_BYTES`. ✓
- Enforce on manual-entry endpoints, exempt sync/import → Tasks 2-3 (note + template + trade create/update); import/sync untouched (noted). ✓
- Always allow shrink → Task 1 `enforce_text_budget` short-circuit + test. ✓
- Lower per-row caps to 262_144 → Task 4. ✓
- Admin per-user "Text" + totals + budget → Task 5 + Task 6 column/card. ✓
- Over-budget row highlight (≥80% amber, ≥100% red) → Task 6 Step 5. ✓
- 413 + UX (i18n, journal, TradeModal) → Task 7. ✓
- HTTP 413 code → Task 1 `enforce_text_budget`. ✓

**Placeholder scan:** No TBD/TODO; every code step has complete code. The one soft spot (Task 7 Step 5 exact JSX placement) includes a fallback instruction. ✓

**Type consistency:** Backend keys `text_bytes`/`text_mb`/`text_total_bytes`/`text_total_mb`/`text_budget_mb` match the frontend `StorageUser`/`StorageData` fields and usages. `enforce_text_budget(db, user_id, old_bytes, new_bytes)` signature is identical across all call sites and tests. `current_text_bytes`/`text_bytes_by_user` names consistent between module, admin import, and tests. ✓
