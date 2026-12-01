"""An open-access copy is the DOI's paper only when its title block prints the record's title or the DOI (#908).

CORE gives a DOI to the repository records of papers that cite it: for 10.1137/1.9781611970777 (Boyd et al., the LMI
book) four of its five works were Kybernetika papers (VERIFIED live 2026-12-01), and `dev lit read` served the first;
for 10.1214/aoms/1177703550 (James 1964) it served a DML-CZ paper of 1995 (in a project's lit cache, 2026-12-01).
No network but the live test: every answer is scripted here."""

import hashlib
import json
import os
import string

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from devkit import fulltext, lit, oa
from tests.test_fulltext import pdf_bytes
from tests.test_lit import OA
from tests.test_lit_reach import client as reach_client

BOOK = "Linear Matrix Inequalities in System and Control Theory"
BOOK_DOI = "10.1137/1.9781611970777"
CORE = "https://api.core.ac.uk/v3/"
BODY = "the leader sends its state to the agents at sampling instants and the followers update " * 90
KYBERNETIKA = (
    "Kybernetika\nZhengxin Wang; Yuanzhen Feng; Cong Zheng; Yanling Lu; Lijun Pan\nAsynchronous sampling-based "
    "leader- following consensus in second-order\nmulti-agent systems\nKybernetika, Vol. 54 (2018), No. 1, 61-78\n"
    "1. INTRODUCTION\n" + BODY + "\nREFERENCES\n[1] S. Boyd, L. El Ghaoui, E. Feron and V. Balakrishnan: " + BOOK
)
EGO = "A Multilab Preregistered Replication of the Ego-Depletion Effect"
JAMES = "Distributions of Matrix Variates and Latent Roots Derived from Normal Samples"
JAMES_DOI = "10.1214/aoms/1177703550"
OKTABA = (  # the copy CORE served for James 1964: the paper that cites it
    "Applications of Mathematics\nWiktor Oktaba\nDensities of determinant ratios, their moments and some simultaneous"
    "\nconfidence intervals in the multivariate Gauss-Markoff model\nApplications of Mathematics, Vol. 40 (1995), No. 1,"
    " 47-54\nPersistent URL: http://dml.cz/dmlcz/134277\n1. INTRODUCTION\n"
    + BODY
    + "\nREFERENCES\n[1] A. T. James: "
    + JAMES
    + ". Ann. Math. Statist. 35 (1964), 475-501."
)
KYBERNETIKA_PDF = pdf_bytes(list[str](KYBERNETIKA.splitlines()))
BOOK_TEXT = "LINEAR MATRIX\nINEQUALITIES IN\nSYSTEM AND\nCONTROL THEORY\nStephen Boyd\n1 Introduction\n" + BODY


def record(doi: str = BOOK_DOI, title: str = BOOK, authors: tuple[str, ...] = ("Stephen Boyd",)) -> str:
    return json.dumps({"id": "https://openalex.org/W1", "doi": f"https://doi.org/{doi}", "title": title,
                       "authorships": [{"author": {"display_name": a}} for a in authors],
                       "abstract_inverted_index": {"Short.": [0]}})  # fmt: skip


def work(title: str, text: str = "", url: str = "") -> dict:
    return {"id": len(title), "title": title, "doi": BOOK_DOI, "fullText": text, "downloadUrl": url}


def client(tmp_path, answers: dict, env: dict | None = None) -> tuple[lit.Client, list[str]]:
    """test_lit_reach's scripted client, keyed for CORE unless `env` says otherwise."""
    return reach_client(tmp_path, answers, {oa.CORE_KEY_ENV: "fake-core"} if env is None else env)


def text(s: str, url: str = "https://x.org/a.pdf") -> fulltext.FullText:
    return fulltext.from_text(s, url)


# ---- the check ----


def test_a_copy_of_another_paper_is_not_the_dois_even_when_it_cites_it():
    assert not oa.names_paper(text(KYBERNETIKA), BOOK, BOOK_DOI)
    assert oa.names_paper(text(BOOK_TEXT), BOOK, BOOK_DOI)


