"""`dev lit read` reaches more open copies (#706): a short landing page's Highwire meta tags are followed once, Europe
PMC's JATS XML is tried before a PDF link, and a record with neither DOI nor arXiv id is matched by exact title to an
OpenAlex work that has one. No network: every answer is scripted here."""

import json

import pytest

from devkit import fulltext, lit, netsafe, oa
from tests.test_fulltext import pdf_bytes
from tests.test_lit import EPMC, OA, Clock, public

SECTION = "the operators ignored most alarms once the false alarm rate was high in every plant"
PAPER_LINES = ["1 Introduction", *[SECTION] * 70, "2 Results", "Operators ignored 41 of 60 alarms."]


def client(tmp_path, answers: dict, env: dict | None = None, resolve=public):
    """A Client answering from `answers` (URL prefix -> (status, str or bytes body), first matching prefix wins), its
    hosts resolved by `resolve`; returns (client, every URL asked, in order)."""
    calls: list[str] = []

    def answer_bytes(url: str, headers: dict) -> tuple[int, dict, bytes]:
        calls.append(url)
        status, body = next(((s, b) for p, (s, b) in answers.items() if url.startswith(p)), (404, b""))
        return status, {}, body if isinstance(body, bytes) else body.encode()

    def answer(url: str, headers: dict) -> tuple[int, dict, str]:
        status, hdrs, body = answer_bytes(url, headers)
        return status, hdrs, body.decode()

    clock = Clock()
    c = lit.Client(
        tmp_path, get=answer, get_bytes=answer_bytes, clock=clock, sleep=clock.sleep, env=env or {}, resolve=resolve
    )
    return c, calls


def record(doi: str = "", title: str = "Alarm fatigue in control rooms", oa_url: str = "", wid: str = "W5") -> str:
    """An OpenAlex work as `get` selects it: no abstract, so lookup() asks every source it may."""
    return json.dumps(
        {
            "id": f"https://openalex.org/{wid}",
            "doi": f"https://doi.org/{doi}" if doi else None,
            "title": title,
            "publication_year": 2019,
            "best_oa_location": {"pdf_url": None},
            "open_access": {"oa_url": oa_url or None},
        }
    )


# A DSpace 6 (XMLUI) item page: the thesis is a bitstream, the page itself holds the abstract and a file list.
DSPACE = """<!DOCTYPE html><html><head><title>Alarm fatigue in control rooms</title>
<meta name="DC.title" content="Alarm fatigue in control rooms">
<meta name="citation_title" content="Alarm fatigue in control rooms">
<meta name="citation_author" content="Example, Ada">
<meta name="citation_pdf_url" content="https://repository.example.edu/bitstream/handle/1234/5678/thesis.pdf?sequence=1&amp;isAllowed=y">
<meta name="citation_abstract_html_url" content="https://repository.example.edu/handle/1234/5678">
</head><body><div id="ds-main"><h1>Alarm fatigue in control rooms</h1>
<div class="item-summary-view-metadata"><h5>Abstract</h5><p>Operators stop trusting automation that raises false
alarms.</p><h5>Files in this item</h5><a href="/bitstream/handle/1234/5678/thesis.pdf">thesis.pdf (2.1Mb)</a></div>
</div></body></html>"""
DSPACE_PDF = "https://repository.example.edu/bitstream/handle/1234/5678/thesis.pdf?sequence=1&isAllowed=y"

# An OJS 3 article page: the PDF galley is a relative download link; an HTML galley is named too.
OJS = """<html lang="en"><head><meta charset="utf-8"><title>Alarm fatigue | Journal of Examples</title>
<meta name="generator" content="Open Journal Systems 3.3.0.13">
<meta name="citation_journal_title" content="Journal of Examples">
<meta name="citation_title" content="Alarm fatigue in control rooms">
<meta name="citation_abstract_html_url" content="https://journals.example.org/index.php/jx/article/view/123">
<meta name="citation_pdf_url" content="/index.php/jx/article/download/123/456">
<meta name="citation_fulltext_html_url" content="https://journals.example.org/index.php/jx/article/view/123/457">
</head><body><nav>Home About Current Archives</nav><article class="obj_article_details">
<h1 class="page_title">Alarm fatigue in control rooms</h1><section class="item abstract"><h2 class="label">Abstract</h2>
<p>Operators stop trusting automation that raises false alarms.</p></section></article></body></html>"""
OJS_PAGE = "https://journals.example.org/index.php/jx/article/view/123"


