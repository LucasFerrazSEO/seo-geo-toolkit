"""HTTP client of the toolkit. Standard library only, GET and HEAD only.

Every request, including each redirect hop:

- accepts http and https only, with no user name or password in the URL;
- resolves the host, refuses it if any address is not public, and connects to
  the address that was checked, so a second DNS answer cannot change the target;
- ignores proxy environment variables, which would move the resolution elsewhere;
- stops at a byte limit (counted after decompression) and at a time limit.

`Session` and `Response` follow the names of the `requests` library, so the
checks read the same way as the original scripts.
"""
from __future__ import annotations

import http.client
import io
import ipaddress
import re
import socket
import ssl
import time
import xml.etree.ElementTree as ET
import zlib
from urllib.parse import quote, urldefrag, urlencode, urljoin, urlsplit

from . import __version__
from .errors import ToolkitError

USER_AGENT = f"seo-geo-toolkit/{__version__} (+https://github.com/LucasFerrazSEO/seo-geo-toolkit)"
MAX_BYTES = 10_000_000
ALLOWED_PORTS = (80, 443, 8080, 8443)
REDIRECTS = (301, 302, 303, 307, 308)
NAT64 = ipaddress.ip_network("64:ff9b::/96")
NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


class RequestException(ToolkitError):
    """The request failed."""


class Timeout(RequestException):
    """The request passed the time limit."""


class ConnectionError(RequestException):  # noqa: A001 (same name as in requests)
    """The host did not answer."""


class TooManyRedirects(RequestException):
    """More redirects than allowed."""


class HTTPError(RequestException):
    """Status 4xx or 5xx, raised by raise_for_status()."""


class BlockedURL(RequestException):
    """The URL is refused by the network policy."""


class RequestLimit(BlockedURL):
    """The session used all its requests or all its time."""


class Headers(dict):
    """Case-insensitive read access to response headers."""

    def __init__(self, items=()):
        super().__init__()
        for key, value in items:
            key = key.lower()
            self[key] = f"{self[key]}, {value}" if key in self else value

    def get(self, key, default=None):
        return super().get(key.lower(), default)

    def __contains__(self, key):
        return super().__contains__(key.lower())

    def __getitem__(self, key):
        return super().__getitem__(key.lower())


class Response:
    def __init__(self, url, status_code, headers, content, truncated=False):
        self.url = url
        self.status_code = status_code
        self.headers = headers
        self.content = content
        self.truncated = truncated
        self.history: list[Response] = []

    @property
    def ok(self) -> bool:
        return self.status_code < 400

    @property
    def is_redirect(self) -> bool:
        return self.status_code in REDIRECTS and "location" in self.headers

    @property
    def encoding(self) -> str | None:
        m = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", self.headers.get("content-type", ""), re.I)
        return m.group(1) if m else None

    @property
    def text(self) -> str:
        return decode_html(self.content, self.headers.get("content-type", ""))

    def json(self):
        import json
        return json.loads(self.content.decode("utf-8", "replace"))

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise HTTPError(f"HTTP {self.status_code} for {self.url}")

    def close(self) -> None:
        """Nothing to close: the body is already in memory."""


def decode_html(raw: bytes, content_type: str = "") -> str:
    """Page bytes to text. Uses the charset of the HTTP header, then the one in the
    first 2048 bytes of the HTML. With none, or with Latin-1 (often a server default
    that is wrong), tries UTF-8 and falls back to Windows-1252."""
    m = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type or "", re.I)
    if m:
        name = m.group(1).lower()
    else:
        m = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?([\w.:-]+)", raw[:2048], re.I)
        name = m.group(1).decode("ascii", "replace").lower() if m else ""
    if name and name not in ("iso-8859-1", "latin1", "latin-1", "windows-1252", "cp1252", "us-ascii"):
        try:
            return raw.decode(name, "replace").lstrip("\ufeff")
        except (LookupError, UnicodeError):
            pass
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def gunzip(data: bytes, limit: int = 60_000_000) -> bytes:
    """Decompress gzip data, refusing output above the limit."""
    out = bytearray()
    while data:  # a gzip file can hold several streams, one after the other
        decoder = zlib.decompressobj(47)
        try:
            out += decoder.decompress(data, limit + 1 - len(out))
        except zlib.error as exc:
            raise ToolkitError(f"invalid gzip data: {exc}") from None
        if len(out) > limit:
            raise ToolkitError(f"gzip data expands to more than {limit} bytes")
        if not decoder.eof:
            raise ToolkitError("invalid gzip data: the file is incomplete")
        data = decoder.unused_data.lstrip(b"\0")
    return bytes(out)


