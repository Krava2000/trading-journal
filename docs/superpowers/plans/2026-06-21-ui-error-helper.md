# UI Error Helper Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A single, security-aware error helper used for all UI error output, with broker exceptions sanitized server-side so sensitive data (server IP, credentials, paths) never crosses the wire.

**Architecture:** Backend maps any broker/sync exception to a wire-safe `{code, message, params?}` via a new `backend/safe_errors.py`; Sentry/logs still receive the full raw exception. The frontend's new `lib/errors.ts` resolves any error (our object, axios error, network, legacy string) to a localized message and shows it via `sonner` toasts (transient) or returns it for inline form display. All existing `alert()` and inline-error sites migrate to this helper.

**Tech Stack:** FastAPI/SQLAlchemy (backend), Next.js 16 + React 19 + TanStack Query + Zustand (frontend), `sonner` (new dep), jest/ts-jest (frontend tests), pytest (backend tests).

## Global Constraints

- **Commit policy (user standing rule):** Do NOT commit between tasks. Implement all tasks, run focused tests, then a **single batch commit** — and only when the user explicitly asks. Never `git push`/`git commit` without an explicit request. The "Commit" steps below are deferred to the final task.
- **Focused tests only (user standing rule):** Run focused tests on the changed area, NOT the full suite, after each task.
- **Russian UI copy:** plain Russian, no dev-slang calques (no «попап», «пикер», «скоуп», «пермишены»). Terms like «API-ключ», «IP», «Binance» are fine.
- **Backend Python interpreter:** `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe`. Run backend tests from `backend/` with `pytest`.
- **Sanitization invariant:** raw exception text is captured by Sentry/logs BEFORE the sanitized value is produced, and the raw value is never placed in any HTTP response body.
- **Safe-error contract:** `{"code": str, "message": str, "params"?: dict[str, str|int]}`. `message` is safe English (fallback); `code` is the stable key the frontend localizes via `errors.<code>`; `params` interpolates into the localized string.

---

### Task 1: Backend `safe_errors.py` — the sanitizing mapper

**Files:**
- Create: `backend/safe_errors.py`
- Test: `backend/tests/test_safe_errors.py`

**Interfaces:**
- Produces: `safe_broker_error(exc: Exception, broker: str | None = None) -> dict` returning `{"code": str, "message": str}` and optionally `"params": dict`. `scrub(text: str) -> str`.

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_safe_errors.py`:

```python
import json
import pytest

from backend.safe_errors import safe_broker_error, scrub


def _binance_exc(code: int, msg: str):
    """Build a real python-binance BinanceAPIException(response, status_code, text)."""
    from binance.exceptions import BinanceAPIException

    class _Resp:
        text = ""
        status_code = 400

    return BinanceAPIException(_Resp(), 400, json.dumps({"code": code, "msg": msg}))


# ── The headline security case ────────────────────────────────────────────
def test_binance_2015_strips_ip():
    raw = "Invalid API-key, IP, or permissions for action, request ip: 45.77.88.42"
    out = safe_broker_error(_binance_exc(-2015, raw), "binance")
    assert out["code"] == "binance_invalid_key_ip_perms"
    assert "45.77.88.42" not in out["message"]
    assert "request ip" not in out["message"].lower()


def test_binance_bad_signature():
    out = safe_broker_error(_binance_exc(-1022, "Signature for this request is not valid."), "binance")
    assert out["code"] == "binance_bad_signature"


def test_binance_unknown_code_is_generic_no_raw_text():
    raw = "Some new failure mode mentioning C:\\\\Users\\\\Krava\\\\secret and ip 10.0.0.5"
    out = safe_broker_error(_binance_exc(-9999, raw), "binance")
    assert out["code"] == "binance_api_error"
    # Never echo the raw text for unknown codes.
    assert "secret" not in out["message"]
    assert "10.0.0.5" not in out["message"]
    assert out.get("params", {}).get("code") == -9999


def test_mt5_auth_failed_classified():
    out = safe_broker_error(RuntimeError("No account info: (-6, 'Terminal: Authorization failed')"), "mt5")
    assert out["code"] == "mt5_auth_failed"


def test_bybit_ip_message_strips_ip():
    out = safe_broker_error(
        RuntimeError("Bybit API error: Unmatched IP, please check your API key's bound IP 1.2.3.4"),
        "bybit",
    )
    assert out["code"] == "bybit_ip"
    assert "1.2.3.4" not in out["message"]


def test_generic_unknown():
    out = safe_broker_error(ValueError("boom"), None)
    assert out["code"] == "unknown"
    assert "boom" not in out["message"]


