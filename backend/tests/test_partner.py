"""Tests for the partner / referral program.

Покрытие:
- Admin: toggle is_partner, генерация referral_code, защита демо.
- Auth: захват ref_code на регистрации, self-referral, неактивный партнёр.
- Webhook: invoice.paid начисляет, дедуп по charge_id, charge.refunded отменяет.
- Endpoints: /partner/me lazy-promotion, /partner/payouts (баланс, double-pending),
  admin mark-paid (списание комиссий, недостаточный баланс).
- Security: 403 не-партнёру, masked email рефералов.
"""
import sys
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

if "MetaTrader5" not in sys.modules:
    sys.modules["MetaTrader5"] = MagicMock()

from backend.models import User, Subscription, PartnerCommission, PartnerPayout
from backend.tests.conftest import TestSession


# ─── Хелперы ────────────────────────────────────────────────────────────────

def _make_partner(username: str, *, commission: float = 30.0, code: str = "TESTCODE") -> int:
    """Создать юзера-партнёра напрямую в DB и вернуть его id."""
    db = TestSession()
    try:
        from backend.auth import hash_password
        u = User(
            email=f"{username}@test.com",
            username=username,
            hashed_password=hash_password("partner1234"),
            is_partner=True,
            is_active=True,
            is_verified=True,
            referral_code=code,
            commission_percent=commission,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        db.add(Subscription(user_id=u.id, plan="free", status="active"))
        db.commit()
        return u.id
    finally:
        db.close()


def _login(client, username: str, password: str = "partner1234") -> dict:
    """Логин + чистка cookies, чтобы не интерферить с предыдущей сессией."""
    client.cookies.clear()
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": f"Bearer {resp.cookies['access_token']}"}
    client.cookies.clear()  # cookie перебивает Bearer в get_current_user
    return headers


def _create_commission(
    partner_id: int,
    referral_id: int,
    *,
    amount: float = 100.0,
    percent: float = 30.0,
    status: str = "pending",
    approve_at: datetime | None = None,
    charge_id: str | None = None,
) -> int:
    db = TestSession()
    try:
        commission = round(amount * percent / 100.0, 2)
        c = PartnerCommission(
            partner_user_id=partner_id,
            referral_user_id=referral_id,
            stripe_charge_id=charge_id or f"ch_test_{partner_id}_{referral_id}_{datetime.now().timestamp()}",
            payment_type="stripe",
            amount_paid=amount,
            commission_amount=commission,
            commission_percent_snapshot=percent,
            status=status,
            approve_at=approve_at or (datetime.now(timezone.utc) + timedelta(days=14)),
        )
        db.add(c)
        db.commit()
        db.refresh(c)
        return c.id
    finally:
        db.close()


# ─── Admin: toggle is_partner + referral_code ──────────────────────────────

def test_admin_make_partner_generates_referral_code(client, admin_headers, auth_headers):
    """При установке is_partner=True у юзера без кода — код генерируется."""
    db = TestSession()
    user_id = db.query(User).filter(User.username == "trader").first().id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/users/{user_id}", json={"is_partner": True}, headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_partner"] is True
    assert data["referral_code"] is not None
    assert len(data["referral_code"]) >= 8


def test_admin_make_partner_reuses_existing_code(client, admin_headers, auth_headers):
    """Повторное переключение is_partner=False/True не меняет существующий код."""
    db = TestSession()
    user_id = db.query(User).filter(User.username == "trader").first().id
    db.close()

    client.cookies.clear()
    r1 = client.patch(f"/api/admin/users/{user_id}", json={"is_partner": True}, headers=admin_headers)
    code = r1.json()["referral_code"]

    client.patch(f"/api/admin/users/{user_id}", json={"is_partner": False}, headers=admin_headers)
    r3 = client.patch(f"/api/admin/users/{user_id}", json={"is_partner": True}, headers=admin_headers)
    assert r3.json()["referral_code"] == code


def test_admin_set_commission_percent(client, admin_headers, auth_headers):
    db = TestSession()
    user_id = db.query(User).filter(User.username == "trader").first().id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/users/{user_id}", json={"is_partner": True, "commission_percent": 25.5}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["commission_percent"] == 25.5


