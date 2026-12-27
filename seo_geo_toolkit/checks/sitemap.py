"""Checks whether the <lastmod> of a sitemap tells the truth about the pages and
whether the listed URLs should be there.

Reads a sitemap, a sitemap index, a .xml.gz, a robots.txt with Sitemap: lines or a
local file and flags a <lastmod> that is missing, invalid, in the future, the same
in many URLs or identical to the one in the sitemap index. With verify, downloads a
sample and compares the lastmod with the dates of the page and with the
Last-Modified header, and lists URLs that redirect, do not return 200, have noindex
or have a canonical pointing elsewhere.

Dates are compared in UTC; a date without a time counts as midnight UTC.

Limitations: JavaScript is not run. The Last-Modified header often shows the cache
time, so it counts only when the page has no date of its own. The check shows
whether the sitemap and the page agree; it does not know when the text really
changed. The thresholds are adjustable starting points, not numbers published by
Google.
"""
from __future__ import annotations

import json
import random
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, urlunparse
from xml.etree.ElementTree import ParseError

from .. import net
from ..context import is_url
from ..errors import ToolkitError

TITLE = "sitemap-lastmod-audit"
TIMEOUT = 30
SITEMAP_BYTES = 60_000_000
MAX_SITEMAPS = 500
MAIN_TYPES = ("WebPage", "Article", "BlogPosting", "NewsArticle", "ProfilePage", "CollectionPage",
              "AboutPage", "FAQPage", "ItemPage")
LIVE_RULES = ("no_response", "redirect", "status", "canonical", "noindex")
DATE_RULES = ("page_date", "header_date")

# W3C Datetime (https://www.w3.org/TR/NOTE-datetime), the six formats
RE_W3C = re.compile(
    r"^(\d{4})"
    r"(?:-(\d{2})"
    r"(?:-(\d{2})"
    r"(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?(Z|[+-]\d{2}:\d{2}))?"
    r")?)?$"
)


# ------------------------------------------------------------------ dates
def _parse_w3c(value: str) -> datetime | None:
    """Returns a UTC datetime, or None if the format is not W3C Datetime."""
    m = RE_W3C.match(value.strip())
    if not m:
        return None
    year, month, day, hh, mi, ss, frac, tz = m.groups()
    try:
        if hh is None:
            return datetime(int(year), int(month or 1), int(day or 1), tzinfo=timezone.utc)
        dt = datetime(int(year), int(month), int(day), int(hh), int(mi), int(ss or 0),
                      int((frac or "0")[:6].ljust(6, "0")))
        offset = timedelta(0)
        if tz != "Z":
            offset = (1 if tz[0] == "+" else -1) * timedelta(hours=int(tz[1:3]), minutes=int(tz[4:6]))
        return (dt - offset).replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):
        return None


def _parse_page_date(value: str) -> datetime | None:
    """Page dates (ISO 8601, looser than W3C). None if it cannot be parsed."""
    dt = _parse_w3c(value)
    if dt:
        return dt
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _parse_http_date(value: str) -> datetime | None:
    try:
        d = parsedate_to_datetime(value)
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc) if d else None
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def _same_key(value: str) -> str:
    """Normalizes to compare 'the same lastmod': date and time to the second in UTC, or the date only."""
    dt = _parse_w3c(value)
    if not dt:
        return value
    return dt.strftime("%Y-%m-%d") if "T" not in value else dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- network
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
            return r
        return None


# ---------------------------------------------------------------- sitemap
@dataclass
class _Entry:
    loc: str
    lastmod: str | None
    sitemap: str
    lastmod_index: str | None  # the lastmod the index declares for the child sitemap
    issues: list[dict] = field(default_factory=list)
    verification: dict = field(default_factory=dict)

    def add(self, severity: str, rule: str, message: str) -> None:
        self.issues.append({"severity": severity, "rule": rule, "message": message})

    def has(self, *rules: str) -> bool:
        return any(i["rule"] in rules for i in self.issues)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name: str) -> str | None:
    for c in el:
        if _local_name(c.tag) == name and c.text and c.text.strip():
            return c.text.strip()
    return None


