"""#857: a host whose terms forbid automated access (netsafe.NO_AUTOMATED, tdm-compliance.md section 8.3) is never
contacted by any devkit fetch: netsafe refuses it, judged on the host urllib would connect to, on the first URL and on
every redirect hop, and raises netsafe.Forbidden. Every fetch path is driven through the real netsafe GET here, with
the openers replaced by one that records and fails: no network, and nothing reaches it."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from devkit import citecheck, lit, netsafe, oa, pdfpage
from tests.test_lit import Clock, public


class Opener:
    """Stands in for lit.OPENER and netsafe.OPENER: records each URL opened, and answers none."""

    def __init__(self) -> None:
        self.opened: list[str] = []

    def open(self, req, timeout=None):
        self.opened.append(req.full_url)
        raise urllib.error.URLError("offline test")


@pytest.fixture
def opener(monkeypatch) -> Opener:
    o = Opener()
    monkeypatch.setattr(lit, "OPENER", o)
    monkeypatch.setattr(netsafe, "OPENER", o)
    monkeypatch.setattr(netsafe, "PRIVATE_HOSTS_OK", True)  # no DNS: the forbidden check comes before it
    monkeypatch.setattr(citecheck, "SLEEP", lambda s: None)
    return o


def real_client(tmp_path: Path) -> lit.Client:
    """A Client whose get and get_bytes are the production ones (netsafe), on a test clock."""
    clock = Clock()
    return lit.Client(tmp_path, clock=clock, sleep=clock.sleep, env={}, resolve=public)


# each listed host, as a subdomain and in the spellings urllib folds to it (#746's class): percent-encoded, upper
# case, fullwidth, with a trailing dot
def spellings(host: str) -> list[str]:
    first = host[0]
    return [
        f"www.{host}",
        host.upper(),
        f"%{ord(first):02X}{host[1:]}",
        chr(ord(first) - ord("a") + ord("ａ")) + host[1:],
        f"{host}.",
        f"{host}%2E",
    ]


URLS = [f"https://{s}/doi/pdf/10.1000/x.pdf" for h in netsafe.NO_AUTOMATED for s in spellings(h)]


def test_the_list_holds_elseviers_other_hosts():
    assert {"elsevier.com", "els-cdn.com"} <= set(netsafe.NO_AUTOMATED)


@pytest.mark.parametrize("url", URLS)
def test_every_listed_host_is_refused_through_every_fetch_path(tmp_path, opener, url):
    c = real_client(tmp_path)
    ft, why = c.full_text(url)  # dev lit read <url>, cite-check's paper claim: oa.read_copy
    assert ft is None and "forbids automated access" in why and oa.blocked(why) == []
    ft, why = citecheck.page_text(c, url.removesuffix(".pdf"))  # a docs-page claim: lit.Client.fetch
    said = "non-ASCII" if not url.isascii() else "forbids automated access"  # a fullwidth host is refused earlier
    assert ft is None and said in why
    ft, why = citecheck.document_text(c, url)  # a `not-a-paper` claim
    assert ft is None and "forbids automated access" in why
    data, _, why = pdfpage._get(c, url)  # dev lit read --page, printed.source
    assert data is None and "forbids automated access" in why
    rec = citecheck._check_one(url)  # cite-check's link-liveness step, unstubbed
    assert rec["unverified"] and rec["why"].startswith("not checked: ") and "forbids automated access" in rec["why"]
    with pytest.raises(netsafe.Forbidden):
        netsafe.http_get(url, ua="ua")
    assert opener.opened == []


@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize("handler", [netsafe.HttpOnlyRedirects, lit.KeepKeysOnHost])
def test_a_redirect_hop_onto_a_listed_host_is_refused_and_never_followed(handler, url):
    h = handler(resolve=public)
    req = urllib.request.Request("https://people.example.edu/a.pdf")
    with pytest.raises(netsafe.Forbidden):
        h.redirect_request(req, None, 302, "Found", {}, url)
    allowed = h.redirect_request(req, None, 302, "Found", {}, "https://people.example.edu/b.pdf")
    assert allowed is not None and allowed.full_url == "https://people.example.edu/b.pdf"


@pytest.mark.parametrize(
    "url", ["https://wiley.com.example.org/a.pdf", "https://notwiley.com/a.pdf", "https://example.org/a.pdf"]
)
def test_a_host_that_only_contains_a_listed_name_is_not_refused(url):
    assert netsafe.forbidden(url) is None


def test_only_the_aps_meeting_hosts_are_refused_not_its_journals():
    """#934: archive.aps.org answers a script 404 for a page that exists, so cite-check called it a dead link."""
    for host in ("archive.aps.org", "meetings.aps.org"):
        assert netsafe.forbidden(f"https://{host}/smt/2025/mar-j58/3") is not None
    for host in ("journals.aps.org", "link.aps.org", "www.aps.org", "meetings-archive.aps.org"):
        assert netsafe.forbidden(f"https://{host}/prl/abstract/10.1103/x") is None


