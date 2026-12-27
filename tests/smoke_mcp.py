"""Talks to the installed `seo-geo-toolkit mcp` command in both eras of the protocol.

Usage: python tests/smoke_mcp.py FOLDER_WITH_FIXTURES [COMMAND]
"""
import json
import subprocess
import sys

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
CALL = {"name": "headings", "arguments": {"source": "page.html"}}
SESSIONS = {
    "2026-07-28": [("server/discover", {"_meta": META}), ("tools/list", {"_meta": META}),
                   ("tools/call", {**CALL, "_meta": META})],
    "2025-11-25": [("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                   "clientInfo": {"name": "smoke", "version": "1"}}),
                   ("tools/list", {}), ("tools/call", CALL)],
}


def main() -> None:
    folder = sys.argv[1]
    command = sys.argv[2] if len(sys.argv) > 2 else "seo-geo-toolkit"
    for version, requests in SESSIONS.items():
        server = subprocess.Popen([command, "mcp", "--root", folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        for number, (method, params) in enumerate(requests, start=1):
            line = json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
            server.stdin.write(line.encode() + b"\n")
            server.stdin.flush()
            answer = json.loads(server.stdout.readline())
            assert answer["id"] == number and "result" in answer, answer
            result = answer["result"]
            if method == "tools/list":
                print(f"{version}: {len(result['tools'])} tools")
            elif method == "tools/call":
                assert result["structuredContent"]["ok"] is True, result
                print(f"{version}: headings page.html -> ok")
        server.stdin.close()
        assert server.wait(20) == 0


if __name__ == "__main__":
    main()