def _read_sitemap(fetch, url: str, entries: list[_Entry], errors: list, visited: set,
                  lastmod_index: str | None = None) -> None:
    if url in visited or len(visited) >= MAX_SITEMAPS:
        return
    visited.add(url)
    data = fetch(url)
    if data is None:
        return
    if url.endswith("robots.txt"):
        for f in re.findall(r"(?im)^\s*sitemap:\s*(\S+)", data.decode("utf-8", "replace")):
            _read_sitemap(fetch, f.strip(), entries, errors, visited)
        return
    try:
        root = net.parse_xml(net.gunzip(data) if data[:2] == b"\x1f\x8b" else data)
    except (ParseError, ToolkitError) as exc:
        errors.append((url, f"invalid XML: {exc}"))
        return
    if _local_name(root.tag) == "sitemapindex":
        for sm in root:
            loc = _child(sm, "loc")
            if loc:
                _read_sitemap(fetch, loc, entries, errors, visited, _child(sm, "lastmod"))
    else:
        for u in root:
            loc = _child(u, "loc")
            if loc:
                entries.append(_Entry(loc, _child(u, "lastmod"), url, lastmod_index))


# ------------------------------------------------------------------- page
class _HeadReader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.canonical = ""
        self.robots: list[str] = []
        self.dates: dict[str, str] = {}
        self.jsonld: list[str] = []
        self._in_jsonld = False
        self._buffer: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "link" and "canonical" in a.get("rel", "").lower().split() and not self.canonical:
            self.canonical = a.get("href", "").strip()
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or a.get("itemprop") or "").lower()
            if name in ("robots", "googlebot"):
                self.robots.append(a.get("content", "").lower())
            elif name in ("article:modified_time", "og:updated_time", "datemodified", "last-modified"):
                self.dates.setdefault(name, a.get("content", "").strip())
        elif tag == "script" and "ld+json" in a.get("type", "").lower():
            self._in_jsonld, self._buffer = True, []

    def handle_data(self, data):
        if self._in_jsonld:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._in_jsonld:
            self.jsonld.append("".join(self._buffer))
            self._in_jsonld = False


def _normalize_url(u: str) -> str:
    try:
        p = urlparse(u.strip())
    except ValueError:  # such as an unclosed bracket in the host
        return u.strip()
    netloc = p.netloc.lower()
    if (p.scheme == "https" and netloc.endswith(":443")) or (p.scheme == "http" and netloc.endswith(":80")):
        netloc = netloc.rsplit(":", 1)[0]
    return urlunparse((p.scheme.lower(), netloc, p.path or "/", "", p.query, ""))


def _join(base: str, target: str) -> str:
    try:
        return urljoin(base, target)
    except ValueError:
        return target


def _jsonld_date_modified(blocks: list[str], url: str) -> str:
    """dateModified of the main node: the one matching the URL, else WebPage/Article, else the first."""
    found: list[tuple[int, str]] = []
    target = _normalize_url(url)
    for block in blocks:
        try:
            stack = [json.loads(block)]
        except (ValueError, RecursionError):
            continue
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                if isinstance(node.get("dateModified"), str):
                    ident = str(node.get("@id") or node.get("url") or "")
                    kind = node.get("@type")
                    priority = 2
                    if ident and _normalize_url(ident.split("#")[0]) == target:
                        priority = 0
                    elif any(t in MAIN_TYPES for t in (kind if isinstance(kind, list) else [kind])):
                        priority = 1
                    found.append((priority, node["dateModified"]))
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    return min(found)[1] if found else ""


