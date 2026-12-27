"""Measures how similar the pages of a site are to one another, after removing the
interface and the text the template repeats on every page.

Reads a sitemap, a text file with one URL per line or a folder of HTML files,
extracts the main body of each page and drops the blocks and sentences present in
many pages (boilerplate). Three readings:

- page x page: cosine of TF-IDF, on the full body and without boilerplate. In large
  sets, MinHash/LSH picks the candidate pairs;
- section x section: the same measure between the H2 blocks of different pages;
- title and H1: Jaccard of word bigrams and trigrams, without the brand suffix.

Includes stopwords for Portuguese and English and a simplified RSLP stemmer for
Portuguese.

Limitations: JavaScript is not run. Noise removal is heuristic and may cut real
content on unusual pages. Lexical similarity is not a judgment of quality or of
search intent. The thresholds are adjustable starting points: Google does not
publish a duplication percentage, and none of these numbers is a Google limit.
"""
from __future__ import annotations

import hashlib
import math
import os
import random
import re
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlparse
from xml.etree.ElementTree import ParseError

from .. import net
from ..context import is_url
from ..errors import ToolkitError
from ._html import need

TITLE = "sitemap-similarity-check"
TIMEOUT = 30
SITEMAP_BYTES = 60_000_000
MAX_SITEMAPS = 500

DROPPED_TAGS = ["script", "style", "noscript", "template", "svg", "iframe",
                "nav", "form", "aside", "button", "select"]
NOISE_CLASSES = re.compile(
    r"(menu|navbar|breadcrumb|cookie|consent|offcanvas|sidebar|widget|"
    r"share|sharing|social|skip-link|popup|modal|newsletter)",
    re.I,
)
NOISE_ROLES = re.compile(r"navigation|banner|contentinfo|complementary", re.I)
PROTECTED = {"html", "body", "main", "article"}
BLOCKS = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre",
          "td", "th", "dt", "dd", "figcaption"]
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

STOP_PT = set("""
a à ao aos aquela aquelas aquele aqueles aquilo as às até com como da das de
dela delas dele deles depois do dos e é ela elas ele eles em entre era eram
essa essas esse esses esta está estão estas estava este estes eu foi foram
há isso isto já lhe lhes mais mas me mesmo meu meus minha minhas muito na nas
não nem no nos nós nossa nossas nosso nossos num numa o os ou para pela pelas
pelo pelos por qual quando que quem se sem ser será seu seus só sua suas também
te tem têm ter teu tua um uma umas uns você vocês vos cada sobre sob após
porque pois então ainda assim onde como tudo todo toda todos todas outro outra
outros outras seja são sendo sido tinha tinham fazer faz feito pode podem
deve devem vai vão bem aqui ali lá
""".split())
STOP_EN = set("""
a about above after again against all am an and any are as at be because been
before being below between both but by can could did do does doing down during
each few for from further had has have having he her here hers herself him
himself his how i if in into is it its itself just me more most my myself no
nor not now of off on once only or other our ours ourselves out over own same
she should so some such than that the their theirs them themselves then there
these they this those through to too under until up very was we were what when
where which while who whom why will with would you your yours yourself
yourselves also may might must shall us get got
""".split())


