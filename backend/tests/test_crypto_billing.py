"""Tests for USDT (TRC-20) crypto payment flow and subscription auto-expiry."""
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

from backend.tests.conftest import TestSession


@pytest.fixture
def pro_user(client, auth_headers):
    """Create user with pro plan."""
    db = TestSession()
    from backend.models import User, Subscription
    user = db.query(User).filter(User.username == "trader").first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    sub.plan = "pro"
    sub.current_period_start = datetime.now(timezone.utc)
    sub.current_period_end = datetime.now(timezone.utc) + timedelta(days=365)
    db.commit()
    db.close()
    return auth_headers


VALID_TX = "a" * 64
VALID_TX_2 = "b" * 64


# ══════════════════════════════════════════════════════════════════════════════
# Crypto info endpoint
# ══════════════════════════════════════════════════════════════════════════════


class TestCryptoInfo:
    @patch("backend.config.settings.CRYPTO_WALLET_ADDRESS", "TTestWalletAddress123")
    def test_returns_wallet_info(self, client, auth_headers):
        resp = client.get("/api/crypto/info", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["wallet_address"] == "TTestWalletAddress123"
        assert data["amount"] == 129.0
        assert data["currency"] == "USDT"
        assert data["network"] == "TRC-20"

    @patch("backend.config.settings.CRYPTO_WALLET_ADDRESS", "")
    def test_not_configured(self, client, auth_headers):
        resp = client.get("/api/crypto/info", headers=auth_headers)
        assert resp.status_code == 503

    @patch("backend.config.settings.CRYPTO_WALLET_ADDRESS", "TTestWalletAddress123")
    @pytest.mark.parametrize("period,amount,days", [
        ("month", 15.0, 30),
        ("6mo", 79.0, 182),
        ("12mo", 129.0, 365),
    ])
    def test_info_per_period(self, client, auth_headers, period, amount, days):
        resp = client.get(f"/api/crypto/info?period={period}", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["amount"] == amount
        assert data["duration_days"] == days
        assert data["period"] == period
        # Full catalogue is always returned so the UI can show every period's price.
        assert set(data["plans"].keys()) == {"month", "6mo", "12mo"}

    @patch("backend.config.settings.CRYPTO_WALLET_ADDRESS", "TTestWalletAddress123")
    def test_info_invalid_period(self, client, auth_headers):
        resp = client.get("/api/crypto/info?period=lifetime", headers=auth_headers)
        assert resp.status_code == 400


# ══════════════════════════════════════════════════════════════════════════════
# Submit payment
# ══════════════════════════════════════════════════════════════════════════════


class TestSubmitPayment:
    @patch("backend.routers.crypto_billing._notify_admin")
    def test_submit_valid_tx(self, mock_notify, client, auth_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "pending"
        assert "id" in data

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_duplicate_tx_rejected(self, mock_notify, client, auth_headers):
        client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        assert resp.status_code == 409

    def test_invalid_tx_hash_short(self, client, auth_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": "abc123"}, headers=auth_headers)
        assert resp.status_code == 400

    def test_invalid_tx_hash_not_hex(self, client, auth_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": "g" * 64}, headers=auth_headers)
        assert resp.status_code == 400

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_rate_limit(self, mock_notify, client, auth_headers):
        for i in range(3):
            tx = f"{i:064x}"
            resp = client.post("/api/crypto/submit", json={"tx_hash": tx}, headers=auth_headers)
            assert resp.status_code == 200
        resp = client.post("/api/crypto/submit", json={"tx_hash": "f" * 64}, headers=auth_headers)
        assert resp.status_code == 429

    @patch("backend.routers.crypto_billing._notify_admin")
    @pytest.mark.parametrize("period,amount,days", [
        ("month", 15.0, 30),
        ("6mo", 79.0, 182),
        ("12mo", 129.0, 365),
    ])
    def test_submit_records_requested_period(self, mock_notify, client, auth_headers, period, amount, days):
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX, "period": period}, headers=auth_headers)
        assert resp.status_code == 200
        db = TestSession()
        from backend.models import CryptoPayment
        p = db.query(CryptoPayment).filter(CryptoPayment.tx_hash == VALID_TX).first()
        assert p.amount == amount
        assert p.plan_duration_days == days
        assert p.plan == "pro"
        db.close()

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_submit_defaults_to_annual(self, mock_notify, client, auth_headers):
        # No period ⇒ backward-compatible annual plan.
        client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        db = TestSession()
        from backend.models import CryptoPayment
        p = db.query(CryptoPayment).filter(CryptoPayment.tx_hash == VALID_TX).first()
        assert p.amount == 129.0
        assert p.plan_duration_days == 365
        db.close()

    def test_submit_invalid_period(self, client, auth_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX, "period": "lifetime"}, headers=auth_headers)
        assert resp.status_code == 400


# ══════════════════════════════════════════════════════════════════════════════
# My payments
# ══════════════════════════════════════════════════════════════════════════════


class TestMyPayments:
    @patch("backend.routers.crypto_billing._notify_admin")
    def test_returns_payments(self, mock_notify, client, auth_headers):
        client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        resp = client.get("/api/crypto/my-payments", headers=auth_headers)
        assert resp.status_code == 200
        payments = resp.json()
        assert len(payments) == 1
        assert payments[0]["tx_hash"] == VALID_TX
        assert payments[0]["status"] == "pending"

    def test_empty_when_no_payments(self, client, auth_headers):
        resp = client.get("/api/crypto/my-payments", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []


# ══════════════════════════════════════════════════════════════════════════════
# Admin confirm / reject
# ══════════════════════════════════════════════════════════════════════════════


class TestAdminConfirm:
    @patch("backend.routers.crypto_billing._notify_admin")
    def test_confirm_activates_pro(self, mock_notify, client, auth_headers, admin_headers):
        # Submit as user via direct DB insert to avoid cookie conflict
        db = TestSession()
        from backend.models import CryptoPayment, User
        user = db.query(User).filter(User.username == "trader").first()
        user_id = user.id
        payment = CryptoPayment(user_id=user_id, amount=129.0, currency="USDT", network="TRC-20",
                                tx_hash=VALID_TX, plan="pro", plan_duration_days=365)
        db.add(payment)
        db.commit()
        payment_id = payment.id
        db.close()

        # Admin confirms
        resp = client.post(f"/api/crypto/admin/{payment_id}/confirm", headers=admin_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "confirmed"
        assert data["plan"] == "pro"

        # Check subscription updated
        db = TestSession()
        from backend.models import Subscription
        sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
        assert sub.plan == "pro"
        assert sub.status == "active"
        end = sub.current_period_end
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        assert end > datetime.now(timezone.utc)
        db.close()

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_confirm_sets_duration(self, mock_notify, client, admin_headers):
        db = TestSession()
        from backend.models import CryptoPayment, User
        user = db.query(User).filter(User.username == "admin").first()
        user_id = user.id
        payment = CryptoPayment(user_id=user_id, amount=129.0, currency="USDT", network="TRC-20",
                                tx_hash=VALID_TX, plan="pro", plan_duration_days=365)
        db.add(payment)
        db.commit()
        payment_id = payment.id
        db.close()

        before = datetime.now(timezone.utc)
        client.post(f"/api/crypto/admin/{payment_id}/confirm", headers=admin_headers)

        db = TestSession()
        from backend.models import Subscription
        sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
        expected_end = before + timedelta(days=365)
        assert abs((sub.current_period_end.replace(tzinfo=timezone.utc) - expected_end).total_seconds()) < 10
        db.close()

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_confirm_uses_requested_duration(self, mock_notify, client, admin_headers):
        """A 6-month payment must activate the subscription for ~182 days, not the annual default."""
        db = TestSession()
        from backend.models import CryptoPayment, User
        user = db.query(User).filter(User.username == "admin").first()
        user_id = user.id
        payment = CryptoPayment(user_id=user_id, amount=79.0, currency="USDT", network="TRC-20",
                                tx_hash=VALID_TX, plan="pro", plan_duration_days=182)
        db.add(payment)
        db.commit()
        payment_id = payment.id
        db.close()

        before = datetime.now(timezone.utc)
        client.post(f"/api/crypto/admin/{payment_id}/confirm", headers=admin_headers)

        db = TestSession()
        from backend.models import Subscription
        sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
        expected_end = before + timedelta(days=182)
        assert abs((sub.current_period_end.replace(tzinfo=timezone.utc) - expected_end).total_seconds()) < 10
        db.close()

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_double_confirm_fails(self, mock_notify, client, auth_headers, admin_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        payment_id = resp.json()["id"]

        client.post(f"/api/crypto/admin/{payment_id}/confirm", headers=admin_headers)
        resp = client.post(f"/api/crypto/admin/{payment_id}/confirm", headers=admin_headers)
        assert resp.status_code == 400

    def test_confirm_nonexistent(self, client, admin_headers):
        resp = client.post("/api/crypto/admin/99999/confirm", headers=admin_headers)
        assert resp.status_code == 404

    def test_non_admin_cannot_confirm(self, client, auth_headers):
        resp = client.post("/api/crypto/admin/1/confirm", headers=auth_headers)
        assert resp.status_code == 403


class TestAdminReject:
    @patch("backend.routers.crypto_billing._notify_admin")
    def test_reject_with_note(self, mock_notify, client, auth_headers, admin_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        payment_id = resp.json()["id"]

        resp = client.post(f"/api/crypto/admin/{payment_id}/reject", json={"note": "Fake TX"}, headers=admin_headers)
        assert resp.status_code == 200
        assert resp.json()["status"] == "rejected"

        # Check payment status
        db = TestSession()
        from backend.models import CryptoPayment
        p = db.query(CryptoPayment).filter(CryptoPayment.id == payment_id).first()
        assert p.status == "rejected"
        assert p.admin_note == "Fake TX"
        db.close()

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_reject_does_not_change_plan(self, mock_notify, client, auth_headers, admin_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        payment_id = resp.json()["id"]

        client.post(f"/api/crypto/admin/{payment_id}/reject", json={"note": "Bad"}, headers=admin_headers)

        # Plan should still be pro (from fixture), not changed
        db = TestSession()
        from backend.models import Subscription, User
        user = db.query(User).filter(User.username == "trader").first()
        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        assert sub.plan == "pro"  # unchanged
        db.close()


class TestAdminPending:
    @patch("backend.routers.crypto_billing._notify_admin")
    def test_list_pending(self, mock_notify, client, admin_headers):
        db = TestSession()
        from backend.models import CryptoPayment, User
        user = db.query(User).filter(User.username == "admin").first()
        payment = CryptoPayment(user_id=user.id, amount=129.0, currency="USDT", network="TRC-20",
                                tx_hash=VALID_TX, plan="pro", plan_duration_days=365)
        db.add(payment)
        db.commit()
        db.close()

        resp = client.get("/api/crypto/admin/pending", headers=admin_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["tx_hash"] == VALID_TX

    @patch("backend.routers.crypto_billing._notify_admin")
    def test_confirmed_not_in_pending(self, mock_notify, client, auth_headers, admin_headers):
        resp = client.post("/api/crypto/submit", json={"tx_hash": VALID_TX}, headers=auth_headers)
        payment_id = resp.json()["id"]
        client.post(f"/api/crypto/admin/{payment_id}/confirm", headers=admin_headers)

        resp = client.get("/api/crypto/admin/pending", headers=admin_headers)
        assert resp.json() == []

    def test_non_admin_forbidden(self, client, auth_headers):
        resp = client.get("/api/crypto/admin/pending", headers=auth_headers)
        assert resp.status_code == 403


# ══════════════════════════════════════════════════════════════════════════════
# Subscription auto-expiry
# ══════════════════════════════════════════════════════════════════════════════


class TestSubscriptionAutoExpiry:
    def test_expired_plan_reverts_to_free(self, client, auth_headers):
        db = TestSession()
        from backend.models import User, Subscription
        user = db.query(User).filter(User.username == "trader").first()
        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        sub.plan = "pro"
        sub.current_period_end = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
        db.close()

        resp = client.get("/api/subscription/", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["plan"] == "free"
        assert resp.json()["status"] == "expired"

    def test_active_plan_stays(self, client, auth_headers):
        db = TestSession()
        from backend.models import User, Subscription
        user = db.query(User).filter(User.username == "trader").first()
        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        sub.plan = "pro"
        sub.current_period_end = datetime.now(timezone.utc) + timedelta(days=30)
        db.commit()
        db.close()

        resp = client.get("/api/subscription/", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["plan"] == "pro"

    def test_no_end_date_stays(self, client, auth_headers):
        """Pro plan with no period_end (e.g. Stripe recurring) should stay active."""
        db = TestSession()
        from backend.models import User, Subscription
        user = db.query(User).filter(User.username == "trader").first()
        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        sub.plan = "pro"
        sub.current_period_end = None
        db.commit()
        db.close()

        resp = client.get("/api/subscription/", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["plan"] == "pro"

    def test_free_plan_not_affected(self, client, auth_headers):
        resp = client.get("/api/subscription/", headers=auth_headers)
        # Default is pro from conftest, but let's set to free
        db = TestSession()
        from backend.models import User, Subscription
        user = db.query(User).filter(User.username == "trader").first()
        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        sub.plan = "free"
        sub.current_period_end = datetime.now(timezone.utc) - timedelta(days=30)
        db.commit()
        db.close()

        resp = client.get("/api/subscription/", headers=auth_headers)
        assert resp.json()["plan"] == "free"