def _verify(client: _Client, e: _Entry, tolerance: float) -> None:
    r = client.get(e.loc, allow_redirects=False)
    if r is None:
        e.add("FAIL", "no_response", "no response (network error or 429)")
        return
    v = e.verification
    v["status"] = r.status_code
    if r.status_code in net.REDIRECTS:
        v["redirects_to"] = _join(e.loc, r.headers.get("Location", ""))
        e.add("FAIL", "redirect", f"redirects ({r.status_code}) to {v['redirects_to']}")
        return
    if r.status_code != 200:
        e.add("FAIL", "status", f"returns {r.status_code}")
        return
    noindex = "noindex" in r.headers.get("X-Robots-Tag", "").lower()
    header = r.headers.get("Last-Modified", "")
    v.update(last_modified_header=header, canonical="", article_modified="", jsonld_modified="")
    kind = r.headers.get("Content-Type", "")
    if "html" in kind.lower():
        reader = _HeadReader()
        try:
            reader.feed(net.decode_html(r.content, kind))
        except Exception:  # noqa: BLE001
            pass
        v["canonical"] = _join(e.loc, reader.canonical) if reader.canonical else ""
        v["article_modified"] = (reader.dates.get("article:modified_time", "") or
                                 reader.dates.get("og:updated_time", "") or reader.dates.get("datemodified", ""))
        v["jsonld_modified"] = _jsonld_date_modified(reader.jsonld, e.loc)
        noindex = noindex or any("noindex" in x or "none" == x.strip() for x in reader.robots)
    v["noindex"] = noindex
    if noindex:
        e.add("FAIL", "noindex", "noindex (meta robots or X-Robots-Tag) on a URL listed in the sitemap")
    if v["canonical"] and _normalize_url(v["canonical"]) != _normalize_url(e.loc):
        e.add("FAIL", "canonical", f"canonical points to another URL: {v['canonical']}")

    declared = _parse_w3c(e.lastmod) if e.lastmod else None
    largest = None
    v["dates_compared"] = 0
    v["header_difference_days"] = None
    if declared:
        def difference(dt: datetime) -> float:
            if "T" not in e.lastmod:  # date-only lastmod: compare at day level
                return abs((dt.date() - declared.date()).days)
            return abs((dt - declared).total_seconds()) / 86400

        for label, raw in (("JSON-LD dateModified", v["jsonld_modified"]),
                           ("modified date meta tag", v["article_modified"])):
            dt = _parse_page_date(raw) if raw else None
            if not dt:
                continue
            diff = difference(dt)
            v["dates_compared"] += 1
            largest = diff if largest is None else max(largest, diff)
            if diff > tolerance:
                e.add("WARNING", "page_date",
                      f"lastmod {e.lastmod} differs by {diff:.1f} day(s) from the {label} ({raw})")
        # The Last-Modified header of a CMS with cache is often the cache time:
        # it only becomes a WARNING when the page has no date of its own.
        dt = _parse_http_date(header) if header else None
        if dt:
            diff = difference(dt)
            own_date = v["dates_compared"] > 0
            if diff > tolerance:
                v["header_difference_days"] = round(diff, 1)
                if not own_date:
                    e.add("WARNING", "header_date",
                          f"lastmod {e.lastmod} differs by {diff:.1f} day(s) from the header "
                          f"Last-Modified ({header}), and the page has no date of its own")
            if not own_date:
                v["dates_compared"] = 1
                largest = diff
    v["max_difference_days"] = round(largest, 2) if largest is not None else None


# ------------------------------------------------------------------ audit
def _audit(entries: list[_Entry], same_ratio: float, min_urls: int, now: datetime) -> list[dict]:
    """Checks that need only the sitemap. Returns the alerts about groups of URLs."""
    alerts: list[dict] = []
    for e in entries:
        if not e.lastmod:
            e.add("WARNING", "missing", "no <lastmod>")
            continue
        dt = _parse_w3c(e.lastmod)
        if not dt:
            e.add("FAIL", "format", f"lastmod not in W3C Datetime format: {e.lastmod!r}")
            continue
        slack = timedelta(hours=14) if "T" not in e.lastmod else timedelta(minutes=5)
        if dt > now + slack:
            e.add("FAIL", "future", f"lastmod in the future: {e.lastmod}")

    def same_date(group: list[_Entry], label: str) -> None:
        keys = [(e, _same_key(e.lastmod)) for e in group if e.lastmod and _parse_w3c(e.lastmod)]
        if not keys or len(keys) < min_urls:
            return
        value, count = Counter(k for _, k in keys).most_common(1)[0]
        ratio = count / len(keys)
        if ratio >= same_ratio:
            alerts.append({"severity": "WARNING", "rule": "same_lastmod",
                           "message": f"{label}: {count} of {len(keys)} URLs ({ratio:.0%}) with the same lastmod "
                                      f"{value} (a sign of lastmod generated at build time)"})
            for e, key in keys:
                if key == value:
                    e.add("WARNING", "same_lastmod", f"lastmod repeated in {ratio:.0%} of the URLs of {label}")

    same_date(entries, "whole sitemap")
    by_sitemap: dict[str, list[_Entry]] = defaultdict(list)
    for e in entries:
        by_sitemap[e.sitemap].append(e)
    if len(by_sitemap) > 1:
        for name, group in by_sitemap.items():
            same_date(group, name)
    for name, group in by_sitemap.items():
        declared = group[0].lastmod_index
        if not declared or len(group) < 2:
            continue
        key = _same_key(declared)
        if all(e.lastmod and _same_key(e.lastmod) == key for e in group):
            alerts.append({"severity": "WARNING", "rule": "same_as_index",
                           "message": f"{name}: all {len(group)} URLs have the same lastmod as the sitemap index "
                                      f"({declared})"})
            for e in group:
                e.add("WARNING", "same_as_index", "lastmod identical to the sitemap index")
    return alerts


