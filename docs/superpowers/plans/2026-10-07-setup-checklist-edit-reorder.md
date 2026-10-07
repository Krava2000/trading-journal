# Setup checklist edit / reorder / per-setup columns Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let users rename and reorder setup checklist items on the Setups page, and show the trade modal's setup checklist as one column per selected setup.

**Architecture:** Backend gains a partial `PATCH` for a check item, a bulk `PUT .../checks/order` that rewrites `order_index` 0..n-1, server-side append on add, and an `(order_index, id)` relationship sort. Frontend adds two TanStack mutations (`useUpdateCheckItem`, optimistic `useReorderCheckItems`), inline edit + up/down arrows in `ChecklistSection`, and a grouped grid in `TradeModal`.

**Tech Stack:** FastAPI + SQLAlchemy + Pydantic v2 (pytest, SQLite in tests); Next.js 16 + TanStack Query + Tailwind + jest/RTL.

Spec: `docs/superpowers/specs/2026-10-07-setup-checklist-edit-reorder-design.md`

## Global Constraints

- No new npm or pip dependencies (reorder = up/down arrows, not drag-and-drop).
- No Alembic revision: no column/table changes.
- Check item name: stripped, 1-200 chars.
- Reorder body: `{"item_ids": [...]}`, must be every item of the confluence exactly once, else 400; foreign confluence 404; demo user blocked via `check_not_demo`.
- Trade modal: max 3 setup columns per row; one setup keeps a 2-column item grid.
- Python: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe`, run pytest from `F:/app` root.
- Owner rules: do NOT `git commit` between tasks and never commit/push without an explicit request. Run focused tests only (changed area), not the full suite.
- All new UI strings via `useT()` with RU + EN keys in `frontend/lib/i18n.ts`.

---

### Task 1: Backend — partial rename, reorder endpoint, append on add, stable sort

**Files:**
- Modify: `backend/routers/confluences.py` (imports; `CheckItemIn`; `add_check_item`; `update_check_item`; new `reorder_check_items`)
- Modify: `backend/models.py:317` (`Confluence.check_items` order_by)
- Test: `backend/tests/test_setup_checklist.py` (append new tests)

**Interfaces:**
- Produces (HTTP, used by Task 2):
  - `POST /api/confluences/{confluence_id}/checks` body `{name, order_index?}`; omitted `order_index` → appended (`max + 1`, or 0). Returns `CheckItemOut {id, name, order_index}`.
  - `PATCH /api/confluences/checks/{item_id}` body `{name?, order_index?}` (partial). Blank name → 422. Returns `CheckItemOut`.
  - `PUT /api/confluences/{confluence_id}/checks/order` body `{item_ids: number[]}` → 200 `CheckItemOut[]` in the new order; 400 bad set; 404 foreign/missing confluence.

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_setup_checklist.py`:

```python
# ── Edit / reorder ───────────────────────────────────────────────────────────

@pytest.fixture
def other_client(client):
    """A second user on its own client, so cookies don't cross-contaminate."""
    resp = client.post("/api/auth/register", json={
        "email": "intruder@test.com",
        "username": "intruder",
        "password": "secret123",
    })
    assert resp.status_code == 201
    from fastapi.testclient import TestClient
    from backend.main import app
    c2 = TestClient(app)
    c2.post("/api/auth/login", json={"username": "intruder", "password": "secret123"})
    return c2


def _add(client, auth_headers, confluence_id, name, **extra):
    resp = client.post(f"/api/confluences/{confluence_id}/checks",
                       json={"name": name, **extra}, headers=auth_headers)
    assert resp.status_code == 201
    return resp.json()


def _items(client, auth_headers, confluence_id):
    confs = client.get("/api/confluences/", headers=auth_headers).json()
    return next(c for c in confs if c["id"] == confluence_id)["check_items"]


def test_rename_check_item_keeps_position(client, auth_headers, confluence):
    """PATCH with only `name` must not reset order_index to 0."""
    _add(client, auth_headers, confluence["id"], "A", order_index=0)
    _add(client, auth_headers, confluence["id"], "B", order_index=1)
    c = _add(client, auth_headers, confluence["id"], "C", order_index=2)

    resp = client.patch(f"/api/confluences/checks/{c['id']}",
                        json={"name": "  C renamed  "}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["name"] == "C renamed"
    assert resp.json()["order_index"] == 2
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["A", "B", "C renamed"]


def test_rename_check_item_rejects_blank_name(client, auth_headers, confluence):
    item = _add(client, auth_headers, confluence["id"], "Keep me")
    resp = client.patch(f"/api/confluences/checks/{item['id']}",
                        json={"name": "   "}, headers=auth_headers)
    assert resp.status_code == 422
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["Keep me"]


def test_add_without_order_index_appends_to_end(client, auth_headers, confluence):
    a = _add(client, auth_headers, confluence["id"], "A")
    _add(client, auth_headers, confluence["id"], "B")
    _add(client, auth_headers, confluence["id"], "C")
    client.delete(f"/api/confluences/checks/{a['id']}", headers=auth_headers)

    d = _add(client, auth_headers, confluence["id"], "D")
    assert d["order_index"] == 3
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["B", "C", "D"]


def test_reorder_check_items(client, auth_headers, confluence):
    a = _add(client, auth_headers, confluence["id"], "A")
    b = _add(client, auth_headers, confluence["id"], "B")
    c = _add(client, auth_headers, confluence["id"], "C")

    resp = client.put(f"/api/confluences/{confluence['id']}/checks/order",
                      json={"item_ids": [c["id"], a["id"], b["id"]]}, headers=auth_headers)
    assert resp.status_code == 200
    assert [(i["name"], i["order_index"]) for i in resp.json()] == [("C", 0), ("A", 1), ("B", 2)]
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["C", "A", "B"]


@pytest.mark.parametrize("shape", ["missing", "extra", "duplicate", "foreign"])
def test_reorder_rejects_bad_id_set(client, auth_headers, confluence, shape):
    a = _add(client, auth_headers, confluence["id"], "A")
    b = _add(client, auth_headers, confluence["id"], "B")
    other = client.post("/api/confluences/", json={"name": "Other", "color": "#10B981"},
                        headers=auth_headers).json()
    foreign = _add(client, auth_headers, other["id"], "X")
    ids = {
        "missing": [a["id"]],
        "extra": [a["id"], b["id"], 999999],
        "duplicate": [a["id"], a["id"]],
        "foreign": [a["id"], foreign["id"]],
    }[shape]

    resp = client.put(f"/api/confluences/{confluence['id']}/checks/order",
                      json={"item_ids": ids}, headers=auth_headers)
    assert resp.status_code == 400
    assert [i["name"] for i in _items(client, auth_headers, confluence["id"])] == ["A", "B"]


def test_reorder_other_users_confluence_404(client, auth_headers, confluence, other_client):
    a = _add(client, auth_headers, confluence["id"], "A")
    resp = other_client.put(f"/api/confluences/{confluence['id']}/checks/order",
                            json={"item_ids": [a["id"]]})
    assert resp.status_code == 404
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run (from `F:/app`):
`C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_setup_checklist.py -v`

Expected: the 9 existing tests PASS; the new ones FAIL — `test_rename_check_item_keeps_position` (order_index 0 != 2), `test_rename_check_item_rejects_blank_name` (200 != 422), `test_add_without_order_index_appends_to_end` (0 != 3), reorder tests (405/404 != 200/400). `test_reorder_other_users_confluence_404` may already pass by accident (no route → 405? it asserts 404 — it will fail with 405).

- [ ] **Step 3: Implement the backend changes**

`backend/routers/confluences.py` — imports (top of file):

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator
```

Replace the `CheckItemIn` class and the `add_check_item` / `update_check_item` handlers (lines 61-94) with:

```python
class CheckItemIn(BaseModel):
    name: str = Field(max_length=200)
    # None = append after the last item (server computes max + 1).
    order_index: Optional[int] = None


class CheckItemUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    order_index: Optional[int] = None

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class CheckItemOrderIn(BaseModel):
    item_ids: List[int] = Field(max_length=500)


@router.post("/{confluence_id}/checks", response_model=CheckItemOut, status_code=201)
def add_check_item(confluence_id: int, data: CheckItemIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(404, "Confluence not found")
    order_index = data.order_index
    if order_index is None:
        last = (
            db.query(func.max(ConfluenceCheckItem.order_index))
            .filter(ConfluenceCheckItem.confluence_id == confluence_id)
            .scalar()
        )
        order_index = 0 if last is None else last + 1
    item = ConfluenceCheckItem(confluence_id=confluence_id, name=data.name, order_index=order_index)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.patch("/checks/{item_id}", response_model=CheckItemOut)
def update_check_item(item_id: int, data: CheckItemUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    item = (
        db.query(ConfluenceCheckItem)
        .join(Confluence)
        .filter(ConfluenceCheckItem.id == item_id, Confluence.user_id == user.id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Check item not found")
    # Partial: a rename must not reset the item's position (and an explicit
    # null must not write NULL into a NOT NULL name).
    for field, value in data.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return item


@router.put("/{confluence_id}/checks/order", response_model=List[CheckItemOut])
def reorder_check_items(confluence_id: int, data: CheckItemOrderIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_not_demo(user)
    confluence = db.query(Confluence).filter(Confluence.id == confluence_id, Confluence.user_id == user.id).first()
    if not confluence:
        raise HTTPException(404, "Confluence not found")
    items = {item.id: item for item in confluence.check_items}
    # Equal length + equal set == every item exactly once (a duplicate would
    # shrink the set below the list length).
    if len(data.item_ids) != len(items) or set(data.item_ids) != set(items):
        raise HTTPException(400, "item_ids must list every check item of this confluence exactly once")
    for position, item_id in enumerate(data.item_ids):
        items[item_id].order_index = position
    db.commit()
    return [items[item_id] for item_id in data.item_ids]
```

`backend/models.py:317` — stable sort for legacy duplicate `order_index`:

```python
    check_items = relationship("ConfluenceCheckItem", back_populates="confluence", cascade="all, delete-orphan", order_by="[ConfluenceCheckItem.order_index, ConfluenceCheckItem.id]")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe -m pytest backend/tests/test_setup_checklist.py backend/tests/test_account_deletion_fk.py -v`

Expected: all PASS (the FK test touches `ConfluenceCheckItem` cascades, so it guards the relationship change).

---

### Task 2: Frontend — mutations + inline edit and arrows on the Setups page

**Files:**
- Modify: `frontend/lib/queries.ts:5` (type import) and `:355-371` (check-item hooks)
- Modify: `frontend/app/dashboard/confluences/page.tsx` (imports, `ChecklistSection`)
- Modify: `frontend/lib/i18n.ts` (RU after line 748, EN after line 2654)
- Test: `frontend/__tests__/ConfluencesChecklist.test.tsx` (new)

**Interfaces:**
- Consumes: Task 1 HTTP endpoints.
- Produces:
  - `useAddCheckItem()` → `mutate({ confluenceId: number; name: string })`
  - `useUpdateCheckItem()` → `mutate({ itemId: number; name: string })`
  - `useReorderCheckItems()` → `mutate({ confluenceId: number; itemIds: number[] })` (optimistic)
  - i18n keys `confluences.moveUp`, `confluences.moveDown`, `confluences.editItem`, `confluences.deleteItem`

- [ ] **Step 1: Write the failing component test**

Create `frontend/__tests__/ConfluencesChecklist.test.tsx`:

```tsx
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import ConfluencesPage from "@/app/dashboard/confluences/page";

jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = jest.requireActual<typeof import("@/lib/i18n")>("@/lib/i18n");
    return (key: string) => translations.ru[key] || key;
  },
}));

jest.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => jest.fn() }));

const mockReorder = jest.fn();
const mockUpdate = jest.fn();
const mockAdd = jest.fn();

jest.mock("@/lib/queries", () => ({
  useConfluences: () => ({ data: [{
    id: 7, name: "FVG", description: null, color: "#8B5CF6", created_at: "",
    check_items: [
      { id: 1, name: "First", order_index: 0 },
      { id: 2, name: "Second", order_index: 1 },
      { id: 3, name: "Third", order_index: 2 },
    ],
  }] }),
  useCreateConfluence: () => ({ mutate: jest.fn() }),
  useUpdateConfluence: () => ({ mutate: jest.fn() }),
  useDeleteConfluence: () => ({ mutate: jest.fn() }),
  useAddCheckItem: () => ({ mutate: mockAdd }),
  useUpdateCheckItem: () => ({ mutate: mockUpdate }),
  useReorderCheckItems: () => ({ mutate: mockReorder }),
  useDeleteCheckItem: () => ({ mutate: jest.fn() }),
}));

function openChecklist() {
  render(<ConfluencesPage />);
  fireEvent.click(screen.getByText("Чеклист"));
}

beforeEach(() => { mockReorder.mockClear(); mockUpdate.mockClear(); mockAdd.mockClear(); });

describe("Setups page checklist", () => {
  it("moves an item down by swapping it with its neighbour", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Переместить ниже")[0]);
    expect(mockReorder).toHaveBeenCalledWith({ confluenceId: 7, itemIds: [2, 1, 3] });
  });

  it("moves an item up", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Переместить выше")[2]);
    expect(mockReorder).toHaveBeenCalledWith({ confluenceId: 7, itemIds: [1, 3, 2] });
  });

  it("disables up on the first item and down on the last", () => {
    openChecklist();
    expect(screen.getAllByLabelText("Переместить выше")[0]).toBeDisabled();
    expect(screen.getAllByLabelText("Переместить ниже")[2]).toBeDisabled();
  });

  it("renames an item inline on Enter, trimmed", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Редактировать пункт")[1]);
    const input = screen.getByDisplayValue("Second");
    fireEvent.change(input, { target: { value: "  Second v2  " } });
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.blur(input); // a trailing blur must not save a second time
    expect(mockUpdate).toHaveBeenCalledTimes(1);
    expect(mockUpdate).toHaveBeenCalledWith({ itemId: 2, name: "Second v2" });
  });

  it("starts editing on double-click and cancels on Escape", () => {
    openChecklist();
    fireEvent.doubleClick(screen.getByText("Third"));
    const input = screen.getByDisplayValue("Third");
    fireEvent.change(input, { target: { value: "Changed" } });
    fireEvent.keyDown(input, { key: "Escape" });
    fireEvent.blur(input); // nor may the blur after Esc
    expect(mockUpdate).not.toHaveBeenCalled();
    expect(screen.getByText("Third")).toBeInTheDocument();
  });

  it("does not save an empty name", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Редактировать пункт")[0]);
    const input = screen.getByDisplayValue("First");
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.blur(input);
    expect(mockUpdate).not.toHaveBeenCalled();
    expect(screen.getByText("First")).toBeInTheDocument();
  });

  it("adds an item without sending order_index", () => {
    openChecklist();
    const input = screen.getByPlaceholderText("Добавить пункт...");
    fireEvent.change(input, { target: { value: "Fourth" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(mockAdd.mock.calls[0][0]).toEqual({ confluenceId: 7, name: "Fourth" });
  });
});
```

- [ ] **Step 2: Run it to verify it fails**

Run (from `F:/app/frontend`): `npx jest __tests__/ConfluencesChecklist.test.tsx`

Expected: FAIL — no elements labelled "Переместить ниже" / "Редактировать пункт"; the add test fails because `order_index: 3` is sent.

- [ ] **Step 3: Add i18n keys**

`frontend/lib/i18n.ts`, RU block after `"confluences.checklistHint": ...` (line 748):