@pytest.mark.parametrize(
    ("title", "page"),
    [
        (BOOK, "linear matrix inequalities in system and control theory"),  # case
        (
            "Collaborative large language models for automated data extraction in living systematic reviews",
            "1\nTitle: Collaborative Large Language Models for Automated Data Extraction in Living Systematic\nReviews",
        ),  # a preprint's label (medRxiv 2024.09.20.24314108, measured in a lit cache 2026-12-01)
        (
            "Asynchronous sampling-based leader-following consensus",
            "Asynchronous sampling-based leader- following\nconsensus",
        ),
        ("Hyperbolic dynamics and the brain", "Hyper-\nbolic dynamics and the brain"),
        ("Stability of the <i>L</i><sub>2</sub> gain", "Stability of the L2 gain"),  # markup in the record
        ("Schrödinger operators with magnetic fields", "Schrödinger operators with magnetic fields"),  # NFD
        (
            "Artificial Intelligence–Assisted Data Extraction With a Large Language Model: A Study Within Reviews",
            "AI-Assisted Data Extraction with a Large Language Model: A Study Within Reviews",
        ),  # a preprint's own wording (medRxiv 10.1101/2025.03.20.25324350, measured in the lit cache 2026-12-01)
    ],
)
def test_a_title_page_that_differs_in_case_subtitle_or_line_breaks_is_the_paper(title, page):
    assert oa.names_paper(text(page + "\n1 Introduction\n" + BODY), title, "")


@pytest.mark.parametrize(
    ("title", "page"),
    [
        (r"On the $\mathcal{H}_\infty$ control of $L_2$ systems", "On the H∞ control of L2 systems"),
        (r"The $\alpha$-stable processes", "The α-stable processes"),
        (r"Bounds on $\Gamma$ and $\varepsilon$-nets", "Bounds on Γ and ε-nets"),
        (r"An $O(n \log n)$ sorting network for all inputs", "An O(n log n) sorting network for all inputs"),
        (r"$\ell_1$-regularized least squares problems", "ℓ1-regularized least squares problems"),
        (r"The $\sin$ transform of $\max$ statistics", "The sin transform of max statistics"),
        ("Signals &amp; Systems in Practice", "Signals and Systems in Practice"),  # review round 2: & is 'and'
        ("Stochastic processes and filtering theory", "Stochastic Processes & Filtering Theory"),
    ],
)
def test_a_record_title_in_tex_is_read_as_the_page_prints_it(title, page):
    """Review round 1 of #908: the macro names (mathcal, infty, alpha) were read as title words."""
    assert oa.names_paper(text(page + "\n1 Introduction\n" + BODY), title, "")


@pytest.mark.parametrize(
    ("title", "page"),
    [
        ("Deep learning", "Robot grasping\nWe use deep learning."),  # a short title in a sentence
        (
            "State of the Art: Reproducibility in Artificial Intelligence",
            "Proof checking\nThe state of the art in proof checking.",
        ),
        (
            "Distributed consensus in multi-agent systems",
            "Event-triggered distributed consensus in second-order multi-agent systems",
        ),
        (BOOK, "Consensus\nAs in Linear Matrix Inequalities in System and Control Theory, we"),  # quoted in prose
        ("Deep Learning: A Survey of Methods", "Deep Learning for Robots"),
        (EGO, "A Multilab Replication of the Ego\nDepletion Effect"),  # one word fewer: another paper (2021)
    ],
)
def test_a_citing_or_other_papers_title_block_is_not_the_records(title, page):
    """Review round 1 of #908: each of these passed when the title was searched in the first 2,000 words."""
    assert not oa.names_paper(text(page + "\n1 Introduction\n" + BODY), title, "")


@pytest.mark.parametrize(
    ("title", "page"),
    [
        ("Numerical Recipes in C: The Art of Scientific Computing", "NUMERICAL\nRECIPES IN C\nSecond Edition"),
        ("Robust Control Design", "Robust Control Design: An Optimal Control Approach"),  # the record lacks it
        ("Robust Control Design", "ROBUST CONTROL DESIGN:\nAN OPTIMAL CONTROL APPROACH"),  # over two lines
    ],
)
def test_a_main_title_alone_is_the_paper_only_beside_an_author_of_the_record(title, page):
    """A book's title page may set the subtitle apart or leave it out, and a record may lack the one it prints; but
    'State of the Art' or 'Perovskite solar cells' alone heads other papers too (review round 1 of #908)."""
    assert oa.names_paper(text(page + "\nW. H. Press\n1 Introduction\n" + BODY), title, "", ["William H. Press"])
    assert not oa.names_paper(text(page + "\nA. Other\n1 Introduction\n" + BODY), title, "", ["William H. Press"])