# ---- meta tags ----


def test_dspace_and_ojs_pages_name_their_full_text_pdf_first_resolved_and_unescaped():
    assert fulltext.meta_links(DSPACE, "https://repository.example.edu/handle/1234/5678") == [DSPACE_PDF]
    assert fulltext.meta_links(OJS, OJS_PAGE) == [
        "https://journals.example.org/index.php/jx/article/download/123/456",
        "https://journals.example.org/index.php/jx/article/view/123/457",
    ]


def test_a_page_naming_only_itself_or_nothing_has_no_link_and_at_most_three_are_kept():
    page = "https://x.org/a"
    assert fulltext.meta_links('<meta name="citation_pdf_url" content="https://x.org/a#top">', page) == []
    assert fulltext.meta_links('<meta name="citation_pdf_url" content="  ">', page) == []
    assert fulltext.meta_links('<meta name="description" content="https://x.org/b.pdf">', page) == []
    many = "".join(f'<META NAME="Citation_PDF_URL" CONTENT="https://x.org/{i}.pdf">' for i in range(5))
    assert fulltext.meta_links(many, page) == [f"https://x.org/{i}.pdf" for i in range(fulltext.MAX_META_LINKS)]


# ---- following a landing page once ----


def test_a_dspace_landing_page_is_followed_to_its_bitstream_pdf(tmp_path):
    handle = "https://repository.example.edu/handle/1234/5678"
    answers = {OA: (200, record("10.1000/d", oa_url=handle)), handle: (200, DSPACE),
               DSPACE_PDF: (200, pdf_bytes(PAPER_LINES))}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, why = c.full_text("10.1000/d")
    assert ft and why == "" and ft.kind == "pdf" and ft.url == DSPACE_PDF
    assert "41 of 60" in ft.locate("2")[1]
    assert calls.index(handle) < calls.index(DSPACE_PDF)


def test_an_ojs_article_page_is_followed_to_its_pdf_galley_then_its_html_galley(tmp_path):
    pdf, galley = "https://journals.example.org/index.php/jx/article/download/123/456", OJS_PAGE + "/457"
    paper = "<html><body><h2>1 Introduction</h2><p>" + (SECTION + " ") * 70 + "</p></body></html>"
    answers = {OA: (200, record("10.1000/j", oa_url=OJS_PAGE)), pdf: (403, ""), galley: (200, paper),
               OJS_PAGE: (200, OJS)}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, _ = c.full_text("10.1000/j")
    assert ft and ft.kind == "html" and ft.url == galley
    assert [u for u in calls if u.startswith("https://journals.")] == [OJS_PAGE, pdf, galley]


def test_a_followed_page_is_not_followed_again_and_every_step_is_named(tmp_path):
    hop1, hop2 = "https://repo.example.org/item/1", "https://repo.example.org/item/1/view"
    answers = {OA: (200, record("10.1000/h", oa_url=hop1)),
               hop2: (200, '<meta name="citation_pdf_url" content="https://repo.example.org/2.pdf"><p>Short.</p>'),
               hop1: (200, f'<meta name="citation_pdf_url" content="{hop2}"><p>Abstract only.</p>')}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, why = c.full_text("10.1000/h")
    assert ft is None and "https://repo.example.org/2.pdf" not in calls
    assert f"{hop1}: 2 words of text, not a full paper" in why and f"{hop2}: 1 words of text" in why


