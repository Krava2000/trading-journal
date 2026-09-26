# Multi-currency: CNY + server-side conversion — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Users can hold CNY accounts and pick CNY as the display currency, and every amount converts correctly — per trade, on the server — even when accounts in different currencies are viewed together.

**Architecture:** A backend currency registry (`currencies.py`) and a shared FX cache (`fx_rates.py`) replace the hardcoded lists and the `main.py` rates cache. A per-request `FxScope` (`analytics_helpers.py`) turns "trade currency, else account currency" into a SQL `CASE` factor that `/trades/analytics`, the `/trades/` P&L filters/sort and the AI stats multiply into `NET_PNL`; responses name their currency. The frontend mirrors the registry (`lib/currencies.ts`), sends the display currency with analytics/trades requests, and makes the source currency a required argument of every conversion so no call site can silently assume USD again.

**Tech Stack:** FastAPI + SQLAlchemy 2.0 + Pydantic v2, Alembic, httpx; pytest on SQLite; Next.js 16 (App Router), TanStack Query, Zustand, jest + ts-jest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-09-26-multi-currency-cny-design.md`

## Global Constraints

- Pickable currencies are exactly `USD, EUR, GBP, CNY`; CNY's symbol is `¥`. Backend list `backend/currencies.py`, frontend mirror `frontend/lib/currencies.ts` — identical.
- Rates are per 1 USD from `https://open.er-api.com/v6/latest/USD`; refresh when older than 24h, at most one attempt per 5 min; `FALLBACK_RATES = {USD: 1.0, EUR: 0.92, GBP: 0.78, CNY: 7.2}` only until the first successful fetch.
- Stablecoins `USDT, USDC, BUSD, FDUSD`, unknown codes, `None` and `""` convert as USD. A trade's P&L currency = `trade.currency` if non-empty, else its account's currency, else USD.
- Conversion uses the current rate, never a trade-date rate.
- `currency` query param: must be in the registry (case-sensitive), else 422; default = the REQUESTER's `base_currency` (never the mentor-viewed student's).
- No schema change. One data-only Alembic revision `9c1e5a7d2f40` (down_revision `e4a0ca771c30`). `backend/alembic.ini` untouched (must stay ASCII).
- No new i18n strings — currency labels are codes/symbols (`"CNY (¥)"`).
- Source files are CRLF in the working tree: any scripted edit must round-trip bytes (`read_bytes`/`write_bytes`), never `read_text`/`write_text`.
- Python: `C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe`. In bash set `PY=C:/Users/Krava/AppData/Local/Programs/Python/Python313/python.exe` once; commands below use `"$PY"`. Backend tests run from `backend/`: `"$PY" -m pytest tests/<file> -q -p no:cacheprovider`. Focused files only; never two pytest processes at once (they share `test_trading.db`). CI runs the full suite.
- Frontend commands run from `frontend/`: `npx jest <path>`, `npx tsc --noEmit`, `npm run lint`.
- House rule: NO git commit or push while executing this plan — one commit at the very end, and only when the owner explicitly asks.

---

### Task 1: Currency registry + shared FX rates (backend)

**Files:**
- Create: `backend/currencies.py`
- Create: `backend/fx_rates.py`
- Modify: `backend/main.py:62-79` (lifespan warm-up), `backend/main.py:369-402` (rates endpoint)
- Modify: `backend/routers/auth.py:21` (import), `backend/routers/auth.py:744-753` (`update_me`)
- Modify: `backend/tests/conftest.py` (autouse `fx_test_rates`)
- Test: `backend/tests/test_fx_rates.py` (new), `backend/tests/test_currency_registry.py` (new)

**Interfaces:**
- Produces (`backend/currencies.py`):
  - `SUPPORTED: tuple[str, ...] = ("USD", "EUR", "GBP", "CNY")`, `SYMBOLS: dict[str, str]`, `STABLECOINS: frozenset[str]`
  - `effective_currency(trade_currency: str | None, account_currency: str | None) -> str`
  - `normalize_display(code: str | None) -> str` — a stored base_currency as a supported display currency (USD fallback)
  - `symbol(code: str | None) -> str`
- Produces (`backend/fx_rates.py`): `get_rates() -> dict[str, float]`, `factor(src: str | None, dst: str | None, rates: dict[str, float]) -> float`, `warm_up() -> None`, `FALLBACK_RATES`; module state tests patch: `_rates`, `_fetched_at`, `_last_attempt`, `_fetch`.
- Produces (tests): autouse fixture `fx_test_rates` → `{"USD": 1.0, "EUR": 0.9, "GBP": 0.8, "CNY": 7.0}` (also requestable by name to read the numbers).

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_fx_rates.py`:

```python
"""fx_rates: the shared FX cache behind /api/exchange-rates and the server-side
analytics conversion. conftest's autouse ``fx_test_rates`` pins the cache
(USD 1, EUR 0.9, GBP 0.8, CNY 7.0) and blocks the network; the refresh tests
below re-open the cache on purpose with a fake provider."""
import pytest

from backend import fx_rates


def test_factor_converts_through_usd(fx_test_rates):
    assert fx_rates.factor("USD", "CNY", fx_test_rates) == pytest.approx(7.0)
    assert fx_rates.factor("CNY", "USD", fx_test_rates) == pytest.approx(1 / 7.0)
    assert fx_rates.factor("EUR", "CNY", fx_test_rates) == pytest.approx(7.0 / 0.9)
    assert fx_rates.factor("CNY", "CNY", fx_test_rates) == 1.0


def test_stablecoins_unknown_and_missing_codes_convert_as_usd(fx_test_rates):
    for src in ("USDT", "USDC", "BUSD", "FDUSD", "XYZ", None, ""):
        assert fx_rates.factor(src, "CNY", fx_test_rates) == pytest.approx(7.0), src
    assert fx_rates.factor("cny", "usd", fx_test_rates) == pytest.approx(1 / 7.0)


def _open_cache(monkeypatch, fetch):
    """Make the pinned cache stale and swap in a fake provider."""
    monkeypatch.setattr(fx_rates, "_fetched_at", 0.0)
    monkeypatch.setattr(fx_rates, "_last_attempt", 0.0)
    monkeypatch.setattr(fx_rates, "_fetch", fetch)


def test_refresh_keeps_every_provider_rate(monkeypatch):
    _open_cache(monkeypatch, lambda: {"USD": 1.0, "EUR": 0.93, "CNY": 7.31, "JPY": 151.2})
    rates = fx_rates.get_rates()
    assert rates["CNY"] == 7.31
    assert rates["JPY"] == 151.2                            # no longer trimmed to 3 codes
    assert rates["GBP"] == fx_rates.FALLBACK_RATES["GBP"]   # a code the provider omitted
    assert rates["USD"] == 1.0


def test_failed_refresh_keeps_cache_and_cools_down(monkeypatch):
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError("provider down")

    before = dict(fx_rates.get_rates())
    _open_cache(monkeypatch, boom)
    assert fx_rates.get_rates() == before
    assert fx_rates.get_rates() == before    # second call falls inside the 5-min cooldown
    assert len(calls) == 1


def test_fresh_cache_never_calls_the_provider(monkeypatch):
    calls = []
    monkeypatch.setattr(fx_rates, "_fetch", lambda: calls.append(1))
    fx_rates.get_rates()
    assert calls == []


def test_exchange_rates_endpoint_serves_the_cache(client, fx_test_rates):
    resp = client.get("/api/exchange-rates")
    assert resp.status_code == 200
    assert resp.json() == fx_test_rates
```

Create `backend/tests/test_currency_registry.py`:

```python
"""The pickable-currency registry and the Settings endpoint that uses it."""
import pytest

from backend import currencies


def test_registry_offers_cny_with_the_yuan_sign():
    assert currencies.SUPPORTED == ("USD", "EUR", "GBP", "CNY")
    assert currencies.symbol("CNY") == "¥"
    assert currencies.symbol("USD") == "$"
    assert currencies.symbol("CHF") == "CHF"     # unknown code → the code itself, never "$"
    assert currencies.symbol(None) == "$"


def test_effective_currency_is_trade_then_account_then_usd():
    assert currencies.effective_currency("USD", "CNY") == "USD"
    assert currencies.effective_currency(None, "CNY") == "CNY"
    assert currencies.effective_currency("", "CNY") == "CNY"
    assert currencies.effective_currency(None, None) == "USD"


def test_normalize_display_falls_back_to_usd():
    assert currencies.normalize_display("CNY") == "CNY"
    assert currencies.normalize_display(None) == "USD"
    assert currencies.normalize_display("RUB") == "USD"


