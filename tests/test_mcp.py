"""The MCP server as a client sees it: a process, one JSON message per line."""
from __future__ import annotations

import contextlib
import io
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from seo_geo_toolkit import mcp_server  # noqa: E402
from seo_geo_toolkit.cli import main  # noqa: E402
from seo_geo_toolkit.errors import ToolkitError  # noqa: E402

KEY = "io.modelcontextprotocol/"
MODERN = {KEY + "protocolVersion": "2026-07-28", KEY + "clientCapabilities": {}}


class Client:
    def __init__(self, *args):
        env = dict(os.environ, PYTHONPATH=str(HERE.parent))
        self.process = subprocess.Popen([sys.executable, "-m", "seo_geo_toolkit", "mcp", *args], env=env,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.lines: queue.Queue = queue.Queue()
        self.log = b""
        self.threads = [threading.Thread(target=self._read, daemon=True), threading.Thread(target=self._log, daemon=True)]
        for thread in self.threads:
            thread.start()
        self.last = 0

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line)

    def _log(self):
        self.log = self.process.stderr.read()

    def raw(self, data: bytes):
        self.process.stdin.write(data + b"\n")
        self.process.stdin.flush()

    def send(self, method, params=None, request_id=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if request_id is not None:
            message["id"] = request_id
        self.raw(json.dumps(message).encode())

    def receive(self, timeout=60):
        message = json.loads(self.lines.get(timeout=timeout))
        assert message["jsonrpc"] == "2.0"
        return message

    def ask(self, method, params=None, modern=True):
        self.last += 1
        params = dict(params or {})
        if modern:
            params["_meta"] = MODERN
        self.send(method, params, self.last)
        answer = self.receive()
        assert answer["id"] == self.last, answer
        return answer

    def call(self, tool, modern=True, **arguments):
        return self.ask("tools/call", {"name": tool, "arguments": arguments}, modern)["result"]

    def close(self):
        with contextlib.suppress(OSError):
            self.process.stdin.close()
        try:
            return self.process.wait(timeout=20)
        finally:
            self.process.kill()
            for thread in self.threads:
                thread.join(5)
            self.process.stdout.close()
            self.process.stderr.close()


class ServerTest(unittest.TestCase):
    ARGS = ("--root", str(HERE / "fixtures"))

    def setUp(self):
        self.client = Client(*self.ARGS)
        self.addCleanup(self.client.close)

    def test_modern(self):
        r = self.client.ask("server/discover")["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertEqual(r["supportedVersions"], ["2026-07-28"])
        self.assertEqual(r["capabilities"], {"tools": {}})
        self.assertIn("ttlMs", r)
        self.assertIn(r["cacheScope"], ("private", "public"))
        self.assertEqual(r["_meta"][KEY + "serverInfo"]["name"], "seo-geo-toolkit")
        r = self.client.ask("tools/list")["result"]
        self.assertEqual((r["resultType"], len(r["tools"])), ("complete", 19))
        self.assertIn("ttlMs", r)
        for tool in r["tools"]:
            self.assertRegex(tool["name"], r"^[a-z0-9_]{1,64}$")
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["annotations"]["readOnlyHint"])
        r = self.client.call("headings", source="page.html")
        self.assertEqual((r["resultType"], r["isError"]), ("complete", False))
        self.assertEqual(json.loads(r["content"][0]["text"]), r["structuredContent"])

    def test_legacy(self):
        hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        r = self.client.ask("initialize", hello, modern=False)["result"]
        self.assertEqual((r["protocolVersion"], r["serverInfo"]["name"]), ("2025-06-18", "seo-geo-toolkit"))
        self.assertNotIn("resultType", r)
        self.client.send("notifications/initialized")
        self.assertEqual(self.client.ask("ping", modern=False)["result"], {})
        r = self.client.ask("tools/list", modern=False)["result"]
        self.assertEqual(set(r), {"tools"})
        r = self.client.call("headings", modern=False, source="page.html")
        self.assertTrue(r["structuredContent"]["ok"])
        self.assertNotIn("resultType", r)

    def test_legacy_unknown_version_gets_the_latest(self):
        r = self.client.ask("initialize", {"protocolVersion": "1999-01-01", "capabilities": {}}, modern=False)
        self.assertEqual(r["result"]["protocolVersion"], "2025-11-25")

    def test_protocol_errors(self):
        self.client.send("tools/list", {}, 1)
        self.assertEqual(self.client.receive()["error"]["code"], -32602)
        self.client.send("tools/list", {"_meta": {KEY + "protocolVersion": "2026-07-28"}}, 2)
        self.assertEqual(self.client.receive()["error"]["code"], -32602)
        self.client.send("tools/list", {"_meta": {**MODERN, KEY + "protocolVersion": "2099-01-01"}}, 3)
        error = self.client.receive()["error"]
        self.assertEqual((error["code"], error["data"]),
                         (-32022, {"supported": ["2026-07-28"], "requested": "2099-01-01"}))
        for raw, code in ((b"{oops", -32700), (b"\xff\xfe", -32700), (b"[]", -32600), (b'{"id":1,"method":"x"}', -32600),
                          (b'{"jsonrpc":"2.0","id":null,"method":"x"}', -32600), (b"[" * 100_000, -32700),
                          (b'"' + b"x" * 1_100_000 + b'"', -32600)):
            self.client.raw(raw)
            self.assertEqual(self.client.receive()["error"]["code"], code, raw[:40])
        self.client.last = 10
        self.assertEqual(self.client.ask("resources/list")["error"]["code"], -32601)
        self.assertEqual(self.client.ask("tools/call", {"name": "delete_all"})["error"]["code"], -32602)
        self.assertEqual(self.client.ask("tools/list", {"cursor": "x"})["error"]["code"], -32602)
        self.client.send("notifications/unknown")  # no answer to a notification
        self.assertIn("result", self.client.ask("server/discover"))

    def test_input_errors_go_to_the_model(self):
        for tool, arguments, words in (
                ("headings", {}, "missing argument"), ("headings", {"source": "page.html", "x": 1}, "unknown argument"),
                ("headings", {"source": "../test_mcp.py"}, "outside the root"),
                ("headings", {"source": str(HERE / "test_mcp.py")}, "outside the root"),
                ("headings", {"source": "-"}, "could not read"),
                ("lint", {"source": "page.html", "extra_terms": "../test_mcp.py"}, "outside the root"),
                ("duplicates", {"source": ".."}, "outside the root"),
                ("ai_log", {"source": "../test_mcp.py"}, "outside the root"),
                ("sitemap", {"source": "../x.xml"}, "outside the root"),
                ("og_image", {"url": "http://127.0.0.1/"}, "private address"),
                ("headings", {"source": "http://localhost:80/"}, "private address"),
                ("links", {"url": "http://10.0.0.1/"}, "private address"),
                ("readiness", {"url": "http://192.168.0.1/", "delay": 0}, "private address")):
            r = self.client.call(tool, **arguments)
            if tool == "duplicates" and "optional packages" in r["content"][0]["text"]:
                continue
            if tool == "links" and "optional packages" in r["content"][0]["text"]:
                continue
            self.assertTrue(r["isError"], (tool, arguments))
            self.assertIn(words, r["content"][0]["text"], (tool, arguments))

    def test_same_data_as_the_command_line(self):
        for name, arguments in (("lint", ["bad-page.html"]), ("jsonld", ["page.html", "bad-page.html"]),
                                ("cannibalization", ["gsc.csv"]), ("ai-log", ["access.log"]),
                                ("ai-referrers", ["ga4.csv"]), ("bots", ["robots.txt"])):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                with contextlib.chdir(HERE / "fixtures") if hasattr(contextlib, "chdir") else _chdir(HERE / "fixtures"):
                    main([name, *arguments, "--json"])
            key = {"sources": arguments} if name == "jsonld" else {"source": arguments[0]}
            self.assertEqual(json.loads(out.getvalue()),
                             self.client.call(name.replace("-", "_"), **key)["structuredContent"], name)

    def test_parallel_calls(self):
        for i in range(8):
            self.client.send("tools/call", {"name": "headings", "arguments": {"source": "page.html"}, "_meta": MODERN},
                             f"call-{i}")
        self.assertEqual({self.client.receive()["id"] for _ in range(8)}, {f"call-{i}" for i in range(8)})

    def test_closes_with_the_input(self):
        self.client.ask("server/discover")
        self.assertEqual(self.client.close(), 0)
        self.assertTrue(self.client.lines.empty())
        self.assertIn(b"MCP server on stdio", self.client.log)


@contextlib.contextmanager
def _chdir(path):
    before = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(before)


class OtherServersTest(unittest.TestCase):
    def names(self, *args):
        client = Client(*args)
        try:
            return {t["name"] for t in client.ask("tools/list")["result"]["tools"]}
        finally:
            client.close()

    def test_permissions(self):
        self.assertNotIn("ai_log", self.names())
        self.assertNotIn("og_image", self.names("--root", str(HERE), "--no-network"))

    def test_no_file_without_root(self):
        client = Client()
        self.addCleanup(client.close)
        r = client.call("headings", source=str(HERE / "fixtures" / "page.html"))
        self.assertIn("--root", r["content"][0]["text"])
        self.assertEqual(client.ask("tools/call", {"name": "ai_log", "arguments": {}})["error"]["code"], -32602)

    def test_writes_no_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "root")
            shutil.copytree(HERE / "fixtures", root)

            def state():
                return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

            before = state()
            client = Client("--root", str(root), "--no-network")
            try:
                for tool, arguments in (("lint", {"source": "page.html"}), ("ai_log", {"source": "access.log"}),
                                        ("duplicates", {"source": "."}), ("cannibalization", {"source": "gsc.csv"}),
                                        ("markdown", {"source": "page.html"}), ("ai_referrers", {"source": "ga4.csv"})):
                    client.call(tool, **arguments)
            finally:
                client.close()
            self.assertEqual(state(), before)

    def test_bad_options(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["mcp", "--root", str(HERE / "nowhere")]), 2)
            self.assertEqual(main(["mcp", "--timeout", "0"]), 2)


