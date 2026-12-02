"""Guards for what devkit fetches from the network (ruff S310, S314; docs/research/free-security-scanning.md), and the
one HTTP GET and one atomic file write that citecheck and lit share (#139). A URL may come from a remote record or a
page's meta tag, so its host is checked as well as its scheme, before the request and on every redirect: no loopback,
LAN or cloud metadata address (#746). The check resolves the name itself, so a resolver that answers differently
the second time (DNS rebinding) is not covered. A host whose terms forbid automated access (NO_AUTOMATED) is never
contacted, on the first URL or on any redirect hop: the fetch raises Forbidden (#857)."""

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
PRIVATE = "refused host (private address)"
NO_ADDRESS = "refused host (resolves to no address)"
UNREADABLE = "refused host (unreadable)"
# Tests that serve on 127.0.0.1 set this (pytest's monkeypatch); production code never does (a test greps devkit/).
PRIVATE_HOSTS_OK: bool = False

Resolve = Callable[[str], list[str]]  # host -> the addresses it resolves to ([] when it does not)

# Hosts (and their subdomains) whose terms, as docs/research/tdm-compliance.md section 8.3 reads them, forbid automated
# access or give no route a script may take (Elsevier's terms cover "all Elsevier websites": linkinghub.elsevier.com,
# a DOI's redirect, and els-cdn.com too). figshare's site is read only through its API (devkit.oa); CORE's download
# links stay with that note's F5. Of the American Physical Society's hosts only the two that serve meeting abstracts are
# here (#934): archive answers a script 404 for a page that exists, meetings redirects to a host that answers 403. Its
# journals' robots.txt admits scripts.
NO_AUTOMATED = (
    "wiley.com",
    "sciencedirect.com",
    "sciencedirectassets.com",
    "elsevier.com",
    "els-cdn.com",
    "ssrn.com",
    "dl.acm.org",
    "tandfonline.com",
    "archive.aps.org",
    "meetings.aps.org",
)


class Forbidden(Exception):
    """A fetch refused before any request: the host's terms forbid automated access (NO_AUTOMATED). Its message names
    the host; a caller reports the source as unchecked, never as missing or unreachable."""


def bad_scheme(url: str) -> str | None:
    """Why `url` must not be opened (urllib also opens file: and data: URLs), or None when it is http(s)."""
    try:
        scheme = urllib.parse.urlsplit(url).scheme.lower()
    except ValueError:  # urlsplit refuses only an authority it cannot read (http://[, a bad bracketed address)
        return UNREADABLE
    return None if scheme in SCHEMES else f"refused URL scheme {scheme or '(none)'!r}: only http and https are fetched"


NAT64 = ipaddress.ip_network("64:ff9b::/96")  # RFC 6052: a NAT64 gateway reaches the IPv4 address in the last 32 bits
V4_COMPATIBLE = ipaddress.ip_network("::/96")  # the deprecated IPv4-compatible ::a.b.c.d (RFC 4291 2.5.5.1)


def addresses(host: str) -> list[str]:
    """The addresses `host` resolves to, as urllib's connection would resolve it; [] when it resolves to none."""
    try:
        return [str(info[4][0]) for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)]
    except (OSError, UnicodeError):
        return []


