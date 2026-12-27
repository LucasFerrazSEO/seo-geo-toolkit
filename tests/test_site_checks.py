"""Tests of the four checks that crawl a site. A small site is served on the local
machine, so no test uses the internet.

When the seo-geo-skills repository is next to this one, the text of render() is also
compared with the output of the original scripts.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from seo_geo_toolkit import net  # noqa: E402
from seo_geo_toolkit.checks import duplicates, links, sameas, sitemap  # noqa: E402
from seo_geo_toolkit.context import Context  # noqa: E402
from seo_geo_toolkit.errors import ToolkitError  # noqa: E402

SKILLS = REPO.parent / "seo-geo-skills" / "skills"
SCRIPTS = {
    "sameas": SKILLS / "schema-graph" / "scripts" / "entity_sameas_check.py",
    "links": SKILLS / "site-structure" / "scripts" / "internal_link_audit.py",
    "sitemap": SKILLS / "site-structure" / "scripts" / "sitemap_lastmod_audit.py",
    "duplicates": SKILLS / "site-structure" / "scripts" / "sitemap_similarity_check.py",
}
HAS_BS4 = find_spec("bs4") is not None
HAS_ORIGINALS = find_spec("requests") is not None and all(p.is_file() for p in SCRIPTS.values())
needs_bs4 = unittest.skipUnless(HAS_BS4, "beautifulsoup4 is not installed")
needs_originals = unittest.skipUnless(HAS_ORIGINALS, "seo-geo-skills is not next to this repository")

SERVICE = """<h2>How the service works</h2><p>The team reads the server logs, lists the pages with errors and
writes a plan with dates, owners and the expected effect of each change on the crawl of the site.</p>
<h2>What is delivered</h2><p>A report in plain language, a spreadsheet with every address checked and a meeting to
explain the findings, answer questions and choose what to repair in the first month of the project in {city}.</p>
<p>Clients in {city} also receive a short monthly summary by e-mail.</p>"""
TOPICS = {
    "/about/": ("About the company", "The company was founded by two engineers who repaired old radios and later moved to "
                "software. Today eleven people work in a renovated warehouse near the river, with a library, a small "
                "kitchen and a workshop where interns learn to solder, measure voltage and document experiments for others."),
    "/deep/": ("Archive of field notes", "Rainfall in the valley changes the colour of the clay, and farmers use that "
               "signal to decide when seeds go into the ground. Our notebooks from three seasons describe temperature, "
               "wind, insects, birds and the price of tomatoes at the market every Saturday morning before sunrise."),
    "/orphan/": ("Recipe for sourdough bread", "Mix flour, water and salt, wait forty minutes and fold the dough four "
                 "times. A cold night in the refrigerator develops flavour, while a hot iron pan gives the crust its "
                 "crackle. Slice only after cooling, otherwise the crumb becomes gummy and the steam escapes too quickly."),
}
FOOTER_TEXT = ("<p>Office hours are from nine to five on weekdays, except on national holidays and on the last Friday "
               "of December.</p>")
NAV = '<nav><a href="/">Home</a> <a href="/about/">About</a></nav>'


def page(title: str, h1: str, body: str, head: str = "") -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title} | Example Co</title>{head}</head>'
            f"<body>{NAV}<main><h1>{h1}</h1>{body}{FOOTER_TEXT}</main></body></html>")


def build_site(base: str) -> dict:
    """path -> (status, headers, body)"""
    html = {"Content-Type": "text/html; charset=utf-8"}
    org = {"@context": "https://schema.org", "@graph": [
        {"@type": "Organization", "@id": base + "/#org", "name": "Example Co", "url": base + "/",
         "sameAs": [base + "/profile", base + "/profile/", base + "/gone", base + "/old-profile",
                    base + "/profile?utm_source=x", "not a url", base + "/private"]},
        {"@type": ["Person", "Thing"], "name": "Ana Silva", "sameAs": base + "/profile"}]}
    org_2 = {"@type": "Organization", "@id": base + "/#company", "name": "example co"}
    ld = '<script type="application/ld+json">{}</script>'
    intro = ("<p>The company helps small workshops keep their web pages healthy, with measurements that anyone can "
             "repeat and with reports that name each address, the date of the check and the person who will repair it. "
             "Every project starts with a conversation about goals, limits and the time that is available.</p>")
    site = {
        "/robots.txt": (200, {"Content-Type": "text/plain"},
                        f"User-agent: *\nDisallow: /secret/\nSitemap: {base}/sitemap_index.xml\n"),
        "/": (200, html, page("Home", "Example Co", intro +
              '<p><a href="/service-a/">Service in Lisbon</a> <a href="/service-b/">Service in Porto</a> '
              '<a href="/service-b/">click here</a> <a href="/missing/">Our price list</a> <a href="/moved/">Company</a> '
              '<a href="/about/?utm_source=home" rel="nofollow">Our team</a> <a href="/secret/">Hidden page</a> '
              '<a href="/file.pdf">Company</a></p>', ld.format(json.dumps(org)))),
        "/moved/": (301, {"Location": "/about/"}, ""),
        "/profile": (200, html, "ok"), "/profile/": (200, html, "ok"), "/profile?utm_source=x": (200, html, "ok"),
        "/old-profile": (301, {"Location": "/profile"}, ""), "/private": (403, html, "no"),
        "/file.pdf": (200, {"Content-Type": "application/pdf"}, "%PDF"),
        "/about/?utm_source=home": (200, html, page("About", "About", "<p>About.</p>")),
    }
    for city, path in (("Lisbon", "/service-a/"), ("Porto", "/service-b/")):
        site[path] = (200, html, page(f"Technical audit of web pages in {city}", f"Technical audit in {city}",
                                      SERVICE.format(city=city) + '<p><a href="/deep/">Field notes</a></p>'))
    dates = {"/about/": '<meta property="article:modified_time" content="2024-01-10T08:00:00+00:00">',
             "/deep/": ld.format(json.dumps({"@type": "WebPage", "dateModified": "2024-03-01"})),
             "/orphan/": '<meta name="robots" content="noindex"><link rel="canonical" href="/about/">'}
    for path, (title, text) in TOPICS.items():
        head = dates[path] + (ld.format(json.dumps(org_2)) if path == "/about/" else "")
        site[path] = (200, html, page(title, title, f"<h2>{title} in detail</h2><p>{text}</p>", head))
    future = f"{datetime.now(timezone.utc) + timedelta(days=30):%Y-%m-%d}"
    lastmods = {"/": "2024-05-01", "/service-a/": "2024-05-01", "/service-b/": "2024-05-01", "/about/": "2024-05-01",
                "/deep/": "2024-03-01", "/orphan/": future, "/missing/": "01/02/2024", "/moved/": ""}
    urls = "".join(f"<url><loc>{base}{p}</loc>{f'<lastmod>{d}</lastmod>' if d else ''}</url>" for p, d in lastmods.items())
    ns = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
    xml = {"Content-Type": "application/xml"}
    site["/sitemap.xml"] = (200, xml, f"<urlset {ns}>{urls}<url><loc>{base}/</loc><lastmod>2024-05-01</lastmod></url></urlset>")
    site["/second.xml.gz"] = (200, {"Content-Type": "application/gzip"}, gzip.compress(
        f"<urlset {ns}><url><loc>{base}/profile</loc><lastmod>2024-02-02</lastmod></url>"
        f"<url><loc>{base}/private</loc><lastmod>2024-02-02</lastmod></url></urlset>".encode()))
    site["/sitemap_index.xml"] = (200, xml, f"<sitemapindex {ns}><sitemap><loc>{base}/sitemap.xml</loc></sitemap><sitemap>"
                                  f"<loc>{base}/second.xml.gz</loc><lastmod>2024-02-02</lastmod></sitemap>"
                                  f"<sitemap><loc>{base}/no-sitemap.xml</loc></sitemap></sitemapindex>")
    return site


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, headers, body = self.server.site.get(self.path, (404, {"Content-Type": "text/html"}, "not found"))
        body = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        for name, value in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


class SiteTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.server.site = build_site(self.base)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.ctx = Context(allow_private=True)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def same_text(self, name: str, module, args: list, *values, **options) -> dict:
        """Runs the check and the original script and compares the two texts."""
        result = module.check(self.ctx, *values, **options)
        json.dumps(result)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "NO_PROXY": "*"}
        run = subprocess.run([sys.executable, str(SCRIPTS[name]), *args, "--strict"], capture_output=True, env=env,
                             timeout=120)
        expected = run.stdout.decode("utf-8").replace("\r\n", "\n")
        self.assertIn(run.returncode, (0, 1), run.stderr.decode("utf-8", "replace"))
        # option names of this command line
        expected = expected.replace("(see --json/--csv)", "(use --limit or --json)").replace("use --all to", "use --all-nodes to")
        text = module.render(result) + "\n"
        if name == "links":  # targets blocked by robots.txt left this count, see CHANGELOG.md
            text, expected = (re.sub(r"  warning: \d+ target\(s\) without a checked status.*\n", "", t) for t in (text, expected))
        self.assertEqual(text, expected)
        self.assertEqual(result["ok"], run.returncode == 0)
        self.assertTrue(result["complete"])
        return result


@needs_originals
class SameAsOriginal(SiteTest):
    """Same text and same --strict result as the original scripts."""

    def test_sameas(self):
        pages = [self.base + "/", self.base + "/about/", self.base + "/missing/", "no-such-file.html"]
        self.same_text("sameas", sameas, [*pages, "--delay", "0"], pages, delay=0)
        self.same_text("sameas", sameas, [*pages, "--delay", "0", "--all", "--max-urls", "2"], pages, delay=0,
                       all_nodes=True, max_urls=2)
        self.same_text("sameas", sameas, [pages[1], "--delay", "0"], [pages[1]], delay=0)

    def test_sameas_offline_file(self):
        path = self.temp / "page.html"
        path.write_text(self.server.site["/"][2] + '<script type="application/ld+json">{"a": </script>', encoding="utf-8")
        self.same_text("sameas", sameas, [str(path), self.base, "--offline"], [str(path), self.base], offline=True)

    @needs_bs4
    def test_links(self):
        index = self.base + "/sitemap.xml"  # the script does not read the .xml.gz of the sitemap index
        self.same_text("links", links, [self.base + "/", "--delay", "0"], self.base + "/", delay=0)
        self.same_text("links", links, ["--sitemap", index, "--delay", "0"], sitemap=index, delay=0)
        self.same_text("links", links, [self.base + "/", "--sitemap", self.base + "/sitemap.xml", "--delay", "0",
                                        "--body-only", "--max-depth", "0", "--min-inlinks", "3", "--max-anchors", "2",
                                        "--trailing-slash", "remove", "--no-status", "--max-urls", "4"],
                       self.base + "/", self.base + "/sitemap.xml", delay=0, body_only=True, max_depth=0, min_inlinks=3,
                       max_anchors=2, trailing_slash="remove", status=False, max_urls=4)

    def test_sitemap(self):
        for name in ("sitemap.xml", "robots.txt"):
            url = f"{self.base}/{name}"
            self.same_text("sitemap", sitemap, [url, "--delay", "0"], url, delay=0)
            self.same_text("sitemap", sitemap, [url, "--delay", "0", "--verify"], url, delay=0, verify=True)
        self.same_text("sitemap", sitemap, [url, "--delay", "0", "--verify", "--sample", "3", "--seed", "7",
                                            "--tolerance-days", "400", "--same-ratio", "0.9", "--max-urls", "5"],
                       url, delay=0, verify=True, sample=3, seed=7, tolerance_days=400, same_ratio=0.9, max_urls=5)

    def test_sitemap_file(self):
        path = self.temp / "local.xml.gz"
        path.write_bytes(self.server.site["/second.xml.gz"][2])
        self.same_text("sitemap", sitemap, ["--file", str(path)], str(path))

    @needs_bs4
    def test_duplicates(self):
        url = self.base + "/sitemap.xml"
        found = self.same_text("duplicates", duplicates, [url, "--delay", "0", "--min-words", "30"], url, delay=0,
                               min_words=30)
        self.assertTrue(found["page_pairs"] and found["section_pairs"] and found["title_pairs"])
        self.same_text("duplicates", duplicates, [url, "--delay", "0", "--min-words", "30", "--lang", "en", "--lsh-min",
                                                  "2", "--by-h3", "--boilerplate-ratio", "1", "--exclude", "deep",
                                                  "--threshold", "0.1", "--section-threshold", "0.1",
                                                  "--title-threshold", "0.1", "--min-section-words", "10", "--top", "2"],
                       url, delay=0, min_words=30, lang="en", lsh_min=2, by_h3=True, boilerplate_ratio=1, exclude="deep",
                       threshold=0.1, section_threshold=0.1, title_threshold=0.1, min_section_words=10, top=2)

    @needs_bs4
    def test_duplicates_from_files(self):
        folder = self.temp / "pages"
        folder.mkdir()
        for i, path in enumerate(("/", "/service-a/", "/service-b/", *TOPICS)):
            (folder / f"p{i}.html").write_text(self.server.site[path][2], encoding="utf-8")
        self.same_text("duplicates", duplicates, ["--html-dir", str(folder), "--min-words", "30"], str(folder), min_words=30)
        listing = self.temp / "urls.txt"
        listing.write_text(f"# pages\n{self.base}/service-a/\n{self.base}/service-b/\n{self.base}/none/\n", encoding="utf-8")
        self.same_text("duplicates", duplicates, ["--urls", str(listing), "--delay", "0"], str(listing), delay=0)


class SameAsTest(SiteTest):
    def test_content(self):
        result = sameas.check(self.ctx, [self.base + "/", self.base + "/about/"], delay=0)
        json.dumps(result)
        self.assertEqual((result["check"], result["ok"], result["complete"]), ("sameas", False, True))
        org = result["entities"][0]
        by_url = {i["url"].replace(self.base, ""): i for i in org["same_as"]}
        self.assertEqual(by_url["/gone"]["severity"], "FAIL")
        self.assertEqual(by_url["not a url"]["severity"], "FAIL")
        self.assertEqual(by_url["/private"]["http"]["severity"], "INFO")
        self.assertEqual(by_url["/old-profile"]["http"]["class"], "redirects")
        self.assertIn("tracking parameter: utm_source", by_url["/profile?utm_source=x"]["details"])
        self.assertTrue(any("duplicated sameAs" in f["message"] for f in org["findings"]))
        self.assertEqual(len(result["consistency"]), 1)
        self.assertEqual(result["omitted_nodes"], 1)

    def test_malformed_and_deep_json(self):
        path = self.temp / "p.html"
        node = {"@type": "Person", "@id": "#a", "name": "A", "sameAs": ["http://[x", "http://[y"]}
        deep = "[" * 100_000 + "]" * 100_000
        path.write_text(f'<script type="application/ld+json">{json.dumps(node)}</script>'
                        f'<script type="application/ld+json">{deep}</script>', encoding="utf-8")
        result = sameas.check(self.ctx, [str(path)], offline=True)
        self.assertEqual([i["severity"] for i in result["entities"][0]["same_as"]], ["FAIL", "FAIL"])
        self.assertFalse(any("duplicated" in f["message"] for f in result["entities"][0]["findings"]))

    def test_wikidata(self):
        entity = {"id": "Q2", "labels": {"en": {"value": "Other Name"}}, "aliases": {"en": [{"value": "Acme"}]}, "claims": {
            "P856": [{"mainsnak": {"datavalue": {"value": "https://www.acme.example/"}}}],
            "P2037": [{"mainsnak": {"datavalue": {"value": "acme"}}}]}}
        found = sameas._evaluate_wikidata("Q1", entity, {"ACME"}, "acme.example",
                                          ["https://github.com/Acme", "https://x.com/acme"])
        self.assertEqual([level for level, _ in found], ["WARNING", "INFO", "OK", "INFO"])
        self.assertIn("lists 1 of 2", found[-1][1])
        self.assertEqual(sameas._evaluate_wikidata("Q1", {"missing": True}, set(), "", [])[0][0], "FAIL")

    def test_limit(self):
        ctx = Context(allow_private=True, max_requests=3)
        result = sameas.check(ctx, [self.base + "/"], delay=0)
        json.dumps(result)
        self.assertFalse(result["complete"])
        self.assertTrue(result["notes"])
        self.assertIn("not checked (request or time limit reached)", result["entities"][0]["same_as"][-1]["details"])
        self.assertIn("Incomplete run", sameas.render(result))

    def test_no_network(self):
        path = self.temp / "p.html"
        path.write_text(self.server.site["/"][2], encoding="utf-8")
        result = sameas.check(Context(network=False), [str(path)])
        self.assertEqual(result["requests"], 0)
        self.assertTrue(result["notes"])
        with self.assertRaises(ToolkitError):
            sameas.check(self.ctx, [])


class SitemapTest(SiteTest):
    def test_content(self):
        result = sitemap.check(self.ctx, self.base + "/robots.txt", verify=True, delay=0)
        json.dumps(result)
        self.assertEqual((result["check"], result["ok"], result["complete"]), ("sitemap", False, True))
        rules = {u["url"].replace(self.base, ""): {i["rule"] for i in u["issues"]} for u in result["urls"]}
        self.assertLessEqual({"noindex", "canonical", "future"}, rules["/orphan/"])
        self.assertLessEqual({"missing", "redirect"}, rules["/moved/"])
        self.assertLessEqual({"format", "status"}, rules["/missing/"])
        self.assertIn("page_date", rules["/about/"])
        self.assertEqual(rules["/deep/"], set())
        self.assertIn("same_as_index", rules["/profile"])
        self.assertEqual(result["repeated_urls"], [self.base + "/"])
        self.assertEqual(result["read_failures"], [{"url": self.base + "/no-sitemap.xml", "error": "sitemap returned 404"}])

    def test_limit(self):
        result = sitemap.check(Context(allow_private=True, max_requests=4), self.base + "/sitemap.xml", verify=True, delay=0)
        json.dumps(result)
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["live"]["sample"]), 3)
        self.assertTrue(result["notes"])
        with self.assertRaisesRegex(ToolkitError, "limit of 1 requests"):
            sitemap.check(Context(allow_private=True, max_requests=1), self.base + "/sitemap_index.xml", delay=0)

    def test_retry_after(self):
        answers = [(429, {"Retry-After": "1"}, ""), self.server.site["/sitemap.xml"]]
        site = self.server.site

        class Once(dict):
            def get(self, key, default=None):
                return answers.pop(0) if key == "/sitemap.xml" and answers else site.get(key, default)

        self.server.site = Once()
        slept = []
        original, time.sleep = time.sleep, slept.append
        try:
            result = sitemap.check(self.ctx, self.base + "/sitemap.xml", delay=0)
        finally:
            time.sleep = original
        self.assertEqual([s for s in slept if s >= 1], [5])
        self.assertTrue(result["complete"] and "429 at" in result["notes"][0])


@needs_bs4
class LinksTest(SiteTest):
    def test_content(self):
        self.server.site["/deep/"] = (200, {"Content-Type": "text/html"}, '<a href="http://[broken/">x</a><a href="/">y</a>')
        result = links.check(self.ctx, self.base + "/", self.base + "/sitemap.xml", delay=0)
        json.dumps(result)
        self.assertEqual((result["check"], result["ok"], result["complete"]), ("links", False, True))
        found = {(f["rule"], (f.get("url") or f.get("target") or "").replace(self.base, "")) for f in result["findings"]}
        for item in (("orphan", "/orphan/"), ("broken", "/missing/"), ("redirect", "/moved/"), ("repeated_link", "/"),
                     ("nofollow", "/about/?utm_source=home"), ("tracking_parameter", "/about/?utm_source=home"),
                     ("generic_anchor", "/service-b/")):
            self.assertIn(item, found)
        self.assertIn("anchor_conflict", {f["rule"] for f in result["findings"]})
        self.assertEqual(result["robots_blocked"], [self.base + "/secret/"])
        self.assertLessEqual({"source", "target", "anchor", "nofollow", "in_body", "href", "status"}, set(result["edges"][0]))

    def test_start_page_that_fails(self):
        self.server.site["/away/"] = (302, {"Location": self.base.replace("127.0.0.1", "localhost") + "/"}, "")
        for path, words in (("/missing/", "HTTP 404"), ("/file.pdf", "not an HTML page"), ("/secret/", "robots.txt"),
                            ("/away/", "another site")):
            with self.subTest(path), self.assertRaisesRegex(ToolkitError, "start page.*" + words):
                links.check(self.ctx, self.base + path, delay=0)
        with self.assertRaisesRegex(ToolkitError, "private address"):
            links.check(Context(), "http://127.0.0.1/", delay=0)

    def test_sitemap_entries(self):
        """An image is not a page, and a compressed sitemap is read."""
        body = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"><url><loc>%s/orphan/</loc><image:image>'
                "<image:loc>%s/photo.jpg</image:loc></image:image></url></urlset>" % (self.base, self.base)).encode()
        self.server.site["/images.xml.gz"] = (200, {}, gzip.compress(body[:50]) + gzip.compress(body[50:]))
        result = links.check(self.ctx, self.base + "/", self.base + "/images.xml.gz", delay=0)
        self.assertEqual((result["sitemap_urls"], result["errors"]), ([self.base + "/orphan/"], []))

    def test_target_that_is_not_checked(self):
        self.server.site["/"] = (200, {"Content-Type": "text/html"}, '<a href="http://127.0.0.1:22/">a</a>'
                                 '<a href="/secret/">b</a>')
        real = net.split_url

        def split(url):
            if url.startswith("http://127.0.0.1:22/"):
                raise net.BlockedURL("port 22 is not accepted")
            return real(url)

        with mock.patch.object(net, "split_url", split):
            result = links.check(self.ctx, self.base + "/", delay=0)
        rules = {f["rule"]: f["severity"] for f in result["findings"]}
        self.assertEqual(rules.get("not_checked"), "INFO")
        self.assertNotIn("broken", rules)
        self.assertEqual((result["robots_blocked"], result["unchecked_targets"]), ([self.base + "/secret/"], 0))

    def test_wait_respects_the_time_limit(self):
        start = time.monotonic()
        result = links.check(Context(allow_private=True, max_seconds=1), self.base + "/", delay=30)
        self.assertLess(time.monotonic() - start, 5)
        self.assertFalse(result["complete"])

    def test_limit(self):
        result = links.check(Context(allow_private=True, max_requests=3), self.base + "/", delay=0)
        json.dumps(result)
        self.assertFalse(result["complete"])
        self.assertEqual(result["html_pages"], 2)
        self.assertTrue(any("crawl stopped" in n for n in result["notes"]))
        self.assertIn("Incomplete run", links.render(result))

    def test_bad_input(self):
        for values in ({}, {"url": "ftp://x"}, {"url": self.base, "trailing_slash": "x"}):
            with self.assertRaises(ToolkitError):
                links.check(self.ctx, **values)


@needs_bs4
class DuplicatesTest(SiteTest):
    def test_content(self):
        result = duplicates.check(self.ctx, self.base + "/sitemap.xml", delay=0, min_words=30)
        json.dumps(result)
        self.assertEqual((result["check"], result["ok"], result["complete"]), ("duplicates", False, True))
        pair = result["page_pairs"][0]
        self.assertEqual({pair["url_a"], pair["url_b"]}, {self.base + "/service-a/", self.base + "/service-b/"})
        self.assertGreater(result["boilerplate"]["blocks"], 0)
        self.assertEqual(len(result["failures"]), 2)

    def test_limit(self):
        result = duplicates.check(Context(allow_private=True, max_requests=4), self.base + "/sitemap.xml", delay=0,
                                  min_words=30)
        json.dumps(result)
        self.assertFalse(result["complete"])
        self.assertEqual(result["pages_compared"], 3)
        self.assertTrue(any("crawl stopped" in n for n in result["notes"]))

    def test_folder_stays_inside_root(self):
        (self.temp / "in").mkdir()
        for name in ("a", "b"):
            (self.temp / "in" / f"{name}.html").write_text(self.server.site["/service-a/"][2], encoding="utf-8")
        ctx = Context(root=str(self.temp / "in"), network=False)
        self.assertEqual(duplicates.check(ctx, ".")["pages_compared"], 2)
        with self.assertRaises(ToolkitError):
            duplicates.check(ctx, "..")

    def test_bad_input(self):
        for values in ({"include": "("}, {"lang": "fr"}):
            with self.assertRaises(ToolkitError):
                duplicates.check(self.ctx, self.base + "/sitemap.xml", **values)
        with self.assertRaises(ToolkitError):
            duplicates.check(self.ctx, "local.xml")


if __name__ == "__main__":
    unittest.main()