class SlowCallTest(unittest.TestCase):
    """The real worker is replaced by one that never ends."""

    def setUp(self):
        self.out = io.BytesIO()
        self.server = mcp_server.Server(root=str(HERE), timeout=10, out=self.out)
        real = subprocess.Popen
        self.children = []

        def slow(command, **kw):
            child = real([command[0], "-c", "import time; time.sleep(60)"], **kw)
            self.children.append(child)
            return child

        patch = mock.patch("subprocess.Popen", slow)
        patch.start()
        self.addCleanup(patch.stop)
        self.message = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                        "params": {"name": "headings", "arguments": {"source": "x"}, "_meta": MODERN}}

    def wait(self, condition, seconds=15):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, "waited too long")
            time.sleep(0.02)

    def test_timeout(self):
        self.server.timeout = 0.5
        self.server.receive(json.dumps(self.message).encode())
        self.wait(lambda: self.out.getvalue())
        result = json.loads(self.out.getvalue())["result"]
        self.assertTrue(result["isError"])
        self.assertIn("time limit", result["content"][0]["text"])
        self.assertIsNotNone(self.children[0].poll())

    def test_cancel(self):
        self.server.receive(json.dumps(self.message).encode())
        self.wait(lambda: self.children)
        self.server.receive(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                        "params": {"requestId": 7, "_meta": MODERN}}).encode())
        self.wait(lambda: not self.server.running)
        self.assertIsNotNone(self.children[0].poll())
        self.assertEqual(self.out.getvalue(), b"")  # nothing is sent for a cancelled request

    def test_input_closed(self):
        self.server.run(io.BytesIO(json.dumps(self.message).encode() + b"\n"))
        self.wait(lambda: not self.server.running)
        self.assertEqual(self.out.getvalue(), b"")

    def test_same_id_twice(self):
        self.server.receive(json.dumps(self.message).encode())
        self.server.receive(json.dumps(self.message).encode())
        self.assertEqual(json.loads(self.out.getvalue())["error"]["code"], -32600)
        self.server.run(io.BytesIO())


class ShrinkTest(unittest.TestCase):
    def test_cut_is_declared(self):
        data = {"check": "x", "source": "y", "ok": True, "rows": [{"text": "a" * 50} for _ in range(5000)]}
        small = mcp_server.shrink(data, 20_000)
        self.assertLessEqual(len(json.dumps(small)), 20_500)
        self.assertEqual(small["truncated"]["rows"], 5000)
        self.assertNotIn("truncated", mcp_server.shrink({"check": "x"}))

    def test_options(self):
        self.assertRaises(ToolkitError, mcp_server.Server, timeout=float("nan"))


if __name__ == "__main__":
    unittest.main()