def test_a_followed_link_goes_through_the_netsafe_scheme_check_and_the_shared_buckets(tmp_path):
    page = "https://repo.example.org/item/2"
    meta = ('<meta name="citation_pdf_url" content="file:///etc/passwd">'
            '<meta name="citation_fulltext_html_url" content="https://www.ncbi.nlm.nih.gov/pmc/articles/PMC77">')  # fmt: skip
    xml = "<article><body><sec><title>Results</title><p>" + "word " * 1200 + "</p></sec></body></article>"
    answers = {OA: (200, record("10.1000/n", oa_url=page)), page: (200, meta), EPMC + "PMC77/fullTextXML": (200, xml)}
    c, calls = client(tmp_path, answers)
    asked: list[str] = []
    take = c.bucket.acquire
    c.bucket.acquire = lambda source, keyed=False: (asked.append(source), take(source, keyed))[1]
    ft, _ = c.full_text("10.1000/n")
    assert ft and ft.kind == "xml" and ft.url == EPMC + "PMC77/fullTextXML"
    assert not [u for u in calls if u.startswith("file:")]
    assert asked[-1] == "europepmc" and "fulltext" in asked  # the landing page, then Europe PMC's own bucket


def test_a_refused_scheme_from_a_meta_tag_is_named_never_fetched(tmp_path):
    page = "https://repo.example.org/item/3"
    answers = {OA: (200, record("10.1000/s", oa_url=page)),
               page: (200, '<meta name="citation_pdf_url" content="ftp://repo.example.org/3.pdf"><p>x</p>')}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, why = c.full_text("10.1000/s")
    assert ft is None and "ftp://repo.example.org/3.pdf: refused URL scheme 'ftp'" in why
    assert not [u for u in calls if u.startswith("ftp:")]


@pytest.mark.parametrize("target", ["http://127.0.0.1/3.pdf", "http://[::1]/3.pdf", "http://169.254.169.254/latest",
                                    "http://localhost:8080/3.pdf", "https://intranet.example.org/3.pdf",
                                    "http://%31%32%37.0.0.1/3.pdf", "http://[64:ff9b::a9fe:a9fe]/latest"])  # fmt: skip
def test_a_meta_tag_naming_a_private_host_is_named_never_fetched(tmp_path, target):
    """A landing page's citation_pdf_url is page content: one naming loopback, the LAN or a cloud metadata service
    (a literal address, localhost, or a name that resolves to one) is refused before any request (#746)."""
    page = "https://repo.example.org/item/7"
    answers = {OA: (200, record("10.1000/p", oa_url=page)), target: (200, b"%PDF-1.4"),
               page: (200, f'<meta name="citation_pdf_url" content="{target}"><p>Abstract only.</p>')}  # fmt: skip

    def resolve(host: str) -> list[str]:
        return ["10.0.0.5"] if host == "intranet.example.org" else public(host)

    c, calls = client(tmp_path, answers, resolve=resolve)
    ft, why = c.full_text("10.1000/p")
    assert ft is None and f"{target}: refused host (private address)" in why
    assert page in calls and target not in calls


def test_a_copy_whose_host_resolves_to_nothing_is_transient_not_a_cached_none(tmp_path):
    """netsafe refuses a name that resolves to nothing (fail closed), and the fetch does so as status 0. full_text
    counts that as transient, as it did a DNS failure before #746, so a host down in DNS today is asked again later."""
    page, gone = "https://repo.example.org/item/8", "https://gone.example.org/8.pdf"
    answers = {OA: (200, record("10.1000/g", oa_url=page)), gone: (0, netsafe.NO_ADDRESS),
               page: (200, f'<meta name="citation_pdf_url" content="{gone}"><p>Abstract only.</p>')}  # fmt: skip
    c, _ = client(tmp_path, answers, resolve=lambda host: [] if host == "gone.example.org" else public(host))
    with pytest.raises(lit.SourceError, match=f"{gone}: unreachable after 2 tries"):
        c.full_text("10.1000/g")
    assert not list((tmp_path / "fulltext").glob("*.json"))