def test_settings_accept_cny(client, auth_headers):
    r = client.patch("/api/auth/me", json={"base_currency": "CNY"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["base_currency"] == "CNY"
    assert client.get("/api/auth/me", headers=auth_headers).json()["base_currency"] == "CNY"


@pytest.mark.parametrize("junk", ["XYZ", "cny", "RUB", ""])
def test_settings_reject_unsupported_currency(client, auth_headers, junk):
    r = client.patch("/api/auth/me", json={"base_currency": junk}, headers=auth_headers)
    assert r.status_code == 400
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_fx_rates.py tests/test_currency_registry.py -q -p no:cacheprovider`
Expected: FAIL — `ModuleNotFoundError: No module named 'backend.fx_rates'` / `'backend.currencies'`.

- [ ] **Step 3: Create `backend/currencies.py`**

```python
"""Currencies a user can pick — as an account's currency or as the display
currency in Settings — and the one rule for which currency a trade's P&L is in.

The frontend mirrors SUPPORTED/SYMBOLS in frontend/lib/currencies.ts; keep the
two lists identical (adding a currency is one line in each file)."""
from __future__ import annotations

SUPPORTED: tuple[str, ...] = ("USD", "EUR", "GBP", "CNY")

SYMBOLS: dict[str, str] = {"USD": "$", "EUR": "€", "GBP": "£", "CNY": "¥"}

# USD-pegged coins the rates provider has no quote for: they convert as USD.
STABLECOINS: frozenset[str] = frozenset({"USDT", "USDC", "BUSD", "FDUSD"})


def effective_currency(trade_currency: str | None, account_currency: str | None) -> str:
    """The currency a trade's P&L is in: its own when set, else its account's,
    else USD. NULL/"" on a trade means "same as the account" (models.Trade.currency)."""
    return trade_currency or account_currency or "USD"


def normalize_display(code: str | None) -> str:
    """A stored base_currency as a supported display currency; anything else → USD."""
    return code if code in SUPPORTED else "USD"


def symbol(code: str | None) -> str:
    """Display symbol; an unknown code renders as the code itself, never "$"."""
    c = (code or "USD").upper()
    return SYMBOLS.get(c, c)
```

- [ ] **Step 4: Create `backend/fx_rates.py`**

```python
"""FX rates per 1 USD — shared by /api/exchange-rates, /trades/analytics and the
AI stats (moved out of main.py so the server-side conversion can use them).

Source: open.er-api.com (free, no key). The cache refreshes once it is older
than 24h, with at most one attempt per 5 min — without that cooldown every
request during a provider outage would open a fresh 5s outbound call. Only one
thread refreshes at a time; concurrent callers get the current cache instead of
queueing behind a slow provider. Until the provider has answered once since
start, FALLBACK_RATES are used (one entry per currencies.SUPPORTED code, so a
pickable currency always converts)."""
from __future__ import annotations

import logging
import os
import sys
import threading
import time

import httpx

from .currencies import STABLECOINS

logger = logging.getLogger(__name__)

PROVIDER_URL = "https://open.er-api.com/v6/latest/USD"
REFRESH_AFTER_S = 86400   # 24h
RETRY_COOLDOWN_S = 300    # 5 min

FALLBACK_RATES: dict[str, float] = {"USD": 1.0, "EUR": 0.92, "GBP": 0.78, "CNY": 7.2}

_rates: dict[str, float] = dict(FALLBACK_RATES)
_fetched_at = 0.0
_last_attempt = 0.0
_refresh_lock = threading.Lock()


def _fetch() -> dict[str, float] | None:
    """Every rate the provider returns, or None when it reports a failure."""
    with httpx.Client(timeout=5) as client:
        data = client.get(PROVIDER_URL).json()
    if data.get("result") != "success":
        return None
    return {
        str(code).upper(): float(value)
        for code, value in (data.get("rates") or {}).items()
        if isinstance(value, (int, float)) and value > 0
    }


def get_rates() -> dict[str, float]:
    """Current rates per 1 USD. Treat the returned dict as read-only."""
    global _rates, _fetched_at, _last_attempt
    now = time.time()
    if now - _fetched_at > REFRESH_AFTER_S and now - _last_attempt >= RETRY_COOLDOWN_S:
        if _refresh_lock.acquire(blocking=False):
            try:
                _last_attempt = now
                try:
                    fresh = _fetch()
                except Exception as exc:  # noqa: BLE001 — any failure keeps the cache
                    logger.warning("fx rates refresh failed: %s", exc)
                    fresh = None
                if fresh:
                    _rates = {**FALLBACK_RATES, **fresh, "USD": 1.0}
                    _fetched_at = now
            finally:
                _refresh_lock.release()
    return _rates


def _is_test_context() -> bool:
    return "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") is not None


def warm_up() -> None:
    """One background fetch at startup, so the first requests after a restart
    convert with live rates instead of FALLBACK_RATES. No-op under pytest."""
    if _is_test_context():
        return
    threading.Thread(target=get_rates, name="fx-rates-warmup", daemon=True).start()


def _rate(code: str | None, rates: dict[str, float]) -> float:
    c = (code or "USD").upper()
    if c in STABLECOINS:
        c = "USD"
    r = rates.get(c)
    if not r or r <= 0:
        if c != "USD":
            logger.debug("fx: no rate for %r, converting it as USD", code)
        return 1.0
    return float(r)


def factor(src: str | None, dst: str | None, rates: dict[str, float]) -> float:
    """Multiplier turning an amount in ``src`` into ``dst``. Stablecoins, unknown
    codes, None and "" convert as USD — the rule the frontend applies too."""
    return _rate(dst, rates) / _rate(src, rates)
```

- [ ] **Step 5: Pin FX rates for the whole suite**

In `backend/tests/conftest.py`, insert right after the `_no_sentry` fixture (ends with `monkeypatch.setenv("SENTRY_ENVIRONMENT", "test")`):

```python
# Pinned FX rates (per 1 USD) for every test: conversions are exact and no test
# ever reaches the rates provider. test_fx_rates.py re-opens the cache on
# purpose to exercise the refresh logic.
TEST_FX_RATES = {"USD": 1.0, "EUR": 0.9, "GBP": 0.8, "CNY": 7.0}


@pytest.fixture(autouse=True)
def fx_test_rates(monkeypatch):
    import time
    from backend import fx_rates

    def _no_network():
        raise AssertionError("tests must not call the FX rates provider")

    rates = dict(TEST_FX_RATES)
    monkeypatch.setattr(fx_rates, "_rates", rates)
    monkeypatch.setattr(fx_rates, "_fetched_at", time.time())
    monkeypatch.setattr(fx_rates, "_last_attempt", 0.0)
    monkeypatch.setattr(fx_rates, "_fetch", _no_network)
    return rates
```

- [ ] **Step 6: Serve `/api/exchange-rates` from `fx_rates` and warm it at startup**

In `backend/main.py` replace the whole block from `# ── Exchange rates (cached 24h) ──…` down to the end of `exchange_rates()` (currently lines 369-402, ending `return _rates_cache["rates"]`) with:

```python
# ── Exchange rates ──────────────────────────────────────────────────────────
# Cache/refresh rules live in fx_rates (shared with the server-side analytics
# conversion). Runs in the threadpool: a refresh is a blocking HTTP call.
from . import fx_rates


@app.get("/api/exchange-rates")
async def exchange_rates():
    return await run_in_threadpool(fx_rates.get_rates)
```

In `lifespan` (same file), change the import line
`    from . import mt5_sync, bybit_sync, db_backup, ctrader_sync, subscription_expiry, demo_reseed, partner_promotion, historical_refresh, economic_calendar_refresh, unverified_cleanup`
to
`    from . import mt5_sync, bybit_sync, db_backup, ctrader_sync, subscription_expiry, demo_reseed, partner_promotion, historical_refresh, economic_calendar_refresh, unverified_cleanup, fx_rates`
and add, right after `    unverified_cleanup.start_cleanup_thread()`:

```python
    fx_rates.warm_up()
```

- [ ] **Step 7: Validate Settings against the registry**

In `backend/routers/auth.py` add after `from ..config import settings`:

```python
from ..currencies import SUPPORTED
```

and in `update_me` replace

```python
        if body.base_currency not in ("USD", "EUR", "GBP"):
            raise HTTPException(status_code=400, detail="Currency must be USD, EUR, or GBP")
```

with

```python
        if body.base_currency not in SUPPORTED:
            raise HTTPException(status_code=400, detail=f"Currency must be one of: {', '.join(SUPPORTED)}")
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_fx_rates.py tests/test_currency_registry.py tests/test_security_hardening.py tests/test_privilege_escalation_audit.py -q -p no:cacheprovider`
Expected: PASS (all).

- [ ] **Checkpoint** — no commit (house rule).

---

### Task 2: The API reports each trade's effective currency

**Files:**
- Modify: `backend/models.py` (after the `Trade.account_timezone` property, ~line 231)
- Modify: `backend/schemas.py:1-5` (import), `backend/schemas.py:255-307` (`TradeOut`)
- Test: `backend/tests/test_trade_currency.py` (new)

**Interfaces:**
- Consumes: `currencies.effective_currency`
- Produces: `Trade.account_currency` (property, `str`, "USD" fallback); `TradeOut.account_currency: str`; `TradeOut.currency` = effective currency (never None). The DB column is untouched (NULL stays NULL).

- [ ] **Step 1: Write the failing test** — create `backend/tests/test_trade_currency.py`:

```python
"""A trade's P&L currency as the API reports it: its own currency when set,
else its account's (the NULL-means-"same as the account" rule of Trade.currency)."""
from backend.models import Trade
from backend.tests.conftest import TestSession

TRADE = {
    "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10, "exit_price": 1.11,
    "lots": 1.0, "profit_loss": 700.0, "status": "closed",
    "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00",
}


def _cny_account(client, headers):
    r = client.post("/api/accounts/", json={"name": "Yuan", "initial_balance": 0, "currency": "CNY"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_null_trade_currency_reports_the_account_currency(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    r = client.post("/api/trades/", json={**TRADE, "account_id": aid}, headers=auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["currency"] == "CNY"
    assert body["account_currency"] == "CNY"
    db = TestSession()
    try:  # resolved on read only — the row keeps NULL ("same as the account")
        assert db.get(Trade, body["id"]).currency is None
    finally:
        db.close()


def test_explicit_trade_currency_wins(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    r = client.post("/api/trades/", json={**TRADE, "account_id": aid, "currency": "USD"}, headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["currency"] == "USD"
    assert r.json()["account_currency"] == "CNY"


def test_empty_trade_currency_counts_as_the_accounts(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    r = client.post("/api/trades/", json={**TRADE, "account_id": aid, "currency": ""}, headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["currency"] == "CNY"


def test_list_and_detail_report_the_effective_currency(client, auth_headers):
    aid = _cny_account(client, auth_headers)
    tid = client.post("/api/trades/", json={**TRADE, "account_id": aid}, headers=auth_headers).json()["id"]
    items = client.get("/api/trades/", headers=auth_headers).json()["items"]
    assert [t["currency"] for t in items] == ["CNY"]
    assert client.get(f"/api/trades/{tid}", headers=auth_headers).json()["currency"] == "CNY"
```

- [ ] **Step 2: Run it to verify it fails**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_trade_currency.py -q -p no:cacheprovider`
Expected: FAIL — `body["currency"]` is `None` / `KeyError: 'account_currency'`.

- [ ] **Step 3: Add the model property** — in `backend/models.py`, directly after the `account_timezone` property of `Trade` (the one ending `return "UTC"`):

```python
    @property
    def account_currency(self) -> str:
        """Currency of the owning account — the P&L currency of this trade when
        its own ``currency`` is NULL ("same as the account"). 'USD' fallback,
        same defensive shape as account_timezone."""
        try:
            return (self.account.currency if self.account else None) or "USD"
        except Exception:
            return "USD"
```

- [ ] **Step 4: Fill the effective currency in `TradeOut`** — in `backend/schemas.py` add after `from .models import AccountType, TradeDirection, TradeStatus`:

```python
from .currencies import effective_currency
```

In `class TradeOut`, directly after `    account_timezone: str = "UTC"` add:

```python
    # Currency of the trade's account. ``currency`` below is replaced with the
    # EFFECTIVE P&L currency (own, else this) by _fill_currency, so clients
    # convert from the right source without an accounts join.
    account_currency: str = "USD"
```

and directly after the `_fill_net_pnl` validator (ends `return self`) add:

```python
    @model_validator(mode="after")
    def _fill_currency(self):
        self.currency = effective_currency(self.currency, self.account_currency)
        return self
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_trade_currency.py tests/test_trades.py -q -p no:cacheprovider`
Expected: PASS.

- [ ] **Checkpoint** — no commit.

---

### Task 3: `FxScope` — per-request conversion factors

**Files:**
- Modify: `backend/analytics_helpers.py` (whole file; `NET_PNL` unchanged)
- Test: `backend/tests/test_fx_scope.py` (new)

**Interfaces:**
- Consumes: `fx_rates.get_rates`, `fx_rates.factor`
- Produces:
  - `build_fx_scope(db, account_ids, to_currency: str) -> FxScope`
  - `FxScope` (frozen dataclass): `currency: str`, `by_account: dict[int, float]`, `by_code: dict[str, float]`, `default: float`; `is_identity -> bool`; `row_factor(trade_currency: str | None, account_id: int) -> float`; `account_factor(account_id: int) -> float`; `factor_expr()` (SQL); `scale(expr)` (SQL); `pnl` (SQL — `NET_PNL` converted; returns `NET_PNL` itself when `is_identity`).

- [ ] **Step 1: Write the failing test** — create `backend/tests/test_fx_scope.py`:

```python
"""build_fx_scope: per-request factors converting each trade into one currency
(pinned rates: 1 USD = 7 CNY)."""
import pytest
from sqlalchemy import func

from backend.analytics_helpers import NET_PNL, build_fx_scope
from backend.models import Trade
from backend.tests.conftest import TestSession


def _acc(client, headers, name, currency):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": 0, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl=100.0, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00", **over,
    }
    r = client.post("/api/trades/", json=body, headers=headers)
    assert r.status_code == 201, r.text


def _scope(ids, to):
    db = TestSession()
    try:
        return build_fx_scope(db, ids, to)
    finally:
        db.close()


def test_all_usd_scope_is_identity_and_keeps_plain_net_pnl(client, auth_headers):
    aid = _acc(client, auth_headers, "USD", "USD")
    _trade(client, auth_headers, aid)
    fx = _scope([aid], "USD")
    assert fx.is_identity
    assert fx.pnl is NET_PNL          # fast path: SQL identical to pre-conversion


def test_factors_follow_trade_then_account_currency(client, auth_headers):
    usd = _acc(client, auth_headers, "USD", "USD")
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny)                     # NULL → the account's CNY
    _trade(client, auth_headers, cny, currency="USD")     # explicit
    _trade(client, auth_headers, cny, currency="USDT")    # stablecoin
    fx = _scope([usd, cny], "USD")
    assert not fx.is_identity
    assert fx.currency == "USD"
    assert fx.account_factor(usd) == 1.0
    assert fx.account_factor(cny) == pytest.approx(1 / 7.0)
    assert fx.row_factor(None, cny) == pytest.approx(1 / 7.0)
    assert fx.row_factor("", cny) == pytest.approx(1 / 7.0)   # empty = the account's
    assert fx.row_factor("USD", cny) == 1.0
    assert fx.row_factor("USDT", cny) == 1.0
    assert fx.default == 1.0


def test_target_currency_scales_the_default(client, auth_headers):
    usd = _acc(client, auth_headers, "USD", "USD")
    fx = _scope([usd], "CNY")
    assert fx.account_factor(usd) == pytest.approx(7.0)
    assert fx.default == pytest.approx(7.0)


def test_empty_scope_is_identity():
    assert _scope([], "CNY").is_identity


def test_sql_factor_converts_inside_the_database(client, auth_headers):
    usd = _acc(client, auth_headers, "USD", "USD")
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, usd, 100.0)                  # 100 USD
    _trade(client, auth_headers, cny, 700.0)                  # 700 CNY = 100 USD
    _trade(client, auth_headers, cny, 100.0, currency="USD")  # 100 USD
    _trade(client, auth_headers, cny, 7.0, currency="")       # 7 CNY (account's) = 1 USD
    db = TestSession()
    try:
        fx = build_fx_scope(db, [usd, cny], "USD")
        total = db.query(func.sum(fx.pnl)).filter(Trade.account_id.in_([usd, cny])).scalar()
    finally:
        db.close()
    assert total == pytest.approx(301.0)
```

- [ ] **Step 2: Run it to verify it fails**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_fx_scope.py -q -p no:cacheprovider`
Expected: FAIL — `ImportError: cannot import name 'build_fx_scope'`.

- [ ] **Step 3: Implement** — replace `backend/analytics_helpers.py` with:

```python
"""SQL expression helpers shared across analytics endpoints."""
from dataclasses import dataclass

from sqlalchemy import Float, case, cast, func, literal, or_

from . import fx_rates
from .models import Account, Trade


# Net P&L = gross + signed commission + signed swap. commission/swap are stored
# negative when they're costs (see bybit_sync, binance_sync, the import paths,
# and the startup migration that flips legacy abs() values), so addition yields
# the realized P&L the trader actually saw on their account. Used by every
# aggregate in /analytics so winners/losers, streaks, equity curve, and totals
# all reflect fees instead of raw gross.
NET_PNL = (
    Trade.profit_loss
    + func.coalesce(Trade.commission, 0)
    + func.coalesce(Trade.swap, 0)
)


@dataclass(frozen=True)
class FxScope:
    """Converts the trades of one request into a single target currency.

    A trade's P&L currency is its own ``currency`` when set (non-empty), else its
    account's (currencies.effective_currency). build_fx_scope() resolves one
    factor per account and per explicit trade currency; factor_expr() inlines
    them as a SQL CASE, so aggregate queries need no join to ``accounts``. When
    every factor is 1.0 (the common all-USD case) every accessor returns its
    input unchanged — the SQL is exactly what it was before conversion existed."""
    currency: str                    # target (display) currency
    by_account: dict[int, float]     # trades with NULL/"" currency: factor by account_id
    by_code: dict[str, float]        # trades with an explicit currency: factor by code
    default: float                   # anything unmapped converts as USD

    @property
    def is_identity(self) -> bool:
        return all(f == 1.0 for f in (*self.by_account.values(), *self.by_code.values()))

    def row_factor(self, trade_currency: str | None, account_id: int) -> float:
        """Python twin of factor_expr() for per-row loops."""
        if not trade_currency:
            return self.by_account.get(account_id, self.default)
        return self.by_code.get(trade_currency, self.default)

    def account_factor(self, account_id: int) -> float:
        """Factor for an amount in the account's own currency (e.g. its deposit)."""
        return self.by_account.get(account_id, self.default)

    def factor_expr(self):
        by_acct = (case(self.by_account, value=Trade.account_id, else_=self.default)
                   if self.by_account else literal(self.default))
        by_code = (case(self.by_code, value=Trade.currency, else_=self.default)
                   if self.by_code else literal(self.default))
        inherits = or_(Trade.currency.is_(None), Trade.currency == "")
        return cast(case((inherits, by_acct), else_=by_code), Float)

    def scale(self, expr):
        """``expr`` (a money column or expression) converted into ``currency``."""
        return expr if self.is_identity else expr * self.factor_expr()

    @property
    def pnl(self):
        """NET_PNL converted into ``currency`` (the spec's converted_net_pnl)."""
        return self.scale(NET_PNL)


def build_fx_scope(db, account_ids, to_currency: str) -> FxScope:
    """FxScope converting the trades of ``account_ids`` into ``to_currency``.
    Two small queries: the accounts' currencies and the distinct explicit trade
    currencies among their trades."""
    rates = fx_rates.get_rates()
    ids = list(account_ids or [])
    by_account: dict[int, float] = {}
    by_code: dict[str, float] = {}
    if ids:
        for aid, cur in db.query(Account.id, Account.currency).filter(Account.id.in_(ids)).all():
            by_account[aid] = fx_rates.factor(cur or "USD", to_currency, rates)
        codes = (
            db.query(Trade.currency)
            .filter(Trade.account_id.in_(ids), Trade.currency.isnot(None), Trade.currency != "")
            .distinct()
            .all()
        )
        for (code,) in codes:
            by_code[code] = fx_rates.factor(code, to_currency, rates)
    return FxScope(
        currency=to_currency,
        by_account=by_account,
        by_code=by_code,
        default=fx_rates.factor("USD", to_currency, rates),
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_fx_scope.py tests/test_binance_sync.py -q -p no:cacheprovider`
Expected: PASS (`test_binance_sync.py` covers the other `NET_PNL` importer).

