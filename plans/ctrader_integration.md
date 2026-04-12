# cTrader integration plan

Implementation plan for auto-syncing trades from cTrader brokers via the official
Spotware Open API (OAuth 2.0 + protobuf over TLS TCP). No terminal needed —
server-to-server, unlike MT4/MT5.

## 1. Goal & non-goals

**Goal.** A user connects their cTrader account once (OAuth), we pull trade
history on a 5-minute background cycle — same UX as the existing Binance /
Bybit API integrations.

**Non-goals (v1).**
- Live order placement (we already have it for MT5; cTrader can come later).
- Real-time protobuf event subscription. First version polls on the sync loop
  like the others. Streaming is a nice-to-have v2.
- Per-deal granularity on the UI. We aggregate cTrader deals into our `Trade`
  (one row per closed position).

## 2. Prerequisites

1. Register a Spotware application at https://openapi.ctrader.com/apps
   - Redirect URI: `https://dnevnik.trade/api/accounts/ctrader/callback`
     (and `http://localhost:8000/api/accounts/ctrader/callback` for dev)
   - Scope: `accounts` (read-only access to trading data; no trading scope for v1)
   - Store `CTRADER_CLIENT_ID` and `CTRADER_CLIENT_SECRET` in `backend/.env`
2. pip dependency: `ctrader-open-api` (the official Spotware Python wrapper —
   Twisted-based). Keep usage walled behind a thin adapter so a custom
   asyncio/protobuf client can replace it later without touching sync code.
3. Demo account on a Spotware-provided broker for smoke tests
   (IC Markets cTrader demo is free).

## 3. Config additions

`backend/config.py`:
```python
CTRADER_CLIENT_ID: str = ""
CTRADER_CLIENT_SECRET: str = ""
CTRADER_REDIRECT_URI: str = "https://dnevnik.trade/api/accounts/ctrader/callback"
CTRADER_HOST_TYPE: str = "live"   # "live" | "demo" — picks API endpoint
CTRADER_SYNC_INTERVAL_MINUTES: int = 5
```

`CLAUDE.md` — add section describing cTrader, same style as Binance / Bybit.

## 4. Data model

### 4.1 `Account` — new encrypted columns (all nullable)

| Column | Type | Notes |
|---|---|---|
| `ctrader_account_id` | BIGINT | Spotware's `ctidTraderAccountId`; numeric. NOT encrypted (not sensitive). |
| `ctrader_access_token` | VARCHAR | Fernet-encrypted via `encryption.py` |
| `ctrader_refresh_token` | VARCHAR | Fernet-encrypted |
| `ctrader_token_expires_at` | TIMESTAMPTZ | For proactive refresh |
| `ctrader_broker_name` | VARCHAR | Reported by Spotware, e.g. "IC Markets (EU)" |

One cTrader "trading account" = one of our `Account` rows. A single OAuth session
can grant access to several trading accounts under the same trader profile;
we create one DB row per chosen account. Refresh tokens are shared across them
at the protocol level, but we duplicate into each row for simplicity of the
sync module (one `Account` → one token triplet).

### 4.2 `Trade` — new unique ID column

| Column | Type | Notes |
|---|---|---|
| `ctrader_deal_id` | VARCHAR | Spotware deal id. Unique per `(user_id, ctrader_deal_id)` — follows the per-user dedup scope we rolled out. |

`models.py` — append to `__table_args__`:
```python
UniqueConstraint("user_id", "ctrader_deal_id", name="uq_trades_user_ctrader_deal_id"),
```

`main.py` migration — add to `_trade_cols`:
```python
("ctrader_deal_id", "VARCHAR"),
```
And a composite unique index in the existing per-user dedup migration loop.

### 4.3 Pydantic

`schemas.py`:
- `TradeOut` — add `ctrader_deal_id: Optional[str]`
- `AccountOut` — expose `ctrader_broker_name`, `ctrader_account_id` (NOT the tokens)

## 5. OAuth flow

