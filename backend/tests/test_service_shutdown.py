"""Service shutdown (2026-11-30): new purchases are refused server-side.

conftest switches PURCHASES_ENABLED on for the billing suites; here it is
switched back off to the production value.
"""
import pytest

from backend.config import settings

VALID_TX = "c" * 64


@pytest.fixture
def purchases_closed(monkeypatch):
    monkeypatch.setattr(settings, "PURCHASES_ENABLED", False)


def test_purchases_closed_by_default():
    # The real default (not the conftest override) is what prod runs.
    from backend.config import Settings
    assert Settings.model_fields["PURCHASES_ENABLED"].default is False


def test_stripe_checkout_refused(client, auth_headers, purchases_closed):
    resp = client.post("/api/billing/checkout", json={"plan": "pro"}, headers=auth_headers)
    assert resp.status_code == 403
    assert resp.json()["detail"] == "purchases_disabled"


def test_crypto_submit_refused(client, auth_headers, purchases_closed, monkeypatch):
    monkeypatch.setattr(settings, "CRYPTO_WALLET_ADDRESS", "TTestWallet")
    resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
    assert resp.status_code == 403
    assert resp.json()["detail"] == "purchases_disabled"

    from backend.models import CryptoPayment
    from backend.tests.conftest import TestSession
    db = TestSession()
    try:
        assert db.query(CryptoPayment).count() == 0
    finally:
        db.close()


def test_crypto_info_hides_wallet(client, auth_headers, purchases_closed, monkeypatch):
    monkeypatch.setattr(settings, "CRYPTO_WALLET_ADDRESS", "TTestWallet")
    resp = client.get("/api/crypto/info", headers=auth_headers)
    assert resp.status_code == 403
    assert "TTestWallet" not in resp.text


def test_flag_on_reaches_normal_validation(client, auth_headers):
    # PURCHASES_ENABLED=True (conftest): the guard steps aside and the
    # endpoint's own validation answers.
    resp = client.post("/api/billing/checkout", json={"plan": "nope"}, headers=auth_headers)
    assert resp.status_code == 400
