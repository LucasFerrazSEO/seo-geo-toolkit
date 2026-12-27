"""A robots.txt against the list of known AI bots.

Limitations: path prefixes only. The wildcard (*) and the end mark ($) inside a
rule are not interpreted; check a robots.txt that uses them by hand.
"""
from __future__ import annotations

from ..errors import ToolkitError
from ._html import CATEGORY_LABELS, category_of, load_bots


def parse_robots(text: str) -> dict[str, dict[str, list[str]]]:
    """Consecutive User-agent lines form one group, until a User-agent line that
    comes after at least one rule."""
    groups: dict[str, dict[str, list[str]]] = {}
    current: list[str] = []
    has_rule = False
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, _, value = line.partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if has_rule:
                current, has_rule = [], False
            current.append(value.lower())
            groups.setdefault(value.lower(), {"disallow": [], "allow": []})
        elif field in ("disallow", "allow") and current:
            for agent in current:
                if value:
                    groups[agent][field].append(value)
            has_rule = True
    return groups


def _blocked(rules: dict, path: str) -> bool | None:
    """True = blocked, False = allowed, None = no matching rule."""
    allow = max((len(p) for p in rules["allow"] if path.startswith(p)), default=-1)
    disallow = max((len(p) for p in rules["disallow"] if path.startswith(p)), default=-1)
    return None if allow < 0 and disallow < 0 else disallow > allow


def evaluate(agent: str, groups: dict, path: str) -> tuple[str, str]:
    """(access, explanation) of one bot for one path."""
    if agent.lower() in groups:
        blocked, origin = _blocked(groups[agent.lower()], path), f"own block ({agent})"
    elif "*" in groups:
        blocked, origin = _blocked(groups["*"], path), "User-agent: * block"
    else:
        return "no-rule", "no rule (no User-agent: * block and no block of its own)"
    if blocked is None:
        return "no-rule", f"no rule matching {path} ({origin})"
    return ("blocked", f"BLOCKED ({origin})") if blocked else ("allowed", f"allowed ({origin})")


def check(ctx, source: str, path: str = "/", category: str = "") -> dict:
    src = ctx.source(source)
    if src.is_html:
        raise ToolkitError("the URL answered with an HTML page, not with a robots.txt")
    groups = parse_robots(src.text)
    bots = []
    for bot in load_bots(category):
        access, detail = evaluate(bot["user_agent"], groups, path)
        note = ("robots.txt only, never visits" if bot.get("tipo") == "token"
                else "no official page" if bot.get("papel") == "nao_confirmado" else "")
        bots.append({"user_agent": bot["user_agent"], "product": bot["produto"], "category": category_of(bot),
                     "access": access, "detail": detail, "note": note})
    blocked = [b["user_agent"] for b in bots if b["access"] == "blocked"]
    search = [b["user_agent"] for b in bots
              if b["access"] == "blocked" and b["category"] == "search" and b["note"] != "no official page"]
    return {"check": "bots", "source": src.label, "path": path, "ok": not search,
            "blocked": blocked, "blocked_search": search, "bots": bots}


def render(r: dict) -> str:
    out = [f"\n=== ai-bots-check: {r['source']} (tested path: {r['path']}) ===\n"]
    for category, label in CATEGORY_LABELS:
        group = [b for b in r["bots"] if b["category"] == category]
        if group:
            out.append(f"-- {label} --")
            out += [f"  {b['user_agent']:<24} {b['product']:<32} {b['detail']}"
                    + (f" [{b['note']}]" if b["note"] else "") for b in group]
            out.append("")
    return "\n".join(out)
