import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.main import app
from backend.database import Base, get_db

SQLITE_URL = "sqlite:///./test_trading.db"
engine = create_engine(SQLITE_URL, connect_args={"check_same_thread": False})
TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# SQLite has foreign-key enforcement OFF by default. Production (Postgres)
# is always-on. Tests would silently leak orphans on bulk deletes — and the
# test would still pass. Force-on so the test environment behaves like prod.
#
# Belt-and-suspenders: ``connect`` fires only when a new underlying DBAPI
# connection is created. Pooled checkouts reuse existing connections — if
# any code path (eg the teardown PRAGMA toggle below) left a connection
# with FK=OFF, subsequent tests would silently pick it up. The ``checkout``
# listener re-asserts FK=ON every time a connection leaves the pool, which
# fixes order-dependent cascade-delete failures we saw in CI.
@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@event.listens_for(engine, "checkout")
def _enable_sqlite_foreign_keys_on_checkout(dbapi_connection, _connection_record, _connection_proxy):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def override_get_db():
    db = TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db

# Starlette's TestClient reports its peer as the literal host "testclient".
# Register it as a trusted proxy so tests can simulate visitor IPs through the
# forwarding headers exactly like nginx does in prod (rate_limit.client_ip only
# honours those headers from a trusted peer).
from backend import rate_limit as _rate_limit
_rate_limit.TRUSTED_PROXY_LITERALS.add("testclient")


@pytest.fixture(autouse=True)
def _verification_optional(monkeypatch):
    """Prod requires a confirmed email before login (REQUIRE_EMAIL_VERIFICATION).
    The suite registers hundreds of throwaway users and logs them straight in,
    so the rule is switched off here; test_email_verification_policy.py flips
    it back on to cover the behaviour itself."""
    from backend.config import settings
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", False)


@pytest.fixture(autouse=True)
def _purchases_open(monkeypatch):
    """Prod has purchases closed (service shutdown, PURCHASES_ENABLED=False).
    The billing suites still exercise checkout/crypto submit, so the switch is
    on here; test_service_shutdown.py flips it off to cover the block itself."""
    from backend.config import settings
    monkeypatch.setattr(settings, "PURCHASES_ENABLED", True)


@pytest.fixture(autouse=True)
def _no_sentry(monkeypatch):
    """Belt-and-suspenders: pytest already sets PYTEST_CURRENT_TEST which
    init_sentry() honors, but we also blank the DSN and force env=test in
    case a developer runs a non-pytest script that imports the app."""
    monkeypatch.setenv("SENTRY_DSN", "")
    monkeypatch.setenv("SENTRY_ENVIRONMENT", "test")


# Pinned FX rates (per 1 USD) for every test: conversions are exact and no test
# ever reaches the rates provider. test_fx_rates.py re-opens the cache on
# purpose to exercise the refresh logic.
TEST_FX_RATES = {"USD": 1.0, "EUR": 0.9, "GBP": 0.8, "CNY": 7.0}


@pytest.fixture(autouse=True)
def fx_test_rates(monkeypatch):
    import time
    from backend import fx_rates

    def _no_network():
        raise AssertionError("tests must not call the FX rates provider")

    rates = dict(TEST_FX_RATES)
    monkeypatch.setattr(fx_rates, "_rates", rates)
    monkeypatch.setattr(fx_rates, "_fetched_at", time.time())
    monkeypatch.setattr(fx_rates, "_last_attempt", 0.0)
    monkeypatch.setattr(fx_rates, "_fetch", _no_network)
    return rates


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.create_all(bind=engine)
    yield
    # SQLite refuses to drop tables that still have FK references from
    # other tables when ``foreign_keys=ON``. We toggle the PRAGMA off
    # around the drop, then back on. AUTOCOMMIT mode is critical here —
    # ``PRAGMA foreign_keys`` is a no-op inside a transaction (SQLite
    # docs), so without isolation_level="AUTOCOMMIT" the re-enable would
    # silently fail and the next test would pick up a pooled connection
    # with FK still OFF. That manifests as cascade-delete tests randomly
    # failing depending on pytest's test order — exactly the bug this
    # comment is now warding off.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        Base.metadata.drop_all(bind=conn)
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")


@pytest.fixture(autouse=True)
def reset_rate_limiters():
    """Clear rate limiters between tests so they don't interfere."""
    from backend.routers.auth import login_limiter, register_limiter, login_account_limiter
    from backend.rate_limit import (
        trade_create_limiter,
        trade_import_limiter,
        image_upload_limiter,
        heavy_read_limiter,
        global_user_limiter,
        economic_calendar_limiter,
        preview_limiter,
        feature_request_limiter,
        demo_login_limiter,
        resend_verification_limiter,
        data_export_limiter,
    )
    for lim in (
        data_export_limiter,
        login_limiter,
        register_limiter,
        login_account_limiter,
        trade_create_limiter,
        trade_import_limiter,
        image_upload_limiter,
        heavy_read_limiter,
        global_user_limiter,
        economic_calendar_limiter,
        preview_limiter,
        feature_request_limiter,
        demo_login_limiter,
        resend_verification_limiter,
    ):
        lim._attempts.clear()
    yield


@pytest.fixture(autouse=True)
def mock_emails():
    """Prevent real emails from being sent during tests."""
    with patch("backend.routers.auth.send_verification_email", return_value=True), \
         patch("backend.email_service.send_verification_email", return_value=True), \
         patch("backend.email_service.send_reset_email", return_value=True), \
         patch("backend.email_service.send_feature_request", return_value=True), \
         patch("backend.routers.tickets._send_mail"), \
         patch("smtplib.SMTP"):  # Block any direct SMTP usage
        yield


@pytest.fixture
def client():
    c = TestClient(app)
    c.cookies.clear()
    return c


@pytest.fixture
def db_session():
    db = TestSession()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def registered_user(client):
    resp = client.post("/api/auth/register", json={
        "email": "trader@test.com",
        "username": "trader",
        "password": "secret123",
    })
    assert resp.status_code == 201, f"Registration failed: {resp.status_code} {resp.text}"
    return {"username": "trader", "password": "secret123"}


@pytest.fixture
def auth_headers(client, registered_user):
    resp = client.post("/api/auth/login", json=registered_user)
    assert resp.status_code == 200, f"Login failed: {resp.status_code} {resp.text}"
    token = resp.cookies["access_token"]
    # Give test user max plan so account limits don't interfere with tests
    db = TestSession()
    from backend.models import User, Subscription
    user = db.query(User).filter(User.username == "trader").first()
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if sub:
        sub.plan = "pro"
    else:
        db.add(Subscription(user_id=user.id, plan="pro", status="active"))
    db.commit()
    db.close()
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin_headers(client):
    resp = client.post("/api/auth/register", json={
        "email": "admin@test.com",
        "username": "admin",
        "password": "admin1234",
    })
    assert resp.status_code == 201, f"Admin registration failed: {resp.status_code} {resp.text}"
    resp = client.post("/api/auth/login", json={
        "username": "admin",
        "password": "admin1234",
    })
    assert resp.status_code == 200, f"Admin login failed: {resp.status_code} {resp.text}"
    token = resp.cookies["access_token"]
    # Set is_admin=True directly in DB
    db = TestSession()
    from backend.models import User
    user = db.query(User).filter(User.username == "admin").first()
    user.is_admin = True
    db.commit()
    db.close()
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def account(client, auth_headers):
    resp = client.post("/api/accounts/", json={
        "name": "Test Account",
        "initial_balance": 10000.0,
        "account_type": "real",
        "currency": "USD",
    }, headers=auth_headers)
    return resp.json()