# ---------------------------------------------------------------------------
# Simplified RSLP stemmer (Orengo and Huyck, 2001), a subset of the rules.
# Each rule: (suffix, minimum stem length, replacement, exceptions)
# ---------------------------------------------------------------------------
R_PLURAL = [
    ("ns", 1, "m", ()), ("ões", 3, "ão", ()), ("ães", 1, "ão", ("mães",)),
    ("ais", 1, "al", ("cais", "mais")), ("éis", 2, "el", ()), ("eis", 2, "el", ()),
    ("óis", 2, "ol", ()), ("is", 2, "il", ("lápis", "cais", "mais", "pois", "depois", "dois", "leis")),
    ("les", 3, "l", ()), ("res", 3, "r", ()),
    ("s", 2, "", ("aliás", "pires", "lápis", "cais", "mais", "mas", "menos", "férias",
                  "gás", "atrás", "através", "país", "após", "ambas", "ambos", "ônibus", "vírus")),
]
R_FEMININE = [
    ("ona", 3, "ão", ()), ("ã", 2, "ão", ()), ("ora", 3, "or", ()), ("na", 4, "no", ()),
    ("inha", 3, "inho", ()), ("esa", 3, "ês", ("mesa", "empresa", "presa", "defesa", "despesa", "surpresa", "princesa")), ("osa", 3, "oso", ()), ("íaca", 3, "íaco", ()),
    ("ica", 3, "ico", ()), ("ada", 2, "ado", ()), ("ida", 3, "ido", ()), ("ída", 3, "ido", ()),
    ("ima", 3, "imo", ()), ("iva", 3, "ivo", ()), ("eira", 3, "eiro", ()),
]
R_ADVERB = [("mente", 4, "", ())]
R_DEGREE = [
    ("díssimo", 5, "", ()), ("abilíssimo", 5, "", ()), ("íssimo", 3, "", ()), ("ésimo", 3, "", ()),
    ("érrimo", 4, "", ()), ("zinho", 2, "", ()), ("quinho", 4, "c", ()), ("uinho", 4, "", ()),
    ("adinho", 3, "", ()), ("inho", 3, "", ()), ("alhão", 4, "", ()), ("uça", 4, "", ()),
    ("aço", 4, "", ()), ("aça", 4, "", ()), ("adão", 4, "", ()), ("idão", 4, "", ()),
    ("zão", 2, "", ()), ("arrão", 4, "", ()), ("zito", 2, "", ()), ("ito", 3, "", ()),
]
R_NOUN = [
    ("encialista", 4, "", ()), ("alista", 5, "", ()), ("agem", 3, "", ()), ("iamento", 4, "", ()),
    ("amento", 3, "", ()), ("imento", 3, "", ()), ("uamento", 4, "", ()), ("alizado", 4, "", ()),
    ("atizado", 4, "", ()), ("izado", 5, "", ()), ("ativo", 4, "", ()), ("tivo", 4, "", ()),
    ("ivo", 4, "", ()), ("ado", 2, "", ()), ("ido", 3, "", ()), ("ador", 3, "", ()),
    ("edor", 3, "", ()), ("idor", 4, "", ()), ("dor", 4, "", ()), ("sor", 4, "", ()),
    ("atória", 5, "", ()), ("tor", 3, "", ()), ("ante", 2, "", ()), ("ância", 3, "", ()),
    ("ência", 3, "", ()), ("ista", 4, "", ()), ("ismo", 3, "", ()), ("ização", 5, "", ()),
    ("ação", 3, "", ()), ("ução", 3, "", ()), ("ável", 2, "", ()), ("ível", 5, "", ()),
    ("idade", 4, "", ()), ("eza", 3, "", ()), ("ez", 4, "", ()), ("ual", 3, "", ()),
    ("ial", 3, "", ()), ("al", 4, "", ()), ("ário", 3, "", ()), ("ério", 6, "", ()),
    ("ês", 4, "", ()), ("vel", 5, "", ()), ("ico", 4, "", ()), ("oso", 3, "", ()),
    ("esco", 4, "", ()), ("ente", 4, "", ()), ("eiro", 3, "", ()), ("ão", 3, "", ()),
]
R_VERB = [
    ("aríamos", 2, "", ()), ("eríamos", 2, "", ()), ("iríamos", 3, "", ()), ("ássemos", 2, "", ()),
    ("êssemos", 2, "", ()), ("íssemos", 3, "", ()), ("aremos", 2, "", ()), ("eremos", 2, "", ()),
    ("iremos", 3, "", ()), ("ávamos", 2, "", ()), ("íamos", 3, "", ()), ("aram", 2, "", ()),
    ("eram", 3, "", ()), ("iram", 3, "", ()), ("avam", 2, "", ()), ("arem", 2, "", ()),
    ("erem", 3, "", ()), ("irem", 3, "", ()), ("ando", 2, "", ()), ("endo", 3, "", ()),
    ("indo", 3, "", ()), ("ondo", 3, "", ()), ("amos", 2, "", ()), ("emos", 2, "", ()),
    ("imos", 3, "", ()), ("ar", 2, "", ()), ("er", 2, "", ()), ("ir", 3, "", ()),
    ("ou", 3, "", ()), ("am", 2, "", ()), ("em", 2, "", ()), ("ei", 3, "", ()),
    ("iu", 3, "", ()), ("eu", 3, "", ()), ("ia", 3, "", ()), ("ou", 2, "", ()),
]
R_VOWEL = [("a", 3, "", ()), ("e", 3, "", ()), ("o", 3, "", ())]

RE_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
RE_SENTENCE = re.compile(r"(?<=[.!?])\s+")
RE_TITLE_SEPARATOR = re.compile(r"\s+[|\-–—·:»]\s+")


def _apply(word: str, rules: list) -> tuple[str, bool]:
    for suffix, minimum, replacement, exceptions in rules:
        if word.endswith(suffix) and len(word) - len(suffix) >= minimum and word not in exceptions:
            return word[: len(word) - len(suffix)] + replacement, True
    return word, False


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