def _live_summary(sample: list[_Entry], tolerance_days: float) -> dict:
    clean = [e for e in sample if e.verification.get("status") == 200
             and not any(i["severity"] == "FAIL" for i in e.issues)]
    comparable = [e for e in clean if e.verification.get("dates_compared")]
    return {
        "sample": [e.loc for e in sample], "tolerance_days": tolerance_days, "clean": len(clean),
        "comparable": len(comparable), "consistent": sum(not e.has(*DATE_RULES) for e in comparable),
        "header_only_differs": sum(e.verification.get("header_difference_days") is not None
                                   and not e.has("header_date") for e in sample),
        "no_date": [e.loc for e in sample if e.verification.get("status") == 200 and not any(
            e.verification.get(k) for k in ("jsonld_modified", "article_modified", "last_modified_header"))],
    }


def check(ctx, source: str, verify: bool = False, sample: int = 20, seed: int = 42, tolerance_days: float = 2,
          same_ratio: float = 0.5, min_urls: int = 5, delay: float = 1.0, max_urls: int = 50000) -> dict:
    """source: URL of a sitemap, sitemap index or robots.txt, or a local .xml/.xml.gz file.
    verify: downloads a random sample of the URLs and compares each one with the page."""
    client = _Client(ctx, delay)
    errors: list[tuple[str, str]] = []

    def fetch(url: str) -> bytes | None:
        if not is_url(url):
            if url == source:
                return ctx.read_bytes(url, limit=SITEMAP_BYTES)
            errors.append((url, "child sitemap without an absolute URL"))
            return None
        r = client.get(url, max_bytes=SITEMAP_BYTES)
        if r is None:
            return None
        if r.status_code != 200:
            errors.append((url, f"sitemap returned {r.status_code}"))
            return None
        return r.content

    everything: list[_Entry] = []
    try:
        _read_sitemap(fetch, source, everything, errors, set())
    except net.RequestLimit:
        client.notes.append(f"the sitemap was not read to the end: {client.stopped}")
    seen: set[str] = set()
    entries, repeated = [], []
    for e in everything:
        if e.loc in seen:
            repeated.append(e.loc)
        else:
            seen.add(e.loc)
            entries.append(e)
    entries = entries[:max_urls]
    if not entries:
        details = [f"{u}: {m}" for u, m in errors + client.failures] + ([client.stopped] if client.stopped else [])
        raise ToolkitError("\n  ".join(["No URL found in the sitemap."] + details))

    now = datetime.now(timezone.utc)
    alerts = _audit(entries, same_ratio, min_urls, now)

    live = None
    if verify:
        chosen = random.Random(seed).sample(entries, max(0, min(sample, len(entries))))
        done: list[_Entry] = []
        for e in chosen:
            try:
                _verify(client, e, tolerance_days)
            except net.RequestLimit:
                client.notes.append(f"live check stopped after {len(done)} of {len(chosen)} URL(s): {client.stopped}")
                break
            done.append(e)
        live = _live_summary(done, tolerance_days)

    counts = Counter(i["severity"] for e in entries for i in e.issues)
    dates = sorted(d for d in (_parse_w3c(e.lastmod) for e in entries if e.lastmod) if d)
    return {
        "check": "sitemap", "source": source, "ok": not (counts or alerts or repeated),
        "complete": not client.stopped, "counts": {"FAIL": counts["FAIL"], "WARNING": counts["WARNING"]},
        "url_count": len(entries), "sitemaps": sorted({e.sitemap for e in entries}),
        "with_lastmod": sum(bool(e.lastmod) for e in entries),
        "oldest": f"{dates[0]:%Y-%m-%d}" if dates else "", "newest": f"{dates[-1]:%Y-%m-%d}" if dates else "",
        "today": f"{now:%Y-%m-%d}", "repeated_urls": repeated, "alerts": alerts, "live": live,
        "read_failures": [{"url": u, "error": m} for u, m in errors + client.failures], "notes": client.notes,
        "parameters": {"verify": verify, "sample": sample, "seed": seed, "tolerance_days": tolerance_days,
                       "same_ratio": same_ratio, "min_urls": min_urls, "max_urls": max_urls},
        "urls": [{"url": e.loc, "sitemap": e.sitemap, "lastmod": e.lastmod or "",
                  "lastmod_index": e.lastmod_index or "",
                  "severity": max((i["severity"] for i in e.issues), key=("WARNING", "FAIL").index, default="OK"),
                  "issues": e.issues, "verification": e.verification} for e in entries],
    }


