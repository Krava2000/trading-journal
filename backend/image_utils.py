"""Image compression utility — resize + convert to JPEG on upload."""

import io
from PIL import Image

MAX_DIMENSION = 1920
JPEG_QUALITY = 80


def compress_image(data: bytes) -> tuple[bytes, str]:
    """Compress image data: resize to MAX_DIMENSION and convert to JPEG.

    Returns (compressed_bytes, extension) where extension is always ".jpg".
    GIF images are returned as-is to preserve animation.
    """
    # Skip GIFs (may be animated)
    if data[:3] == b"GIF":
        return data, ".gif"

    img = Image.open(io.BytesIO(data))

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
    return buf.getvalue(), ".jpg"
