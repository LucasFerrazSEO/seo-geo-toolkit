"""Runs one tool call of the MCP server in a process of its own.

A page can be written to make a regular expression run for a very long time.
In a separate process, the server stays alive and can stop the call.
Started by path, and the package is loaded from that same path, so neither the
current folder nor another installed copy takes its place.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys


def main() -> None:
    folder = os.path.dirname(os.path.abspath(__file__))
    if sys.path and os.path.normcase(os.path.abspath(sys.path[0])) == os.path.normcase(folder):
        del sys.path[0]  # the package has modules of its own, not to be imported by bare name
    spec = importlib.util.spec_from_file_location(
        "seo_geo_toolkit", os.path.join(folder, "__init__.py"), submodule_search_locations=[folder])
    package = importlib.util.module_from_spec(spec)
    sys.modules["seo_geo_toolkit"] = package
    spec.loader.exec_module(package)
    from seo_geo_toolkit.context import Context
    from seo_geo_toolkit.errors import ToolkitError
    from seo_geo_toolkit.registry import BY_TOOL

    job = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            ctx = Context(**job["context"])
            answer = {"result": BY_TOOL[job["tool"]].run(ctx, **job["arguments"])}
    except ToolkitError as exc:
        answer = {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001 (the message could carry a path: only the type goes out)
        answer = {"error": f"the check failed on this input ({type(exc).__name__})"}
    sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=True).encode("ascii"))


if __name__ == "__main__":
    main()