def test_admin_cannot_make_demo_partner(client, admin_headers):
    """Демо-юзер не может стать партнёром."""
    db = TestSession()
    from backend.auth import hash_password
    demo = User(
        email="demo@test.com",
        username="demo",
        hashed_password=hash_password("demo1234"),
        is_active=True,
    )
    db.add(demo)
    db.commit()
    demo_id = demo.id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/users/{demo_id}", json={"is_partner": True}, headers=admin_headers)
    assert resp.status_code == 400
    assert "demo" in resp.json()["detail"].lower()


# ─── Auth: захват ref_code на регистрации ──────────────────────────────────

def test_register_with_valid_referral_code_links_referrer(client):
    partner_id = _make_partner("partner1", code="VALIDCOD")
    resp = client.post("/api/auth/register", json={
        "email": "newbie@test.com",
        "username": "newbie",
        "password": "newbie1234",
        "referral_code": "VALIDCOD",
    })
    assert resp.status_code == 201

    db = TestSession()
    new_user = db.query(User).filter(User.username == "newbie").first()
    assert new_user.referrer_id == partner_id
    db.close()


def test_register_with_invalid_referral_code_succeeds_without_referrer(client):
    """Невалидный код игнорируется, регистрация проходит."""
    resp = client.post("/api/auth/register", json={
        "email": "noref@test.com",
        "username": "noref",
        "password": "noref1234",
        "referral_code": "BADCODE9",
    })
    assert resp.status_code == 201

    db = TestSession()
    user = db.query(User).filter(User.username == "noref").first()
    assert user.referrer_id is None
    db.close()


def test_resolve_referrer_blocks_self_referral_by_email():
    """`_resolve_referrer` возвращает None если новый email совпадает с email
    партнёра, даже при валидном коде. Тестируем хелпер напрямую — endpoint
    register раньше упирается в email-uniqueness check."""
    from backend.routers.auth import _resolve_referrer

    _make_partner("selfp", code="SELFCODE")
    db = TestSession()
    try:
        partner = db.query(User).filter(User.username == "selfp").first()
        # Тот же email → должен вернуть None
        assert _resolve_referrer(db, "SELFCODE", partner.email) is None
        # Другой email → возвращает partner.id
        assert _resolve_referrer(db, "SELFCODE", "different@test.com") == partner.id
        # Email с другим регистром тоже блокируется (case-insensitive)
        assert _resolve_referrer(db, "SELFCODE", partner.email.upper()) is None
    finally:
        db.close()


def test_register_with_inactive_partner_code_ignores_it(client):
    """Если партнёр is_active=False, код игнорируется."""
    partner_id = _make_partner("inactivep", code="INACTIVE")
    db = TestSession()
    db.query(User).filter(User.id == partner_id).update({"is_active": False})
    db.commit()
    db.close()

    resp = client.post("/api/auth/register", json={
        "email": "noact@test.com",
        "username": "noact",
        "password": "noact1234",
        "referral_code": "INACTIVE",
    })
    assert resp.status_code == 201
    db = TestSession()
    user = db.query(User).filter(User.username == "noact").first()
    assert user.referrer_id is None
    db.close()


def test_register_referral_code_from_cookie(client):
    """Код в cookie ref_code тоже работает."""
    _make_partner("cookiep", code="COOKIECD")
    client.cookies.set("ref_code", "COOKIECD")
    resp = client.post("/api/auth/register", json={
        "email": "fromcookie@test.com",
        "username": "fromcookie",
        "password": "fromck1234",
    })
    assert resp.status_code == 201
    db = TestSession()
    user = db.query(User).filter(User.username == "fromcookie").first()
    partner = db.query(User).filter(User.username == "cookiep").first()
    assert user.referrer_id == partner.id
    db.close()


# ─── Webhook: invoice.paid ─────────────────────────────────────────────────

