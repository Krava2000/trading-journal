# Admin "View data" (read-only impersonation) — Design

**Date:** 2026-06-02
**Status:** Approved (design), implementation in progress
**Author:** brainstormed with Claude

## Problem

Admins need read-only access to any user's dashboard to diagnose problems and
provide support ("посмотреть всё в ридонли"). Today the only way to see another
user's data is the **mentor** flow, which requires the user to generate a
token+password link and consent — unusable for admin support.

## Goal

Add a **"Просмотр данных" / "View data"** button to the admin user-detail card
(`/admin/users/[id]`). Clicking it drops the admin into the existing mentor
read-only viewing mode for that user, with **all PRO screens unlocked** for the
session, and no consent/link required. The admin exits via the top banner back
to the admin panel.

## Key findings (from codebase research)

- **Read-only is guaranteed by architecture.** `get_effective_user`
  (`backend/auth.py:142`) is wired only into **GET** endpoints. Every write
  (POST/PATCH/DELETE) uses `get_current_user`, i.e. always operates on the
  *authenticated* user, never the viewed one. There is no code path to mutate a
  viewed user's data via `student_id`. No new write surface is introduced.
- **Frontend viewing mode already exists and is reusable:**
  - `store/mentor.ts` holds `viewingStudentId/Name/Plan`.
  - `lib/api.ts` request interceptor appends `student_id` to **GET** requests
    while viewing.
  - `lib/queries.ts` namespaces the React Query cache by student id.
  - `dashboard/layout.tsx:378` renders the "viewing" banner with a "back" button.
  - Entry today: mentor page calls `setViewingStudent(...)` then
    `router.push("/dashboard")`.
- **The only barrier for an admin** is `get_effective_user` requiring a
  `MentorConnection` row, else 403.
- **PRO gating on the frontend** is done via `PlanGate` (wraps analytics,
  backtest, parts of overview) **and** the sidebar nav lock
  (`layout.tsx:221` `locked = requiredPlan && !isPro`, which routes clicks to a
  paywall instead of the page). `PlanGate`/`isPro` derive from
  `useMySubscription()` → `GET /subscription/`, which itself runs through
  `get_effective_user` — so while viewing, they reflect the **viewed user's**
  real plan. Therefore unlocking "everything" for an admin requires an explicit
  flag, not a faked plan value (`viewingStudentPlan` is write-only/dead in the
  store anyway).

## Design

### Mechanism: admin bypass in `get_effective_user` (not a persisted row)

Add a branch to `get_effective_user`: if no `MentorConnection` exists but the
requesting `user.is_admin` is true, allow access (return the student; 404 if the
student doesn't exist).

Rationale vs. persisting a `MentorConnection` row when the admin clicks:
- The user would **not** see an admin in their "connected mentors" list.
- Does **not** consume the max-2-mentors slot.
- No row lifecycle/cleanup, no migration, no model change.
- Read-only guaranteed identically (GET-only `get_effective_user`).
- Trade-off: no persistent audit record of "admin viewed user X". Acceptable for
  a solo-admin product; lightweight logging can be added later.

This is the **only** backend change.

### Frontend

1. **`store/mentor.ts`** — add `isAdminView: boolean`. `setViewingStudent` takes
   an optional 4th arg `isAdmin` (default `false`); `clearViewing` resets it.
2. **`components/PlanGate.tsx`** — `hasAccess = isPro || isAdminView`. Unlocks
   every `PlanGate`-wrapped screen during an admin session.
3. **`app/dashboard/layout.tsx`** — read `isAdminView`; OR it into `isPro` so the
   sidebar nav treats the admin as PRO (analytics/backtest reachable, not
   paywalled). The viewing banner's exit button, when `isAdminView`, reads
   "← Вернуться в админ-панель" and routes to `/admin/users/{viewingStudentId}`
   (captured before `clearViewing`); the mentor (non-admin) path is unchanged.
4. **`app/admin/users/[id]/page.tsx`** — add a "Просмотр данных" button (Eye
   icon, `variant="outline" size="sm"`, mirrors the make-partner button). Click:
   `setViewingStudent(user.id, user.username, user.subscription?.plan || "free", true)`
   then `router.push("/dashboard")`. (Detail endpoint returns plan under
   `subscription.plan`, not a top-level `plan`.)
5. **`lib/i18n.ts`** — add `admin.users.viewData` (RU «Просмотр данных» / EN
   "View data") and `mentor.backToAdmin` (RU «← Вернуться в админ-панель» / EN
   "← Back to admin").

### Known, deliberate limitation

Server-side PRO-only **GET** endpoints (Simulator market replay; AI
analysis/mentor history) still gate on the viewed user's real plan via
`require_pro`. For a FREE user these hold no data, so nothing of the user's is
hidden. Bypassing those for admins is a small optional follow-up, out of scope
here.

### Out of scope

- No quick button in the `/admin/users` list (card-only, per decision).
- No change to the real mentor flow.
- No new permissions beyond `is_admin`.

## Testing

- **Backend (focused pytest):**
  - Admin can read another user's accounts/trades via `?student_id=` (200,
    correct data).
  - A non-admin, non-mentor user gets 403 with `?student_id=`.
  - Admin cannot create/modify the viewed user's data (read-only holds): writing
    a trade against the student's account as admin is rejected and the student's
    trade count is unchanged.
- **Frontend:** `tsc` + eslint; manual smoke via the running local dev servers.
