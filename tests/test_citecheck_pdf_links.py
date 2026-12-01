"""#857: a SOURCED claim citing a direct PDF link (a proceedings PDF, an NSF PAR copy, an author's page) is a paper
claim: `dev lit read <url>` and cite-check fetch the PDF through netsafe and the shared 'fulltext' bucket, parse it in
fulltext's PDF subprocess, and check the quote in its approximate sections, as for an arXiv PDF. A host whose terms
forbid automated access (tdm-compliance.md section 8) is never fetched; a refusal is unreachable, never retried
(oa.blocked, #872). No network: every answer is scripted here."""

import urllib.error
import urllib.request
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import citecheck, lit, oa
from tests.test_fulltext import pdf_bytes
from tests.test_lit import OA
from tests.test_lit_reach import PAPER_LINES, SECTION, client, record
from tests.test_lit_refused import buckets

NEURIPS = "https://proceedings.neurips.cc/paper_files/paper/2019/file/0123456789abcdef-Paper.pdf"
PAR = "https://par.nsf.gov/servlets/purl/10273428"
AUTHOR = "https://people.example.edu/~someone/pubs/paper2011.pdf"
PDF = pdf_bytes(PAPER_LINES)


# ---- dev lit read <url> ----


@pytest.mark.parametrize("url", [NEURIPS, PAR, AUTHOR])
def test_a_pdf_link_is_read_through_the_fulltext_bucket_without_asking_any_index(tmp_path, url):
    c, calls = client(tmp_path, {url: (200, PDF)})
    asked = buckets(c)
    ft, why = c.full_text(url)
    assert ft is not None and why == "" and ft.kind == "pdf" and ft.url == url
    assert calls == [url] and asked == ["fulltext"]  # no OpenAlex, S2 or locator call: the link is the copy
    assert c.full_text(url)[0] is not None and calls == [url]  # cached


def test_dev_lit_read_prints_a_pdf_links_outline_and_a_section(tmp_path):
    c, _ = client(tmp_path, {AUTHOR: (200, PDF)})
    code, out = lit.read(c, AUTHOR)
    assert code == 0 and "1 Introduction" in out and "2 Results" in out
    code, out = lit.read(c, AUTHOR, "2")
    assert code == 0 and "Operators ignored 41 of 60 alarms." in out


@pytest.mark.parametrize("code", [401, 403, 451, 202])
def test_a_refused_pdf_link_is_unreachable_never_retried_and_blocked_for_ci(tmp_path, code):
    c, calls = client(tmp_path, {AUTHOR: (code, b"")})
    ft, why = c.full_text(AUTHOR)
    assert ft is None and calls == [AUTHOR]
    assert oa.blocked(why) == [f"people.example.edu HTTP {code}"]  # the runner's address, not the paper (#867)
    code_, out = lit.read(c, AUTHOR)
    assert code_ == 1 and oa.CONTACT_ENV not in out  # no locator was asked, so no key is missing


@pytest.mark.parametrize(
    "url",
    [
        "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/x.1",
        "https://www.sciencedirect.com/science/article/pii/S0000000000000000/pdfft",
        "https://pdf.sciencedirectassets.com/1/a.pdf",
        "https://papers.ssrn.com/sol3/Delivery.cfm/x.pdf",
        "https://dl.acm.org/doi/pdf/10.1145/2025113.2025139",
        "https://www.tandfonline.com/doi/pdf/10.1080/x",
    ],
)
def test_a_host_whose_terms_forbid_automated_access_is_never_fetched(tmp_path, url):
    c, calls = client(tmp_path, {url: (200, PDF)})
    ft, why = c.full_text(url)
    assert ft is None and calls == [] and "terms" in why and "tdm-compliance.md" in why
    assert oa.blocked(why) == []  # the same from any machine: a definite answer


def test_a_forbidden_host_named_by_a_dois_record_is_never_fetched_either(tmp_path):
    wiley = "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/x.1"
    c, calls = client(tmp_path, {OA: (200, record("10.1002/x.1", oa_url=wiley)), wiley: (200, PDF)})
    ft, why = c.full_text("10.1002/x.1")
    assert ft is None and wiley not in calls and "onlinelibrary.wiley.com" in why


