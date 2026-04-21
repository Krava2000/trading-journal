"""Tests for image compression utility."""

import io
import pytest
from PIL import Image

from backend.image_utils import compress_image, MAX_DIMENSION, JPEG_QUALITY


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
    """GIF images should be returned unchanged to preserve animation."""
    gif_data = b"GIF89a" + b"\x00" * 100
    result, ext = compress_image(gif_data)
    assert ext == ".gif"
    assert result == gif_data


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
