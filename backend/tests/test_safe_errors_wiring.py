import json
import sys
from unittest.mock import patch, MagicMock
import pytest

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

    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = acc

    # SessionLocal is imported locally inside sync_accounts_now via `from .database import SessionLocal`, so patch it on the source module (backend.database), not on binance_sync.
    with patch("backend.database.SessionLocal", return_value=db), \
         patch.object(binance_sync, "_sync_one", side_effect=_binance_exc(-2015, raw)), \
         patch.object(binance_sync, "_notify"):
        binance_sync.sync_accounts_now([1], days=30)

    status = binance_sync.get_status()
    assert status["state"] == "error"
    assert isinstance(status["error"], dict)
    assert status["error"]["code"] == "binance_invalid_key_ip_perms"
    assert "45.77.88.42" not in json.dumps(status["error"])


def test_bybit_sync_status_error_is_safe_dict_no_ip():
    from backend import bybit_sync

    acc = MagicMock()
    acc.name = "bybitacc"
    acc.user_id = 1
    raw = "Bybit API error: Unmatched IP, please check your API key's bound IP 1.2.3.4"

    with patch("backend.database.SessionLocal") as SL, \
         patch.object(bybit_sync, "_sync_one", side_effect=RuntimeError(raw)), \
         patch.object(bybit_sync, "_notify"):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = acc
        SL.return_value = db
        bybit_sync.sync_accounts_now([1], days=30)

    status = bybit_sync.get_status()
    assert status["state"] == "error"
    assert isinstance(status["error"], dict)
    assert status["error"]["code"] == "bybit_ip"
    assert "1.2.3.4" not in json.dumps(status["error"])


def test_binance_error_surfaces_through_sync_status_endpoint(client, auth_headers):
    """Binance sync error must reach GET /accounts/sync-status as state=error with a safe error dict.

    This is the headline case the whole error-helper feature was built for — it was missing
    from the aggregation until this fix.  No IPs or raw messages may leak through.
    """
    from backend import binance_sync, mt5_sync, bybit_sync, ctrader_sync

    safe_error = {"code": "binance_invalid_key_ip_perms", "message": "Invalid API-key or permissions."}

    # Drive binance into error state; keep all others idle.
    original_binance_status = dict(binance_sync.sync_status)
    original_mt5_status = dict(mt5_sync.sync_status)
    original_bybit_status = dict(bybit_sync.sync_status)

    try:
        binance_sync.sync_status.update({"state": "error", "error": safe_error,
                                          "current_account": None, "accounts_done": 1, "accounts_total": 1})
        mt5_sync.sync_status.update({"state": "idle", "error": None,
                                      "current_account": None, "accounts_done": 0, "accounts_total": 0})
        bybit_sync.sync_status.update({"state": "idle", "error": None,
                                        "current_account": None, "accounts_done": 0, "accounts_total": 0})
        # ctrader_sync.sync_status is a MagicMock in CI (CTRADER_ENABLED=false) so we patch get_status instead.
        idle_status = {"state": "idle", "error": None, "current_account": None,
                       "accounts_done": 0, "accounts_total": 0}
        with patch.object(ctrader_sync, "get_status", return_value=idle_status):
            resp = client.get("/api/accounts/sync-status", headers=auth_headers)
    finally:
        binance_sync.sync_status.update(original_binance_status)
        mt5_sync.sync_status.update(original_mt5_status)
        bybit_sync.sync_status.update(original_bybit_status)

    assert resp.status_code == 200
    data = resp.json()
    assert data["state"] == "error", f"Expected state=error, got: {data}"
    assert data["error"] == safe_error, f"Expected safe_error dict in 'error', got: {data['error']}"
    # Per-broker attribution: the error is tagged to binance, and siblings stay null
    # so the UI can surface only the broker it actually synced (no cross-broker leak).
    assert data["errors_by_broker"]["binance"] == safe_error, f"Expected binance attribution, got: {data['errors_by_broker']}"
    assert data["errors_by_broker"]["bybit"] is None
    assert data["errors_by_broker"]["ctrader"] is None
    # Confirm no raw IPs slipped through
    assert "45.77.88.42" not in json.dumps(data)
    assert "1.2.3.4" not in json.dumps(data)