def test_scrub_removes_ipv4_and_ipv6():
    assert "45.77.88.42" not in scrub("request ip: 45.77.88.42")
    assert "fe80::1" not in scrub("host fe80::1 failed")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest tests/test_safe_errors.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'backend.safe_errors'`

- [ ] **Step 3: Write the implementation**

Create `backend/safe_errors.py`:

```python
"""Map broker/sync exceptions to wire-safe {code, message, params?} dicts.

The frontend localizes `code` via i18n `errors.<code>`; `message` is a safe
English fallback. Sensitive details (IP, credentials, paths) are never returned.
Full raw exceptions still go to Sentry/logs at the call site, BEFORE this runs.
"""
from __future__ import annotations

import re

# IPv4 + a loose IPv6 matcher; good enough to redact accidental leaks.
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_IPV6 = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}\b")
# Long hex/base64-ish tokens that look like keys/secrets.
_SECRET = re.compile(r"\b[A-Za-z0-9+/_-]{32,}\b")


def scrub(text: str) -> str:
    """Last-resort redaction for any text we choose to forward to the client."""
    if not text:
        return text
    text = _IPV4.sub("[redacted]", text)
    text = _IPV6.sub("[redacted]", text)
    text = _SECRET.sub("[redacted]", text)
    return text


# code -> (frontend code, safe English message)
_BINANCE_CODES: dict[int, tuple[str, str]] = {
    -2015: ("binance_invalid_key_ip_perms",
            "Binance rejected the key: invalid API key, IP restriction, or insufficient permissions."),
    -2014: ("binance_bad_signature", "Invalid Binance API key or secret."),
    -1022: ("binance_bad_signature", "Invalid Binance API key or secret."),
    -1021: ("binance_clock_skew", "Server time is out of sync with Binance. Try again."),
}

# (substring, frontend code, safe English message) — best-effort classifiers.
_MT5_PATTERNS: list[tuple[str, str, str]] = [
    ("authorization failed", "mt5_auth_failed", "MT5 authorization failed — check login, password and server."),
    ("no account info", "mt5_auth_failed", "MT5 authorization failed — check login, password and server."),
    ("could not connect", "mt5_not_connected", "MT5 terminal is not connected. Try again later."),
    ("not connected", "mt5_not_connected", "MT5 terminal is not connected. Try again later."),
    ("-10005", "mt5_ipc_timeout", "MT5 terminal timed out. Try again."),
    ("ipc timeout", "mt5_ipc_timeout", "MT5 terminal timed out. Try again."),
]

_BYBIT_PATTERNS: list[tuple[str, str, str]] = [
    ("unmatched ip", "bybit_ip", "This IP isn't allowed in the Bybit key settings."),
    ("bound ip", "bybit_ip", "This IP isn't allowed in the Bybit key settings."),
    ("permission", "bybit_no_permission", "The Bybit key lacks the required permission."),
    ("invalid", "bybit_bad_key", "Invalid Bybit API key or signature."),
    ("api key", "bybit_bad_key", "Invalid Bybit API key or signature."),
    ("rate limit", "rate_limited", "Too many requests. Wait a moment and try again."),
]

_GENERIC: dict[str | None, tuple[str, str]] = {
    "binance": ("binance_api_error", "Binance API error. Check the key and permissions."),
    "bybit": ("bybit_error", "Bybit API error. Check the key and permissions."),
    "mt5": ("mt5_error", "MT5 error. Try again."),
    "ctrader": ("ctrader_error", "cTrader sync error. Try again later."),
    None: ("unknown", "Something went wrong. Please try again."),
}


def _infer_broker(exc: Exception) -> str | None:
    name = type(exc).__name__
    if name == "BinanceAPIException":
        return "binance"
    return None


def safe_broker_error(exc: Exception, broker: str | None = None) -> dict:
    broker = broker or _infer_broker(exc)

    if broker == "binance":
        code = getattr(exc, "code", None)
        if isinstance(code, int) and code in _BINANCE_CODES:
            fe, msg = _BINANCE_CODES[code]
            return {"code": fe, "message": msg}
        fe, msg = _GENERIC["binance"]
        out = {"code": fe, "message": msg}
        if isinstance(code, int):
            out["params"] = {"code": code}
        return out

    if broker in ("mt5", "bybit"):
        patterns = _MT5_PATTERNS if broker == "mt5" else _BYBIT_PATTERNS
        low = str(exc).lower()
        for sub, fe, msg in patterns:
            if sub in low:
                return {"code": fe, "message": msg}
        fe, msg = _GENERIC[broker]
        return {"code": fe, "message": msg}

    fe, msg = _GENERIC.get(broker, _GENERIC[None])
    return {"code": fe, "message": msg}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && pytest tests/test_safe_errors.py -v`
Expected: PASS (all tests)

---

### Task 2: Wire `safe_broker_error` into the four sync modules

**Files:**
- Modify: `backend/binance_sync.py:642,657,662`
- Modify: `backend/bybit_sync.py:367-395` (add status lifecycle — it currently never sets status)
- Modify: `backend/mt5_sync.py:824`
- Modify: `backend/ctrader_sync.py:457,468,470`
- Test: `backend/tests/test_safe_errors_wiring.py`

**Interfaces:**
- Consumes: `safe_broker_error` from Task 1.
- Produces: `sync_status["error"]` and `sync_status["account_errors"][aid]` become `{code, message, params?}` dicts (were plain strings). `get_status()` returns them unchanged.

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_safe_errors_wiring.py`:

