"""Locks in the fix for the Stripe API 2025-04-30+ payload shape, where
``current_period_start`` / ``current_period_end`` moved off the top-level
Subscription onto each SubscriptionItem. Without this, the webhook silently
wrote NULL into ``current_period_*`` and admin saw blank period dates after a
successful checkout.
"""
from unittest.mock import patch

from backend.routers.stripe_billing import _extract_subscription_period


def test_period_from_item_level_basil_and_newer():
    sd = {
        "items": {"data": [{
            "current_period_start": 1700000000,
            "current_period_end": 1702592000,
        }]},
        "start_date": 1699000000,
    }
    assert _extract_subscription_period(sd) == (1700000000, 1702592000)


def test_period_falls_back_to_top_level_legacy_api():
    sd = {
        "items": {"data": [{}]},
        "current_period_start": 1700000000,
        "current_period_end": 1702592000,
    }
    assert _extract_subscription_period(sd) == (1700000000, 1702592000)


def test_period_falls_back_to_start_date_when_only_start_missing():
    sd = {
        "items": {"data": [{"current_period_end": 1702592000}]},
        "start_date": 1699000000,
    }
    assert _extract_subscription_period(sd) == (1699000000, 1702592000)


def test_period_falls_back_to_invoice_lines_when_end_missing():
    sd = {
        "items": {"data": [{}]},
        "latest_invoice": "in_TEST",
    }
    fake_invoice = type("FakeInv", (), {})()
    fake_invoice.to_dict = lambda: {
        "lines": {"data": [{"period": {"start": 1699000000, "end": 1702592000}}]}
    }
    with patch("backend.routers.stripe_billing.stripe.Invoice.retrieve", return_value=fake_invoice):
        assert _extract_subscription_period(sd) == (1699000000, 1702592000)


def test_period_returns_none_when_nothing_resolves():
    assert _extract_subscription_period({"items": {"data": [{}]}}) == (None, None)
