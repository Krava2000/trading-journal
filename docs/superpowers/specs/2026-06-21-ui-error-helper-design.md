# UI Error Helper — Design

- **Date:** 2026-06-21
- **Status:** Approved (pending spec review)
- **Author:** Claude + Serhii
- **Topic:** Unified, security-aware error surfacing for the UI

## Problem

Broker/API errors are effectively invisible or leaky in the UI today:

1. **No notification system.** Broker sync errors surface via browser `alert()`
   (disruptive, untranslated, off-brand) or small inline red text on the account
   card. Sync *success* is completely silent — a user cannot tell "still syncing"
   from "failed". The only themed notification is a one-off custom green toast in
   `accounts/page.tsx`, used solely for account creation.
2. **Raw exceptions leak to the client.** Sync runs async in a daemon thread; the
   connect/sync endpoints return `200 {ok:true}` immediately, and the real broker
   error arrives later via `GET /accounts/sync-status`, which returns **raw
   `str(e)`**. Examples that cross the wire today:
   - Binance `-2015`: `Invalid API-key, IP, or permissions for action, request ip: 45.77.88.42`
   - MT5: `Terminal: Authorization failed` (from `last_error()` tuples)
   - Bybit: raw `retMsg`
   Because the raw IP is already in the HTTP response body, a frontend-only "strip
   the IP" approach would not be secure — DevTools → Network still shows it.
3. **No shared error plumbing.** Each component manually does
   `err.response?.data?.detail || t("some.key")`. `useT()` only works inside React
   components, so utilities/interceptors cannot localize.

## Goals

- One reusable helper used for **all** error output in the UI.
- Sensitive details (server IP, credentials, internal paths) never reach the
  browser — sanitization happens **server-side**, before the response is built.
- Sentry and server logs continue to receive the **full raw** exception.
- User-facing messages are localized (RU/EN) and themed (dark/light + accent).
- For the Binance `-2015` case specifically: show the meaningful cause
  (invalid key / IP restriction / missing permissions) **without** the IP.

## Non-goals

- Re-architecting sync from async-thread + polling to synchronous responses.
- A retry/backoff framework for failed syncs.
- Changing Sentry configuration/scrubbing (it already captures the raw exception).

## Decisions (from brainstorming Q&A)

| Question | Decision |
|---|---|
| Scope of the helper | **Universal** — migrate all `alert()` and inline-error sites across the app. |
| Where to sanitize | **Backend + frontend.** Backend maps to a safe `{code, message}`; Sentry/logs keep the full raw text. |
| Notification mechanism | **Install `sonner`.** |

Default behaviours confirmed in design:
- Inline form errors (login, TradeModal, cTrader connect) **stay inline** (a toast
  for "wrong password" is worse UX) but route their text through the shared safe
  resolver.
- The spec doc is **not** auto-committed (user has a standing no-auto-commit rule).

## Architecture

```
Broker exception (raw, may contain IP/creds)
        │
        ├─► sentry_sdk.capture_exception(raw)      ← Sentry sees everything (unchanged)
        ├─► logger.error(raw, exc_info=True)       ← server logs see everything (unchanged)
        │
        └─► safe_broker_error(exc) → {code, message}   ← only this crosses the wire
                    │
            GET /accounts/sync-status  (and any endpoint that surfaces an error)
                    │
        frontend: resolveError() → i18n[`errors.<code>`] → toast / inline
```

Invariant: the raw exception string is captured by Sentry/logs **before** the
sanitized value is produced, and the raw value is never placed into any HTTP
response body.

## Backend

### New module: `backend/safe_errors.py`

Public API:

```python
def safe_broker_error(exc: Exception, broker: str | None = None) -> dict:
    """Map a broker/sync exception to a wire-safe {"code": str, "message": str}.
    `message` is a safe English fallback; `code` is a stable machine code the
    frontend localizes via i18n. Never returns sensitive text."""

def scrub(text: str) -> str:
    """Last-resort redaction for any text we still choose to pass through:
    strips IPv4/IPv6 addresses and obvious secret-looking tokens."""
```

`message` is always safe English; `code` is the stable contract with the frontend.

### Error-code tables (initial; designed to be extended)

**Binance** — catch `BinanceAPIException`, read numeric `.code`:

| Binance code | `code` | Safe message (no IP/secret) |
|---|---|---|
| -2015 | `binance_invalid_key_ip_perms` | Invalid API key, IP restriction, or insufficient permissions. |
| -2014, -1022 | `binance_bad_signature` | API key/secret is invalid. |
| -1021 | `binance_clock_skew` | Server time is out of sync; try again. |
| (unknown) | `binance_api_error` | Binance API error (code N). *(number kept, raw text dropped)* |

**Bybit** — read `retCode`/`retMsg`:

| Bybit retCode | `code` | Safe message |
|---|---|---|
| 10003, 10004 | `bybit_bad_key` | Invalid API key or signature. |
| 10005 | `bybit_no_permission` | API key lacks the required permission. |
| 10006 | `bybit_rate_limited` | Rate limit hit; try again shortly. |
| 10016 | `bybit_server_error` | Bybit server error; try again later. |
| (unknown) | `bybit_api_error` | Bybit API error (code N). |

**MT5** — `last_error()` returns `(code, desc)`:

| MT5 code | `code` | Safe message |
|---|---|---|
| -6 | `mt5_auth_failed` | MT5 authorization failed — check login/password/server. |
| -10005 | `mt5_ipc_timeout` | MT5 terminal timed out; try again. |
| (unknown) | `mt5_error` | MT5 error (code N). |