```python
import json
import sys
from unittest.mock import patch, MagicMock

# Mock MetaTrader5 so importing mt5_sync works in CI.
if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()


def _binance_exc(code, msg):
    from binance.exceptions import BinanceAPIException

    class _Resp:
        text = ""
        status_code = 400

    return BinanceAPIException(_Resp(), 400, json.dumps({"code": code, "msg": msg}))


def test_binance_sync_status_error_is_safe_dict():
    from backend import binance_sync

    raw = "Invalid API-key, IP, or permissions for action, request ip: 45.77.88.42"
    acc = MagicMock()
    acc.name = "acc1"
    acc.user_id = 1

    with patch.object(binance_sync, "SessionLocal") as SL, \
         patch.object(binance_sync, "_sync_one", side_effect=_binance_exc(-2015, raw)), \
         patch.object(binance_sync, "_notify"):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = acc
        SL.return_value = db
        binance_sync.sync_accounts_now([1], days=30)

    status = binance_sync.get_status()
    assert status["state"] == "error"
    assert isinstance(status["error"], dict)
    assert status["error"]["code"] == "binance_invalid_key_ip_perms"
    assert "45.77.88.42" not in json.dumps(status["error"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest tests/test_safe_errors_wiring.py -v`
Expected: FAIL — `status["error"]` is the raw string containing the IP.

- [ ] **Step 3: Edit `backend/binance_sync.py`**

At the top of `sync_accounts_now` (line 642), widen the type and add the import:

```python
    last_synced: dict = {}
    err: dict | None = None
    from .safe_errors import safe_broker_error
```

Replace the except block (line 654-657):

```python
        except Exception as e:
            logger.error(f"[Binance][{account.name if account else aid}] FAILED: {e}", exc_info=True)
            sentry_sdk.capture_exception(e)
            err = safe_broker_error(e, "binance")
```

(Line 662 `_update_status(... error=err)` is unchanged — `err` is now a dict.)

- [ ] **Step 4: Edit `backend/mt5_sync.py`** (line 820-824)

```python
            except Exception as e:
                logger.error(f"[sync] [{account.name if account else aid}] FAILED: {e}", exc_info=True)
                sentry_sdk.capture_exception(e)
                from .safe_errors import safe_broker_error
                with _status_lock:
                    sync_status["account_errors"][aid] = safe_broker_error(e, "mt5")
                _notify(user_id or (account.user_id if account else 0), "accounts")
```

- [ ] **Step 5: Edit `backend/ctrader_sync.py`** (lines 457, 468)

Line 457: `err: dict | None = None`
Line 462-468 except block:

```python
            except Exception as e:
                db.rollback()
                logger.exception("cTrader manual sync crashed for acc=%s", acc.id)
                sentry_sdk.capture_exception(e)
                from .safe_errors import safe_broker_error
                err = safe_broker_error(e, "ctrader")
```

(Line 470 `_update_status(... error=err)` unchanged.)

- [ ] **Step 6: Edit `backend/bybit_sync.py`** — add the missing status lifecycle (lines 367-395)

Bybit's `sync_accounts_now` currently never updates `sync_status`, so its errors are invisible. Add it:

```python
def sync_accounts_now(account_ids: list[int], days: int = None):
    """Sync specific Bybit accounts immediately. Called from API endpoint."""
    import sentry_sdk
    from .observability import set_sentry_component
    from .safe_errors import safe_broker_error
    set_sentry_component("bybit_sync")

    from .database import SessionLocal
    from .models import Account

    logger.info(f"[Bybit] Starting sync for {len(account_ids)} account(s): {account_ids}, days={days}")
    _update_status(state="syncing", accounts_total=len(account_ids), accounts_done=0, error=None, current_account=None)
    last_synced: dict = {}
    err: dict | None = None

    for i, aid in enumerate(account_ids):
        db = SessionLocal()
        try:
            account = db.query(Account).filter(Account.id == aid).first()
            if not account:
                logger.warning(f"[Bybit] Account id={aid} not found, skipping")
                continue
            _update_status(current_account=account.name, accounts_done=i)
            new = _sync_one(db, account, last_synced, days=days)
            _notify(account.user_id, "all")
        except Exception as e:
            logger.error(f"[Bybit][{account.name if account else aid}] FAILED: {e}", exc_info=True)
            sentry_sdk.capture_exception(e)
            err = safe_broker_error(e, "bybit")
        finally:
            db.close()

    logger.info(f"[Bybit] Finished sync")
    _update_status(state="error" if err else "idle", current_account=None, accounts_done=len(account_ids), error=err)
```

- [ ] **Step 7: Update the docstring comment in `mt5_sync.py:42`**