- [ ] **Checkpoint** — no commit.

---

### Task 4: `/trades/analytics` converts per trade into the display currency

**Files:**
- Modify: `backend/schemas.py` (`AnalyticsSummary`, after `initial_balance`)
- Modify: `backend/routers/trades.py`: import (line 64), new `_display_currency` (after `_parse_account_ids_csv`), `_time_series_aggregates` (454-766), `_discipline_stats` (907), `_trade_grades` (1006), `_empty_analytics` (1138), `_core_stats` (1166), `_long_short_stats` (1216), `_by_symbol_pnl` (1261), `_confluence_stats` (1270), `get_analytics` (1297-1432)
- Test: `backend/tests/test_analytics_currency.py` (new)

**Interfaces:**
- Consumes: `build_fx_scope`, `FxScope`, `currencies.SUPPORTED`, `currencies.normalize_display`
- Produces:
  - `_display_currency(requested: Optional[str], requester: User) -> str` in `routers/trades.py` (422 on an unsupported explicit code) — reused by Task 5
  - `GET /trades/analytics?currency=` ; `AnalyticsSummary.currency: str`
  - helper signatures: `_core_stats(db, pnl_filter, pnl_expr)`, `_long_short_stats(db, pnl_filter, pnl_expr)`, `_by_symbol_pnl(db, pnl_filter, pnl_expr)`, `_confluence_stats(db, pnl_filter, pnl_expr)`, `_trade_grades(db, pnl_filter, pnl_expr)`, `_discipline_stats(db, pnl_filter, pnl_expr)`, `_time_series_aggregates(db, pnl_filter, scope_account_ids, fx)`, `_empty_analytics(pnl_filter_excluded_count, currency)`

- [ ] **Step 1: Write the failing tests** — create `backend/tests/test_analytics_currency.py`:

```python
"""/trades/analytics converts every money field into the display currency per
trade BEFORE aggregating (spec 2026-09-26-multi-currency-cny-design.md).
Pinned rates (conftest): 1 USD = 7 CNY = 0.9 EUR."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.models import User
from backend.tests.conftest import TestSession


def _acc(client, headers, name, currency, initial=0.0):
    r = client.post("/api/accounts/", json={
        "name": name, "initial_balance": initial, "account_type": "real", "currency": currency,
    }, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade_body(aid, pnl, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00",
    }
    body.update(over)
    return body


def _trade(client, headers, aid, pnl, **over):
    r = client.post("/api/trades/", json=_trade_body(aid, pnl, **over), headers=headers)
    assert r.status_code == 201, r.text


def _analytics(client, headers, **params):
    r = client.get("/api/trades/analytics", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _actor(username, email, *, is_admin=False):
    """A fresh TestClient logged in (cookie) as a brand-new user."""
    from backend.routers.auth import login_limiter, register_limiter
    register_limiter._attempts.clear()
    login_limiter._attempts.clear()
    c = TestClient(app)
    c.cookies.clear()
    assert c.post("/api/auth/register", json={"email": email, "username": username, "password": "secret123"}).status_code == 201
    assert c.post("/api/auth/login", json={"username": username, "password": "secret123"}).status_code == 200
    db = TestSession()
    try:
        user = db.query(User).filter(User.username == username).first()
        uid = user.id
        if is_admin:
            user.is_admin = True
            db.commit()
    finally:
        db.close()
    return c, uid


def test_single_cny_account_in_cny_and_in_usd(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 700.0)
    _trade(client, auth_headers, cny, -140.0)

    a = _analytics(client, auth_headers, currency="CNY")
    assert a["currency"] == "CNY"
    assert a["total_profit_loss"] == pytest.approx(560.0)

    a = _analytics(client, auth_headers, currency="USD")
    assert a["currency"] == "USD"
    assert a["total_profit_loss"] == pytest.approx(80.0)
    assert a["avg_profit"] == pytest.approx(100.0)
    assert a["avg_loss"] == pytest.approx(-20.0)
    assert a["best_trade"] == pytest.approx(100.0)
    assert a["worst_trade"] == pytest.approx(-20.0)
    assert a["win_rate"] == pytest.approx(50.0)          # counts don't depend on currency


def test_mixed_usd_and_cny_accounts_are_exact(client, auth_headers):
    usd = _acc(client, auth_headers, "Dollars", "USD", initial=1000.0)
    cny = _acc(client, auth_headers, "Yuan", "CNY", initial=7000.0)
    _trade(client, auth_headers, usd, 100.0)
    _trade(client, auth_headers, cny, 700.0)

    a = _analytics(client, auth_headers, currency="USD")
    assert a["total_profit_loss"] == pytest.approx(200.0)
    assert a["by_symbol"] == [{"symbol": "EURUSD", "pl": pytest.approx(200.0)}]
    assert a["equity_curve"][-1]["equity"] == pytest.approx(200.0)
    assert sorted(a["closed_pnls"]) == [pytest.approx(100.0), pytest.approx(100.0)]
    assert sum(d["pnl"] for d in a["daily_pnl"]) == pytest.approx(200.0)
    assert a["initial_balance"] == pytest.approx(2000.0)    # 1000 USD + 7000 CNY

    a = _analytics(client, auth_headers, currency="CNY")
    assert a["total_profit_loss"] == pytest.approx(1400.0)
    assert a["initial_balance"] == pytest.approx(14000.0)


def test_explicit_trade_currency_beats_the_account(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 100.0, currency="USD")
    assert _analytics(client, auth_headers, currency="CNY")["total_profit_loss"] == pytest.approx(700.0)


def test_usdt_trade_converts_as_usd(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 100.0, currency="USDT")
    assert _analytics(client, auth_headers, currency="USD")["total_profit_loss"] == pytest.approx(100.0)


def test_pnl_filters_compare_in_the_display_currency(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 700.0)    # = 100 USD
    _trade(client, auth_headers, cny, 70.0)     # = 10 USD — raw 70 would pass min_pnl=50
    a = _analytics(client, auth_headers, currency="USD", min_pnl=50)
    assert a["total_trades"] == 1
    assert a["total_profit_loss"] == pytest.approx(100.0)
    assert a["pnl_filter_excluded_count"] == 1


def test_default_is_the_requesters_base_currency(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    _trade(client, auth_headers, cny, 700.0)
    a = _analytics(client, auth_headers)
    assert a["currency"] == "USD"
    assert a["total_profit_loss"] == pytest.approx(100.0)
    assert client.patch("/api/auth/me", json={"base_currency": "CNY"}, headers=auth_headers).status_code == 200
    a = _analytics(client, auth_headers)
    assert a["currency"] == "CNY"
    assert a["total_profit_loss"] == pytest.approx(700.0)


def test_unsupported_currency_is_422(client, auth_headers):
    r = client.get("/api/trades/analytics", params={"currency": "XYZ"}, headers=auth_headers)
    assert r.status_code == 422


def test_empty_result_still_names_the_currency(client, auth_headers):
    _acc(client, auth_headers, "Yuan", "CNY")
    a = _analytics(client, auth_headers, currency="CNY")
    assert a["total_trades"] == 0
    assert a["currency"] == "CNY"


def test_all_usd_numbers_unchanged(client, auth_headers, account):
    _trade(client, auth_headers, account["id"], 100.0)
    _trade(client, auth_headers, account["id"], -40.0,
           open_time="2026-03-07T10:00:00", close_time="2026-03-07T12:00:00")
    assert _analytics(client, auth_headers) == _analytics(client, auth_headers, currency="USD")


def test_a_viewer_reads_someone_elses_data_in_their_own_currency():
    trader, trader_id = _actor("trader", "trader@test.com")
    admin, _ = _actor("admin", "admin@test.com", is_admin=True)
    acc = trader.post("/api/accounts/", json={"name": "T", "initial_balance": 0, "currency": "USD"}).json()["id"]
    assert trader.post("/api/trades/", json=_trade_body(acc, 90.0)).status_code == 201
    assert admin.patch("/api/auth/me", json={"base_currency": "EUR"}).status_code == 200

    a = admin.get(f"/api/trades/analytics?student_id={trader_id}").json()
    assert a["currency"] == "EUR"
    assert a["total_profit_loss"] == pytest.approx(81.0)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_analytics_currency.py -q -p no:cacheprovider`
Expected: FAIL — `KeyError: 'currency'` and raw sums (e.g. `560.0 != 80.0`).

- [ ] **Step 3: Name the currency in the response** — in `backend/schemas.py`, `class AnalyticsSummary`, after `    initial_balance: Optional[float] = None` add:

```python
    # The currency every money field above is in: the ``currency`` query param,
    # else the requester's base_currency. Trades are converted into it one by
    # one before aggregating (analytics_helpers.build_fx_scope).
    currency: str = "USD"
```

- [ ] **Step 4: Imports + `_display_currency`** — in `backend/routers/trades.py` replace

```python
from ..analytics_helpers import NET_PNL  # noqa: E402  (after router for grouping)
```

with

```python
from ..analytics_helpers import NET_PNL, FxScope, build_fx_scope  # noqa: E402  (after router for grouping)
from ..currencies import SUPPORTED, normalize_display  # noqa: E402
```

Then insert right after the end of `_parse_account_ids_csv` (the lines `            break\n    return out or None`), before `def get_user_account_ids(`:

```python


def _display_currency(requested: Optional[str], requester: User) -> str:
    """Currency every money value of the response is converted into: the
    explicit ``currency`` query param (422 unless supported), else the
    REQUESTER's base_currency — a mentor viewing a student reads in the
    mentor's own currency."""
    if requested:
        if requested not in SUPPORTED:
            raise HTTPException(status_code=422, detail=f"Unsupported currency: {requested}")
        return requested
    return normalize_display(requester.base_currency)
```

- [ ] **Step 5: Thread the converted P&L through the SQL helpers** — a mechanical rename, done by a byte-preserving script (the file is CRLF). From `F:\app`:

```bash
cd /f/app && "$PY" - <<'EOF'
from pathlib import Path
p = Path("backend/routers/trades.py")
src = p.read_bytes().decode("utf-8")          # bytes round-trip keeps CRLF intact
for name in ("_discipline_stats", "_trade_grades", "_core_stats",
             "_long_short_stats", "_by_symbol_pnl", "_confluence_stats"):
    head = f"def {name}(db, pnl_filter):"
    start = src.index(head)
    nxt = src.find("\ndef ", start + len(head))
    end = len(src) if nxt == -1 else nxt
    body = src[start:end].replace(head, f"def {name}(db, pnl_filter, pnl_expr):", 1)
    src = src[:start] + body.replace("NET_PNL", "pnl_expr") + src[end:]
p.write_bytes(src.encode("utf-8"))
print("ok")
EOF
```

Expected output: `ok`. Result: each of the six helpers takes `pnl_expr` and uses it wherever it used `NET_PNL` (e.g. `_core_stats` → `func.sum(pnl_expr).label("total_pnl")`, `_trade_grades` → `pnl_expr.label("net_pnl")`). Nothing else in those functions changes.

- [ ] **Step 6: Convert the per-trade time-series loop** — in `_time_series_aggregates`:

Signature: `def _time_series_aggregates(db, pnl_filter, scope_account_ids):` → `def _time_series_aggregates(db, pnl_filter, scope_account_ids, fx: FxScope):`

Docstring: replace its last line `    denominator while their trades stayed out of the numerator."""` with

```python
    denominator while their trades stayed out of the numerator.

    Money is converted into ``fx.currency`` as it is read: each row by
    ``fx.row_factor`` (its own currency, else its account's), each deposit by
    ``fx.account_factor``."""
```

Row select: `        Trade.account_id, Trade.close_time, Trade.open_time, Trade.profit_loss,` → `        Trade.account_id, Trade.currency, Trade.close_time, Trade.open_time, Trade.profit_loss,`

Deposits: replace

```python
            aid: float(bal or 0)
            for aid, bal in db.query(AccModel.id, AccModel.initial_balance)
```

with

```python
            aid: float(bal or 0) * fx.account_factor(aid)
            for aid, bal in db.query(AccModel.id, AccModel.initial_balance)
```

Loop: replace `        pl = float(r.profit_loss) + float(r.commission or 0) + float(r.swap or 0)` with

```python
        pl = ((float(r.profit_loss) + float(r.commission or 0) + float(r.swap or 0))
              * fx.row_factor(r.currency, r.account_id))
```

(`_net(r)` further down stays as is — it only reads the sign, which a positive factor never changes.)

- [ ] **Step 7: `_empty_analytics` carries the currency** — `def _empty_analytics(pnl_filter_excluded_count):` → `def _empty_analytics(pnl_filter_excluded_count, currency):`, and replace its tail

```python
            "by_entry_zone": {},
        },
        pnl_filter_excluded_count=pnl_filter_excluded_count,
    )
```

with

```python
            "by_entry_zone": {},
        },
        pnl_filter_excluded_count=pnl_filter_excluded_count,
        currency=currency,
    )
```

- [ ] **Step 8: Wire `get_analytics`** — in `backend/routers/trades.py`:

Add the parameter — replace

```python
    max_pnl: Optional[float] = Query(None, description="Trades with NET_PNL above this value are excluded from all analytics."),
    request: Request = None,
```

with

```python
    max_pnl: Optional[float] = Query(None, description="Trades with NET_PNL above this value are excluded from all analytics."),
    currency: Optional[str] = Query(None, max_length=10, description="Display currency every money field is converted into. Default: the requester's base_currency."),
    request: Request = None,
```

Resolve it — replace

```python
    # IP. Invisible to normal dashboard use.
    enforce_rate_limit_key(heavy_read_limiter, rate_limit_key(requester, request))
    breakeven_threshold = max(0.0, breakeven_threshold)
```

with

```python
    # IP. Invisible to normal dashboard use.
    enforce_rate_limit_key(heavy_read_limiter, rate_limit_key(requester, request))
    breakeven_threshold = max(0.0, breakeven_threshold)
    display_currency = _display_currency(currency, requester)
```

Build the converted P&L and use it in the PnL filter — replace

```python
    pnl_filter = acct_filter + [Trade.profit_loss.isnot(None)]

    # Count trades the active PnL filter (any mode: breakeven band, min winner,
```

with

