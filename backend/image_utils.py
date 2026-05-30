"""Image compression utility — resize + convert to JPEG on upload."""

import io
from PIL import Image, UnidentifiedImageError

MAX_DIMENSION = 1920
JPEG_QUALITY = 80
# Reject images whose decoded pixel count exceeds this BEFORE allocating the
# full bitmap. Guards against "decompression bombs": a few-KB PNG can declare
# tens of thousands of pixels per side and balloon to hundreds of MB of RAM on
# decode, OOM-killing the single-worker backend. ~50 MP is generous for real
# screenshots and phone photos (all of which get downscaled to MAX_DIMENSION
# anyway), while well below the multi-hundred-MB-per-image danger zone.
MAX_PIXELS = 50_000_000

# Defense in depth: lower Pillow's process-wide guard from its ~89 MP default so
# ANY decode path (not just compress_image) raises DecompressionBombError rather
# than silently allocating.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class ImageProcessingError(ValueError):
    """Raised when uploaded image data is invalid, unreadable, or too large to
    process safely. Upload endpoints translate this into an HTTP 400."""


def compress_image(data: bytes) -> tuple[bytes, str]:
    """Compress image data: resize to MAX_DIMENSION and convert to JPEG.

    Returns (compressed_bytes, extension) where extension is always ".jpg".
    GIF images are returned as-is to preserve animation.

    Raises ImageProcessingError if the data is not a decodable image or exceeds
    MAX_PIXELS (decompression-bomb guard).
    """
    # GIFs are returned verbatim to preserve animation. We still validate the
    # declared dimensions (header read only — no full decode, so animation is
    # untouched) so an over-large GIF can't slip past the pixel guard.
    if data[:3] == b"GIF":
        try:
            with Image.open(io.BytesIO(data)) as probe:
                gw, gh = probe.size
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
            raise ImageProcessingError("Unsupported or corrupt image file") from e
        if gw * gh > MAX_PIXELS:
            raise ImageProcessingError(
                f"Image too large to process ({gw}x{gh}px); "
                f"max {MAX_PIXELS // 1_000_000} megapixels"
            )
        return data, ".gif"

    # Image.open() runs Pillow's own decompression-bomb check and raises
    # DecompressionBombError (NOT an OSError) for images above ~2x the cap, so
    # it must be caught here too — otherwise it escapes as an unhandled 500.
    try:
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise ImageProcessingError("Unsupported or corrupt image file") from e

    # Decompression-bomb guard: reject on declared dimensions BEFORE any
    # convert/paste/resize/save allocates the full-resolution bitmap.
    w, h = img.size
    if w * h > MAX_PIXELS:
        raise ImageProcessingError(
            f"Image too large to process ({w}x{h}px); "
            f"max {MAX_PIXELS // 1_000_000} megapixels"
        )

    try:
        # Convert to RGB (handles RGBA PNGs, palette images, etc.)
        if img.mode in ("RGBA", "P", "LA"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            background.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
            img = background
        elif img.mode != "RGB":
            img = img.convert("RGB")

        # Resize if larger than MAX_DIMENSION on either side
        w, h = img.size
        if w > MAX_DIMENSION or h > MAX_DIMENSION:
            ratio = min(MAX_DIMENSION / w, MAX_DIMENSION / h)
            img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    except (OSError, ValueError) as e:
        # A bomb would already have been rejected at open() or the w*h check
        # above, so only genuine encode/convert failures reach here.
        raise ImageProcessingError("Failed to process image") from e
    return buf.getvalue(), ".jpg"
