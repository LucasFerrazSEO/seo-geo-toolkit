"""Command line of the toolkit. The options come from registry.py."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .context import Context
from .errors import ToolkitError
from .registry import BY_NAME, CHECKS

TYPES = {"integer": int, "number": float}


def _add_check(sub, check) -> None:
    parser = sub.add_parser(check.name, help=check.title, description=check.description)
    for p in check.params:
        text = p.help.replace("%", "%%")
        if p.default not in (None, True, False):
            text += f" (default {p.default:g})" if isinstance(p.default, float) else f" (default {p.default})"
        choices = p.choices or None
        if p.name in ("source", "sources") or (p.name == "url"):
            parser.add_argument(p.name, help=text, nargs="+" if p.type == "array" else None if p.required else "?",
                                default=None if p.required else argparse.SUPPRESS)
        elif p.type == "boolean":
            action = "store_false" if p.default is True else "store_true"
            parser.add_argument(p.flag, dest=p.name, action=action, default=argparse.SUPPRESS,
                                help=("do not " if p.default is True else "") + text)
        elif p.type == "array":
            parser.add_argument(p.flag, dest=p.name, action="append", default=argparse.SUPPRESS,
                                metavar="TEXT", help=text + " (can be repeated)")
        else:
            parser.add_argument(p.flag, dest=p.name, type=TYPES.get(p.type, str), choices=choices,
                                default=argparse.SUPPRESS, help=text,
                                **({} if choices else {"metavar": "N" if p.type in TYPES else "TEXT"}))
    group = parser.add_argument_group("output and access")
    group.add_argument("--json", dest="_json", action="store_true", help="print the full result as JSON")
    group.add_argument("--strict", dest="_strict", action="store_true",
                       help="exit code 1 when the check finds a problem")
    group.add_argument("--limit", dest="_limit", type=int, metavar="N", help="items per list in the text output")
    if check.reads in ("source", "url"):
        group.add_argument("--allow-private", dest="_private", action="store_true",
                           help="accept local and private network addresses (a site on your machine)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seo-geo-toolkit",
        description="SEO and GEO checks for pages, sites, logs and exports. In a file argument, '-' reads "
                    "standard input. Exit codes: 0 done, 1 problem found with --strict, 2 the check could not run.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="_command", metavar="COMMAND", required=True)
    for check in CHECKS:
        _add_check(sub, check)
    mcp = sub.add_parser("mcp", help="MCP server over stdio, read only",
                         description="Start the MCP server over standard input and output. It writes no file.")
    mcp.add_argument("--root", metavar="FOLDER",
                     help="folder whose files the tools may read; without it, no file is read")
    mcp.add_argument("--no-network", action="store_true", help="turn off every tool that needs a URL")
    mcp.add_argument("--timeout", type=float, default=300, metavar="S",
                     help="time limit of each tool call, in seconds (default 300)")
    mcp.add_argument("--max-requests", type=int, default=500, metavar="N",
                     help="maximum HTTP requests of each tool call (default 500)")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = vars(build_parser().parse_args(argv))
    try:
        if args["_command"] == "mcp":
            from .mcp_server import serve
            return serve(root=args["root"], network=not args["no_network"], timeout=args["timeout"],
                         max_requests=args["max_requests"])
        check = BY_NAME[args["_command"]]
        options = {k: v for k, v in args.items() if not k.startswith("_")}
        ctx = Context(allow_private=args.get("_private", False), stdin=True)
        result = check.run(ctx, **check.validate(options))
        if args["_json"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            for note in result.get("notes") or []:
                print(f"note: {note}", file=sys.stderr)
            print(check.render(result, args["_limit"]))
        return 1 if args["_strict"] and not result["ok"] else 0
    except ToolkitError as exc:
        print(f"seo-geo-toolkit: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:  # the reader left, as in "| head"
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        return 0
    except Exception as exc:  # noqa: BLE001 (exit code 1 is reserved for --strict)
        if os.environ.get("SEO_GEO_TOOLKIT_DEBUG"):
            raise
        print(f"seo-geo-toolkit: the check failed on this input ({type(exc).__name__}). "
              "Set SEO_GEO_TOOLKIT_DEBUG=1 to see the details", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
