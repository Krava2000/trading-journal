"""Deleting an object that owns uploaded files must also unlink those files
from disk — not just drop the DB rows.

Scope (per product decision):
  * Trade screenshots (backend/uploads) are cleaned whenever their trade is
    deleted — directly, via account deletion, bulk reset, or whole-user deletion.
  * Journal images (backend/uploads/journal) are NOT tied to a trading account
    and are cleaned ONLY when the whole user account is deleted. Deleting a
    single journal entry or a trading account leaves them in place.

Black-box tests at the API + filesystem level: upload a real image, assert the
file is on disk, delete the owning object, assert the file's presence.
"""

import io

from PIL import Image

from backend.routers import trades as trades_mod
from backend.routers import journal as journal_mod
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


def _make_trade(client, headers, account) -> int:
    payload = {**TRADE_PAYLOAD, "account_id": account["id"]}
    r = client.post("/api/trades/", json=payload, headers=headers)
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _upload_trade_image(client, headers, tid):
    """Upload one screenshot to a trade; return its absolute on-disk Path."""
    r = client.post(
        f"/api/trades/{tid}/images",
        files=[("files", ("shot.png", _png(), "image/png"))],
        headers=headers,
    )
    assert r.status_code == 200, r.text
    from backend.models import TradeImage
    db = TestSession()
    fp = (
        db.query(TradeImage.file_path)
        .filter(TradeImage.trade_id == tid)
        .order_by(TradeImage.id.desc())
        .first()[0]
    )
    db.close()
    return trades_mod.UPLOADS_DIR / fp


def _upload_journal_image(client, headers):
    """Upload one journal image; return (absolute Path, embed_url)."""
    r = client.post(
        "/api/journal/upload-image",
        files={"file": ("j.png", _png(), "image/png")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    url = r.json()["url"]            # "/uploads/journal/journal_<uid>_<uuid>.png"
    name = url.rsplit("/", 1)[1]
    return journal_mod.UPLOADS_DIR / name, url


def _put_note(client, headers, date, html):
    r = client.put(f"/api/journal/{date}", json={"date": date, "content": html, "mood": 3}, headers=headers)
    assert r.status_code == 200, r.text


# ── Trade screenshots ───────────────────────────────────────────────────────────

def test_delete_trade_removes_image_file(client, auth_headers, account):
    tid = _make_trade(client, auth_headers, account)
    path = _upload_trade_image(client, auth_headers, tid)
    assert path.exists()

    r = client.delete(f"/api/trades/{tid}", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert not path.exists(), "screenshot file leaked after deleting its trade"


def test_delete_account_removes_trade_image_files(client, auth_headers, account):
    tid = _make_trade(client, auth_headers, account)
    path = _upload_trade_image(client, auth_headers, tid)
    assert path.exists()

    r = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert not path.exists(), "screenshot file leaked after deleting its account"


def test_delete_all_trades_removes_image_files(client, auth_headers, account):
    tid = _make_trade(client, auth_headers, account)
    path = _upload_trade_image(client, auth_headers, tid)
    assert path.exists()

    r = client.delete(f"/api/accounts/{account['id']}/trades", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert not path.exists(), "screenshot file leaked after bulk trade reset"


# ── Journal images are user-scoped, not account-scoped ───────────────────────────

def test_delete_account_keeps_journal_images(client, auth_headers, account):
    """The journal belongs to the user, not the trading account — deleting a
    trading account must leave journal images untouched."""
    tid = _make_trade(client, auth_headers, account)
    trade_img = _upload_trade_image(client, auth_headers, tid)
    journal_img, url = _upload_journal_image(client, auth_headers)
    _put_note(client, auth_headers, "2026-02-01", f'<img src="http://testserver{url}" />')
    assert trade_img.exists() and journal_img.exists()

    try:
        r = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers)
        assert r.status_code == 204, r.text
        assert not trade_img.exists(), "trade screenshot leaked after account deletion"
        assert journal_img.exists(), "journal image wrongly deleted with a trading account"
    finally:
        if journal_img.exists():
            journal_img.unlink()


def test_delete_note_keeps_journal_image(client, auth_headers):
    """Deleting a single journal entry does not remove its images (cleaned only
    on full account deletion)."""
    journal_img, url = _upload_journal_image(client, auth_headers)
    _put_note(client, auth_headers, "2026-02-05", f'<img src="http://testserver{url}" />')
    assert journal_img.exists()

    try:
        r = client.delete("/api/journal/2026-02-05", headers=auth_headers)
        assert r.status_code == 204, r.text
        assert journal_img.exists(), "journal image removed on single-note deletion"
    finally:
        if journal_img.exists():
            journal_img.unlink()


# ── Whole-user deletion ──────────────────────────────────────────────────────────

def test_delete_my_account_removes_trade_and_journal_files(client, auth_headers, account):
    tid = _make_trade(client, auth_headers, account)
    trade_img = _upload_trade_image(client, auth_headers, tid)
    journal_img, url = _upload_journal_image(client, auth_headers)
    _put_note(client, auth_headers, "2026-02-04", f'<img src="http://testserver{url}" />')
    assert trade_img.exists() and journal_img.exists()

    r = client.delete("/api/auth/me", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert not trade_img.exists(), "trade screenshot leaked after self-deleting account"
    assert not journal_img.exists(), "journal image leaked after self-deleting account"


def test_delete_my_account_succeeds_with_journal_template(client, auth_headers):
    # JournalTemplate.user_id has no ON DELETE CASCADE — user deletion must
    # remove templates explicitly or the FK blocks the delete entirely.
    r = client.post(
        "/api/journal/templates",
        json={"name": "Daily", "content": "<p>template</p>"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text

    r = client.delete("/api/auth/me", headers=auth_headers)
    assert r.status_code == 204, r.text


def test_admin_delete_user_removes_trade_and_journal_files(client, auth_headers, account, admin_headers):
    # get_current_user prefers the session cookie over the Bearer header, and the
    # admin_headers fixture logged in last — leaving the shared client's cookie set
    # to admin. Clear it so each request below is attributed to its Bearer token.
    client.cookies.clear()
    tid = _make_trade(client, auth_headers, account)
    trade_img = _upload_trade_image(client, auth_headers, tid)
    journal_img, url = _upload_journal_image(client, auth_headers)
    _put_note(client, auth_headers, "2026-02-06", f'<img src="http://testserver{url}" />')
    assert trade_img.exists() and journal_img.exists()

    from backend.models import User
    db = TestSession()
    trader_id = db.query(User.id).filter(User.username == "trader").first()[0]
    db.close()

    r = client.delete(f"/api/admin/users/{trader_id}", headers=admin_headers)
    assert r.status_code == 204, r.text
    assert not trade_img.exists(), "trade screenshot leaked after admin deleted the user"
    assert not journal_img.exists(), "journal image leaked after admin deleted the user"