**Generic / non-broker** → `code = "unknown"`, message "Sync failed, try again."

Tables live as plain dicts in `safe_errors.py`; unknown codes fall through to the
broker-generic entry (number preserved for support, raw message dropped).

### Wiring into sync modules

In the `except` blocks of `binance_sync.py`, `bybit_sync.py`, `mt5_sync.py`,
`ctrader_sync.py`, keep the existing `logger.error(... exc_info=True)` and
`sentry_sdk.capture_exception(e)`, then replace `err = str(e)` with:

```python
err = safe_broker_error(e, "binance")  # / "bybit" / "mt5" / "ctrader"
```

`sync_status["error"]` and `sync_status["account_errors"][aid]` become
`{code, message}` objects (was: plain strings). This changes the `/accounts/sync-status`
response shape — frontend updated in the same change (see Rollout).

Optional (nice-to-have): set the safe `code` as a Sentry tag/fingerprint so all
`-2015` events group together.

### Backend audit

Grep for other endpoints that leak raw exception text, e.g.
`raise HTTPException(..., detail=str(e))` or returning `str(e)` in a body, and
route them through `safe_broker_error`/`scrub` or a generic safe message. The
synchronous, already-safe `HTTPException` details ("No Binance credentials",
"Account exceeds plan limit", etc.) are left as-is.

## Frontend

### New module: `frontend/lib/errors.ts` (core + presenters)

Core, **usable outside React** (reads language via `useLangStore.getState()`,
the same pattern `lib/api.ts` already uses for the mentor store):

```ts
type Severity = "error" | "warning" | "info";
function resolveError(err: unknown, fallbackKey?: string):
  { code: string; message: string; severity: Severity };
```

Resolution order:
1. Our structured `{code, message}` (object, or `{code,message}` inside a
   sync-status entry) → localize `errors.<code>`, fall back to `message`.
2. Axios error → `err.response?.data?.detail` (already backend-safe) as the
   message; status maps to a category (`401`→ auth, `403`→ forbidden, `5xx`→
   `server`).
3. Network error (no response) → `network`.
4. Anything else / plain string → `unknown` (string accepted for back-compat with
   old cached `account_errors` strings).

Localization: `errors.<code>` key via the i18n table; falls back to the backend
`message`; falls back to a generic localized string. Never throws.

Presenters over the core:

```ts
function notifyError(err: unknown, fallbackKey?: string): void;  // toast.error(...)
function notifySuccess(key: string, params?): void;              // toast.success(...)
function notifyInfo(key: string, params?): void;
function getErrorMessage(err: unknown, fallbackKey?: string): string; // for inline setError
```

### sonner

- Add `sonner` to `frontend/package.json`.
- Mount `<Toaster/>` in `providers/QueryProvider.tsx`.
- Theme to match `dark/light` + accent CSS variables (position bottom-right to
  match the existing custom toast; richColors / themed via CSS vars).

### `lib/api.ts`

- Replace the hardcoded demo-403 `alert("Demo account is read-only…")` with
  `notifyError` using a `demo_readonly` code.
- Keep the 401 → `/login` redirect.

### i18n

New `errors.*` namespace (RU + EN) covering every broker `code` above plus
categories: `network`, `server`, `unknown`, `demo_readonly`, `rate_limited`,
`forbidden`. Param interpolation via the existing `{param}` mechanism in `useT()`.
RU strings follow the project's no-dev-slang convention.

## Universal sweep (scope = "all UI")

Call sites split into two patterns to preserve UX:

- **Transient → toast:** every `alert(...)` and ad-hoc success notification
  (including the self-rolled green toast and the inline red sync-error text in
  `accounts/page.tsx`) → `notifyError` / `notifySuccess`. Sync errors detected in
  `pollSyncStatus` go through `notifyError(resolveError(entry))`.
- **Inline forms stay inline:** `setError(...)` sites (TradeModal, cTrader connect,
  auth pages, partner, mentor, billing…) keep their inline UI but source the text
  from `getErrorMessage(err)`.

The exhaustive call-site list is enumerated during planning (dozens across many
files) and migrated file-by-file.

## Error handling & edge cases

- Unknown `code` from backend → show backend `message` (already safe) or generic
  localized text; never crash.
- `resolveError` accepts both the new `{code, message}` object **and** a legacy
  plain string for any stale `account_errors`.
- `scrub()` is the safety net for any path that still forwards free text.
- Sentry/logs path is unchanged and always runs before sanitization.

## Testing

**Backend (pytest):**
- `safe_broker_error` for each broker class (Binance `-2015`/`-2014`/`-1021`/unknown,
  Bybit retCodes, MT5 tuples, generic).
- **Critical:** feed the real `-2015` message containing `45.77.88.42` and assert
  the output `message` contains **no** IP.
- `scrub()` removes IPv4/IPv6 and secret-looking tokens.

**Frontend (jest):**
- `resolveError` over axios error / our object / sync-status entry / network /
  plain string.
- `getErrorMessage` localizes RU and EN.
- An IP-containing string never survives to the rendered message.

## Rollout / migration notes

- The `/accounts/sync-status` response shape change (`error`/`account_errors`
  string → `{code, message}`) is **breaking**; backend and frontend ship together
  in one change. `resolveError` tolerating plain strings covers any in-flight
  stale data.
- No DB schema change — no migration needed.

## Open items / follow-ups

- Optional Sentry fingerprint-by-code grouping.
- Broader backend audit of all `str(e)` leak points can extend beyond the four
  sync modules in a follow-up if the initial grep surfaces many.
