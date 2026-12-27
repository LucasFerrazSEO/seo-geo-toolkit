"""The og:image of a page (twitter:image as a fallback): presence and real size.

Reads the width and height in the header of a PNG, JPEG, GIF or WEBP file.

Limitations: does not run JavaScript and does not read AVIF. The minimum width of
1200px is a common recommendation, adjustable.
"""
from __future__ import annotations

import html as html_lib
import re
import struct

from .. import net

IMAGE_BYTES = 2_000_000


def meta_content(page: str, name: str) -> str:
    for tag in re.findall(r"(?is)<meta\s[^>]*>", page):
        attrs = {k.lower(): a or b for k, a, b in
                 re.findall(r"(?is)([\w:-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag)}
        if name in (attrs.get("property", "").lower(), attrs.get("name", "").lower()) and attrs.get("content"):
            return html_lib.unescape(attrs["content"].strip())
    return ""


def _jpeg(data: bytes):
    i = 2
    while i < len(data) - 1:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9, 0xFF):
            i += 1 if marker == 0xFF else 2
            continue
        if i + 4 > len(data):
            return None
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if i + 9 > len(data):
                return None
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            return width, height
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def image_size(data: bytes) -> tuple[str, int, int] | None:
    """(format, width, height), or None when the header is not understood."""
    size, kind = None, ""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            kind, size = "png", struct.unpack(">II", data[16:24])
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            kind, size = "gif", struct.unpack("<HH", data[6:10])
        elif data[:2] == b"\xff\xd8":
            kind, size = "jpeg", _jpeg(data)
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            kind, chunk = "webp", data[12:16]
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                size = w & 0x3FFF, h & 0x3FFF
            elif chunk == b"VP8L" and len(data) >= 25:
                bits = int.from_bytes(data[21:25], "little")
                size = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            elif chunk == b"VP8X" and len(data) >= 30:
                size = int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    except struct.error:
        return None
    return (kind, *size) if size else None


def check(ctx, url: str, min_width: int = 1200) -> dict:
    session = ctx.session()
    page = session.get(url)
    page.raise_for_status()
    result = {"check": "og-image", "source": url, "ok": False, "image": None, "format": None,
              "width": None, "height": None, "min_width": min_width, "problem": None}
    image = meta_content(page.text, "og:image") or meta_content(page.text, "twitter:image")
    if not image:
        result["problem"] = "no og:image or twitter:image tag found"
        return result
    result["image"] = image
    try:
        result["image"] = image = net.join(page.url, image)
        answer = session.get(image, max_bytes=IMAGE_BYTES)
        answer.raise_for_status()
    except net.RequestException as exc:
        result["problem"] = f"could not download the image: {exc}"
        return result
    size = image_size(answer.content)
    if not size:
        result["problem"] = ("image downloaded, but could not read the dimensions "
                             "(format not supported by this script, or corrupted file)")
        return result
    result["format"], result["width"], result["height"] = size
    result["ok"] = size[1] >= min_width
    if not result["ok"]:
        result["problem"] = f"width below the recommended minimum of {min_width}px"
    return result


def render(r: dict) -> str:
    out = [f"\n=== og-image-check: {r['source']} ===\n"]
    if r["image"]:
        out.append(f"Image: {r['image']}")
    if r["width"]:
        out.append(f"Dimensions: {r['width']}x{r['height']}px")
    out.append(f"ok  width >= {r['min_width']}px" if r["ok"] else f"WARNING  {r['problem']}")
    return "\n".join(out)