def _private(address: str) -> bool:
    """Whether `address` is no public unicast one: loopback, private, link-local, site-local, unspecified, shared
    (100.64/10), reserved or multicast, also as the IPv4 address inside a mapped, compatible or NAT64 one (#746)."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])  # an IPv6 zone (fe80::1%eth0) is no part of the address
    except ValueError:
        return True  # an address the resolver gave that ipaddress cannot read: refuse rather than guess
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.is_site_local or ip in V4_COMPATIBLE:  # Python counts fec0::/10 and ::7f00:1 as global
            return True
        if embedded := ip.ipv4_mapped or (ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF) if ip in NAT64 else None):
            ip = embedded
    return not ip.is_global or ip.is_multicast


def _connect_host(url: str) -> str | None:
    """The host urllib connects to for `url`: percent-decoded (Request unquotes it, so %31%32%37.0.0.1 is 127.0.0.1),
    without userinfo, the port or an IPv6 address's brackets (http.client's own parse), IDNA-folded as getaddrinfo
    folds it (fullwidth digits are ASCII ones), lower case and without a trailing dot; '' for a URL with no authority
    (http:127.0.0.1/, whose Request.host is None), None when urllib cannot read it."""
    try:
        authority = (urllib.request.Request(url).host or "").rpartition("@")[2]  # noqa: S310 - parsed, never opened
        host = http.client.HTTPConnection(authority).host
    except (ValueError, http.client.InvalidURL):
        return None
    with contextlib.suppress(UnicodeError):
        host = host.encode("idna").decode("ascii")
    return host.rstrip(".").lower()


def _literal(host: str) -> str | None:
    """`host` as an address when the connection reads it as one, in inet_aton's forms too (getaddrinfo takes
    2130706433, 0x7f.0.0.1 and 127.1 as 127.0.0.1), else None for a name."""
    with contextlib.suppress(ValueError):
        return str(ipaddress.ip_address(host))
    with contextlib.suppress(OSError, ValueError, UnicodeError):
        return socket.inet_ntoa(socket.inet_aton(host))
    return None


def bad_host(url: str, resolve: Resolve | None = None) -> str | None:
    """Why `url` must not be opened because the host urllib would connect to is or resolves to a non-public address
    (a URL from a remote record or a page's meta tag must not reach loopback, the LAN or a cloud metadata service),
    or None. A name that resolves to nothing is refused too: the check must not pass what it could not read."""
    if PRIVATE_HOSTS_OK:
        return None
    host = _connect_host(url)
    if not host:  # unreadable, or no host at all
        return UNREADABLE
    if host == "localhost" or host.endswith(".localhost"):  # loopback by RFC 6761, whatever the resolver says
        return PRIVATE
    found = [literal] if (literal := _literal(host)) else (resolve or addresses)(host)
    if not found:
        return NO_ADDRESS
    return PRIVATE if any(_private(a) for a in found) else None


def refused(url: str, resolve: Resolve | None = None) -> str | None:
    """Why `url` must not be opened (its scheme, else its host), or None."""
    return bad_scheme(url) or bad_host(url, resolve)


def forbidden(url: str) -> str | None:
    """Why `url` must not be fetched by a script, judged on the host urllib would connect to (_connect_host: percent-
    decoded, IDNA-folded, lower case, no trailing dot), or None: a NO_AUTOMATED host or one of its subdomains. A URL
    whose host cannot be read is left to bad_host, which refuses it."""
    host = _connect_host(url) or ""
    if any(host == h or host.endswith("." + h) for h in NO_AUTOMATED):
        return (
            f"{host} forbids automated access or gives scripts no route (docs/research/tdm-compliance.md section 8): "
            "never fetched; a person may read it in their own browser"
        )
    return None


class HttpOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects to http(s) URLs on public hosts only (urllib's default also follows ftp: and any host)."""

    def __init__(self, resolve: Resolve | None = None) -> None:
        self.resolve = resolve

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if why := forbidden(newurl):
            raise Forbidden(f"redirect to {why}")
        if why := refused(newurl, self.resolve):
            raise urllib.error.URLError(f"redirect {why}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

    def http_error_302(self, req, fp, code, msg, headers):
        """urllib parses the Location before redirect_request sees it, and a broken one (http://[) raised ValueError
        out of the opener: refused as unreadable instead (#746)."""
        try:
            urllib.parse.urljoin(req.full_url, headers.get("location") or headers.get("uri") or "")
        except ValueError:
            raise urllib.error.URLError(f"redirect {UNREADABLE}") from None
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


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
    body. A header or URL urllib cannot send raises ValueError, for the caller to word (its message may quote a key);
    a NO_AUTOMATED host, as the URL or a redirect hop, raises Forbidden before it is contacted."""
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
    if why := forbidden(url):
        raise Forbidden(why)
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


def atomic_write(path: Path, text: str | bytes) -> None:
    """Replace `path` with `text` (or bytes) atomically: a parallel reader sees the old file or the new one, never half
    of one."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb" if isinstance(text, bytes) else "w") as f:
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