@pytest.mark.parametrize("oa_url", ["http:/repo.example.org/7.pdf", "http:127.0.0.1/7.pdf", "https://[/7.pdf"])
def test_a_record_link_with_no_readable_host_is_named_unreadable_not_a_crash(tmp_path, oa_url):
    """An OpenAlex oa_url with no // (Request.host is None) or a broken bracket once raised AttributeError or
    ValueError out of full_text (#746 round 2): it is named, never fetched, and the reading goes on."""
    c, calls = client(tmp_path, {OA: (200, record("10.1000/u", oa_url=oa_url))})
    ft, why = c.full_text("10.1000/u")
    assert ft is None and f"{oa_url}: refused host (unreadable)" in why and oa_url not in calls


def test_a_meta_tag_with_a_broken_authority_is_named_unreadable_not_a_crash(tmp_path):
    """meta_links resolves a tag against its page with urljoin, which raised ValueError on https://[/x.pdf and so
    crashed full_text on page content (#746 round 2): the link is kept as written and refused by name."""
    page, broken = "https://repo.example.org/item/9", "https://[/9.pdf"
    answers = {OA: (200, record("10.1000/m", oa_url=page)),
               page: (200, f'<meta name="citation_pdf_url" content="{broken}"><p>Abstract only.</p>')}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, why = c.full_text("10.1000/m")
    assert ft is None and f"{broken}: refused host (unreadable)" in why and broken not in calls


def test_a_broken_pdf_behind_a_landing_page_is_named_unreadable(tmp_path):
    page, pdf = "https://repo.example.org/item/5", "https://repo.example.org/5.pdf"
    answers = {OA: (200, record("10.1000/b", oa_url=page)), pdf: (200, b"%PDF-1.4 broken"),
               page: (200, f'<meta name="citation_pdf_url" content="{pdf}"><p>Abstract only.</p>')}  # fmt: skip
    c, _ = client(tmp_path, answers)
    ft, why = c.full_text("10.1000/b")
    assert ft is None and f"{pdf}: unreadable PDF (broken" in why


def test_a_full_paper_page_is_read_as_is_its_meta_tags_not_followed(tmp_path):
    page = "https://journal.example.org/a/1"
    body = '<meta name="citation_pdf_url" content="https://journal.example.org/a/1.pdf"><p>' + "word " * 1200 + "</p>"
    c, calls = client(tmp_path, {OA: (200, record("10.1000/f", oa_url=page)), page: (200, body)})
    ft, _ = c.full_text("10.1000/f")
    assert ft and ft.url == page and "https://journal.example.org/a/1.pdf" not in calls


# ---- Europe PMC before a PDF link ----


def test_a_doi_with_a_pmc_copy_reads_europe_pmcs_jats_before_the_records_pdf(tmp_path):
    """Regression (#706, measured 2026-11-30): 0 of 23 medicine papers read as JATS, because the record's PDF link was
    tried, and read as prose, before Europe PMC was asked."""
    pdf = "https://journal.example.org/a/2.pdf"
    epmc = {"resultList": {"result": [{"title": "T", "doi": "10.1000/m", "pmcid": "PMC42", "isOpenAccess": "Y"}]}}
    xml = "<article><body><sec><title>Results</title><p>" + "word " * 1200 + "</p></sec></body></article>"
    answers = {OA: (200, record("10.1000/m", oa_url=pdf)), EPMC + "search": (200, json.dumps(epmc)),
               EPMC + "PMC42/fullTextXML": (200, xml), pdf: (200, pdf_bytes(PAPER_LINES))}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, _ = c.full_text("10.1000/m")
    assert ft and ft.kind == "xml" and pdf not in calls


def test_without_a_pmc_copy_the_records_link_is_read_next(tmp_path):
    pdf = "https://journal.example.org/a/3.pdf"
    answers = {OA: (200, record("10.1000/p", oa_url=pdf)), EPMC + "search": (200, '{"resultList": {"result": []}}'),
               pdf: (200, pdf_bytes(PAPER_LINES))}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, _ = c.full_text("10.1000/p")
    assert ft and ft.url == pdf
    assert next(u for u in calls if u.startswith(EPMC)).startswith(EPMC + "search") and calls[-1] == pdf