@lru_cache(maxsize=100_000)
def _stem(word: str) -> str:
    if len(word) > 3:
        if word.endswith("s"):
            word, _ = _apply(word, R_PLURAL)
        if word.endswith("a"):
            word, _ = _apply(word, R_FEMININE)
        word, _ = _apply(word, R_DEGREE)
        word, _ = _apply(word, R_ADVERB)
        for rules in (R_NOUN, R_VERB, R_VOWEL):  # stops at the first group that changes the word
            word, changed = _apply(word, rules)
            if changed:
                break
    return _strip_accents(word)


def _words(text: str) -> list[str]:
    return RE_WORD.findall(text.lower())


def _terms(text: str, lang: str) -> list[str]:
    """Words without stopwords, stemmed when the language is pt."""
    stop = STOP_PT if lang == "pt" else STOP_EN
    kept = [w for w in _words(text) if w not in stop and len(w) >= 2]
    return [_stem(w) for w in kept] if lang == "pt" else kept


# ------------------------------------------------------------------ network
class _Client:
    """Session with a delay between requests and one retry after HTTP 429."""

    def __init__(self, ctx, delay: float):
        self.ctx = ctx
        self.delay = delay
        self.failures: list[tuple[str, str]] = []
        self.notes: list[str] = []
        self.stopped = ""  # message of the request or time limit, once reached
        self._session = None
        self._last = 0.0

    def get(self, url: str, **kw) -> net.Response | None:
        if self._session is None:
            self._session = self.ctx.session(net.USER_AGENT)
        for attempt in (1, 2):
            missing = self.delay - (time.monotonic() - self._last)
            if missing > 0:
                self._session.pause(missing)
            try:
                r = self._session.get(url, timeout=TIMEOUT, **kw)
            except net.RequestLimit as exc:
                self.stopped = str(exc)
                raise
            except net.RequestException as exc:
                self.failures.append((url, f"network error: {net.reason(exc)}"))
                return None
            finally:
                self._last = time.monotonic()
            if r.status_code == 429 and attempt == 1:
                ra = r.headers.get("Retry-After", "")
                pause = max(5, min(int(ra) if ra.isdigit() else 30, 120))
                self.notes.append(f"429 at {url}: waiting {pause}s and trying once more")
                self._session.pause(pause)
                continue
            if r.status_code == 429:
                self.failures.append((url, "429 (rate limit), increase --delay"))
                return None
            return r
        return None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _read_sitemap(client: _Client, url: str, visited: set[str], locs: list[str]) -> None:
    """Appends to locs, so that a stopped run keeps what was read."""
    if url in visited or len(visited) >= MAX_SITEMAPS:
        return
    visited.add(url)
    r = client.get(url, max_bytes=SITEMAP_BYTES)
    if r is None or r.status_code != 200:
        if r is not None:
            client.failures.append((url, f"sitemap returned {r.status_code}"))
        return
    if urlparse(url).path.endswith("robots.txt"):
        for f in re.findall(r"(?im)^\s*sitemap:\s*(\S+)", r.text):
            _read_sitemap(client, f.strip(), visited, locs)
        return
    try:
        root = net.parse_xml(net.gunzip(r.content) if r.content[:2] == b"\x1f\x8b" else r.content)
    except (ParseError, ToolkitError) as exc:
        client.failures.append((url, f"invalid XML: {exc}"))
        return
    is_index = _local_name(root.tag) == "sitemapindex"
    for item in root:
        loc = next((c.text for c in item if _local_name(c.tag) == "loc" and c.text), None)
        if loc and is_index:
            _read_sitemap(client, loc.strip(), visited, locs)
        elif loc:
            locs.append(loc.strip())


# -------------------------------------------------- main body extraction
def _html_reader():
    """BeautifulSoup with lxml when it is installed, else with html.parser."""
    soup = need("bs4").BeautifulSoup
    try:
        soup("<i></i>", "lxml")
        parser = "lxml"
    except Exception:  # noqa: BLE001
        parser = "html.parser"
    return lambda html: soup(html, parser)


@dataclass
class _Page:
    url: str
    title: str = ""
    h1: str = ""
    blocks: list[tuple[str, str]] = field(default_factory=list)  # (tag, text)
    full_body: str = ""
    body: str = ""  # without boilerplate
    full_words: int = 0
    words: int = 0
    sections: list[tuple[str, str]] = field(default_factory=list)  # (heading, text)