```python
    # Every money aggregate below reads this converted P&L, so the sums are in
    # display_currency even when the scope mixes USD and CNY accounts.
    fx = build_fx_scope(db, user_account_ids, display_currency)
    pnl_expr = fx.pnl
    pnl_filter = acct_filter + [Trade.profit_loss.isnot(None)]

    # Count trades the active PnL filter (any mode: breakeven band, min winner,
```

and replace

```python
        if breakeven_threshold > 0:
            hide_clauses.append(func.abs(NET_PNL) < breakeven_threshold)
            pnl_filter.append(func.abs(NET_PNL) >= breakeven_threshold)
        if min_pnl is not None:
            hide_clauses.append(NET_PNL < min_pnl)
            pnl_filter.append(NET_PNL >= min_pnl)
        if max_pnl is not None:
            hide_clauses.append(NET_PNL > max_pnl)
            pnl_filter.append(NET_PNL <= max_pnl)
```

with

```python
        if breakeven_threshold > 0:
            hide_clauses.append(func.abs(pnl_expr) < breakeven_threshold)
            pnl_filter.append(func.abs(pnl_expr) >= breakeven_threshold)
        if min_pnl is not None:
            hide_clauses.append(pnl_expr < min_pnl)
            pnl_filter.append(pnl_expr >= min_pnl)
        if max_pnl is not None:
            hide_clauses.append(pnl_expr > max_pnl)
            pnl_filter.append(pnl_expr <= max_pnl)
```

Pass it to the helpers — exactly these one-line replacements inside `get_analytics`:

| current line | becomes |
|---|---|
| `    core = _core_stats(db, pnl_filter)` | `    core = _core_stats(db, pnl_filter, pnl_expr)` |
| `        return _empty_analytics(pnl_filter_excluded_count)` | `        return _empty_analytics(pnl_filter_excluded_count, display_currency)` |
| `    ls = _long_short_stats(db, pnl_filter)` | `    ls = _long_short_stats(db, pnl_filter, pnl_expr)` |
| `    by_symbol = _by_symbol_pnl(db, pnl_filter)` | `    by_symbol = _by_symbol_pnl(db, pnl_filter, pnl_expr)` |
| `    confluence_stats = _confluence_stats(db, pnl_filter)` | `    confluence_stats = _confluence_stats(db, pnl_filter, pnl_expr)` |
| `    combo_stats_raw = _trade_grades(db, pnl_filter)` | `    combo_stats_raw = _trade_grades(db, pnl_filter, pnl_expr)` |
| `    ts = _time_series_aggregates(db, pnl_filter, scope_account_ids)` | `    ts = _time_series_aggregates(db, pnl_filter, scope_account_ids, fx)` |
| `    discipline = _discipline_stats(db, pnl_filter)` | `    discipline = _discipline_stats(db, pnl_filter, pnl_expr)` |

and in the final `AnalyticsSummary(...)` replace `        initial_balance=ts["initial_balance"],` with

```python
        initial_balance=ts["initial_balance"],
        currency=display_currency,
```

- [ ] **Step 9: Run the new tests**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_analytics_currency.py -q -p no:cacheprovider`
Expected: PASS.

- [ ] **Step 10: Run the existing analytics suites (all-USD data → identity fast path, numbers unchanged)**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_analytics_characterization.py tests/test_analytics_deep.py tests/test_analytics_drawdown_base.py tests/test_trade_grades.py tests/test_account_timezone.py -q -p no:cacheprovider`
Expected: PASS.

- [ ] **Step 11: Verify no helper still reads the raw `NET_PNL`**

Run: `cd /f/app && grep -n "NET_PNL" backend/routers/trades.py`
Expected — only these kinds of lines remain: the import line, `"profit_loss": NET_PNL,` in `_SORT_COLUMNS`, the three `Query(... description="...NET_PNL...")` strings of `get_trades` and of `get_analytics`, and the six `NET_PNL` uses in `get_trades`'s filter block (Task 5 converts those).

- [ ] **Checkpoint** — no commit.

---

### Task 5: `/trades/` list — P&L filters and sort in the display currency

**Files:**
- Modify: `backend/routers/trades.py` — `get_trades` (207-340)
- Test: `backend/tests/test_trades_list_currency.py` (new)

