"""fx_rates: the shared FX cache behind /api/exchange-rates and the server-side
analytics conversion. conftest's autouse ``fx_test_rates`` pins the cache
(USD 1, EUR 0.9, GBP 0.8, CNY 7.0) and blocks the network; the refresh tests
below re-open the cache on purpose with a fake provider."""
import pytest

from backend import fx_rates


def test_factor_converts_through_usd(fx_test_rates):
    assert fx_rates.factor("USD", "CNY", fx_test_rates) == pytest.approx(7.0)
    assert fx_rates.factor("CNY", "USD", fx_test_rates) == pytest.approx(1 / 7.0)
    assert fx_rates.factor("EUR", "CNY", fx_test_rates) == pytest.approx(7.0 / 0.9)
    assert fx_rates.factor("CNY", "CNY", fx_test_rates) == 1.0


def test_stablecoins_unknown_and_missing_codes_convert_as_usd(fx_test_rates):
    for src in ("USDT", "USDC", "BUSD", "FDUSD", "XYZ", None, ""):
        assert fx_rates.factor(src, "CNY", fx_test_rates) == pytest.approx(7.0), src
    assert fx_rates.factor("cny", "usd", fx_test_rates) == pytest.approx(1 / 7.0)


def _open_cache(monkeypatch, fetch):
    """Make the pinned cache stale and swap in a fake provider."""
    monkeypatch.setattr(fx_rates, "_fetched_at", 0.0)
    monkeypatch.setattr(fx_rates, "_last_attempt", 0.0)
    monkeypatch.setattr(fx_rates, "_fetch", fetch)


def test_refresh_keeps_every_provider_rate(monkeypatch):
    _open_cache(monkeypatch, lambda: {"USD": 1.0, "EUR": 0.93, "CNY": 7.31, "JPY": 151.2})
    rates = fx_rates.get_rates()
    assert rates["CNY"] == 7.31
    assert rates["JPY"] == 151.2                            # no longer trimmed to 3 codes
    assert rates["GBP"] == fx_rates.FALLBACK_RATES["GBP"]   # a code the provider omitted
    assert rates["USD"] == 1.0


def test_failed_refresh_keeps_cache_and_cools_down(monkeypatch):
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError("provider down")

    before = dict(fx_rates.get_rates())
    _open_cache(monkeypatch, boom)
    assert fx_rates.get_rates() == before
    assert fx_rates.get_rates() == before    # second call falls inside the 5-min cooldown
    assert len(calls) == 1


def test_fresh_cache_never_calls_the_provider(monkeypatch):
    calls = []
    monkeypatch.setattr(fx_rates, "_fetch", lambda: calls.append(1))
    fx_rates.get_rates()
    assert calls == []


def test_exchange_rates_endpoint_serves_the_cache(client, fx_test_rates):
    resp = client.get("/api/exchange-rates")
    assert resp.status_code == 200
    assert resp.json() == fx_test_rates