def test_a_commentary_or_reply_titled_after_the_paper_is_not_it():
    for page in (f"Commentary: {EGO}", f"{EGO}: A Reply"):
        assert not oa.names_paper(text(page + "\n1 Introduction\n" + BODY), EGO, "")
    # a Frontiers general commentary, as a lit cache held it (review round 1 of #908): its reviewer is an author of
    # the paper it comments on, and its citation line wraps the paper's title after a dropped 'A'
    frontiers = ("GENERAL COMMENTARY\nReviewed by:\nNikos Chatzisarantis,\nCitation:\nDang J (2016) Commentary: A\n"
                 "Multilab Preregistered Replication of\nthe Ego-Depletion Effect.\nCommentary: A Multilab\n"
                 "Preregistered Replication of the\nEgo-Depletion Effect\nJunhua Dang *\nKeywords: ego depletion\n")  # fmt: skip
    assert not oa.names_paper(text(frontiers + BODY), EGO, "", ["Martin S. Hagger", "Nikos Chatzisarantis"])


L = BOOK
BOYD = ("Stephen Boyd", "Laurent El Ghaoui")
HE = "Deep residual learning for image recognition"


@pytest.mark.parametrize(
    ("title", "authors", "page"),
    [
        (L, BOYD, f"Book Reviews\n{L}.\nBy Stephen Boyd, Laurent El Ghaoui. SIAM, 1994.\nReviewed by J. Doe"),
        (L, (), f"Book review\n{L}\nReviewer: A. Smith"),
        (
            "Attention is all you need",
            ("Ashish Vaswani",),
            "GENERAL COMMENTARY\nCommentary:\nAttention is all you need\nJane Roe",
        ),
        (HE, ("Kaiming He",), f"Correction to:\n{HE}\nKaiming He"),
        (HE, ("Kaiming He",), f"Comment on\n{HE}\nby K. He et al.\nJohn Critic"),
        (HE, ("Kaiming He",), f"Erratum to\n{HE}\nKaiming He"),
        (
            "Distributed consensus in multi-agent systems",
            (),
            "Distributed consensus in multi-agent systems\nwith time-varying delays\nJ. Doe",
        ),
        (
            "Distributed consensus in multi-agent systems",
            (),
            "Distributed consensus in multi-agent systems:\nA Survey\nJ. Doe",
        ),
    ],
)
def test_a_copy_about_the_paper_or_titled_longer_is_not_the_paper(title, authors, page):
    """Review round 2 of #908: a review, commentary, correction or comment prints the paper's title as lines of their
    own, and a longer title wraps right after it; the copy's own title must be the record's, not hold it."""
    assert not oa.names_paper(text(page + "\n1 Introduction\n" + BODY), title, "", authors)


@pytest.mark.parametrize(
    "title",
    [
        "A Review of Deep Learning Methods for Robots",
        "Commentary: A Multilab Preregistered Replication",
        "Reply to Smith",
    ],
)
def test_a_record_titled_as_a_review_or_reply_is_its_own_copy(title):
    assert oa.names_paper(text(f"{title}\nJ. Doe\n1 Introduction\n" + BODY), title, "", ["J. Doe"])


