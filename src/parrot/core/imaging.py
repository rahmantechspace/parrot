"""Small image helpers shared by screen capture on every system."""

from __future__ import annotations

import io

from PIL import Image

MAX_IMAGE_BYTES = 900_000  # JPEG payload cap (~1.2 MB once base64-encoded)


def downscale(img: Image.Image, max_side: int) -> Image.Image:
    """Shrink so the longer side is <= max_side, keeping aspect ratio (never upscales)."""
    if max_side and max(img.size) > max_side:
        scale = max_side / float(max(img.size))
        size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
        img = img.resize(size, Image.LANCZOS)
    return img


def is_blank(img: Image.Image) -> bool:
    """All (near) one colour - failed captures and capture-protected windows look like this."""
    thumb = img.convert("RGB").resize((64, 64)) if img.width * img.height > 4096 else img.convert("RGB")
    return all(hi - lo <= 3 for lo, hi in thumb.getextrema())


def encode_jpeg(image, max_side: int = 1600, quality: int = 80, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    """Encode to JPEG under `max_bytes`, lowering quality and then size as needed."""
    if isinstance(image, (bytes, bytearray)):
        data = bytes(image)
        if len(data) <= max_bytes:
            return data
        image = Image.open(io.BytesIO(data))
    img = downscale(image.convert("RGB"), max_side)
    q = quality
    while True:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True)
        data = buf.getvalue()
        if len(data) <= max_bytes or (q <= 40 and max(img.size) <= 320):
            return data
        if q > 55:
            q -= 15
        else:
            img = downscale(img, int(max(img.size) * 0.75))


def mime_of(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
