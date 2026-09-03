"""Endpoint tests for the simulator/replay API.

Covers the contract the frontend depends on:
- All endpoints reject free-plan users with 403 (Pro-only feature).
- /resolve maps broker symbols to canonical names without requiring data on disk.
- /candles serves data when present, returns an empty list for empty windows,
  and rejects unsupported symbols / timeframes with 400.
"""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pandas as pd
import pytest


def _free_plan(client, registered_user) -> dict:
    """Login the seeded user without bumping their plan to Pro — the
    ``auth_headers`` fixture forces Pro, which is the wrong setup for
    plan-gating tests. We re-login here and return a bare token."""
    resp = client.post("/api/auth/login", json=registered_user)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.cookies['access_token']}"}


# ── Plan gate ──────────────────────────────────────────────────────────────────

def test_instruments_requires_pro(client, registered_user):
    headers = _free_plan(client, registered_user)
    resp = client.get("/api/simulator/instruments", headers=headers)
    assert resp.status_code == 403


def test_resolve_requires_pro(client, registered_user):
    headers = _free_plan(client, registered_user)
    resp = client.get("/api/simulator/resolve", params={"symbol": "XAUUSD"}, headers=headers)
    assert resp.status_code == 403


def test_candles_requires_pro(client, registered_user):
    headers = _free_plan(client, registered_user)
    resp = client.get(
        "/api/simulator/candles",
        params={"symbol": "XAUUSD", "timeframe": "M15", "from": "2025-01-01T00:00", "to": "2025-01-02T00:00"},
        headers=headers,
    )
    assert resp.status_code == 403


# ── /instruments ───────────────────────────────────────────────────────────────

def test_list_instruments_returns_canonical_set(client, auth_headers):
    resp = client.get("/api/simulator/instruments", headers=auth_headers)
    assert resp.status_code == 200
    items = resp.json()
    symbols = {i["symbol"] for i in items}
    # Spot-check core instruments rather than asserting the full set, so
    # adding a new pair (next traders ask for AUDCAD, GBPNZD, …) doesn't
    # require touching this test alongside the registry.
    expected_subset = {
        "XAUUSD", "XAGUSD",
        "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF",
        "EURJPY", "GBPJPY", "AUDJPY", "EURGBP",
        "BTCUSD", "ETHUSD",
        "US500", "NAS100", "US30",
    }
    assert expected_subset.issubset(symbols), f"missing: {expected_subset - symbols}"
    # Each row should have a display_name + asset_class so the frontend
    # picker doesn't need a second lookup.
    for i in items:
        assert i["display_name"]
        assert i["asset_class"] in {"forex", "metal", "crypto", "index"}


