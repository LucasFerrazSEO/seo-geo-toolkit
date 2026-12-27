"""Estimated width in pixels of a title and a meta description.

Adds up the advance width of each character in Arial, from the public metrics of
Helvetica (Adobe Core 14 AFM, units of 1/1000 em), scaled to 20px (title) and
14px (meta description).

Limitations: an estimate, with no kerning. The limits (about 600px for a desktop
title and 920px for a desktop meta description) are widely cited approximations,
not values documented by Google, which changes font and size without notice.
"""
from __future__ import annotations

import unicodedata

from ..errors import ToolkitError

SIZES = {"title": 20, "meta": 14}
LIMITS = {("title", "desktop"): 600, ("title", "mobile"): 500,
          ("meta", "desktop"): 920, ("meta", "mobile"): 680}
LABELS = {"title": "Title", "meta": "Meta description"}

WIDTHS = {
    " ": 278, "!": 278, '"': 355, "#": 556, "$": 556, "%": 889, "&": 667,
    "'": 191, "(": 333, ")": 333, "*": 389, "+": 584, ",": 278, "-": 333,
    ".": 278, "/": 278, ":": 278, ";": 278, "<": 584, "=": 584, ">": 584,
    "?": 556, "@": 1015, "[": 278, "\\": 278, "]": 278, "^": 469, "_": 556,
    "`": 333, "{": 334, "|": 260, "}": 334, "~": 584,
    "\u00a0": 278, "\u2013": 556, "\u2014": 1000, "\u2018": 222, "\u2019": 222,
    "\u201c": 333, "\u201d": 333, "\u2022": 350, "\u2026": 1000,
    "«": 556, "»": 556, "·": 278, "°": 400, "ª": 370, "º": 365, "©": 737, "®": 737,
    "€": 556, "£": 556, "¿": 611, "¡": 333, "×": 584, "÷": 584,
}
WIDTHS.update({d: 556 for d in "0123456789"})
WIDTHS.update(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                  (667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833,
                   722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611)))
WIDTHS.update(zip("abcdefghijklmnopqrstuvwxyz",
                  (556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833,
                   556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500)))
WIDTHS.update({c: 278 for c in "ìíîï"})  # in Arial, wider than the plain "i"


def char_width(c: str) -> int:
    """Advance width in 1/1000 em. Outside the table the browser uses another font."""
    if c in WIDTHS:
        return WIDTHS[c]
    base = unicodedata.normalize("NFD", c)[0]
    if base in WIDTHS:
        return WIDTHS[base]
    category = unicodedata.category(c)
    return 0 if category in ("Mn", "Me", "Cf") else 1000 if category.startswith("S") else 556


def check(ctx, title: str = "", meta: str = "", mobile: bool = False) -> dict:
    if not title and not meta:
        raise ToolkitError("give a title, a meta description, or both")
    device = "mobile" if mobile else "desktop"
    items = []
    for kind, text in (("title", title), ("meta", meta)):
        if text:
            width = sum(char_width(c) for c in text) * SIZES[kind] / 1000
            limit = LIMITS[kind, device]
            items.append({"element": kind, "text": text, "characters": len(text), "width_px": round(width, 1),
                          "reference_limit_px": limit, "percent": round(width / limit * 100, 1),
                          "fits": width <= limit})
    return {"check": "snippet", "source": "text", "device": device, "items": items,
            "ok": all(i["fits"] for i in items)}


def render(r: dict) -> str:
    out = [f"\n=== snippet-pixel-measure ({r['device']}) ===\n"]
    for i in r["items"]:
        out.append(f"{LABELS[i['element']]}: {i['characters']} characters | ~{i['width_px']:.0f}px in Arial "
                   f"{SIZES[i['element']]}px of ~{i['reference_limit_px']}px ({i['percent']:.0f}%) | "
                   + ("within the limit" if i["fits"] else "PROBABLY CUT"))
    out.append("\n(Estimate from Arial metrics. The limits are approximations, not values documented by Google.)")
    return "\n".join(out)
