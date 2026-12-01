"""#850: arXiv ids from before April 2007 are archive/YYMMNNN (math-ph/0609050, Mezzadri's random-matrix paper a
downstream thesis cites), sometimes written with a subject class (math.PR/0601001) that arXiv's API does not find. `dev
lit` reads them as it reads a new id: get, refs, the full text (arXiv's HTML, then its PDF), the e-print, a PDF page,
and a pinned version. No network."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import arxivid, eprint, lit, pdfpage, receipts
from tests.test_citecheck_versions import Net, client, long_html
from tests.test_fulltext import PDF_LINES, pdf_bytes
from tests.test_lit_eprint import arxiv_api, paper
from tests.test_lit_pages import PDF, fake_pdftoppm, which
from tests.test_lit_reach import client as pdf_client

MEZZADRI = "math-ph/0609050"


@pytest.mark.parametrize(
    ("ident", "parts"),
    [
        (MEZZADRI, (MEZZADRI, MEZZADRI)),
        ("hep-th/9901001v2", ("hep-th/9901001v2", "hep-th/9901001")),
        ("arXiv:math-ph/0609050v1", ("math-ph/0609050v1", MEZZADRI)),
        ("math.PR/0601001", ("math/0601001", "math/0601001")),
        ("arXiv:math.PR/0601001v3", ("math/0601001v3", "math/0601001")),
        (" cond-mat.stat-mech/0501001 ", ("cond-mat/0501001", "cond-mat/0501001")),
        ("2607.00001v2", ("2607.00001v2", "2607.00001")),
    ],
)
def test_an_old_id_is_an_arxiv_id_its_subject_class_dropped(ident, parts):
    assert arxivid.arxiv_parts(ident) == parts


@pytest.mark.parametrize("ident", ["src/1234567", "math-ph/060905", "math-ph/06090501", "foo.PR/0601001", "math/"])
def test_a_path_or_a_malformed_old_id_is_not_an_arxiv_id(ident):
    assert arxivid.arxiv_parts(ident) is None


@given(
    st.sampled_from(arxivid.OLD_ARCHIVES.split("|")),
    st.sampled_from(["", ".PR", ".GT", ".AI", ".stat-mech"]),
    st.from_regex(r"\d{7}", fullmatch=True),
    st.sampled_from(["", "v1", "v12"]),
)
def test_every_old_archive_id_parses_to_its_archive_and_number(archive, subject, number, version):
    assert arxivid.arxiv_parts(f"{archive}{subject}/{number}{version}") == (
        f"{archive}/{number}{version}",
        f"{archive}/{number}",
    )


def test_get_asks_s2_and_arxiv_for_the_bare_old_id():
    urls = dict(lit.get_urls("math.PR/0601001v2"))
    assert urls["arxiv"] == "https://export.arxiv.org/api/query?id_list=math/0601001"
    assert urls["s2"].startswith("https://api.semanticscholar.org/graph/v1/paper/ARXIV:math/0601001?")
    assert lit.chase_target(f"arXiv:{MEZZADRI}v2") == f"10.48550/arXiv.{MEZZADRI}"


def test_an_old_arxiv_doi_is_its_id():
    assert arxivid.from_doi(f"10.48550/arXiv.{MEZZADRI}") == MEZZADRI
    assert arxivid.from_doi("10.48550/arxiv.math.PR/0601001") == "math/0601001"


def test_an_old_ids_full_text_is_arxivs_html_and_a_pinned_version_that_versions(tmp_path):
    net = Net(
        {
            f"https://arxiv.org/html/{MEZZADRI}v1": (200, long_html("first version words ")),
            f"https://arxiv.org/html/{MEZZADRI}": (200, long_html("current version words ")),
        }
    )
    c = client(tmp_path, net)
    v1, _ = c.full_text(f"{MEZZADRI}v1")
    now, _ = c.full_text(f"arXiv:{MEZZADRI}")
    assert v1 and "first version" in v1.whole() and v1.url == f"https://arxiv.org/html/{MEZZADRI}v1"
    assert now and "current version" in now.whole()


def test_an_old_id_without_arxiv_html_reads_its_pdf(tmp_path):
    pdf = "https://arxiv.org/pdf/math/0601001"
    net = Net({pdf: (200, pdf_bytes(PDF_LINES * 40))})
    ft, why = client(tmp_path, net).full_text("math.PR/0601001")
    assert ft and ft.url == pdf, why
    assert net.calls == ["https://arxiv.org/html/math/0601001", pdf]


def test_an_old_ids_eprint_is_fetched_by_its_canonical_id(tmp_path):
    assert eprint.arxiv_id(f"{MEZZADRI}v2") == f"{MEZZADRI}v2"
    assert eprint.arxiv_id("math.PR/0601001") == "math/0601001"
    assert eprint.arxiv_id(f"10.48550/arXiv.{MEZZADRI}") == MEZZADRI
    url = f"https://arxiv.org/e-print/{MEZZADRI}v2"
    net = Net({url: (200, paper())})
    c, asked = client(tmp_path, net), []
    c.get = arxiv_api(asked=asked)  # the main file's \\title is checked against arXiv's (#916)
    code, out = eprint.read(c, f"{MEZZADRI}v2")
    assert code == 0 and net.calls == [url] and asked == [eprint.META.format(f"{MEZZADRI}v2")], out


def test_an_old_ids_pdf_page_names_a_file_not_a_directory(tmp_path):
    ax = f"https://arxiv.org/pdf/{MEZZADRI}v2"
    c, calls = pdf_client(tmp_path / "lit", {ax: (200, PDF)})
    code, text = pdfpage.read(c, f"arXiv:{MEZZADRI}v2", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 0 and calls == [ax]
    assert "math-ph_0609050v2-p1.png" in text.splitlines()[0]


def test_a_receipt_keys_an_old_id_in_any_spelling_as_one_paper():
    spellings = ["math.PR/0601001v2", "arXiv:math/0601001", "10.48550/arXiv.math.PR/0601001", "math/0601001"]
    assert {receipts.key(s) for s in spellings} == {"math/0601001"}
    assert receipts.key("2607.00001v3") == "2607.00001"
