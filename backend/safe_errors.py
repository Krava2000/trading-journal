"""Map broker/sync exceptions to wire-safe {code, message, params?} dicts.

The frontend localizes `code` via i18n `errors.<code>`; `message` is a safe
English fallback. Sensitive details (IP, credentials, paths) are never returned.
Full raw exceptions still go to Sentry/logs at the call site, BEFORE this runs.
"""
from __future__ import annotations

import re

# IPv4 + a loose IPv6 matcher; good enough to redact accidental leaks.
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# Matches compressed IPv6 (e.g. fe80::1, ::1, 2001:db8::ff00:42:8329).
# The key patterns: contains "::" or has 2+ colon-separated hex groups.
_IPV6 = re.compile(
    r"\b(?:[0-9a-fA-F]{1,4}:){1,7}[0-9a-fA-F]{0,4}\b"  # full/partial without ::
    r"|(?:[0-9a-fA-F]{0,4}::(?:[0-9a-fA-F]{1,4}:){0,5}[0-9a-fA-F]{0,4})"  # :: compressed
)
# Long hex/base64-ish tokens that look like keys/secrets.
_SECRET = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{32,}(?![A-Za-z0-9+/_-])")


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
    -1003: ("binance_rate_limited",
            "Binance rate limit hit — too many requests. Wait a few minutes and run the sync again."),
    -2015: ("binance_invalid_key_ip_perms",
            "Binance rejected the key: invalid API key, IP restriction, or insufficient permissions."),
    -2014: ("binance_bad_signature", "Invalid Binance API key or secret."),
    -1022: ("binance_bad_signature", "Invalid Binance API key or secret."),
    -1021: ("binance_clock_skew", "Server time is out of sync with Binance. Try again."),
}

# (substring, frontend code, safe English message) — best-effort classifiers.
_MT5_PATTERNS: list[tuple[str, str, str]] = [
    ("authorization failed", "mt5_auth_failed", "Couldn't connect the MT5 account — check login, password and server."),
    ("no account info", "mt5_auth_failed", "Couldn't connect the MT5 account — check login, password and server."),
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
