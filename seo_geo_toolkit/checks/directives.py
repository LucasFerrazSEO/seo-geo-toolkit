"""Directives that block snippets and citation: nosnippet, noarchive,
noimageindex, max-snippet and data-nosnippet, in the HTML and in X-Robots-Tag.

When the source is a URL, the X-Robots-Tag header of the answer is read too.

Limitations: reports that the directive is present. Which AI provider obeys each
one depends on the documentation of that provider.
"""
from __future__ import annotations

import re

NAMES = ("nosnippet", "noarchive", "noimageindex")
META_TAG = re.compile(r"(?is)<meta\s[^>]*>")
MAX_SNIPPET = re.compile(r"max-snippet:\s*(-?\d+)", re.I)
DATA_NOSNIPPET = re.compile(r"(?is)<[a-z0-9]+[^>]*\bdata-nosnippet\b[^>]*>")


def _attribute(tag: str, name: str) -> str:
    m = re.search(rf"(?is)\b{name}\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag)
    return (m.group(1) or m.group(2) or "") if m else ""


def _read(content: str, origin: str) -> list[str]:
    # a header may name the bot: "googlebot: nosnippet"
    parts = [p.rsplit(":", 1)[-1].strip().lower() for p in content.split(",")]
    found = [f"{origin}: directive \"{d}\" (blocks citation/snippet of the whole document)"
             for d in NAMES if d in parts]
    m = MAX_SNIPPET.search(content)
    if m and int(m.group(1)) == 0:
        found.append(f"{origin}: \"max-snippet:0\" (removes any quotable passage)")
    elif m and int(m.group(1)) > 0:
        n = int(m.group(1))
        found.append(f"{origin}: \"max-snippet:{n}\" (limits the quotable passage to {n} characters)")
    return found


def check(ctx, source: str, header: str = "") -> dict:
    src = ctx.source(source)
    warnings = []
    for tag in META_TAG.findall(src.text):
        name = _attribute(tag, "name")
        if name.lower() in ("robots", "googlebot", "bingbot"):
            warnings += _read(_attribute(tag, "content"), f"<meta name=\"{name}\">")
    if header:
        warnings += _read(header, "given X-Robots-Tag header")
    if src.robots_header:
        warnings += _read(src.robots_header, "X-Robots-Tag header of the page")
    marked = len(DATA_NOSNIPPET.findall(src.text))
    if marked:
        warnings.append(f"{marked} element(s) with the data-nosnippet attribute in the body")
    return {"check": "directives", "source": src.label, "ok": not warnings, "warnings": warnings,
            "x_robots_tag": src.robots_header or header or None}


def render(r: dict) -> str:
    out = [f"\n=== anti-citation-directives-check: {r['source']} ==="]
    if r["ok"]:
        return "\n".join(out + ["No anti-citation directive found."])
    out += ["  WARNING  " + w for w in r["warnings"]]
    out.append("\n(Presence of the directive, not confirmation that every AI provider respects it.)")
    return "\n".join(out)
