"""Network policy, limits, file access, options and command line. No internet."""
from __future__ import annotations

import contextlib
import gzip
import io
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from seo_geo_toolkit import net  # noqa: E402
from seo_geo_toolkit.checks import directives, jsonld, snippet  # noqa: E402
from seo_geo_toolkit.cli import main  # noqa: E402
from seo_geo_toolkit.context import Context  # noqa: E402
from seo_geo_toolkit.errors import ToolkitError  # noqa: E402
from seo_geo_toolkit.registry import BY_NAME, CHECKS, available  # noqa: E402


class Pages(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        server = self.server
        server.seen.append(self.path)
        if self.path == "/drip-headers":
            with contextlib.suppress(OSError):
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                for _ in range(100):
                    self.wfile.write(b"a")
                    time.sleep(0.1)
            return
        status, headers, body = server.pages.get(self.path, (404, {}, b"not found"))
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        with contextlib.suppress(OSError):
            if self.path == "/drip-body":
                for _ in range(100):
                    self.wfile.write(b"a")
                    time.sleep(0.1)
            else:
                self.wfile.write(body)

    def log_message(self, *_args):
        pass


class NetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        cls.server.daemon_threads = True
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        html = {"Content-Type": "text/html"}
        cls.server.pages = {
            "/": (200, {**html, "X-Robots-Tag": "googlebot: nosnippet"}, "<h1>Olá</h1>".encode()),
            "/big": (200, html, b"x" * 500_000),
            "/bomb": (200, {**html, "Content-Encoding": "gzip"}, gzip.compress(b"\0" * 20_000_000)),
            "/badgzip": (200, {**html, "Content-Encoding": "gzip"}, b"not gzip"),
            "/drip-body": (200, html, b""),
            "/to-private": (302, {"Location": "http://10.0.0.1/secret"}, b""),
            "/to-metadata": (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b""),
            "/to-file": (302, {"Location": "file:///etc/passwd"}, b""),
            "/to-broken": (302, {"Location": "http://[broken"}, b""),
            "/loop": (302, {"Location": "/loop"}, b""),
            "/ok": (301, {"Location": "/"}, b""),
        }
        cls.server.seen = []
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def local(self, **kw):
        return net.Session(allow_private=True, **kw)

    def test_public_addresses(self):
        for address in ("8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"):
            self.assertTrue(net.is_public(address), address)
        for address in ("127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                        "224.0.0.1", "255.255.255.255", "198.18.0.1", "::", "::1", "::ffff:127.0.0.1", "::7f00:1",
                        "fe80::1", "fe80::1%eth0", "fc00::1", "fec0::1", "ff02::1", "2001:db8::1", "2002:7f00:1::",
                        "2002:a00:1::", "64:ff9b::a00:1", "64:ff9b:1::1", "2001:0:7f00:1::"):
            self.assertFalse(net.is_public(address), address)

    def test_private_url_sends_nothing(self):
        self.server.seen.clear()
        session = net.Session()
        for url in (self.base + "/", "http://localhost/", "http://2130706433/", "http://[::1]/", "http://10.0.0.1/"):
            with self.subTest(url), self.assertRaises(net.RequestException):  # not every system resolves the number
                session.get(url)
        self.assertEqual(self.server.seen, [])

    def test_one_private_answer_is_enough_to_refuse(self):
        answers = [(socket.AF_INET, 1, 6, "", ("8.8.8.8", 80)), (socket.AF_INET, 1, 6, "", ("127.0.0.1", 80))]
        with mock.patch("socket.getaddrinfo", return_value=answers), mock.patch.object(net, "_connect") as connect:
            with self.assertRaises(net.BlockedURL):
                net.Session().get("http://example.com/")
            connect.assert_not_called()

    def test_connects_to_the_checked_address(self):
        """The name is resolved once: a second DNS answer has no effect."""
        answers = [[(socket.AF_INET, 1, 6, "", ("8.8.8.8", 80))], [(socket.AF_INET, 1, 6, "", ("127.0.0.1", 80))]]
        with mock.patch("socket.getaddrinfo", side_effect=answers) as resolve, \
                mock.patch.object(net, "_connect", side_effect=OSError) as connect:
            with self.assertRaises(net.ConnectionError):
                net.Session().get("http://example.com/")
        self.assertEqual(resolve.call_count, 1)
        self.assertEqual([c.args[0][4] for c in connect.call_args_list], [("8.8.8.8", 80)])

    def _as_public(self):
        """The local site under a public address, to test what comes after the first hop."""
        real, port = socket.getaddrinfo, self.server.server_port

        def resolve(host, *args, **kw):
            if host == "site.example":
                return [(socket.AF_INET, 1, 6, "", ("8.8.8.8", port))]
            return real(host, *args, **kw)

        def connect(address, timeout):
            self.assertEqual(address[4][0], "8.8.8.8", "a private address was contacted")
            return socket.create_connection(("127.0.0.1", port), timeout)

        return mock.patch("socket.getaddrinfo", resolve), mock.patch.object(net, "_connect", connect)

    def test_redirect_is_checked_again(self):
        resolve, connect = self._as_public()
        with resolve, connect:
            self.assertEqual(net.Session().get("http://site.example/ok").status_code, 200)
            for path in ("/to-private", "/to-metadata", "/to-file", "/to-broken"):
                with self.subTest(path), self.assertRaises(net.BlockedURL):
                    net.Session().get("http://site.example" + path)

    def test_refused_urls(self):
        for url in ("ftp://example.com/", "file:///etc/passwd", "http://user:pw@example.com/", "http://user@example.com/",
                    "http://exa mple.com/", "http://example.com\\@10.0.0.1/", "http://example.com/\r\nX: y", "http:///x",
                    "http://example.com:99999/", "http://[::1", "http://example.com:22/"):
            with self.subTest(url), mock.patch.object(net, "_connect") as connect:
                with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("8.8.8.8", 80))]):
                    self.assertRaises(net.BlockedURL, net.Session().get, url)
                connect.assert_not_called()
        self.assertRaises(net.BlockedURL, self.local().request, "POST", self.base)

    def test_proxy_variables_are_ignored(self):
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1"}):
            self.assertEqual(self.local().get(self.base + "/").status_code, 200)

    def test_byte_limit(self):
        for path in ("/big", "/bomb"):
            r = self.local(max_bytes=1000).get(self.base + path)
            self.assertEqual((len(r.content), r.truncated), (1000, True), path)
        self.assertRaises(net.ConnectionError, self.local().get, self.base + "/badgzip")
        self.assertRaises(ToolkitError, net.gunzip, gzip.compress(b"\0" * 5000), 1000)

    def test_page_over_the_limit_is_an_error(self):
        ctx = Context(allow_private=True)
        ctx.session().max_bytes = 1000
        self.assertRaisesRegex(ToolkitError, "larger than", ctx.source, self.base + "/big")

    def test_gzip_streams(self):
        self.assertEqual(net.gunzip(gzip.compress(b"a") + gzip.compress(b"b")), b"ab")
        self.assertRaisesRegex(ToolkitError, "incomplete", net.gunzip, gzip.compress(b"a" * 5000)[:-12])

    def test_cut_page_is_declared(self):
        ctx = Context(allow_private=True)
        ctx.session().max_bytes = 100
        self.server.pages["/robots.txt"] = (404, {}, b"")
        result = BY_NAME["og-image"].run(ctx, url=self.base + "/big")
        self.assertFalse(result["complete"])
        self.assertIn("too large", result["notes"][-1])

    def test_time_limit(self):
        for path in ("/drip-headers", "/drip-body"):
            start = time.monotonic()
            self.assertRaises(net.Timeout, self.local().get, self.base + path, timeout=0.6)
            self.assertLess(time.monotonic() - start, 3, path)

    def test_request_limits(self):
        session = self.local(max_requests=2)
        session.get(self.base + "/ok")  # two requests: the redirect counts
        self.assertRaises(net.RequestLimit, session.get, self.base + "/")
        self.assertRaises(net.TooManyRedirects, self.local().get, self.base + "/loop")
        session = self.local(max_seconds=0.01)
        time.sleep(0.05)
        self.assertRaises(net.RequestLimit, session.get, self.base + "/")

    def test_limits_count_for_the_whole_run(self):
        ctx = Context(allow_private=True, max_requests=2)
        ctx.source(self.base + "/")
        ctx.source(self.base + "/")
        self.assertRaises(net.RequestLimit, ctx.source, self.base + "/")

    def test_header_directive_with_bot_name(self):
        r = directives.check(Context(allow_private=True), self.base + "/")
        self.assertFalse(r["ok"])
        self.assertIn("nosnippet", r["warnings"][0])

    def test_xml_entities_are_refused(self):
        bomb = b'<!DOCTYPE a [<!ENTITY b "bbbb">]><a>&b;</a>'
        for data in (bomb, bomb.decode().encode("utf-16")):
            self.assertRaises(net.ET.ParseError, net.parse_xml, data)

    def test_network_off(self):
        self.assertRaises(ToolkitError, Context(network=False).source, self.base + "/")


class FilesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name))
        self.root = self.top / "root"
        (self.root / "sub").mkdir(parents=True)
        (self.top / "root-2").mkdir()
        for path in (self.root / "a.txt", self.root / "sub" / "b.txt", self.top / "secret.txt", self.top / "root-2" / "c.txt"):
            path.write_text("text", encoding="utf-8")
        self.ctx = Context(root=str(self.root))

    def refused(self, value):
        with self.subTest(value), self.assertRaises(ToolkitError) as caught:
            self.ctx.read_text(value)
        return str(caught.exception)

    def test_inside(self):
        for value in ("a.txt", "./a.txt", "sub/b.txt", "sub/../a.txt", str(self.root / "a.txt")):
            self.assertEqual(self.ctx.read_text(value), "text", value)

    def test_outside(self):
        for value in ("../secret.txt", "sub/../../secret.txt", "../root-2/c.txt", str(self.top / "secret.txt"),
                      "//server/share/x", "\\\\server\\share\\x", "../does-not-exist"):
            self.assertIn("outside the root", self.refused(value))
        for value in ("", "a\0.txt", "sub", "-", "none.txt"):
            self.refused(value)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_windows_names(self):
        for value in ("a.txt:stream", "a.txt::$DATA", "NUL", "CON", "\\\\.\\PhysicalDrive0", "\\\\?\\C:\\Windows\\win.ini",
                      "C:\\Windows\\win.ini", "..\\secret.txt"):
            self.refused(value)

    def test_link_that_leaves_the_root(self):
        try:
            os.symlink(self.top / "secret.txt", self.root / "link.txt")
            os.symlink(self.top, self.root / "folder", target_is_directory=True)
        except OSError:
            self.skipTest("this account cannot create symbolic links")
        self.assertIn("outside the root", self.refused("link.txt"))
        self.assertIn("outside the root", self.refused("folder/secret.txt"))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_pipe(self):
        os.mkfifo(self.root / "pipe")
        self.refused("pipe")

    def test_size_limit_and_files_off(self):
        self.assertRaisesRegex(ToolkitError, "larger", Context(text_limit=3).read_text, str(self.root / "a.txt"))
        self.assertRaisesRegex(ToolkitError, "turned off", Context(files=False).read_text, str(self.root / "a.txt"))
        self.assertRaises(ToolkitError, Context, root=str(self.top / "nowhere"))


