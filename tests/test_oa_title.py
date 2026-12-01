"""An open-access copy is the DOI's paper only when its first pages print the record's title or the DOI (#908).

CORE gives a DOI to the repository records of papers that cite it: for 10.1137/1.9781611970777 (Boyd et al., the LMI
book) four of its five works were Kybernetika papers (VERIFIED live 2026-12-01), and `dev lit read` served the first.
No network but the live test: every answer is scripted here."""

import hashlib
import json
import os
import string

import pytest
from hypothesis import given, settings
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
KYBERNETIKA_PDF = pdf_bytes(list[str](KYBERNETIKA.splitlines()))
BOOK_TEXT = "LINEAR MATRIX\nINEQUALITIES IN\nSYSTEM AND\nCONTROL THEORY\nStephen Boyd\n1 Introduction\n" + BODY


def record(doi: str = BOOK_DOI, title: str = BOOK) -> str:
    return json.dumps({"id": "https://openalex.org/W1", "doi": f"https://doi.org/{doi}", "title": title,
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
        ("Numerical Recipes in C: The Art of Scientific Computing", "NUMERICAL\nRECIPES IN C\nSecond Edition"),
        ("Robust Control Design", "ROBUST CONTROL DESIGN:\nAN OPTIMAL CONTROL APPROACH"),  # the record lacks it
        (
            "Asynchronous sampling-based leader-following consensus",
            "Asynchronous sampling-based leader- following\nconsensus",
        ),
        ("Hyperbolic dynamics and the brain", "Hyper-\nbolic dynamics and the brain"),
        ("Stability of the <i>L</i><sub>2</sub> gain", "Stability of the L2 gain"),  # markup in the record
        ("Schrödinger operators", "Schrödinger operators"),  # a PDF's decomposed accent
        (
            "Artificial Intelligence–Assisted Data Extraction With a Large Language Model: A Study Within Reviews",
            "AI-Assisted Data Extraction with a Large Language Model: A Study Within Reviews",
        ),  # a preprint's own wording (medRxiv 10.1101/2025.03.20.25324350, measured in the lit cache 2026-12-01)
    ],
)
def test_a_title_page_that_differs_in_case_subtitle_or_line_breaks_is_the_paper(title, page):
    assert oa.names_paper(text(page + "\n1 Introduction\n" + BODY), title, "")


def test_a_short_main_title_alone_does_not_stand_for_a_long_title():
    assert not oa.names_paper(text("Deep Learning for Robots\n" + BODY), "Deep Learning: A Survey of Methods", "")


def test_the_doi_printed_on_the_first_pages_is_enough_but_not_a_longer_one():
    assert oa.names_paper(text(f"Kybernetika\nhttps://doi.org/{BOOK_DOI.upper()}\n{BODY}"), "Something else", BOOK_DOI)
    assert not oa.names_paper(text(f"doi: {BOOK_DOI}.ch1\n{BODY}"), "Something else", BOOK_DOI)
    assert not oa.names_paper(text(f"doi: {BOOK_DOI}7\n{BODY}"), "Something else", BOOK_DOI)
    assert oa.names_paper(text(f"doi: {BOOK_DOI}.\n{BODY}"), "Something else", BOOK_DOI)


def test_a_title_only_past_the_first_pages_is_not_enough():
    late = "word " * oa.FRONT_WORDS + BOOK
    assert not oa.names_paper(text(late), BOOK, BOOK_DOI)


# letters whose case maps back (never the dotless i, whose capital folds to another letter)
PIECE = st.text(st.sampled_from(string.ascii_letters + string.digits + "äöüéèçñøåÄÖÜÉ"), min_size=2, max_size=9)


@settings(max_examples=150, deadline=None)
@given(words=st.lists(PIECE, min_size=1, max_size=12), cuts=st.lists(st.integers(0, 200), max_size=4), seed=st.data())
def test_any_title_printed_with_any_case_line_breaks_or_hyphenation_is_found(words, cuts, seed):
    title = " ".join(words)
    page = list(title)
    for at in sorted({c % (len(page) + 1) for c in cuts}, reverse=True):
        page.insert(at, seed.draw(st.sampled_from(["\n", "-\n", "- ", " "])))
    printed = seed.draw(st.sampled_from([str.upper, str.lower, str.title, str]))("".join(page))
    assert oa.names_paper(text("Front matter\n" + printed + "\n" + BODY), title, "")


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
    right = "https://core.ac.uk/download/1.pdf"
    core = {"results": [work("Asynchronous sampling-based leader- following consensus", KYBERNETIKA, "https://k/1"),
                        work(BOOK, BOOK_TEXT, right)]}  # fmt: skip
    assert [u for u, _ in oa.parse_core(json.dumps(core), BOOK)] == [right, "https://k/1"]
    c, _ = client(tmp_path, {OA: (200, record()), CORE: (200, json.dumps(core))})
    ft, why = c.full_text(BOOK_DOI)
    assert ft and why == "" and ft.url == right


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
    assert '"named": 1' in next((tmp_path / "fulltext").glob("*.json")).read_text()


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