```ts
    "confluences.moveUp": "Переместить выше",
    "confluences.moveDown": "Переместить ниже",
    "confluences.editItem": "Редактировать пункт",
    "confluences.deleteItem": "Удалить пункт",
```

EN block after `"confluences.checklistHint": ...` (line 2654):

```ts
    "confluences.moveUp": "Move up",
    "confluences.moveDown": "Move down",
    "confluences.editItem": "Edit item",
    "confluences.deleteItem": "Delete item",
```

- [ ] **Step 4: Add / change the query hooks**

`frontend/lib/queries.ts:5` — add `CheckItem` to the `./types` import list.

Replace `useAddCheckItem` (lines 356-363) and add two hooks after `useDeleteCheckItem`:

```ts
export function useAddCheckItem() {
  const qc = useQueryClient();
  return useMutation({
    // No order_index: the server appends after the last item.
    mutationFn: ({ confluenceId, name }: { confluenceId: number; name: string }) =>
      api.post<CheckItem>(`/confluences/${confluenceId}/checks`, { name }).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

export function useUpdateCheckItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ itemId, name }: { itemId: number; name: string }) =>
      api.patch<CheckItem>(`/confluences/checks/${itemId}`, { name }).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}

export function useReorderCheckItems() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ confluenceId, itemIds }: { confluenceId: number; itemIds: number[] }) =>
      api.put<CheckItem[]>(`/confluences/${confluenceId}/checks/order`, { item_ids: itemIds }).then((r) => r.data),
    // Optimistic: the arrows move the item at once; rolled back on error.
    onMutate: async ({ confluenceId, itemIds }) => {
      await qc.cancelQueries({ queryKey: KEYS.confluences() });
      const prev = qc.getQueryData<Confluence[]>(KEYS.confluences());
      qc.setQueryData<Confluence[]>(KEYS.confluences(), (old) =>
        old?.map((c) => {
          if (c.id !== confluenceId) return c;
          const byId = new Map(c.check_items.map((i) => [i.id, i]));
          const check_items = itemIds.flatMap((id, idx) => {
            const item = byId.get(id);
            return item ? [{ ...item, order_index: idx }] : [];
          });
          return { ...c, check_items };
        }),
      );
      return { prev };
    },
    onError: (_err, _vars, ctx) => {
      if (ctx?.prev) qc.setQueryData(KEYS.confluences(), ctx.prev);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: KEYS.confluences() }),
  });
}
```

- [ ] **Step 5: Rewrite `ChecklistSection`**

`frontend/app/dashboard/confluences/page.tsx` imports (lines 2-4):

```tsx
import { useRef, useState } from "react";
import { Plus, Pencil, Trash2, X, Check, BookOpen, ChevronDown, ChevronRight, ChevronUp } from "lucide-react";
import { useConfluences, useCreateConfluence, useUpdateConfluence, useDeleteConfluence, useAddCheckItem, useUpdateCheckItem, useReorderCheckItems, useDeleteCheckItem } from "@/lib/queries";
```

Replace the whole `ChecklistSection` function (lines 109-176):

