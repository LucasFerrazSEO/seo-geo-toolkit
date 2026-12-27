"""Mechanical citability check of a text, by paragraph and by section.

Paragraphs: length band, opening with a vague pronoun, number with no source in
the same paragraph, filler phrases. Sections (HTML with H2/H3): the first
paragraph must not depend on what came before and should repeat a term of its
heading.

Limitations: the word lists cover Brazilian Portuguese only; in another language
only the length band, part of the number rule and the heading term rule say
something. The bands are conventions of the author, not limits published by a
search engine. It does not judge truth, depth or originality.
"""
from __future__ import annotations

import re

from ..errors import ToolkitError
from ._html import squeeze, strip_tags

VAGUE_PRONOUNS = (
    "isso", "isto", "este", "esse", "esta", "essa", "estes", "esses",
    "estas", "essas", "ele", "ela", "eles", "elas", "aqui", "tais", "tal",
    "disso", "disto", "desse", "dessa", "deste", "desta", "nesse", "nessa",
    "neste", "nesta",
)
FILLERS = (
    "é importante notar", "é importante lembrar", "é importante destacar",
    "é importante ressaltar", "vale ressaltar", "vale destacar",
    "cabe destacar", "no que diz respeito a", "quando se trata de",
    "em constante evolução", "em constante mudança",
    "cada vez mais presente", "desvende", "descubra o poder",
    "libere o poder", "libere todo o potencial", "mergulhe no mundo",
    "papel crucial", "papel fundamental", "papel essencial", "peça-chave",
    "não é preciso dizer", "nem é preciso dizer", "desnecessário dizer",
    "sem mais delongas", "em resumo", "em conclusão", "no final do dia",
    "no final das contas", "vivemos em uma era", "no mundo digital",
    "hoje em dia", "com o avanço da tecnologia", "solução definitiva",
    "solução perfeita", "revolucionário", "de última geração",
    "game changer", "num mundo cada vez mais", "em um mundo cada vez mais",
)
CONTRACTIONS = ("num", "numa", "nuns", "numas", "pra", "pro", "pros", "dum", "duma", "tá")
SOURCE_MARKERS = (
    "segundo ", "de acordo com", "fonte", "estudo", "censo", "pesquisa",
    "levantamento", "relatório", "medição", "medido em", "medida em",
    "aponta", "apontam", "registrad", "divulgad", "publicad", "projeç",
)
SOURCE_NAMES = re.compile(
    r"\b(ibge|fgv|doi|arxiv|zenodo|gartner|semrush|ahrefs|backlinko|"
    r"statista|sebrae|anvisa|receita federal|gsc|search console)\b")
STATISTIC = re.compile(
    r"\d+(?:[.,]\d+)?\s*%|\b\d{1,3}(?:\.\d{3})+\b|"
    r"\b\d+(?:,\d+)?\s+(?:mil|milhão|milhões|bilhão|bilhões)\b")
DEPENDENT_OPENINGS = (
    "além disso", "por isso", "também ", "no entanto", "mas ", "e ",
    "já ", "outro ", "outra ", "assim,", "desse modo", "dessa forma",
    "com isso", "apesar disso", "mesmo assim", "ainda assim", "portanto",
    "logo,", "então ",
)
STOPWORDS = set(
    "o a os as um uma umas uns de do da dos das em no na nos nas por para "
    "com sem que qual quais como quando onde quem e ou seu sua seus suas "
    "mais menos muito sobre entre ser é são está estão tem têm deve devem "
    "pode podem vai vão foi hoje ainda cada todo toda pela pelo pelas "
    "pelos meu minha nem não sim isso esse essa este esta".split())