```
Frontend                         Backend                         Spotware
──────                           ───────                         ────────
/dashboard/accounts
  click "Connect cTrader"
    │
    ▼
POST /api/accounts/ctrader/authorize
                                 │
                                 ├── generate random state, save
                                 │   {user_id, created_at} keyed
                                 │   by state (TTL 10 min)
                                 ▼
                           { authorize_url }
    │
    ▼
window.open(authorize_url)
                                                                  │
                                                       user signs in,
                                                       grants scope
                                                                  │
                                                                  ▼
                                     GET /api/accounts/ctrader/callback
                                         ?code=...&state=...
                                 │
                                 ├── validate state → user_id
                                 ├── POST /apps/token  (auth code → tokens)
                                 ├── GET /connect/tradingaccounts (list)
                                 ▼
                           HTML page that postMessages
                           the result to opener and closes
    │
    ▼
frontend receives message,
shows picker if >1 account,
POST /api/accounts/ctrader/link
                                 │
                                 ├── create Account row(s),
                                 │   encrypt & store tokens
                                 ▼
                           { account_id }
```

### 5.1 OAuth state storage

- In-memory dict `{state: (user_id, created_at)}` with 10-min TTL.
- Guarded by a single `threading.Lock` (we only have one uvicorn worker).
- **Not** a DB table — state is ephemeral and a restart-after-10-min
  invalidation is acceptable UX.
- If we ever go multi-worker, swap for Redis. Tracked in *Open questions*.

### 5.2 Endpoints (new file: `backend/routers/ctrader_oauth.py`)

```python
POST /api/accounts/ctrader/authorize
    returns { authorize_url: str, state: str }

GET  /api/accounts/ctrader/callback?code=...&state=...
    returns small HTML page that postMessages to window.opener and closes.
    Internally:
        - validates state → user_id
        - exchanges code for tokens
        - fetches list of trading accounts via REST /connect/tradingaccounts
        - returns the list to the frontend for picker (via postMessage payload)

POST /api/accounts/ctrader/link
    body: { state: str, ctrader_account_ids: [int], name_overrides: {id: str} }
    creates Account row(s), encrypts tokens, consumes state.
    Triggers an initial sync in the background (fire-and-forget).

POST /api/accounts/ctrader/refresh-token/{account_id}
    (internal / admin only) manual refresh if needed.

DELETE /api/accounts/{id}  — no change; same disconnect flow; revoke OAuth
    token via POST /apps/token/revoke as a cleanup step.
```

### 5.3 Token lifecycle

- `access_token` — short-lived (Spotware docs: ~30 days but treat as 1h for
  safety; refresh whenever `ctrader_token_expires_at` is within 5 min).
- `refresh_token` — rotated on each refresh; always save the new one.
- On 401/OAuth errors during sync: trigger a refresh once, retry. If refresh
  fails, mark account as `needs_reauth = True` and surface via the accounts
  UI; skip the sync until user reconnects.

Helper: `ctrader_oauth.refresh_if_needed(db, account) -> str` → returns a
valid access token or raises `NeedsReauthError`.

## 6. API client adapter

New file: `backend/ctrader_client.py`.

Wraps `ctrader-open-api` (Twisted) inside a sync-style facade so callers can
use blocking semantics inside our sync thread:

```python
class CTraderClient:
    def __init__(self, access_token: str, account_id: int, host: str):
        """Opens a protobuf TCP connection to the right host (live vs demo)."""

    def __enter__(self): ...
    def __exit__(self, *exc): ...

    def list_symbols(self) -> dict[int, str]:
        """symbolId -> symbol name. Cached per connection."""

    def list_deals(self, from_ts: datetime, to_ts: datetime) -> list[Deal]:
        """Returns Spotware Deal records with closePositionDetail included."""

    def account_info(self) -> AccountInfo:
        """balance, equity, currency, leverage, broker"""
```

