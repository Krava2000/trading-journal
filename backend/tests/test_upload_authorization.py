"""Authorization for the /api/uploads/{path} file-serving endpoint.

The endpoint must serve a file only to people allowed to see the owning data:
the owner, an admin (read-only diagnostics), or a mentor connected to the owner
— mirroring get_effective_user. A logged-in stranger who learns another user's
UUID filename must NOT be able to fetch it (BOLA/IDOR). Shared demo-seed journal
images (uploads/journal/demo_*.png) stay public so the /demo page keeps working.
"""

import io

from PIL import Image
from fastapi.testclient import TestClient

from backend.main import app
from backend.tests.conftest import TestSession

TRADE_PAYLOAD = {
    "symbol": "EURUSD",
    "direction": "buy",
    "entry_price": 1.1000,
    "exit_price": 1.1050,
    "lots": 0.1,
    "profit_loss": 50.0,
    "open_time": "2026-01-15T10:00:00",
    "close_time": "2026-01-15T12:00:00",
    "status": "closed",
}


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _client() -> TestClient:
    c = TestClient(app)
    c.cookies.clear()
    return c


def _register_login(c: TestClient, username: str, email: str) -> int:
    """Register + login a fresh user on its own client (cookie auth, like a
    browser's <img> request). Returns the user id. Upgrades to pro so account
    limits don't interfere."""
    r = c.post("/api/auth/register", json={"email": email, "username": username, "password": "secret123"})
    assert r.status_code == 201, r.text
    r = c.post("/api/auth/login", json={"username": username, "password": "secret123"})
    assert r.status_code == 200, r.text
    db = TestSession()
    from backend.models import User, Subscription
    u = db.query(User).filter(User.username == username).first()
    sub = db.query(Subscription).filter(Subscription.user_id == u.id).first()
    if sub:
        sub.plan = "pro"
    else:
        db.add(Subscription(user_id=u.id, plan="pro", status="active"))
    db.commit()
    uid = u.id
    db.close()
    return uid


def _make_account(c: TestClient) -> int:
    r = c.post("/api/accounts/", json={
        "name": "Acct", "initial_balance": 10000.0, "account_type": "real", "currency": "USD",
    })
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _upload_trade_image(c: TestClient, account_id: int) -> str:
    tid = c.post("/api/trades/", json={**TRADE_PAYLOAD, "account_id": account_id}).json()["id"]
    r = c.post(f"/api/trades/{tid}/images", files=[("files", ("shot.png", _png(), "image/png"))])
    assert r.status_code == 200, r.text
    return r.json()[0]["file_path"]  # bare filename "{trade_id}_{uuid}.png"