def paragraphs_of(text: str, is_html: bool) -> list[str]:
    if is_html:
        return [squeeze(strip_tags(p)) for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", text)]
    return [squeeze(b) for b in re.split(r"\n\s*\n", text) if squeeze(b)]


def lint_paragraphs(paragraphs: list[str], min_words: int, max_words: int,
                    contractions: bool, extra_terms: list[str]) -> dict:
    warnings: list[str] = []
    in_band = 0
    fillers = list(FILLERS) + [t.strip().lower() for t in extra_terms if t.strip()]
    for i, p in enumerate(paragraphs, start=1):
        tag, low = f"paragraph {i}", p.lower()
        n = len(re.findall(r"[A-Za-zÀ-ÿ0-9]+", p))
        if n < min_words:
            warnings.append(f"{tag}: {n} words (below {min_words})")
        elif n > max_words:
            warnings.append(f"{tag}: {n} words (above {max_words}, consider splitting)")
        else:
            in_band += 1

        first = re.split(r"(?<=[.!?])\s", low, maxsplit=1)[0].split()
        word = first[0].strip(",.;:") if first else ""
        if word in VAGUE_PRONOUNS:
            warnings.append(f"{tag}: opens with a vague pronoun (\"{word}\"), name the entity")

        found = sorted({m for m in fillers if m in low})
        if found:
            warnings.append(f"{tag}: filler/cliché found: " + ", ".join(found))
        if contractions:
            hits = sorted(c for c in CONTRACTIONS if re.search(rf"\b{c}\b", low))
            if hits:
                warnings.append(f"{tag}: colloquial contraction: " + ", ".join(hits))

        clean = re.sub(r"\b(19|20)\d{2}\b", " ", re.sub(r"R\$\s?[\d.,]+", " ", p))
        if STATISTIC.search(clean) and not (
                any(m in low for m in SOURCE_MARKERS) or SOURCE_NAMES.search(low)):
            warnings.append(f"{tag}: numeric data with no source in the same paragraph")
    return {"paragraphs": len(paragraphs), "in_band": in_band, "warnings": warnings}


def _stems(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-zà-ÿ0-9]+", text.lower()) if w not in STOPWORDS and len(w) >= 3}


def lint_sections(html: str) -> dict:
    parts = re.split(r"(?is)(<h[23][^>]*>.*?</h[23]>)", html)
    warnings: list[str] = []
    in_shape = 0
    total = 0
    for i in range(1, len(parts), 2):
        total += 1
        heading = squeeze(strip_tags(parts[i]))
        m = re.search(r"(?is)<p[^>]*>(.*?)</p>", parts[i + 1])
        first = squeeze(strip_tags(m.group(1))) if m else ""
        if not first:
            warnings.append(f"\"{heading[:50]}\": section with no paragraph (only list/table/image?)")
            continue
        opening = next((c for c in DEPENDENT_OPENINGS if first.lower().startswith(c)), None)
        if opening:
            warnings.append(f"\"{heading[:50]}\": 1st paragraph opens with the connective \"{opening.strip()}\" "
                            "(the section does not survive alone, out of context)")
        wanted = _stems(heading)
        answered = not wanted or bool(wanted & _stems(first))
        if not answered:
            warnings.append(f"\"{heading[:50]}\": 1st paragraph repeats no term of the heading (answer-first)")
        in_shape += answered and not opening
    return {"sections": total, "in_shape": in_shape, "warnings": warnings}


def check(ctx, source: str, min_words: int = 40, max_words: int = 170,
          contractions: bool = False, extra_terms: str = "") -> dict:
    src = ctx.source(source)
    extra = ctx.read_text(extra_terms).splitlines() if extra_terms else []
    paragraphs = paragraphs_of(src.text, src.is_html)
    if not paragraphs:
        raise ToolkitError("no paragraph found in the text")
    result = {"check": "lint", "source": src.label,
              "paragraphs": lint_paragraphs(paragraphs, min_words, max_words, contractions, extra),
              "sections": None}
    if src.is_html:
        sections = lint_sections(src.text)
        result["sections"] = sections if sections["sections"] else None
    result["ok"] = not (result["paragraphs"]["warnings"] or (result["sections"] or {}).get("warnings"))
    return result


def render(r: dict) -> str:
    p = r["paragraphs"]
    out = [f"\n=== citability-lint: {r['source']} ===",
           f"{p['paragraphs']} paragraph(s) | OK {p['in_band']} | WARNING {len(p['warnings'])}\n"]
    out += ["  WARNING  " + w for w in p["warnings"]] or ["  No warning in the mechanical checks."]
    out.append("\n(Mechanical check. Human reading and real evidence are still up to you.)")
    s = r["sections"]
    if s:
        out += [f"\n=== chunk-boundary-lint: {r['source']} ===",
                f"{s['sections']} section(s) | OK {s['in_shape']} | WARNING {len(s['warnings'])}\n"]
        out += ["  WARNING  " + w for w in s["warnings"]] or ["  No warning in the mechanical checks."]
        out.append("\n(Mechanical check of the chunk boundary. Human reading is still needed.)")
    return "\n".join(out)
