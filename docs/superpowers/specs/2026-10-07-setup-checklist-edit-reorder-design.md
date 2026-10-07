# Setup checklist: edit items, reorder items, per-setup columns in the trade modal

Date: 2026-10-07
Status: approved in-session (owner confirmed the design; reorder via up/down arrows)

## Problem

User request (forwarded by the owner):

1. On the Setups page, a checklist item can only be added or deleted. To fix
   a typo the user has to delete the item and type it again. They also want to
   reorder items into a sequence that suits them.
2. In the trade modal, when several setups are selected, the checklist items of
   all of them are shown mixed together. They want a separate column per setup.

Current state:

- `ChecklistSection` in `frontend/app/dashboard/confluences/page.tsx` renders
  items with a delete button only.
- `PATCH /confluences/checks/{item_id}` exists but is unused by the frontend,
  and it is a full replace: `CheckItemIn.order_index` defaults to 0, so a
  rename that sends only `name` resets the item's position to 0.
- `order_index` is set by the frontend on add as `items.length`. After a
  delete this collides with an existing index (duplicates), and after a
  reorder + deletes a new item can land in the middle of the list instead of
  at the end. The relationship sorts by `order_index` only, so ties have no
  stable order.
- `TradeModal.tsx` flattens the items of all selected setups into one
  `grid-cols-1 sm:grid-cols-2` grid. The grid fills row by row, so a row can
  hold the last item of setup A next to the first item of setup B.

## Design

### 1. Backend (`backend/routers/confluences.py`, `backend/models.py`)

- **Partial update.** `PATCH /confluences/checks/{item_id}` takes a new
  `CheckItemUpdate` schema: `name: Optional[str]` (stripped, 1-200 chars) and
  `order_index: Optional[int]`; only fields that were sent are applied
  (`exclude_unset`). A name that is empty after stripping -> 422.
- **Reorder.** New `PUT /confluences/{confluence_id}/checks/order`, body
  `{"item_ids": [int, ...]}`.
  - `check_not_demo(user)`; confluence must belong to the user, else 404.
  - The list must contain each of the confluence's item ids exactly once (no
    missing, extra, foreign or duplicate ids), else 400.
  - Sets `order_index = position` (0..n-1) in one commit and returns the
    ordered items (`List[CheckItemOut]`). Duplicates from legacy data are
    normalized on the first reorder.
- **Append on add.** `CheckItemIn.order_index` becomes `Optional[int] = None`.
  When omitted, the server assigns `max(order_index) + 1` for that confluence
  (0 for the first item), so a new item always lands at the end. An explicit
  value is still honoured.
- **Stable sort.** `Confluence.check_items` relationship orders by
  `(order_index, id)`. No schema change, no Alembic revision.

### 2. Setups page (`ChecklistSection`)

- Each item row gets four controls: up, down, edit, delete. Up is disabled on
  the first item, down on the last.
- **Edit:** the pencil or a double-click on the text swaps the row for an
  inline input styled like the existing "add item" input. Enter or blur saves
  (PATCH with `name` only), Esc cancels. An empty or unchanged value cancels
  instead of saving; editing never deletes.
- **Move:** up/down swap the item with its neighbour and send the full id list
  to the reorder endpoint. The confluences query cache is updated
  optimistically; on error it is rolled back and refetched.
- **Add:** the frontend stops sending `order_index`; the server appends.
- Controls appear on card hover as today; below `sm` (touch, no hover) they
  are always visible.
- Mentor view: no controls, as today.
- New i18n keys (RU/EN) for the control labels: move up, move down, edit.

### 3. Trade modal (`frontend/components/TradeModal.tsx`)

- The setup checklist is grouped: one column per selected setup that has
  items. Column header = colour dot + setup name; below it the setup's items
  in `order_index` order, with the existing tri-state buttons
  (followed / not followed / unset).
- Columns follow the same order as the selected-setup badges (the
  `allConfluences` order).
- At most 3 columns per row (`sm:grid-cols-2` for 2 setups, `sm:grid-cols-3`
  for 3+); a 4th+ setup wraps to the next row. On mobile the groups stack,
  each with its own header.
- With exactly one setup, its items keep today's 2-column grid so the buttons
  don't become long thin bars.
- Saving logic (`setupChecks` state, PUT `/confluences/setup-checks/{id}`) is
  unchanged. The rules checklist is unchanged.

## Testing

- `backend/tests/test_setup_checklist.py`:
  - PATCH with only `name` keeps `order_index`; empty name -> 422.
  - Reorder happy path: GET returns items in the new order.
  - Reorder with a missing, extra or duplicate id -> 400.
  - Reorder of another user's confluence -> 404.
  - Add without `order_index` after a reorder + delete lands at the end.
- Frontend: `tsc` + `eslint`; manual check in the browser preview of the
  Setups page (edit, move, add) and the trade modal with 1, 2 and 3+ setups.

## Out of scope

- Drag-and-drop reordering (rejected: new dependency or no touch support).
- Reordering setups themselves or the rules checklist.
