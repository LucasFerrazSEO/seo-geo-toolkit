"""What a check may read: files (free on the command line, inside one folder in
the MCP server) and URLs (through net.Session)."""
from __future__ import annotations

import os
import re
import stat
import sys
from dataclasses import dataclass

from . import net
from .errors import ToolkitError

TEXT_LIMIT = 20_000_000


@dataclass
class Source:
    """Text of a file or page, plus what the check needs to know about it."""
    label: str
    text: str
    is_html: bool = False
    is_json: bool = False
    robots_header: str = ""


def is_url(value: str) -> bool:
    return bool(re.match(r"https?://", value, re.I))


class Context:
    """root=None: any path the user can read. A folder: only what is inside it.
    files=False: no file access. network=False: no URL access."""

    def __init__(self, root: str | None = None, files: bool = True, network: bool = True,
                 allow_private: bool = False, stdin: bool = False, max_seconds: float | None = None,
                 max_requests: int | None = None, text_limit: int = TEXT_LIMIT):
        self.root = os.path.realpath(root) if root is not None else None
        if self.root is not None and not os.path.isdir(self.root):
            raise ToolkitError(f"the root is not a folder: {root}")
        self.files, self.network, self.stdin = files, network, stdin
        self.allow_private = allow_private
        self.max_seconds, self.max_requests = max_seconds, max_requests
        self.text_limit = text_limit
        self._session: net.Session | None = None

    # ------------------------------------------------------------- network
    def session(self, _user_agent: str = net.USER_AGENT) -> net.Session:
        """The one session of the run, so that the limits count for all of it."""
        if not self.network:
            raise ToolkitError("network access is turned off")
        if self._session is None:
            self._session = net.Session(allow_private=self.allow_private, max_seconds=self.max_seconds,
                                        max_requests=self.max_requests)
        return self._session

    def pages_cut(self) -> list[str]:
        return list(dict.fromkeys(self._session.cut)) if self._session else []

    # --------------------------------------------------------------- files
    def path(self, value: str, folder: bool = False) -> str:
        """Checked path of an existing regular file (or folder)."""
        if not self.files:
            raise ToolkitError("file access is turned off: start the server with --root FOLDER")
        if not value or "\x00" in value:
            raise ToolkitError("invalid path")
        path = value
        if self.root is not None:
            refused = ToolkitError(f"path outside the root folder, refused: {value}")
            slashes = value.replace("\\", "/")
            if slashes.startswith("//") or (os.name == "nt" and ":" in os.path.splitdrive(value)[1]):
                raise refused  # network share, device path or alternate data stream
            # lexical test first, so that nothing outside the root is touched
            path = os.path.normpath(os.path.join(self.root, value))
            if not self._inside(path):
                raise refused
            path = os.path.realpath(path)  # then follow the links
            if not self._inside(path):
                raise refused
        try:
            mode = os.stat(path).st_mode
        except (OSError, ValueError):
            raise ToolkitError(f"could not read {value}: not found or no permission") from None
        if not (stat.S_ISDIR(mode) if folder else stat.S_ISREG(mode)):
            raise ToolkitError(f"not a {'folder' if folder else 'regular file'}: {value}")
        return path

    def _inside(self, path: str) -> bool:
        try:
            return os.path.normcase(os.path.commonpath([self.root, path])) == os.path.normcase(self.root)
        except ValueError:  # another drive
            return False

    def read_bytes(self, value: str, limit: int | None = None) -> bytes:
        limit = limit or self.text_limit
        if value == "-" and self.stdin:
            return sys.stdin.buffer.read()
        try:
            with open(self.path(value), "rb") as fh:
                data = fh.read(limit + 1)
        except OSError as exc:
            raise ToolkitError(f"could not read {value}: {exc.strerror}") from None
        if len(data) > limit:
            raise ToolkitError(f"{value} is larger than the limit of {limit} bytes")
        return data

    def read_text(self, value: str) -> str:
        """Text file in UTF-8, with or without BOM, universal newlines."""
        text = self.read_bytes(value).decode("utf-8-sig", "replace")
        return text.replace("\r\n", "\n").replace("\r", "\n")

    def lines(self, value: str):
        """Lines of a file of any size, one by one."""
        if value == "-" and self.stdin:
            yield from (raw.decode("utf-8", "replace") for raw in sys.stdin.buffer)
            return
        with open(self.path(value), encoding="utf-8", errors="replace") as fh:
            yield from fh

    # -------------------------------------------------------- file or URL
    def source(self, value: str) -> Source:
        if is_url(value):
            resp = self.session().get(value)
            resp.raise_for_status()
            if resp.truncated:
                raise ToolkitError(f"{value} is larger than the limit of {net.MAX_BYTES} bytes")
            kind = resp.headers.get("content-type", "").lower()
            return Source(value, resp.text, is_html="html" in kind, is_json="json" in kind,
                          robots_header=resp.headers.get("x-robots-tag", ""))
        low = value.lower()
        return Source(value, self.read_text(value), is_html=low.endswith((".html", ".htm")),
                      is_json=low.endswith((".json", ".jsonld")))
