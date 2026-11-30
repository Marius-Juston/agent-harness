"""Guards for what devkit fetches from the network (ruff S310, S314; docs/research/free-security-scanning.md), and the
one HTTP GET and one atomic file write that citecheck and lit share (#139). A URL may come from a remote record or a
page's meta tag, so its host is checked as well as its scheme, before the request and on every redirect: no loopback,
LAN or cloud metadata address (#746). The check resolves the name itself, so a resolver that answers differently
the second time (DNS rebinding) is not covered."""

import contextlib
import http.client
import ipaddress
import os
import re
import socket
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

SCHEMES = {"http", "https"}
DTD = re.compile(r"<!(DOCTYPE|ENTITY)", re.I)
# Tests that serve on 127.0.0.1 set this (pytest's monkeypatch); production code never does (a test greps devkit/).
PRIVATE_HOSTS_OK: bool = False

Resolve = Callable[[str], list[str]]  # host -> the addresses it resolves to ([] when it does not)


def bad_scheme(url: str) -> str | None:
    """Why `url` must not be opened (urllib also opens file: and data: URLs), or None when it is http(s)."""
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    return None if scheme in SCHEMES else f"refused URL scheme {scheme or '(none)'!r}: only http and https are fetched"


def addresses(host: str) -> list[str]:
    """The addresses `host` resolves to, as urllib's connection would resolve it (so 2130706433 and 0x7f.1 are
    127.0.0.1 too); [] when it resolves to none, for the request itself to fail."""
    try:
        return [str(info[4][0]) for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)]
    except (OSError, UnicodeError):
        return []


def _private(address: str) -> bool:
    """Whether `address` is no public unicast one: loopback, private, link-local, unspecified, shared (100.64/10),
    reserved or multicast (#746)."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])  # an IPv6 zone (fe80::1%eth0) is no part of the address
    except ValueError:
        return True  # an address the resolver gave that ipaddress cannot read: refuse rather than guess
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast


def bad_host(url: str, resolve: Resolve | None = None) -> str | None:
    """Why `url` must not be opened because its host is or resolves to a non-public address (a URL from a remote
    record or a page's meta tag must not reach loopback, the LAN or a cloud metadata service), or None."""
    host = (urllib.parse.urlsplit(url).hostname or "").rstrip(".")
    if PRIVATE_HOSTS_OK or not host:
        return None
    if host == "localhost" or host.endswith(".localhost"):  # loopback by RFC 6761, whatever the resolver says
        return "refused host (private address)"
    try:
        found = [str(ipaddress.ip_address(host))]
    except ValueError:
        found = (resolve or addresses)(host)
    return "refused host (private address)" if any(_private(a) for a in found) else None


def refused(url: str, resolve: Resolve | None = None) -> str | None:
    """Why `url` must not be opened (its scheme, else its host), or None."""
    return bad_scheme(url) or bad_host(url, resolve)


class HttpOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects to http(s) URLs on public hosts only (urllib's default also follows ftp: and any host)."""

    def __init__(self, resolve: Resolve | None = None) -> None:
        self.resolve = resolve

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if why := refused(newurl, self.resolve):
            raise urllib.error.URLError(f"redirect {why}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(HttpOnlyRedirects)


def http_get(
    url: str,
    *,
    ua: str,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
    cap: int = 2_000_000,
    opener: urllib.request.OpenerDirector | None = None,
) -> tuple[int, dict[str, str], str]:
    """(status, headers, at most `cap` bytes of body) for a GET of an http(s) `url` on a public host. A refused scheme
    or host, or a network failure, is status 0 with the reason as the body; an HTTP error is its status with an empty
    body. A header or URL urllib cannot send raises ValueError, for the caller to word (its message may quote a key)."""
    status, got, body = http_get_bytes(url, ua=ua, headers=headers, timeout=timeout, cap=cap, opener=opener)
    return status, got, body.decode("utf-8", errors="replace")


def http_get_bytes(
    url: str,
    *,
    ua: str,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
    cap: int = 2_000_000,
    opener: urllib.request.OpenerDirector | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """http_get with the body undecoded, for a PDF."""
    if why := refused(url):
        return 0, {}, why.encode()
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*", **(headers or {})})  # noqa: S310
    try:
        with (opener or OPENER).open(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read(cap)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), b""
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:  # a cut body too
        return 0, {}, str(e).encode()


def atomic_write(path: Path, text: str) -> None:
    """Replace `path` with `text` atomically: a parallel reader sees the old file or the new one, never half of one."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def parse_xml(body: str) -> ET.Element:
    """Parse XML from the network. A document with a DTD is refused: entity expansion attacks (billion laughs,
    quadratic blowup) need one, the Atom feeds devkit reads never carry one, and older Expat builds are exposed."""
    if DTD.search(body):
        raise ET.ParseError("XML with a DTD or entity declaration refused")
    return ET.fromstring(body)  # noqa: S314 - no DTD, so no entity expansion