# ---- a record without DOI or arXiv id ----

TITLE_SEARCH = OA + "works?search.title="


def test_a_record_without_doi_or_arxiv_id_takes_the_ids_of_an_openalex_work_of_exactly_its_title(tmp_path):
    other = json.loads(record("10.1000/other", title="Alarm fatigue in control rooms revisited", wid="W8"))
    twin = json.loads(record("10.48550/arXiv.2601.00001", title="Alarm Fatigue in Control Rooms.", wid="W9"))
    found = json.dumps({"results": [json.loads(record()), other, twin]})
    html = "<html><body><h2>1 Introduction</h2><p>" + (SECTION + " ") * 70 + "</p></body></html>"
    answers = {TITLE_SEARCH: (200, found), OA + "works/W5": (200, record()),
               "https://arxiv.org/html/2601.00001": (200, html)}  # fmt: skip
    c, calls = client(tmp_path, answers)
    ft, _ = c.full_text("W5")
    assert ft and ft.url == "https://arxiv.org/html/2601.00001"
    (search,) = [u for u in calls if u.startswith(TITLE_SEARCH)]
    assert search.startswith(TITLE_SEARCH + "%22Alarm%20fatigue%20in%20control%20rooms%22&")


def test_no_work_of_exactly_that_title_leaves_the_record_as_it_was(tmp_path):
    other = json.loads(record("10.1000/other", title="Alarm fatigue in control rooms revisited", wid="W8"))
    answers = {TITLE_SEARCH: (200, json.dumps({"results": [other]})), OA + "works/W5": (200, record())}
    c, calls = client(tmp_path, answers)
    assert c.full_text("W5") == (None, "no open-access copy")
    assert not [u for u in calls if "10.1000" in u]


@pytest.mark.parametrize(("answer", "why"), [((503, ""), "HTTP 503"), ((200, "<html>"), "unreadable answer")])
def test_a_title_search_that_did_not_answer_is_retried_later_not_cached_as_none(tmp_path, answer, why):
    c, _ = client(tmp_path, {TITLE_SEARCH: answer, OA + "works/W5": (200, record())})
    with pytest.raises(lit.SourceError, match=f"openalex: .*{why}"):
        c.full_text("W5")
    assert not list((tmp_path / "fulltext").glob("*.json"))


def test_a_record_with_a_doi_is_never_searched_by_title(tmp_path):
    c, calls = client(tmp_path, {OA: (200, record("10.1000/k"))})
    c.full_text("10.1000/k")
    assert not [u for u in calls if u.startswith(TITLE_SEARCH)]


def test_a_ligature_in_one_title_still_matches():
    a, b = (
        lit.Paper("A Replication of the Ego-Depletion Eﬀect", 2023),
        lit.Paper("A replication of the ego-depletion effect", 2023),
    )
    assert lit._same_title(a, b)


# ---- the cache ----


def test_a_none_cached_by_an_older_reader_is_read_again(tmp_path, monkeypatch):
    page = "https://repo.example.org/item/4"
    c, _ = client(tmp_path, {OA: (200, record("10.1000/r", oa_url=page)), page: (200, "<p>Abstract only.</p>")})
    assert c.full_text("10.1000/r")[0] is None
    again, calls = client(tmp_path, {OA: (200, record("10.1000/r", oa_url=page)), page: (200, DSPACE),
                                     DSPACE_PDF: (200, pdf_bytes(PAPER_LINES))})  # fmt: skip
    assert again.full_text("10.1000/r")[0] is None and not calls  # same reader: the cached 'none' holds
    monkeypatch.setattr(oa, "READER", oa.READER + 1)
    ft, _ = again.full_text("10.1000/r")
    assert ft and ft.url == DSPACE_PDF
