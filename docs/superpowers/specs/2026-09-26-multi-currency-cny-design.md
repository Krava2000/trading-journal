# Multi-currency: CNY accounts, CNY display, server-side conversion

Date: 2026-09-26
Status: approved in-session (owner confirmed each of the four design sections)

## Problem

Owner request: let a user add an account denominated in Chinese yuan (CNY)
and pick CNY as the display currency in Settings. A real user already trades
a CNY account; once it is added, every amount must convert correctly into USD
or whatever display currency the user picks.

Adding "CNY" to the pickers is not enough. Today:

1. **Supported currencies are hardcoded in ~9 places**, inconsistently:
   Settings, account creation, the trade modal and the import dialog
   (USD/EUR/GBP); the backtest account form (USD/EUR/RUB); the
   `PATCH /auth/me` whitelist; the AI prompt symbol maps (`ai_analysis.py`,
   `ai_mentor.py`); `useCurrency.SYMBOLS`; the `/api/exchange-rates` payload
   (USD/EUR/GBP only).
2. **Conversion silently assumes USD as the source** in several places:
   - `/trades/analytics` sums native amounts across all trades in scope with
     no conversion; the frontend then converts those sums *from USD*
     (`fmt(n)` / `convert(v)` with no source). Only the overview daily-P&L /
     equity charts and the calendar equity use an `acctCurrency` workaround,
     and only when all of the user's accounts share one currency.
   - Trades stored with `currency = NULL` — MT5 sync, Binance/Bybit sync,
     backtest, manual trades without an explicit currency — are converted
     from USD on the frontend regardless of the account's currency.
   - The account card hardcodes `$` in front of every balance
     (`accounts/page.tsx`; also the MT5 trading page's account picker).
   - `/api/exchange-rates` returns only USD/EUR/GBP, so any other code
     (cTrader deposit currencies, backtest RUB) converts at 1:1.

For EUR/GBP accounts this is a ~8% / ~22% error that went unnoticed. For CNY
(~7.2 per USD) it is ~7×: a ¥1,000 profit would show as ¥7,200 (or $1,000)
in analytics.

## Owner decisions

1. **Both features**: CNY as an account currency and as a display currency.
2. **Server-side conversion**: `/analytics` (plus the list endpoint's P&L
   filters/sort and the AI stats) converts every trade into the display
   currency *before* aggregating. Mixed-currency scopes ("All accounts" with
   a USD and a CNY account) must be exact.
   Rejected: frontend-only conversion with a "totals are approximate" banner
   for mixed scopes — the default dashboard view is "All accounts", exactly
   where the CNY user would see wrong numbers; storing amounts in USD at write
   time with trade-date rates — needs a historical FX source, a backfill of
   every trade and changes to every sync/import path.
3. **Current rate, not trade-date rate** — the same semantics as today's
   frontend and the Settings hint "All amounts will be converted at the
   current exchange rate".
4. **Backtest keeps its own currency list and P&L model**; only its trades
   get an explicit `USD` (see A). The backtest page's labeling bug (USD P&L
   shown with the account's currency) is a separate task.
5. **No compatibility mode** for tabs left open across the deploy (see F).

## Design

### A. The currency of a trade

**Rule:** a trade's effective currency is `trade.currency` when set (non-empty),
else its account's `currency`, else `USD`. This is the column's documented
intent (`models.py`: "Валюта P&L (если отличается от счёта)"); the frontend
never implemented it. An empty string is treated like NULL everywhere (SQL and
Python) so the two implementations of the rule cannot disagree.

Two write paths store a NULL currency whose true currency is *not* the
account's. They now stamp it explicitly, so the rule does not change numbers
that are correct today:

- **Backtest** computes P&L in USD (`computePnL` in `lib/backtest.ts`) even
  when the backtest account is EUR/RUB. The trade save in
  `app/dashboard/backtest/page.tsx` sends `currency: "USD"`.
- **Binance/Bybit sync** P&L is USDT, while the account's currency is
  whatever the user picked at creation. `bybit_sync.py` / `binance_sync.py`
  add `currency: "USDT"` to inserted rows. `currency` stays OUT of the upsert
  `update_fields`, so a re-sync never overwrites a manual edit.

Existing rows are fixed by the data migration (F).

Stablecoins (`USDT`, `USDC`, `BUSD`, `FDUSD`) convert as USD. An unknown or
rate-less code also converts as USD (today's frontend behavior), logged at
debug level.

**API:** a `Trade.account_currency` property (mirrors `Trade.account_timezone`),
a `TradeOut.account_currency` field (not added to the frontend types — nothing
there needs it), and `TradeOut.currency` filled with the effective currency in
an after-validator (mirrors `_fill_net_pnl`). Every
existing frontend `format(t.net_pnl, t.currency)` becomes correct unchanged.
The trade modal now shows the effective currency highlighted on existing
trades and persists it on save — harmless, it is the same currency.

### B. Currency registry

- `backend/currencies.py`: `SUPPORTED = ("USD", "EUR", "GBP", "CNY")`,
  `SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "CNY": "¥"}`,
  `STABLECOINS`, and `effective_currency(trade_cur, account_cur)` — the
  single Python implementation of rule A.
- `frontend/lib/currencies.ts`: `CURRENCIES` (code + symbol),
  `currencySymbol(code)` (an unknown code renders as the code itself, e.g.
  `CHF 1,234`, instead of today's `$`), `currencyLabel(code)` → `"CNY (¥)"`.
- Consumers: `PATCH /auth/me` validation, the AI prompt symbols, Settings,
  the account-creation select, the trade-modal buttons, the import buttons,
  `useCurrency`. Adding RUB/JPY later is one line in each registry.
- The backtest form keeps its own USD/EUR/RUB list (decision 4).

### C. Exchange rates: `backend/fx_rates.py`

The cache moves out of `main.py` into a module shared by the endpoint,
analytics and AI:

- `get_rates() -> dict[str, float]` — rates per 1 USD (same shape as today).
  Refreshes from `open.er-api.com` when older than 24h, at most one attempt
  per 5 min (unchanged rules). The refresh runs under a non-blocking lock:
  one thread fetches, concurrent callers get the current cache instead of
  waiting on the provider.
- Returns **all** provider rates (today it trims to three), merged over
  `FALLBACK_RATES = {USD: 1, EUR: 0.92, GBP: 0.78, CNY: 7.2}`; the fallback
  is used only until the provider has answered once since start.
- Warm-up: one background fetch at startup (lifespan), so the first requests
  after a restart don't run on fallback rates.
- `factor(src, dst, rates) -> float` = `rates[dst] / rates[src]`, with a
  stablecoin/unknown `src` treated as USD.
- `/api/exchange-rates` keeps its path and shape; it now calls
  `run_in_threadpool(get_rates)`.

Side effects (both improvements): the backtest's `computePnL` starts using
live JPY/CHF/AUD/CAD rates (it already reads them from this payload and falls
back to a static table when absent); cTrader accounts in other deposit
currencies (CHF, PLN, …) convert correctly on the frontend.

### D. Server-side conversion

**Parameter.** `GET /trades/analytics` and `GET /trades/` accept an optional
`currency` (the display currency). It must be in `currencies.SUPPORTED`,
else 422. Default: the *requester's* `base_currency` — a mentor sees a
student's analytics in the mentor's own currency.

**Converted P&L expression.** New in `analytics_helpers.py`, next to
`NET_PNL`:

```python
def converted_net_pnl(db, account_ids, to_currency) -> ColumnElement:
    """NET_PNL multiplied by the per-row FX factor into to_currency."""
```

- One cheap query for the distinct explicit `Trade.currency` values in scope,
  plus the in-scope accounts' currencies.
- Builds `NET_PNL * CASE WHEN trades.currency IS NULL THEN (CASE account_id …)
  ELSE (CASE trades.currency …) END`, factors as bound floats — no join to
  `accounts` in the aggregate queries.
- **Fast path:** when every factor is 1.0 (the common all-USD case) it
  returns plain `NET_PNL`, so the SQL is identical to today.

**Aggregates.** Every money helper takes the expression as a `pnl` parameter
instead of the module-level `NET_PNL`: `_core_stats`, `_long_short_stats`,
`_by_symbol_pnl`, `_confluence_stats`, `_trade_grades`, `_discipline_stats`,
plus the PnL-filter clauses and `pnl_filter_excluded_count` in
`get_analytics`. `_time_series_aggregates` already joins `Account` for its
timezone; it also selects `Trade.currency` and `Account.currency` and
multiplies every money value it computes per row by that row's factor
(equity curve, daily P&L, today/week, time/duration scatter, heatmap,
by_hour/by_day, Monte-Carlo P&Ls). Deposits (`initial_balance` and the
time-varying drawdown base) are converted per account.

Unchanged: counts, win rate, R-multiples, streak lengths (a positive factor
keeps sign and ratios). Drawdown % is unchanged for a single-currency scope
and becomes correct for a mixed one.

**P&L filters and sort.** `breakeven_threshold` / `min_pnl` / `max_pnl`
(analytics and the list) and the list's `profit_loss` sort
(`_SORT_COLUMNS`) use the converted expression — they work in the display
currency, which is what the user types into the filter (its input already
shows the display symbol). The list builds the expression only when a P&L
filter or the P&L sort is active.

**Response.** `AnalyticsSummary.currency: str` — the currency every money
field is in (also set by `_empty_analytics`).

**Manual-account balance** (`routers/accounts.py`: `_recompute_manual_balance`
and the batched sum in `get_accounts`; `current_balance` = deposit + the
trades' P&L): the sum groups by `(account_id, trade currency)` and converts
each group into the account's own currency in Python, so a trade with an
explicit foreign currency no longer adds raw.

**AI.** `_collect_stats` uses `converted_net_pnl(...)` into the user's
`base_currency`; `_collect_diary_data` multiplies each trade's P&L by its
factor. The prompts already tell the model the amounts are in `{currency}` —
now true. Prompt symbols come from the registry.

### E. Frontend

- **Hooks.** `useAnalytics` and `useTrades` read the display currency from
  `useAuthStore` and send it as `currency`; it is part of the query key
  (appended last, so `isTradesQueryForAccount`'s index stays valid), so
  switching currency refetches. Call sites are unchanged. (`useMissedTrades`
  is left alone: it has no P&L filter or P&L sort, so the parameter would
  change nothing.)
- **The source currency becomes a required argument** of
  `useCurrency().convert/format/formatNoSign` and a required prop of
  `<PnLBadge sourceCurrency>` (`null`/`undefined` still mean USD, but must be
  written out). `tsc` then lists every call site that silently assumed USD.
  The rule for choosing it: a trade's value → `t.currency`; an `/analytics`
  field → `a.currency`; a value already converted on the client → the hook's
  `currency` (identity); a real dollar amount → `"USD"`. Found while planning
  and fixed by this rule — each was wrong for EUR/GBP too and ~7× off for CNY:
  - journal day/week totals and the calendar day/week dialogs pass an
    already-converted sum to `<PnLBadge>`, which converted it a second time;
  - the analytics drill-down totals (`computeStats`, the inline trade list,
    the combo tab) summed raw native amounts across currencies;
  - the analytics trade-list modal formatted a trade's P&L without its
    currency;
  - the MT5 trading page's risk/reward preview is in the account's deposit
    currency (MT5 `tick_value`), not USD — its source is the account's
    currency.
- **Aggregates.** Every display of an `/analytics` money field passes
  `a.currency` as the source (`format(v, a.currency)`,
  `convert(v, a.currency)`) — overview cards and charts, the analytics page,
  the calendar. Normally an identity; it keeps the `keepPreviousData`
  placeholder correct right after a currency switch. The `acctCurrency`
  workarounds on the overview and the calendar are removed.
- **Per-trade values**: call sites unchanged (A makes `t.currency` the
  effective currency).
- **Balances** show in the account's own currency and symbol, not converted:
  `¥100,000 CNY` instead of `$100,000 CNY` — the account card (balance and
  "Initial") and the MT5 trading page's account picker.
- **Import.** The import currency defaults to the selected account's currency
  and follows the account selection until the user explicitly picks another.
  Today it is always USD, so a CSV imported into a CNY account would be
  stamped USD.
- **Pickers** (Settings, account creation, trade modal, import) render from
  `lib/currencies.ts`; rows get `flex-wrap` where four buttons could overflow
  on mobile.
- **`useCurrency`**: symbols from the registry.
- **Backtest**: only `currency: "USD"` on save (A).

### F. Migration and rollout

**Data-only Alembic revision** (no schema change), following the precedent
`507c92def905_flip_positive_import_commissions`:

```sql
UPDATE trades SET currency = 'USD'
 WHERE currency IS NULL
   AND account_id IN (SELECT id FROM accounts WHERE is_backtest = true);
UPDATE trades SET currency = 'USDT'
 WHERE currency IS NULL
   AND (binance_trade_id IS NOT NULL OR bybit_order_id IS NOT NULL);
```

Idempotent (`WHERE currency IS NULL`). Downgrade is a no-op: stamped rows are
indistinguishable from explicit ones, and the stamped values are correct.

**Pre-deploy check on prod** (read-only) — who will see different numbers.
Those changes are the fix (e.g. an MT5 EUR account stops being shown as USD),
but it is worth knowing how many users are affected and eyeballing one of
them after the deploy:

```sql
SELECT a.currency,
       CASE WHEN a.is_backtest THEN 'backtest'
            WHEN a.binance_api_key IS NOT NULL THEN 'binance'
            WHEN a.bybit_api_key IS NOT NULL THEN 'bybit'
            WHEN a.ctrader_account_id IS NOT NULL THEN 'ctrader'
            WHEN a.mt5_login IS NOT NULL THEN 'mt5' ELSE 'manual' END AS platform,
       count(DISTINCT a.id) AS accounts,
       count(DISTINCT a.user_id) AS users,
       count(t.id) FILTER (WHERE t.currency IS NULL) AS inheriting_trades
  FROM accounts a LEFT JOIN trades t ON t.account_id = a.id
 WHERE a.currency IS DISTINCT FROM 'USD'
 GROUP BY 1, 2 ORDER BY 1, 2;

SELECT base_currency, count(*) FROM users GROUP BY 1;
```

**Rollout.** Backend and frontend ship in one deploy. A tab left open on the
old frontend by a non-USD display user converts the (now server-converted)
aggregates a second time until it is reloaded — accepted, no compatibility
mode.

### G. Error handling

- Rates provider down → the last cached rates; before the first successful
  fetch → the fallback rates. Analytics never fails because of rates.
- `currency` query param not in the registry → 422.
- Unknown trade currency code (junk, `BNFCR`) → converts as USD, debug log.

## Testing

Focused runs on the touched areas; the full suite runs in CI.

**Backend (pytest)**
- `conftest.py`: an autouse fixture pins `fx_rates` to fixed test rates
  (e.g. EUR 0.9, GBP 0.8, CNY 7.0) and stubs the provider fetch, so neither
  a request nor the lifespan warm-up (a `TestClient` runs the lifespan) ever
  reaches the network.
- `fx_rates`: factor math; stablecoins and unknown codes as USD; the fallback
  when the provider fails; the 5-min cooldown; all provider rates returned.
- `/trades/analytics`: a single CNY account shown in CNY and in USD; **mixed
  USD + CNY** shown in both; an explicit trade currency beats the account's;
  backtest-USD and USDT-stamped trades convert as USD; PnL filters in the
  display currency; `initial_balance` converted; `currency` in the response;
  422 on junk; a mentor gets the mentor's currency; the fast path returns
  identical numbers for all-USD data.
- `/trades/`: P&L sort and min/max on mixed currencies.
- `TradeOut.currency` is the effective currency (NULL → the account's;
  explicit kept); `TradeOut.account_currency` present.
- `PATCH /auth/me`: CNY accepted, junk rejected, demo still 403.
- Binance/Bybit sync: `currency="USDT"` on insert; a re-sync upsert does not
  overwrite it.
- Manual-account balance with a foreign-currency trade.
- AI `_collect_stats` on mixed accounts.
- The data migration through a real `alembic upgrade` on SQLite (pattern:
  `test_copier_migrate_upgrade.py`).

**Frontend (jest)**: `lib/currencies.ts` (symbols, labels, unknown code);
`useCurrency` with CNY (symbol, USD↔CNY, CNY→EUR). Plus `tsc` and `eslint`.

**Manual (browser preview)**: create a manual CNY account, add a trade,
switch the display currency between USD/EUR/CNY and check the overview,
analytics, calendar, trades table and account card; repeat for "All
accounts" with a USD and a CNY account.

## Out of scope

- Trade-date (historical) FX rates.
- Backtest: computing P&L in the account's currency / fixing its currency
  labels (separate task).
- Auto-detecting an MT5 account's currency from the terminal.
- More currencies (RUB, JPY, …) — one line per registry when needed.
- Validating `AccountCreate.currency` / the import `currency` against the
  registry (they stay free-form, as today).
- Hiding the currency picker for Binance/Bybit accounts.
