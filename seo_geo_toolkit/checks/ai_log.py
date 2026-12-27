"""Hits of known AI bots in a server log (Apache or Nginx, combined format).

Limitations: the bot is recognized by the user agent it declares, which anyone
can forge; there is no IP check. A hit proves that the page was read, not that
it was cited. Structured JSON and CDN logs have to be converted first.
"""
from __future__ import annotations

import re

from ._html import CATEGORY_LABELS, category_of, load_bots

LOG_LINE = re.compile(
    r'(?P<ip>\S+) \S+ \S+ \[(?P<date>[^\]]+)\] "(?P<method>\S+) (?P<path>\S+) \S+" '
    r'(?P<status>\d{3}) (?P<size>\S+) "(?P<referer>[^"]*)" "(?P<ua>[^"]*)"')


def check(ctx, source: str, category: str = "", path_contains: str = "", samples: int = 3) -> dict:
    # a robots.txt token (Google-Extended, Applebot-Extended) never visits
    bots = [(b["user_agent"].lower(), b) for b in load_bots(category) if b.get("tipo") != "token"]
    seen: dict[str, dict] = {}
    lines = unparsed = 0
    for line in ctx.lines(source):
        lines += 1
        m = LOG_LINE.search(line)
        if not m:
            unparsed += 1
            continue
        if path_contains not in m.group("path"):
            continue
        agent = m.group("ua").lower()
        bot = next((b for name, b in bots if name in agent), None)
        if not bot:
            continue
        hit = seen.setdefault(bot["user_agent"], {
            "user_agent": bot["user_agent"], "product": bot["produto"], "category": category_of(bot),
            "hits": 0, "first": m.group("date"), "last": "", "sample_paths": []})
        hit["hits"] += 1
        hit["last"] = m.group("date")
        if len(hit["sample_paths"]) < samples:
            hit["sample_paths"].append(m.group("path"))
    order = [b["user_agent"] for _name, b in bots]
    found = sorted(seen.values(), key=lambda h: (-h["hits"], order.index(h["user_agent"])))
    return {"check": "ai-log", "source": source, "ok": True, "lines": lines, "unparsed_lines": unparsed,
            "bots": found}


def render(r: dict) -> str:
    out = [f"\n=== ai-crawler-log-parser: {r['source']} ===",
           f"{r['lines']} line(s) read, {r['unparsed_lines']} not in the combined log format\n"]
    if not r["bots"]:
        return "\n".join(out + ["No known AI bot found in the log."])
    for category, label in CATEGORY_LABELS:
        group = [b for b in r["bots"] if b["category"] == category]
        if not group:
            continue
        out.append(f"-- {label} --")
        for b in group:
            out.append(f"  {b['user_agent']:<24} {b['product']:<32} {b['hits']:>6} hit(s)  {b['first']} -> {b['last']}")
            out += [f"      {p}" for p in b["sample_paths"]]
        out.append("")
    out.append("(Proof that the bot read the page, not proof of citation in an AI answer.)")
    return "\n".join(out)
