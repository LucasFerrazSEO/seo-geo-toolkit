"""Integrity of a JSON-LD @graph: missing or duplicated @id, reference to a node
that does not exist, orphan node, FAQPage that does not point to a Question.

Limitations: structure and references only. It does not validate the schema.org
vocabulary or the rich result rules of a type. An orphan is a warning: some
entities are legitimately on their own.
"""
from __future__ import annotations

import json

from ..errors import ToolkitError
from ._html import JSONLD_BLOCK

EXTERNAL = ("https://schema.org", "http://schema.org", "https://doi.org")


def blocks_of(text: str, is_json: bool) -> tuple[list, int]:
    """JSON-LD documents and how many blocks could not be parsed."""
    if is_json:
        return [json.loads(text)], 0
    docs, broken = [], 0
    for block in JSONLD_BLOCK.findall(text):
        try:
            docs.append(json.loads(block))
        except ValueError:
            broken += 1
    return docs, broken


def graph_of(doc) -> list[dict]:
    nodes = doc if isinstance(doc, list) else doc.get("@graph", [doc]) if isinstance(doc, dict) else []
    return [n for n in (nodes if isinstance(nodes, list) else [nodes]) if isinstance(n, dict)]


def collect(value, refs: set) -> None:
    if isinstance(value, dict):
        if set(value) == {"@id"}:
            refs.add(str(value["@id"]))
            return
        for v in value.values():
            collect(v, refs)
    elif isinstance(value, list):
        for v in value:
            collect(v, refs)


def _is(node: dict, kind: str) -> bool:
    found = node.get("@type")
    return kind in found if isinstance(found, list) else found == kind


def check_graph(graph: list[dict], label: str, external: tuple) -> tuple[list, list, int, int]:
    errors, warnings = [], []
    ids: dict[str, dict] = {}
    for node in graph:
        oid = node.get("@id")
        if not oid:
            errors.append(f"[{label}] node without @id (type {node.get('@type', '?')})")
        elif str(oid) in ids:
            errors.append(f"[{label}] duplicated @id: {oid}")
        else:
            ids[str(oid)] = node

    refs: set = set()
    collect(graph, refs)
    errors += [f"[{label}] dangling reference (points to a node that does not exist): {ref}"
               for ref in sorted(refs) if ref not in ids and not ref.startswith(external)]

    outgoing = {}
    for oid, node in ids.items():
        own: set = set()
        collect(node, own)
        outgoing[oid] = (own - {oid}) & set(ids)
    referenced = set().union(*outgoing.values()) if outgoing else set()
    warnings += [f"[{label}] possible orphan node: {oid} (type {node.get('@type', '?')})"
                 for oid, node in ids.items() if not outgoing[oid] and oid not in referenced]

    for oid, node in ids.items():
        if not _is(node, "FAQPage"):
            continue
        parts = node.get("hasPart") or node.get("mainEntity") or []
        targets = [str(p["@id"]) for p in ([parts] if isinstance(parts, dict) else parts)
                   if isinstance(p, dict) and "@id" in p]
        if not targets:
            warnings.append(f"[{label}] FAQPage {oid} has no hasPart/mainEntity pointing to questions")
        for target in targets:
            if target not in ids:
                errors.append(f"[{label}] FAQPage {oid} points to a question that does not exist: {target}")
            elif not _is(ids[target], "Question"):
                warnings.append(f"[{label}] FAQPage {oid} points to a node that is not a Question: {target}")
    return errors, warnings, len(ids), len(refs)


def check(ctx, sources: list, allow_external: list | None = None) -> dict:
    external = EXTERNAL + tuple(allow_external or ())
    errors, warnings, graphs = [], [], []
    for source in sources:
        try:
            src = ctx.source(source)
            docs, broken = blocks_of(src.text, src.is_json)
        except ValueError as exc:
            errors.append(f"{source}: invalid JSON ({exc})")
            continue
        except ToolkitError as exc:
            if len(sources) == 1:
                raise
            errors.append(str(exc))
            continue
        if broken:
            warnings.append(f"{source}: {broken} JSON-LD block(s) with invalid JSON, skipped")
        if not docs:
            warnings.append(f"{source}: no JSON-LD block found")
        for i, doc in enumerate(docs):
            label = source if len(docs) == 1 else f"{source}#{i}"
            e, w, nodes, refs = check_graph(graph_of(doc), label, external)
            errors += e
            warnings += w
            graphs.append({"label": label, "ok": not e, "nodes": nodes, "references": refs})
    return {"check": "jsonld", "source": list(sources), "ok": not errors, "graphs": graphs,
            "errors": errors, "warnings": warnings}


def render(r: dict) -> str:
    out = [f"  ok  {g['label']}: {g['nodes']} node(s), {g['references']} reference(s)"
           for g in r["graphs"] if g["ok"]]
    out += [f"\n=== jsonld-graph-check: {len(r['graphs'])} graph(s) in {len(r['source'])} file(s) ===",
            f"ERRORS {len(r['errors'])} | WARNINGS {len(r['warnings'])}\n"]
    out += ["  ERROR   " + e for e in r["errors"]] + ["  WARNING " + w for w in r["warnings"]]
    return "\n".join(out)