def test_a_contents_page_listing_the_title_among_others_is_not_the_paper():
    """Review round 2 of #908: a lit cache held an AMS Mathematics of Computation contents page for Bareiss 1968
    (10.1090/s0025-5718-1968-0226829-0); a page listing other titles first is never the record's copy."""
    bareiss = "Sylvester's identity and multistep integer-preserving Gaussian elimination"
    page = ("<html><body><h1>Digital content for Mathematics of Computation</h1><p>Contents of Volume 22, Number 103</p>"
            "<p>Unconditional full linear convergence of adaptive FEM for nonlinear PDEs</p><p>Ani Miraci and Julian Streitberger</p>"
            "<p>Adaptive mixed FEM for the Stokes eigenvalue problem</p><p>Daniele Boffi and Arbaz Khan</p>"
            "<p>Nodal auxiliary a posteriori error estimates for elliptic problems</p><p>Yuwen Li</p>"
            f"<p>{bareiss}</p><p>Erwin H. Bareiss</p><p>Math. Comp. 22 (1968), 565-578</p>"
            "<p>" + "Published by the American Mathematical Society " * 60 + "</p></body></html>")  # fmt: skip
    ft = fulltext.from_markup(page, "https://www.ams.org/mcom/1968-22-103/")
    assert not oa.names_paper(ft, bareiss, "10.1090/s0025-5718-1968-0226829-0", ["Erwin H. Bareiss"])
    own = fulltext.from_markup(f"<h1>{bareiss}</h1><p>Erwin H. Bareiss</p><h2>1. Introduction</h2><p>{BODY}</p>", "x")
    assert oa.names_paper(own, bareiss, "", ["Erwin H. Bareiss"])


def test_a_cover_page_may_name_a_series_and_an_institute_before_the_title_but_no_more():
    """NBER's working-paper cover (measured in a lit cache, round 2 of #908) prints two names before the title; an
    archive's notice is prose, never a title; a fourth title-like unit before it is a list of other works."""
    nber = "NBER WORKING PAPER SERIES\nNATIONAL BUREAU OF ECONOMIC RESEARCH\nDistributed Control Of Power Networks\n"
    hal = "HAL Id: hal-01358703\nHAL is a multi-disciplinary open access archive\nfor the deposit of research documents.\n"
    for cover in (nber, hal):
        assert oa.names_paper(text(cover + BOOK + "\nStephen Boyd\n1 Introduction\n" + BODY), BOOK, "")
    series = nber + "Robust Sampled Data Stabilization Methods\n"
    assert not oa.names_paper(text(series + BOOK + "\nStephen Boyd\n1 Introduction\n" + BODY), BOOK, "")


def test_a_review_marker_after_the_title_does_not_refuse_it():
    """A registered replication report lists a 'Commentary:' part after its own title (measured in a lit cache)."""
    page = f"Running head: REPORT 1\n{EGO}\nMartin S. Hagger\nCommentary:\nA. Critic\n1 Introduction\n" + BODY
    assert oa.names_paper(text(page), EGO, "")
    assert not oa.names_paper(text(f"Commentary:\n{EGO}\nA. Critic\n1 Introduction\n" + BODY), EGO, "")