**Interfaces:**
- Consumes: `_display_currency` (Task 4), `build_fx_scope`
- Produces: `GET /trades/?currency=` (default: requester's base_currency; 422 on junk)

- [ ] **Step 1: Write the failing tests** — create `backend/tests/test_trades_list_currency.py`:

```python
"""The trades list filters and sorts by P&L converted into the display currency
(pinned rates: 1 USD = 7 CNY)."""


def _acc(client, headers, name, currency):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": 0, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl):
    r = client.post("/api/trades/", json={
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00",
    }, headers=headers)
    assert r.status_code == 201, r.text


def _seed(client, headers):
    _trade(client, headers, _acc(client, headers, "Dollars", "USD"), 200.0)   # 200 USD
    _trade(client, headers, _acc(client, headers, "Yuan", "CNY"), 700.0)      # 100 USD


def test_pnl_sort_orders_by_converted_value(client, auth_headers):
    _seed(client, auth_headers)
    for cur in ("USD", "CNY"):
        items = client.get("/api/trades/", params={
            "sort_by": "profit_loss", "sort_dir": "desc", "currency": cur,
        }, headers=auth_headers).json()["items"]
        assert [t["profit_loss"] for t in items] == [200.0, 700.0], cur   # raw order would be 700, 200


def test_pnl_filter_compares_converted_value(client, auth_headers):
    _seed(client, auth_headers)
    body = client.get("/api/trades/", params={"min_pnl": 150, "currency": "USD"}, headers=auth_headers).json()
    assert body["total"] == 1
    assert body["items"][0]["profit_loss"] == 200.0
    assert body["pnl_filter_excluded_count"] == 1


def test_list_rejects_an_unsupported_currency(client, auth_headers):
    assert client.get("/api/trades/", params={"currency": "XYZ"}, headers=auth_headers).status_code == 422
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_trades_list_currency.py -q -p no:cacheprovider`
Expected: FAIL — raw order `[700.0, 200.0]`, `total == 2`, and 200 instead of 422.

- [ ] **Step 3: Implement** — in `get_trades`:

Add the parameter — replace

```python
    max_pnl: Optional[float] = Query(None, description="Hide closed trades with NET_PNL above this value."),
```

with

```python
    max_pnl: Optional[float] = Query(None, description="Hide closed trades with NET_PNL above this value."),
    currency: Optional[str] = Query(None, max_length=10, description="Display currency the P&L filters and the P&L sort compare in. Default: the requester's base_currency."),
```

Resolve it — replace

```python
    if page_size > _HEAVY_READ_PAGE_SIZE:
        enforce_rate_limit_key(heavy_read_limiter, rate_limit_key(requester, request))
    breakeven_threshold = max(0.0, breakeven_threshold)
```

with

```python
    if page_size > _HEAVY_READ_PAGE_SIZE:
        enforce_rate_limit_key(heavy_read_limiter, rate_limit_key(requester, request))
    breakeven_threshold = max(0.0, breakeven_threshold)
    display_currency = _display_currency(currency, requester)
```

Replace the whole block from `    # Snapshot the query before PnL filters so we can count what they hide.` through `        combined = hide_clauses[0]` with:

```python
    # Snapshot the query before PnL filters so we can count what they hide.
    pre_pnl_filter_q = base_q

    # The P&L filters and the P&L sort compare amounts converted into the
    # display currency, so a list mixing USD and CNY trades filters and orders
    # by real value. Built only when needed — a plain browse skips the FX lookups.
    pnl_filtering = breakeven_threshold > 0 or min_pnl is not None or max_pnl is not None
    pnl_expr = (build_fx_scope(db, user_account_ids, display_currency).pnl
                if pnl_filtering or sort_by == "profit_loss" else NET_PNL)

    if breakeven_threshold > 0:
        base_q = base_q.filter(
            Trade.profit_loss.is_(None) | (func.abs(pnl_expr) >= breakeven_threshold)
        )
    if min_pnl is not None:
        base_q = base_q.filter(
            Trade.profit_loss.is_(None) | (pnl_expr >= min_pnl)
        )
    if max_pnl is not None:
        base_q = base_q.filter(
            Trade.profit_loss.is_(None) | (pnl_expr <= max_pnl)
        )

    pnl_filter_excluded_count = 0
    if pnl_filtering:
        hide_clauses = []
        if breakeven_threshold > 0:
            hide_clauses.append(func.abs(pnl_expr) < breakeven_threshold)
        if min_pnl is not None:
            hide_clauses.append(pnl_expr < min_pnl)
        if max_pnl is not None:
            hide_clauses.append(pnl_expr > max_pnl)
        combined = hide_clauses[0]
```

Sort — replace `        sort_col = _SORT_COLUMNS.get(sort_by, Trade.open_time)` with

```python
        sort_col = pnl_expr if sort_by == "profit_loss" else _SORT_COLUMNS.get(sort_by, Trade.open_time)
```

(`sort_col` is reused by the second, relation-loading query further down, so the page keeps the converted order.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_trades_list_currency.py tests/test_trades.py tests/test_admin_mentor_access.py -q -p no:cacheprovider`
Expected: PASS.

- [ ] **Checkpoint** — no commit.

---

### Task 6: Manual-account balance converts foreign-currency trades

**Files:**
- Modify: `backend/routers/accounts.py:50-68` (`_recompute_manual_balance`), `backend/routers/accounts.py:86-108` (`get_accounts`)
- Test: `backend/tests/test_accounts_currency.py` (new)

**Interfaces:**
- Consumes: `fx_rates.get_rates`, `fx_rates.factor`
- Produces: `_manual_pnl_by_account(db, accounts: list[Account]) -> dict[int, float]` (P&L per manual account, in that account's own currency)

- [ ] **Step 1: Write the failing test** — create `backend/tests/test_accounts_currency.py`:

```python
"""A manual account's current balance = deposit + its trades' P&L, each trade
converted into the ACCOUNT's currency (pinned rates: 1 USD = 7 CNY)."""
import pytest


def _acc(client, headers, name, currency, initial):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": initial, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00", **over,
    }
    assert client.post("/api/trades/", json=body, headers=headers).status_code == 201


def test_manual_balance_converts_foreign_currency_trades(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY", 7000.0)
    _trade(client, auth_headers, cny, 700.0)                   # in the account's CNY
    _trade(client, auth_headers, cny, 100.0, currency="USD")   # 100 USD = 700 CNY
    listed = {a["id"]: a for a in client.get("/api/accounts/", headers=auth_headers).json()}
    assert listed[cny]["current_balance"] == pytest.approx(8400.0)
    one = client.get(f"/api/accounts/{cny}", headers=auth_headers).json()
    assert one["current_balance"] == pytest.approx(8400.0)


def test_same_currency_balance_is_unchanged(client, auth_headers):
    usd = _acc(client, auth_headers, "Dollars", "USD", 1000.0)
    _trade(client, auth_headers, usd, 50.0)
    _trade(client, auth_headers, usd, -20.0, commission=-1.0)
    listed = {a["id"]: a for a in client.get("/api/accounts/", headers=auth_headers).json()}
    assert listed[usd]["current_balance"] == pytest.approx(1029.0)
```

- [ ] **Step 2: Run it to verify it fails**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_accounts_currency.py -q -p no:cacheprovider`
Expected: FAIL — `7800.0 != 8400.0` (the USD trade added raw).

- [ ] **Step 3: Implement** — in `backend/routers/accounts.py` replace the whole `_recompute_manual_balance` function with:

```python
def _manual_pnl_by_account(db, accounts: list[Account]) -> dict[int, float]:
    """Net P&L of the manual (non-sync) accounts' trades, each converted into its
    own account's currency. One GROUP BY over (account, trade currency) for all
    of them — a trade stored with an explicit foreign currency (e.g. a USD trade
    on a CNY account) is converted instead of being added raw."""
    from sqlalchemy import func
    from ..models import Trade
    from .. import fx_rates
    manual = {a.id: (a.currency or "USD") for a in accounts if not _account_has_sync(a)}
    if not manual:
        return {}
    rows = (
        db.query(
            Trade.account_id,
            Trade.currency,
            func.coalesce(func.sum(
                func.coalesce(Trade.profit_loss, 0)
                + func.coalesce(Trade.commission, 0)
                + func.coalesce(Trade.swap, 0)
            ), 0),
        )
        .filter(Trade.account_id.in_(list(manual)), Trade.profit_loss.isnot(None))
        .group_by(Trade.account_id, Trade.currency)
        .all()
    )
    rates = None
    out: dict[int, float] = {}
    for aid, cur, total in rows:
        target = manual[aid]
        src = cur or target
        if src == target:
            f = 1.0
        else:
            rates = rates or fx_rates.get_rates()
            f = fx_rates.factor(src, target, rates)
        out[aid] = out.get(aid, 0.0) + float(total) * f
    return out


def _recompute_manual_balance(db, account: Account) -> None:
    """Recompute current_balance for manual/file-import accounts on read.
    Sync-based accounts (MT5/Bybit/Binance/cTrader) get current_balance from
    the broker API, so we leave those alone. Manual accounts have no such
    update path — reflect the imported trades' cumulative P&L instead."""
    if _account_has_sync(account):
        return
    pnl = _manual_pnl_by_account(db, [account]).get(account.id, 0.0)
    account.current_balance = float(account.initial_balance or 0) + pnl
```

In `get_accounts` replace the block from `    manual_ids = [a.id for a in accounts if not _account_has_sync(a)]` through `            acc.current_balance = float(acc.initial_balance or 0) + float(pnl_sums.get(acc.id, 0))` with:

```python
    pnl_sums = _manual_pnl_by_account(db, accounts)
    for acc in accounts:
        acc.trade_count = counts.get(acc.id, 0)
        if not _account_has_sync(acc):
            acc.current_balance = float(acc.initial_balance or 0) + pnl_sums.get(acc.id, 0.0)
```

(the following `        _mask_for_response(acc)` / `    return accounts` stay; the batching comment above the block stays.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_accounts_currency.py tests/test_accounts.py -q -p no:cacheprovider`
Expected: PASS.

- [ ] **Checkpoint** — no commit.

---

### Task 7: AI analysis and AI mentor get converted amounts

**Files:**
- Modify: `backend/routers/ai_analysis.py` — imports (~line 15), `_collect_stats` (245-507), `_call_haiku` (510-516), `generate_analysis` (~666), `_collect_diary_data` (692-763)
- Modify: `backend/routers/ai_mentor.py` — imports, `ask_mentor` (~134), `_call_haiku_mentor` (143-147)
- Test: `backend/tests/test_ai_currency.py` (new)

**Interfaces:**
- Consumes: `build_fx_scope`, `currencies.normalize_display`, `currencies.symbol`
- Produces: `_collect_stats` / `_collect_diary_data` amounts are in `normalize_display(user.base_currency)`

- [ ] **Step 1: Write the failing tests** — create `backend/tests/test_ai_currency.py`:

```python
"""The AI prompts say amounts are in the user's currency — make that true for
mixed-currency accounts (pinned rates: 1 USD = 7 CNY)."""
from types import SimpleNamespace
from unittest.mock import patch

from backend.models import User
from backend.routers import ai_analysis, ai_mentor
from backend.routers.ai_analysis import _collect_diary_data, _collect_stats
from backend.tests.conftest import TestSession


def _acc(client, headers, name, currency):
    r = client.post("/api/accounts/", json={"name": name, "initial_balance": 0, "currency": currency}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _trade(client, headers, aid, pnl, **over):
    body = {
        "account_id": aid, "symbol": "EURUSD", "direction": "buy", "entry_price": 1.10,
        "exit_price": 1.11, "lots": 1.0, "profit_loss": pnl, "status": "closed",
        "open_time": "2026-03-06T10:00:00", "close_time": "2026-03-06T12:00:00", **over,
    }
    assert client.post("/api/trades/", json=body, headers=headers).status_code == 201


def _me(db):
    return db.query(User).filter(User.username == "trader").first()


def test_stats_convert_mixed_accounts_into_the_users_currency(client, auth_headers):
    usd = _acc(client, auth_headers, "Dollars", "USD")
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    for _ in range(3):
        _trade(client, auth_headers, usd, 100.0)                  # 3 × 100 USD
    for _ in range(2):
        _trade(client, auth_headers, cny, 700.0, commission=-70.0)  # 2 × 630 CNY net = 2 × 90 USD
    db = TestSession()
    try:
        stats = _collect_stats(_me(db), db, account_ids=[usd, cny])
        assert stats["total_pnl"] == 480
        assert stats["by_symbol"]["EURUSD"]["pnl"] == 480
        assert sum(d["pnl"] for d in stats["by_day_of_week"].values()) == 480
        assert stats["commission_total"] == -20

        me = _me(db)
        me.base_currency = "CNY"
        db.commit()
        stats = _collect_stats(_me(db), db, account_ids=[usd, cny])
        assert stats["total_pnl"] == 3360
        assert stats["commission_total"] == -140
    finally:
        db.close()


def test_diary_trade_pnl_in_the_users_currency(client, auth_headers):
    cny = _acc(client, auth_headers, "Yuan", "CNY")
    for i in range(5):
        _trade(client, auth_headers, cny, 700.0, notes=f"Followed the plan on setup number {i}")
    db = TestSession()
    try:
        data = _collect_diary_data(_me(db), db, account_ids=[cny])
    finally:
        db.close()
    assert [n["pnl"] for n in data["trade_notes"]] == [100.0] * 5


def _capture():
    captured: dict = {}

    def factory(*args, **kwargs):
        def create(**kw):
            captured.update(kw)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="Insight.")])
        return SimpleNamespace(messages=SimpleNamespace(create=create))

    return captured, factory


def test_prompts_name_the_yuan_with_its_symbol():
    captured, factory = _capture()
    with patch("anthropic.Anthropic", factory):
        ai_analysis._call_haiku({"total_trades": 5}, "en", "CNY")
    assert "CNY (¥)" in captured["system"]

    captured, factory = _capture()
    with patch("anthropic.Anthropic", factory):
        ai_mentor._call_haiku_mentor("stats", "Why?", "en", "CNY")
    assert "CNY (¥)" in captured["system"]
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_ai_currency.py -q -p no:cacheprovider`
Expected: FAIL — raw sums (e.g. `1560 != 480`) and `CNY ($)` in the prompt.

- [ ] **Step 3: `_collect_stats` converts** — in `backend/routers/ai_analysis.py`:

Module import — after `from ..plan_utils import get_user_plan, PLAN_FREE` add:

```python
from ..currencies import normalize_display, symbol as currency_symbol
```

Inside `_collect_stats` replace `    from ..analytics_helpers import NET_PNL` with `    from ..analytics_helpers import build_fx_scope`, then replace

```python
    if not account_ids:
        return None

    pnl_filter = [Trade.account_id.in_(account_ids), Trade.profit_loss.isnot(None)]
```

with

```python
    if not account_ids:
        return None

    # Every amount handed to the model is in the user's display currency — the
    # prompt says "amounts in {currency}", mixed-currency accounts included.
    fx = build_fx_scope(db, account_ids, normalize_display(user.base_currency))
    pnl_expr = fx.pnl

    pnl_filter = [Trade.account_id.in_(account_ids), Trade.profit_loss.isnot(None)]
```

Now every remaining `NET_PNL` in this file sits inside `_collect_stats`. Confirm, then rename them all (Edit tool, `replace_all`, `NET_PNL` → `pnl_expr`):

Run: `cd /f/app && grep -n "NET_PNL" backend/routers/ai_analysis.py`
Expected: 21 lines, all between the `def _collect_stats(` line and `def _call_haiku(`. After the rename the same grep prints nothing.

Day-of-week loop — replace

```python
    dow_rows = db.query(
        Trade.open_time, Trade.profit_loss, Trade.commission, Trade.swap,
        Account.timezone.label("acct_tz"),
```

with

```python
    dow_rows = db.query(
        Trade.account_id, Trade.currency,
        Trade.open_time, Trade.profit_loss, Trade.commission, Trade.swap,
        Account.timezone.label("acct_tz"),
```

and `        pl = float(r.profit_loss) + float(r.commission or 0) + float(r.swap or 0)` with

```python
        pl = ((float(r.profit_loss) + float(r.commission or 0) + float(r.swap or 0))
              * fx.row_factor(r.currency, r.account_id))
```

Fees — replace

```python
        func.sum(Trade.commission).label("total_comm"),
        func.sum(Trade.swap).label("total_swap"),
```

with

```python
        func.sum(fx.scale(Trade.commission)).label("total_comm"),
        func.sum(fx.scale(Trade.swap)).label("total_swap"),
```

- [ ] **Step 4: Prompt symbol + currency** — in `_call_haiku` replace

```python
    currency_symbols = {"USD": "$", "EUR": "€", "GBP": "£"}
    cur_sym = currency_symbols.get(currency, "$")
```

with `    cur_sym = currency_symbol(currency)`, and in `generate_analysis` replace `        insights = _call_haiku(stats, lang, user.base_currency or "USD")` with `        insights = _call_haiku(stats, lang, normalize_display(user.base_currency))`.

- [ ] **Step 5: `_collect_diary_data` converts** — replace

```python
    if not account_ids:
        return None

    # Trade notes
```

with

```python
    if not account_ids:
        return None

    # P&L in the user's display currency, like the stats payload.
    from ..analytics_helpers import build_fx_scope
    fx = build_fx_scope(db, account_ids, normalize_display(user.base_currency))

    # Trade notes
```

and `            "pnl": round(float(t.profit_loss) + float(t.commission or 0) + float(t.swap or 0), 2),` with

```python
            "pnl": round((float(t.profit_loss) + float(t.commission or 0) + float(t.swap or 0))
                         * fx.row_factor(t.currency, t.account_id), 2),
```

- [ ] **Step 6: AI mentor** — in `backend/routers/ai_mentor.py` add to the imports at the top:

```python
from ..currencies import normalize_display, symbol as currency_symbol
```

replace `    answer = _call_haiku_mentor(context, body.question, lang, user.base_currency or "USD", has_missed=has_missed)` with

```python
    answer = _call_haiku_mentor(context, body.question, lang, normalize_display(user.base_currency), has_missed=has_missed)
```

and in `_call_haiku_mentor` replace

```python
    currency_symbols = {"USD": "$", "EUR": "€", "GBP": "£"}
    cur_sym = currency_symbols.get(currency, "$")
```

with `    cur_sym = currency_symbol(currency)`.

- [ ] **Step 7: Run the tests to verify they pass**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_ai_currency.py tests/test_ai_mentor.py tests/test_ai_account_filter.py tests/test_ai_haiku_sdk_kwargs.py -q -p no:cacheprovider`
Expected: PASS.

- [ ] **Checkpoint** — no commit.

---

### Task 8: Crypto-sync trades carry `USDT`; data migration for old rows

**Files:**
- Modify: `backend/bybit_sync.py:254-272` (row dict in `_upload_bybit_trades`)
- Modify: `backend/binance_sync.py:571-593` (row dict in `_upload_trades`)
- Create: `backend/alembic/versions/<timestamp>_9c1e5a7d2f40_stamp_trade_currency_backtest_crypto.py` (via `alembic revision`)
- Test: `backend/tests/test_trade_currency_stamping.py` (new)

**Interfaces:**
- Produces: Alembic revision `9c1e5a7d2f40` (down_revision `e4a0ca771c30`); sync rows insert `currency="USDT"`; `currency` stays OUT of both upserts' `update_fields`.

- [ ] **Step 1: Write the failing tests** — create `backend/tests/test_trade_currency_stamping.py`:

```python
"""Trades whose P&L currency is NOT their account's get it stamped: Binance/Bybit
sync rows are USDT (on insert only — a re-sync never overwrites an edit), and the
data migration stamps the rows written before (backtest → USD, crypto sync → USDT)."""
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Boolean, Column, Integer, MetaData, String, Table, create_engine, text

from backend.models import Trade
from backend.tests.conftest import TestSession

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
PREV_REV = "e4a0ca771c30"
STAMP_REV = "9c1e5a7d2f40"


def _row(**over):
    base = {
        "symbol": "BTCUSDT", "direction": "buy", "status": "closed",
        "entry_price": 60000.0, "exit_price": 60500.0, "stop_loss": None, "take_profit": None,
        "lots": 0.1, "profit_loss": 50.0, "commission": -0.5, "swap": 0.0,
        "open_time": datetime(2026, 4, 3, 10, tzinfo=timezone.utc),
        "close_time": datetime(2026, 4, 3, 11, tzinfo=timezone.utc),
    }
    base.update(over)
    return base


def _account(client, headers):
    # CNY on purpose: the synced P&L is USDT whatever the account's label says.
    r = client.post("/api/accounts/", json={"name": "Crypto", "initial_balance": 1000.0, "currency": "CNY"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_bybit_sync_stamps_usdt_and_keeps_an_edit(client, auth_headers):
    from backend import bybit_sync
    aid = _account(client, auth_headers)
    db = TestSession()
    try:
        bybit_sync._upload_bybit_trades(db, aid, [_row(bybit_order_id="BY-1")])
        t = db.query(Trade).filter(Trade.bybit_order_id == "BY-1").one()
        assert t.currency == "USDT"
        t.currency = "USD"                 # a manual edit in the journal
        db.commit()
        bybit_sync._upload_bybit_trades(db, aid, [_row(bybit_order_id="BY-1", profit_loss=55.0)])
        db.expire_all()
        t = db.query(Trade).filter(Trade.bybit_order_id == "BY-1").one()
        assert t.currency == "USD"         # currency is not in the upsert update-set
        assert t.profit_loss == 55.0       # broker facts still update
    finally:
        db.close()


def test_binance_sync_stamps_usdt_and_keeps_an_edit(client, auth_headers):
    from backend.binance_sync import _upload_trades
    aid = _account(client, auth_headers)
    db = TestSession()
    try:
        _upload_trades(db, aid, [_row(symbol="ETHUSDT", binance_trade_id="BN-1")])
        t = db.query(Trade).filter(Trade.binance_trade_id == "BN-1").one()
        assert t.currency == "USDT"
        t.currency = "USD"
        db.commit()
        _upload_trades(db, aid, [_row(symbol="ETHUSDT", binance_trade_id="BN-1", profit_loss=55.0)])
        db.expire_all()
        t = db.query(Trade).filter(Trade.binance_trade_id == "BN-1").one()
        assert t.currency == "USD"
        assert t.profit_loss == 55.0
    finally:
        db.close()


def _legacy_schema(engine):
    """Only the columns the stamp revision touches."""
    meta = MetaData()
    Table("accounts", meta, Column("id", Integer, primary_key=True), Column("is_backtest", Boolean))
    Table(
        "trades", meta,
        Column("id", Integer, primary_key=True), Column("account_id", Integer),
        Column("currency", String), Column("binance_trade_id", String), Column("bybit_order_id", String),
    )
    meta.create_all(engine)


def test_migration_stamps_backtest_and_crypto_rows(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'stamp.db'}"
    eng = create_engine(url)
    _legacy_schema(eng)
    with eng.begin() as c:
        c.execute(text("INSERT INTO accounts (id, is_backtest) VALUES (1, 1), (2, 0)"))
        c.execute(text(
            "INSERT INTO trades (id, account_id, currency, binance_trade_id, bybit_order_id) VALUES "
            "(1, 1, NULL, NULL, NULL), "      # backtest            -> USD
            "(2, 1, 'EUR', NULL, NULL), "     # explicit            -> untouched
            "(3, 2, NULL, 'B-1', NULL), "     # binance sync        -> USDT
            "(4, 2, NULL, NULL, 'Y-1'), "     # bybit sync          -> USDT
            "(5, 2, NULL, NULL, NULL), "      # MT5/manual          -> keeps NULL (the account's)
            "(6, 2, 'CNY', 'B-2', NULL)"      # explicit            -> untouched
        ))
        c.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL, "
                       "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"))
        c.execute(text(f"INSERT INTO alembic_version VALUES ('{PREV_REV}')"))
    eng.dispose()

    # env.py reads ALEMBIC_DATABASE_URL before settings.DATABASE_URL — the only
    # way to aim command.upgrade at this disposable file (see test_migrations.py).
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    command.upgrade(Config(str(ALEMBIC_INI)), STAMP_REV)

    eng2 = create_engine(url)
    try:
        with eng2.connect() as c:
            got = dict(c.execute(text("SELECT id, currency FROM trades ORDER BY id")).all())
    finally:
        eng2.dispose()
    assert got == {1: "USD", 2: "EUR", 3: "USDT", 4: "USDT", 5: None, 6: "CNY"}
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_trade_currency_stamping.py -q -p no:cacheprovider`
Expected: FAIL — `None != 'USDT'` and `Can't locate revision identified by '9c1e5a7d2f40'`.

- [ ] **Step 3: Stamp USDT in the syncs** — in `backend/bybit_sync.py` (`_upload_bybit_trades`), directly after `            "bybit_order_id": order_id,` add:

```python
            # P&L is USDT whatever currency the user picked for the account.
            # Set on INSERT only (not in the update-set below), so a manual
            # edit survives re-syncs.
            "currency": "USDT",
```

In `backend/binance_sync.py` (`_upload_trades`), directly after `            "binance_trade_id": trade_id,` add the same four lines.

- [ ] **Step 4: Create the revision**

Run: `cd /f/app && "$PY" -m alembic -c backend/alembic.ini revision -m "stamp_trade_currency_backtest_crypto" --rev-id 9c1e5a7d2f40`
Expected: `Generating ...backend/alembic/versions/2026..._9c1e5a7d2f40_stamp_trade_currency_backtest_crypto.py ...  done`, with `down_revision = 'e4a0ca771c30'` inside.

Replace the generated file's docstring, `upgrade()` and `downgrade()` (keep the generated `revision`/`down_revision`/`branch_labels`/`depends_on` lines and `Create Date`) so the file reads:

```python
"""stamp_trade_currency_backtest_crypto

Data repair for the multi-currency conversion (spec
docs/superpowers/specs/2026-09-26-multi-currency-cny-design.md): a trade with
currency NULL now converts in its ACCOUNT's currency. Two kinds of rows stored
NULL although their P&L is not in the account's currency:

- backtest trades: the simulator computes P&L in USD (computePnL) even on a
  EUR/RUB backtest account; the frontend now saves them with currency='USD';
- Binance/Bybit sync trades: P&L is USDT whatever currency the user picked for
  the account; the syncs now write currency='USDT' on insert.

Stamping them keeps the numbers these trades showed before (NULL used to
convert as USD). Idempotent: only NULL rows are touched.

Revision ID: 9c1e5a7d2f40
Revises: e4a0ca771c30
Create Date: <keep the generated value>
"""
from typing import Sequence, Union

from alembic import op

revision: str = '9c1e5a7d2f40'
down_revision: Union[str, None] = 'e4a0ca771c30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE trades SET currency = 'USD' "
        "WHERE currency IS NULL "
        "AND account_id IN (SELECT id FROM accounts WHERE is_backtest = true)"
    )
    op.execute(
        "UPDATE trades SET currency = 'USDT' "
        "WHERE currency IS NULL "
        "AND (binance_trade_id IS NOT NULL OR bybit_order_id IS NOT NULL)"
    )


def downgrade() -> None:
    # Irreversible data repair: stamped rows are indistinguishable from rows
    # written with an explicit currency, and the stamped values are correct.
    pass
```

(`Create Date: <keep the generated value>` means: leave the timestamp line Alembic generated.)

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_trade_currency_stamping.py tests/test_sync_sl_tp_preservation.py tests/test_binance_sync.py tests/test_migrations.py -q -p no:cacheprovider`
Expected: PASS (`test_migrations.py` replays the full chain, now including the new revision, on an empty SQLite DB).

- [ ] **Checkpoint** — no commit.

---

### Task 9: Frontend currency registry + `useCurrency` symbols

**Files:**
- Create: `frontend/lib/currencies.ts`
- Modify: `frontend/lib/useCurrency.ts:6,25` (symbols from the registry)
- Test: `frontend/__tests__/currencies.test.ts` (new), `frontend/__tests__/useCurrency.test.tsx` (new)

**Interfaces:**
- Produces: `CURRENCIES` (readonly `{ code, symbol }[]`: USD $, EUR €, GBP £, CNY ¥); `currencySymbol(code: string | null | undefined): string` (unknown → `"<CODE> "`); `currencyLabel(code: string): string` (→ `"CNY (¥)"`).

- [ ] **Step 1: Write the failing tests**

Create `frontend/__tests__/currencies.test.ts`:

```ts
import { CURRENCIES, currencyLabel, currencySymbol } from "@/lib/currencies";

describe("currency registry", () => {
  it("offers the yuan next to the existing currencies", () => {
    expect(CURRENCIES.map((c) => c.code)).toEqual(["USD", "EUR", "GBP", "CNY"]);
    expect(currencySymbol("CNY")).toBe("¥");
    expect(currencyLabel("CNY")).toBe("CNY (¥)");
    expect(currencyLabel("USD")).toBe("USD ($)");
  });

  it("never shows a dollar sign for a currency it does not know", () => {
    expect(currencySymbol("CHF")).toBe("CHF ");
    expect(currencySymbol(null)).toBe("$");
    expect(currencySymbol("usd")).toBe("$");
  });
});
```

Create `frontend/__tests__/useCurrency.test.tsx`:

```tsx
import React from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import api from "@/lib/api";
import { useCurrency } from "@/lib/useCurrency";
import { useAuthStore } from "@/store/auth";

jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));

const mockedGet = api.get as jest.Mock;
const RATES = { USD: 1, EUR: 0.9, GBP: 0.8, CNY: 7.2 };
const USER = {
  id: 1, email: "t@t.t", username: "trader", is_verified: true, is_admin: false,
  base_currency: "CNY", has_viewed_tutorial: true,
};

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => {
  mockedGet.mockReset();
  mockedGet.mockResolvedValue({ data: RATES });
  useAuthStore.setState({ user: USER });
});

describe("useCurrency with the yuan", () => {
  it("shows yuan with ¥ and converts into it", async () => {
    const { result } = renderHook(() => useCurrency(), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.rates).toEqual(RATES));
    expect(result.current.symbol).toBe("¥");
    expect(result.current.convert(10, "USD")).toBeCloseTo(72);
    expect(result.current.convert(72, "CNY")).toBe(72);        // already the display currency
    expect(result.current.convert(9, "EUR")).toBeCloseTo(72);  // EUR → USD → CNY
    expect(result.current.convert(10, "USDT")).toBeCloseTo(72); // stablecoin converts as USD
    expect(result.current.format(-72, "CNY")).toBe("-¥72.00");
  });

  it("converts a yuan amount into another display currency", async () => {
    useAuthStore.setState({ user: { ...USER, base_currency: "EUR" } });
    const { result } = renderHook(() => useCurrency(), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.rates).toEqual(RATES));
    expect(result.current.symbol).toBe("€");
    expect(result.current.convert(72, "CNY")).toBeCloseTo(9);
  });
});
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd /f/app/frontend && npx jest __tests__/currencies.test.ts __tests__/useCurrency.test.tsx`
Expected: FAIL — `Cannot find module '@/lib/currencies'`; `symbol` is `"$"` for CNY.

- [ ] **Step 3: Create `frontend/lib/currencies.ts`**

```ts
/** Currencies a user can pick — as an account's currency or as the display
 *  currency in Settings. Mirrors SUPPORTED/SYMBOLS in backend/currencies.py;
 *  keep the two lists identical (adding a currency is one line in each file). */
