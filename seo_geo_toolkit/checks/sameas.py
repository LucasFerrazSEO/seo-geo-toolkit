"""Audits the sameAs of the entities (Organization and Person) declared in JSON-LD,
with a cross-check on Wikidata.

Reads URLs or local HTML files, finds the organization and person nodes in every
JSON-LD block and, for each one, lists the sameAs, flags duplicated, malformed,
http and tracked URLs, checks whether each URL answers and compares a Wikidata
sameAs with the public API (item, label, official website, profiles). With
several pages, compares the name, url and @id of the same entity between them.

Limitations: JavaScript is not run, so JSON-LD injected in the browser is not
seen. Social profiles often refuse bots: "not verifiable" is a request for a
manual check, not an error. Wikidata reciprocity covers only the properties of the
internal map. Nothing here guarantees a Knowledge Panel, a Google position or a
citation by AI.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from urllib.parse import parse_qsl, urlparse

from .. import net
from ..context import is_url
from ..errors import ToolkitError

TITLE = "entity-sameas-check"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"

ORG_TYPES = {
    "Organization", "LocalBusiness", "ProfessionalService", "Corporation", "NGO",
    "OnlineBusiness", "OnlineStore", "NewsMediaOrganization", "EducationalOrganization",
    "MedicalOrganization", "GovernmentOrganization", "SportsOrganization", "Airline",
    "Consortium", "PerformingGroup", "ResearchOrganization", "WorkersUnion", "Store",
    "Restaurant", "FoodEstablishment", "LegalService", "Attorney", "AccountingService",
    "FinancialService", "HomeAndConstructionBusiness", "AutomotiveBusiness",
    "HealthAndBeautyBusiness", "RealEstateAgent", "MedicalBusiness", "MedicalClinic",
    "Dentist", "Physician", "Hospital", "LodgingBusiness", "TravelAgency",
    "EmploymentAgency", "EntertainmentBusiness", "SportsActivityLocation",
}
PERSON_TYPES = {"Person", "Patient"}

TRACKING_PARAMS = re.compile(
    r"^(utm_[a-z]+|fbclid|gclid|gbraid|wbraid|msclkid|dclid|igshid|igsh|mc_cid|mc_eid|"
    r"_hsenc|_hsmi|yclid|twclid|ttclid|li_fat_id|si|ref_src|ref)$",
    re.I,
)

# Domains that often refuse bots: 401/403/429/999 become "not verifiable".
BOT_BLOCKERS = (
    "linkedin.com", "instagram.com", "facebook.com", "fb.com", "x.com",
    "twitter.com", "tiktok.com", "threads.net", "pinterest.com", "medium.com",
)

# Small map: domain -> external identifier property on Wikidata.
PROPERTY_NAMES = {
    "P2002": "X/Twitter", "P2013": "Facebook", "P4264": "LinkedIn (company)",
    "P6634": "LinkedIn (person)", "P2003": "Instagram", "P2397": "YouTube (channel)",
    "P11245": "YouTube (handle)", "P2037": "GitHub", "P856": "official website",
}

LEVELS = {"OK": 0, "INFO": 1, "WARNING": 2, "FAIL": 3}

RE_SCRIPT = re.compile(
    r"<script\b[^>]*type\s*=\s*[\"']?application/ld\+json[\"']?[^>]*>(.*?)</script>",
    re.I | re.S,
)
RE_QID = re.compile(r"wikidata\.org/(?:wiki|entity)/(Q\d+)", re.I)


# --------------------------------------------------------------------------- network
class _Client:
    """Session with a delay between requests and one retry after HTTP 429."""

    def __init__(self, ctx, delay: float, timeout: float, offline: bool):
        self.ctx = ctx
        self.delay = max(0.0, delay)
        self.timeout = timeout
        self.offline = offline
        self.requests = 0
        self.stopped = ""  # message of the request or time limit, once reached
        self._session = None
        self._last = 0.0

    def request(self, method: str, url: str, **kw) -> net.Response:
        if self._session is None:
            self._session = self.ctx.session(net.USER_AGENT)
            self._session.headers.update({"Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8"})
        kw.setdefault("timeout", self.timeout)
        for attempt in range(2):
            missing = self.delay - (time.monotonic() - self._last)
            if missing > 0:
                self._session.pause(missing)
            self._last = time.monotonic()
            self.requests += 1
            try:
                resp = self._session.request(method, url, **kw)
            except net.RequestLimit as exc:
                self.requests -= 1
                self.stopped = str(exc)
                raise
            if resp.status_code == 429 and attempt == 0:
                wait = resp.headers.get("Retry-After", "")
                self._session.pause(min(max(int(wait) if wait.isdigit() else 10, 1), 30))
                continue
            break
        return resp


# ------------------------------------------------------------------- utilities
def _parse(url: str):
    try:
        return urlparse(url)
    except ValueError:  # such as an unclosed bracket in the host
        return urlparse("")


def _normalize_name(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text).split())


def _base_host(url: str) -> str:
    host = (_parse(url).hostname or "").lower()
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host


def _same_domain(a: str, b: str) -> bool:
    return bool(a) and bool(b) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def _url_key(url: str) -> str:
    """Comparable form of a URL (scheme and trailing slash ignored)."""
    p = _parse(url.strip())
    if not (p.netloc or p.path or p.query):
        return url.strip().casefold()
    return f"{_base_host(url)}{p.path.rstrip('/')}".casefold() + (f"?{p.query}" if p.query else "")


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _node_types(node: dict) -> list[str]:
    return [t.rsplit("/", 1)[-1].rsplit(":", 1)[-1] for t in _as_list(node.get("@type")) if isinstance(t, str)]


def _text_of(value) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    if isinstance(value, dict):
        value = value.get("@value") or value.get("@id") or ""
    return str(value).strip() if value else ""


# ------------------------------------------------------------- JSON-LD reading
def _extract_blocks(html: str) -> tuple[list, list[str]]:
    blocks, errors = [], []
    for i, m in enumerate(RE_SCRIPT.finditer(html), 1):
        raw = m.group(1).strip()
        raw = re.sub(r"^\s*(<!--|<!\[CDATA\[)", "", raw)
        raw = re.sub(r"(-->|\]\]>)\s*$", "", raw).strip()
        if not raw:
            continue
        try:
            blocks.append(json.loads(raw))
        except json.JSONDecodeError as exc:
            errors.append(f"invalid JSON-LD block {i}: {exc.msg} (line {exc.lineno})")
        except RecursionError:
            errors.append(f"invalid JSON-LD block {i}: nested too deep")
    return blocks, errors


def _entity_nodes(blocks: list) -> list[dict]:
    """Organization and person nodes at any depth, in document order."""
    found, stack = [], [blocks]
    while stack:
        value = stack.pop()
        if isinstance(value, list):
            stack.extend(reversed(value))
        elif isinstance(value, dict):
            if any(t in ORG_TYPES or t in PERSON_TYPES for t in _node_types(value)):
                found.append(value)
            stack.extend(reversed([child for key, child in value.items() if key != "@context"]))
    return found


def _node_class(types: list[str]) -> str:
    person = any(t in PERSON_TYPES for t in types) and not any(t in ORG_TYPES for t in types)
    return "Person" if person else "Organization"


def _load(ctx, source: str, client: _Client) -> tuple[str, str, str]:
    """Returns (html, final_url, error)."""
    if not is_url(source):
        try:
            return ctx.read_text(source), "", ""
        except ToolkitError as exc:
            message = str(exc)
            if message.endswith("not found or no permission") or message.startswith("not a regular file"):
                message = "not an existing file nor an http(s) URL"
            return "", "", message
    if client.offline:
        return "", "", "--offline mode does not fetch URLs"
    try:
        resp = client.request("GET", source, allow_redirects=True)
    except net.RequestLimit:
        raise
    except net.RequestException as exc:
        return "", "", f"fetch failed: {net.reason(exc)}"
    if resp.status_code >= 400:
        return "", resp.url, f"HTTP {resp.status_code}"
    return net.decode_html(resp.content, resp.headers.get("Content-Type", "")), resp.url, ""


# ------------------------------------------------------------- URL check
def _check_url(url: str, client: _Client, cache: dict) -> dict:
    if url in cache:
        return cache[url]
    res = {"url": url, "status": None, "final_url": url, "class": "", "severity": "OK", "detail": ""}
    try:
        resp = client.request("HEAD", url, allow_redirects=True)
        if resp.status_code in (400, 403, 404, 405, 501) or resp.status_code >= 500:
            resp = client.request("GET", url, allow_redirects=True, max_bytes=1)  # only the status matters
        res["status"] = resp.status_code
        res["final_url"] = resp.url
        first = resp.history[0].status_code if resp.history else None
        code = resp.status_code
        blocks_bots = any(_same_domain(_base_host(url), d) for d in BOT_BLOCKERS)
        if code == 999 or (code in (401, 403, 429) and blocks_bots):
            res.update({"class": "not verifiable by bot", "severity": "INFO",
                        "detail": f"HTTP {code}: the site refuses bots; check in a browser"})
        elif code in (401, 403):
            res.update({"class": "not verifiable by bot", "severity": "INFO",
                        "detail": f"HTTP {code}: access denied to the bot; check in a browser"})
        elif code == 429:
            res.update({"class": "rate limited", "severity": "INFO",
                        "detail": "HTTP 429 even after waiting; check later"})
        elif 200 <= code < 300:
            if resp.history and _url_key(resp.url) != _url_key(url):
                res.update({"class": "redirects", "severity": "INFO",
                            "detail": f"{first} -> {resp.url} (consider using the final URL)"})
            else:
                res.update({"class": "OK", "severity": "OK", "detail": f"HTTP {code}"})
        elif 300 <= code < 400:
            res.update({"class": "redirects", "severity": "WARNING", "detail": f"HTTP {code} with no final destination"})
        elif 400 <= code < 500:
            res.update({"class": "4xx error", "severity": "FAIL", "detail": f"HTTP {code}: profile missing or removed"})
        else:
            res.update({"class": "5xx error", "severity": "WARNING", "detail": f"HTTP {code}: server error, try again later"})
    except net.RequestLimit:
        raise
    except net.BlockedURL as exc:
        res.update({"class": "not checked", "severity": "INFO", "detail": str(exc)})
    except net.Timeout:
        res.update({"class": "timeout", "severity": "WARNING", "detail": f"no response in {client.timeout:g} s"})
    except net.RequestException as exc:
        res.update({"class": "no connection", "severity": "FAIL", "detail": exc.__class__.__name__})
    cache[url] = res
    return res


# ------------------------------------------------------------------ Wikidata
def _qid(url: str) -> str:
    m = RE_QID.search(url)
    return m.group(1).upper() if m else ""


def _profile_identifier(url: str) -> tuple[str, str]:
    """(property, identifier) of a profile, using the domain -> property map."""
    p = _parse(url)
    host = _base_host(url)
    seg = [s for s in p.path.split("/") if s]
    if not seg:
        return "", ""
    if _same_domain(host, "twitter.com") or _same_domain(host, "x.com"):
        return "P2002", seg[0].lstrip("@")
    if _same_domain(host, "facebook.com"):
        if seg[0] == "profile.php":
            return "P2013", dict(parse_qsl(p.query)).get("id", "")
        return "P2013", seg[0]
    if _same_domain(host, "linkedin.com") and len(seg) >= 2:
        if seg[0] == "company":
            return "P4264", seg[1]
        if seg[0] == "in":
            return "P6634", seg[1]
    if _same_domain(host, "instagram.com"):
        return "P2003", seg[0]
    if _same_domain(host, "youtube.com"):
        if seg[0] == "channel" and len(seg) >= 2:
            return "P2397", seg[1]
        if seg[0].startswith("@"):
            return "P11245", seg[0][1:]
    if _same_domain(host, "github.com"):
        return "P2037", seg[0]
    return "", ""


def _claim_values(entity: dict, prop: str) -> list[str]:
    values = []
    for c in entity.get("claims", {}).get(prop, []):
        v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(v, str):
            values.append(v)
    return values


def _fetch_wikidata(qids: list[str], client: _Client) -> tuple[dict, str]:
    """Returns ({requested_qid: entity or {"missing": True}}, error)."""
    out: dict = {}
    for i in range(0, len(qids), 50):
        batch = qids[i:i + 50]
        try:
            resp = client.request("GET", WIKIDATA_API, params={
                "action": "wbgetentities", "ids": "|".join(batch), "format": "json",
                "props": "info|labels|aliases|claims", "languages": "pt|pt-br|en|mul",
            })
            data = resp.json()
        except net.RequestLimit:
            return out, "not checked (request or time limit reached)"
        except (net.RequestException, ValueError) as exc:
            return out, f"Wikidata API unavailable ({exc.__class__.__name__})"
        if "error" in data:
            # One missing id breaks the whole batch: query one by one.
            if len(batch) > 1:
                for q in batch:
                    partial, error = _fetch_wikidata([q], client)
                    out.update(partial)
                    if error:
                        return out, error
                continue
            out[batch[0]] = {"missing": True}
            continue
        entities = data.get("entities", {})
        for q in batch:
            ent = entities.get(q)
            if ent is None:
                ent = next((o for o in entities.values() if o.get("redirects", {}).get("from") == q), None)
            out[q] = {"missing": True} if ent is None or "missing" in ent else ent
    return out, ""


def _evaluate_wikidata(qid: str, ent: dict, names: set[str], site_domain: str,
                       same_as: list[str]) -> list[tuple[str, str]]:
    if ent.get("missing"):
        return [("FAIL", f"Wikidata {qid}: the item does not exist (deleted or wrong id); remove it from sameAs")]
    findings: list[tuple[str, str]] = []
    real_id = ent.get("id", qid)
    if real_id != qid:
        findings.append(("WARNING", f"Wikidata {qid}: redirected to {real_id} (merged item); update the sameAs"))
    labels = {lang: v.get("value", "") for lang, v in ent.get("labels", {}).items()}
    aliases = [a.get("value", "") for group in ent.get("aliases", {}).values() for a in group]
    names_norm = {_normalize_name(n) for n in names if n}
    labels_norm = {_normalize_name(v) for v in labels.values() if v}
    aliases_norm = {_normalize_name(v) for v in aliases if v}
    shown = " / ".join(f"{k}: {v}" for k, v in labels.items()) or "no pt/en label"
    if not names_norm:
        findings.append(("INFO", f"Wikidata {real_id}: node has no name to compare ({shown})"))
    elif names_norm & labels_norm:
        findings.append(("OK", f"Wikidata {real_id}: label matches the name ({shown})"))
    elif names_norm & aliases_norm:
        findings.append(("INFO", f"Wikidata {real_id}: name matches only an alias, not the label ({shown})"))
    else:
        findings.append(("WARNING", f"Wikidata {real_id}: label ({shown}) does not match the name of the node"))
    sites = _claim_values(ent, "P856")
    if not sites:
        findings.append(("WARNING", f"Wikidata {real_id}: no P856 (official website)"))
    elif site_domain and any(_same_domain(_base_host(s), site_domain) for s in sites):
        findings.append(("OK", f"Wikidata {real_id}: P856 points to {site_domain}"))
    elif site_domain:
        findings.append(("WARNING", f"Wikidata {real_id}: P856 = {', '.join(sites)}, not {site_domain}"))
    # Partial reciprocity, using the domain -> property map.
    listed, missing = [], []
    for u in same_as:
        prop, ident = _profile_identifier(u)
        if not prop or not ident:
            continue
        values = {v.casefold() for v in _claim_values(ent, prop)}
        (listed if ident.casefold() in values else missing).append(f"{PROPERTY_NAMES[prop]} ({prop})")
    if listed or missing:
        msg = f"Wikidata {real_id}: lists {len(listed)} of {len(listed) + len(missing)} sameAs profile(s)"
        if missing:
            msg += f"; missing: {', '.join(missing)}"
        findings.append(("OK" if not missing else "INFO", msg))
    return findings


# ------------------------------------------------------------------ check
def _collect(ctx, sources: list[str], client: _Client, notes: list[str]) -> tuple[list[dict], dict[str, dict]]:
    """Reads the pages and merges the nodes that share an @id."""
    pages: list[dict] = []
    entities: dict[str, dict] = {}
    for n, source in enumerate(sources):
        try:
            html, final_url, error = _load(ctx, source, client)
        except net.RequestLimit:
            notes.append(f"{len(sources) - n} source(s) not read: {client.stopped}")
            break
        page = {"source": source, "final_url": final_url, "error": error, "blocks": 0, "jsonld_errors": [], "nodes": 0}
        pages.append(page)
        if error:
            continue
        blocks, errors = _extract_blocks(html)
        nodes = _entity_nodes(blocks)
        page.update(blocks=len(blocks), jsonld_errors=errors, nodes=len(nodes))
        page_url = final_url or source
        for i, node in enumerate(nodes):
            types = _node_types(node)
            ident = _text_of(node.get("@id"))
            ent = entities.setdefault(ident or f"{page_url}#no-id-{i}", {
                "id": ident, "types": [], "class": _node_class(types), "pages": [],
                "names": {}, "urls": {}, "aliases": set(), "same_as": [], "occurrences": [],
            })
            for t in types:
                if t not in ent["types"]:
                    ent["types"].append(t)
            if page_url not in ent["pages"]:
                ent["pages"].append(page_url)
            for field, value in (("names", _text_of(node.get("name"))), ("urls", _text_of(node.get("url")))):
                if value and page_url not in ent[field].setdefault(value, []):
                    ent[field][value].append(page_url)
            ent["aliases"].update(a for a in _as_list(node.get("alternateName")) if isinstance(a, str))
            same_as = [_text_of(s) for s in _as_list(node.get("sameAs")) if _text_of(s)]
            if same_as:
                ent["occurrences"].append(same_as)
            for s in same_as:
                if s not in ent["same_as"]:
                    ent["same_as"].append(s)
    return pages, entities


def check(ctx, sources: list[str], max_urls: int = 50, delay: float = 1.0, timeout: float = 15.0,
          wikidata: bool = True, all_nodes: bool = False, offline: bool = False) -> dict:
    """sources: URLs or local HTML files. offline: structural checks only, no request.
    all_nodes: also audits the nodes without @id, omitted by default."""
    sources = list(dict.fromkeys([sources] if isinstance(sources, str) else sources))
    if not sources:
        raise ToolkitError("provide at least one URL or HTML file")
    notes: list[str] = []
    if not offline and not ctx.network and not any(is_url(s) for s in sources):
        offline = True
        notes.append("network access is turned off: structural checks only")
    client = _Client(ctx, delay, timeout, offline)
    pages, entities = _collect(ctx, sources, client, notes)

    qids = sorted({_qid(s) for ent in entities.values() for s in ent["same_as"] if _qid(s)})
    wd, wd_error = _fetch_wikidata(qids, client) if wikidata and not offline and qids else ({}, "")

    cache: dict = {}
    checked = omitted = 0
    audited: list[dict] = []
    for ent in entities.values():
        if not ent["id"] and not all_nodes:
            omitted += 1  # review author, cited publisher and similar
            continue
        found: list[tuple[str, str]] = []
        if not ent["id"]:
            found.append(("INFO", "node without @id: other pages and the graph cannot reference this entity"))
        if not ent["names"]:
            found.append(("WARNING", "node without name"))
        if len(ent["names"]) > 1:
            detail = "; ".join(f'"{n}" on {len(p)} page(s)' for n, p in ent["names"].items())
            found.append(("WARNING", f"same @id with a different name: {detail}"))
        if len({_url_key(u) for u in ent["urls"]}) > 1:
            found.append(("WARNING", f"same @id with a different url: {', '.join(ent['urls'])}"))
        if not ent["same_as"]:
            found.append(("INFO", "no sameAs"))
        for urls in ent["occurrences"]:
            seen: dict = {}
            for s in urls:
                seen.setdefault(_url_key(s), []).append(s)
            for equal in seen.values():
                if len(equal) > 1:
                    found.append(("WARNING", f"duplicated sameAs ({len(equal)}x): {equal[0]}"))
        site_domain = _base_host(next(iter(ent["urls"]), "") or (ent["pages"][0] if ent["pages"] else ""))
        items = []
        for s in ent["same_as"]:
            p = _parse(s)
            item: dict = {"url": s, "severity": "OK", "details": []}
            items.append(item)
            if p.scheme not in ("http", "https") or not p.netloc:
                item["severity"] = "FAIL"
                item["details"].append("malformed URL or no http(s) scheme")
                continue
            if p.scheme == "http":
                item["severity"] = "WARNING"
                item["details"].append("uses http instead of https")
            tracking = [k for k, _ in parse_qsl(p.query, keep_blank_values=True) if TRACKING_PARAMS.match(k)]
            if tracking:
                item["severity"] = "WARNING"
                item["details"].append(f"tracking parameter: {', '.join(tracking)}")
            qid = _qid(s)
            if qid:
                item["wikidata"] = qid
                if qid in wd:
                    for level, msg in _evaluate_wikidata(qid, wd[qid], set(ent["names"]) | ent["aliases"],
                                                         site_domain, ent["same_as"]):
                        found.append((level, msg))
                        if LEVELS[level] >= LEVELS["WARNING"]:
                            item["severity"] = max(item["severity"], level, key=LEVELS.get)
                elif wd_error:
                    found.append(("INFO", f"Wikidata {qid}: {wd_error}"))
            elif offline:
                continue
            elif client.stopped:
                item["details"].append("not checked (request or time limit reached)")
            elif checked < max_urls:
                try:
                    checked += s not in cache
                    r = _check_url(s, client, cache)
                except net.RequestLimit:
                    item["details"].append("not checked (request or time limit reached)")
                    continue
                item["http"] = dict(r)
                item["details"].append(f"{r['class']}: {r['detail']}")
                item["severity"] = max(item["severity"], r["severity"], key=LEVELS.get)
            else:
                item["details"].append(f"not checked (--max-urls limit {max_urls})")
        levels = [level for level, _ in found] + [i["severity"] for i in items]
        audited.append({
            "id": ent["id"], "types": ent["types"], "class": ent["class"],
            "severity": max(levels, key=LEVELS.get) if levels else "OK",
            "names": ent["names"], "urls": ent["urls"], "pages": ent["pages"], "same_as": items,
            "findings": [{"severity": level, "message": msg} for level, msg in found],
        })

    # Consistency between pages: same name with a different @id.
    by_name: dict = {}
    for ent in entities.values():
        for name in ent["names"] if ent["id"] else ():
            by_name.setdefault((ent["class"], _normalize_name(name)), set()).add(ent["id"])
    consistency = [
        {"severity": "WARNING",
         "message": f'{cls} "{name}" published with {len(ids)} different @id values: {", ".join(sorted(ids))}'}
        for (cls, name), ids in sorted(by_name.items()) if len(ids) > 1 and name]

    if client.stopped and not any(client.stopped in n for n in notes):
        notes.append(f"stopped before the end: {client.stopped}")
    warnings, fails = _count(pages, audited, consistency)
    return {
        "check": "sameas", "source": sources, "ok": not (warnings or fails), "complete": not client.stopped,
        "counts": {"FAIL": fails, "WARNING": warnings}, "pages": pages, "entities": audited,
        "omitted_nodes": omitted, "consistency": consistency, "requests": client.requests, "notes": notes,
    }


def _count(pages: list[dict], entities: list[dict], consistency: list[dict]) -> tuple[int, int]:
    """(warnings, fails). A Wikidata sameAs counts by its findings, not twice."""
    levels = [f["severity"] for f in consistency]
    for page in pages:
        levels += ["FAIL"] if page["error"] else ["FAIL"] * len(page["jsonld_errors"])
    for ent in entities:
        levels += [i["severity"] for i in ent["same_as"] if not i.get("wikidata")]
        levels += [f["severity"] for f in ent["findings"]]
    return levels.count("WARNING"), levels.count("FAIL")


def render(result: dict, limit: int | None = None) -> str:
    """Text report. limit: sameAs URLs shown per entity (None = all)."""
    out = [f"=== {TITLE} ==="]
    for page in result["pages"]:
        moved = page["final_url"] and page["final_url"] != page["source"]
        label = page["source"] + (f" -> {page['final_url']}" if moved else "")
        if page["error"]:
            out.append(f"  FAIL     {label}: {page['error']}")
            continue
        out.append(f"  page     {label}: {page['blocks']} JSON-LD block(s), {page['nodes']} entity node(s)")
        out += [f"  FAIL     {e}" for e in page["jsonld_errors"]]
    for ent in result["entities"]:
        out.append(f"\n[{'/'.join(ent['types'])}] {' / '.join(ent['names']) or '(no name)'}")
        out.append(f"  @id: {ent['id'] or '(no @id)'}")
        if ent["urls"]:
            out.append(f"  url: {', '.join(ent['urls'])}")
        out.append(f"  pages: {len(ent['pages'])} | sameAs: {len(ent['same_as'])}")
        for item in ent["same_as"][:limit]:
            detail = "; ".join(item["details"]) or ("Wikidata (see below)" if item.get("wikidata") else "structure OK")
            out.append(f"  {item['severity']:<8} {item['url']}  [{detail}]")
        if limit is not None and len(ent["same_as"]) > limit:
            out.append(f"  ... and {len(ent['same_as']) - limit} more")
        out += [f"  {f['severity']:<8} {f['message']}" for f in ent["findings"]]
    if result["consistency"]:
        out.append("\nConsistency between pages:")
        out += [f"  {f['severity']:<8} {f['message']}" for f in result["consistency"]]
    if result["omitted_nodes"]:
        out.append(f"\n{result['omitted_nodes']} node(s) without @id omitted (review author, cited publisher and "
                   "similar); use --all-nodes to audit these nodes too.")
    counts = result["counts"]
    out.append(f"\nSummary: {len(result['entities'])} entity(ies) audited | WARNING {counts['WARNING']} | "
               f"FAIL {counts['FAIL']} | {result['requests']} request(s)")
    if not result["complete"]:
        out.append("Incomplete run: the request or time limit was reached; this report covers only what was read.")
    out.append("(\"not verifiable by bot\" asks for a manual check in a browser; it is not an error.)")
    return "\n".join(out)
