"""Sessions and conversions from AI assistants in a GA4 export (CSV).

Counts only the source that GA4 recorded.

Limitations: traffic from an assistant that arrives with no referrer shows up as
direct and is not estimated here, so the number is a floor.
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from urllib.parse import urlsplit

from ..errors import ToolkitError
from ._html import column_key, load_data, map_columns, thousands, to_number

PLATFORMS = ("chatgpt", "perplexity", "gemini", "claude", "copilot", "other-ai")
METRICS = ("sessions", "engaged", "users", "conversions")
ALIASES = {
    "source": {"session source", "session source medium", "origem da sessao", "origem meio da sessao",
               "source", "source medium", "origem", "origem meio"},
    "referrer": {"page referrer", "referenciador da pagina", "referrer", "referenciador"},
    "landing": {"landing page", "landing page query string", "pagina de destino",
                "pagina de destino string de consulta", "pagina de destino e string de consulta"},
    "sessions": {"sessions", "sessoes"},
    "engaged": {"engaged sessions", "sessoes engajadas", "engaged users", "usuarios engajados"},
    "users": {"active users", "usuarios ativos", "total users", "total de usuarios", "users", "usuarios"},
    "conversions": {"key events", "eventos principais", "eventos chave", "conversions", "conversoes"},
}
TOTAL_ROWS = {"total", "totals", "grand total", "totais", "total geral"}


def load_rules() -> tuple[list[tuple[str, str, str]], str]:
    data = load_data("ai_referrers.json")
    rules = [(e["domain"].lower().strip("."), e.get("path_prefix", ""), platform)
             for platform, entries in data["platforms"].items() for e in entries]
    rules.sort(key=lambda r: -len(r[0]))  # gemini.google.com before a possible google.com
    return rules, str(data.get("version", "n/a"))


def _table(text: str):
    """First block (blank lines and # divide them) with a source and a sessions column."""
    blocks: list[list[str]] = [[]]
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            blocks[-1].append(line)
        elif blocks[-1]:
            blocks.append([])
    for block in filter(None, blocks):
        sample = "\n".join(block[:5])
        sep = ";" if sample.count(";") > sample.count(",") else ","
        if block[0].count("\t") > block[0].count(sep):
            sep = "\t"
        try:
            rows = list(csv.reader(io.StringIO("\n".join(block)), delimiter=sep))
        except csv.Error as exc:
            raise ToolkitError(f"could not read the CSV: {exc}") from None
        cols = map_columns(rows[0], ALIASES)
        if ("source" in cols or "referrer" in cols) and "sessions" in cols:
            return rows[0], rows[1:], cols
    raise ToolkitError("no table with a session source (or page referrer) column "
                       "and a sessions column was found in the file")


def split_host(value: str) -> tuple[str, str]:
    v = value.strip().lower().split(" / ")[0].strip()  # "chatgpt.com / referral" -> "chatgpt.com"
    if "://" in v:
        try:
            parts = urlsplit(v)
            return parts.hostname or "", parts.path
        except ValueError:
            return "", ""
    host, slash, rest = v.partition("/")
    return host, slash + rest


def classify(value: str, rules) -> tuple[str, bool]:
    """(platform, ambiguous). Ambiguous: the host matches an entry that needs a path."""
    host, path = split_host(value)
    ambiguous = False
    for domain, prefix, platform in rules if host else ():
        if host == domain or host.endswith("." + domain):
            if not prefix or path.startswith(prefix):
                return platform, False
            ambiguous = ambiguous or not path
    return "", ambiguous


def ga4_regex(rules) -> dict:
    """Regex for a GA4 custom channel group (condition: Session source, matches regex)."""
    by_platform: dict = defaultdict(list)
    left_out = []
    for domain, prefix, platform in rules:
        if prefix:
            left_out.append(domain + prefix)
        else:
            by_platform[platform].append(re.escape(domain))

    def build(domains):
        return r"^(.*\.)?(" + "|".join(sorted(domains)) + r")$"

    return {"all": build([d for p in PLATFORMS for d in by_platform.get(p, [])]),
            "platforms": {p: build(by_platform[p]) for p in PLATFORMS if by_platform.get(p)},
            "not_in_regex": left_out}


def check(ctx, source: str = "", decimal: str = "auto", regex: bool = False) -> dict:
    rules, version = load_rules()
    if regex:
        return {"check": "ai-referrers", "source": "regex", "ok": True, "list_version": version,
                "regex": ga4_regex(rules)}
    if not source:
        raise ToolkitError("give the CSV file exported from GA4, or ask for the regex")
    header, rows, cols = _table(ctx.read_text(source))
    origin_col = cols.get("referrer", cols.get("source"))
    metrics = [m for m in METRICS if m in cols]

    total: dict = defaultdict(float)
    by_platform: dict = {p: defaultdict(float) for p in PLATFORMS}
    hosts: dict = defaultdict(set)
    pages: dict = defaultdict(lambda: {"values": defaultdict(float), "by_platform": defaultdict(float)})
    ambiguous: dict = defaultdict(float)
    read = 0
    for row in rows:
        origin = row[origin_col].strip() if len(row) > origin_col else ""
        if not origin or column_key(origin) in TOTAL_ROWS:
            continue
        read += 1
        values = {m: to_number(row[cols[m]], decimal) if cols[m] < len(row) else 0.0 for m in metrics}
        for m, v in values.items():
            total[m] += v
        platform, unsure = classify(origin, rules)
        if unsure:
            ambiguous[origin] += values["sessions"]
        if not platform:
            continue
        hosts[platform].add(split_host(origin)[0])
        for m, v in values.items():
            by_platform[platform][m] += v
        if "landing" in cols and cols["landing"] < len(row):
            page = pages[row[cols["landing"]].strip() or "(not set)"]
            for m, v in values.items():
                page["values"][m] += v
            page["by_platform"][platform] += values["sessions"]

    ai = {m: sum(by_platform[p][m] for p in PLATFORMS) for m in metrics}

    def pct(part, whole):
        return round(100 * part / whole, 2) if whole else None

    platforms = [{"platform": p, "sources": sorted(hosts[p]), **{m: by_platform[p][m] for m in metrics},
                  "share_of_all_sessions_pct": pct(by_platform[p]["sessions"], total["sessions"]),
                  "share_of_ai_sessions_pct": pct(by_platform[p]["sessions"], ai["sessions"])}
                 for p in PLATFORMS if by_platform[p]["sessions"]]
    platforms.sort(key=lambda r: -r["sessions"])
    landing = sorted(({"landing_page": name, **page["values"],
                       "by_platform": {k: v for k, v in page["by_platform"].items() if v}}
                      for name, page in pages.items()), key=lambda r: -r["sessions"])
    return {"check": "ai-referrers", "source": source, "ok": True, "source_column": header[origin_col],
            "rows": read, "list_version": version, "totals_all": {m: total[m] for m in metrics}, "totals_ai": ai,
            "platforms": platforms, "landing_pages": landing if "landing" in cols else None,
            "ambiguous_sources": dict(ambiguous)}


def _share(part: float, whole: float) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def render(r: dict, limit: int = 10) -> str:
    if "regex" in r:
        rx = r["regex"]
        out = ["# All AI platforms (condition: Session source, matches regex)", rx["all"], "\n# Per platform"]
        out += [f"{p}: {x}" for p, x in rx["platforms"].items()]
        if rx["not_in_regex"]:
            out.append("\n# Not in the regex (they depend on the referrer path, which the source does not carry): "
                       + ", ".join(rx["not_in_regex"]))
        return "\n".join(out)
    total, ai = r["totals_all"], r["totals_ai"]
    columns = [(m, w) for m, w in (("engaged", 8), ("users", 10), ("conversions", 7)) if m in total]
    names = {"engaged": "engag.", "users": "users", "conversions": "conv."}
    out = [f"\n=== ai-referrer-report: {r['source']} ===",
           f"Source column: \"{r['source_column']}\" | {r['rows']} row(s) | domain list version {r['list_version']}",
           f"Sessions in the file: {thousands(total['sessions'])} | from AI: {thousands(ai['sessions'])} "
           f"({_share(ai['sessions'], total['sessions'])})"
           + (f" | AI conversions: {thousands(ai['conversions'])} of {thousands(total['conversions'])}"
              if "conversions" in total else ""),
           "\n-- PER PLATFORM --"]
    if r["platforms"]:
        out.append(f"  {'platform':<11}{'sessions':>9}{'% total':>9}{'% AI':>8}"
                   + "".join(f"{names[m]:>{w}}" for m, w in columns) + "  sources")
    else:
        out.append("  No session with an AI assistant as source in the file.")
    for p in r["platforms"]:
        out.append(f"  {p['platform']:<11}{thousands(p['sessions']):>9}"
                   f"{_share(p['sessions'], total['sessions']):>9}{_share(p['sessions'], ai['sessions']):>8}"
                   + "".join(f"{thousands(p[m]):>{w}}" for m, w in columns) + "  " + ", ".join(p["sources"]))
    if r["landing_pages"]:
        out.append(f"\n-- LANDING PAGES WITH MOST AI SESSIONS (top {limit}) --")
        for page in r["landing_pages"][:limit]:
            detail = ", ".join(f"{k} {thousands(v)}" for k, v in
                               sorted(page["by_platform"].items(), key=lambda kv: -kv[1]))
            conversions = f", {thousands(page['conversions'])} conv." if "conversions" in total else ""
            out.append(f"  {thousands(page['sessions']):>6} sessions{conversions}  {page['landing_page']}  ({detail})")
    elif r["landing_pages"] is None:
        out.append("\n(No landing page column in the file: page ranking not generated.)")
    if r["ambiguous_sources"]:
        out.append("\n-- AMBIGUOUS SOURCES (AI host that requires a path, not classified) --")
        out += [f"  {o}: {thousands(s)} session(s)"
                for o, s in sorted(r["ambiguous_sources"].items(), key=lambda kv: -kv[1])]
    out.append("\n(Only the source recorded by GA4. AI traffic that arrives with no referrer "
               "shows up as direct and is not estimated here: the number is a floor.)")
    return "\n".join(out)