def _text_of(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


def _extract(url: str, html: str, read) -> _Page:
    soup = read(html)
    page = _Page(url=url)
    page.title = _text_of(soup.title) if soup.title else ""
    h1 = soup.find("h1")
    page.h1 = _text_of(h1) if h1 else ""

    for tag in soup(DROPPED_TAGS):
        tag.decompose()
    # Site header and footer are removed; a header inside article/main stays.
    for tag in soup.find_all(["header", "footer"]):
        if tag.name == "footer" or not tag.find_parent(["article", "main"]):
            tag.decompose()
    for attrs in ({"class": NOISE_CLASSES}, {"id": NOISE_CLASSES}, {"role": NOISE_ROLES}):
        for el in soup.find_all(attrs=attrs):
            if el.name not in PROTECTED and not el.decomposed:
                el.decompose()

    root = soup.find("main") or soup.find("article") or soup.body or soup
    for el in root.find_all(BLOCKS):
        if el.find_parent(BLOCKS):
            continue
        t = _text_of(el)
        if t:
            page.blocks.append((el.name, t))
    if not page.blocks:
        t = _text_of(root)
        if t:
            page.blocks.append(("p", t))
    page.full_body = "\n".join(t for tag, t in page.blocks if tag not in HEADINGS)
    page.full_words = len(_words(page.full_body))
    return page


# ----------------------------------------------------------- boilerplate
def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t.lower()).strip()


def _remove_boilerplate(pages: list[_Page], ratio: float, min_pages: int) -> tuple[int, int, list]:
    """Removes blocks and sentences present in more than `ratio` of the pages.
    Returns (n blocks, n sentences, list of removed passages with counts)."""
    if ratio >= 1 or len(pages) < min_pages:
        for p in pages:
            _finish(p, set(), set())
        return 0, 0, []
    block_pages: Counter = Counter()
    sentence_pages: Counter = Counter()
    for p in pages:
        texts = [t for tag, t in p.blocks if tag not in HEADINGS]
        block_pages.update({_norm(t) for t in texts})
        sentence_pages.update({_norm(s) for t in texts for s in RE_SENTENCE.split(t) if len(_words(s)) >= 6})
    cut = ratio * len(pages)
    blocks = {b for b, c in block_pages.items() if c > cut}
    sentences = {s for s, c in sentence_pages.items() if c > cut}
    for p in pages:
        _finish(p, blocks, sentences)
    removed = [(block_pages[b], b) for b in blocks]
    removed += [(sentence_pages[s], s) for s in sentences if not any(s in b for b in blocks)]
    removed.sort(key=lambda x: (-x[0], -len(x[1]), x[1]))
    return len(blocks), len(sentences), removed


def _finish(p: _Page, blocks: set, sentences: set) -> None:
    kept = []
    for tag, t in p.blocks:
        if tag in HEADINGS or _norm(t) in blocks:
            continue
        if sentences:
            t = " ".join(s for s in RE_SENTENCE.split(t) if _norm(s) not in sentences).strip()
        if t:
            kept.append(t)
    # p.blocks stays intact: sections and the raw score use the full main body
    p.body = "\n".join(kept)
    p.words = len(_words(p.body))


def _split_sections(p: _Page, by_h3: bool) -> list[tuple[str, str]]:
    cuts = {"h2", "h3"} if by_h3 else {"h2"}
    heading, texts = "(intro)", []
    sections = []
    for tag, t in p.blocks:
        if tag in cuts:
            if texts:
                sections.append((heading, " ".join(texts)))
            heading, texts = t, []
        elif tag not in HEADINGS:
            texts.append(t)
    if texts:
        sections.append((heading, " ".join(texts)))
    return sections


