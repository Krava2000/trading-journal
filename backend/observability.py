"""Sentry initialization and PII scrubbing.

Empty SENTRY_DSN disables Sentry entirely (init_sentry is a no-op). Pytest
runs are also skipped via PYTEST_CURRENT_TEST and SENTRY_ENVIRONMENT=test.
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Any, Optional

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

from .config import settings

logger = logging.getLogger(__name__)

# Endpoints whose request body is dropped wholesale before sending to Sentry.
# Anything that takes a password, API key, OAuth token, or webhook signature.
_SCRUB_REQUEST_BODY_PATHS = {
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/reset-password",
    "/api/auth/forgot-password",
    "/api/auth/change-password",
    "/api/billing/webhook",
    "/api/accounts",                         # POST + PATCH (substring match)
    "/api/accounts/ctrader/link",
    "/api/accounts/ctrader/callback",
    "/api/accounts/ctrader/authorize",       # body empty today, future-proofed
    "/api/partner/payouts",                  # payout_details = wallet/IBAN
}

_SCRUB_HEADERS = {
    "authorization",
    "cookie",
    "set-cookie",
    "stripe-signature",
    "x-api-key",
}

# Substrings — any dict key containing one of these is masked. "token"
# covers access_token, refresh_token, ctrader_*_token; "api_key" covers
# bybit_api_key / binance_api_key.
_SCRUB_KEY_FRAGMENTS = (
    "password",
    "secret",
    "api_key",
    "apikey",
    "token",
    "mt5_password",
    "payout_details",  # crypto wallet / IBAN / card number — partner payouts
)


def _scrub(obj: Any) -> Any:
    """Recursively replace values whose key name matches a scrub fragment."""
    if isinstance(obj, dict):
        return {
            k: ("[Filtered]" if any(s in k.lower() for s in _SCRUB_KEY_FRAGMENTS) else _scrub(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


def _is_scrubbed_path(url: str) -> bool:
    # Match by suffix or substring — works for both absolute and relative URLs
    # and ignores query strings.
    path = url.split("?", 1)[0]
    return any(path.endswith(p) or p in path for p in _SCRUB_REQUEST_BODY_PATHS)


def _scrub_frame_vars(event: dict) -> None:
    """Mask secret-named locals in exception / thread stack frames.

    Sentry keeps frame-local variables (``include_local_variables`` defaults
    True). Broker sync code holds DECRYPTED credentials in locals — e.g.
    python-binance's ``Client.__init__(api_secret=...)`` is on the stack during
    its constructor ping, and ``password = account.mt5_password`` in mt5_sync —
    so a raise there would otherwise ship the plaintext secret to Sentry. The
    SDK's built-in EventScrubber is exact-name and misses ``api_secret``; reuse
    our substring denylist (covers api_secret / *_api_secret / password /
    token / …) on every frame's vars. Handles both ``exception`` (captured
    exceptions) and ``threads`` (attach_stacktrace on log events)."""
    for container_key in ("exception", "threads"):
        container = event.get(container_key)
        if not isinstance(container, dict):
            continue
        for value in container.get("values") or []:
            if not isinstance(value, dict):
                continue
            stack = value.get("stacktrace")
            if not isinstance(stack, dict):
                continue
            for frame in stack.get("frames") or []:
                if isinstance(frame, dict) and isinstance(frame.get("vars"), dict):
                    frame["vars"] = _scrub(frame["vars"])


def _before_send(event: dict, hint: dict) -> Optional[dict]:
    # Drop expected auth-related HTTPExceptions — these are not bugs.
    exc_info = hint.get("exc_info") if hint else None
    if exc_info:
        exc = exc_info[1]
        try:
            from fastapi import HTTPException
            if isinstance(exc, HTTPException) and exc.status_code in (401, 403, 404):
                return None
        except ImportError:
            pass

    req = event.get("request") or {}
    url = req.get("url", "") or ""

    # 1. Sensitive endpoint → nuke body.
    if url and _is_scrubbed_path(url):
        if "data" in req:
            req["data"] = "[Filtered]"

    # 2. Always scrub auth/cookie/signature headers.
    headers = req.get("headers") or {}
    if isinstance(headers, dict):
        for h in list(headers.keys()):
            if h.lower() in _SCRUB_HEADERS:
                headers[h] = "[Filtered]"

    # 3. Recursive scrub of dict-shaped data and extra payload.
    if isinstance(req.get("data"), (dict, list)):
        req["data"] = _scrub(req["data"])
    if isinstance(event.get("extra"), (dict, list)):
        event["extra"] = _scrub(event["extra"])

    # 4. Scrub decrypted secrets that may sit in exception stack-frame locals.
    _scrub_frame_vars(event)

    return event


def _running_under_pytest() -> bool:
    # PYTEST_CURRENT_TEST is set during a single test (not at collection /
    # import time), so we also probe sys.modules and sys.argv to catch the
    # import-time `from backend.main import app` that conftest does.
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("PYTEST_VERSION"):
        return True
    if "pytest" in sys.modules or "_pytest" in sys.modules:
        return True
    if sys.argv and "pytest" in os.path.basename(sys.argv[0]).lower():
        return True
    return False


def init_sentry() -> None:
    """Idempotent. Called once from main.py after setup_logging()."""
    if not settings.SENTRY_DSN:
        logger.info("Sentry DSN empty — error tracking disabled")
        return
    if settings.SENTRY_ENVIRONMENT == "test" or _running_under_pytest():
        logger.info("Sentry skipped — test environment")
        return

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.SENTRY_ENVIRONMENT,
        release=settings.SENTRY_RELEASE or None,
        integrations=[
            FastApiIntegration(transaction_style="endpoint"),
            SqlalchemyIntegration(),
            LoggingIntegration(
                level=logging.INFO,         # breadcrumbs from INFO+
                event_level=logging.ERROR,  # auto-capture ERROR+ as events
            ),
        ],
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        profiles_sample_rate=settings.SENTRY_PROFILES_SAMPLE_RATE,
        send_default_pii=False,
        before_send=_before_send,
        attach_stacktrace=True,
        max_breadcrumbs=50,
    )
    logger.info("Sentry initialized, env=%s", settings.SENTRY_ENVIRONMENT)


def set_sentry_user(user_id: int) -> None:
    """Attach the current user to Sentry scope. Called from get_current_user.

    We send only `id` to honour `send_default_pii=False` — username is
    already PII even though Sentry's PII auto-collection (IP, cookies)
    is off. The id alone is enough to look up the user when triaging.
    """
    sentry_sdk.set_user({"id": str(user_id)})


def set_sentry_component(component: str) -> None:
    """Tag for background threads (mt5_sync, bybit_sync, binance_sync, ctrader_sync)."""
    sentry_sdk.set_tag("component", component)