@pytest.mark.parametrize("host", ["wiley.com.example.org", "notwiley.com", "example.org"])
def test_only_the_listed_hosts_and_their_subdomains_are_refused(host):
    assert oa.forbidden(f"https://{host}/a.pdf") is None
    assert oa.forbidden("https://WWW.Wiley.COM/a.pdf") is not None


LABEL = st.from_regex(r"[a-z0-9]([a-z0-9-]{0,10}[a-z0-9])?", fullmatch=True)


@given(LABEL, st.sampled_from(oa.NO_AUTOMATED))
def test_a_listed_host_is_refused_under_any_subdomain_and_never_as_a_prefix_of_another(label, host):
    assert oa.forbidden(f"https://{label}.{host}/a.pdf") is not None
    assert oa.forbidden(f"https://{host}.{label}.example/a.pdf") is None
    assert oa.forbidden(f"https://{label}{host}/a.pdf") is None


def test_a_pdf_link_on_a_private_host_is_refused_by_netsafe(tmp_path):
    url = "https://intranet.example.org/a.pdf"
    c, calls = client(tmp_path, {url: (200, PDF)}, resolve=lambda host: ["10.0.0.5"])
    ft, why = c.full_text(url)
    assert ft is None and calls == [] and "private" in why


def test_a_landing_page_link_is_followed_once_to_the_pdf_its_meta_tags_name(tmp_path):
    page = "https://par.nsf.gov/biblio/10273428"
    html = f'<html><head><meta name="citation_pdf_url" content="{PAR}"></head><body><p>An abstract.</p></body></html>'
    c, calls = client(tmp_path, {page: (200, html), PAR: (200, PDF)})
    ft, why = c.full_text(page)
    assert ft is not None and ft.url == PAR and calls == [page, PAR], why


def test_an_oversized_pdf_is_refused_unparsed(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck.fulltext, "PDF_MAX_BYTES", 100)
    c, _ = client(tmp_path, {AUTHOR: (200, PDF)})
    ft, why = c.full_text(AUTHOR)
    assert ft is None and "unreadable PDF" in why


# ---- which links cite-check reads as a paper ----


def claims(text: str) -> list[citecheck.Claim]:
    return citecheck.claims(Path("n.md"), text)


@pytest.mark.parametrize("url", [NEURIPS, PAR, AUTHOR, AUTHOR.upper().replace("HTTPS", "https")])
def test_a_sourced_citation_of_a_pdf_link_is_a_paper_claim(url):
    found = claims(f'- "{SECTION}" (SOURCED, [Alarm fatigue]({url}), Doe 2019, §1).\n')
    assert [(c.ident, c.url, c.locator, c.quote) for c in found] == [(url, url, "§1", SECTION)]


@pytest.mark.parametrize(
    "url", ["https://example.org/about", "https://example.org/a.pdf.html", "https://par.nsf.gov/biblio/10273428"]
)
def test_a_link_that_is_not_a_pdf_stays_a_page_claim(url):
    text = f'- "{SECTION}" (SOURCED, [Alarm fatigue]({url}), Doe 2019).\n'
    assert claims(text) == [] and [c.url for c in citecheck.claims(Path("n.md"), text, pages=True)] == [url]


def test_a_pdf_copy_beside_the_papers_doi_is_where_it_was_read_not_a_second_claim():
    """The notes' convention: '(SOURCED, [T](doi), ..., §9, `abstract-only`; read in the [authors' PDF](url))'."""
    text = (
        f'- "{SECTION}" (SOURCED, [Alarm fatigue](https://doi.org/10.1000/x), Doe 2019, §9, `abstract-only`; '
        f"read in full in the [authors' PDF]({AUTHOR})).\n"
    )
    assert [c.ident for c in claims(text)] == ["10.1000/x"]
    assert citecheck.claims(Path("n.md"), text, pages=True) == []


def test_an_unlabelled_pdf_link_beside_a_number_is_not_flagged_as_an_unlabelled_paper():
    """#725's rule stays on arXiv and DOI links: a PDF link with no label may be any document."""
    text = f"Operators ignored 41 of 60 alarms ([Doe 2019]({AUTHOR})).\n"
    assert citecheck.unlabelled(Path("n.md"), text) == []