# --------------------------------- TF-IDF, cosine, MinHash/LSH, Jaccard
def _tfidf(docs: list[list[str]]) -> list[dict[str, float]]:
    n = len(docs)
    df: Counter = Counter()
    for d in docs:
        df.update(set(d))
    idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}
    vectors = []
    for d in docs:
        v = {t: (1 + math.log(c)) * idf[t] for t, c in Counter(d).items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vectors.append({t: x / norm for t, x in v.items()})
    return vectors


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


_P = (1 << 61) - 1


def _minhash(tokens: list[str], params: list[tuple[int, int]], k: int = 5) -> list[int]:
    if len(tokens) < k:
        shingles = {" ".join(tokens)}
    else:
        shingles = {" ".join(tokens[i:i + k]) for i in range(len(tokens) - k + 1)}
    base = [int.from_bytes(hashlib.blake2b(s.encode("utf-8"), digest_size=8).digest(), "big") for s in shingles]
    return [min((a * x + b) % _P for x in base) for a, b in params]


def _lsh_candidates(docs: list[list[str]], perms: int = 128, rows: int = 2) -> set[tuple[int, int]]:
    rnd = random.Random(20260928)
    params = [(rnd.randrange(1, _P), rnd.randrange(0, _P)) for _ in range(perms)]
    signatures = [_minhash(t, params) for t in docs]
    pairs: set[tuple[int, int]] = set()
    for band in range(perms // rows):
        buckets: dict[tuple, list[int]] = defaultdict(list)
        for i, sig in enumerate(signatures):
            buckets[tuple(sig[band * rows:(band + 1) * rows])].append(i)
        for idx in buckets.values():
            if 1 < len(idx) <= 200:
                pairs.update((a, b) for x, a in enumerate(idx) for b in idx[x + 1:])
    return pairs


def _ngrams(text: str) -> set[str]:
    w = [_strip_accents(x) for x in _words(text)]
    out = {" ".join(w[i:i + k]) for k in (2, 3) for i in range(len(w) - k + 1)}
    return out or set(w)


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _strip_brand(titles: list[str]) -> list[str]:
    """Removes the title segment (separated by a vertical bar or hyphen) common to more than half."""
    count: Counter = Counter()
    for t in titles:
        parts = RE_TITLE_SEPARATOR.split(t)
        if len(parts) > 1:
            count[parts[-1].strip().lower()] += 1
            count[parts[0].strip().lower()] += 1
    common = {s for s, c in count.items() if c > len(titles) / 2}
    out = []
    for t in titles:
        parts = [x for x in RE_TITLE_SEPARATOR.split(t) if x.strip().lower() not in common]
        out.append(" ".join(parts) if parts else t)
    return out


# --------------------------------------------------------------- loading
def _is_folder(ctx, source: str) -> bool:
    try:
        ctx.path(source, folder=True)
        return True
    except ToolkitError:
        return False


def _read_folder(ctx, folder: str, max_urls: int, read, client: _Client) -> list[_Page]:
    names = sorted(n for n in os.listdir(ctx.path(folder, folder=True)) if n.lower().endswith((".html", ".htm")))
    pages = []
    for n in names[:max_urls]:
        try:
            pages.append(_extract(n, ctx.read_text(os.path.join(folder, n)), read))
        except ToolkitError as exc:
            client.failures.append((n, str(exc)))
    return pages


def _collect_urls(ctx, source: str, client: _Client, include, exclude) -> list[str]:
    urls: list[str] = []
    if is_url(source):
        try:
            _read_sitemap(client, source, set(), urls)
        except net.RequestLimit:
            client.notes.append(f"the sitemap was not read to the end: {client.stopped}")
    elif source.lower().endswith((".xml", ".gz")):
        raise ToolkitError("a local sitemap is not accepted here: give its URL, a folder with HTML files "
                           "or a text file with one URL per line")
    else:
        lines = ctx.read_text(source).split("\n")
        urls = [x.strip() for x in lines if x.strip() and not x.lstrip().startswith("#")]
    return [u for u in dict.fromkeys(urls)
            if (not include or include.search(u)) and not (exclude and exclude.search(u))]


def _download(urls: list[str], client: _Client, read) -> list[_Page]:
    pages: list[_Page] = []
    final_urls: set[str] = set()
    for i, u in enumerate(urls):
        try:
            r = client.get(u)
        except net.RequestLimit:
            client.notes.append(f"crawl stopped after {i} of {len(urls)} URL(s): {client.stopped}")
            break
        if r is None:
            continue
        kind = r.headers.get("Content-Type", "")
        if r.status_code != 200:
            client.failures.append((u, f"returned {r.status_code}"))
        elif "html" not in kind.lower():
            client.failures.append((u, "not HTML"))
        elif r.url in final_urls:
            client.failures.append((u, f"redirects to a URL already read ({r.url})"))
        else:
            final_urls.add(r.url)
            pages.append(_extract(u, net.decode_html(r.content, kind), read))
    return pages


def _regex(value: str, name: str):
    try:
        return re.compile(value) if value else None
    except re.error as exc:
        raise ToolkitError(f"invalid regular expression in {name}: {exc}") from None


# ----------------------------------------------------------------- check
def _section_pairs(sections: list[tuple[int, str, str]], lang: str, threshold: float) -> list[tuple[float, int, int]]:
    """Pairs of sections of different pages above the threshold, best first."""
    docs = [_terms(t, lang) for _, _, t in sections]
    vectors = _tfidf(docs)
    postings: dict[str, list[int]] = defaultdict(list)
    for i, d in enumerate(docs):
        for t in set(d):
            postings[t].append(i)
    ceiling = max(50, int(0.2 * len(sections)))
    candidates = {(a, b) for ids in postings.values() if len(ids) <= ceiling
                  for x, a in enumerate(ids) for b in ids[x + 1:] if sections[a][0] != sections[b][0]}
    scored = ((_cosine(vectors[a], vectors[b]), a, b) for a, b in candidates)
    return sorted((s for s in scored if s[0] >= threshold), reverse=True)


def _section_groups(sections: list[tuple[int, str, str]], pairs: list[tuple[float, int, int]],
                    pages: list[_Page]) -> list[dict]:
    """Joins the pairs into components: "this section repeats on K pages"."""
    parent = list(range(len(sections)))

    def root(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for _, a, b in pairs:
        parent[root(a)] = root(b)
    scores: dict[int, list[float]] = defaultdict(list)
    for s, a, _ in pairs:
        scores[root(a)].append(s)
    members: dict[int, list[int]] = defaultdict(list)
    for i in {x for _, a, b in pairs for x in (a, b)}:
        members[root(i)].append(i)
    groups = [{"pages": [pages[p].url for p in sorted({sections[x][0] for x in ids})],
               "mean": sum(scores[g]) / len(scores[g]), "heading": sections[ids[0]][1]}
              for g, ids in members.items()]
    return sorted(groups, key=lambda g: (-len(g["pages"]), -g["mean"]))


def check(ctx, source: str, max_urls: int = 200, delay: float = 1.0, include: str = "", exclude: str = "",
          lang: str = "pt", threshold: float = 0.80, section_threshold: float = 0.85, title_threshold: float = 0.60,
          boilerplate_ratio: float = 0.50, boilerplate_min_pages: int = 5, by_h3: bool = False, min_words: int = 50,
          min_section_words: int = 30, sitewide_ratio: float = 0.90, lsh_min: int = 150, top: int = 10) -> dict:
    """source: URL of a sitemap (or robots.txt), folder with .html files or text file with one URL per line.
    include and exclude: regular expressions applied to the URLs. top: items per section in render()."""
    if lang not in ("pt", "en"):
        raise ToolkitError("lang must be pt or en")
    wanted, unwanted = _regex(include, "include"), _regex(exclude, "exclude")
    read = _html_reader()
    client = _Client(ctx, delay)
    if not is_url(source) and _is_folder(ctx, source):
        pages = _read_folder(ctx, source, max_urls, read, client)
        in_queue = len(pages)
    else:
        urls = _collect_urls(ctx, source, client, wanted, unwanted)[:max_urls]
        in_queue = len(urls)
        if not urls:
            raise ToolkitError("\n  ".join(
                ["No URL found (check the sitemap and the --include/--exclude filters)."]
                + [f"{u}: {e}" for u, e in client.failures] + ([client.stopped] if client.stopped else [])))
        pages = _download(urls, client, read)

    short = [p for p in pages if p.full_words < min_words]
    pages = [p for p in pages if p.full_words >= min_words]
    n = len(pages)
    if n < 2:
        raise ToolkitError(f"Only {n} page(s) with enough text to compare."
                           + (f" The run was cut: {client.stopped}." if client.stopped else ""))
    n_blocks, n_sentences, removed = _remove_boilerplate(pages, boilerplate_ratio, boilerplate_min_pages)
    for p in pages:
        p.sections = _split_sections(p, by_h3)

    # a) page x page
    clean = _tfidf([_terms(p.body, lang) for p in pages])
    full = _tfidf([_terms(p.full_body, lang) for p in pages])
    possible = n * (n - 1) // 2
    use_lsh = n >= lsh_min
    if use_lsh:
        candidates = _lsh_candidates([_words(p.full_body) for p in pages])
    else:
        candidates = {(i, j) for i in range(n) for j in range(i + 1, n)}

    # c) title/H1 (all pairs, it is cheap)
    titles = _strip_brand([p.title for p in pages])
    title_grams = [_ngrams(t) for t in titles]
    h1_grams = [_ngrams(p.h1) for p in pages]
    scores: dict[tuple[int, int], dict] = {}

    def title_score(i: int, j: int) -> float:
        return max(_jaccard(title_grams[i], title_grams[j]), _jaccard(h1_grams[i], h1_grams[j]))

    def pair(i: int, j: int) -> dict:
        if (i, j) not in scores:
            scores[(i, j)] = {"page_score": _cosine(clean[i], clean[j]), "raw_score": _cosine(full[i], full[j]),
                              "title_score": title_score(i, j)}
        return scores[(i, j)]

    def page_level(key: tuple[int, int]) -> float:
        return max(pair(*key)["page_score"], pair(*key)["raw_score"])

    similar_titles = sorted(((s, i, j) for i in range(n) for j in range(i + 1, n)
                             for s in [title_score(i, j)] if s >= title_threshold), reverse=True)
    compared = candidates | {(i, j) for _, i, j in similar_titles}
    similar_pages = sorted(((page_level(k), k) for k in compared if page_level(k) >= threshold), reverse=True)

    # b) section x section. A section with identical text in more than sitewide_ratio of the
    # pages (author box, fixed CTA) leaves the comparison and appears only once in the report.
    section_pages: Counter = Counter()
    for p in pages:
        section_pages.update({_norm(t) for _, t in p.sections})
    sitewide = {t for t, c in section_pages.items() if n >= boilerplate_min_pages and c > sitewide_ratio * n}
    sitewide_sections = sorted({(section_pages[_norm(t)], h) for p in pages for h, t in p.sections
                                if _norm(t) in sitewide}, reverse=True)
    sections = [(i, h, t) for i, p in enumerate(pages) for h, t in p.sections
                if len(_words(t)) >= min_section_words and _norm(t) not in sitewide]
    similar_sections = _section_pairs(sections, lang, section_threshold)

    # Every pair above some threshold, one row per pair and similar section.
    by_pair: dict[tuple[int, int], list] = defaultdict(list)
    for s, a, b in similar_sections:
        (i, ha, _), (j, hb, _) = sorted((sections[a], sections[b]), key=lambda x: x[0])
        by_pair[(i, j)].append((ha, hb, round(s, 4)))
    keys = {k for _, k in similar_pages} | {(i, j) for _, i, j in similar_titles} | set(by_pair)
    rows = []
    for i, j in sorted(keys, key=lambda k: (-page_level(k), k)):
        base = {"url_a": pages[i].url, "url_b": pages[j].url,
                **{name: round(value, 4) for name, value in pair(i, j).items()}}
        rows += [{**base, "section_a": ha, "section_b": hb, "section_score": s}
                 for ha, hb, s in by_pair.get((i, j)) or [("", "", None)]]

    return {
        "check": "duplicates", "source": source, "ok": not (similar_pages or similar_sections),
        "complete": not client.stopped, "urls_in_queue": in_queue, "pages_compared": n,
        "parameters": {
            "max_urls": max_urls, "include": include, "exclude": exclude, "lang": lang, "threshold": threshold,
            "section_threshold": section_threshold, "title_threshold": title_threshold,
            "boilerplate_ratio": boilerplate_ratio, "boilerplate_min_pages": boilerplate_min_pages, "by_h3": by_h3,
            "min_words": min_words, "min_section_words": min_section_words, "sitewide_ratio": sitewide_ratio,
            "lsh_min": lsh_min, "top": top},
        "boilerplate": {
            "on": boilerplate_ratio < 1 and n >= boilerplate_min_pages, "blocks": n_blocks, "sentences": n_sentences,
            "percent": 100 * (1 - sum(p.words for p in pages) / (sum(p.full_words for p in pages) or 1)),
            "passages": [{"pages": c, "passage": t} for c, t in removed[:50]]},
        "page_reading": {"lsh": use_lsh, "candidates": len(candidates), "possible": possible},
        "findings": _findings(similar_pages, similar_sections, similar_titles, pages, sections),
        "page_pairs": [{"url_a": pages[i].url, "url_b": pages[j].url, "score": s, **pair(i, j)}
                       for s, (i, j) in similar_pages],
        "section_pairs": [{"url_a": pages[sections[a][0]].url, "section_a": sections[a][1],
                           "url_b": pages[sections[b][0]].url, "section_b": sections[b][1], "score": s}
                          for s, a, b in similar_sections],
        "section_groups": _section_groups(sections, similar_sections, pages),
        "title_pairs": [{"url_a": pages[i].url, "title_a": titles[i], "url_b": pages[j].url, "title_b": titles[j],
                         "score": s} for s, i, j in similar_titles],
        "pairs": rows, "sections_compared": len(sections),
        "sitewide_sections": [{"pages": c, "heading": h} for c, h in sitewide_sections],
        "pages": [{"url": p.url, "title": p.title, "h1": p.h1, "body_words": p.full_words,
                   "words_without_boilerplate": p.words, "sections": [h for h, _ in p.sections]} for p in pages],
        "excluded_empty_body": [p.url for p in short],
        "low_unique_text": [p.url for p in pages if p.words < min_words],
        "failures": [{"url": u, "error": e} for u, e in client.failures], "notes": client.notes,
    }


def _findings(similar_pages: list, similar_sections: list, similar_titles: list, pages: list[_Page],
              sections: list) -> list[dict]:
    """One entry per kind of pair above the threshold; the pairs are in their own lists.
    A similar title alone does not make the check fail."""
    kinds = (("similar_pages", "WARNING", "page pair(s)", len(similar_pages)),
             ("similar_sections", "WARNING", "section pair(s)", len(similar_sections)),
             ("similar_titles", "INFO", "title/H1 pair(s)", len(similar_titles)))
    return [{"severity": severity, "rule": rule, "message": f"{count} {what} at or above the threshold"}
            for rule, severity, what, count in kinds if count]


def _short(url: str) -> str:
    if not is_url(url):
        return os.path.basename(url)
    try:
        p = urlparse(url)
    except ValueError:
        return url
    return (p.path or "/") + (("?" + p.query) if p.query else "")


def render(result: dict, limit: int | None = None) -> str:
    """Text report. limit: items shown per section (None = the `top` given to check)."""
    par, bp, n = result["parameters"], result["boilerplate"], result["pages_compared"]
    top = par["top"] if limit is None else limit
    out = [f"\n=== {TITLE}: {result['source']} ===",
           f"URLs in the queue: {result['urls_in_queue']} | pages compared: {n} | left out for empty body "
           f"(< {par['min_words']} words): {len(result['excluded_empty_body'])} | failures: {len(result['failures'])}"]
    if bp["on"]:
        out.append(f"Boilerplate: {bp['blocks']} block(s) and {bp['sentences']} sentence(s) present in more than "
                   f"{par['boilerplate_ratio']:.0%} of the pages, {bp['percent']:.0f}% of the main body text")
        if bp["percent"] > 50:
            out.append("  WARNING  more than half of the main body is text shared by many pages."
                       " On location or niche pages built on a template, this alone is the duplication signal.")
        low = [p for p in result["pages"] if p["words_without_boilerplate"] < par["min_words"]]
        if low:
            out.append(f"  WARNING  {len(low)} page(s) with fewer than {par['min_words']} unique words"
                       " after removing the shared text:")
            out += [f"           {_short(p['url'])} ({p['words_without_boilerplate']} of {p['body_words']} words)"
                    for p in low[:top]]
        if bp["passages"]:
            out.append("  Most repeated shared passages:")
            out += [f"    {x['pages']}/{n} pages  \"{x['passage'][:80]}{'...' if len(x['passage']) > 80 else ''}\""
                    for x in bp["passages"][:5]]
    else:
        out.append("Boilerplate: removal is off (ratio 1 or fewer pages than --boilerplate-min-pages)")
    reading = result["page_reading"]
    if reading["lsh"]:
        out.append(f"Page x page reading: MinHash/LSH generated {reading['candidates']} candidate(s) out of "
                   f"{reading['possible']} possible pairs\n")
    else:
        out.append(f"Page x page reading: {reading['candidates']} pairs (all against all)\n")
    out.append(f"Page x page       (TF-IDF cosine >= {par['threshold']:.2f}, without boilerplate or full body): "
               f"{len(result['page_pairs'])} pair(s)")
    out.append(f"Section x section (TF-IDF cosine >= {par['section_threshold']:.2f}): {len(result['section_pairs'])} "
               f"pair(s) in {result['sections_compared']} sections by {'H2/H3' if par['by_h3'] else 'H2'}")
    if result["sitewide_sections"]:
        out.append(f"                  {len(result['sitewide_sections'])} section(s) identical in more than "
                   f"{par['sitewide_ratio']:.0%} of the pages were left out of the comparison, for example "
                   f"\"{result['sitewide_sections'][0]['heading'][:50]}\"")
    out.append(f"Title/H1          (Jaccard 2-3-grams >= {par['title_threshold']:.2f}): "
               f"{len(result['title_pairs'])} pair(s)")

    if result["page_pairs"]:
        out.append(f"\nTop {top} page pairs:")
        out += [f"  {p['score']:.2f}  {_short(p['url_a'])}  x  {_short(p['url_b'])}  "
                f"(without boilerplate {p['page_score']:.2f}, full body {p['raw_score']:.2f}, "
                f"title {p['title_score']:.2f})" for p in result["page_pairs"][:top]]
    if result["section_pairs"]:
        groups = result["section_groups"]
        out.append(f"\nRepeated sections, grouped ({len(groups)} group(s); top {top}):")
        for g in groups[:top]:
            out.append(f"  {len(g['pages'])} pages | mean {g['mean']:.2f} | \"{g['heading'][:60]}\"")
            out.append(f"      e.g. {', '.join(_short(u) for u in g['pages'][:3])}{' ...' if len(g['pages']) > 3 else ''}")
        out.append(f"\nTop {top} section pairs:")
        out += [f"  {p['score']:.2f}  {_short(p['url_a'])} \"{p['section_a'][:60]}\"\n"
                f"        x {_short(p['url_b'])} \"{p['section_b'][:60]}\"" for p in result["section_pairs"][:top]]
    if result["title_pairs"]:
        out.append(f"\nTop {top} similar titles/H1:")
        out += [f"  {p['score']:.2f}  \"{p['title_a'][:55]}\"  x  \"{p['title_b'][:55]}\""
                for p in result["title_pairs"][:top]]
    if result["failures"]:
        out.append("\nFailures:")
        out += [f"  {f['url']}: {f['error']}" for f in result["failures"][:20]]
        if len(result["failures"]) > 20:
            out.append(f"  ... and {len(result['failures']) - 20} more")
    if not result["complete"]:
        out.append("\nIncomplete run: the request or time limit was reached; this report covers only what was read.")
    out.append("\n(Thresholds are adjustable starting points, not a Google limit. Read the pairs before deciding.)")
    return "\n".join(out)