LABEL = st.from_regex(r"[a-z0-9]([a-z0-9-]{0,10}[a-z0-9])?", fullmatch=True)


@given(LABEL, st.sampled_from(netsafe.NO_AUTOMATED), st.integers(0, 5))
def test_forbidden_judges_the_host_urllib_connects_to(label, host, spelling):
    """Whatever the spelling, forbidden() is set exactly when the connection's host is listed or under one."""
    url = f"https://{spellings(f'{label}.{host}')[spelling]}/x"
    canonical = netsafe._connect_host(url) or ""
    assume(canonical)
    listed = any(canonical == h or canonical.endswith("." + h) for h in netsafe.NO_AUTOMATED)
    assert listed and netsafe.forbidden(url) is not None
    assert netsafe.forbidden(f"https://{host}.{label}.example/x") is None
    assert netsafe.forbidden(f"https://{label}{host}/x") is None


# ---- cite-check end to end, the liveness step unstubbed ----


def test_a_note_citing_listed_pages_passes_with_notes_and_nothing_is_contacted(tmp_path, monkeypatch, opener):
    """A Wiley or ScienceDirect page cited as a page keeps passing: the link is 'not checked', never a dead link."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.delenv("CI", raising=False)
    (tmp_path / "lit").mkdir()
    c = real_client(tmp_path / "lit")
    monkeypatch.setattr(citecheck.lit, "client", lambda: c)
    page = "https://onlinelibrary.wiley.com/doi/full/10.1002/x.1"
    note = tmp_path / "n.md"
    note.write_text(
        "# x\n\n"
        f'- Their terms say "you shall not use any scraper or crawler" (SOURCED, [Terms]({page})).\n'
        "- See [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S0000000000000000).\n"
    )
    _, problems, notes = citecheck.check_notes([note])
    assert problems == [], problems
    assert sum("not checked: " in n and "forbids automated access" in n for n in notes) == 2, notes
    assert any("could not be read" in n for n in notes), notes
    assert opener.opened == []


def test_a_failure_cached_before_the_host_was_listed_is_checked_again_and_a_good_record_is_kept(
    tmp_path, monkeypatch, opener
):
    """#934: a cached 404 would fail the note for up to CACHE_DAYS after the update that lists its host."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.delenv("CI", raising=False)
    dead, doi = "https://archive.aps.org/smt/2025/mar-j58/3", "https://onlinelibrary.wiley.com/doi/10.1002/x.1"
    gone = "https://example.org/gone"
    now = time.time()
    failed = {"t": now, "ok": False, "why": "HTTP 404"}
    good = {"t": now, "ok": True, "title": "A title", "updates_checked": True}
    cache = tmp_path / "cite-cache.json"
    cache.write_text(json.dumps({dead: failed, gone: failed, doi: good}))
    note = tmp_path / "n.md"
    note.write_text(f"# x\n\n- See [a]({dead}), [b]({doi}) and [c]({gone}).\n")
    _, problems, notes = citecheck.check_notes([note])
    assert len(problems) == 1 and gone in problems[0] and "HTTP 404" in problems[0], problems
    assert any(dead in n and "not checked: " in n for n in notes), notes
    after = json.loads(cache.read_text())
    assert after[dead]["unverified"] and after[doi] == good and opener.opened == []


def test_a_paper_claim_on_a_listed_pdf_is_unreachable_and_nothing_is_contacted(tmp_path, monkeypatch, opener):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(citecheck.receipts, "load", lambda keys: None)
    (tmp_path / "lit").mkdir()
    c = real_client(tmp_path / "lit")
    monkeypatch.setattr(citecheck.lit, "client", lambda: c)
    pdf = "https://pdf.sciencedirectassets.com/1/a.pdf"
    note = tmp_path / "n.md"
    note.write_text(
        f'# x\n\n- "Operators ignored 41 of 60 alarms" (SOURCED, [Alarm fatigue]({pdf}), Doe 2019, §2).\n'
        '  against: "alarm fatigue replication" → none found\n'
    )
    _, problems, notes = citecheck.check_notes([note])
    assert any("no full text reachable" in p and "forbids automated access" in p for p in problems), problems
    assert any("not checked: " in n for n in notes) and opener.opened == []
