"""Tests for image compression utility."""

import io
import pytest
from PIL import Image

from backend.image_utils import (
    compress_image,
    MAX_DIMENSION,
    JPEG_QUALITY,
    MAX_PIXELS,
    ImageProcessingError,
)


def _make_png(w: int, h: int, mode: str = "RGB") -> bytes:
    """Create a PNG image of given size and mode."""
    img = Image.new(mode, (w, h), (100, 150, 200, 128) if "A" in mode else (100, 150, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg(w: int, h: int) -> bytes:
    img = Image.new("RGB", (w, h), (100, 150, 200))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


# ── Format conversion ───────────────────────────────────────────────────────


def test_png_converts_to_jpeg():
    data = _make_png(800, 600)
    result, ext = compress_image(data)
    assert ext == ".jpg"
    img = Image.open(io.BytesIO(result))
    assert img.format == "JPEG"


def test_jpeg_stays_jpeg():
    data = _make_jpeg(800, 600)
    result, ext = compress_image(data)
    assert ext == ".jpg"
    img = Image.open(io.BytesIO(result))
    assert img.format == "JPEG"


def test_gif_passthrough():
    """Valid GIFs are returned byte-for-byte unchanged to preserve animation."""
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), (10, 20, 30)).save(buf, format="GIF")
    gif_data = buf.getvalue()
    assert gif_data[:3] == b"GIF"
    result, ext = compress_image(gif_data)
    assert ext == ".gif"
    assert result == gif_data


def test_malformed_gif_rejected():
    """A file claiming to be a GIF but unparseable is rejected (the passthrough
    still validates the header)."""
    with pytest.raises(ImageProcessingError):
        compress_image(b"GIF89a" + b"\x00" * 100)


# ── RGBA / transparency handling ────────────────────────────────────────────


def test_rgba_png_converts_to_rgb_jpeg():
    data = _make_png(800, 600, mode="RGBA")
    result, ext = compress_image(data)
    assert ext == ".jpg"
    img = Image.open(io.BytesIO(result))
    assert img.mode == "RGB"


def test_palette_png_converts():
    """Palette mode (P) should convert without error."""
    img = Image.new("P", (400, 300))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    result, ext = compress_image(buf.getvalue())
    assert ext == ".jpg"
    out = Image.open(io.BytesIO(result))
    assert out.mode == "RGB"


# ── Resizing ────────────────────────────────────────────────────────────────


def test_large_image_resized():
    """Images wider than MAX_DIMENSION should be resized."""
    data = _make_png(3840, 2160)
    result, ext = compress_image(data)
    img = Image.open(io.BytesIO(result))
    assert img.size[0] <= MAX_DIMENSION
    assert img.size[1] <= MAX_DIMENSION


def test_tall_image_resized():
    """Images taller than MAX_DIMENSION should be resized."""
    data = _make_png(1000, 3000)
    result, ext = compress_image(data)
    img = Image.open(io.BytesIO(result))
    assert img.size[0] <= MAX_DIMENSION
    assert img.size[1] <= MAX_DIMENSION


def test_small_image_not_resized():
    """Images already within MAX_DIMENSION should keep their size."""
    data = _make_png(1200, 800)
    result, ext = compress_image(data)
    img = Image.open(io.BytesIO(result))
    assert img.size == (1200, 800)


def test_aspect_ratio_preserved():
    """Resize should maintain aspect ratio."""
    data = _make_png(3840, 2160)  # 16:9
    result, _ = compress_image(data)
    img = Image.open(io.BytesIO(result))
    w, h = img.size
    original_ratio = 3840 / 2160
    result_ratio = w / h
    assert abs(original_ratio - result_ratio) < 0.01


# ── Output validity ────────────────────────────────────────────────────────


def test_output_is_valid_jpeg():
    """Output should be a valid, openable JPEG."""
    data = _make_png(2000, 1500, mode="RGBA")
    result, ext = compress_image(data)
    img = Image.open(io.BytesIO(result))
    assert img.format == "JPEG"
    assert img.size[0] <= MAX_DIMENSION
    assert img.mode == "RGB"


# ── Decompression-bomb / invalid-input guards ────────────────────────────────


def test_invalid_data_raises():
    """Non-image bytes must raise ImageProcessingError (→ HTTP 400), not crash."""
    with pytest.raises(ImageProcessingError):
        compress_image(b"this is definitely not an image")


def test_oversized_image_rejected(monkeypatch):
    """An image whose pixel count exceeds MAX_PIXELS is rejected BEFORE the
    full bitmap is allocated (decompression-bomb guard). We lower the cap via
    monkeypatch so the test stays tiny instead of allocating a real bomb."""
    monkeypatch.setattr("backend.image_utils.MAX_PIXELS", 10_000)  # 100x100 px
    data = _make_png(200, 200)  # 40,000 px > 10,000
    with pytest.raises(ImageProcessingError):
        compress_image(data)


def test_image_just_under_pixel_cap_ok(monkeypatch):
    """An image at/under the cap still processes normally."""
    monkeypatch.setattr("backend.image_utils.MAX_PIXELS", 1_000_000)
    data = _make_png(500, 500)  # 250,000 px < 1,000,000
    result, ext = compress_image(data)
    assert ext == ".jpg"


def test_real_default_cap_is_sane():
    """A normal high-res screenshot is well under the production cap."""
    assert 3840 * 2160 < MAX_PIXELS  # 4K screenshot comfortably allowed


def test_decompression_bomb_at_open_raises_clean_error(monkeypatch):
    """An image declaring > 2x Pillow's cap makes Image.open() itself raise
    DecompressionBombError (NOT an OSError). compress_image must convert that to
    ImageProcessingError so the endpoint returns 400 — not let it escape as 500.
    This is the >2x path the explicit w*h check never reaches."""
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 20)      # 2x threshold = 40 px
    monkeypatch.setattr("backend.image_utils.MAX_PIXELS", 20)
    data = _make_png(100, 100)  # 10_000 px, far above 2x the cap
    with pytest.raises(ImageProcessingError):
        compress_image(data)


def test_gif_oversized_rejected(monkeypatch):
    """A GIF over the pixel cap is rejected too (the GIF passthrough still
    validates declared dimensions)."""
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 20)
    monkeypatch.setattr("backend.image_utils.MAX_PIXELS", 20)
    buf = io.BytesIO()
    Image.new("RGB", (100, 100), (1, 2, 3)).save(buf, format="GIF")
    data = buf.getvalue()
    assert data[:3] == b"GIF"
    with pytest.raises(ImageProcessingError):
        compress_image(data)