```python
    "account_errors": {},     # {account_id: {code, message, params?}}
```

- [ ] **Step 8: Run tests to verify they pass**

Run: `cd backend && pytest tests/test_safe_errors_wiring.py tests/test_binance_sync.py tests/test_sync.py -v`
Expected: PASS. (If any existing test asserted on a raw string error, update it to assert on the dict shape.)

---

### Task 3: Backend audit — close other raw-exception leak points

**Files:**
- Modify: any router that forwards `str(e)` to the client (discovered via grep).

**Interfaces:**
- Consumes: `safe_broker_error` / `scrub` from Task 1.

- [ ] **Step 1: Enumerate leak points**

Run (Grep tool, or):
`cd backend && grep -rn "detail=str(e)\|detail=f\".*{e}\|HTTPException(.*str(e)" routers/ *.py`

- [ ] **Step 2: For each hit that returns raw exception text to the client, replace with a safe message**

Pattern — replace:

```python
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
```

with:

```python
    except Exception as e:
        import sentry_sdk
        sentry_sdk.capture_exception(e)
        logger.error("...", exc_info=True)
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
```

Leave already-safe static `HTTPException` details (e.g. "No Binance credentials", "Account exceeds plan limit") unchanged.

- [ ] **Step 3: Run focused tests for any touched router**

Run: `cd backend && pytest tests/test_accounts.py -v`
Expected: PASS. (Add focused tests only if a touched endpoint had none.)

---

### Task 4: Frontend — install `sonner` and mount a themed `<Toaster/>`

**Files:**
- Modify: `frontend/package.json` (via npm install)
- Create: `frontend/components/ui/toaster.tsx`
- Modify: `frontend/providers/QueryProvider.tsx:1-12`

**Interfaces:**
- Produces: `<AppToaster/>` mounted app-wide; `toast` from `sonner` is now usable by `lib/errors.ts` (Task 6).

- [ ] **Step 1: Install sonner**

Run: `cd frontend && npm install sonner`
Expected: `sonner` added to `dependencies`; `npm ls sonner` resolves.

- [ ] **Step 2: Create the themed wrapper**

Create `frontend/components/ui/toaster.tsx`:

```tsx
"use client";
import { Toaster } from "sonner";
import { useThemeStore } from "@/store/theme";

export function AppToaster() {
  const theme = useThemeStore((s) => s.theme);
  return (
    <Toaster
      theme={theme}
      position="bottom-right"
      richColors
      closeButton
      toastOptions={{
        style: {
          background: "var(--card)",
          color: "var(--card-foreground)",
          border: "1px solid var(--border)",
        },
      }}
    />
  );
}
```

- [ ] **Step 3: Mount it in the provider**

Edit `frontend/providers/QueryProvider.tsx`:

```tsx
"use client";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@/lib/queryClient";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { AppToaster } from "@/components/ui/toaster";

export default function QueryProvider({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={queryClient}>
      <ConfirmProvider>{children}</ConfirmProvider>
      <AppToaster />
    </QueryClientProvider>
  );
}
```

- [ ] **Step 4: Verify it compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: no new errors.

---

### Task 5: Frontend i18n — headless `translate()` + `errors.*` keys

**Files:**
- Modify: `frontend/lib/i18n.ts` (add `translate` export; add `errors.*` keys to both `ru` and `en` blocks after `"partner.errors.pendingExists"`)
- Modify: `frontend/lib/useT.ts` (use the shared `translate`)
- Test: `frontend/__tests__/i18n.test.ts`

**Interfaces:**
- Produces: `translate(lang: Lang, key: string, params?: Record<string, string | number>): string`.

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/i18n.test.ts`:

```ts
import { translate } from "@/lib/i18n";

