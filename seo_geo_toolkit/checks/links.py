"""Internal link audit: a polite crawl of a single host that builds the internal
link graph and checks it.

Reports orphan pages (needs a sitemap), pages with few incoming links, click
depth, the same URL linked twice or more in one body text, generic anchors, the
same anchor for different URLs, internal nofollow, redirects, broken links and
tracking parameters. The crawl is breadth-first, follows robots.txt and stops at
max_urls pages.

Limitations: JavaScript is not run, so links created in the browser are not in the
graph. Main content detection is heuristic. When the crawl stops early, incoming
links are undercounted and the orphan list is unreliable. The thresholds are
adjustable defaults, not search engine rules.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from urllib.parse import parse_qsl, urldefrag, urljoin, urlparse, urlunparse
from urllib.robotparser import RobotFileParser
from xml.etree.ElementTree import ParseError

from .. import net
from ..context import is_url
from ..errors import ToolkitError
from ._html import need

TITLE = "internal-link-audit"
SITEMAP_BYTES = 60_000_000
SITEMAP_URLS = 50000

GENERIC_ANCHORS = {
    "clique aqui", "saiba mais", "leia mais", "aqui", "veja mais", "confira",
    "acesse", "clique", "mais", "ver mais", "continue lendo", "leia o artigo",
    "click here", "read more", "learn more", "here", "more", "this", "link",
    "continue reading", "see more",
}
TRACKING_PARAMS = re.compile(
    r"^(utm_[a-z]+|fbclid|gclid|gbraid|wbraid|msclkid|dclid|igshid|mc_cid|mc_eid|_hsenc|_hsmi|yclid)$", re.I)
NOT_HTML = re.compile(
    r"\.(jpe?g|png|gif|webp|avif|svg|ico|pdf|zip|rar|gz|mp4|mp3|webm|css|js|json|xml|txt|docx?|xlsx?|pptx?|woff2?|ttf)$",
    re.I)
BODY_SELECTORS = ("main", "article", "[role=main]", ".entry-content", ".post-content",
                  ".article-content", "#content", ".content")
NOT_BODY = ("nav", "header", "footer", "aside", "[role=navigation]", "[role=banner]",
            "[role=contentinfo]", "[role=complementary]", "script", "style", "noscript", "template")

SECTIONS = {
    "broken": "Broken internal links (4xx/5xx/no response)",
    "not_checked": "Internal links not checked (address that this tool does not request)",
    "redirect": "Internal links that redirect (3xx)",
    "nofollow": "rel=nofollow on internal links",
    "tracking_parameter": "Internal links with a tracking parameter",
    "orphan": "Orphan pages (in the sitemap, no incoming link)",
    "few_inlinks": "Few incoming links",
    "click_depth": "Click depth",
    "repeated_link": "Same URL linked 2+ times in the same body",
    "generic_anchor": "Generic anchors",
    "anchor_conflict": "Same anchor for different URLs",
    "many_anchors": "URLs with many different anchors",
}


# --------------------------------------------------------------------------- network
class _Client:
    """Session with a delay between requests and one retry after HTTP 429."""

    def __init__(self, ctx, delay: float, timeout: float):
        self.delay = max(0.0, delay)
        self.timeout = timeout
        self.session = ctx.session(net.USER_AGENT)
        self.requests = 0
        self.persistent_429: list[str] = []
        self.stopped = ""  # message of the request or time limit, once reached
        self._last = 0.0

    def request(self, method: str, url: str, **kw) -> net.Response:
        kw.setdefault("timeout", self.timeout)
        for attempt in range(2):
            missing = self.delay - (time.monotonic() - self._last)
            if missing > 0:
                self.session.pause(missing)
            self._last = time.monotonic()
            self.requests += 1
            try:
                resp = self.session.request(method, url, **kw)
            except net.RequestLimit as exc:
                self.requests -= 1
                self.stopped = str(exc)
                raise
            if resp.status_code == 429:
                if attempt == 0:
                    wait = resp.headers.get("Retry-After", "")
                    self.session.pause(min(max(int(wait) if wait.isdigit() else 10, 1), 60))
                    continue
                self.persistent_429.append(url)
            break
        return resp


# ------------------------------------------------------------------ URLs
def _host(url: str) -> str:
    h = (urlparse(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def _normalize(url: str, slash: str) -> str:
    """Raises ValueError for a URL that cannot be parsed."""
    url, _ = urldefrag(url.strip())
    p = urlparse(url)
    scheme = p.scheme.lower()
    host = (p.hostname or "").lower()
    port = p.port
    netloc = host if not port or (scheme, port) in (("http", 80), ("https", 443)) else f"{host}:{port}"
    path = p.path or "/"
    if path != "/" and "." not in path.rsplit("/", 1)[-1]:
        if slash == "add" and not path.endswith("/"):
            path += "/"
        elif slash == "remove":
            path = path.rstrip("/") or "/"
    return urlunparse((scheme, netloc, path, "", p.query, ""))


def _tracking(url: str) -> list[str]:
    return [k for k, _ in parse_qsl(urlparse(url).query, keep_blank_values=True) if TRACKING_PARAMS.match(k)]


def _anchor_text(a) -> str:
    text = " ".join(a.get_text(" ", strip=True).split())
    if text:
        return text
    img = a.find("img", alt=True)
    if img and img.get("alt", "").strip():
        return f"[img] {img['alt'].strip()}"
    for attr in ("aria-label", "title"):
        if a.get(attr, "").strip():
            return f"[{attr}] {a[attr].strip()}"
    return "(no text)"


def _anchor_key(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


# ------------------------------------------------------------------ HTML
def _html_reader():
    """BeautifulSoup with lxml when it is installed, else with html.parser."""
    soup = need("bs4").BeautifulSoup
    try:
        soup("<i></i>", "lxml")
        parser = "lxml"
    except Exception:  # noqa: BLE001
        parser = "html.parser"
    return lambda html: soup(html, parser)


def _main_content(soup, read):
    """Copy of the main content without nav/header/footer/aside."""
    copy = read(str(soup))
    for sel in NOT_BODY:
        for el in copy.select(sel):
            el.decompose()
    for sel in BODY_SELECTORS:
        el = copy.select_one(sel)
        if el and el.find("a"):
            return el
    return copy.body or copy


def _links(root, base: str, slash: str) -> list[dict]:
    out = []
    for a in root.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:")):
            continue
        try:
            absolute = urljoin(base, href)
            p = urlparse(absolute)
            target = _normalize(absolute, slash)
        except ValueError:  # malformed href, such as a port that is not a number
            continue
        if p.scheme not in ("http", "https"):
            continue
        if p.path.startswith("/cdn-cgi/"):
            continue  # Cloudflare e-mail obfuscation and utilities, not pages
        rel = a.get("rel") or []
        rel = rel if isinstance(rel, list) else str(rel).split()
        out.append({"href": absolute, "target": target, "anchor": _anchor_text(a),
                    "nofollow": "nofollow" in [r.lower() for r in rel]})
    return out


# ------------------------------------------------------------------ sitemap
def _read_sitemap(url: str, client: _Client, urls: list[str], errors: list[str], depth: int = 0) -> None:
    """Appends to urls and errors, so that a stopped run keeps what was read."""
    try:
        resp = client.request("GET", url, max_bytes=SITEMAP_BYTES)
    except net.RequestLimit:
        raise
    except net.RequestException as exc:
        errors.append(f"sitemap {url}: {net.reason(exc)}")
        return
    if resp.status_code != 200:
        errors.append(f"sitemap {url}: HTTP {resp.status_code}")
        return
    try:
        root = net.parse_xml(net.gunzip(resp.content) if resp.content[:2] == b"\x1f\x8b" else resp.content)
    except ParseError as exc:
        errors.append(f"sitemap {url}: invalid XML ({exc})")
        return
    except ToolkitError as exc:
        errors.append(f"sitemap {url}: {exc}")
        return
    # only the <loc> of each entry: an <image:loc> is one level below and is not a page
    locs = [el.text.strip() for entry in root for el in entry
            if isinstance(el.tag, str) and el.tag.rsplit("}", 1)[-1] == "loc" and el.text]
    if not root.tag.endswith("sitemapindex"):
        urls += locs[:SITEMAP_URLS - len(urls)]
    elif depth >= 2:
        errors.append(f"sitemap {url}: index nested too deep, ignored")
    else:
        for child in locs:
            if len(urls) >= SITEMAP_URLS:
                break
            _read_sitemap(child, client, urls, errors, depth + 1)


# ------------------------------------------------------------------ crawl
def _crawl(client: _Client, read, url: str, sitemap: str, max_urls: int, body_only: bool,
           slash: str, status_check: bool) -> dict:
    errors: list[str] = []
    notes: list[str] = []
    sitemap_urls: list[str] = []
    if sitemap:
        raw: list[str] = []
        try:
            _read_sitemap(sitemap, client, raw, errors)
        except net.RequestLimit:
            notes.append(f"the sitemap was not read to the end: {client.stopped}")
        for u in raw:
            try:
                sitemap_urls.append(_normalize(u, slash))
            except ValueError:
                errors.append(f"sitemap {sitemap}: malformed URL ({u})")
        sitemap_urls = list(dict.fromkeys(sitemap_urls))

    try:
        start = _normalize(url or f"{urlparse(sitemap).scheme}://{urlparse(sitemap).netloc}/", slash)
    except ValueError as exc:
        raise ToolkitError(f"invalid URL: {exc}") from None
    host = _host(start)

    robots = RobotFileParser()
    robots_lines: list[str] = []
    try:
        r = client.request("GET", f"{urlparse(start).scheme}://{urlparse(start).netloc}/robots.txt")
        robots_lines = r.text.splitlines() if r.status_code == 200 else []
    except net.RequestException:  # with a RequestLimit, the crawl below stops at once
        pass
    robots.parse(robots_lines)

    def internal(u: str) -> bool:
        return _host(u) == host

    queue = deque([(start, 0)])
    depths = {start: 0}
    pages: dict[str, dict] = {}   # requested URL -> data
    status: dict[str, int | str] = {}
    redirects_to: dict[str, str] = {}
    blocked: list[str] = []
    refused: dict[str, str] = {}  # URL that the network policy does not request -> reason
    edges: list[dict] = []
    waiting = deque(u for u in sitemap_urls if internal(u))

    while len(pages) < max_urls and (queue or waiting):
        page_url, depth = queue.popleft() if queue else (waiting.popleft(), None)
        if page_url in pages or NOT_HTML.search(urlparse(page_url).path):
            continue
        if not robots.can_fetch(net.USER_AGENT, page_url):
            blocked.append(page_url)
            status[page_url] = "robots"
            pages[page_url] = {"url": page_url, "status": "robots", "depth": depth, "html": False}
            continue
        try:
            resp = client.request("GET", page_url, allow_redirects=True)
        except net.RequestLimit:
            notes.append(f"crawl stopped after {len(pages)} page(s): {client.stopped}; "
                         "incoming links and orphans may be underestimated")
            break
        except net.RequestException as exc:
            if isinstance(exc, net.BlockedURL):
                refused[page_url] = str(exc)
            status[page_url] = "refused" if page_url in refused else exc.__class__.__name__
            pages[page_url] = {"url": page_url, "status": status[page_url], "depth": depth, "html": False,
                               "error": net.reason(exc)}
            continue
        first = resp.history[0].status_code if resp.history else resp.status_code
        status[page_url] = first
        final = _normalize(resp.url, slash)
        if resp.history and final != page_url:
            redirects_to[page_url] = final
        kind = resp.headers.get("Content-Type", "")
        page = {"url": page_url, "status": first, "final_status": resp.status_code, "final": final,
                "depth": depth, "html": False, "body_links": 0, "total_links": 0}
        pages[page_url] = page
        if resp.status_code != 200 or "html" not in kind.lower() or not internal(final):
            continue
        page["html"] = True
        soup = read(net.decode_html(resp.content, kind))
        base = resp.url
        base_tag = soup.find("base", href=True)
        if base_tag:
            try:
                base = urljoin(resp.url, base_tag["href"])
            except ValueError:
                pass
        canonical = soup.find("link", rel=lambda v: v and "canonical" in (v if isinstance(v, list) else [v]))
        page["canonical"] = canonical.get("href", "") if canonical else ""
        every = _links(soup, base, slash)
        body = _links(_main_content(soup, read), base, slash)
        left: dict = defaultdict(int)  # body links not matched yet to a link of the whole page
        for link in body:
            left[(link["target"], link["anchor"])] += 1
        for link in body if body_only else every:
            if not internal(link["target"]):
                continue
            key = (link["target"], link["anchor"])
            in_body = left.get(key, 0) > 0
            if in_body:
                left[key] -= 1
            edges.append({"source": final, "target": link["target"], "anchor": link["anchor"],
                          "nofollow": link["nofollow"], "in_body": in_body, "href": link["href"]})
            if link["target"] not in depths and depth is not None:
                depths[link["target"]] = depth + 1
                queue.append((link["target"], depth + 1))
        page["total_links"] = sum(1 for link in every if internal(link["target"]))
        page["body_links"] = sum(1 for link in body if internal(link["target"]))
        count: dict = defaultdict(int)
        for link in body:
            if internal(link["target"]) and link["target"] != final:
                count[link["target"]] += 1
        page["repeated_in_body"] = {d: n for d, n in count.items() if n > 1}
        if final != page_url and final not in pages:
            pages[final] = dict(page, url=final, status=200)
            status[final] = 200

    # Status of the targets that were not crawled (polite HEAD, redirects not followed).
    no_status = [d for d in dict.fromkeys(e["target"] for e in edges) if d not in status]
    for d in no_status:
        if not robots.can_fetch(net.USER_AGENT, d):
            status[d] = "robots"
            blocked.append(d)
    no_status = [d for d in no_status if d not in status]
    checked = 0
    for d in no_status:
        if not status_check or checked >= max_urls:
            break
        try:
            r = client.request("HEAD", d, allow_redirects=False)
            if r.status_code in (405, 501):
                r = client.request("GET", d, allow_redirects=False, max_bytes=1)  # only the status matters
            status[d] = r.status_code
            if 300 <= r.status_code < 400 and r.headers.get("Location"):
                try:
                    redirects_to[d] = _normalize(urljoin(d, r.headers["Location"]), slash)
                except ValueError:
                    pass
        except net.RequestLimit:
            notes.append(f"link status check stopped after {checked} target(s): {client.stopped}")
            break
        except net.BlockedURL as exc:
            status[d], refused[d] = "refused", str(exc)
        except net.RequestException as exc:
            status[d] = exc.__class__.__name__
        checked += 1
    for e in edges:
        e["status"] = status.get(e["target"], "")

    return {"asked": start, "refused": refused, "start_url": redirects_to.get(start, start), "host": host, "pages": list(pages.values()),
            "sitemap_urls": sitemap_urls, "edges": edges, "status": status, "redirects_to": redirects_to,
            "errors": errors, "robots_blocked": blocked, "notes": notes,
            "unchecked_targets": max(0, len(no_status) - checked), "limit_reached": len(pages) >= max_urls}


# ------------------------------------------------------------------ analysis
def _own_pages(pages: list[dict]) -> list[dict]:
    """HTML pages under their final URL (the redirecting URL is left out)."""
    return [p for p in pages if p.get("html") and p.get("final", p["url"]) == p["url"]]


def _analyse(res: dict, min_inlinks: int, max_depth: int, max_anchors: int) -> list[dict]:
    findings: list[dict] = []

    def add(severity, rule, message, **extra):
        findings.append({"severity": severity, "rule": rule, "message": message, **extra})

    pages = sorted(_own_pages(res["pages"]), key=lambda p: p["url"])
    edges = res["edges"]
    in_sitemap = set(res["sitemap_urls"])
    incoming = defaultdict(set)
    for e in edges:
        if e["source"] != e["target"]:
            incoming[e["target"]].add(e["source"])

    for u in res["sitemap_urls"]:
        if _host(u) == res["host"] and u != res["start_url"] and not incoming.get(u):
            add("WARNING", "orphan", f"orphan: in the sitemap and no crawled page links to it: {u}", url=u)

    # Few incoming links and depth.
    for p in pages:
        u = p["url"]
        if u == res["start_url"]:
            continue
        n = len(incoming.get(u, ()))
        if n < min_inlinks and not (u in in_sitemap and n == 0):
            add("WARNING", "few_inlinks", f"{n} incoming link(s) (minimum {min_inlinks}): {u}", url=u, inlinks=n)
        depth = p.get("depth")
        if depth is None:
            add("WARNING", "click_depth", f"not reachable by links from the start page (only in the sitemap): {u}", url=u)
        elif depth > max_depth:
            add("WARNING", "click_depth", f"depth {depth} (maximum {max_depth}): {u}", url=u, depth=depth)

    # Same URL linked 2+ times in the same body.
    for p in pages:
        for d, n in sorted(p.get("repeated_in_body", {}).items()):
            add("WARNING", "repeated_link", f"{d} linked {n}x in the body of {p['url']}", url=p["url"], target=d, count=n)

    # Generic anchors, conflicts and variety.
    generic = defaultdict(set)
    by_anchor = defaultdict(set)
    by_target = defaultdict(set)
    for e in edges:
        k = _anchor_key(e["anchor"])
        if k in GENERIC_ANCHORS:
            generic[(e["anchor"], e["target"])].add(e["source"])
        elif e["in_body"] and e["anchor"] != "(no text)" and not e["anchor"].startswith("["):
            by_anchor[k].add(e["target"])
        if e["anchor"] != "(no text)":
            by_target[e["target"]].add(e["anchor"].strip())
    for (anchor, target), sources in sorted(generic.items()):
        add("WARNING", "generic_anchor", f'generic anchor "{anchor}" -> {target} (on {len(sources)} page(s))',
            anchor=anchor, target=target, sources=sorted(sources))
    for k, targets in sorted(by_anchor.items()):
        if len(targets) > 1:
            add("WARNING", "anchor_conflict", f'anchor "{k}" points to {len(targets)} URLs: {", ".join(sorted(targets))}',
                anchor=k, targets=sorted(targets))
    for d, anchors in sorted(by_target.items(), key=lambda x: -len(x[1])):
        if len(anchors) >= max_anchors:
            sample = "; ".join(sorted(anchors)[:6])
            add("INFO", "many_anchors", f"{d} receives {len(anchors)} different anchors: {sample}"
                + ("; ..." if len(anchors) > 6 else ""), target=d, anchors=sorted(anchors))

    # nofollow, tracking, redirects and broken links.
    seen = set()
    linked_from = defaultdict(set)
    for e in edges:
        source, target = e["source"], e["target"]
        linked_from[target].add(source)
        if e["nofollow"] and ("nofollow", source, target) not in seen:
            seen.add(("nofollow", source, target))
            add("WARNING", "nofollow", f'rel=nofollow on an internal link: {source} -> {target} ("{e["anchor"]}")',
                source=source, target=target)
        tracking = _tracking(target)
        if tracking and ("tracking", source, target) not in seen:
            seen.add(("tracking", source, target))
            add("WARNING", "tracking_parameter", f'tracking parameter ({", ".join(tracking)}): {source} -> {target}',
                source=source, target=target)
    for d, sources in sorted(linked_from.items()):
        st = res["status"].get(d, "")
        n = len(sources)
        if isinstance(st, int) and 300 <= st < 400:
            to = res["redirects_to"].get(d, "?")
            add("WARNING", "redirect", f"{st} {d} -> {to} (linked from {n} page(s))",
                target=d, status=st, redirects_to=to, sources=sorted(sources))
        elif isinstance(st, int) and st >= 400:
            add("FAIL", "broken", f"{st} {d} (linked from {n} page(s), e.g. {sorted(sources)[0]})",
                target=d, status=st, sources=sorted(sources))
        elif st == "refused":
            add("INFO", "not_checked", f"{d}: {res['refused'][d]} (linked from {n} page(s))",
                target=d, reason=res["refused"][d], sources=sorted(sources))
        elif isinstance(st, str) and st and st != "robots":
            add("FAIL", "broken", f"{st} {d} (no response; linked from {n} page(s))",
                target=d, status=st, sources=sorted(sources))
    return findings


# ------------------------------------------------------------------ check
def _require_start(res: dict) -> None:
    """With no start page there is nothing to audit, and a clean report would be false."""
    page = next((p for p in res["pages"] if p["url"] == res["asked"]), {})
    if page.get("html"):
        return
    if page.get("error"):
        why = page["error"]
    elif page.get("status") == "robots":
        why = "blocked by robots.txt"
    elif page.get("final_status", 200) != 200:
        why = f"HTTP {page['final_status']}"
    elif page.get("final") and _host(page["final"]) != res["host"]:
        why = f"it redirects to another site: {page['final']}"
    else:
        why = "not an HTML page"
    raise ToolkitError(f"could not read the start page {res['asked']}: {why}")


def check(ctx, url: str = "", sitemap: str = "", max_urls: int = 300, delay: float = 1.0, timeout: float = 15.0,
          body_only: bool = False, min_inlinks: int = 2, max_depth: int = 3, max_anchors: int = 5,
          trailing_slash: str = "keep", status: bool = True) -> dict:
    """url: start page of the crawl. sitemap: turns on the orphan check. One of the two is required.
    status=False: does not request the targets that were not crawled."""
    if not url and not sitemap:
        raise ToolkitError("provide the start URL or a sitemap")
    for u in (url, sitemap):
        if u and not is_url(u):
            raise ToolkitError(f"invalid URL: {u}")
    if trailing_slash not in ("keep", "add", "remove"):
        raise ToolkitError("trailing_slash must be keep, add or remove")
    read = _html_reader()
    client = _Client(ctx, delay, timeout)
    res = _crawl(client, read, url, sitemap, max_urls, body_only, trailing_slash, status)
    if not client.stopped:
        _require_start(res)
    findings = _analyse(res, min_inlinks, max_depth, max_anchors)
    counts = {level: sum(f["severity"] == level for f in findings) for level in ("FAIL", "WARNING", "INFO")}
    if client.stopped and not res["notes"]:
        res["notes"].append(f"stopped before the end: {client.stopped}")
    return {
        "check": "links", "source": url or sitemap, "ok": not (counts["FAIL"] or counts["WARNING"]),
        "complete": not client.stopped, "start_url": res["start_url"], "counts": counts,
        "html_pages": len(_own_pages(res["pages"])), "targets": len({e["target"] for e in res["edges"]}),
        "requests": client.requests, "limit_reached": res["limit_reached"],
        "unchecked_targets": res["unchecked_targets"], "robots_blocked": res["robots_blocked"],
        "persistent_429": client.persistent_429, "errors": res["errors"], "notes": res["notes"],
        "parameters": {"max_urls": max_urls, "body_only": body_only, "min_inlinks": min_inlinks,
                       "max_depth": max_depth, "max_anchors": max_anchors, "trailing_slash": trailing_slash,
                       "status": status},
        "findings": findings, "pages": res["pages"], "sitemap_urls": res["sitemap_urls"], "edges": res["edges"],
    }


def render(result: dict, limit: int = 15) -> str:
    """Text report. limit: items shown per section."""
    out = [f"=== {TITLE}: {result['start_url']} ===",
           f"{result['html_pages']} HTML page(s) crawled | {len(result['edges'])} internal link(s) | "
           f"{result['targets']} target(s) | {result['requests']} request(s)"]
    if result["sitemap_urls"]:
        out.append(f"sitemap: {len(result['sitemap_urls'])} URL(s)")
    out += [f"  warning: {e}" for e in result["errors"]]
    if result["limit_reached"]:
        out.append("  warning: --max-urls limit reached; incoming links and orphans may be underestimated")
    if result["robots_blocked"]:
        out.append(f"  warning: {len(result['robots_blocked'])} URL(s) blocked by robots.txt were not crawled")
    if result["unchecked_targets"]:
        out.append(f"  warning: {result['unchecked_targets']} target(s) without a checked status (limit or --no-status)")
    if result["persistent_429"]:
        out.append(f"  warning: {len(result['persistent_429'])} persistent 429 response(s); increase --delay")
    groups = defaultdict(list)
    for f in result["findings"]:
        groups[f["rule"]].append(f)
    for rule, title in SECTIONS.items():
        items = groups.get(rule, [])
        if not items:
            continue
        out.append(f"\n{title}: {len(items)}")
        out += [f"  {f['severity']:<8} {f['message']}" for f in items[:limit]]
        if len(items) > limit:
            out.append(f"  ... and {len(items) - limit} more (use --limit or --json)")
    counts = result["counts"]
    out.append(f"\nSummary: FAIL {counts['FAIL']} | WARNING {counts['WARNING']} | INFO {counts['INFO']}")
    if not result["complete"]:
        out.append("Incomplete run: the request or time limit was reached; this report covers only what was read.")
    out.append("(Mechanical check. Thresholds are adjustable defaults, not an official search engine rule.)")
    return "\n".join(out)