def test_the_title_must_come_before_the_title_block_cap():
    filler = "\n".join(["Kybernetika, Vol. 54 (2018), No. 1, 61-78"] * (oa.TITLE_BLOCK_WORDS // 7 + 1))  # headers only
    assert oa.names_paper(text("Kybernetika\n" + BOOK + "\nStephen Boyd\n" + BODY), BOOK, "")
    assert not oa.names_paper(text(filler + "\n" + BOOK + "\nStephen Boyd\n" + BODY), BOOK, "")


def test_a_short_title_needs_an_author_of_the_record_in_the_title_block():
    page = text("Deep learning\nYann LeCun, Yoshua Bengio & Geoffrey Hinton\nAbstract\n" + BODY)
    assert oa.names_paper(page, "Deep learning", "", ["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"])
    assert not oa.names_paper(page, "Deep learning", "", ["Ada Lovelace"])
    assert not oa.names_paper(page, "Deep learning", "")
    late = text("Deep learning\nAbstract\n" + BODY + " Geoffrey Hinton")  # an author named in the body only
    assert not oa.names_paper(late, "Deep learning", "", ["Geoffrey Hinton"])


def test_the_title_block_ends_at_the_first_body_heading():
    ft = text("Title of it\nA. Author\nAbstract: We study x.\nMore\n1 Introduction\n" + BODY)
    assert oa.title_block(ft) == ["Title of it", "A. Author"]
    assert oa.title_block(text("Introduction to Algorithms\nContents\n" + BODY)) == ["Introduction to Algorithms"]
    assert len(" ".join(oa.title_block(text(BODY))).split()) == oa.TITLE_BLOCK_WORDS


def test_the_doi_printed_in_the_title_block_or_a_running_header_is_enough_but_not_a_longer_one():
    assert oa.names_paper(text(f"Kybernetika\nhttps://doi.org/{BOOK_DOI.upper()}\n{BODY}"), "Something else", BOOK_DOI)
    header, page = f"\nJ. Ex. 4 (2001) doi:{BOOK_DOI}\n", "word " * 400
    assert oa.names_paper(text("Other\n1 Introduction\n" + page + header + page + header), "Something else", BOOK_DOI)
    once = text("Other\n1 Introduction\n" + page + header + page)  # a body or reference that cites it once
    assert not oa.names_paper(once, "Something else", BOOK_DOI)
    assert not oa.names_paper(text(f"doi: {BOOK_DOI}.ch1\n{BODY}"), "Something else", BOOK_DOI)
    assert not oa.names_paper(text(f"doi: {BOOK_DOI}7\n{BODY}"), "Something else", BOOK_DOI)
    assert oa.names_paper(text(f"doi: {BOOK_DOI}.\n{BODY}"), "Something else", BOOK_DOI)


def test_a_title_only_past_the_title_block_is_not_enough():
    assert not oa.names_paper(text("word " * oa.TITLE_BLOCK_WORDS + "\n" + BOOK), BOOK, BOOK_DOI)
    assert not oa.names_paper(text(OKTABA), JAMES, JAMES_DOI)  # James 1964, cited in references


def test_a_copy_cached_when_front_matter_was_one_line_is_read_again():
    """A PDF or CORE text cached before from_text kept the front matter's lines holds it as one line, where a title
    cannot be told from a sentence quoting it (a commentary's title block holds the paper's title, and a reviewer
    who is its author: measured in a lit cache, review round 1 of #908): it fails the check and is read again."""
    old = fulltext.FullText("https://x.org/a.pdf", "text", [("", "LINEAR MATRIX INEQUALITIES IN SYSTEM AND CONTROL THEORY"
                            " Stephen Boyd Laurent El Ghaoui"), ("1 Introduction", BODY)])  # fmt: skip
    assert not oa.names_paper(old, BOOK, "", ["Stephen Boyd"])
    fresh = text(
        "LINEAR MATRIX INEQUALITIES IN SYSTEM AND CONTROL THEORY\nStephen Boyd Laurent El Ghaoui\n1 Intro\n" + BODY
    )
    assert oa.names_paper(fresh, BOOK, "", ["Stephen Boyd"])
    # even an old record whose lines happen to pass: a Frontiers commentary cached so passed as the paper it
    # comments on, through the heading that names that paper (measured in a lit cache, review round 1 of #908)
    commentary = fulltext.FullText("https://x.org/c.pdf", "pdf", [("", "GENERAL COMMENTARY Dang J (2016) Commentary"),
                                   (EGO, BODY), ("REFERENCES", "")])  # fmt: skip
    assert oa.names_paper(commentary, EGO, "")
    record = lambda i: (Paper(EGO, "10.1177/1745691616652873", ["Martin S. Hagger"]), [])  # noqa: E731
    assert oa.checked("10.1177/1745691616652873", commentary, record) is False
    assert oa.checked(BOOK_DOI, fresh, lambda i: (Paper(BOOK, BOOK_DOI, ["Stephen Boyd"]), [])) is True


class Paper:
    def __init__(self, title: str, doi: str, authors: list[str]):
        self.title, self.ids, self.authors = title, {"doi": doi}, authors


def test_checked_asks_no_record_for_an_arxiv_copy_and_none_when_no_record_answers():
    def never(ident):
        raise AssertionError(f"looked up {ident}")

    ft = text(KYBERNETIKA)
    assert oa.checked("2401.00001", ft, never) and oa.checked("10.48550/arXiv.2401.00001", ft, never)
    assert oa.checked(BOOK_DOI, text(KYBERNETIKA, "https://arxiv.org/pdf/2401.00001"), never)
    assert oa.checked(BOOK_DOI, ft, lambda i: (None, ["openalex: HTTP 503"])) is None
    assert oa.checked(BOOK_DOI, ft, lambda i: (Paper(BOOK, BOOK_DOI, []), [])) is False
    assert oa.checked(BOOK_DOI, text(BOOK_TEXT), lambda i: (Paper(BOOK, BOOK_DOI, ["Stephen Boyd"]), [])) is True


# letters whose case maps back (never the dotless i, whose capital folds to another letter)
PIECE = st.text(st.sampled_from(string.ascii_letters + string.digits + "äöüéèçñøåÄÖÜÉ"), min_size=2, max_size=9)


@settings(max_examples=150, deadline=None)
@given(words=st.lists(PIECE, min_size=1, max_size=12), cuts=st.lists(st.integers(0, 200), max_size=4), seed=st.data())
def test_any_title_printed_with_any_case_line_breaks_or_hyphenation_is_found(words, cuts, seed):
    title = " ".join(words)
    page = list(title)
    for at in sorted({c % max(len(page) - 1, 1) + 1 for c in cuts} - {len(page)}, reverse=True):  # inside it
        page.insert(at, seed.draw(st.sampled_from(["\n", "-\n", "- ", " "])))
    printed = seed.draw(st.sampled_from([str.upper, str.lower, str.title, str]))("".join(page))
    assume(not any(fulltext.BODY_HEAD.match(line) for line in printed.splitlines()))
    page_text = text("Front matter\n" + printed + "\nAda Lovelace\n1 Introduction\n" + BODY)
    assert oa.names_paper(page_text, title, "", ["Ada Lovelace"])  # a short title is also named by an author


# ---- reading through the locators ----


def test_a_core_copy_of_another_paper_is_refused_by_name_and_the_next_copy_tried(tmp_path):
    other = "https://core.ac.uk/download/216045411.pdf"
    core = {"results": [work("Asynchronous sampling-based leader- following consensus", KYBERNETIKA,
                             "https://core.ac.uk/download/216044918.pdf"),
                        work(BOOK), work("Design of robust gain scheduled controller", "", other)]}  # fmt: skip
    answers = {OA: (200, record()), CORE: (200, json.dumps(core)), other: (200, KYBERNETIKA_PDF)}
    c, calls = client(tmp_path, answers)
    ft, why = c.full_text(BOOK_DOI)
    assert ft is None
    assert "https://core.ac.uk/download/216044918.pdf: copy title mismatch: core.ac.uk" in why
    assert f"{other}: copy title mismatch: core.ac.uk" in why and other in calls
    assert not lit.oa.blocked(why)  # about the paper, from any machine: never a CI runner's refusal


def test_cores_work_of_the_records_title_is_read_before_those_of_others(tmp_path):
    right, wrong = "https://core.ac.uk/download/1.pdf", "https://a.example.org/1.pdf"  # the wrong one sorts first
    core = {"results": [work("Asynchronous sampling-based leader- following consensus", KYBERNETIKA, wrong),
                        work(BOOK, BOOK_TEXT, right)]}  # fmt: skip
    assert [u for u, _ in oa.parse_core(json.dumps(core), BOOK)] == [right, wrong]
    loads = {"results": [work("Deep learning for grasping", "", "https://a.example.org/2.pdf"),
                         work("Deep Learning", "", "https://b.example.org/3.pdf"),
                         work("deep learning: a review", "", "https://c.example.org/4.pdf")]}  # fmt: skip
    assert [u for u, _ in oa.parse_core(json.dumps(loads), "Deep learning")] == [
        "https://b.example.org/3.pdf", "https://a.example.org/2.pdf", "https://c.example.org/4.pdf"]  # fmt: skip
    c, _ = client(tmp_path, {OA: (200, record()), CORE: (200, json.dumps(core))})
    ft, why = c.full_text(BOOK_DOI)
    assert ft and why == "" and ft.url == right


def test_cores_copy_of_a_citing_paper_for_james_1964_is_refused(tmp_path):
    """Measured in a project's lit cache (review round 1 of #908): CORE served Oktaba 1995 for James 1964."""
    served = "https://core.ac.uk/download/215989970.pdf"
    core = {"results": [{"id": 1, "title": "Densities of determinant ratios", "doi": JAMES_DOI, "fullText": OKTABA,
                         "downloadUrl": served}]}  # fmt: skip
    c, _ = client(tmp_path, {OA: (200, record(JAMES_DOI, JAMES)), CORE: (200, json.dumps(core))})
    assert c.full_text(JAMES_DOI) == (None, f"{served}: copy title mismatch: core.ac.uk")


def test_an_unpaywall_copy_of_another_paper_is_refused_too(tmp_path):
    pdf = "https://repo.example.org/k.pdf"
    upw = {"best_oa_location": {"url_for_pdf": pdf}, "oa_locations": []}
    answers = {OA: (200, record()), "https://api.unpaywall.org/": (200, json.dumps(upw)), pdf: (200, KYBERNETIKA_PDF),
               CORE: (200, '{"results": []}')}  # fmt: skip
    c, _ = client(tmp_path, answers, {oa.CONTACT_ENV: "team@example.org"})
    ft, why = c.full_text(BOOK_DOI)
    assert ft is None and why == f"{pdf}: copy title mismatch: repo.example.org"


def test_a_link_given_as_the_copy_itself_is_read_unchecked(tmp_path):
    """No record names a bare link's paper: the agent chose the copy (#857)."""
    pdf = "https://proceedings.example.org/k.pdf"
    c, _ = client(tmp_path, {pdf: (200, KYBERNETIKA)})
    ft, _ = c.full_text(pdf)
    assert ft and ft.url == pdf


def cache_record(c: lit.Client, ident: str, ft: fulltext.FullText, **extra) -> None:
    """A full-text cache record as an older devkit wrote it: no 'named' field."""
    key = ident.lower() + f"|{oa.CORE_KEY_ENV}"
    path = c.dir / "fulltext" / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"t": c.clock(), "format": fulltext.FORMAT, **extra, **ft.__dict__}))