# ── /resolve ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("XAUUSD", "XAUUSD"),
        ("XAUUSDm", "XAUUSD"),
        ("BTCUSDT.P", "BTCUSD"),
        ("USTEC", "NAS100"),
    ],
)
def test_resolve_supported_symbol(client, auth_headers, raw, canonical):
    resp = client.get("/api/simulator/resolve", params={"symbol": raw}, headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["raw"] == raw
    assert body["canonical"] == canonical
    assert body["supported"] is True


def test_resolve_unsupported_symbol(client, auth_headers):
    resp = client.get("/api/simulator/resolve", params={"symbol": "SBER.MOEX"}, headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["canonical"] is None
    assert body["supported"] is False


# ── /candles ───────────────────────────────────────────────────────────────────

def _fake_candles_df() -> pd.DataFrame:
    """Six M15 candles starting 2025-04-14 08:00 UTC. Used to mock
    dukascopy_service.get_candles so the test doesn't need real Parquet
    files on disk."""
    idx = pd.date_range("2025-04-14 08:00", periods=6, freq="15min", tz="UTC")
    return pd.DataFrame(
        {
            "open":   [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
            "high":   [101.5, 102.5, 103.5, 104.5, 105.5, 106.5],
            "low":    [ 99.5, 100.5, 101.5, 102.5, 103.5, 104.5],
            "close":  [101.0, 102.0, 103.0, 104.0, 105.0, 106.0],
            "volume": [  1.0,   1.5,   2.0,   2.5,   3.0,   3.5],
        },
        index=idx,
    )


def test_candles_returns_ohlcv(client, auth_headers):
    with patch("backend.routers.simulator.ds.get_candles", return_value=_fake_candles_df()):
        resp = client.get(
            "/api/simulator/candles",
            params={
                "symbol": "XAUUSD",
                "timeframe": "M15",
                "from": "2025-04-14T08:00:00",
                "to": "2025-04-14T10:00:00",
            },
            headers=auth_headers,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["symbol"] == "XAUUSD"
    assert body["timeframe"] == "M15"
    assert len(body["candles"]) == 6
    first = body["candles"][0]
    assert set(first) == {"time", "open", "high", "low", "close", "volume"}
    # Time encoded as UNIX seconds (lightweight-charts wants integers).
    expected = int(datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc).timestamp())
    assert first["time"] == expected


def test_candles_microsecond_resolution_df(client, auth_headers):
    """Regression: the vectorized epoch conversion must be datetime-resolution
    independent. pandas 2.x infers ``datetime64[us]`` from python ``datetime``
    objects, so a hard ``astype("int64") // 1e9`` divisor was off by 1000x on a
    us frame (CI caught this where the local build happened to produce ns).
    Force a us-resolution tz-aware index and assert exact epoch seconds."""
    idx_us = pd.to_datetime(
        [datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc),
         datetime(2025, 4, 14, 8, 15, tzinfo=timezone.utc)]
    ).as_unit("us")
    assert idx_us.dtype == "datetime64[us, UTC]"  # guard the test's own premise
    df = pd.DataFrame(
        {"open": [1.0, 2.0], "high": [1.0, 2.0], "low": [1.0, 2.0],
         "close": [1.0, 2.0], "volume": [1.0, 2.0]},
        index=idx_us,
    )
    with patch("backend.routers.simulator.ds.get_candles", return_value=df):
        resp = client.get(
            "/api/simulator/candles",
            params={"symbol": "XAUUSD", "timeframe": "M15",
                    "from": "2025-04-14T08:00:00", "to": "2025-04-14T10:00:00"},
            headers=auth_headers,
        )
    assert resp.status_code == 200, resp.text
    times = [c["time"] for c in resp.json()["candles"]]
    assert times == [
        int(datetime(2025, 4, 14, 8, 0, tzinfo=timezone.utc).timestamp()),
        int(datetime(2025, 4, 14, 8, 15, tzinfo=timezone.utc).timestamp()),
    ]


def test_candles_resolves_broker_symbol(client, auth_headers):
    """``XAUUSDm`` should be served as ``XAUUSD`` data — frontend gets the
    canonical name back so it can label the chart correctly."""
    with patch("backend.routers.simulator.ds.get_candles", return_value=_fake_candles_df()) as mock:
        resp = client.get(
            "/api/simulator/candles",
            params={
                "symbol": "XAUUSDm",
                "timeframe": "M15",
                "from": "2025-04-14T08:00:00",
                "to": "2025-04-14T10:00:00",
            },
            headers=auth_headers,
        )
    assert resp.status_code == 200
    assert resp.json()["symbol"] == "XAUUSD"
    # ds.get_candles was called with the canonical name, not the broker variant
    assert mock.call_args.args[0] == "XAUUSD"


def test_candles_unsupported_symbol(client, auth_headers):
    resp = client.get(
        "/api/simulator/candles",
        params={
            "symbol": "SBER.MOEX",
            "timeframe": "M15",
            "from": "2025-04-14T08:00:00",
            "to": "2025-04-14T10:00:00",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 400


def test_candles_unsupported_timeframe(client, auth_headers):
    resp = client.get(
        "/api/simulator/candles",
        params={
            "symbol": "XAUUSD",
            "timeframe": "M3",
            "from": "2025-04-14T08:00:00",
            "to": "2025-04-14T10:00:00",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("tf", ["M1", "M5", "M15", "H1", "H4", "D1"])
def test_candles_accepts_every_supported_timeframe(client, auth_headers, tf):
    """Spot-check that every entry in SUPPORTED_TIMEFRAMES is reachable
    end-to-end. Mocking ``ds.get_candles`` skips the actual Dukascopy
    fetch — we just want to know the router doesn't 400 on a known TF."""
    with patch("backend.routers.simulator.ds.get_candles", return_value=_fake_candles_df()):
        resp = client.get(
            "/api/simulator/candles",
            params={
                "symbol": "XAUUSD",
                "timeframe": tf,
                "from": "2025-04-14T00:00:00",
                "to": "2025-04-14T01:00:00",
            },
            headers=auth_headers,
        )
    assert resp.status_code == 200, f"{tf}: {resp.text}"
    assert resp.json()["timeframe"] == tf


def test_candles_d1_uses_native_fetch():
    """D1 hits Dukascopy at the native daily interval — one call returns
    the daily bars instead of pulling hundreds of thousands of M1 bars
    and aggregating them locally."""
    from datetime import datetime, timezone
    from unittest.mock import patch as _patch
    import pandas as pd

    from backend import dukascopy_service as ds

    # Three native daily bars — what Dukascopy itself would return.
    idx = pd.date_range("2025-04-14", periods=3, freq="1D", tz="UTC")
    daily = pd.DataFrame(
        {
            "open":   [100.0, 105.0, 110.0],
            "high":   [108.0, 112.0, 118.0],
            "low":    [ 98.0, 103.0, 107.0],
            "close":  [105.0, 110.0, 115.0],
            "volume": [  1.0,   2.0,   3.0],
        },
        index=idx,
    )

    ds.clear_cache()
    with _patch.object(ds, "fetch_native", return_value=daily) as native_mock:
        d1 = ds.get_candles(
            "XAUUSD", "D1",
            datetime(2025, 4, 14, tzinfo=timezone.utc),
            datetime(2025, 4, 17, tzinfo=timezone.utc),
        )
    ds.clear_cache()

    assert len(d1) == 3
    assert native_mock.call_count == 1
    # OHLC pass through unchanged from Dukascopy.
    assert d1.iloc[0]["open"] == 100.0
    assert d1.iloc[1]["close"] == 110.0


def test_candles_h1_h4_use_native_fetch():
    """H1 and H4 also fetch natively (same path as everything else now)."""
    from datetime import datetime, timezone
    from unittest.mock import patch as _patch
    import pandas as pd

    from backend import dukascopy_service as ds

    bars = pd.DataFrame(
        {"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0], "volume": [1.0]},
        index=pd.DatetimeIndex(["2025-04-14 00:00"], tz="UTC"),
    )

    for tf in ("H1", "H4"):
        ds.clear_cache()
        with _patch.object(ds, "fetch_native", return_value=bars) as native_mock:
            ds.get_candles(
                "XAUUSD", tf,
                datetime(2025, 4, 14, tzinfo=timezone.utc),
                datetime(2025, 4, 14, 23, 59, tzinfo=timezone.utc),
            )
        assert native_mock.call_count == 1, tf
    ds.clear_cache()


def test_candles_m_series_use_native_fetch():
    """All TFs (including M1/M5/M15) now fetch directly at the native
    interval — no more M1 → resample funnel for any timeframe."""
    from datetime import datetime, timezone
    from unittest.mock import patch as _patch
    import pandas as pd

    from backend import dukascopy_service as ds

    bars = pd.DataFrame(
        {"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0], "volume": [1.0]},
        index=pd.DatetimeIndex(["2025-04-14 00:00"], tz="UTC"),
    )

    for tf in ("M1", "M5", "M15"):
        ds.clear_cache()
        with _patch.object(ds, "fetch_native", return_value=bars) as native_mock:
            ds.get_candles(
                "XAUUSD", tf,
                datetime(2025, 4, 14, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 4, 14, 0, 59, tzinfo=timezone.utc),
            )
        assert native_mock.call_count == 1, tf
        # call passes the requested TF through to Dukascopy directly
        assert native_mock.call_args.args[1] == tf, tf
    ds.clear_cache()


def test_candles_native_cache_dedups_repeat_request():
    """Same coarse-TF window twice → one Dukascopy call, second hits cache."""
    from datetime import datetime, timezone
    from unittest.mock import patch as _patch
    import pandas as pd

    from backend import dukascopy_service as ds

    bars = pd.DataFrame(
        {"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0], "volume": [1.0]},
        index=pd.DatetimeIndex(["2025-04-14"], tz="UTC"),
    )

    ds.clear_cache()
    with _patch.object(ds, "fetch_native", return_value=bars) as native_mock:
        for _ in range(3):
            ds.get_candles(
                "XAUUSD", "D1",
                datetime(2025, 4, 14, tzinfo=timezone.utc),
                datetime(2025, 4, 17, tzinfo=timezone.utc),
            )
    ds.clear_cache()
    assert native_mock.call_count == 1


def test_candles_inverted_range(client, auth_headers):
    resp = client.get(
        "/api/simulator/candles",
        params={
            "symbol": "XAUUSD",
            "timeframe": "M15",
            "from": "2025-04-14T10:00:00",
            "to": "2025-04-14T08:00:00",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 400


def test_candles_empty_window_returns_empty_list(client, auth_headers):
    """No data on disk → empty candle array, not a 500."""
    with patch("backend.routers.simulator.ds.get_candles", return_value=pd.DataFrame(
        columns=["open", "high", "low", "close", "volume"],
    )):
        resp = client.get(
            "/api/simulator/candles",
            params={
                "symbol": "XAUUSD",
                "timeframe": "M15",
                "from": "2030-01-01T00:00:00",
                "to": "2030-01-02T00:00:00",
            },
            headers=auth_headers,
        )
    assert resp.status_code == 200
    assert resp.json()["candles"] == []