def _upload_journal_image(c: TestClient) -> str:
    r = c.post("/api/journal/upload-image", files={"file": ("note.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    # url like "/uploads/journal/journal_{uid}_{uuid}.png" → path after "/uploads/"
    return r.json()["url"].split("/uploads/", 1)[1]


# ── Trade screenshots ────────────────────────────────────────────────────────

def test_owner_can_fetch_own_trade_image():
    owner = _client()
    _register_login(owner, "alice", "alice@test.com")
    fp = _upload_trade_image(owner, _make_account(owner))
    assert owner.get(f"/api/uploads/{fp}").status_code == 200


def test_other_user_cannot_fetch_trade_image():
    owner = _client()
    _register_login(owner, "alice", "alice@test.com")
    fp = _upload_trade_image(owner, _make_account(owner))

    attacker = _client()
    _register_login(attacker, "mallory", "mallory@test.com")
    r = attacker.get(f"/api/uploads/{fp}")
    assert r.status_code == 404, f"expected 404, got {r.status_code} — IDOR: stranger read another user's screenshot"


# ── Journal images ───────────────────────────────────────────────────────────

def test_owner_can_fetch_own_journal_image():
    owner = _client()
    _register_login(owner, "alice", "alice@test.com")
    path = _upload_journal_image(owner)
    assert owner.get(f"/api/uploads/{path}").status_code == 200


def test_other_user_cannot_fetch_journal_image():
    owner = _client()
    _register_login(owner, "alice", "alice@test.com")
    path = _upload_journal_image(owner)

    attacker = _client()
    _register_login(attacker, "mallory", "mallory@test.com")
    r = attacker.get(f"/api/uploads/{path}")
    assert r.status_code == 404, f"expected 404, got {r.status_code} — IDOR: stranger read another user's journal image"


# ── Privileged viewers (must NOT regress) ────────────────────────────────────

def test_admin_can_fetch_other_users_trade_image():
    owner = _client()
    _register_login(owner, "alice", "alice@test.com")
    fp = _upload_trade_image(owner, _make_account(owner))

    admin = _client()
    admin_id = _register_login(admin, "boss", "boss@test.com")
    db = TestSession()
    from backend.models import User
    db.query(User).filter(User.id == admin_id).update({"is_admin": True})
    db.commit()
    db.close()

    assert admin.get(f"/api/uploads/{fp}").status_code == 200


def test_connected_mentor_can_fetch_student_image():
    student = _client()
    student_id = _register_login(student, "alice", "alice@test.com")
    fp = _upload_trade_image(student, _make_account(student))

    mentor = _client()
    mentor_id = _register_login(mentor, "coach", "coach@test.com")
    db = TestSession()
    from backend.models import MentorConnection
    db.add(MentorConnection(mentor_user_id=mentor_id, student_user_id=student_id))
    db.commit()
    db.close()

    assert mentor.get(f"/api/uploads/{fp}").status_code == 200


def test_unconnected_mentor_cannot_fetch_image():
    student = _client()
    _register_login(student, "alice", "alice@test.com")
    fp = _upload_trade_image(student, _make_account(student))

    other = _client()
    _register_login(other, "coach", "coach@test.com")  # a mentor, but NOT connected to alice
    assert other.get(f"/api/uploads/{fp}").status_code == 404


def test_connected_mentor_can_fetch_student_journal_image():
    """Journal images resolve the owner via a DIFFERENT branch (filename regex)
    than trade images (DB join) — cover the privileged-viewer path for it too."""
    student = _client()
    student_id = _register_login(student, "alice", "alice@test.com")
    path = _upload_journal_image(student)  # "journal/journal_{sid}_{uuid}.png"

    mentor = _client()
    mentor_id = _register_login(mentor, "coach", "coach@test.com")
    db = TestSession()
    from backend.models import MentorConnection
    db.add(MentorConnection(mentor_user_id=mentor_id, student_user_id=student_id))
    db.commit()
    db.close()

    assert mentor.get(f"/api/uploads/{path}").status_code == 200


# ── Denial edge cases (orphan / malformed / carve-out boundary) ───────────────

def test_orphan_flat_file_is_denied():
    """A flat filename with no matching TradeImage row (orphan/unknown) is denied."""
    from backend.routers.trades import UPLOADS_DIR
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    f = UPLOADS_DIR / "999999_orphanprobe.png"
    f.write_bytes(_png())
    try:
        viewer = _client()
        _register_login(viewer, "alice", "alice@test.com")
        assert viewer.get("/api/uploads/999999_orphanprobe.png").status_code == 404
    finally:
        f.unlink(missing_ok=True)


def test_malformed_journal_name_is_denied():
    """A journal file whose name doesn't match journal_{id}_ has no resolvable owner."""
    from backend.routers.journal import UPLOADS_DIR as JOURNAL_DIR
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    f = JOURNAL_DIR / "notanowner.png"
    f.write_bytes(_png())
    try:
        viewer = _client()
        _register_login(viewer, "alice", "alice@test.com")
        assert viewer.get("/api/uploads/journal/notanowner.png").status_code == 404
    finally:
        f.unlink(missing_ok=True)


def test_flat_demo_file_at_root_is_not_public():
    """The demo_ carve-out is journal-scoped; a flat demo_*.png at the uploads
    root must NOT be treated as public."""
    from backend.routers.trades import UPLOADS_DIR
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    f = UPLOADS_DIR / "demo_flat_probe.png"
    f.write_bytes(_png())
    try:
        viewer = _client()
        _register_login(viewer, "alice", "alice@test.com")
        assert viewer.get("/api/uploads/demo_flat_probe.png").status_code == 404
    finally:
        f.unlink(missing_ok=True)


# ── Shared demo content stays public ─────────────────────────────────────────

def test_demo_seed_journal_image_is_shared():
    """uploads/journal/demo_*.png are shipped demo assets shown on the public
    /demo page — any authenticated user may read them."""
    from backend.routers.journal import UPLOADS_DIR as JOURNAL_DIR
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    demo_file = JOURNAL_DIR / "demo_authz_probe.png"
    demo_file.write_bytes(_png())
    try:
        viewer = _client()
        _register_login(viewer, "alice", "alice@test.com")
        assert viewer.get("/api/uploads/journal/demo_authz_probe.png").status_code == 200
    finally:
        demo_file.unlink(missing_ok=True)


# ── Path traversal that stays INSIDE uploads/ must not bypass ownership ───────

def test_traversal_via_demo_prefix_cannot_read_trade_image():
    """`journal/demo_x/../../<file>` is authorized by the demo_ carve-out on the
    raw string but resolves to uploads/<file> (a trade screenshot). Authorization
    must be decided on the RESOLVED path, not the raw request string. Uses
    percent-encoded dots so the path reaches the handler un-collapsed."""
    owner = _client()
    _register_login(owner, "alice", "alice@test.com")
    fp = _upload_trade_image(owner, _make_account(owner))  # "{trade_id}_{uuid}.ext"

    attacker = _client()
    _register_login(attacker, "mallory", "mallory@test.com")
    r = attacker.get(f"/api/uploads/journal/demo_x/%2e%2e/%2e%2e/{fp}")
    assert r.status_code == 404, f"path-traversal IDOR bypass (trade image): got {r.status_code}"


def test_traversal_via_demo_prefix_cannot_read_journal_image():
    """`journal/demo_x/../<name>` resolves to uploads/journal/<name> (another
    user's note image) but is authorized by the demo_ prefix on the raw string."""
    owner = _client()
    owner_id = _register_login(owner, "alice", "alice@test.com")
    name = _upload_journal_image(owner).split("/", 1)[1]  # "journal_{uid}_{uuid}.png"

    attacker = _client()
    _register_login(attacker, "mallory", "mallory@test.com")
    r = attacker.get(f"/api/uploads/journal/demo_x/%2e%2e/{name}")
    assert r.status_code == 404, f"path-traversal IDOR bypass (journal image): got {r.status_code}"


# ── Unauthenticated access still rejected ────────────────────────────────────

def test_unauthenticated_request_rejected():
    owner = _client()
    _register_login(owner, "alice", "alice@test.com")
    fp = _upload_trade_image(owner, _make_account(owner))

    anon = _client()  # no login → no cookie
    assert anon.get(f"/api/uploads/{fp}").status_code == 401