def render(result: dict, limit: int = 10) -> str:
    """Text report. limit: examples shown per section."""
    urls, live = result["urls"], result["live"]
    out = [f"\n=== {TITLE}: {result['source']} ===",
           f"{len(urls)} URL(s) in {len(result['sitemaps'])} sitemap(s) | with lastmod: {result['with_lastmod']} "
           f"({result['with_lastmod'] / len(urls):.0%}) | URLs repeated in the sitemap: {len(result['repeated_urls'])}"]
    out += [f"  WARNING  URL listed more than once: {u}" for u in result["repeated_urls"][:limit]]
    if result["oldest"]:
        out.append(f"oldest lastmod: {result['oldest']} | most recent: {result['newest']} | "
                   f"today (UTC): {result['today']}")

    def section(title: str, rules: tuple) -> None:
        items = [(u["url"], i["message"]) for u in urls for i in u["issues"] if i["rule"] in rules]
        if not items:
            return
        out.append(f"\n{title}: {len(items)}")
        out.extend(f"  {url}\n      {message}" for url, message in items[:limit])
        if len(items) > limit:
            out.append(f"  ... and {len(items) - limit} more")

    out.append("")
    out += [f"{a['severity']}  {a['message']}" for a in result["alerts"]]
    section("FAIL  lastmod not in W3C Datetime format", ("format",))
    section("FAIL  lastmod in the future", ("future",))
    missing = [u["url"] for u in urls if not u["lastmod"]]
    if missing:
        out.append(f"\nWARNING  no <lastmod>: {len(missing)} URL(s)")
        out += [f"  {u}" for u in missing[:limit]]
    if live:
        out.append(f"\nLive check: sample of {len(live['sample'])} URL(s), tolerance {live['tolerance_days']:g} day(s)")
        out.append(f"  200, indexable and with a self canonical: {live['clean']} | with a date to compare: "
                   f"{live['comparable']} | lastmod consistent with the page: {live['consistent']}")
        if live["header_only_differs"]:
            out.append(f"  {live['header_only_differs']} URL(s) with a Last-Modified header outside the tolerance, "
                       "but with a consistent date of their own on the page (cache header, informational)")
        section("FAIL  status, redirect, canonical or noindex", LIVE_RULES)
        section("WARNING  lastmod differs from the page", DATE_RULES)
        if live["no_date"]:
            out.append(f"\n  {len(live['no_date'])} URL(s) in the sample with no date on the page or in the header "
                       "to compare:")
            out += [f"    {u}" for u in live["no_date"][:limit]]
    else:
        out.append("\n(Without --verify: file checks only. Use --verify --sample N to compare with the pages.)")
    if result["read_failures"]:
        out.append("\nRead failures:")
        out += [f"  {f['url']}: {f['error']}" for f in result["read_failures"][:20]]
    out.append(f"\nSummary: FAIL {result['counts']['FAIL']} | WARNING {result['counts']['WARNING']} | "
               f"URLs without issues: {sum(not u['issues'] for u in urls)} of {len(urls)}")
    if not result["complete"]:
        out.append("Incomplete run: the request or time limit was reached; this report covers only what was read.")
    out.append("(Adjustable thresholds. Google does not publish a repeated lastmod percentage or a tolerance in days.)")
    return "\n".join(out)
