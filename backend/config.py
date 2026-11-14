from pydantic_settings import BaseSettings
from pathlib import Path
import logging

ENV_FILE = Path(__file__).parent / ".env"
logger = logging.getLogger(__name__)

class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    # Global per-user request ceiling (requests/minute) enforced by the
    # GlobalRateLimitMiddleware backstop. Generous — only a script hits it.
    RATE_LIMIT_PER_MIN: int = 600
    ENCRYPTION_KEY: str = ""
    # Reverse proxies whose client-IP headers may be trusted (IPs or CIDRs,
    # comma-separated). Only a request whose TCP peer is one of these gets its
    # CF-Connecting-IP / X-Forwarded-For / X-Real-IP honoured by rate_limit.client_ip;
    # anyone else is keyed on the socket peer. uvicorn sits behind nginx on
    # loopback, so loopback is the whole default.
    TRUSTED_PROXIES: str = "127.0.0.1,::1"
    # Header preference for the real client IP, consulted only from a trusted
    # proxy. Cloudflare (which fronts dnevnik.trade) overwrites CF-Connecting-IP
    # on every request; X-Forwarded-For is read right-to-left skipping trusted
    # hops. See docs/security-audit-2026-09-03.md § nginx for the required
    # proxy_set_header lines.
    CLIENT_IP_HEADERS: str = "CF-Connecting-IP,X-Forwarded-For,X-Real-IP"
    # Password accounts must confirm their email before they can sign in. Set
    # to false ONLY on a dev box without SMTP; never in prod (see the audit,
    # finding #2 — unverified accounts enable pre-hijacking).
    REQUIRE_EMAIL_VERIFICATION: bool = True
    # Never-verified accounts that hold no data are purged after this many days
    # (unverified_cleanup daemon), which also frees the email for re-registration.
    UNVERIFIED_ACCOUNT_TTL_DAYS: int = 30
    MAX_UPLOAD_SIZE_MB: int = 5
    # Cumulative cap on per-user free text (trade notes + daily-note content +
    # journal templates), in MB. Defends against TEXT-flooding abuse. Generous
    # enough that the heaviest legit user (~12 MB) never hits it.
    USER_TEXT_BUDGET_MB: int = 50
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:3001,https://dnevnik.trade"
    GOOGLE_CLIENT_ID: str = ""
    # Server-side OAuth code flow (ad-blocker-proof — no Google JS SDK). The
    # secret + redirect URI must match the OAuth client in Google Cloud Console.
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/auth/google/callback"
    SMTP_EMAIL: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""  # "From" address (if different from SMTP_EMAIL login)
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    # Fallback SMTP (e.g. Gmail) used when the primary (Resend) send fails for
    # any reason — rate limit, outage, network. Leave blank to disable fallback;
    # send_email() then behaves as primary-only. "From" is shared (SMTP_FROM).
    SMTP_FALLBACK_HOST: str = ""
    SMTP_FALLBACK_PORT: int = 587
    SMTP_FALLBACK_EMAIL: str = ""
    SMTP_FALLBACK_PASSWORD: str = ""
    APP_URL: str = "http://localhost:3000"
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_PRICE_PRO: str = ""            # Pro monthly ($12)
    STRIPE_PRICE_PRO_PLUS_6: str = ""     # Pro+ 6 months ($65)
    STRIPE_PRICE_PRO_PLUS_12: str = ""    # Pro+ 12 months ($97)
    # The service shuts down on 2026-11-30: no new purchases (Stripe checkout,
    # crypto submit). Already-paid subscriptions, the Stripe portal (so users
    # can cancel) and the webhook keep working. Mirrored on the frontend by
    # lib/shutdown.ts (PURCHASES_DISABLED) — keep the two in step.
    PURCHASES_ENABLED: bool = False
    ANTHROPIC_API_KEY: str = ""            # Claude Haiku for AI trade analysis
    CRYPTO_WALLET_ADDRESS: str = ""        # TRC-20 USDT wallet for crypto payments
    CRYPTO_NOTIFY_EMAIL: str = ""          # Email to notify on new crypto payments
    SUPPORT_NOTIFY_EMAIL: str = ""         # Email to notify on new support tickets (falls back to CRYPTO_NOTIFY_EMAIL)

    # ── Automatic daily DB backup ─────────────────────────────────────────
    # Backups are uploaded to Google Drive only — no local copy is kept.
    # Requires GDRIVE_* settings below to be configured; otherwise the
    # scheduler logs a warning at startup and stays idle.
    BACKUP_ENABLED: bool = True
    PG_DUMP_PATH: str = "pg_dump"          # Override if pg_dump.exe isn't on PATH

    # ── MT5 sync ──────────────────────────────────────────────────────────
    # Absolute path to terminal64.exe. When set, the on-demand MT5 sync passes
    # it to mt5.initialize(path=...) so a force-kill recovery can relaunch the
    # terminal DETERMINISTICALLY (without it, a relaunch after a wedge is
    # unreliable and has needed manual restart over RDP). Must point at the SAME
    # terminal64.exe that runs in the desktop session — a wrong path could
    # attach to / launch the wrong terminal. Empty = current behavior (let MT5
    # pick the last-used terminal).
    MT5_TERMINAL_PATH: str = ""

    # ── Admin trade copier ────────────────────────────────────────────────
    # One-way mirror master→slaves, admin-only. Gates the standalone daemon
    # (`python -m backend.copier`) only — the admin router is always mounted.
    # Keep OFF until copier terminals exist on the box.
    COPIER_ENABLED: bool = False

    # ── Offsite backup to Google Drive (optional) ─────────────────────────
    # When enabled, every successful local dump is also uploaded to a Drive
    # folder shared with the service account, giving us a restore path even
    # if the VPS disk is lost. Drive keeps GDRIVE_KEEP_DAYS days of backups
    # (the newest 3 of each kind survive regardless). All params must be set
    # for it to activate — otherwise it logs once and stays quiet.
    GDRIVE_BACKUP_ENABLED: bool = False
    GDRIVE_FOLDER_ID: str = ""             # Destination folder ID (from Drive URL)
    GDRIVE_KEEP_DAYS: int = 7              # Retention on Drive, in days
    # OAuth 2.0 installed-app credentials. Uploads are owned by the user who
    # ran the one-time auth script, which counts against their 15 GB Gmail
    # Drive quota. Use this for personal Gmail — service accounts can't own
    # files on non-Workspace Drives.
    GDRIVE_OAUTH_CLIENT_ID: str = ""
    GDRIVE_OAUTH_CLIENT_SECRET: str = ""
    GDRIVE_OAUTH_REFRESH_TOKEN: str = ""
    # Legacy: service-account path. Kept for Shared Drive users (Workspace).
    # Used only when OAuth creds above are not set.
    GDRIVE_SERVICE_ACCOUNT_JSON: str = ""

    # ── cTrader Open API integration ──────────────────────────────────────
    # Spotware OAuth 2.0 + protobuf TCP. Server-to-server, no terminal needed.
    # Feature-flagged — keep OFF until Spotware app registration is complete
    # and credentials land in the local / prod .env files.
    CTRADER_ENABLED: bool = False
    CTRADER_CLIENT_ID: str = ""
    CTRADER_CLIENT_SECRET: str = ""
    CTRADER_REDIRECT_URI: str = "http://localhost:8000/api/accounts/ctrader/callback"
    CTRADER_HOST_TYPE: str = "live"         # "live" or "demo" — picks protobuf host
    CTRADER_SYNC_INTERVAL_MINUTES: int = 5

    # ── Economic Calendar ─────────────────────────────────────────────────
    # Weekly ForexFactory JSON feed ingest + public /calendar SEO page.
    # Keep OFF until the feed parser and ingest daemon land.
    ECONOMIC_CALENDAR_ENABLED: bool = False

    # ── Sentry error tracking ─────────────────────────────────────────────
    # Empty DSN disables Sentry entirely (init_sentry is a no-op). Tests
    # also skip init via PYTEST_CURRENT_TEST and SENTRY_ENVIRONMENT=test.
    # See backend/observability.py for init logic and PII scrubbing.
    SENTRY_DSN: str = ""
    SENTRY_ENVIRONMENT: str = "dev"            # "dev" | "staging" | "prod" | "test"
    # Free Developer plan caps total monthly events (errors + transactions
    # share the budget). Default 0.0 keeps us inside 5k errors/month — bump
    # to 0.05–0.1 only if you upgrade the plan or want APM specifically.
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0
    SENTRY_PROFILES_SAMPLE_RATE: float = 0.0   # profiler disabled (paid feature)
    SENTRY_RELEASE: str = ""                   # git sha, optional

    # `extra="ignore"` lets us drop unused env vars from this schema without
    # forcing a synchronised .env edit on every box — pydantic-settings is
    # strict by default and would otherwise reject a stale STRIPE_PRICE_MAX.
    model_config = {"env_file": str(ENV_FILE), "extra": "ignore"}

settings = Settings()

# JWT signatures are only as strong as SECRET_KEY. A warning rather than a hard
# failure so an existing dev box keeps booting — but prod must not run like this.
if len(settings.SECRET_KEY) < 32:
    logger.warning(
        "SECRET_KEY is only %d characters — use at least 32 random characters "
        "(python -c \"import secrets; print(secrets.token_urlsafe(48))\")",
        len(settings.SECRET_KEY),
    )