describe("translate", () => {
  it("localizes a known error code in RU and EN", () => {
    expect(translate("ru", "errors.binance_invalid_key_ip_perms")).toContain("Binance");
    expect(translate("en", "errors.binance_invalid_key_ip_perms")).toContain("Binance");
    expect(translate("ru", "errors.binance_invalid_key_ip_perms")).not.toEqual(
      translate("en", "errors.binance_invalid_key_ip_perms")
    );
  });

  it("interpolates params", () => {
    expect(translate("en", "errors.binance_api_error", { code: -1003 })).toContain("-1003");
  });

  it("falls back to the key when missing", () => {
    expect(translate("en", "errors.__nope__")).toBe("errors.__nope__");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx jest __tests__/i18n.test.ts`
Expected: FAIL — `translate` is not exported.

- [ ] **Step 3: Add `translate` to `frontend/lib/i18n.ts`**

At the end of the file (after the `translations` object):

```ts
export function translate(
  lang: Lang,
  key: string,
  params?: Record<string, string | number>,
): string {
  let str = translations[lang][key] ?? key;
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      str = str.replaceAll(`{${k}}`, String(v));
    }
  }
  return str;
}
```

- [ ] **Step 4: Add `errors.*` keys** in the `ru` block (after `"partner.errors.pendingExists": "..."` at ~line 1765):

```ts
    // Error helper (errors.<code>)
    "errors.network": "Нет связи с сервером. Проверьте подключение к интернету.",
    "errors.server": "Ошибка на сервере. Мы уже разбираемся, повторите позже.",
    "errors.unknown": "Не удалось выполнить операцию. Повторите попытку.",
    "errors.demo_readonly": "Демо-счёт доступен только для просмотра. Зарегистрируйтесь, чтобы пользоваться всеми функциями.",
    "errors.forbidden": "Недостаточно прав для этого действия.",
    "errors.rate_limited": "Слишком много запросов. Подождите немного и повторите.",
    "errors.binance_invalid_key_ip_perms": "Binance отклонил ключ: неверный API-ключ, ограничение по IP или недостаточно прав.",
    "errors.binance_bad_signature": "Неверный API-ключ или секрет Binance.",
    "errors.binance_clock_skew": "Время сервера рассинхронизировано с Binance. Повторите попытку.",
    "errors.binance_api_error": "Ошибка Binance API (код {code}). Проверьте ключ и права.",
    "errors.bybit_bad_key": "Неверный API-ключ или подпись Bybit.",
    "errors.bybit_no_permission": "У ключа Bybit нет нужных прав.",
    "errors.bybit_ip": "IP-адрес не разрешён в настройках ключа Bybit.",
    "errors.bybit_error": "Ошибка Bybit API. Проверьте ключ и права.",
    "errors.mt5_auth_failed": "MT5 не авторизовался — проверьте логин, пароль и сервер.",
    "errors.mt5_ipc_timeout": "Терминал MT5 не ответил вовремя. Повторите попытку.",
    "errors.mt5_not_connected": "Терминал MT5 не подключён. Повторите попытку позже.",
    "errors.mt5_error": "Ошибка MT5. Повторите попытку.",
    "errors.ctrader_error": "Ошибка синхронизации cTrader. Повторите попытку позже.",
```

And the matching `en` block (after `"partner.errors.pendingExists": "..."` at ~line 3565):

```ts
    // Error helper (errors.<code>)
    "errors.network": "Cannot reach the server. Check your internet connection.",
    "errors.server": "Server error. We're on it — try again later.",
    "errors.unknown": "Something went wrong. Please try again.",
    "errors.demo_readonly": "The demo account is read-only. Sign up to use all features.",
    "errors.forbidden": "You don't have permission for this action.",
    "errors.rate_limited": "Too many requests. Wait a moment and try again.",
    "errors.binance_invalid_key_ip_perms": "Binance rejected the key: invalid API key, IP restriction, or insufficient permissions.",
    "errors.binance_bad_signature": "Invalid Binance API key or secret.",
    "errors.binance_clock_skew": "Server time is out of sync with Binance. Try again.",
    "errors.binance_api_error": "Binance API error (code {code}). Check the key and permissions.",
    "errors.bybit_bad_key": "Invalid Bybit API key or signature.",
    "errors.bybit_no_permission": "The Bybit key lacks the required permission.",
    "errors.bybit_ip": "This IP isn't allowed in the Bybit key settings.",
    "errors.bybit_error": "Bybit API error. Check the key and permissions.",
    "errors.mt5_auth_failed": "MT5 authorization failed — check login, password and server.",
    "errors.mt5_ipc_timeout": "MT5 terminal timed out. Try again.",
    "errors.mt5_not_connected": "MT5 terminal is not connected. Try again later.",
    "errors.mt5_error": "MT5 error. Try again.",
    "errors.ctrader_error": "cTrader sync error. Try again later.",
```

- [ ] **Step 5: Refactor `useT.ts` to use `translate` (DRY)**

Edit `frontend/lib/useT.ts`:

```ts
import { useCallback } from "react";
import { useLangStore } from "@/store/lang";
import { translate } from "@/lib/i18n";

export function useT() {
  const lang = useLangStore((s) => s.lang);
  return useCallback(
    (key: string, params?: Record<string, string | number>) => translate(lang, key, params),
    [lang],
  );
}
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd frontend && npx jest __tests__/i18n.test.ts`
Expected: PASS.

---

### Task 6: Frontend `lib/errors.ts` — resolver + presenters

**Files:**
- Create: `frontend/lib/errors.ts`
- Test: `frontend/__tests__/errors.test.ts`

**Interfaces:**
- Consumes: `translate` (Task 5), `toast` from `sonner` (Task 4), `useLangStore`.
- Produces:
  - `resolveError(err: unknown, fallbackKey?: string): { code: string; message: string; severity: "error" | "warning" | "info" }`
  - `notifyError(err: unknown, fallbackKey?: string): void`
  - `notifySuccess(key: string, params?: Record<string, string | number>): void`
  - `notifyInfo(key: string, params?: Record<string, string | number>): void`
  - `getErrorMessage(err: unknown, fallbackKey?: string): string`

- [ ] **Step 1: Write the failing test**

Create `frontend/__tests__/errors.test.ts`:

```ts
import { resolveError, getErrorMessage, notifyError } from "@/lib/errors";
import { useLangStore } from "@/store/lang";

jest.mock("sonner", () => ({
  toast: { error: jest.fn(), success: jest.fn(), message: jest.fn() },
}));
import { toast } from "sonner";

beforeEach(() => {
  useLangStore.setState({ lang: "en" });
  jest.clearAllMocks();
});

describe("resolveError", () => {
  it("localizes a backend {code,message} object", () => {
    const r = resolveError({ code: "binance_invalid_key_ip_perms", message: "raw EN" });
    expect(r.code).toBe("binance_invalid_key_ip_perms");
    expect(r.message).toContain("Binance");
  });

  it("interpolates params from the object", () => {
    const r = resolveError({ code: "binance_api_error", message: "x", params: { code: -1003 } });
    expect(r.message).toContain("-1003");
  });

  it("maps an axios 403 demo response", () => {
    const r = resolveError({ isAxiosError: true, response: { status: 403, data: { detail: "Demo account is read-only" } } });
    expect(r.code).toBe("demo_readonly");
  });

  it("uses a safe backend detail for an axios 400", () => {
    const r = resolveError({ isAxiosError: true, response: { status: 400, data: { detail: "No Binance credentials" } } });
    expect(r.message).toBe("No Binance credentials");
  });

  it("maps a network error (no response)", () => {
    const r = resolveError({ isAxiosError: true, request: {}, response: undefined });
    expect(r.code).toBe("network");
  });

  it("accepts a legacy plain string", () => {
    const r = resolveError("boom");
    expect(r.code).toBe("unknown");
  });

  it("never surfaces an IP from a stray string", () => {
    const r = resolveError("request ip: 45.77.88.42");
    expect(r.message).not.toContain("45.77.88.42");
  });
});

describe("presenters", () => {
  it("notifyError calls toast.error with the localized message", () => {
    notifyError({ code: "mt5_auth_failed", message: "x" });
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect((toast.error as jest.Mock).mock.calls[0][0]).toContain("MT5");
  });

  it("getErrorMessage returns the localized string", () => {
    expect(getErrorMessage({ code: "bybit_no_permission", message: "x" })).toContain("Bybit");
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx jest __tests__/errors.test.ts`
Expected: FAIL — `lib/errors` does not exist.

- [ ] **Step 3: Write the implementation**

Create `frontend/lib/errors.ts`:

```ts
import { toast } from "sonner";
import { useLangStore } from "@/store/lang";
import { translate } from "@/lib/i18n";

type Severity = "error" | "warning" | "info";
type Resolved = { code: string; message: string; severity: Severity };

// Strip an IPv4 from any free string we did not curate, as a frontend safety net.
const IPV4 = /\b\d{1,3}(?:\.\d{1,3}){3}\b/g;

function lang() {
  return useLangStore.getState().lang;
}

function localize(code: string, fallbackMessage: string, params?: Record<string, string | number>): string {
  const key = `errors.${code}`;
  const translated = translate(lang(), key, params);
  // translate() returns the key verbatim when missing — fall back to backend message.
  if (translated !== key) return translated;
  return (fallbackMessage || translate(lang(), "errors.unknown")).replace(IPV4, "[redacted]");
}

function isAxiosLike(e: unknown): e is { isAxiosError?: boolean; response?: { status?: number; data?: { detail?: unknown } }; request?: unknown } {
  return typeof e === "object" && e !== null && ("isAxiosError" in e || "response" in e || "request" in e);
}

export function resolveError(err: unknown, fallbackKey?: string): Resolved {
  // 1. Our structured {code, message, params?}
  if (typeof err === "object" && err !== null && "code" in err && typeof (err as { code: unknown }).code === "string") {
    const o = err as { code: string; message?: string; params?: Record<string, string | number> };
    return { code: o.code, message: localize(o.code, o.message ?? "", o.params), severity: "error" };
  }

  // 2. Axios error
  if (isAxiosLike(err)) {
    const status = err.response?.status;
    const detail = err.response?.data?.detail;
    if (status === 403 && detail === "Demo account is read-only") {
      return { code: "demo_readonly", message: localize("demo_readonly", ""), severity: "warning" };
    }
    if (err.response === undefined && err.request) {
      return { code: "network", message: localize("network", ""), severity: "error" };
    }
    if (typeof status === "number" && status >= 500) {
      return { code: "server", message: localize("server", ""), severity: "error" };
    }
    if (status === 429) {
      return { code: "rate_limited", message: localize("rate_limited", ""), severity: "warning" };
    }
    if (typeof detail === "string" && detail) {
      // Backend details are already sanitized; still run the IP safety net.
      return { code: "server", message: detail.replace(IPV4, "[redacted]"), severity: "error" };
    }
  }

  // 3. Fallback (legacy string or anything else)
  const fb = fallbackKey ?? "errors.unknown";
  return { code: "unknown", message: translate(lang(), fb).replace(IPV4, "[redacted]"), severity: "error" };
}

export function notifyError(err: unknown, fallbackKey?: string): void {
  const { message, severity } = resolveError(err, fallbackKey);
  if (severity === "warning") toast.message(message);
  else toast.error(message);
}

export function notifySuccess(key: string, params?: Record<string, string | number>): void {
  toast.success(translate(lang(), key, params));
}

export function notifyInfo(key: string, params?: Record<string, string | number>): void {
  toast.message(translate(lang(), key, params));
}

export function getErrorMessage(err: unknown, fallbackKey?: string): string {
  return resolveError(err, fallbackKey).message;
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npx jest __tests__/errors.test.ts`
Expected: PASS.

---

### Task 7: Frontend `lib/api.ts` — route the interceptor through the helper

**Files:**
- Modify: `frontend/lib/api.ts:18-31`

**Interfaces:**
- Consumes: `notifyError` (Task 6).

- [ ] **Step 1: Edit the response interceptor**

```ts
import axios from "axios";
import { useMentorStore } from "@/store/mentor";
import { notifyError } from "@/lib/errors";

// ... (request interceptor unchanged) ...

// Global response error handler
api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (typeof window !== "undefined") {
      if (err.response?.status === 401 && !err.config?.url?.startsWith("/auth/")) {
        window.location.href = "/login";
      } else if (err.response?.status === 403 && err.response?.data?.detail === "Demo account is read-only") {
        notifyError(err);
      }
    }
    return Promise.reject(err);
  }
);
```

- [ ] **Step 2: Verify it compiles**

Run: `cd frontend && npx tsc --noEmit`
Expected: no new errors.

Note: importing `lib/errors` (which imports `sonner`) into `lib/api.ts` is safe — `notifyError` only touches `toast` when called, and the `<Toaster/>` is mounted (Task 4).

---

### Task 8: Sweep — accounts page (reference migration)

**Files:**
- Modify: `frontend/app/dashboard/accounts/page.tsx` (sync/connect handlers ~419-492; `pollSyncStatus` 433-458; custom toast state 374 + render 1190-1207)

**Interfaces:**
- Consumes: `notifyError`, `notifySuccess` (Task 6).

- [ ] **Step 1: Replace `alert(...)` in the three handlers**

In `syncAll`, `connectMt5`, `connectExchange`, replace each:

```ts
    } catch (e: any) {
      alert(e?.response?.data?.detail || t("accounts.syncError"));
      setSyncing(null);
    }
```

with:

```ts
    } catch (e) {
      notifyError(e, "accounts.syncError");
      setSyncing(null);
    }
```

(Use `"accounts.connectError"` as the fallback key in `connectMt5`/`connectExchange`.) Add `import { notifyError, notifySuccess } from "@/lib/errors";` at the top.

- [ ] **Step 2: Surface async sync errors from the poll as toasts**

In `pollSyncStatus`, where `data.account_errors` is handled (lines 446-447), route them through the helper in addition to the existing inline state:

```ts
        if (data.account_errors && Object.keys(data.account_errors).length > 0) {
          setSyncErrors(
            Object.fromEntries(
              Object.entries(data.account_errors).map(([k, v]) => [k, getErrorMessage(v)]),
            ),
          );
          Object.values(data.account_errors).forEach((v) => notifyError(v));
        }
        if (data.error) notifyError(data.error);
```

Change `syncErrors` state type (line 372) to `Record<string, string>` is unchanged — values are now localized strings from `getErrorMessage`. Update the import to include `getErrorMessage`.

- [ ] **Step 3: Replace the hand-rolled success toast with `notifySuccess`**

Where account creation shows the custom toast (lines 289-307), keep the action-button branch but for the simple message case use `notifySuccess("accounts.created")`. Remove the custom `toast` state (line 374) and its render block (lines 1190-1207) **only if** no remaining call site needs the action button; otherwise keep the custom toast solely for the "Sync now" action variant and use `notifySuccess` everywhere else. (Decision left to implementer based on whether sonner's action API is wired; sonner supports `toast.success(msg, { action: { label, onClick } })`, so the action variant can move to sonner too:)

```ts
        notifySuccess("accounts.created");
        // or, with action:
        // toast.success(t("accounts.created"), { action: { label: t("accounts.syncNow"), onClick: () => connectMt5(newAcc.id) } });
```

- [ ] **Step 4: Verify**

Run: `cd frontend && npx tsc --noEmit && npx jest`
Expected: no new type errors; existing tests pass.

---

### Task 9: Sweep — remaining `alert()` and inline-error sites

**Files (enumerate via grep; known from exploration):**
- `frontend/components/TradeModal.tsx` (inline `setError`)
- `frontend/app/dashboard/trades/page.tsx` (`.catch` → detail)
- `frontend/app/dashboard/partner/page.tsx` (inline error mapping ~351)
- `frontend/app/dashboard/mentor/page.tsx` (~49, 72)
- auth pages (`login/`, `register/`, `forgot-password/`, `reset-password/`)
- billing, calculator, trading, journal, rules, confluences, settings — any `alert(` hit

**Recipe (apply per grep hit):**

- **Transient `alert(...)`** → `notifyError(e, "<existing fallback key>")` (errors) or `notifySuccess("<key>")` (success).
- **Inline `setError(...)`** that derived text from `err.response?.data?.detail` → `setError(getErrorMessage(err, "<existing fallback key>"))`. Keep the inline UI; only change the text source.
- **String-sniffing branches** (e.g. partner page `detail?.includes("insufficient")`) — leave the business mapping, but the final generic branch uses `getErrorMessage(e)`.

- [ ] **Step 1: Enumerate**

Run (Grep tool): pattern `alert\(` and `\.data\?\.detail` across `frontend/app` and `frontend/components` (exclude `node_modules`).

- [ ] **Step 2: Migrate each file** following the recipe. Add `import { notifyError, notifySuccess, getErrorMessage } from "@/lib/errors";` where used.

- [ ] **Step 3: Verify no stray `alert(` remain in app code**

Run (Grep tool): pattern `alert\(` in `frontend/app` + `frontend/components`.
Expected: no error/success alerts remain (browser `confirm()`/intentional ones, if any, are out of scope).

- [ ] **Step 4: Verify build + lint + tests**

Run: `cd frontend && npx tsc --noEmit && npm run lint && npx jest`
Expected: clean.

---

### Task 10: Final verification + single batch commit

- [ ] **Step 1: Backend focused tests**

Run: `cd backend && pytest tests/test_safe_errors.py tests/test_safe_errors_wiring.py tests/test_binance_sync.py tests/test_sync.py -v`
Expected: PASS.

- [ ] **Step 2: Frontend focused tests + types + lint**

Run: `cd frontend && npx jest __tests__/errors.test.ts __tests__/i18n.test.ts && npx tsc --noEmit && npm run lint`
Expected: PASS / clean.

- [ ] **Step 3: Manual smoke (optional, via preview)**

Trigger a Binance sync with a bad key on a dev account; confirm the toast shows the localized "invalid key / IP restriction / permissions" message and the Network tab response contains no IP.

- [ ] **Step 4: Single batch commit — ONLY when the user explicitly asks**

Per the user's standing rules (no commits between tasks; no commit/push without an explicit request), do NOT commit automatically. When the user requests it:

```bash
git add backend/safe_errors.py backend/tests/test_safe_errors*.py backend/binance_sync.py backend/bybit_sync.py backend/mt5_sync.py backend/ctrader_sync.py backend/routers/ frontend/lib/errors.ts frontend/lib/i18n.ts frontend/lib/useT.ts frontend/lib/api.ts frontend/components/ui/toaster.tsx frontend/providers/QueryProvider.tsx frontend/app frontend/components frontend/package.json frontend/package-lock.json frontend/__tests__/errors.test.ts frontend/__tests__/i18n.test.ts
git commit -m "feat(errors): unified, security-aware UI error helper + sonner toasts

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**Spec coverage:**
- Backend `safe_errors.py` + tables + `scrub` → Task 1. ✓
- Wire into 4 sync modules + `/sync-status` shape change + Sentry-keeps-raw → Task 2. ✓
- Backend audit of other `str(e)` leaks → Task 3. ✓
- `lib/errors.ts` core + presenters, usable outside React → Task 6. ✓
- sonner + `<Toaster/>` themed → Task 4. ✓
- `api.ts` interceptor → Task 7. ✓
- `errors.*` i18n RU/EN + headless translate → Task 5. ✓
- Universal sweep (transient→toast, inline→getErrorMessage) → Tasks 8–9. ✓
- Tests: backend `-2015`-no-IP, frontend resolve/localize/no-IP → Tasks 1, 6. ✓
- Rollout: backend+frontend ship together; legacy-string tolerance in `resolveError` → Task 6 test `accepts a legacy plain string`. ✓

**Placeholder scan:** Task 9 is a mechanical sweep with an explicit recipe + grep enumeration + per-file verification rather than literal per-line edits — intentional for a dozens-of-sites mechanical change, not a placeholder. Task 3 fixes are grep-discovered with an exact transformation pattern. All code-bearing steps show complete code.

**Type consistency:** `safe_broker_error(exc, broker)` returns `{code, message, params?}` consistently (Tasks 1, 2). Frontend contract `{code, message, params?}` matches in `resolveError` (Task 6) and i18n `{code}` interpolation (Task 5). `getErrorMessage`/`notifyError`/`notifySuccess` names consistent across Tasks 6–9.
