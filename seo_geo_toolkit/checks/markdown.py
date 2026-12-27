"""What is left of a page, as markdown, after the interface is removed: an
approximation of what a crawler that does not run JavaScript can read.

Limitations: the noise removal goes by common tag, class and id names. On an
unusual page some noise may stay or real content may be cut.
"""
from __future__ import annotations

import re

from ._html import need

DROPPED_TAGS = ["script", "style", "noscript", "header", "footer", "nav", "form", "aside"]
NOISE = re.compile(
    r"(menu|breadcrumb|cookie|offcanvas|sidebar|widget|site-header|"
    r"site-footer|related|cta|whatsapp|social|share|depoiment|review|"
    r"testimonial|avaliac|estrela)", re.I)


def _parser(bs4) -> str:
    try:
        bs4.BeautifulSoup("<i></i>", "lxml")
        return "lxml"
    except bs4.FeatureNotFound:
        return "html.parser"


def convert(html: str) -> dict:
    bs4, markdownify = need("bs4"), need("markdownify")
    soup = bs4.BeautifulSoup(html, _parser(bs4))
    title = (soup.title.get_text() if soup.title else "").strip()
    description = ""
    for attrs in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            description = tag["content"].strip()
            break
    for tag in soup(DROPPED_TAGS):
        tag.decompose()
    for name in ("class", "id"):
        for el in soup.find_all(attrs={name: NOISE}):
            if not el.decomposed and el.name not in ("html", "body", "main", "article"):
                el.decompose()
    text = markdownify.markdownify(str(soup.body or soup), heading_style="ATX")
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return {"title": title, "meta_description": description, "words": len(text.split()), "markdown": text}


def check(ctx, source: str) -> dict:
    src = ctx.source(source)
    result = convert(src.text)
    return {"check": "markdown", "source": src.label, "ok": result["words"] > 0, **result}


def render(r: dict) -> str:
    return r["markdown"] + f"\n--- {r['words']} word(s) left ---"
