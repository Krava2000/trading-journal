# TradeLens — Potential Improvements

## MT5 Sync Scaling

**Current architecture:**
- Single background thread (`mt5_sync`) with infinite loop (5 min cycle)
- One MT5 terminal instance — can only be logged into one account at a time
- All accounts synced sequentially: `mt5.login(acc1) → sync → mt5.login(acc2) → sync → ...`
- `force_sync()` just wakes the thread via Event — no queue, no parallelism

**Limitations:**
- ~1 account/second = max ~50 accounts per 5-min cycle
- If user A triggers sync while user B's accounts are syncing, user B waits
- Single point of failure — if MT5 terminal crashes, all syncs stop

**Solutions for scale (50+ MT5 users):**
- [ ] Multiple MT5 terminal instances (each handles a subset of accounts)
- [ ] Redis task queue (Celery/RQ) — sync requests queued per account
- [ ] Per-user sync workers — isolate failures
- [ ] Dedicated Windows VPS cluster for MT5 (MT5 only runs on Windows)

---

## Other Improvements

- [ ] **Alembic migrations** — replace raw `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` with proper migration system
- [ ] **Redis for rate limiting** — currently in-memory, resets on restart
- [ ] **WebSocket reconnection** — handle dropped connections more gracefully
- [ ] **Image CDN** — trade screenshots currently stored on disk, move to S3/CloudFlare R2
- [ ] **API rate limiting** — global per-user rate limit (not just login)
- [ ] **Audit log** — track user actions (login, sync, export, account changes)
- [ ] **Two-factor authentication (2FA)** — TOTP for enhanced security
- [ ] **Mobile PWA** — manifest.json, service worker, offline support
- [ ] **Dark/light mode persistence on landing** — currently resets on page reload
- [ ] **Bulk trade operations** — select multiple trades for delete/edit/tag
- [ ] **Trade templates** — save frequently used trade parameters
- [ ] **Custom dashboard widgets** — let users rearrange/resize dashboard cards
- [ ] **Notification system** — in-app alerts for sync completion, drawdown warnings
- [ ] **API documentation** — Swagger/OpenAPI docs for public API access (Max tier)
