"""Structure of an llms.txt file against the convention of llmstxt.org.

Limitations: checks the form of the file, not whether the links answer. llms.txt
is a convention, not a formal specification.
"""
from __future__ import annotations

import re

from ..errors import ToolkitError

LINK_ITEM = re.compile(r"^-\s+\[([^\]]+)\]\(([^)]+)\)(:\s*.+)?$")
LINK = re.compile(r"\[[^\]]*\]\(([^)]*)\)")


def check(ctx, source: str) -> dict:
    src = ctx.source(source)
    if src.is_html:
        raise ToolkitError("the URL answered with an HTML page, not with a text file")
    lines = list(enumerate(src.text.splitlines(), start=1))
    filled = [(i, line) for i, line in lines if line.strip()]
    if not filled:
        raise ToolkitError("empty file")
    passed, warnings = [], []
    number, first = filled[0]
    if first.startswith("# "):
        passed.append("title H1 present on the first line")
    else:
        warnings.append(f"line {number}: the first non-empty line should be an H1 (\"# Title\")")

    summary = False
    for _i, line in filled[1:4]:
        if line.startswith((">", "#")):
            summary = line.startswith(">")
            break
    if summary:
        passed.append("summary blockquote present right after the title")
    else:
        warnings.append("no summary blockquote (\"> ...\") right after the H1")

    sections = sum(bool(re.match(r"^##\s+\S", line)) for _i, line in lines)
    if sections:
        passed.append(f"{sections} H2 section(s) found")
    else:
        warnings.append("no H2 section found (\"## Section name\")")

    for i, line in lines:
        item = line.strip()
        if item.startswith("-") and not LINK_ITEM.match(item) and ("[" in item or "(" in item):
            warnings.append(f"line {i}: list item looks like a link but does not match the format "
                            f"\"- [text](url): description\": \"{item[:70]}\"")
    for i, line in lines:
        warnings += [f"line {i}: markdown link with an empty URL: \"{m.group()}\""
                     for m in LINK.finditer(line) if not m.group(1).strip()]
    return {"check": "llms-txt", "source": src.label, "ok": not warnings, "passed": passed, "warnings": warnings}


def render(r: dict) -> str:
    out = [f"\n=== llms-txt-lint: {r['source']} ===", f"OK {len(r['passed'])} | WARNING {len(r['warnings'])}\n"]
    out += ["  ok       " + p for p in r["passed"]] + ["  WARNING  " + w for w in r["warnings"]]
    if r["ok"]:
        out.append("\n  Structure matches the expected format.")
    return "\n".join(out)