# ---- cite-check end to end ----


def note(tmp_path: Path, quote: str, locator: str, url: str = AUTHOR) -> Path:
    path = tmp_path / "n.md"
    path.write_text(
        f'# x\n\n- Most alarms were ignored: "{quote}" (SOURCED, [Alarm fatigue]({url}), Doe 2019, {locator}).\n'
        '  against: "alarm fatigue replication" → none found\n'
    )
    return path


def run_default(tmp_path, monkeypatch, path: Path, answers: dict, lenient: bool = False):
    """check_notes over the production path: texts left default, so the PDF comes from lit.client()'s full_text."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "_check_one", lambda url: {"ok": True})  # the link checks are not under test
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(citecheck.receipts, "load", lambda keys: None)
    c, calls = client(tmp_path / "lit", answers)
    monkeypatch.setattr(citecheck.lit, "client", lambda: c)
    _, problems, notes = citecheck.check_notes([path], offline_ok=lenient)
    return problems, notes, calls


def test_cite_check_passes_a_quote_in_the_cited_section_of_a_pdf_link(tmp_path, monkeypatch):
    (tmp_path / "lit").mkdir()
    path = note(tmp_path, "Operators ignored 41 of 60 alarms", "§2")
    problems, notes, calls = run_default(tmp_path, monkeypatch, path, {AUTHOR: (200, PDF)})
    assert problems == [], problems
    assert calls == [AUTHOR]
    assert any("1 in full text" in n for n in notes)


def test_cite_check_fails_a_quote_the_pdf_does_not_hold(tmp_path, monkeypatch):
    (tmp_path / "lit").mkdir()
    path = note(tmp_path, "Operators ignored 59 of 60 alarms", "§2")
    problems, _, _ = run_default(tmp_path, monkeypatch, path, {AUTHOR: (200, PDF)})
    assert any("quote not found in the full text" in p and AUTHOR in p for p in problems), problems


def test_cite_check_treats_pdf_sections_as_approximate(tmp_path, monkeypatch):
    (tmp_path / "lit").mkdir()
    path = note(tmp_path, "Operators ignored 41 of 60 alarms", "§1")
    problems, notes, _ = run_default(tmp_path, monkeypatch, path, {AUTHOR: (200, PDF)})
    assert problems == [] and any("PDF section bounds are approximate" in n for n in notes), notes


def test_cite_check_under_ci_notes_a_refused_pdf_link_as_unreachable(tmp_path, monkeypatch):
    (tmp_path / "lit").mkdir()
    path = note(tmp_path, "Operators ignored 41 of 60 alarms", "§2")
    problems, notes, _ = run_default(tmp_path, monkeypatch, path, {AUTHOR: (403, b"")}, lenient=True)
    assert problems == [] and any("not readable from this machine" in n for n in notes), notes


def test_cite_check_never_fetches_a_pdf_link_on_a_forbidden_host(tmp_path, monkeypatch):
    (tmp_path / "lit").mkdir()
    pdf = "https://pdf.sciencedirectassets.com/1/a.pdf"
    path = note(tmp_path, "Operators ignored 41 of 60 alarms", "§2", pdf)
    problems, _, calls = run_default(tmp_path, monkeypatch, path, {pdf: (200, PDF)})
    assert pdf not in calls and any("terms" in p for p in problems), problems


def test_a_page_on_a_forbidden_host_is_never_fetched_either(tmp_path):
    """The docs-page path (#703) honours the same list: a found bug, the page path fetched any host."""
    wiley = "https://onlinelibrary.wiley.com/doi/full/10.1002/x.1"
    c, calls = client(tmp_path, {wiley: (200, "<p>words</p>")})
    ft, why = citecheck.page_text(c, wiley)
    assert ft is None and calls == [] and "terms" in why


# ---- a PDF that is no paper: the `not-a-paper` tag ----

LICENCE = "https://library.example.edu/licences/open-licence-2026.pdf"
TERMS = ["Licence Agreement", "Authorized Users may use the Licensed Materials for text and data mining."]


def test_a_tagged_pdf_link_is_a_document_checked_like_a_page_not_a_paper():
    text = (
        f'- "Authorized Users may use the Licensed Materials" (SOURCED, [Licence]({LICENCE}), 2026, `not-a-paper`).\n'
    )
    assert claims(text) == []
    assert [c.url for c in citecheck.claims(Path("n.md"), text, pages=True)] == [LICENCE]


@pytest.mark.parametrize("paper", ["https://doi.org/10.1000/x", "https://arxiv.org/abs/2101.09077v1"])
@pytest.mark.parametrize("tail", ["`not-a-paper`", f"[copy]({AUTHOR}), `not-a-paper`"])
def test_the_tag_on_a_citation_naming_a_doi_or_arxiv_id_is_refused(tmp_path, monkeypatch, paper, tail):
    """The tag cannot let a paper skip the paper rules, on its own part of the citation or on a PDF copy beside it."""
    (tmp_path / "lit").mkdir()
    path = tmp_path / "n.md"
    path.write_text(f'# x\n\n- "Operators ignored 41 of 60 alarms" (SOURCED, [T]({paper}), Doe 2019, §2; {tail}).\n')
    assert citecheck.claims(path, path.read_text(), pages=True) == []  # never a document claim
    problems, _, _ = run_default(tmp_path, monkeypatch, path, {})
    assert any("drop the tag" in p for p in problems), problems


def document_note(tmp_path: Path, quote: str) -> Path:
    path = tmp_path / "n.md"
    path.write_text(f'# x\n\n- Mining is allowed: "{quote}" (SOURCED, [Licence]({LICENCE}), 2026, `not-a-paper`).\n')
    return path


def test_a_document_quote_needs_no_locator_or_against_line_and_is_checked_in_the_pdf(tmp_path, monkeypatch):
    (tmp_path / "lit").mkdir()
    path = document_note(tmp_path, "Authorized Users may use the Licensed Materials for text and data mining")
    problems, notes, calls = run_default(tmp_path, monkeypatch, path, {LICENCE: (200, pdf_bytes(TERMS))})
    assert problems == [] and calls == [LICENCE], (problems, notes)
    path = document_note(tmp_path, "Authorized Users may never use the Licensed Materials for mining")
    problems, _, calls = run_default(tmp_path, monkeypatch, path, {LICENCE: (200, pdf_bytes(TERMS))})
    assert any("quote not in the page" in p for p in problems), problems
    assert calls == []  # cached: a short document is still a document


def test_a_refused_document_is_a_note_and_one_on_a_forbidden_host_is_never_fetched(tmp_path, monkeypatch):
    (tmp_path / "lit").mkdir()
    path = document_note(tmp_path, "Authorized Users may use the Licensed Materials for text and data mining")
    problems, notes, _ = run_default(tmp_path, monkeypatch, path, {LICENCE: (403, b"")})
    assert problems == [] and any("could not be read" in n and "HTTP 403" in n for n in notes), notes
    c, calls = client(tmp_path / "w", {})
    ft, why = citecheck.page_text(c, "https://www.sciencedirect.com/x/terms.pdf")
    assert ft is None and calls == [] and "terms forbid" in why


# ---- a redirect hop to a forbidden host ----


@pytest.mark.parametrize("target", ["https://onlinelibrary.wiley.com/doi/pdf/1", "https://dl.acm.org/doi/pdf/1"])
def test_a_redirect_to_a_forbidden_host_is_answered_451_and_never_followed(target):
    handler = lit.KeepKeysOnHost(resolve=lambda host: ["93.184.216.34"])
    req = urllib.request.Request("https://people.example.edu/a.pdf")
    with pytest.raises(urllib.error.HTTPError) as err:
        handler.redirect_request(req, None, 302, "Found", {}, target)
    assert err.value.code == 451 and "terms forbid" in str(err.value.reason)
    allowed = handler.redirect_request(req, None, 302, "Found", {}, "https://people.example.edu/b.pdf")
    assert allowed is not None and allowed.full_url == "https://people.example.edu/b.pdf"
