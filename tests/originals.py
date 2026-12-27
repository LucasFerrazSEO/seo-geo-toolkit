"""Cases that compare the toolkit with the scripts of the seo-geo-skills plugin.

The output of each script is stored in tests/golden/. This prints it again, with
seo-geo-skills in the folder next to this one: python tests/originals.py CASE
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES, GOLDEN = HERE / "fixtures", HERE / "golden"
SKILLS = HERE.parent.parent / "seo-geo-skills" / "skills"

# name: (script, its arguments, arguments of the toolkit). SITE is the local site.
CASES = {
    "headings": ("geo-lint/heading_structure_lint", "page.html", "headings page.html"),
    "headings-bad": ("geo-lint/heading_structure_lint", "bad-page.html", "headings bad-page.html"),
    "faq": ("geo-lint/faq_schema_parity_check", "page.html", "faq-parity page.html"),
    "faq-bad": ("geo-lint/faq_schema_parity_check", "bad-page.html", "faq-parity bad-page.html"),
    "directives": ("geo-lint/anti_citation_directives_check", "page.html", "directives page.html"),
    "directives-bad": ("geo-lint/anti_citation_directives_check", "bad-page.html", "directives bad-page.html"),
    "citability": ("geo-lint/citability_lint", "page.html", "lint page.html"),
    "citability-bad": ("geo-lint/citability_lint", "bad-page.html", "lint bad-page.html"),
    "citability-text": ("geo-lint/citability_lint", "text-pt.md", "lint text-pt.md"),
    "chunks": ("geo-lint/chunk_boundary_lint", "page.html", "lint page.html"),
    "chunks-bad": ("geo-lint/chunk_boundary_lint", "bad-page.html", "lint bad-page.html"),
    "jsonld": ("schema-graph/jsonld_graph_check", "page.html", "jsonld page.html"),
    "jsonld-bad": ("schema-graph/jsonld_graph_check", "bad-page.html", "jsonld bad-page.html"),
    "llms-txt": ("ai-readiness/llms_txt_lint", "llms.txt", "llms-txt llms.txt"),
    "llms-txt-bad": ("ai-readiness/llms_txt_lint", "text-pt.md", "llms-txt text-pt.md"),
    "bots": ("ai-readiness/ai_bots_check", "robots.txt", "bots robots.txt"),
    "markdown": ("ai-readiness/page_to_ai_markdown", "SITE/ --stdout", "markdown SITE/"),
    "readiness": ("ai-readiness/ai_readiness_check", "SITE/ --delay 0", "readiness SITE/ --delay 0"),
    "ai-log": ("ai-traffic/ai_crawler_log_parser", "access.log", "ai-log access.log"),
    "ai-referrers": ("ai-traffic/ai_referrer_report", "ga4.csv", "ai-referrers ga4.csv"),
    "ai-referrers-regex": ("ai-traffic/ai_referrer_report", "--print-regex", "ai-referrers --regex"),
    "cannibalization": ("cannibalization/gsc_cannibalization_finder", "gsc.csv", "cannibalization gsc.csv"),
    "serp-overlap": ("cannibalization/serp_overlap", "search-a.json search-b.json search-c.json",
                     "serp-overlap search-a.json search-b.json search-c.json"),
    "serp-type": ("cannibalization/serp_dominant_type", "search-mixed.json",
                  "serp-overlap search-mixed.json search-a.json"),
    "snippet": ("snippet-check/snippet_pixel_measure", "--title Example --meta Description",
                "snippet --title Example --meta Description"),
    "og-image": ("snippet-check/og_image_check", "SITE/", "og-image SITE/"),
}
NEEDS_PACKAGES = {"markdown"}
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (1200).to_bytes(4, "big") + (630).to_bytes(4, "big") + b"\x08\x02\0\0\0"


class Site(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        page = (FIXTURES / "page.html").read_bytes()
        kind, body = {
            "/": ("text/html; charset=utf-8",
                  page.replace(b"</head>", b'<meta property="og:image" content="http://' + self.headers["Host"].encode()
                               + b'/cover.png"></head>')),
            "/robots.txt": ("text/plain", (FIXTURES / "robots.txt").read_bytes()),
            "/llms.txt": ("text/plain; charset=utf-8", (FIXTURES / "llms.txt").read_bytes()),
            "/cover.png": ("image/png", PNG),
        }.get(self.path.split("?")[0], ("text/html", b"not found"))
        self.send_response(404 if body == b"not found" else 200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def start_site() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def run(command: list[str], args: str, site: str) -> str:
    """Output of a command on the fixtures, with the address of the local site as SITE."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=str(HERE.parent))
    done = subprocess.run([sys.executable, *command, *args.replace("SITE", site).split()], cwd=FIXTURES, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120)
    text = done.stdout.decode("utf-8").replace(site, "SITE")
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def original(name: str, site: str) -> str:
    skill, script = CASES[name][0].split("/")
    return run([str(SKILLS / skill / "scripts" / (script + ".py"))], CASES[name][1], site)


def toolkit(name: str, site: str) -> str:
    args = CASES[name][2]
    return run(["-m", "seo_geo_toolkit"], args + (" --allow-private" if "SITE" in args else ""), site)


if __name__ == "__main__":
    local, address = start_site()
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    print(original(sys.argv[1], address))
    local.shutdown()
