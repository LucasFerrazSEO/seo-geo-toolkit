"""FAQ questions visible on the page against the Question nodes of the FAQPage.

Visible questions are H2 to H4 headings that end in "?" after a heading that
marks the FAQ section. Google stopped showing the FAQ rich result on 2026-05-07;
the check is about consistency between text and markup.

Limitations: compares presence and wording of the question, not the answer.
"""
from __future__ import annotations

import json
import re

from ._html import JSONLD_BLOCK, squeeze, strip_tags

DEFAULT_MARKERS = "perguntas frequentes,faq,dúvidas frequentes,frequently asked questions,preguntas frecuentes"


def _key(text: str) -> str:
    return re.sub(r"[^\w]+", "", squeeze(text).lower())


def visible_questions(html: str, markers: list[str]) -> list[str]:
    parts = re.split(r"(?is)(<h[234][^>]*>.*?</h[234]>)", html)
    questions, inside = [], False
    for i in range(1, len(parts), 2):
        text = squeeze(strip_tags(parts[i]))
        low = text.lower().rstrip("?").strip()
        if any(low == m or low.startswith(m + " ") for m in markers):
            inside = True
        elif inside and text.endswith("?"):
            questions.append(text)
    return questions


def _types(node: dict) -> list:
    kind = node.get("@type")
    return kind if isinstance(kind, list) else [kind]


def schema_questions(html: str) -> list[str]:
    questions = []
    for block in JSONLD_BLOCK.findall(html):
        try:
            doc = json.loads(block)
        except ValueError:
            continue
        graph = []
        for d in doc if isinstance(doc, list) else [doc]:
            if isinstance(d, dict):
                graph += d["@graph"] if isinstance(d.get("@graph"), list) else [d]
        graph = [n for n in graph if isinstance(n, dict)]
        by_id = {n["@id"]: n for n in graph if isinstance(n.get("@id"), str)}
        for node in graph:
            if "FAQPage" not in _types(node):
                continue
            parts = node.get("mainEntity") or node.get("hasPart") or []
            for p in [parts] if isinstance(parts, dict) else parts:
                if isinstance(p, dict) and isinstance(p.get("@id"), str) and p["@id"] in by_id:
                    p = by_id[p["@id"]]
                if isinstance(p, dict) and p.get("name"):
                    questions.append(squeeze(str(p["name"])))
    return questions


def check(ctx, source: str, faq_marker: str = DEFAULT_MARKERS) -> dict:
    src = ctx.source(source)
    markers = [m.strip().lower() for m in faq_marker.split(",") if m.strip()]
    visible, schema = visible_questions(src.text, markers), schema_questions(src.text)
    keys_visible, keys_schema = {_key(q): q for q in visible}, {_key(q): q for q in schema}
    only_visible = [q for k, q in keys_visible.items() if k not in keys_schema]
    only_schema = [q for k, q in keys_schema.items() if k not in keys_visible]
    return {"check": "faq-parity", "source": src.label, "visible": visible, "in_schema": schema,
            "missing_from_schema": only_visible, "missing_from_page": only_schema,
            "ok": not (only_visible or only_schema)}


def render(r: dict) -> str:
    out = [f"\n=== faq-schema-parity-check: {r['source']} ===",
           f"visible: {len(r['visible'])} | in schema: {len(r['in_schema'])}\n"]
    if not r["visible"] and not r["in_schema"]:
        return "\n".join(out + ["No question found (neither visible nor in the schema). Check --faq-marker."])
    out += [f"  WARNING  visible on the page, missing from the FAQPage: \"{q[:70]}\"" for q in r["missing_from_schema"]]
    out += [f"  WARNING  in the FAQPage, missing from the visible page: \"{q[:70]}\"" for q in r["missing_from_page"]]
    if r["ok"]:
        out.append("  Full parity: every visible question is in the schema, and vice versa.")
    return "\n".join(out)
