"""Small text helpers shared by the checks."""
from __future__ import annotations

import json
import re
import unicodedata
from importlib import import_module
from pathlib import Path

from ..errors import ToolkitError

DATA = Path(__file__).resolve().parent.parent / "data"
JSONLD_BLOCK = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
# Label in the text output -> value of the "categoria" field in ai_bots.json
CATEGORIES = {"search": "busca", "training": "treinamento", "other": "outros"}
CATEGORY_LABELS = (("search", "AI SEARCH"), ("training", "TRAINING AND COLLECTION"),
                   ("other", "OTHER PURPOSE"))


def strip_tags(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return re.sub(r"(?s)<[^>]+>", " ", html)


def squeeze(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def load_data(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def load_bots(category: str = "") -> list[dict]:
    bots = load_data("ai_bots.json")["bots"]
    return [b for b in bots if b["categoria"] == CATEGORIES[category]] if category else bots


def category_of(bot: dict) -> str:
    return next((k for k, v in CATEGORIES.items() if v == bot["categoria"]), "other")


def need(module: str):
    """Import an optional dependency, or say how to install it."""
    try:
        return import_module(module)
    except ImportError:
        raise ToolkitError('this check needs the optional packages: pip install "seo-geo-toolkit[html] @ '
                           'git+https://github.com/LucasFerrazSEO/seo-geo-toolkit"') from None


def column_key(name: str) -> str:
    """Column name in lower case, with no accent and no punctuation."""
    name = unicodedata.normalize("NFKD", name.strip().lstrip("\ufeff"))
    name = "".join(c for c in name if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def map_columns(header: list[str], aliases: dict[str, set]) -> dict[str, int]:
    found: dict[str, int] = {}
    for i, name in enumerate(header):
        key = column_key(name)
        for field, names in aliases.items():
            if key in names and field not in found:
                found[field] = i
    return found


def to_number(value: str, decimal: str = "auto") -> float:
    """Convert '1.234', '1,234', '11,3', '5,6%' or '3.0' to float."""
    s = re.sub(r"[%\s\u00a0\u202f]", "", value or "")
    if not s or s in {"-", "--"}:
        return 0.0
    if decimal == "comma":
        s = s.replace(".", "").replace(",", ".")
    elif decimal == "dot":
        s = s.replace(",", "")
    elif "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+", s) else s.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def thousands(n: float) -> str:
    return f"{int(round(n)):,}"
