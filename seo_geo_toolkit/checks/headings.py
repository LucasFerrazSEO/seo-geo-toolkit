"""Heading hierarchy of an HTML page: skipped level, H1 count, empty heading.

Limitations: reads the order of the headings in the HTML, not the order CSS shows.
"""
from __future__ import annotations

import re

from ..errors import ToolkitError
from ._html import squeeze, strip_tags

HEADING = re.compile(r"(?is)<h([1-6])[^>]*>(.*?)</h\1>")


def check(ctx, source: str, no_h1: bool = False) -> dict:
    src = ctx.source(source)
    headings = [(int(m.group(1)), squeeze(strip_tags(m.group(2)))) for m in HEADING.finditer(src.text)]
    if not headings:
        raise ToolkitError("no heading found in the page")
    warnings = []
    h1 = sum(level == 1 for level, _ in headings)
    if no_h1:
        if h1:
            warnings.append(f"{h1} H1 found, but --no-h1 asks for zero")
    elif h1 == 0:
        warnings.append("no H1 on the page (exactly 1 expected)")
    elif h1 > 1:
        warnings.append(f"{h1} H1 found (exactly 1 expected)")
    previous = headings[0][0]
    for level, text in headings:
        if not text:
            warnings.append(f"heading H{level} empty (no text)")
        if level - previous > 1:
            warnings.append(f"skipped level: H{previous} -> H{level} (\"{text[:50]}\") with no heading in between")
        previous = level
    return {"check": "headings", "source": src.label, "ok": not warnings, "warnings": warnings,
            "headings": [{"level": level, "text": text} for level, text in headings]}


def render(r: dict) -> str:
    out = [f"\n=== heading-structure-lint: {r['source']} ===",
           f"{len(r['headings'])} heading(s) | WARNING {len(r['warnings'])}\n"]
    out += [f"  H{h['level']}  {h['text'][:70]}" for h in r["headings"]]
    out.append("")
    out += ["  WARNING  " + w for w in r["warnings"]] or ["  No warning in the hierarchy."]
    return "\n".join(out)