export const CURRENCIES = [
  { code: "USD", symbol: "$" },
  { code: "EUR", symbol: "€" },
  { code: "GBP", symbol: "£" },
  { code: "CNY", symbol: "¥" },
] as const;

const SYMBOLS: Record<string, string> = Object.fromEntries(CURRENCIES.map((c) => [c.code, c.symbol]));

/** Symbol to prefix an amount with. A code outside the list (e.g. a cTrader
 *  deposit currency such as "CHF") renders as the code plus a space — never as
 *  a misleading "$". */
export function currencySymbol(code: string | null | undefined): string {
  const c = (code || "USD").toUpperCase();
  return SYMBOLS[c] ?? `${c} `;
}

/** Picker label, e.g. "CNY (¥)". */
export function currencyLabel(code: string): string {
  const sym = SYMBOLS[code];
  return sym ? `${code} (${sym})` : code;
}
```

- [ ] **Step 4: `useCurrency` takes its symbols from the registry** — in `frontend/lib/useCurrency.ts` replace `const SYMBOLS: Record<string, string> = { USD: "$", EUR: "€", GBP: "£" };` with

```ts
import { currencySymbol } from "./currencies";
```

(moved up next to the other imports), and replace `  const symbol = SYMBOLS[displayCurrency] || "$";` with `  const symbol = currencySymbol(displayCurrency);`.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd /f/app/frontend && npx jest __tests__/currencies.test.ts __tests__/useCurrency.test.tsx`
Expected: PASS.

- [ ] **Checkpoint** — no commit.

---

### Task 10: Analytics currency end-to-end + an explicit source currency everywhere (frontend)

**Files:**
- Modify: `frontend/lib/types.ts:175-208` (`Analytics.currency`)
- Modify: `frontend/lib/queries.ts:1-4, 25-28, 208-247, 286-304`
- Modify: `frontend/lib/useCurrency.ts` (required source + `SourceCurrency`)
- Modify: `frontend/components/PnLBadge.tsx` (required `sourceCurrency`)
- Modify (call sites): `frontend/app/dashboard/page.tsx`, `frontend/app/dashboard/calendar/page.tsx`, `frontend/components/TradeCalendar.tsx`, `frontend/app/dashboard/journal/JournalContent.tsx`, `frontend/app/dashboard/analytics/AnalyticsContent.tsx`, `frontend/app/dashboard/trading/page.tsx`
- Test: `frontend/__tests__/queriesCurrency.test.tsx` (new)

**Interfaces:**
- Consumes: backend `?currency=` on `/trades/analytics` and `/trades/`; `AnalyticsSummary.currency`; `TradeOut.currency` = effective currency.
- Produces: `Analytics.currency: string`; `export type SourceCurrency = string | null | undefined` (in `lib/useCurrency.ts`); `convert(amount, source)`, `format(amount, source, decimals?)`, `formatNoSign(amount, source, decimals?)` with a REQUIRED `source`; `<PnLBadge sourceCurrency>` REQUIRED. Query keys get `currency` appended LAST.

The rule for every call site (also for the implementer of any future one):

| amount comes from | source to pass |
|---|---|
| one trade (`t.net_pnl`, `t.profit_loss`, `t.commission`) | `t.currency` |
| an `/analytics` field (`a.*`) | `a.currency` (or `analytics?.currency`) |
| a sum you already built with `convert(...)` | `currency` from `useCurrency()` (identity) |
| an MT5 risk preview (`tick_value` is in the deposit currency) | the account's `currency` |

- [ ] **Step 1: Write the failing test** — create `frontend/__tests__/queriesCurrency.test.tsx`:

```tsx
import React from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import api from "@/lib/api";
import { useAnalytics, useTrades } from "@/lib/queries";
import { useAuthStore } from "@/store/auth";

jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));

const mockedGet = api.get as jest.Mock;
const USER = {
  id: 1, email: "t@t.t", username: "trader", is_verified: true, is_admin: false,
  base_currency: "CNY", has_viewed_tutorial: true,
};

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  };
}

beforeEach(() => {
  mockedGet.mockReset();
  mockedGet.mockResolvedValue({ data: { items: [], total: 0, page: 1, pages: 1, pnl_filter_excluded_count: 0 } });
  useAuthStore.setState({ user: USER });
});

describe("money requests carry the display currency", () => {
  it("useAnalytics asks the server for the user's currency", async () => {
    renderHook(() => useAnalytics(), { wrapper: makeWrapper() });
    await waitFor(() => expect(mockedGet).toHaveBeenCalled());
    expect(mockedGet.mock.calls[0][0]).toContain("currency=CNY");
  });

  it("useTrades asks the server for the user's currency", async () => {
    renderHook(() => useTrades({ sortBy: "profit_loss" }), { wrapper: makeWrapper() });
    await waitFor(() => expect(mockedGet).toHaveBeenCalled());
    expect(mockedGet.mock.calls[0][0]).toContain("currency=CNY");
  });

  it("falls back to USD before the user is loaded", async () => {
    useAuthStore.setState({ user: null });
    renderHook(() => useAnalytics(), { wrapper: makeWrapper() });
    await waitFor(() => expect(mockedGet).toHaveBeenCalled());
    expect(mockedGet.mock.calls[0][0]).toContain("currency=USD");
  });
});
```

- [ ] **Step 2: Run it to verify it fails**

Run: `cd /f/app/frontend && npx jest __tests__/queriesCurrency.test.tsx`
Expected: FAIL — the URLs contain no `currency=`.

- [ ] **Step 3: Send the display currency** — in `frontend/lib/queries.ts`:

Imports — after `import { useMentorStore } from "@/store/mentor";` add `import { useAuthStore } from "@/store/auth";`.

After the `_sortAccountCsv` function add:

```ts
/** Display currency money is requested in — the logged-in user's (also while a
 *  mentor views a student). Sent as `currency` and appended LAST to the
 *  analytics/trades keys, so switching it in Settings refetches while
 *  positional key checks (isTradesQueryForAccount) keep working. */
function useDisplayCurrency(): string {
  return useAuthStore((s) => s.user?.base_currency) || "USD";
}
```

`KEYS.analytics` — replace the line with:

```ts
  analytics: (accountId?: string, symbol?: string, fromDate?: string, toDate?: string, breakevenThreshold?: number, minPnl?: number, maxPnl?: number, currency?: string) => ["analytics", _sid(), accountId, symbol, fromDate, toDate, breakevenThreshold ?? 0, minPnl ?? null, maxPnl ?? null, currency ?? null],
```

`useTrades` — replace (this block exists only in `useTrades`; it is the one followed by `if (status)`)

```ts
  accountId = _sortAccountCsv(accountId);
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (symbol) params.set("symbol", symbol);
  if (status) params.set("status", status);
```

with

```ts
  accountId = _sortAccountCsv(accountId);
  const currency = useDisplayCurrency();
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (symbol) params.set("symbol", symbol);
  if (status) params.set("status", status);
```

then replace

```ts
  params.set("sort_dir", sortDir);

  return useQuery({
    queryKey: KEYS.trades(accountId, symbol, page, pageSize, sortBy, sortDir, status, includeCancelled, fromDate, toDate, breakevenThreshold ?? 0, minPnl ?? null, maxPnl ?? null),
```

with

```ts
  params.set("sort_dir", sortDir);
  params.set("currency", currency);

  return useQuery({
    queryKey: KEYS.trades(accountId, symbol, page, pageSize, sortBy, sortDir, status, includeCancelled, fromDate, toDate, breakevenThreshold ?? 0, minPnl ?? null, maxPnl ?? null, currency),
```

(`useMissedTrades` sets `sort_dir` to the literal `"desc"`, so this block is unique.)

`useAnalytics` — replace