def test_invoice_paid_creates_pending_commission(client):
    """invoice.paid → создаётся PartnerCommission(status='pending', approve_at=+14d)."""
    partner_id = _make_partner("whpartner", commission=20.0, code="WHCODE12")

    # Реферал с stripe_customer_id
    db = TestSession()
    from backend.auth import hash_password
    referral = User(
        email="whref@test.com",
        username="whref",
        hashed_password=hash_password("whref1234"),
        referrer_id=partner_id,
        stripe_customer_id="cus_test_whref",
    )
    db.add(referral)
    db.commit()
    referral_id = referral.id
    db.close()

    # Симулируем _handle_invoice_paid напрямую — webhook signature мокать утомительно
    from backend.routers.stripe_billing import _handle_invoice_paid
    db = TestSession()
    invoice = {
        "customer": "cus_test_whref",
        "charge": "ch_test_whpaid_1",
        "amount_paid": 12900,  # $129.00
    }
    _handle_invoice_paid(invoice, db)
    db.close()

    db = TestSession()
    rows = db.query(PartnerCommission).filter(PartnerCommission.partner_user_id == partner_id).all()
    assert len(rows) == 1
    c = rows[0]
    assert c.status == "pending"
    assert c.amount_paid == 129.0
    assert c.commission_amount == 25.80  # 20%
    assert c.commission_percent_snapshot == 20.0
    assert c.referral_user_id == referral_id
    # approve_at ≈ now + 14 days. SQLite возвращает naive datetime — нормализуем.
    approve = c.approve_at if c.approve_at.tzinfo else c.approve_at.replace(tzinfo=timezone.utc)
    delta = approve - datetime.now(timezone.utc)
    assert timedelta(days=13) < delta < timedelta(days=15)
    db.close()


def test_invoice_paid_resolves_charge_from_payment_intent(client):
    """Когда invoice не содержит `charge`, разворачиваем `payment_intent`
    в `latest_charge` через Stripe API. Это критично для последующего
    матча `charge.refunded` (который всегда приходит с charge.id)."""
    partner_id = _make_partner("pifb", code="PIFBCODE")
    db = TestSession()
    from backend.auth import hash_password
    referral = User(
        email="piref@test.com",
        username="piref",
        hashed_password=hash_password("any12345"),
        referrer_id=partner_id,
        stripe_customer_id="cus_pifb",
    )
    db.add(referral)
    db.commit()
    db.close()

    # Invoice без charge, только payment_intent
    invoice = {"customer": "cus_pifb", "payment_intent": "pi_test_123", "amount_paid": 5000}

    # Мокаем Stripe API — возвращаем PaymentIntent с latest_charge
    fake_intent = MagicMock()
    fake_intent.latest_charge = "ch_resolved_from_pi"
    fake_intent.to_dict.return_value = {"latest_charge": "ch_resolved_from_pi"}

    from backend.routers.stripe_billing import _handle_invoice_paid
    with patch("backend.routers.stripe_billing.stripe.PaymentIntent.retrieve", return_value=fake_intent):
        db = TestSession()
        _handle_invoice_paid(invoice, db)
        db.close()

    db = TestSession()
    rows = db.query(PartnerCommission).filter(PartnerCommission.partner_user_id == partner_id).all()
    assert len(rows) == 1
    assert rows[0].stripe_charge_id == "ch_resolved_from_pi"
    db.close()


def test_invoice_paid_skips_when_pi_resolution_fails(client):
    """Если retrieve PI падает — комиссия не создаётся, не падаем."""
    partner_id = _make_partner("pifail", code="PIFAILCD")
    db = TestSession()
    from backend.auth import hash_password
    referral = User(
        email="pfref@test.com", username="pfref",
        hashed_password=hash_password("any12345"),
        referrer_id=partner_id, stripe_customer_id="cus_pifail",
    )
    db.add(referral); db.commit(); db.close()

    invoice = {"customer": "cus_pifail", "payment_intent": "pi_broken", "amount_paid": 5000}

    from backend.routers.stripe_billing import _handle_invoice_paid
    with patch("backend.routers.stripe_billing.stripe.PaymentIntent.retrieve",
               side_effect=Exception("Stripe API down")):
        db = TestSession()
        _handle_invoice_paid(invoice, db)  # не должен падать
        db.close()

    db = TestSession()
    count = db.query(PartnerCommission).count()
    db.close()
    assert count == 0


def test_invoice_paid_dedup_by_charge_id(client):
    """Двойная доставка webhook'а с тем же charge_id создаёт ровно одну запись."""
    partner_id = _make_partner("dedupp", code="DEDUP123")
    db = TestSession()
    from backend.auth import hash_password
    referral = User(
        email="dedupref@test.com",
        username="dedupref",
        hashed_password=hash_password("dedup1234"),
        referrer_id=partner_id,
        stripe_customer_id="cus_dedup",
    )
    db.add(referral)
    db.commit()
    db.close()

    from backend.routers.stripe_billing import _handle_invoice_paid
    invoice = {"customer": "cus_dedup", "charge": "ch_dedup_1", "amount_paid": 10000}

    db = TestSession()
    _handle_invoice_paid(invoice, db)
    _handle_invoice_paid(invoice, db)
    _handle_invoice_paid(invoice, db)
    db.close()

    db = TestSession()
    count = db.query(PartnerCommission).filter(PartnerCommission.partner_user_id == partner_id).count()
    assert count == 1
    db.close()