def test_a_wrong_copy_cached_before_the_check_is_read_again(tmp_path):
    right = "https://core.ac.uk/download/1.pdf"
    core = {"results": [work(BOOK, BOOK_TEXT, right)]}
    c, calls = client(tmp_path, {OA: (200, record()), CORE: (200, json.dumps(core))})
    cache_record(c, BOOK_DOI, text(KYBERNETIKA, "https://core.ac.uk/download/216044918.pdf"))
    ft, _ = c.full_text(BOOK_DOI)
    assert ft and ft.url == right and any(u.startswith(CORE) for u in calls)


def test_a_right_copy_cached_before_the_check_is_kept_and_checked_once(tmp_path):
    c, calls = client(tmp_path, {OA: (200, record())})
    cache_record(c, BOOK_DOI, text(BOOK_TEXT, "https://core.ac.uk/download/1.pdf"))
    first, _ = c.full_text(BOOK_DOI)
    asked = len(calls)
    again, _ = c.full_text(BOOK_DOI)
    assert first and again and first.url == again.url == "https://core.ac.uk/download/1.pdf"
    assert len(calls) == asked and not any(u.startswith(CORE) for u in calls)  # marked checked: no lookup again
    assert f'"named": {oa.NAMED}' in next((tmp_path / "fulltext").glob("*.json")).read_text()


def test_a_cached_copy_is_served_unchecked_while_no_record_answers(tmp_path):
    """Every record source down: the copy cached before the check is served as before and checked on a later read."""
    c, _ = client(tmp_path, {"https://": (503, "")})
    cache_record(c, BOOK_DOI, text(KYBERNETIKA, "https://core.ac.uk/download/216044918.pdf"))
    ft, _ = c.full_text(BOOK_DOI)
    assert ft is not None and '"named"' not in next((tmp_path / "fulltext").glob("*.json")).read_text()


@pytest.mark.live
def test_live_the_lmi_books_doi_never_reads_a_kybernetika_paper(tmp_path):
    env, _ = lit.with_secrets(dict(os.environ))
    c = lit.Client(tmp_path, env=env)
    ft, why = c.full_text(BOOK_DOI)
    assert ft is None or oa.names_paper(ft, BOOK, BOOK_DOI), ft.url
    assert ft is not None or "copy title mismatch: core.ac.uk" in why or not env.get(oa.CORE_KEY_ENV), why
