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


def test_binance_1003_rate_limit_maps_and_strips_ip():
    raw = ("Way too many requests; IP(45.77.88.42) banned until 1785943245298. "
           "Please use the websocket for live updates to avoid bans.")
    out = safe_broker_error(_binance_exc(-1003, raw), "binance")
    assert out["code"] == "binance_rate_limited"
    assert "45.77.88.42" not in out["message"]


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


def test_scrub_redacts_token_ending_in_plus():
    token = "ABCDabcd1234ABCDabcd1234ABCDabcd1234+"  # 37 chars, ends in '+'
    out = scrub(f"key={token} done")
    assert token not in out
    assert "[redacted]" in out