def test_invoice_paid_skips_user_without_referrer(client):
    """Юзер без referrer_id не порождает комиссию."""
    db = TestSession()
    from backend.auth import hash_password
    u = User(
        email="noreferrer@test.com",
        username="noreferrer",
        hashed_password=hash_password("noref1234"),
        stripe_customer_id="cus_noreferrer",
    )
    db.add(u)
    db.commit()
    db.close()

    from backend.routers.stripe_billing import _handle_invoice_paid
    db = TestSession()
    _handle_invoice_paid({"customer": "cus_noreferrer", "charge": "ch_x", "amount_paid": 5000}, db)
    count = db.query(PartnerCommission).count()
    db.close()
    assert count == 0


def test_charge_refunded_cancels_pending_commission(client):
    partner_id = _make_partner("refundp", code="REFUND12")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="refundref@test.com", username="refundref",
               hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref)
    db.commit()
    ref_id = ref.id
    db.close()

    cid = _create_commission(partner_id, ref_id, charge_id="ch_to_refund")

    from backend.routers.stripe_billing import _handle_charge_refunded
    db = TestSession()
    _handle_charge_refunded({"id": "ch_to_refund"}, db)
    db.close()

    db = TestSession()
    c = db.query(PartnerCommission).filter(PartnerCommission.id == cid).first()
    assert c.status == "cancelled"
    assert c.refunded_at is not None
    db.close()


def test_charge_refunded_cancels_split_remainder(client, admin_headers):
    """Regression: when a payout split a boundary commission, refunding the
    original charge must also cancel the still-approved split remainder —
    otherwise the partner keeps withdrawable commission on a refunded charge."""
    from sqlalchemy import func
    partner_id = _make_partner("splitrf", code="SPLITRF1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="splitrfref@test.com", username="splitrfref",
               hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref); db.commit(); ref_id = ref.id
    db.close()

    # $30 approved commission on one charge; pay out $25 → split (orig $25 paid,
    # $5 remainder approved under "ch_split_rf:split:<payout>").
    _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                       status="approved", charge_id="ch_split_rf")
    db = TestSession()
    p = PartnerPayout(partner_user_id=partner_id, amount=25.0, method="usdt_trc20",
                      payout_details="TX_splitrf", status="pending")
    db.add(p); db.commit(); pid = p.id
    db.close()

    client.cookies.clear()
    r = client.patch(f"/api/admin/payouts/{pid}", json={"status": "paid"}, headers=admin_headers)
    assert r.status_code == 200, r.text

    def _available():
        s = TestSession()
        v = s.query(func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0)).filter(
            PartnerCommission.partner_user_id == partner_id,
            PartnerCommission.status == "approved",
            PartnerCommission.payout_id.is_(None),
        ).scalar()
        s.close()
        return round(float(v), 2)

    assert _available() == 5.00  # remainder exists pre-refund

    from backend.routers.stripe_billing import _handle_charge_refunded
    db = TestSession()
    _handle_charge_refunded({"id": "ch_split_rf"}, db)
    db.close()

    # Refunded charge → no withdrawable commission left.
    assert _available() == 0.00


def test_charge_refunded_split_match_is_case_sensitive(client, admin_headers):
    """SQL LIKE is case-INSENSITIVE on SQLite; the split-remainder match must not
    cancel a remainder belonging to a different-case charge id. A refund for
    'CH_CASE' must leave 'ch_case:split:N' (a different charge) untouched."""
    from sqlalchemy import func
    partner_id = _make_partner("casep", code="CASECOD1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="caseref@test.com", username="caseref",
               hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref); db.commit(); ref_id = ref.id
    db.close()

    _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                       status="approved", charge_id="ch_case")
    db = TestSession()
    p = PartnerPayout(partner_user_id=partner_id, amount=25.0, method="usdt_trc20",
                      payout_details="TX_case", status="pending")
    db.add(p); db.commit(); pid = p.id
    db.close()
    client.cookies.clear()
    r = client.patch(f"/api/admin/payouts/{pid}", json={"status": "paid"}, headers=admin_headers)
    assert r.status_code == 200, r.text

    # Refund a DIFFERENT charge whose id differs only in case.
    from backend.routers.stripe_billing import _handle_charge_refunded
    db = TestSession()
    _handle_charge_refunded({"id": "CH_CASE"}, db)
    db.close()

    db = TestSession()
    avail = db.query(func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0)).filter(
        PartnerCommission.partner_user_id == partner_id,
        PartnerCommission.status == "approved",
        PartnerCommission.payout_id.is_(None),
    ).scalar()
    db.close()
    # The lowercase remainder must survive — the uppercase refund is a different charge.
    assert round(float(avail), 2) == 5.00