Implementation details:
- Twisted reactor runs in a dedicated thread started lazily on first use.
- Each `CTraderClient` manages its own deferreds via `threads.blockingCallFromThread`
  to wait for protobuf responses synchronously.
- Timeouts: 30 s per request; connection idle-kick after 5 min (matches our
  5-min sync cycle — one fresh connect per sync is fine for v1).

If the Twisted integration proves painful, **fallback plan**: generate Python
stubs from Spotware's `.proto` files (they publish them on GitHub:
`spotware/OpenApiPy/messages/*.proto`) and write a ~300-line asyncio client
using `asyncio.open_connection` + length-prefixed protobuf frames. Budget
half a day if we go this route.

## 7. Sync engine

New file: `backend/ctrader_sync.py`. Mirrors structure of `bybit_sync.py`.

```python
# Module-level
_LAST_SYNC: dict[int, datetime] = {}  # account_id -> last deal filledTimestamp

def start_sync_loop(loop): ...         # called from main.lifespan

def _sync_one(db: Session, account: Account) -> int:
    """Returns number of new trades inserted."""
    token = ctrader_oauth.refresh_if_needed(db, account)

    from_ts = _LAST_SYNC.get(account.id, datetime.now(tz=UTC) - timedelta(days=365))
    to_ts = datetime.now(tz=UTC)

    with CTraderClient(token, account.ctrader_account_id, _host_type(account)) as c:
        symbols = c.list_symbols()
        deals = c.list_deals(from_ts, to_ts)

    trades = _group_deals_into_trades(deals, symbols, account)
    # Upsert by (user_id, ctrader_deal_id) via db_utils.upsert([...])
    new_count = _upload_trades(db, account.id, account.user_id, trades)

    _LAST_SYNC[account.id] = max((d.filledTimestamp for d in deals), default=to_ts)
    return new_count

def _group_deals_into_trades(deals, symbols, account) -> list[dict]:
    """Reconstruct our Trade (= closed position) from cTrader deals.

    Strategy: iterate deals where closePositionDetail != None — those are
    the *closing* deals of fully-closed positions. closePositionDetail carries
    entryPrice, filledVolume, commission, swap, grossProfit, balance. That's
    sufficient; we don't have to group the opening deals ourselves.

    ctrader_deal_id = the closing deal's dealId (so re-opening a same-symbol
    position after a partial close produces two distinct trades).
    """

def _upload_trades(db, account_id, user_id, trades) -> int:
    """upsert via db_utils.upsert(..., ["user_id", "ctrader_deal_id"], ...)
    Returns # of genuinely-new rows (len(rows) - count_existing_composite).
    """
```

Notify clients via `ws_manager` after inserts, same pattern as other syncs.

### 7.1 Partial-close handling

cTrader supports partial closes (e.g. open 1 lot, close 0.3, close 0.7 later).
Each partial close is its own Deal with its own `closePositionDetail` and
unique dealId. Under "one close = one Trade" we'd produce two trades for one
position — which is actually the right model for a *trade journal* (each close
is a separate P&L event). Keep it this way and document in CLAUDE.md.

### 7.2 First-sync volume

Default `from_ts` = 1 year back. That's ~thousands of deals for an active
account. cTrader Open API returns deals in pages of ~1000 per request
(DealList caps around that) — implement pagination in `list_deals` using
`fromTimestamp`/`toTimestamp` window splitting rather than offset.

### 7.3 Rate limits

Spotware publishes per-app rate limits (50 req/s typical for a single app).
Our one-sync-per-account-every-5-minutes is nowhere near that ceiling even
at 1000 users.

## 8. Frontend

### 8.1 `/dashboard/accounts`

- Platform picker adds `cTrader` option.
- Selecting it replaces the manual fields with a single big
  **"Connect cTrader"** button.
- Click opens `window.open(authorize_url, 'ctrader', 'width=600,height=700')`.
- The OAuth callback HTML posts `{ kind: 'ctrader:linked', accounts: [...] }`
  to `window.opener` and closes itself.
