"""Search Console queries split between two or more URLs of the same site.

Input: a CSV with query and page together (Search Console API, Looker Studio or
BigQuery), impressions and position. The export of the Search Console interface
separates query and page and does not work here.

Severity: HIGH when the second URL has at least `share` % of the impressions and
the position gap is under 10; MEDIUM when only one holds; LOW when none does.

Limitations: the thresholds are conventions, not limits published by Google, and
two URLs of the same site in the results are not always a problem.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from itertools import combinations

from ..errors import ToolkitError
from ._html import map_columns, thousands, to_number

ALIASES = {
    "query": {"query", "queries", "top queries", "search query", "consulta",
              "consultas", "consultas principais", "consulta de pesquisa"},
    "page": {"page", "pages", "top pages", "url", "landing page", "pagina",
             "paginas", "paginas principais", "pagina de destino"},
    "clicks": {"clicks", "url clicks", "cliques", "cliques no url"},
    "impressions": {"impressions", "impressoes"},
    "position": {"position", "average position", "avg position", "posicao", "posicao media"},
    "sum_top_position": {"sum top position"},
}
ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


def _table(text: str) -> list[list[str]]:
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise ToolkitError("empty file")
    sample = "\n".join(lines[:5])
    sep = ";" if sample.count(";") > sample.count(",") else ","
    if lines[0].count("\t") > lines[0].count(sep):
        sep = "\t"
    try:
        return list(csv.reader(io.StringIO("\n".join(lines)), delimiter=sep))
    except csv.Error as exc:
        raise ToolkitError(f"could not read the CSV: {exc}") from None


def _aggregate(header, rows, decimal, brands):
    cols = map_columns(header, ALIASES)
    missing = [c for c in ("query", "page", "impressions") if c not in cols]
    if "position" not in cols and "sum_top_position" not in cols:
        missing.append("position")
    if missing:
        raise ToolkitError("required column(s) not found: " + ", ".join(missing)
                           + ". Header read: " + " | ".join(header)
                           + ". The file needs the dimensions query + page together "
                             "(API, Looker Studio or BigQuery).")
    data: dict = defaultdict(lambda: [0.0, 0.0, 0.0])  # clicks, impressions, position * impressions
    excluded = 0
    for row in rows:
        if len(row) <= max(cols.values()):
            continue
        query, page = row[cols["query"]].strip(), row[cols["page"]].strip()
        if not query or not page:
            continue
        if any(b in query.lower() for b in brands):
            excluded += 1
            continue
        impressions = to_number(row[cols["impressions"]], decimal)
        entry = data[query, page]
        entry[0] += to_number(row[cols["clicks"]], decimal) if "clicks" in cols else 0.0
        entry[1] += impressions
        if "sum_top_position" in cols:
            entry[2] += to_number(row[cols["sum_top_position"]], decimal) + impressions
        else:
            entry[2] += to_number(row[cols["position"]], decimal) * impressions
    return data, excluded


def _split_queries(data, min_impressions, share):
    by_query: dict = defaultdict(list)
    for (query, page), (clicks, impressions, weighted) in data.items():
        by_query[query].append({"page": page, "clicks": clicks, "impressions": impressions,
                                "position": weighted / impressions if impressions else 0.0})
    found, pairs = [], {}
    for query, urls in by_query.items():
        valid = [u for u in urls if u["impressions"] >= min_impressions]
        if len(valid) < 2:
            continue
        valid.sort(key=lambda u: (-u["impressions"], u["position"]))
        impressions = sum(u["impressions"] for u in valid)
        clicks = sum(u["clicks"] for u in valid)
        for u in valid:
            u["impressions_pct"] = round(100 * u["impressions"] / impressions, 1) if impressions else 0.0
            u["clicks_pct"] = round(100 * u["clicks"] / clicks, 1) if clicks else 0.0
            u["position"] = round(u["position"], 1)
        second = valid[1]["impressions_pct"]
        gap = abs(valid[0]["position"] - valid[1]["position"])
        severity = ("LOW", "MEDIUM", "HIGH")[(second >= share) + (gap < 10)]
        found.append({"query": query, "severity": severity, "urls_count": len(valid), "impressions": impressions,
                      "clicks": clicks, "second_url_share_pct": second, "position_gap": round(gap, 1),
                      "urls": valid})
        for a, b in combinations(sorted(u["page"] for u in valid), 2):
            pair = pairs.setdefault((a, b), {"page_a": a, "page_b": b, "queries": 0, "high": 0,
                                             "impressions": 0.0, "examples": []})
            pair["queries"] += 1
            pair["high"] += severity == "HIGH"
            pair["impressions"] += sum(u["impressions"] for u in valid if u["page"] in (a, b))
            if len(pair["examples"]) < 3:
                pair["examples"].append(query)
    found.sort(key=lambda q: (ORDER[q["severity"]], -q["impressions"]))
    return found, sorted(pairs.values(), key=lambda p: (-p["queries"], -p["high"], -p["impressions"]))


def check(ctx, source: str, min_impressions: float = 10, share: float = 20, brand: str = "",
          decimal: str = "auto") -> dict:
    table = _table(ctx.read_text(source))
    brands = [b.strip().lower() for b in brand.split(",") if b.strip()]
    data, excluded = _aggregate(table[0], table[1:], decimal, brands)
    queries, pairs = _split_queries(data, min_impressions, share)
    count = {s: sum(q["severity"] == s for q in queries) for s in ORDER}
    return {"check": "cannibalization", "source": source, "ok": not count["HIGH"],
            "rows": len(table) - 1, "distinct_queries": len({q for q, _p in data}),
            "brand_rows_excluded": excluded if brands else None,
            "min_impressions": min_impressions, "share": share,
            "count": count, "queries": queries, "pairs": pairs}


def render(r: dict, limit: int = 20) -> str:
    n = r["count"]
    out = [f"\n=== gsc-cannibalization-finder: {r['source']} ===",
           f"{r['rows']} row(s) read, {r['distinct_queries']} distinct query(ies)"
           + (f", {r['brand_rows_excluded']} brand row(s) excluded" if r["brand_rows_excluded"] is not None else ""),
           f"Criterion: 2+ URLs with >= {r['min_impressions']:g} impressions each | "
           f"HIGH = 2nd URL >= {r['share']:g}% of impressions and position gap < 10",
           f"{len(r['queries'])} split query(ies) | HIGH {n['HIGH']} | MEDIUM {n['MEDIUM']} | LOW {n['LOW']} | "
           f"{len(r['pairs'])} pair(s) of URLs\n"]
    if not r["queries"]:
        out.append("  No query split between URLs with these thresholds.")
    for q in r["queries"][:limit]:
        out.append(f"  {q['severity']:<6}  \"{q['query']}\"  {q['urls_count']} URLs, "
                   f"{thousands(q['impressions'])} impr., 2nd URL with {q['second_url_share_pct']:.1f}%, "
                   f"position gap {q['position_gap']:.1f}")
        out += [f"           {u['impressions_pct']:5.1f}% impr. {u['clicks_pct']:5.1f}% clicks  "
                f"pos. {u['position']:5.1f}  {u['page']}" for u in q["urls"]]
    if len(r["queries"]) > limit:
        out.append(f"  ... {len(r['queries']) - limit} more query(ies) (use --limit or --json)")
    if r["pairs"]:
        out.append("\n-- URL PAIRS THAT SPLIT MOST QUERIES --")
        for p in r["pairs"][:limit]:
            out += [f"  {p['queries']} query(ies), {p['high']} HIGH, {thousands(p['impressions'])} impr.",
                    f"      {p['page_a']}\n      {p['page_b']}", "      e.g. " + "; ".join(p["examples"])]
    out.append("\n(A split query is not always a problem: two URLs of the same site in the SERP "
               "can be a good sign. Human review decides.)")
    return "\n".join(out)