def test_charge_refunded_on_paid_commission_keeps_paid_and_logs(client, caplog):
    """Refund для уже paid комиссии — статус не трогаем, но шлём admin alert."""
    partner_id = _make_partner("paidp", code="PAID1234")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="paidref@test.com", username="paidref",
               hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref)
    db.commit()
    ref_id = ref.id
    db.close()

    cid = _create_commission(partner_id, ref_id, status="paid", charge_id="ch_already_paid")

    from backend.routers.stripe_billing import _handle_charge_refunded
    with patch("backend.routers.stripe_billing._notify_admin_refund_on_paid") as notify:
        db = TestSession()
        _handle_charge_refunded({"id": "ch_already_paid"}, db)
        db.close()
        notify.assert_called_once()

    db = TestSession()
    c = db.query(PartnerCommission).filter(PartnerCommission.id == cid).first()
    assert c.status == "paid"  # не трогаем
    db.close()


# ─── /partner/me ───────────────────────────────────────────────────────────

def test_partner_me_lazy_promotes_pending(client):
    """Pending комиссия с истёкшим approve_at автоматом → approved при чтении /partner/me."""
    partner_id = _make_partner("lazyp", code="LAZYCODE")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="lref@test.com", username="lref",
               hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref)
    db.commit()
    ref_id = ref.id
    db.close()

    # approve_at в прошлом → должна промоутнуться
    past = datetime.now(timezone.utc) - timedelta(days=1)
    cid = _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                             status="pending", approve_at=past, charge_id="ch_lazy_1")

    headers = _login(client, "lazyp")
    resp = client.get("/api/partner/me", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["pending_amount"] == 0.0
    assert data["available"] == 30.0  # перешло из pending в available

    # В DB статус действительно изменился
    db = TestSession()
    c = db.query(PartnerCommission).filter(PartnerCommission.id == cid).first()
    assert c.status == "approved"
    db.close()


def test_partner_me_returns_correct_balances(client):
    partner_id = _make_partner("balp", code="BALCODE1")
    db = TestSession()
    from backend.auth import hash_password
    r = User(email="balref@test.com", username="balref",
            hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(r)
    db.commit()
    ref_id = r.id
    db.close()

    # Approved (available)
    _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                       status="approved", charge_id="ch_a1")
    # Pending (in hold)
    future = datetime.now(timezone.utc) + timedelta(days=14)
    _create_commission(partner_id, ref_id, amount=200.0, percent=30.0,
                       status="pending", approve_at=future, charge_id="ch_p1")
    # Cancelled
    _create_commission(partner_id, ref_id, amount=50.0, percent=30.0,
                       status="cancelled", charge_id="ch_c1")

    headers = _login(client, "balp")
    resp = client.get("/api/partner/me", headers=headers)
    data = resp.json()
    assert data["available"] == 30.0
    assert data["pending_amount"] == 60.0
    assert data["cancelled_amount"] == 15.0
    assert data["total_earned"] == 30.0  # approved + paid


def test_partner_me_403_for_non_partner(client, auth_headers):
    """Юзер без is_partner получает 403."""
    client.cookies.clear()
    resp = client.get("/api/partner/me", headers=auth_headers)
    assert resp.status_code == 403


# ─── /partner/payouts ──────────────────────────────────────────────────────

def test_partner_payout_request_happy_path(client):
    partner_id = _make_partner("payp", code="PAYCODE1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="payref@test.com", username="payref",
              hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref)
    db.commit()
    ref_id = ref.id
    db.close()
    _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                       status="approved", charge_id="ch_pay1")

    headers = _login(client, "payp")
    resp = client.post("/api/partner/payouts", json={
        "amount": 30.0,
        "method": "usdt_trc20",
        "payout_details": "TXX1234abcdef",
    }, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["amount"] == 30.0
    assert resp.json()["status"] == "pending"


def test_partner_payout_insufficient_balance(client):
    partner_id = _make_partner("nobalp", code="NOBALCD1")
    headers = _login(client, "nobalp")
    resp = client.post("/api/partner/payouts", json={
        "amount": 100.0,
        "method": "usdt_trc20",
        "payout_details": "TX1234567",
    }, headers=headers)
    assert resp.status_code == 400
    assert "insufficient" in resp.json()["detail"].lower()


def test_partner_payout_blocks_second_pending(client):
    partner_id = _make_partner("dpayp", code="DPAYCD12")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="dpayref@test.com", username="dpayref",
              hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref)
    db.commit()
    ref_id = ref.id
    db.close()
    _create_commission(partner_id, ref_id, amount=200.0, percent=30.0,
                       status="approved", charge_id="ch_dpay1")

    headers = _login(client, "dpayp")
    r1 = client.post("/api/partner/payouts", json={
        "amount": 20.0, "method": "usdt_trc20", "payout_details": "TX1234567"
    }, headers=headers)
    assert r1.status_code == 200

    r2 = client.post("/api/partner/payouts", json={
        "amount": 10.0, "method": "usdt_trc20", "payout_details": "TX1234567"
    }, headers=headers)
    assert r2.status_code == 400
    assert "pending" in r2.json()["detail"].lower()


