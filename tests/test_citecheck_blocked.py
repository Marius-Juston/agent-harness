"""#867: under CI a full text the runner is refused (401/403/451, a bot challenge) or served under MIN_WORDS is a note
naming the host and status; outside CI it stays a problem; a quote absent from a text that was read fails anywhere."""

from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from devkit import citecheck, fulltext, oa

PAPERS = Path(__file__).parent / "fixtures" / "papers"
DOI = "https://doi.org/10.23919/ecc55457.2022.9838065"
LU = "https://portal.research.lu.se/files/1/paper.pdf"
CORE = "https://core.ac.uk/download/2.pdf"
REFUSED = (
    f"{LU}: refused by the site (HTTP 403); a person may read it in their own browser; "
    f"{CORE}: refused by the site (HTTP 403); a person may read it in their own browser"
)
EMPTY = "https://www.sciencedirect.com/science/article/pii/S0377221725000001: 0 words of text, not a full paper"
NOTE = (
    '- Strictness decides: "the unsupported-citation rate ranged from 3 % to 18 %" '
    f"(SOURCED, [Evaluating Citation Faithfulness]({DOI}), §3.2).\n"
)


def check(why: str, lenient: bool, ft: fulltext.FullText | None = None):
    return citecheck.check_quotes(citecheck.claims(Path("n.md"), NOTE), lambda _id: (ft, why), lenient)


def test_a_full_text_refused_with_403_is_a_note_naming_hosts_under_ci():
    problems, notes, counts = check(REFUSED, lenient=True)
    assert problems == []
    assert any("portal.research.lu.se HTTP 403" in n and "core.ac.uk HTTP 403" in n for n in notes)
    assert counts["n.md"]["abstract-only"] == 0  # not a claim that lacks a full text, one this machine cannot read


def test_a_full_text_of_zero_words_is_a_note_naming_the_host_under_ci():
    problems, notes, _ = check(EMPTY, lenient=True)
    assert problems == [] and any("www.sciencedirect.com 0 words" in n for n in notes)


def test_refused_or_empty_stays_a_problem_outside_ci():
    for why in (REFUSED, EMPTY):
        problems, _, _ = check(why, lenient=False)
        assert len(problems) == 1 and "no full text reachable" in problems[0]


def test_a_quote_absent_from_a_text_that_was_read_fails_under_ci():
    ft = fulltext.from_markup((PAPERS / "latexml.html").read_text(), "https://arxiv.org/html/2607.00001")
    note = NOTE.replace("ranged from 3 % to 18 %", "was always below one in ten across verifiers")
    problems, _, _ = citecheck.check_quotes(citecheck.claims(Path("n.md"), note), lambda _id: (ft, ""), True)
    assert len(problems) == 1 and "quote not found in the full text" in problems[0]


def test_a_paper_no_copy_of_which_exists_still_fails_under_ci():
    for why in ("no open-access copy", f"{LU}: HTTP 404", f"{LU}: refused by the site (HTTP 403); x; {CORE}: HTTP 404"):
        problems, _, _ = check(why, lenient=True)
        assert len(problems) == 1 and "no full text reachable" in problems[0], why


def test_blocked_names_each_host_and_status():
    assert oa.blocked(f"{LU}: HTTP 401; {CORE}: HTTP 451") == ["portal.research.lu.se HTTP 401", "core.ac.uk HTTP 451"]
    assert oa.blocked(f"{LU}: refused by the site (HTTP 202); a person may read it") == [
        "portal.research.lu.se HTTP 202"
    ]
    assert oa.blocked("") == [] and oa.blocked(f"{LU}: unreadable PDF (broken, over 1 bytes)") == []


@given(st.lists(st.sampled_from([401, 403, 451, 202, 404, 410, 500, -1]), min_size=1, max_size=5))
def test_blocked_only_when_every_copy_was_refused_or_short(codes):
    parts = [
        f"https://h{i}.org/p: {'12 words of text, not a full paper' if c < 0 else f'HTTP {c}'}"
        for i, c in enumerate(codes)
    ]
    got = oa.blocked("; ".join(parts))
    assert bool(got) == all(c in oa.BLOCKED or c < 0 for c in codes)
    assert not got or len(got) == len(codes)


def test_check_notes_is_lenient_under_ci_and_strict_without_it(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "_check_one", lambda url: {"ok": True})
    note = tmp_path / "n.md"
    note.write_text(NOTE + 'against: "verifier strictness replication" → none found\n')
    texts = lambda _id: (None, REFUSED)  # noqa: E731
    monkeypatch.delenv("CI", raising=False)
    _, problems, _ = citecheck.check_notes([note], texts=texts)
    assert len(problems) == 1 and "no full text reachable" in problems[0]
    monkeypatch.setenv("CI", "true")
    _, problems, notes = citecheck.check_notes([note], texts=texts)
    assert problems == [] and any("portal.research.lu.se HTTP 403" in n for n in notes)