```tsx
function ChecklistSection({ confluence, isMentorView }: { confluence: Confluence; isMentorView: boolean }) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const [newItem, setNewItem] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  // Id of the item whose edit is still open. Enter/Esc close it directly; the
  // blur that may follow (or not, if the window has no focus) is then a no-op.
  const openEdit = useRef<number | null>(null);
  const addItem = useAddCheckItem();
  const updateItem = useUpdateCheckItem();
  const reorderItems = useReorderCheckItems();
  const deleteItem = useDeleteCheckItem();
  const items = confluence.check_items ?? [];

  function doAdd() {
    if (!newItem.trim()) return;
    addItem.mutate(
      { confluenceId: confluence.id, name: newItem.trim() },
      { onSuccess: () => setNewItem("") },
    );
  }

  function startEdit(item: CheckItem) {
    if (isMentorView) return;
    openEdit.current = item.id;
    setEditingId(item.id);
    setDraft(item.name);
  }

  // Empty or unchanged = cancel; editing never deletes an item.
  function finishEdit(item: CheckItem, save: boolean) {
    if (openEdit.current !== item.id) return;
    openEdit.current = null;
    setEditingId(null);
    const name = draft.trim();
    if (save && name && name !== item.name) {
      updateItem.mutate({ itemId: item.id, name });
    }
  }

  function move(index: number, delta: -1 | 1) {
    const target = index + delta;
    if (target < 0 || target >= items.length) return;
    const ids = items.map((i) => i.id);
    [ids[index], ids[target]] = [ids[target], ids[index]];
    reorderItems.mutate({ confluenceId: confluence.id, itemIds: ids });
  }

  const ctrl = "p-0.5 rounded opacity-60 hover:opacity-100 disabled:opacity-20 disabled:pointer-events-none transition-opacity";

  return (
    <div className="mt-2 pt-2 border-t border-border/50">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
      >
        {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        {t("confluences.checklist")}
        {items.length > 0 && <span className="text-[10px] opacity-60">({items.length})</span>}
      </button>
      {expanded && (
        <div className="mt-1.5 space-y-1">
          {items.map((item: CheckItem, idx: number) => (
            <div key={item.id} className="flex items-center gap-2 text-xs text-muted-foreground">
              <span className="w-1 h-1 rounded-full bg-muted-foreground/40 flex-shrink-0" />
              {editingId === item.id ? (
                <input
                  autoFocus
                  value={draft}
                  maxLength={200}
                  onChange={(e) => setDraft(e.target.value)}
                  onBlur={() => finishEdit(item, true)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") { e.preventDefault(); finishEdit(item, true); }
                    else if (e.key === "Escape") { e.preventDefault(); finishEdit(item, false); }
                  }}
                  className="flex-1 min-w-0 text-xs text-foreground bg-transparent border-b border-primary py-0.5 px-0 focus:outline-none"
                />
              ) : (
                <span className="flex-1 truncate" onDoubleClick={() => startEdit(item)}>{item.name}</span>
              )}
              {!isMentorView && editingId !== item.id && (
                // Hover-revealed on desktop; always visible on touch (no hover below sm).
                <div className="flex items-center gap-0.5 flex-shrink-0 sm:opacity-0 sm:group-hover/card:opacity-100 sm:focus-within:opacity-100 transition-opacity">
                  <button type="button" onClick={() => move(idx, -1)} disabled={idx === 0}
                    aria-label={t("confluences.moveUp")} title={t("confluences.moveUp")} className={`${ctrl} hover:text-foreground`}>
                    <ChevronUp size={12} />
                  </button>
                  <button type="button" onClick={() => move(idx, 1)} disabled={idx === items.length - 1}
                    aria-label={t("confluences.moveDown")} title={t("confluences.moveDown")} className={`${ctrl} hover:text-foreground`}>
                    <ChevronDown size={12} />
                  </button>
                  <button type="button" onClick={() => startEdit(item)}
                    aria-label={t("confluences.editItem")} title={t("confluences.editItem")} className={`${ctrl} hover:text-foreground`}>
                    <Pencil size={11} />
                  </button>
                  <button type="button" onClick={() => deleteItem.mutate(item.id)}
                    aria-label={t("confluences.deleteItem")} title={t("confluences.deleteItem")} className={`${ctrl} hover:text-destructive`}>
                    <X size={12} />
                  </button>
                </div>
              )}
            </div>
          ))}
          {!isMentorView && (
            <div className="flex items-center gap-1.5 mt-1">
              <input
                value={newItem}
                onChange={(e) => setNewItem(e.target.value)}
                placeholder={t("confluences.addCheckItem")}
                maxLength={200}
                className="flex-1 text-xs bg-transparent border-b border-border/50 py-0.5 px-0 focus:outline-none focus:border-primary placeholder:text-muted-foreground/50"
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); doAdd(); } }}
              />
              {newItem.trim() && (
                <button type="button" onClick={() => doAdd()} className="text-primary hover:text-primary/80">
                  <Plus size={12} />
                </button>
              )}
            </div>
          )}
          {items.length === 0 && !isMentorView && (
            <p className="text-[10px] text-muted-foreground/50">{t("confluences.checklistHint")}</p>
          )}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 6: Run the test to verify it passes**

Run (from `F:/app/frontend`): `npx jest __tests__/ConfluencesChecklist.test.tsx`
Expected: 7 tests PASS.

---

### Task 3: Frontend — per-setup columns in the trade modal

**Files:**
- Modify: `frontend/components/TradeModal.tsx:957-1006` (setup checklist block); `CheckItem` type import
- Test: `frontend/__tests__/TradeModal.test.tsx` (mock data + new test)

**Interfaces:**
- Consumes: `Confluence.check_items: CheckItem[]` (already sorted by the server).
- Produces: each setup column is `<div role="group" aria-label={setup.name}>`.

- [ ] **Step 1: Write the failing test**

In `frontend/__tests__/TradeModal.test.tsx`:

1. Change the import line 2 to `import { render, screen, fireEvent, within } from "@testing-library/react";` and line 5 to `import { Account, Confluence, Trade } from "@/lib/types";`.
2. Give the mocked confluences checklist items (lines 34-37):

```tsx
  useConfluences: () => ({ data: [
    { id: 1, name: "Fibo 61.8", description: null, color: "#F59E0B", created_at: "",
      check_items: [{ id: 11, name: "Retest of 61.8", order_index: 0 }, { id: 12, name: "Volume above average", order_index: 1 }] },
    { id: 2, name: "Key Level", description: null, color: "#3B82F6", created_at: "",
      check_items: [{ id: 21, name: "Clean break", order_index: 0 }] },
  ] }),
