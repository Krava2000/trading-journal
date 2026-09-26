"""The pickable-currency registry and the Settings endpoint that uses it."""
import pytest

from backend import currencies


def test_registry_offers_cny_with_the_yuan_sign():
    assert currencies.SUPPORTED == ("USD", "EUR", "GBP", "CNY")
    assert currencies.symbol("CNY") == "¥"
    assert currencies.symbol("USD") == "$"
    assert currencies.symbol("CHF") == "CHF"     # unknown code → the code itself, never "$"
    assert currencies.symbol(None) == "$"


def test_effective_currency_is_trade_then_account_then_usd():
    assert currencies.effective_currency("USD", "CNY") == "USD"
    assert currencies.effective_currency(None, "CNY") == "CNY"
    assert currencies.effective_currency("", "CNY") == "CNY"
    assert currencies.effective_currency(None, None) == "USD"


def test_normalize_display_falls_back_to_usd():
    assert currencies.normalize_display("CNY") == "CNY"
    assert currencies.normalize_display(None) == "USD"
    assert currencies.normalize_display("RUB") == "USD"


def test_settings_accept_cny(client, auth_headers):
    r = client.patch("/api/auth/me", json={"base_currency": "CNY"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["base_currency"] == "CNY"
    assert client.get("/api/auth/me", headers=auth_headers).json()["base_currency"] == "CNY"


@pytest.mark.parametrize("junk", ["XYZ", "cny", "RUB", ""])
def test_settings_reject_unsupported_currency(client, auth_headers, junk):
    r = client.patch("/api/auth/me", json={"base_currency": junk}, headers=auth_headers)
    assert r.status_code == 400