```ts
  if (maxPnl !== undefined) params.set("max_pnl", String(maxPnl));
  const qs = params.toString();
  return useQuery({
    queryKey: KEYS.analytics(accountId, symbol, fromDate, toDate, breakevenThreshold, minPnl, maxPnl),
```

with

```ts
  if (maxPnl !== undefined) params.set("max_pnl", String(maxPnl));
  const currency = useDisplayCurrency();
  params.set("currency", currency);
  const qs = params.toString();
  return useQuery({
    queryKey: KEYS.analytics(accountId, symbol, fromDate, toDate, breakevenThreshold, minPnl, maxPnl, currency),
```

(`useMissedTrades` stays as is: no P&L filter, no P&L sort — `currency` would change nothing.)

In `frontend/lib/types.ts`, `interface Analytics`, after `  initial_balance: number | null;` add:

```ts
  /** Currency every money field above is in (the `currency` it was requested
   *  in — the server converts each trade into it). Pass it as the source when
   *  formatting: `format(v, a.currency)`. */
  currency: string;
```

- [ ] **Step 4: Run it to verify it passes**

Run: `cd /f/app/frontend && npx jest __tests__/queriesCurrency.test.tsx`
Expected: PASS.

- [ ] **Step 5: Make the source currency required** — in `frontend/lib/useCurrency.ts`, add above `export function useExchangeRates()`:

```ts
/** Where an amount comes from — REQUIRED on every call so no call site can
 *  silently assume dollars again:
 *   - a trade's value              → `t.currency` (the API returns its effective currency)
 *   - an /analytics field          → `analytics.currency` (the server converted it)
 *   - a sum built with convert()   → `currency` from this hook (identity)
 *   - a real dollar amount         → "USD"
 *  null/undefined convert as USD. */
export type SourceCurrency = string | null | undefined;
```

and change the three signatures:

```ts
  const convert = useCallback((amount: number, sourceCurrency: SourceCurrency): number => {
```
```ts
  const format = useCallback((amount: number, sourceCurrency: SourceCurrency, decimals = 2): string => {
```
```ts
  const formatNoSign = useCallback((amount: number, sourceCurrency: SourceCurrency, decimals = 2): string => {
```

In `frontend/components/PnLBadge.tsx` add `import type { SourceCurrency } from "@/lib/useCurrency";` (merge with the existing `useCurrency` import: `import { useCurrency, type SourceCurrency } from "@/lib/useCurrency";`) and replace

```ts
  /** Source currency for conversion. Default = user's base. */
  sourceCurrency?: string | null;
```

with

```ts
  /** Currency `value` is in — required (see SourceCurrency in lib/useCurrency):
   *  `t.currency` for a trade, `analytics.currency` for an /analytics field,
   *  useCurrency().currency for a sum already converted on the client. */
  sourceCurrency: SourceCurrency;
```

- [ ] **Step 6: Let tsc list every implicit-USD call site**

Run: `cd /f/app/frontend && npx tsc --noEmit`
Expected: errors (“Expected 2-3 arguments, but got 1” / “Property 'sourceCurrency' is missing”) at exactly:
`app/dashboard/analytics/AnalyticsContent.tsx` lines 236, 302, 448, 602, 720, 1045, 1089, 1244, 1246, 1316, 1357, 1382, 1408, 1419, 1522, 1551, 1578, 1605, 1708; `app/dashboard/journal/JournalContent.tsx` 553, 952; `app/dashboard/page.tsx` 246; `app/dashboard/trading/page.tsx` 490, 510; `components/TradeCalendar.tsx` 377, 463. If tsc reports a site not in this list, classify it with the table above.

- [ ] **Step 7: Overview page** — `frontend/app/dashboard/page.tsx`:

Replace

```ts
  // Analytics aggregates are summed server-side in each trade's native currency;
  // convert to the user's display currency so the charts match the (converted)
  // scalar cards and the currSym axis. When all accounts share one currency we
  // convert from it; mixed-currency falls back to USD (the unavoidable server-
  // aggregation limitation), matching the calendar page.
  const acctCurrency = useMemo(() => {
    const curs = new Set(accounts.map((acc) => acc.currency));
    return curs.size === 1 ? [...curs][0] : null;
  }, [accounts]);
```

with

```ts
  // /analytics converts every trade into the display currency on the server
  // and names it in `a.currency`. Passing that as the source is an identity
  // normally, and keeps the kept-previous response right while a currency
  // switch refetches.
```

In the `dailyPnl` line replace `pnl: convert(d.pnl, acctCurrency)` with `pnl: convert(d.pnl, a?.currency)` and its deps `[a?.daily_pnl, convert, acctCurrency]` with `[a?.daily_pnl, a?.currency, convert]`.
In the `equityCurve` line replace `balance: convert(d.equity, acctCurrency)` with `balance: convert(d.equity, a?.currency)` and its deps `[a?.equity_curve, convert, acctCurrency]` with `[a?.equity_curve, a?.currency, convert]`.
Replace `  const fmt = (n: number) => fmtCurrency(n);` with `  const fmt = (n: number) => fmtCurrency(n, a?.currency);`.

- [ ] **Step 8: Calendar page** — `frontend/app/dashboard/calendar/page.tsx`:

Delete

```ts
  // The server equity series sums P&L in each trade's native currency without
  // conversion. When all accounts share one currency we can convert it correctly
  // (matching the per-trade daily-P&L bars); mixed-currency falls back to USD —
  // the same unavoidable limitation as the server-side aggregation itself.
  const acctCurrency = useMemo(() => {
    const curs = new Set(accounts.map((a) => a.currency));
    return curs.size === 1 ? [...curs][0] : null;
  }, [accounts]);

```

In the comment above `useAnalytics()` replace `  // is cumulative P&L (from 0) in trade currency; add the converted initial` with `  // is cumulative P&L (from 0) in analytics.currency; add the converted initial`.
Replace `      balance: parseFloat((totalInitialBalance + convert(d.equity, acctCurrency)).toFixed(2)),` with `      balance: parseFloat((totalInitialBalance + convert(d.equity, analytics?.currency)).toFixed(2)),` and `    [analytics?.equity_curve, totalInitialBalance, convert, acctCurrency],` with `    [analytics?.equity_curve, analytics?.currency, totalInitialBalance, convert],`.

- [ ] **Step 9: Calendar component** — `frontend/components/TradeCalendar.tsx`:

`  const { symbol: currSym, format: fmtCurrency, formatNoSign: fmtAbs, convert } = useCurrency();` → `  const { symbol: currSym, format: fmtCurrency, formatNoSign: fmtAbs, convert, currency: displayCurrency } = useCurrency();`
`                <PnLBadge value={selectedDay.pnl} shade={500} />` → `                <PnLBadge value={selectedDay.pnl} sourceCurrency={displayCurrency} shade={500} />`
`                <PnLBadge value={selectedWeek.pnl} shade={500} />` → `                <PnLBadge value={selectedWeek.pnl} sourceCurrency={displayCurrency} shade={500} />`

(Day/week sums in `dayStatsMap` are built with `convert(..., t.currency)` — already in the display currency; the badge used to convert them a second time.)

- [ ] **Step 10: Journal** — `frontend/app/dashboard/journal/JournalContent.tsx`:

Both components' hook line `  const { symbol: currSym, format: fmtCurrency, convert } = useCurrency();` (identical at ~267 and ~723 — Edit with `replace_all`) → `  const { symbol: currSym, format: fmtCurrency, convert, currency: displayCurrency } = useCurrency();`
`            <PnLBadge value={pnl} />` → `            <PnLBadge value={pnl} sourceCurrency={displayCurrency} />`
`                  <PnLBadge value={pnl} className="text-xs font-medium" />` → `                  <PnLBadge value={pnl} sourceCurrency={displayCurrency} className="text-xs font-medium" />`

- [ ] **Step 11: MT5 trading page** — `frontend/app/dashboard/trading/page.tsx`:

`  // $ risk display` → 

```ts
  // Risk/reward preview. MT5's tick_value is in the account's deposit
  // currency, so these amounts are too (the *Usd names are historical).
```

`convert(slRiskUsd).toFixed(2)` → `convert(slRiskUsd, acct?.currency).toFixed(2)`; `convert(tpRewardUsd).toFixed(2)` → `convert(tpRewardUsd, acct?.currency).toFixed(2)`.

- [ ] **Step 12: Analytics page** — `frontend/app/dashboard/analytics/AnalyticsContent.tsx`:

(a) `computeStats` sums in the display currency — replace the function with:

```ts
/** Win/loss tallies and P&L totals for a trade list. Money is summed in the
 *  display currency — `toDisplay` is useCurrency().convert — because a
 *  drill-down can mix USD and CNY trades. */
function computeStats(trades: Trade[], toDisplay: (amount: number, source: SourceCurrency) => number) {
  const pnlTrades = trades.filter((t) => t.profit_loss != null);
  const disp = (t: Trade) => toDisplay(_pnl(t), t.currency);
  const wins = pnlTrades.filter((t) => _pnl(t) > 0);
  const losses = pnlTrades.filter((t) => _pnl(t) < 0);
  const totalPnl = pnlTrades.reduce((s, t) => s + disp(t), 0);
  const grossProfit = wins.reduce((s, t) => s + disp(t), 0);
  const grossLoss = Math.abs(losses.reduce((s, t) => s + disp(t), 0));
  const winRate = pnlTrades.length > 0 ? (wins.length / pnlTrades.length) * 100 : 0;
  const profitFactor = grossLoss > 0 ? grossProfit / grossLoss : grossProfit > 0 ? Infinity : 0;
  const avgPnl = pnlTrades.length > 0 ? totalPnl / pnlTrades.length : 0;
  return { count: pnlTrades.length, wins: wins.length, losses: losses.length, winRate, totalPnl, avgPnl, profitFactor };
}
```

and change the file's `useCurrency` import to `import { useCurrency, type SourceCurrency } from "@/lib/useCurrency";`.

(b) `TradesListModal` — replace

```ts
  const { format: fmtCurrency } = useCurrency();
  const fmt = (n: number) => fmtCurrency(n);
```

with

```ts
  const { format: fmtCurrency, convert, currency: displayCurrency } = useCurrency();
```

then `  const stats = useMemo(() => computeStats(filtered), [filtered]);` → `  const stats = useMemo(() => computeStats(filtered, convert), [filtered, convert]);` and `{t.net_pnl != null ? fmt(t.net_pnl) : "—"}` → `{t.net_pnl != null ? fmtCurrency(t.net_pnl, t.currency) : "—"}`.

(c) `InlineTradesList` and `ComboTab` share the identical hook line `  const { format: fmtCurrency, formatNoSign: fmtAbs } = useCurrency();` — Edit with `replace_all` → `  const { format: fmtCurrency, formatNoSign: fmtAbs, convert, currency: displayCurrency } = useCurrency();`
In `InlineTradesList` replace

```ts
    const totalPnl = pnlTrades.reduce((s, t) => s + _pnl(t), 0);
    return { count: trades.length, winRate: pnlTrades.length ? Math.round(wins.length / pnlTrades.length * 100) : 0, totalPnl };
  }, [trades]);
```

with

```ts
    const totalPnl = pnlTrades.reduce((s, t) => s + convert(_pnl(t), t.currency), 0);
    return { count: trades.length, winRate: pnlTrades.length ? Math.round(wins.length / pnlTrades.length * 100) : 0, totalPnl };
  }, [trades, convert]);
```

In `ComboTab`: `  const stats = useMemo(() => computeStats(filteredTrades), [filteredTrades]);` → `  const stats = useMemo(() => computeStats(filteredTrades, convert), [filteredTrades, convert]);`

(d) The three drill-down totals `<PnLBadge value={stats.totalPnl} />` (identical, in TradesListModal / InlineTradesList / ComboTab — Edit with `replace_all`) → `<PnLBadge value={stats.totalPnl} sourceCurrency={displayCurrency} />`.

(e) `DurationPerfChart`: `      pnl: convert(p.pnl),` → `      pnl: convert(p.pnl, analytics?.currency),` and `    [analytics?.duration_perf, convert],` → `    [analytics?.duration_perf, analytics?.currency, convert],`.

(f) `PnlHeatmap`: `${currSym}${convert(cell.pnl).toFixed(0)}` → `${currSym}${convert(cell.pnl, analytics?.currency).toFixed(0)}`.

(g) `AnalyticsPageContent` — replace

```ts
  const { symbol: currSym, format: fmtCurrency, formatNoSign: fmtAbs, convert } = useCurrency();
  const fmt = (n: number) => fmtCurrency(n);
```

with

```ts
  const { symbol: currSym, format: fmtCurrency, formatNoSign: fmtAbs, convert } = useCurrency();
```

and replace `  const a = analytics;` with

```ts
  const a = analytics;
  // Every /analytics money field is already in a.currency (converted server-side).
  const fmt = (n: number) => fmtCurrency(n, a?.currency);
```

(h) Remaining `AnalyticsPageContent` sites (all `/analytics` data → `a.currency`):
- `value: a ? fmtAbs(a.total_profit_loss) : "—"` → `value: a ? fmtAbs(a.total_profit_loss, a.currency) : "—"`
- `value: a ? fmtAbs(a.avg_profit) : "—"` → `value: a ? fmtAbs(a.avg_profit, a.currency) : "—"`
- `{t("trades.pnl")} : {fmtAbs(val)}` → `{t("trades.pnl")} : {fmtAbs(val, a?.currency)}`
- `` `+${currSym}${convert(pnl).toFixed(0)}` : `-${currSym}${Math.abs(convert(pnl)).toFixed(0)}` `` → `` `+${currSym}${convert(pnl, a?.currency).toFixed(0)}` : `-${currSym}${Math.abs(convert(pnl, a?.currency)).toFixed(0)}` ``
- `<PnLBadge value={dayStat.pnl} />` → `<PnLBadge value={dayStat.pnl} sourceCurrency={a?.currency} />`
- `` tickFormatter={(v: number) => `${currSym}${convert(v).toFixed(0)}`} `` → `` tickFormatter={(v: number) => `${currSym}${convert(v, a?.currency).toFixed(0)}`} ``
- `P&L: {fmtAbs(pnl)}` → `P&L: {fmtAbs(pnl, a?.currency)}`
- `<PnLBadge value={best.total_pnl} className="font-medium" />` → `<PnLBadge value={best.total_pnl} sourceCurrency={a?.currency} className="font-medium" />`
- `<PnLBadge value={tg.total_pnl} className="w-20 text-right font-medium" />` (3 identical — `replace_all`) → `<PnLBadge value={tg.total_pnl} sourceCurrency={a?.currency} className="w-20 text-right font-medium" />`
- `{currSym}{Math.abs(convert(v)).toFixed(0)}</span>;` (the discipline `fmtPnl`) → `{currSym}{Math.abs(convert(v, a?.currency)).toFixed(0)}</span>;`