- Parent page catches the message, shows a small modal with the list of
  trading accounts (broker name + login + balance), user picks one or more,
  clicks **Add** → POSTs to `/api/accounts/ctrader/link`.
- New account card appears with a little cTrader logo + broker name.

### 8.2 Reconnect UX

- When an account has `needs_reauth`, the card shows a yellow badge
  «Переподключите cTrader». Click re-runs the OAuth flow for that specific
  account (same linking endpoint updates the existing row instead of
  creating a new one — match by `ctrader_account_id`).

### 8.3 i18n keys

`trades.platformCtrader`, `accounts.connectCtrader`,
`accounts.ctraderReconnect`, `accounts.ctraderPicker*` — RU + EN.

## 9. Testing strategy

### Unit tests (`backend/tests/test_ctrader_sync.py`)

- `test_group_deals_into_trades_simple_closed_position` — one open deal,
  one close deal, produces one Trade with correct entry/exit/P&L.
- `test_group_deals_into_trades_partial_close` — one open, two partial closes
  → two Trade rows sharing the same positionId.
- `test_symbol_resolution` — symbolId mapped correctly from the cache.
- `test_dedup_by_ctrader_deal_id` — re-running sync with identical deals
  produces zero new rows (composite upsert).
- `test_different_users_same_deal_id` — per-user scope lets two users have
  deals with the same dealId (matches scenario-2 test from the main dedup
  rollout).

### OAuth tests (`backend/tests/test_ctrader_oauth.py`)

- `test_state_consumed_only_once` — replay attack protection.
- `test_state_ttl_expiry` — expired state is rejected.
- `test_authorize_url_contains_required_params` — client_id, redirect_uri,
  scope, state.
- `test_callback_exchanges_code_for_tokens` — mock Spotware `/apps/token`.
- `test_link_persists_encrypted_tokens` — the stored values are not plaintext.
- `test_refresh_if_needed_when_expired` — token refresh path.
- `test_refresh_if_needed_flags_needs_reauth_on_refresh_failure`.

### Client adapter (`backend/tests/test_ctrader_client.py`)

- Mock the underlying Twisted client. We don't hit the real API in CI.
- Verify: timeout raises, connection cleanup on context exit, symbol cache.

### Manual smoke test

- Demo cTrader account (IC Markets cTrader demo).
- Connect flow end-to-end. Execute a demo trade. Wait for sync.
  Verify row in UI. Close position. Wait for next sync. Verify.

## 10. Security

- `ctrader_access_token` and `ctrader_refresh_token` are Fernet-encrypted
  using the existing `encryption.py` (same as `bybit_api_key` etc.).
- Never log tokens; include a redaction filter in the sync logger.
- OAuth state must be a cryptographically random 32-byte URL-safe string
  (not a timestamp+UUID — avoid guessability).
- Redirect URI strictly validated by Spotware; ours is set only to
  `https://dnevnik.trade/...` in prod and `http://localhost:8000/...` in dev.

## 11. Monitoring / observability

- Log on every sync: `[ctrader] acc=<id> from=<ts> to=<ts> deals=<n> new=<n> dt=<ms>`.
- Counter of `needs_reauth` accounts — surface in `/admin/` dashboard.
- If a sync fails > 3 times in a row for an account, auto-pause sync for
  that account and log at ERROR. Resume when user clicks "Sync now".

## 12. Rollout

1. Ship behind feature flag `CTRADER_ENABLED=false` default.
2. Enable for my own demo account, drive a real trade through.
3. Enable for a small group of pro-plan users (announce in support
   channel). Watch logs for a week.
4. Make GA: flag default `true`, announce in landing page/FAQ.

## 13. Risks / open questions

- **Twisted + FastAPI mix**. The `ctrader-open-api` pip package uses Twisted
  which doesn't love asyncio. Mitigation: dedicated Twisted thread with
  `blockingCallFromThread`. If it's still flaky: write custom asyncio +
  protobuf client (half-day budget).
