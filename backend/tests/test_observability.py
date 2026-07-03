"""Unit tests for backend.observability — scrubbing and init guard."""
from unittest.mock import patch

from fastapi import HTTPException

from backend import observability
from backend.observability import _scrub, _before_send, init_sentry


def test_scrub_masks_sensitive_keys_recursively():
    src = {
        "user": "alice",
        "mt5_password": "p",
        "nested": {
            "bybit_api_key": "k",
            "bybit_api_secret": "s",
            "harmless": 1,
        },
        # Sensitive items inside a non-sensitive parent key — fragments
        # should still match per-item.
        "items": [{"access_token": "x"}, {"refresh_token": "y"}],
    }
    out = _scrub(src)
    assert out["user"] == "alice"
    assert out["mt5_password"] == "[Filtered]"
    assert out["nested"]["bybit_api_key"] == "[Filtered]"
    assert out["nested"]["bybit_api_secret"] == "[Filtered]"
    assert out["nested"]["harmless"] == 1
    assert out["items"][0]["access_token"] == "[Filtered]"
    assert out["items"][1]["refresh_token"] == "[Filtered]"


def test_scrub_masks_token_collection_wholesale():
    # When the *parent* key matches (e.g. "tokens", "credentials"), we mask
    # the whole value — extra-defensive vs trying to recurse into something
    # that's already known-sensitive.
    out = _scrub({"tokens": [{"access_token": "x"}]})
    assert out["tokens"] == "[Filtered]"


def test_before_send_drops_login_body():
    event = {
        "request": {
            "url": "http://localhost:8000/api/auth/login",
            "data": {"username": "alice", "password": "secret"},
            "headers": {"Cookie": "access_token=jwt", "User-Agent": "x"},
        },
    }
    out = _before_send(event, {})
    assert out is not None
    assert out["request"]["data"] == "[Filtered]"
    assert out["request"]["headers"]["Cookie"] == "[Filtered]"
    assert out["request"]["headers"]["User-Agent"] == "x"


def test_before_send_drops_401_403_404():
    for code in (401, 403, 404):
        hint = {"exc_info": (HTTPException, HTTPException(status_code=code), None)}
        assert _before_send({"request": {}}, hint) is None


def test_before_send_keeps_500():
    hint = {"exc_info": (RuntimeError, RuntimeError("boom"), None)}
    out = _before_send({"request": {}}, hint)
    assert out is not None


def test_init_sentry_noop_when_dsn_empty(monkeypatch):
    monkeypatch.setattr(observability.settings, "SENTRY_DSN", "")
    with patch("backend.observability.sentry_sdk.init") as mock_init:
        init_sentry()
        mock_init.assert_not_called()


def test_init_sentry_noop_in_test_env(monkeypatch):
    monkeypatch.setattr(observability.settings, "SENTRY_DSN", "https://fake@example.com/1")
    monkeypatch.setattr(observability.settings, "SENTRY_ENVIRONMENT", "test")
    with patch("backend.observability.sentry_sdk.init") as mock_init:
        init_sentry()
        mock_init.assert_not_called()


def test_scrub_request_body_for_accounts_post():
    event = {
        "request": {
            "url": "http://localhost:8000/api/accounts",
            "data": {"name": "x", "bybit_api_secret": "very-secret"},
        },
    }
    out = _before_send(event, {})
    assert out["request"]["data"] == "[Filtered]"


def test_scrub_partner_payout_body():
    """Partner payouts contain payout_details (USDT/IBAN/card) — must nuke body."""
    event = {
        "request": {
            "url": "http://localhost:8000/api/partner/payouts",
            "data": {"amount": 30, "method": "usdt_trc20", "payout_details": "TX1234abcd"},
        },
    }
    out = _before_send(event, {})
    assert out["request"]["data"] == "[Filtered]"


def test_scrub_payout_details_by_key():
    """Even outside the partner-payouts path, payout_details fragment matches."""
    out = _scrub({"payout_details": "TXyz", "ok": 1})
    assert out["payout_details"] == "[Filtered]"
    assert out["ok"] == 1


def test_set_sentry_user_does_not_send_username():
    """We deliberately drop username to stay aligned with send_default_pii=False."""
    import inspect
    from backend.observability import set_sentry_user
    sig = inspect.signature(set_sentry_user)
    assert list(sig.parameters.keys()) == ["user_id"], \
        "set_sentry_user must accept only user_id — username is PII"


def test_before_send_scrubs_secrets_in_exception_frame_vars():
    """Decrypted broker creds can sit in an exception frame's locals (e.g.
    python-binance Client(api_secret=...) on the stack). Frame vars must be
    scrubbed — the SDK's built-in scrubber misses api_secret."""
    event = {
        "exception": {"values": [{"stacktrace": {"frames": [
            {"vars": {
                "api_secret": "PLAINTEXT-SECRET",
                "binance_api_secret": "PLAINTEXT-2",
                "api_key": "PLAINTEXT-KEY",
                "symbol": "BTCUSDT",  # harmless — must survive
            }},
        ]}}]},
    }
    out = _before_send(event, {})
    fv = out["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"]
    assert fv["api_secret"] == "[Filtered]"
    assert fv["binance_api_secret"] == "[Filtered]"
    assert fv["api_key"] == "[Filtered]"
    assert fv["symbol"] == "BTCUSDT"


def test_before_send_scrubs_secrets_in_thread_frame_vars():
    """attach_stacktrace on ERROR log events puts frames under `threads`."""
    event = {
        "threads": {"values": [{"stacktrace": {"frames": [
            {"vars": {"password": "p", "mt5_password": "m", "access_token": "t", "ok": "keep"}},
        ]}}]},
    }
    out = _before_send(event, {})
    fv = out["threads"]["values"][0]["stacktrace"]["frames"][0]["vars"]
    assert fv["password"] == "[Filtered]"
    assert fv["mt5_password"] == "[Filtered]"
    assert fv["access_token"] == "[Filtered]"
    assert fv["ok"] == "keep"