class ChecksTest(unittest.TestCase):
    def test_directives_attribute_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp, "p.html")
            page.write_text('<meta content="nosnippet, max-snippet:50" name="robots">', encoding="utf-8")
            self.assertEqual(len(directives.check(Context(), str(page))["warnings"]), 2)

    def test_jsonld_reports_broken_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp, "p.html")
            page.write_text('<script type="application/ld+json">{oops</script>', encoding="utf-8")
            self.assertIn("invalid JSON", jsonld.check(Context(), [str(page)])["warnings"][0])

    def test_snippet(self):
        r = snippet.check(Context(), title="W" * 80)
        self.assertFalse(r["ok"])
        self.assertRaises(ToolkitError, snippet.check, Context())


class RegistryTest(unittest.TestCase):
    def test_every_check_accepts_its_options(self):
        for check in CHECKS:
            code = check._module.check.__code__
            names = code.co_varnames[1:code.co_argcount + code.co_kwonlyargcount]
            self.assertLessEqual({p.name for p in check.params}, set(names), check.name)

    def test_defaults_match_the_functions(self):
        import inspect
        for check in CHECKS:
            signature = inspect.signature(check._module.check).parameters
            for p in check.params:
                if p.default is not None:
                    self.assertEqual(signature[p.name].default, p.default, f"{check.name}: {p.name}")

    def test_validate(self):
        lint = BY_NAME["lint"]
        for bad in ({}, {"source": 1}, {"source": "x", "nope": 1}, {"source": "x", "min_words": "4"},
                    {"source": "x", "min_words": True}, {"source": "x", "min_words": 0}, {"source": "x" * 5000}):
            self.assertRaises(ToolkitError, lint.validate, bad)
        self.assertRaises(ToolkitError, BY_NAME["cannibalization"].validate, {"source": "x", "share": float("nan")})
        self.assertRaises(ToolkitError, BY_NAME["jsonld"].validate, {"sources": []})
        self.assertRaises(ToolkitError, BY_NAME["bots"].validate, {"source": "x", "category": "all"})

    def test_available(self):
        offline = {c.name for c in available(files=True, network=False)}
        online = {c.name for c in available(files=False, network=True)}
        self.assertTrue({"readiness", "og-image", "links"}.isdisjoint(offline))
        self.assertTrue({"ai-log", "cannibalization", "ai-referrers", "serp-overlap"}.isdisjoint(online))


class CommandLineTest(unittest.TestCase):
    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes(self):
        good, bad = str(HERE / "fixtures" / "page.html"), str(HERE / "fixtures" / "bad-page.html")
        self.assertEqual(self.run_main("headings", good, "--strict")[0], 0)
        self.assertEqual(self.run_main("headings", bad)[0], 0)
        self.assertEqual(self.run_main("headings", bad, "--strict")[0], 1)
        code, out, err = self.run_main("headings", "no-such-file.html", "--strict")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("could not read", err)

    def test_unexpected_failure_is_not_exit_code_1(self):
        with mock.patch("seo_geo_toolkit.checks.headings.check", side_effect=RuntimeError("x")):
            self.assertEqual(self.run_main("headings", "x")[0], 2)

    def test_private_address_needs_the_flag(self):
        code, _out, err = self.run_main("og-image", "http://127.0.0.1/")
        self.assertEqual(code, 2)
        self.assertIn("private address", err)

    def test_standard_input(self):
        done = subprocess.run([sys.executable, "-m", "seo_geo_toolkit", "llms-txt", "-"], input=b"# Title\n",
                              cwd=HERE.parent, stdout=subprocess.PIPE, timeout=60)
        self.assertIn(b"title H1 present", done.stdout)

    def test_help_of_every_command(self):
        for check in CHECKS:
            with self.assertRaises(SystemExit) as stop:
                self.run_main(check.name, "--help")
            self.assertEqual(stop.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
