"""Tests for the per-trade image-count cap (max 3, grandfathering existing)."""

import io

from PIL import Image

from backend.routers.trades import MAX_IMAGES_PER_TRADE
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


def _png(w: int = 40, h: int = 40) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _img_part(name: str = "shot.png"):
    return ("files", (name, _png(), "image/png"))


def _make_trade(client, auth_headers, account) -> int:
    payload = {**TRADE_PAYLOAD, "account_id": account["id"]}
    return client.post("/api/trades/", json=payload, headers=auth_headers).json()["id"]


def test_can_upload_up_to_cap(client, auth_headers, account):
    tid = _make_trade(client, auth_headers, account)
    # Three images in one request — exactly the cap.
    resp = client.post(
        f"/api/trades/{tid}/images",
        files=[_img_part(f"a{i}.png") for i in range(MAX_IMAGES_PER_TRADE)],
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()) == MAX_IMAGES_PER_TRADE


def test_request_exceeding_cap_is_rejected(client, auth_headers, account):
    tid = _make_trade(client, auth_headers, account)
    resp = client.post(
        f"/api/trades/{tid}/images",
        files=[_img_part(f"a{i}.png") for i in range(MAX_IMAGES_PER_TRADE + 1)],
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert str(MAX_IMAGES_PER_TRADE) in resp.json()["detail"]


def test_adding_beyond_cap_across_requests_is_rejected(client, auth_headers, account):
    tid = _make_trade(client, auth_headers, account)
    # Fill to the cap one at a time.
    for i in range(MAX_IMAGES_PER_TRADE):
        r = client.post(f"/api/trades/{tid}/images", files=[_img_part(f"a{i}.png")], headers=auth_headers)
        assert r.status_code == 200, r.text
    # One more must fail.
    r = client.post(f"/api/trades/{tid}/images", files=[_img_part("extra.png")], headers=auth_headers)
    assert r.status_code == 400
    assert "Maximum" in r.json()["detail"]


def test_legacy_trade_over_cap_keeps_images_but_cannot_grow(client, auth_headers, account):
    """A trade that already holds more than the cap (created before this rule)
    must keep its existing images and simply be blocked from adding more."""
    tid = _make_trade(client, auth_headers, account)

    # Simulate legacy data: insert 5 image rows directly, bypassing the cap.
    from backend.models import TradeImage
    db = TestSession()
    for i in range(5):
        db.add(TradeImage(trade_id=tid, file_path=f"legacy_{tid}_{i}.jpg"))
    db.commit()
    db.close()

    # New upload is rejected...
    r = client.post(f"/api/trades/{tid}/images", files=[_img_part("new.png")], headers=auth_headers)
    assert r.status_code == 400
    assert "Maximum" in r.json()["detail"]

    # ...but the 5 existing images are untouched.
    db = TestSession()
    count = db.query(TradeImage).filter(TradeImage.trade_id == tid).count()
    db.close()
    assert count == 5


def test_decompression_bomb_upload_returns_400(client, auth_headers, account, monkeypatch):
    """End-to-end: a >2x-cap image makes compress_image raise, and the app-level
    ImageProcessingError handler turns it into a clean 400 (not a 500)."""
    from PIL import Image
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 20)  # any real image now trips the bomb check
    tid = _make_trade(client, auth_headers, account)
    r = client.post(f"/api/trades/{tid}/images", files=[_img_part("bomb.png")], headers=auth_headers)
    assert r.status_code == 400


def test_partial_room_allows_only_remaining(client, auth_headers, account):
    """With 2 images present, a request for 2 more (total 4) is rejected, but 1 is ok."""
    tid = _make_trade(client, auth_headers, account)
    for i in range(2):
        client.post(f"/api/trades/{tid}/images", files=[_img_part(f"a{i}.png")], headers=auth_headers)

    # 2 more would exceed the cap of 3.
    r = client.post(
        f"/api/trades/{tid}/images",
        files=[_img_part("b0.png"), _img_part("b1.png")],
        headers=auth_headers,
    )
    assert r.status_code == 400

    # Exactly 1 more fits.
    r = client.post(f"/api/trades/{tid}/images", files=[_img_part("b0.png")], headers=auth_headers)
    assert r.status_code == 200, r.text


def test_oversize_image_rejected(client, auth_headers, account, monkeypatch):
    """An upload over the size cap is rejected with 400 — and the guard fires
    from file.size before the whole body is pulled into memory."""
    from backend.config import settings as cfg
    monkeypatch.setattr(cfg, "MAX_UPLOAD_SIZE_MB", 1)
    tid = _make_trade(client, auth_headers, account)
    big = b"\x89PNG\r\n" + b"0" * 1_300_000  # ~1.3 MB > 1 MB cap
    r = client.post(
        f"/api/trades/{tid}/images",
        files=[("files", ("big.png", big, "image/png"))],
        headers=auth_headers,
    )
    assert r.status_code == 400
    assert "too large" in r.json()["detail"].lower()