- **Token TTLs**. Spotware docs aren't 100% clear on exact lifetimes. Plan
  assumes we get `expires_in` in the token response and honor it. If we
  don't, refresh on every sync (cheap, a few KB of traffic).
- **Multiple trading accounts per OAuth**. Current design: one `Account`
  per cTrader account. If user disconnects one, the shared refresh token
  still works for the others — we just don't revoke. Verify this won't
  accidentally unlink others.
- **Regulatory**: storing OAuth refresh tokens that grant read access to
  an external financial account. Our privacy policy already covers
  encrypted-credential storage; add a line specifically mentioning
  Spotware OAuth.
- **Backfill scope**. Default 1 year back on first connect. Some users
  may want more. Add a "Sync full history" button that walks further
  back in 90-day chunks. Future enhancement.

## 14. Estimated effort

| Phase | Days |
|---|---|
| Spotware app registration + config + encrypted columns + migration | 0.5 |
| Client adapter (incl. Twisted wrapping) | 1.0 |
| OAuth endpoints + state + frontend connect UX | 1.5 |
| Sync engine + deal grouping + dedup | 1.0 |
| Tests (unit + integration) | 1.0 |
| Manual smoke + polish + docs | 1.0 |
| **Total** | **~6 days** |

## 15. Deliverables (file-by-file)

- `backend/config.py` — new settings block.
- `backend/models.py` — new `Account` columns + new `Trade.ctrader_deal_id`
  + `UniqueConstraint("user_id", "ctrader_deal_id", ...)`.
- `backend/main.py` — migration additions + `ctrader_sync.start_sync_loop`
  call in `lifespan`.
- `backend/schemas.py` — new fields on `TradeOut` and `AccountOut`.
- `backend/encryption.py` — no change; reuse.
- `backend/ctrader_client.py` — new.
- `backend/ctrader_oauth.py` — new (helpers, state store, token refresh).
- `backend/ctrader_sync.py` — new (loop, `_sync_one`, deal grouping, upload).
- `backend/routers/ctrader_oauth.py` — new (authorize / callback / link / reauth endpoints).
- `backend/routers/accounts.py` — add cTrader-specific sync trigger,
  disconnect cleanup.
- `backend/tests/test_ctrader_{oauth,sync,client}.py` — new.
- `frontend/app/dashboard/accounts/page.tsx` — platform picker, connect
  button, OAuth popup handler, picker modal.
- `frontend/lib/types.ts` — `ctrader_broker_name` etc. on Account type.
- `frontend/lib/i18n.ts` — RU + EN strings.
- `backend/requirements.txt` — add `ctrader-open-api`.
- `CLAUDE.md` — documentation update (Stack, Models, Key patterns).
- `backend/.env.example` — add CTRADER_* keys.

---

## Ready-to-execute checklist (paste into TodoWrite when starting)

- [ ] Register Spotware app, get ClientID/Secret, add to `.env`
- [ ] Add `ctrader-open-api` to `requirements.txt`, install locally
- [ ] DB migration: Account columns + `Trade.ctrader_deal_id` + composite unique
- [ ] Schemas: add new fields to `TradeOut` / `AccountOut`
- [ ] `ctrader_client.py` with `list_symbols` / `list_deals` / `account_info`
- [ ] `ctrader_oauth.py`: state store, authorize_url builder, code exchange, refresh
- [ ] `routers/ctrader_oauth.py`: authorize / callback / link / refresh endpoints
- [ ] `ctrader_sync.py`: loop, `_sync_one`, `_group_deals_into_trades`, `_upload_trades`
- [ ] Wire loop into `main.lifespan`
- [ ] Frontend platform picker + connect button + OAuth popup + picker modal
- [ ] i18n RU + EN
- [ ] Unit tests: oauth, sync grouping, dedup
- [ ] Adapter tests with mocked Twisted
- [ ] Manual smoke on IC Markets cTrader demo
- [ ] Update `CLAUDE.md`
- [ ] Feature flag default off → roll out behind flag → GA