def test_partner_payout_invalid_method_rejected(client):
    partner_id = _make_partner("badmp", code="BADMETHD")
    headers = _login(client, "badmp")
    resp = client.post("/api/partner/payouts", json={
        "amount": 10.0,
        "method": "card",  # был удалён из whitelist
        "payout_details": "1234 5678 9012 3456",
    }, headers=headers)
    assert resp.status_code == 422  # Pydantic regex rejects


# ─── Admin mark-paid ───────────────────────────────────────────────────────

def test_admin_mark_payout_paid_consumes_approved_commissions(client, admin_headers):
    """Mark Paid списывает approved-комиссии в FIFO до целевой суммы."""
    partner_id = _make_partner("admp", code="ADMCODE1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="admref@test.com", username="admref",
              hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref)
    db.commit()
    ref_id = ref.id
    db.close()

    c1 = _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                            status="approved", charge_id="ch_adm1")
    c2 = _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                            status="approved", charge_id="ch_adm2")

    headers = _login(client, "admp")
    pay_resp = client.post("/api/partner/payouts", json={
        "amount": 30.0, "method": "usdt_trc20", "payout_details": "TX111",
    }, headers=headers)
    payout_id = pay_resp.json()["id"]

    # Admin mark paid
    client.cookies.clear()
    resp = client.patch(f"/api/admin/payouts/{payout_id}",
                       json={"status": "paid", "admin_note": "sent"},
                       headers=admin_headers)
    assert resp.status_code == 200

    db = TestSession()
    c1_db = db.query(PartnerCommission).filter(PartnerCommission.id == c1).first()
    c2_db = db.query(PartnerCommission).filter(PartnerCommission.id == c2).first()
    # c1 (старше) должна быть выплачена, c2 — всё ещё approved
    assert c1_db.status == "paid"
    assert c1_db.payout_id == payout_id
    assert c2_db.status == "approved"
    assert c2_db.payout_id is None
    db.close()


def test_admin_mark_paid_consumes_multiple_commissions_fifo(client, admin_headers):
    """Mark Paid набирает несколько approved-комиссий до целевой суммы.
    FIFO порядок (по created_at), накопление до достижения tolerance."""
    partner_id = _make_partner("multip", code="MULTICD1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="multiref@test.com", username="multiref",
              hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref); db.commit(); ref_id = ref.id
    db.close()

    # 3 approved-комиссии по $10 каждая. Запрашиваем выплату ровно на $30
    # (= сумма всех трёх) — чистый FIFO без сплита, все три уходят в paid.
    cids = []
    for i in range(3):
        cids.append(_create_commission(
            partner_id, ref_id,
            amount=33.34, percent=30.0,  # 33.34 * 30% = 10.00
            status="approved", charge_id=f"ch_multi_{i}",
        ))

    # Запрос напрямую через DB — фронтовая валидация max=available этого не пропустит,
    # но админский путь должен корректно отработать на fractional случаях.
    db = TestSession()
    p = PartnerPayout(
        partner_user_id=partner_id, amount=30.0, method="usdt_trc20",
        payout_details="TX_multi", status="pending",
    )
    db.add(p); db.commit(); pid = p.id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/payouts/{pid}",
                       json={"status": "paid"}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    # $30 = c1+c2+c3, все три потреблены целиком
    assert resp.json()["covered_commissions"] == 3

    db = TestSession()
    paid_count = db.query(PartnerCommission).filter(
        PartnerCommission.partner_user_id == partner_id,
        PartnerCommission.status == "paid",
    ).count()
    assert paid_count == 3
    # Все комиссии привязаны к этому payout
    payout_ids = {c.payout_id for c in db.query(PartnerCommission).filter(
        PartnerCommission.partner_user_id == partner_id).all()}
    assert payout_ids == {pid}
    db.close()