def reason(exc: Exception) -> str:
    """Why a request failed: the policy message of a refused URL, or the kind of failure."""
    return str(exc) if isinstance(exc, BlockedURL) else exc.__class__.__name__


def parse_xml(data: bytes) -> ET.Element:
    """Parse XML that declares no entity. Raises ET.ParseError like ElementTree."""
    if re.search(rb"<!\s*ENTITY", data.replace(b"\x00", b""), re.I):
        raise ET.ParseError("XML with an entity declaration is refused")
    return ET.fromstring(data)


def is_public(address: str) -> bool:
    """True only for an address of the public internet."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour
        if inner is None and ip in NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(str(inner))
        if ip.teredo or ip in NAT64_LOCAL or ip.is_site_local:
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified
                                 or ip.is_loopback or ip.is_link_local or ip.is_private)


def split_url(url: str):
    """Validate a URL and return (scheme, host, port, path with query)."""
    if not isinstance(url, str) or re.search(r"[\x00-\x20\x7f\\]", url.strip()):
        raise BlockedURL("invalid URL: spaces, control characters and backslashes are not accepted")
    try:
        parts = urlsplit(url.strip())
        host, port = parts.hostname, parts.port
    except ValueError as exc:
        raise BlockedURL(f"invalid URL: {exc}") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise BlockedURL("only http and https URLs are accepted")
    if not host:
        raise BlockedURL("invalid URL: no host")
    if parts.username is not None or parts.password is not None:
        raise BlockedURL("a URL with user name or password is not accepted")
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise BlockedURL("invalid URL: host name") from None
    path = quote(parts.path or "/", safe="/%:=&~+!$,;'@()*[]")
    if parts.query:
        path += "?" + quote(parts.query, safe="/%:=&?~+!$,;'@()*[]{}|^")
    return scheme, host, port or (443 if scheme == "https" else 80), path


def join(base: str, target: str) -> str:
    """urljoin with no fragment; a malformed target becomes BlockedURL."""
    try:
        return urldefrag(urljoin(base, target))[0]
    except ValueError as exc:
        raise BlockedURL(f"invalid URL: {exc}") from None


def _connect(address, timeout):
    family, _type, _proto, _name, sockaddr = address
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(sockaddr)
    except BaseException:
        sock.close()
        raise
    return sock


class _Reader(io.RawIOBase):
    def __init__(self, wire):
        super().__init__()
        self.wire = wire

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        return self.wire.arm().recv_into(buffer)


class _Wire:
    """Socket with one deadline for the whole exchange, headers included. A plain socket
    timeout starts again at each byte, so a server that drips data would never end."""

    def __init__(self, sock, end: float):
        self.sock, self.end = sock, end

    def arm(self):
        left = self.end - time.monotonic()
        if left <= 0:
            raise socket.timeout()
        self.sock.settimeout(left)
        return self.sock

    def sendall(self, data) -> None:
        self.arm().sendall(data)

    def makefile(self, _mode: str = "rb", *_args):
        return io.BufferedReader(_Reader(self), 65536)

    def close(self) -> None:
        """http.client calls this before the body is read; _once closes the real socket."""


class Session:
    """Sequence of polite requests under one policy.

    allow_private  accept local and private addresses, and any port
    max_requests   total of requests, redirect hops included (None = no limit)
    max_seconds    total time of the session (None = no limit)
    """

    def __init__(self, user_agent: str = USER_AGENT, allow_private: bool = False,
                 max_bytes: int = MAX_BYTES, max_requests: int | None = None,
                 max_seconds: float | None = None):
        self.headers = {"User-Agent": user_agent, "Accept": "*/*"}
        self.allow_private = allow_private
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.max_redirects = 5
        self.requests_made = 0
        self.cut: list[str] = []  # pages longer than the default limit
        self._end = time.monotonic() + max_seconds if max_seconds else None
        self._tls = ssl.create_default_context()

    def _addresses(self, host: str, port: int) -> list:
        try:
            found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            raise ConnectionError(f"could not resolve the host {host}") from None
        if not self.allow_private:
            if port not in ALLOWED_PORTS:
                raise BlockedURL(f"port {port} is not accepted")
            if not found or not all(is_public(a[4][0]) for a in found):
                raise BlockedURL(f"{host} points to a local or private address, which is refused")
        return found

    def _once(self, method: str, url: str, headers: dict, timeout: float, max_bytes: int) -> Response:
        scheme, host, port, path = split_url(url)
        if self.max_requests is not None and self.requests_made >= self.max_requests:
            raise RequestLimit(f"limit of {self.max_requests} requests reached")
        if self._end is not None:
            left = self._end - time.monotonic()
            if left <= 0:
                raise RequestLimit("time limit of the run reached")
            timeout = min(timeout, left)
        self.requests_made += 1
        end = time.monotonic() + timeout
        sock = None
        try:
            last: Exception | None = None
            for address in self._addresses(host, port)[:4]:
                try:
                    sock = _connect(address, max(0.1, end - time.monotonic()))
                    break
                except OSError as exc:
                    last = exc
            if sock is None:
                raise last or OSError("no address")
            if scheme == "https":
                sock.settimeout(max(0.1, end - time.monotonic()))
                sock = self._tls.wrap_socket(sock, server_hostname=host)
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.sock = _Wire(sock, end)
            conn.auto_open = 0  # never connect again by name
            conn.default_port = 443 if scheme == "https" else 80
            conn.request(method, path, headers=headers)
            raw = conn.getresponse()
            body, cut = self._body(raw, max_bytes)
            return Response(url, raw.status, Headers(raw.getheaders()), body, cut)
        except socket.timeout:
            raise Timeout(f"no complete answer from {host} in {timeout:g} s") from None
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise ConnectionError(f"request to {host} failed: {type(exc).__name__}") from None
        finally:
            if sock is not None:
                sock.close()

    @staticmethod
    def _body(raw, max_bytes: int) -> tuple[bytes, bool]:
        coding = (raw.getheader("Content-Encoding") or "").strip().lower()
        decoder = zlib.decompressobj(47) if coding in ("gzip", "x-gzip") else None
        out = bytearray()
        while True:
            chunk = raw.read1(65536)
            if not chunk or decoder and decoder.eof:  # nothing counts after the end of the gzip stream
                return bytes(out), False
            if decoder:
                try:
                    chunk = decoder.decompress(chunk, max_bytes + 1 - len(out))
                except zlib.error:
                    raise ValueError("bad gzip body") from None
            out += chunk
            if len(out) > max_bytes:
                return bytes(out[:max_bytes]), True

    def request(self, method: str, url: str, headers: dict | None = None, timeout: float = 15,
                allow_redirects: bool = True, params: dict | None = None,
                max_bytes: int | None = None, **_ignored) -> Response:
        method = method.upper()
        if method not in ("GET", "HEAD"):
            raise BlockedURL("only GET and HEAD are supported")
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params)
        sent = {**self.headers, "Accept-Encoding": "gzip", "Connection": "close", **(headers or {})}
        history: list[Response] = []
        while True:
            resp = self._once(method, url, sent, timeout, max_bytes or self.max_bytes)
            resp.history = list(history)
            if resp.truncated and max_bytes is None:
                self.cut.append(url)
            if not (allow_redirects and resp.is_redirect):
                return resp
            if len(history) >= self.max_redirects:
                raise TooManyRedirects(f"more than {self.max_redirects} redirects")
            history.append(resp)
            target = resp.headers["location"].strip()
            try:  # header bytes arrive as Latin-1; servers send UTF-8 paths
                target = target.encode("latin-1").decode("utf-8")
            except UnicodeError:
                pass
            url = join(url, target.replace(" ", "%20"))

    def pause(self, seconds: float) -> None:
        """Wait, but never past the end of the run: the next request then reports the limit."""
        if self._end is not None:
            seconds = min(seconds, self._end - time.monotonic())
        time.sleep(max(0.0, seconds))

    def get(self, url: str, **kw) -> Response:
        return self.request("GET", url, **kw)

    def head(self, url: str, **kw) -> Response:
        return self.request("HEAD", url, **kw)