```

3. Add inside `describe("TradeModal", ...)`:

```tsx
  it("shows one setup-checklist column per selected setup", () => {
    const setups = [
      { id: 1, name: "Fibo 61.8", description: null, color: "#F59E0B", created_at: "", check_items: [] },
      { id: 2, name: "Key Level", description: null, color: "#3B82F6", created_at: "", check_items: [] },
    ] as Confluence[];
    render(
      <Wrapper>
        <TradeModal trade={{ ...editTrade, confluences: setups }} accounts={mockAccounts} onClose={jest.fn()} onSaved={jest.fn()} />
      </Wrapper>
    );
    const fibo = screen.getByRole("group", { name: "Fibo 61.8" });
    const level = screen.getByRole("group", { name: "Key Level" });
    expect(within(fibo).getAllByRole("button").map((b) => b.textContent))
      .toEqual(["Retest of 61.8", "Volume above average"]);
    expect(within(level).getAllByRole("button").map((b) => b.textContent)).toEqual(["Clean break"]);
  });
```

- [ ] **Step 2: Run it to verify it fails**

Run (from `F:/app/frontend`): `npx jest __tests__/TradeModal.test.tsx`
Expected: the new test FAILS (no `group` named "Fibo 61.8"); the 4 existing tests PASS.

- [ ] **Step 3: Implement grouped columns**

`frontend/components/TradeModal.tsx` — add `CheckItem` to the existing `@/lib/types` import.

Replace the block from `{/* ── Чеклист сетапов ─── */}` through the closing `})()}` (lines 957-1006):

```tsx
            {/* ── Чеклист сетапов: своя колонка на каждый выбранный сетап ────── */}
            {(() => {
              const setupGroups = allConfluences.filter(
                (c) => selectedConfluences.includes(c.id) && c.check_items?.length > 0,
              );
              if (setupGroups.length === 0) return null;
              // One setup keeps the 2-column item grid; 2+ setups get a column
              // each (max 3 per row, the rest wrap).
              const single = setupGroups.length === 1;
              const columns = single ? "" : setupGroups.length === 2 ? "sm:grid-cols-2" : "sm:grid-cols-3";
              const renderItem = (item: CheckItem, color: string) => {
                const val = setupChecks[item.id];
                const cycle = () => {
                  if (readOnly) return;
                  setSetupChecks((p) => {
                    if (val === undefined) return { ...p, [item.id]: true };
                    if (val === true) return { ...p, [item.id]: false };
                    const n = { ...p }; delete n[item.id]; return n;
                  });
                };
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={cycle}
                    className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-left transition-colors ${
                      val === true ? "bg-green-900/30 border border-green-500/30 text-green-400" :
                      val === false ? "bg-red-900/30 border border-red-500/30 text-red-400" :
                      "bg-muted/40 border border-transparent text-muted-foreground hover:bg-muted/60"
                    }`}
                  >
                    <div className="w-1.5 h-1.5 rounded-full flex-shrink-0" style={{ background: color }} />
                    <span className="flex-1 text-xs truncate">{item.name}</span>
                    {val === true && <span className="text-[11px] flex-shrink-0">&#10003;</span>}
                    {val === false && <span className="text-[11px] flex-shrink-0">&#10007;</span>}
                  </button>
                );
              };
              return (
                <div>
                  <div className="flex items-center gap-1.5 mb-2">
                    <Label className="text-xs text-muted-foreground">{t("modal.setupChecklist")}</Label>
                    <TooltipProvider>
                      <Tooltip>
                        <TooltipTrigger render={<HelpCircle size={12} className="text-muted-foreground cursor-help" />} />
                        <TooltipContent>{t("modal.setupCheckHint")}</TooltipContent>
                      </Tooltip>
                    </TooltipProvider>
                  </div>
                  <div className={`grid grid-cols-1 gap-3 ${columns}`}>
                    {setupGroups.map((c) => (
                      <div key={c.id} role="group" aria-label={c.name} className="min-w-0">
                        <div className="flex items-center gap-1.5 mb-1.5 text-xs font-medium text-foreground/80">
                          <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: c.color }} />
                          <span className="truncate">{c.name}</span>
                        </div>
                        <div className={`grid grid-cols-1 gap-1.5 ${single ? "sm:grid-cols-2" : ""}`}>
                          {c.check_items.map((item) => renderItem(item, c.color))}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })()}
```

- [ ] **Step 4: Run the test to verify it passes**

Run (from `F:/app/frontend`): `npx jest __tests__/TradeModal.test.tsx`
Expected: 5 tests PASS.

---

### Task 4: Static checks, browser verification, docs

**Files:**
- Modify: `CLAUDE.md` (routers list line for `confluences.py`)

- [ ] **Step 1: Type-check and lint the touched frontend files**

Run (from `F:/app/frontend`):
`npx tsc --noEmit`
`npx eslint lib/queries.ts app/dashboard/confluences/page.tsx components/TradeModal.tsx __tests__/ConfluencesChecklist.test.tsx __tests__/TradeModal.test.tsx`
Expected: no errors.

- [ ] **Step 2: Verify in the browser preview**

Start backend + frontend dev servers (`.claude/launch.json` via `preview_start`), log in as a local test user, then:
- `/dashboard/confluences`: create a setup with 3 checklist items; rename one via the pencil (Enter) and via double-click (blur); Esc cancels; move items up/down; reload — order and names persist; add a 4th item — it lands last.
- Phone width (`resize_window` mobile): the arrows/pencil/cross are visible without hover.
- Trade modal: select 1 setup → 2-column item grid under its header; 2 setups → two columns; 3-4 setups → 3 columns, 4th wraps; mobile → stacked groups. Toggle checks, save, reopen — states persist.
- Console: no errors.

- [ ] **Step 3: Update CLAUDE.md**

Replace the `confluences.py` routers line with:

```markdown
- `confluences.py` — Trade confluence/setup CRUD (Order Block, FVG, BOS, etc.) + per-setup checklist items: partial PATCH (rename keeps position), `PUT /{id}/checks/order` bulk reorder (rewrites `order_index` 0..n-1), add without `order_index` appends
```

- [ ] **Step 4: Hand off for commit**

Do not commit. Report results to the owner and ask whether to commit (one batch commit for the whole feature, spec + plan included).