def test_admin_mark_paid_splits_boundary_commission(client, admin_headers):
    """A payout amount that lands mid-commission must SPLIT the boundary
    commission: mark exactly the payout amount paid and keep the overshoot as
    approved balance. Consuming the whole boundary commission destroyed the
    partner's remaining earnings."""
    from sqlalchemy import func
    partner_id = _make_partner("splitp", code="SPLITCD1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="splitref@test.com", username="splitref",
              hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref); db.commit(); ref_id = ref.id
    db.close()

    # 3 approved commissions of $10 each ($30 total). Partner requests $25.
    for i in range(3):
        _create_commission(partner_id, ref_id, amount=33.34, percent=30.0,
                           status="approved", charge_id=f"ch_split_{i}")

    db = TestSession()
    p = PartnerPayout(partner_user_id=partner_id, amount=25.0, method="usdt_trc20",
                      payout_details="TX_split", status="pending")
    db.add(p); db.commit(); pid = p.id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/payouts/{pid}",
                       json={"status": "paid"}, headers=admin_headers)
    assert resp.status_code == 200, resp.text

    db = TestSession()
    paid_sum = db.query(func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0)).filter(
        PartnerCommission.partner_user_id == partner_id,
        PartnerCommission.status == "paid",
    ).scalar()
    approved_left = db.query(func.coalesce(func.sum(PartnerCommission.commission_amount), 0.0)).filter(
        PartnerCommission.partner_user_id == partner_id,
        PartnerCommission.status == "approved",
        PartnerCommission.payout_id.is_(None),
    ).scalar()
    db.close()
    # Exactly the payout amount is marked paid; the $5 overshoot stays approved.
    assert round(float(paid_sum), 2) == 25.00
    assert round(float(approved_left), 2) == 5.00


def test_admin_mark_paid_tolerance_close_match(client, admin_headers):
    """Tolerance 0.01: payout $10.00 покрывается комиссией $9.99 (разница ровно
    в tolerance) — берётся одна комиссия."""
    partner_id = _make_partner("tolp", code="TOLCODE1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="tolref@test.com", username="tolref",
              hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref); db.commit(); ref_id = ref.id
    db.close()

    # Одна комиссия $9.99 (создаём напрямую, обходя округление)
    db = TestSession()
    c = PartnerCommission(
        partner_user_id=partner_id, referral_user_id=ref_id,
        stripe_charge_id="ch_tol_1", payment_type="stripe",
        amount_paid=33.30, commission_amount=9.99,
        commission_percent_snapshot=30.0, status="approved",
        approve_at=datetime.now(timezone.utc),
    )
    db.add(c); db.commit()
    db.close()

    db = TestSession()
    p = PartnerPayout(
        partner_user_id=partner_id, amount=10.00, method="usdt_trc20",
        payout_details="TX_tol", status="pending",
    )
    db.add(p); db.commit(); pid = p.id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/payouts/{pid}",
                       json={"status": "paid"}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["covered_commissions"] == 1


def test_admin_mark_paid_rejects_when_balance_insufficient(client, admin_headers):
    """Если approved < запрошенной суммы — 400."""
    partner_id = _make_partner("smallp", code="SMALLCD1")
    db = TestSession()
    from backend.auth import hash_password
    ref = User(email="smallref@test.com", username="smallref",
              hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(ref)
    db.commit()
    ref_id = ref.id
    db.close()
    _create_commission(partner_id, ref_id, amount=100.0, percent=30.0,
                       status="approved", charge_id="ch_small1")

    # Создаём payout напрямую с большей суммой (через DB чтобы обойти фронтовый лимит)
    db = TestSession()
    p = PartnerPayout(
        partner_user_id=partner_id,
        amount=999.0,
        method="usdt_trc20",
        payout_details="TX_oversized",
        status="pending",
    )
    db.add(p)
    db.commit()
    pid = p.id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/payouts/{pid}",
                       json={"status": "paid"}, headers=admin_headers)
    assert resp.status_code == 400
    assert "insufficient" in resp.json()["detail"].lower()


