"""The checks of the toolkit and their options, described once.

The command line and the MCP server are both built from this list, so they
offer the same checks, with the same options and the same result.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from importlib import import_module

from .errors import ToolkitError

CATEGORIES = ("search", "training", "other")
DECIMALS = ("auto", "comma", "dot")


@dataclass(frozen=True)
class Param:
    name: str
    type: str  # string, integer, number, boolean, array (of strings)
    help: str
    default: object = None
    required: bool = False
    choices: tuple = ()
    minimum: float | None = None
    maximum: float | None = None
    cli: str = ""  # flag that differs from the name, such as --no-probes for probes

    @property
    def flag(self) -> str:
        return self.cli or "--" + self.name.replace("_", "-")

    def schema(self) -> dict:
        out: dict = {"type": self.type, "description": self.help}
        if self.type == "array":
            out.update(items={"type": "string", "maxLength": 4096}, maxItems=100)
            if self.required:
                out["minItems"] = 1
        if self.type == "string":
            out["maxLength"] = 4096
        for key, value in (("enum", list(self.choices)), ("minimum", self.minimum), ("maximum", self.maximum)):
            if value not in (None, []):
                out[key] = value
        if not self.required and self.default is not None:
            out["default"] = self.default
        return out


@dataclass(frozen=True)
class Check:
    name: str  # subcommand; the MCP tool has the same name with underscores
    title: str
    description: str
    params: tuple
    reads: str  # "source": file or URL, "file": files only, "url": network only, "none"
    module: str = ""

    @property
    def tool(self) -> str:
        return self.name.replace("-", "_")

    @property
    def _module(self):
        return import_module(f"{__package__}.checks.{self.module or self.tool}")

    def run(self, ctx, **options) -> dict:
        """Run the check. "complete" is false when a limit left part of the input out."""
        result = self._module.check(ctx, **options)
        result.setdefault("complete", True)
        cut = ctx.pages_cut()
        if cut:
            result["complete"] = False
            result["notes"] = [*(result.get("notes") or []),
                               *(f"only the first part of this page was read, it is too large: {url}" for url in cut)]
        return result

    def render(self, result: dict, limit: int | None = None) -> str:
        render = self._module.render
        if limit is not None and "limit" in render.__code__.co_varnames[:render.__code__.co_argcount]:
            return render(result, limit=limit)
        return render(result)

    def input_schema(self) -> dict:
        out: dict = {"type": "object", "properties": {p.name: p.schema() for p in self.params},
                     "additionalProperties": False}
        required = [p.name for p in self.params if p.required]
        if required:
            out["required"] = required
        return out

    def validate(self, args: dict) -> dict:
        """Check the arguments against the declared options."""
        known = {p.name: p for p in self.params}
        for name in args:
            if name not in known:
                raise ToolkitError(f"unknown argument: {name}. Accepted: {', '.join(known) or 'none'}")
        for p in self.params:
            if p.name not in args:
                if p.required:
                    raise ToolkitError(f"missing argument: {p.name}")
                continue
            value = args[p.name]
            kinds = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list}
            good = isinstance(value, kinds[p.type]) and not (p.type in ("integer", "number") and isinstance(value, bool))
            if good and p.type == "array":
                good = (len(value) <= 100 and (value or not p.required)
                        and all(isinstance(v, str) and len(v) <= 4096 for v in value))
            if good and p.type == "string":
                good = len(value) <= 4096
            if not good:
                raise ToolkitError(f"invalid value for {p.name}: expected {p.type}")
            if p.choices and value not in p.choices:
                raise ToolkitError(f"invalid value for {p.name}: use one of {', '.join(p.choices)}")
            # "not (a <= b)" also refuses NaN
            if p.minimum is not None and not value >= p.minimum or p.maximum is not None and not value <= p.maximum:
                raise ToolkitError(f"invalid value for {p.name}: from {p.minimum:g} to {p.maximum:g}")
        return args


def _source(what: str) -> Param:
    return Param("source", "string", f"{what}: file path or http(s) URL", required=True)


DELAY = Param("delay", "number", "seconds between requests", 1.0, minimum=0, maximum=60)
TIMEOUT = Param("timeout", "number", "time limit of each request, in seconds", 15.0, minimum=1, maximum=60)
CATEGORY = Param("category", "string", "only bots of this category", choices=CATEGORIES)

CHECKS = (
    Check("lint", "Citability lint",
          "Checks if each paragraph and section of a text can be quoted alone: length band, opening with a vague "
          "pronoun, number with no source, filler phrases, and first paragraph of each H2/H3. Word lists in "
          "Brazilian Portuguese.",
          (_source("text in HTML, Markdown or plain text"),
           Param("min_words", "integer", "minimum words per paragraph", 40, minimum=1, maximum=1000),
           Param("max_words", "integer", "maximum words per paragraph", 170, minimum=1, maximum=5000),
           Param("contractions", "boolean", "also flag colloquial contractions in Brazilian Portuguese", False),
           Param("extra_terms", "string", "text file with one extra filler phrase per line")), "source"),
    Check("headings", "Heading structure",
          "Checks the heading hierarchy of an HTML page: skipped level, number of H1 and empty headings.",
          (_source("HTML page"), Param("no_h1", "boolean", "the page must have no H1 (a fragment)", False)), "source"),
    Check("faq-parity", "FAQ and FAQPage parity",
          "Compares the FAQ questions visible on a page with the Question nodes of its FAQPage JSON-LD.",
          (_source("HTML page"),
           Param("faq_marker", "string", "headings, separated by comma, that open the visible FAQ section "
                                         "(default: common headings in English, Portuguese and Spanish)")), "source"),
    Check("directives", "Anti-citation directives",
          "Finds directives that block snippets and citation: nosnippet, noarchive, noimageindex, max-snippet and "
          "data-nosnippet, in the HTML and in the X-Robots-Tag header.",
          (_source("HTML page"),
           Param("header", "string", "value of the X-Robots-Tag header, when the source is a file")), "source"),
    Check("jsonld", "JSON-LD graph integrity",
          "Checks a JSON-LD @graph: missing or duplicated @id, dangling reference, orphan node and FAQPage with no "
          "Question.",
          (Param("sources", "array", "HTML, .json or .jsonld: file paths or http(s) URLs", required=True),
           Param("allow_external", "array", "URL prefix accepted as a reference outside the graph")), "source"),
    Check("sameas", "sameAs and entity check",
          "Audits the entities in the JSON-LD of one or more pages: sameAs links (status, redirect, format), "
          "consistency between pages and the matching Wikidata item.",
          (Param("sources", "array", "HTML pages: http(s) URLs or file paths", required=True),
           Param("max_urls", "integer", "maximum sameAs URLs requested", 50, minimum=1, maximum=200),
           Param("wikidata", "boolean", "query the Wikidata API", True, cli="--no-wikidata"),
           Param("all_nodes", "boolean", "also audit nodes with no @id", False),
           Param("offline", "boolean", "structure only, with no request", False), DELAY, TIMEOUT), "source"),
    Check("llms-txt", "llms.txt lint",
          "Checks the structure of an llms.txt file against the llmstxt.org convention.",
          (_source("llms.txt"),), "source"),
    Check("bots", "robots.txt and AI bots",
          "Tells, for each known AI bot, whether a robots.txt allows or blocks a path.",
          (_source("robots.txt"), Param("path", "string", "path to test", "/"), CATEGORY), "source"),
    Check("readiness", "AI readiness of a site",
          "Technical readiness index of a site, from 0 to 100, for being read by AI search: llms.txt, robots.txt, "
          "entity schema, meta description, signals for agents and FAQ parity. Not a prediction of citation.",
          (Param("url", "string", "site URL; the check uses the origin", required=True),
           Param("probes", "boolean", "request the home page with the User-Agent of three AI bots", True,
                 cli="--no-probes"), DELAY), "url"),
    Check("markdown", "Page as clean markdown",
          "Converts a page to markdown without menu, footer, forms and other interface: what a crawler that does not "
          "run JavaScript can read. Needs the optional packages.",
          (_source("HTML page"),), "source"),
    Check("cannibalization", "Search Console cannibalization",
          "Finds Search Console queries split between two or more URLs of the same site, in a CSV with query and page "
          "together.",
          (Param("source", "string", "CSV file", required=True),
           Param("min_impressions", "number", "minimum impressions of each URL", 10, minimum=0, maximum=1e9),
           Param("share", "number", "minimum % of impressions of the second URL for severity HIGH", 20,
                 minimum=0, maximum=100),
           Param("brand", "string", "brand terms to leave out, separated by comma"),
           Param("decimal", "string", "decimal separator of the numbers", "auto", choices=DECIMALS)), "file"),
    Check("serp-overlap", "Overlap between searches",
          "Compares the organic URLs of two or more saved searches and suggests which queries fit one page, with the "
          "dominant page type of each search. Fetches no search result.",
          (Param("sources", "array", "JSON files, one per search", required=True),
           Param("min_shared", "integer", "shared URLs for 'same group'", 4, minimum=1, maximum=10)), "file"),
    Check("links", "Internal link audit",
          "Crawls a site and audits its internal links: orphan pages, few inlinks, click depth, broken targets, "
          "redirects, generic anchors. Needs the optional packages.",
          (Param("url", "string", "start URL (optional when a sitemap is given)"),
           Param("sitemap", "string", "sitemap URL; enables the orphan check"),
           Param("max_urls", "integer", "maximum pages crawled", 300, minimum=1, maximum=5000),
           Param("body_only", "boolean", "count only links in the main content", False),
           Param("min_inlinks", "integer", "minimum pages linking to each page", 2, minimum=0, maximum=1000),
           Param("max_depth", "integer", "maximum click depth", 3, minimum=1, maximum=100),
           Param("max_anchors", "integer", "different anchors from which a URL is listed", 5, minimum=1, maximum=1000),
           Param("trailing_slash", "string", "how to treat the final slash", "keep", choices=("keep", "add", "remove")),
           Param("status", "boolean", "check the status of targets that were not crawled", True, cli="--no-status"),
           DELAY, TIMEOUT), "url"),
    Check("sitemap", "Sitemap lastmod audit",
          "Audits the lastmod of a sitemap: missing, invalid, in the future or the same date for many URLs. With "
          "verify, compares a sample with the pages.",
          (_source("sitemap, sitemap index (.xml or .xml.gz) or robots.txt"),
           Param("verify", "boolean", "download a sample and compare it with the pages", False),
           Param("sample", "integer", "sample size for verify", 20, minimum=1, maximum=500),
           Param("seed", "integer", "random seed of the sample", 42, minimum=0, maximum=2**31),
           Param("tolerance_days", "number", "tolerated difference, in days", 2, minimum=0, maximum=3650),
           Param("same_ratio", "number", "share of URLs with the same date that raises the alert", 0.5,
                 minimum=0, maximum=1),
           Param("min_urls", "integer", "minimum URLs in a group for that alert", 5, minimum=1, maximum=100000),
           Param("max_urls", "integer", "maximum URLs read", 50000, minimum=1, maximum=500000), DELAY), "source"),
    Check("duplicates", "Similar pages of a site",
          "Finds pages, sections and titles of a site that are too much alike (TF-IDF and cosine). Needs the optional "
          "packages.",
          (Param("source", "string", "sitemap URL, folder with .html files or .txt file with one URL per line",
                 required=True),
           Param("max_urls", "integer", "maximum pages read", 200, minimum=2, maximum=2000),
           Param("include", "string", "regular expression: only URLs that match"),
           Param("exclude", "string", "regular expression: leaves out URLs that match"),
           Param("lang", "string", "language of the pages", "pt", choices=("pt", "en")),
           Param("threshold", "number", "page similarity from which a pair is listed", 0.80, minimum=0, maximum=1),
           Param("section_threshold", "number", "the same, for sections", 0.85, minimum=0, maximum=1),
           Param("title_threshold", "number", "the same, for titles and H1", 0.60, minimum=0, maximum=1),
           Param("boilerplate_ratio", "number", "share of pages that makes a block boilerplate", 0.50,
                 minimum=0, maximum=1),
           Param("boilerplate_min_pages", "integer", "minimum pages for the boilerplate rule", 5,
                 minimum=1, maximum=2000),
           Param("by_h3", "boolean", "also split sections by H3", False),
           Param("min_words", "integer", "leave out pages with fewer words", 50, minimum=0, maximum=100000),
           Param("min_section_words", "integer", "leave out sections with fewer words", 30, minimum=0, maximum=100000),
           Param("sitewide_ratio", "number", "share of pages that makes a section sitewide", 0.90,
                 minimum=0, maximum=1), DELAY), "source"),
    Check("ai-log", "AI bots in a server log",
          "Counts the hits of known AI bots in an Apache or Nginx log (combined format), with first and last access. "
          "Proof of reading, not of citation.",
          (Param("source", "string", "log file", required=True), CATEGORY,
           Param("path_contains", "string", "only hits whose path contains this text"),
           Param("samples", "integer", "sample paths per bot", 3, minimum=0, maximum=100)), "file"),
    Check("ai-referrers", "AI referrals in GA4",
          "Sums sessions and conversions from AI assistants in a GA4 export (CSV), or returns the regular expression "
          "for a GA4 channel group.",
          (Param("source", "string", "CSV file exported from GA4"),
           Param("decimal", "string", "decimal separator of the numbers", "auto", choices=DECIMALS),
           Param("regex", "boolean", "return the regular expression instead of a report", False)), "file"),
    Check("snippet", "Title and meta width",
          "Estimates the width in pixels of a title and a meta description against reference limits. The limits are "
          "approximations, not values documented by Google.",
          (Param("title", "string", "text of the title"), Param("meta", "string", "text of the meta description"),
           Param("mobile", "boolean", "use the mobile reference limits", False)), "none"),
    Check("og-image", "og:image size",
          "Checks if a page has og:image (or twitter:image) and reads the real width and height of the file.",
          (Param("url", "string", "page URL", required=True),
           Param("min_width", "integer", "recommended minimum width, in pixels", 1200, minimum=1, maximum=20000)),
          "url"),
)
BY_NAME = {c.name: c for c in CHECKS}
BY_TOOL = {c.tool: c for c in CHECKS}


def available(files: bool, network: bool) -> list[Check]:
    """Checks that can work under the given permissions."""
    return [c for c in CHECKS if c.reads == "none" or c.reads == "file" and files
            or c.reads == "url" and network or c.reads == "source" and (files or network)]


def data_path(name: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", name)
