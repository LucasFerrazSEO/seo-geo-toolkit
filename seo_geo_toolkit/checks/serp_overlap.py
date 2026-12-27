"""Organic URLs that two or more searches share, and the dominant page type.

Input, one per search: a JSON file with a list of URLs or with
{"organic": [{"link": ..., "title": ...}]}. The check fetches no search result.

Limitations: the thresholds are a convention of the author, with no external
source (4 or more shared URLs = same group, 2 or 3 = borderline, 0 or 1 =
separate). The page type is a guess from URL and title, with patterns written
mostly for Brazilian results: check by hand before deciding.
"""
from __future__ import annotations

import collections
import itertools
import json
import os
import re

from ..errors import ToolkitError

VERDICTS = {"same-group": "SAME GROUP (one page can serve both)",
            "borderline": "BORDERLINE (decide by intent and dominant page type)",
            "separate": "SEPARATE GROUPS (different pages)"}
DIRECTORIES = ("clutch.co", "getninjas", "workana", "99freelas", "sortlist", "goodfirms",
               "reclameaqui", "apontador", "yelp", "guiamais", "telelistas", "econodata", "cnpj.",
               "linkedin.com", "facebook.com", "instagram.com", "google.com/maps", "doctoralia",
               "jusbrasil", "solutudo", "empresaqui", "casadosdados")
CITIES = ("belo-horizonte", "belo horizonte", "sao-paulo", "são paulo", "rio-de-janeiro",
          "rio de janeiro", "curitiba", "porto-alegre", "porto alegre", "brasilia", "brasília",
          "salvador", "fortaleza", "recife", "goiania", "goiânia", "campinas", "manaus",
          "florianopolis", "florianópolis", "vitoria", "vitória")
SERVICE = (r"(servico|servicos|services?|solucoes|solutions|planos|precos|pricing|orcamento|contato|"
           r"agencia|agency|consultoria|consulting)")


def normalize(url: str) -> str:
    url = re.sub(r"^https?://(www\.)?", "", (url or "").strip().lower())
    return url.split("#", 1)[0].split("?", 1)[0].rstrip("/")


def page_type(link: str, title: str) -> str:
    u, t = (link or "").lower(), (title or "").lower()
    path = re.sub(r"^https?://[^/]+", "", u).split("?")[0].strip("/")
    if any(d in u for d in DIRECTORIES):
        return "directory or marketplace"
    if re.search(r"\b(\d+|top)\s+(melhores|maiores|principais)\b|\bmelhores\b|\branking\b|\bvs\.?\b| x |compar", t):
        return "list or comparison"
    if (re.search(r"/(ferramenta|ferramentas|tools?|gerador|calculadora|checker)\b", u)
            or re.search(r"\b(gerador|calculadora|checker|ferramenta grátis|ferramenta gratuita|online grátis)\b", t)):
        return "tool"
    if ("wikipedia.org" in u or re.search(r"/(glossario|dicionario|significado|definicao)\b", u)
            or re.search(r"^o que (é|e) |: o que (é|e)|significado", t)):
        return "glossary"
    if re.search(r"guia (completo|definitivo|prático|pratico)|passo a passo", t):
        return "long guide"
    if re.search(r"/(blog|artigos?|noticias?|news|conteudos?)/", f"/{path}/") or re.search(r"/20\d\d/", u):
        return "post"
    if any(c in u or c in t for c in CITIES):
        return "local page"
    return "service" if path == "" or re.search(SERVICE, path) else "n/a"


def _read(ctx, source: str) -> list[dict]:
    try:
        data = json.loads(ctx.read_text(source))
    except ValueError as exc:
        raise ToolkitError(f"{source}: invalid JSON ({exc})") from None
    items = data.get("organic", []) if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ToolkitError(f"{source}: expected a list of URLs or an \"organic\" list")
    rows = [i if isinstance(i, dict) else {"link": i} for i in items[:10]]
    return [r for r in rows if isinstance(r.get("link"), str) and r["link"].strip()]


def _dominant(rows: list[dict]) -> dict | None:
    if not any(r.get("title") for r in rows):
        return None
    types = [page_type(r["link"], str(r.get("title") or "")) for r in rows]
    counts = collections.Counter(t for t in types if t != "n/a")
    if not counts:
        return {"type": None, "count": 0, "band": None, "types": {}, "unclassified": len(types)}
    kind, n = counts.most_common(1)[0]
    return {"type": kind, "count": n, "band": "consensus" if n >= 6 else "mixed" if n >= 4 else "fragmented",
            "types": dict(counts.most_common()), "unclassified": types.count("n/a")}


def check(ctx, sources: list, min_shared: int = 4) -> dict:
    if len(sources) < 2:
        raise ToolkitError("give at least two files, one per search")
    searches: dict[str, dict] = {}
    for source in sources:
        label = os.path.splitext(os.path.basename(source.replace("\\", "/")))[0]
        if label in searches:
            label = source
        rows = _read(ctx, source)
        searches[label] = {"label": label, "urls": [normalize(r["link"]) for r in rows],
                           "dominant_type": _dominant(rows)}
    pairs = []
    for a, b in itertools.combinations(searches.values(), 2):
        shared = [u for u in a["urls"] if u in set(b["urls"])]
        verdict = "same-group" if len(shared) >= min_shared else "borderline" if len(shared) >= 2 else "separate"
        pairs.append({"a": a["label"], "b": b["label"], "shared": len(shared), "verdict": verdict, "urls": shared})
    return {"check": "serp-overlap", "source": list(sources), "ok": True, "min_shared": min_shared,
            "searches": list(searches.values()), "pairs": pairs}


def render(r: dict) -> str:
    out = [f"{s['label']}: {len(s['urls'])} organic URLs" for s in r["searches"]]
    for p in r["pairs"]:
        out.append(f"\n{p['a']} x {p['b']}: {p['shared']}/10 shared -> {VERDICTS[p['verdict']]}")
        out += [f"  = {u}" for u in p["urls"]]
    typed = [s for s in r["searches"] if s["dominant_type"]]
    if typed:
        out.append("\nDominant page type (guess from URL and title):")
    for s in typed:
        d = s["dominant_type"]
        if not d["type"]:
            out.append(f"{s['label']}: no classification possible ({d['unclassified']} results)")
            continue
        out.append(f"{s['label']}: {d['type']} {d['count']}/10 ({d['band']}) | "
                   + ", ".join(f"{t} {c}" for t, c in d["types"].items())
                   + (f" | n/a {d['unclassified']} (classify by hand)" if d["unclassified"] else ""))
    return "\n".join(out)