def test_admin_reject_payout(client, admin_headers):
    partner_id = _make_partner("rejp", code="REJCODE1")
    db = TestSession()
    p = PartnerPayout(
        partner_user_id=partner_id, amount=10.0, method="usdt_trc20",
        payout_details="TX_x", status="pending",
    )
    db.add(p); db.commit(); pid = p.id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/payouts/{pid}",
                       json={"status": "rejected", "admin_note": "no funds"},
                       headers=admin_headers)
    assert resp.status_code == 200

    db = TestSession()
    p_db = db.query(PartnerPayout).filter(PartnerPayout.id == pid).first()
    assert p_db.status == "rejected"
    assert p_db.admin_note == "no funds"
    db.close()


def test_admin_cannot_mark_already_processed_payout(client, admin_headers):
    partner_id = _make_partner("twicep", code="TWICECD1")
    db = TestSession()
    p = PartnerPayout(
        partner_user_id=partner_id, amount=10.0, method="usdt_trc20",
        payout_details="TX_x", status="paid",  # уже paid
        processed_at=datetime.now(timezone.utc),
    )
    db.add(p); db.commit(); pid = p.id
    db.close()

    client.cookies.clear()
    resp = client.patch(f"/api/admin/payouts/{pid}",
                       json={"status": "rejected"}, headers=admin_headers)
    assert resp.status_code == 400


# ─── Security: /partner/* и masked email ───────────────────────────────────

def test_partner_endpoints_require_partner_flag(client, auth_headers):
    client.cookies.clear()
    for path in ["/api/partner/me", "/api/partner/referrals",
                 "/api/partner/commissions", "/api/partner/payouts"]:
        resp = client.get(path, headers=auth_headers)
        assert resp.status_code == 403, f"{path} returned {resp.status_code}"


def test_partner_referrals_email_is_masked(client):
    partner_id = _make_partner("maskp", code="MASKCD12")
    db = TestSession()
    from backend.auth import hash_password
    r = User(email="alice@gmail.com", username="alice",
            hashed_password=hash_password("any12345"), referrer_id=partner_id)
    db.add(r)
    db.commit()
    db.close()

    headers = _login(client, "maskp")
    resp = client.get("/api/partner/referrals", headers=headers)
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    masked = items[0]["masked_email"]
    assert "alice@gmail.com" not in masked
    assert masked.startswith("a")
    assert masked.endswith("@gmail.com")
    assert "***" in masked


def test_partner_only_sees_own_referrals(client):
    """Партнёр A не видит рефералов партнёра B."""
    pa_id = _make_partner("paA", code="PARTNERA")
    pb_id = _make_partner("paB", code="PARTNERB")

    db = TestSession()
    from backend.auth import hash_password
    rb = User(email="brefb@test.com", username="brefb",
             hashed_password=hash_password("any12345"), referrer_id=pb_id)
    db.add(rb)
    db.commit()
    db.close()

    headers = _login(client, "paA")
    resp = client.get("/api/partner/referrals", headers=headers)
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 0  # у paA нет рефералов


def test_partner_only_sees_own_commissions(client):
    pa_id = _make_partner("pcA", code="PCOMMA12")
    pb_id = _make_partner("pcB", code="PCOMMB12")

    db = TestSession()
    from backend.auth import hash_password
    rb = User(email="cb@test.com", username="cb",
             hashed_password=hash_password("any12345"), referrer_id=pb_id)
    db.add(rb)
    db.commit()
    rb_id = rb.id
    db.close()
    _create_commission(pb_id, rb_id, charge_id="ch_pcb")

    headers = _login(client, "pcA")
    resp = client.get("/api/partner/commissions", headers=headers)
    items = resp.json()["items"]
    assert len(items) == 0


def test_partner_lookup_endpoint_removed(client):
    """Старый публичный endpoint /partner/lookup/{code} должен быть удалён."""
    _make_partner("lookp", code="LOOKCD12")
    resp = client.get("/api/partner/lookup/LOOKCD12")
    assert resp.status_code == 404  # endpoint больше не существует