- [ ] **Step 13: Type-check, test, lint**

Run: `cd /f/app/frontend && npx tsc --noEmit`
Expected: no errors.
Run: `cd /f/app/frontend && npx jest`
Expected: all suites PASS.
Run: `cd /f/app/frontend && npm run lint`
Expected: no errors.

- [ ] **Checkpoint** — no commit.

---

### Task 11: Pickers, account balances, import currency, backtest stamp (frontend)

**Files:**
- Modify: `frontend/app/dashboard/settings/page.tsx:14-21, 135-145`
- Modify: `frontend/app/dashboard/accounts/page.tsx` (imports; card lines 667-675; create-form select 1013-1017)
- Modify: `frontend/components/TradeModal.tsx` (imports; currency buttons ~588)
- Modify: `frontend/app/dashboard/trades/page.tsx` — `ImportModal` (245, 268-296, 390-391, 969-983) + imports
- Modify: `frontend/app/dashboard/trading/page.tsx:316` + imports
- Modify: `frontend/app/dashboard/backtest/page.tsx:696-708` (trade save payload)

**Interfaces:**
- Consumes: `CURRENCIES`, `currencyLabel`, `currencySymbol` (Task 9)

- [ ] **Step 1: Settings** — in `frontend/app/dashboard/settings/page.tsx` delete

```ts
const CURRENCIES = [
  { code: "USD", label: "USD ($)" },
  { code: "EUR", label: "EUR (€)" },
  { code: "GBP", label: "GBP (£)" },
];
```

add after `import { notifyError } from "@/lib/errors";`:

```ts
import { CURRENCIES, currencyLabel } from "@/lib/currencies";
```

and replace the whole currency button row (the language row above also renders `{label}`, so replace the block, not the line)

```tsx
            <div className="flex gap-2">
              {CURRENCIES.map(({ code, label }) => (
                <button
                  key={code}
                  onClick={() => handleCurrencyChange(code)}
                  className={`px-3 py-1.5 rounded-lg text-sm border transition-colors ${(user?.base_currency || "USD") === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {label}
                </button>
              ))}
            </div>
```

with

```tsx
            <div className="flex flex-wrap justify-end gap-2">
              {CURRENCIES.map(({ code }) => (
                <button
                  key={code}
                  onClick={() => handleCurrencyChange(code)}
                  className={`px-3 py-1.5 rounded-lg text-sm border transition-colors ${(user?.base_currency || "USD") === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {currencyLabel(code)}
                </button>
              ))}
            </div>
```

- [ ] **Step 2: Accounts page** — in `frontend/app/dashboard/accounts/page.tsx` add after `import { TZ_PRESETS } from "@/lib/timezones";`:

```ts
import { CURRENCIES, currencyLabel, currencySymbol } from "@/lib/currencies";
```

Card balance — `                ${(acc.current_balance ?? acc.initial_balance).toLocaleString()}` → `                {currencySymbol(acc.currency)}{(acc.current_balance ?? acc.initial_balance).toLocaleString()}` and `                  {t("accounts.initial")}: ${acc.initial_balance.toLocaleString()}` → `                  {t("accounts.initial")}: {currencySymbol(acc.currency)}{acc.initial_balance.toLocaleString()}`.

Create-form select — replace

```tsx
                    <SelectItem value="USD" label="USD ($)">USD ($)</SelectItem>
                    <SelectItem value="EUR" label="EUR (€)">EUR (€)</SelectItem>
                    <SelectItem value="GBP" label="GBP (£)">GBP (£)</SelectItem>
```

with

```tsx
                    {CURRENCIES.map(({ code }) => (
                      <SelectItem key={code} value={code} label={currencyLabel(code)}>{currencyLabel(code)}</SelectItem>
                    ))}
```

- [ ] **Step 3: Trade modal** — in `frontend/components/TradeModal.tsx` add `import { CURRENCIES } from "@/lib/currencies";` to the imports and replace `                  {["USD", "EUR", "GBP"].map((c) => (` with `                  {CURRENCIES.map(({ code: c }) => (`.

- [ ] **Step 4: Import dialog — currency follows the account** — in `frontend/app/dashboard/trades/page.tsx`:

Imports — add `import { CURRENCIES, currencyLabel } from "@/lib/currencies";`.

Prop type — in `function ImportModal({ ... }: {` replace `  accounts: { id: number; name: string; is_backtest?: boolean;` with `  accounts: { id: number; name: string; currency?: string; is_backtest?: boolean;` (rest of that line unchanged).

Init effect — replace

```ts
    setAutoFallback(false);
    if (initialFile) {
      setFile(initialFile);
      if (initialCurrency) setImportCurrency(initialCurrency);
```

with

```ts
    setAutoFallback(false);
    setPickedCurrency(null);
    if (initialFile) {
      setFile(initialFile);
      if (initialCurrency) setPickedCurrency(initialCurrency);
```

State — replace `  const [importCurrency, setImportCurrency] = useState("USD");` with

```ts
  // null = follow the selected account's currency (the usual case: a CSV of a
  // CNY account is in CNY). A click on a currency button, or the currency the
  // accounts page hands over, pins an explicit choice.
  const [pickedCurrency, setPickedCurrency] = useState<string | null>(null);
```

Derived value — replace

```ts
  const selectedAccount = accounts.find((a) => String(a.id) === accountId);
  const isBinanceAccount = !!selectedAccount?.binance_api_key;
```

with

```ts
  const selectedAccount = accounts.find((a) => String(a.id) === accountId);
  const isBinanceAccount = !!selectedAccount?.binance_api_key;
  const importCurrency = pickedCurrency ?? selectedAccount?.currency ?? "USD";
```

Buttons — replace the whole row

```tsx
            <div className="flex gap-2">
              {[{ code: "USD", label: "USD ($)" }, { code: "EUR", label: "EUR (€)" }, { code: "GBP", label: "GBP (£)" }].map(({ code, label }) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setImportCurrency(code)}
                  className={`flex-1 px-3 py-1.5 rounded-lg text-sm border transition-colors ${importCurrency === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {label}
                </button>
              ))}
            </div>
```

with

```tsx
            <div className="flex flex-wrap gap-2">
              {CURRENCIES.map(({ code }) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setPickedCurrency(code)}
                  className={`flex-1 px-3 py-1.5 rounded-lg text-sm border transition-colors ${importCurrency === code ? "border-primary bg-primary/10 font-medium" : "border-border hover:bg-accent"}`}
                >
                  {currencyLabel(code)}
                </button>
              ))}
            </div>
```

- [ ] **Step 5: MT5 trading page balance** — in `frontend/app/dashboard/trading/page.tsx` add `import { currencySymbol } from "@/lib/currencies";` and replace `            {a.current_balance != null && <p className="text-xs opacity-70">${a.current_balance.toLocaleString()}</p>}` with

```tsx
            {a.current_balance != null && <p className="text-xs opacity-70">{currencySymbol(a.currency)}{a.current_balance.toLocaleString()}</p>}
```

- [ ] **Step 6: Backtest trades say they are USD** — in `frontend/app/dashboard/backtest/page.tsx`, in the `api.post<Trade>("/trades/", { ... })` payload, replace

```ts
        commission: 0,
        swap: 0,
        open_time: new Date(pos.entry_time * 1000).toISOString(),
```

with

```ts
        commission: 0,
        swap: 0,
        // computePnL returns USD whatever the backtest account's currency is.
        // Say so: a NULL trade currency now means "the account's currency".
        currency: "USD",
        open_time: new Date(pos.entry_time * 1000).toISOString(),
```

- [ ] **Step 7: Type-check, test, lint**

Run: `cd /f/app/frontend && npx tsc --noEmit` — Expected: no errors.
Run: `cd /f/app/frontend && npx jest` — Expected: all PASS.
Run: `cd /f/app/frontend && npm run lint` — Expected: no errors.
Run: `cd /f/app && grep -rn '"GBP"' frontend/app frontend/components --include=*.tsx`
Expected: no output — no hardcoded USD/EUR/GBP picker list is left (the backtest form's own `["USD", "EUR", "RUB"]` has no GBP and stays by design).

- [ ] **Checkpoint** — no commit.

---

### Task 12: Docs, full verification, local migration, browser check

**Files:**
- Modify: `CLAUDE.md` (lines 68, 174, 209, 268)

- [ ] **Step 1: Update CLAUDE.md**

After line 68 (`- \`db_utils.py\` — …`) insert:

```markdown
- `currencies.py` — The pickable currencies (`SUPPORTED` = USD/EUR/GBP/CNY) and their symbols, mirrored by `frontend/lib/currencies.ts` (keep identical). `effective_currency()`: a trade's P&L currency is `trade.currency` when set, else its account's (NULL means "same as the account")
- `fx_rates.py` — FX rates per 1 USD from open.er-api.com: 24h cache, one retry per 5 min, `FALLBACK_RATES` until the first fetch, warmed at startup. Serves `/api/exchange-rates` (every provider code) and the server-side conversion; `factor(src, dst, rates)` treats stablecoins/unknown codes as USD
```

Line 174: `base_currency (USD/EUR/GBP)` → `base_currency (USD/EUR/GBP/CNY — see currencies.py)`.

Replace line 209 (`- \`useCurrency.ts\` — …`) with:

```markdown
- `currencies.ts` — Currency registry (codes, symbols, `currencyLabel` → "CNY (¥)"), mirrors `backend/currencies.py`; every currency picker renders from it
- `useCurrency.ts` — `useCurrency()` hook: `format(amount, sourceCurrency)` → "+$123.45", `formatNoSign()`, `convert()`, `symbol`, `currency`. The source currency is REQUIRED (see Currency conversion below). Fetches exchange rates from `/exchange-rates` (cached 1h). Used across all dashboard pages
```

Replace line 268 (`**Currency conversion**: …`) with:

```markdown
**Currency conversion**: money is converted per trade into the display currency ON THE SERVER. `/trades/analytics` and the `/trades/` P&L filters/sort take `?currency=` (default: the requester's `base_currency`; 422 if unsupported) and use `analytics_helpers.build_fx_scope()` — a trade converts from `trade.currency`, else its account's currency (NULL = "same as the account"); stablecoins/unknown codes as USD; current rate, not trade-date. `AnalyticsSummary.currency` names the currency of every money field; `TradeOut.currency` is the trade's effective currency. AI stats convert the same way into the user's `base_currency`. Frontend: `useCurrency().convert/format/formatNoSign` and `<PnLBadge sourceCurrency>` take a REQUIRED source — `t.currency` for a trade, `analytics.currency` for an /analytics field, the hook's `currency` for a value already converted client-side, `"USD"` only for real dollars. `useAnalytics`/`useTrades` send the display currency and key their cache on it.
```

- [ ] **Step 2: Backend — every new and touched suite (one pytest process)**

Run: `cd /f/app/backend && "$PY" -m pytest tests/test_fx_rates.py tests/test_currency_registry.py tests/test_trade_currency.py tests/test_fx_scope.py tests/test_analytics_currency.py tests/test_trades_list_currency.py tests/test_accounts_currency.py tests/test_ai_currency.py tests/test_trade_currency_stamping.py tests/test_analytics_characterization.py tests/test_analytics_deep.py tests/test_analytics_drawdown_base.py tests/test_trade_grades.py tests/test_account_timezone.py tests/test_trades.py tests/test_accounts.py tests/test_ai_mentor.py tests/test_ai_account_filter.py tests/test_ai_haiku_sdk_kwargs.py tests/test_sync_sl_tp_preservation.py tests/test_binance_sync.py tests/test_migrations.py tests/test_security_hardening.py tests/test_privilege_escalation_audit.py tests/test_admin_mentor_access.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 3: Frontend**

Run: `cd /f/app/frontend && npx jest && npx tsc --noEmit && npm run lint`
Expected: all PASS, no type or lint errors.

- [ ] **Step 4: Apply the migration to the local dev DB**

Run: `cd /f/app && "$PY" -m alembic -c backend/alembic.ini upgrade head && "$PY" -m alembic -c backend/alembic.ini current && "$PY" -m alembic -c backend/alembic.ini check`
Expected: `current` prints `9c1e5a7d2f40 (head)`; `check` prints `No new upgrade operations detected.`

- [ ] **Step 5: Browser check (preview)**

1. `preview_start {name: "backend"}` and `preview_start {name: "frontend"}`.
2. Register a local test user through the local API — username `cny_check`, email `cny_check@example.test`, a freshly generated test password kept only in this session's scratchpad (never echoed in chat):
   `curl -s -X POST http://localhost:8000/api/auth/register -H "Content-Type: application/json" -d @<scratchpad>/cny_check.json`
   Email verification is on by default (`REQUIRE_EMAIL_VERIFICATION` is unset in `backend/.env`), so mark the user verified in the LOCAL dev DB:

   ```bash
   cd /f/app && "$PY" - <<'EOF'
   from sqlalchemy import text
   from backend.database import engine
   with engine.begin() as c:
       c.execute(text("UPDATE users SET is_verified = true WHERE username = 'cny_check'"))
   EOF
   ```
3. In the preview browser log in as `cny_check`; create a manual account "Yuan" (currency CNY, deposit 7000) and "Dollars" (USD, deposit 1000); add one closed trade on each: +700 on Yuan, +100 on Dollars.
4. Settings → currency CNY: overview total P&L ≈ ¥700 + 100×(live USD→CNY) ; the account cards read `¥7,700 CNY` and `$1,100 USD`. Switch to USD: total ≈ $100 + 700/(live rate). Switch to EUR: consistent with the USD value × EUR rate. Check the same totals on the analytics page, the calendar day badge and the trades table.
5. `read_console_messages` — no errors. Take screenshots of the overview in CNY and USD as proof.
6. Clean up: delete the `cny_check` user from Settings → Delete account.

- [ ] **Step 6: Hand the owner the pre-deploy check** — from the spec, section F (read-only SQL: accounts not in USD and their inheriting trades, users by base_currency). Do NOT run it against prod without the owner's go-ahead.

- [ ] **Step 7: Commit — only when the owner explicitly asks**

One commit with everything (spec, plan, code, tests, migration, CLAUDE.md), e.g. `feat(currency): CNY accounts and display currency with server-side per-trade conversion`, ending with the attribution line required in this session.
