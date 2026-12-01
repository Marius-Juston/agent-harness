"""#729: cite-check reads the branch's read receipts for notes only: a quote on a paper `dev lit` cannot fetch is
checked against the text a read served, and a claim located at a section no read served is named. Fixture texts and
fixture logs, no network."""

import hashlib
import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import citecheck, fulltext, receipts

PAPERS = Path(__file__).parent / "fixtures" / "papers"
PAPER = "https://arxiv.org/abs/2607.00001v1"
RIGHT = "the unsupported-citation rate ranged from 3 % to 18 %"  # §3.2's words
LIMIT = "Our gold set covers only English computer-science papers"  # §4's words


def paper() -> fulltext.FullText:
    return fulltext.from_markup((PAPERS / "latexml.html").read_text(), "https://arxiv.org/html/2607.00001")


def section(loc: str) -> str:
    found = paper().locate(loc)
    assert found is not None
    return found[1]


def head() -> str:
    """§3.2 cut right after the quote: it holds the quote but serves under FLOOR of the section."""
    whole = section("3.2")
    return whole[: whole.index("18 %") + 4]


def receipt(channel: str, text: str, section: str = "", paper_id: str = "2607.00001") -> dict:
    head = text.split("\n", 1)[0]
    sha = hashlib.sha256(text.encode()).hexdigest()
    return {"paper": paper_id, "channel": channel, "section": section, "heading": head, "chars": len(text),
            "sha256": sha, "text": text, "text_sha256": sha}  # fmt: skip


def log(tmp_path: Path, *recs: dict) -> receipts.Log:
    path = tmp_path / "12-x.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in recs))
    return receipts.read(path, "12-x")


def claim(quote: str = RIGHT, loc: str = "§3.2", tags: str = "") -> str:
    return f'- Strictness decides: "{quote}" (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), {loc}{tags}).\n'


def notes_of(note: str, lg: receipts.Log, fetchable: bool = True, strict=lambda c: True) -> list[str]:
    texts = (lambda _id: (paper(), "")) if fetchable else (lambda _id: (None, "no open copy"))
    return receipts.notes(citecheck.claims(Path("n.md"), note), texts, strict, lg)


def tally(notes: list[str]) -> str:
    return notes[-1]


# ---- quotes on papers dev lit cannot fetch ----


def test_a_quote_on_an_unfetchable_paper_is_held_by_the_text_a_read_served(tmp_path):
    lg = log(tmp_path, receipt("mcp-read_paper", section("3")))
    out = notes_of(claim(tags=", abstract-only"), lg, fetchable=False)
    assert out == [tally(out)] and "1 of 1 quote(s) on unfetchable papers held" in tally(out)


def test_a_quote_no_read_served_is_named(tmp_path):
    lg = log(tmp_path, receipt("webfetch", "A summary of the paper: verifiers disagree a lot."))
    out = notes_of(claim(tags=", abstract-only"), lg, fetchable=False)
    assert any(
        "cannot fetch the paper and none of its 1 read(s) on 12-x served it" in n and RIGHT[:30] in n for n in out
    )
    assert "0 of 1 quote(s)" in tally(out)


def test_each_quote_of_a_claim_is_looked_up_after_a_held_one(tmp_path):
    lg = log(tmp_path, receipt("mcp-read_paper", section("3")))
    note = claim(tags=", abstract-only").replace(f'"{RIGHT}"', f'"{RIGHT}" and "{LIMIT}"')
    out = notes_of(note, lg, fetchable=False)
    assert any(LIMIT[:30] in n and "served it" in n for n in out) and "1 of 2 quote(s)" in tally(out)


def test_a_quote_on_an_unfetchable_paper_never_read_is_named(tmp_path):
    out = notes_of(claim(tags=", abstract-only"), log(tmp_path), fetchable=False)
    assert any("cannot fetch the paper and no read is logged" in n for n in out)


def test_a_fetchable_paper_is_left_to_the_full_text_check(tmp_path):
    lg = log(tmp_path, receipt("lit-section", section("3.2"), "3.2"))
    out = notes_of(claim(), lg)
    assert out == [tally(out)] and "0 of 0 quote(s)" in tally(out)


# ---- section claims ----


@pytest.mark.parametrize(
    ("loc", "rec"),
    [
        ("§3.2", receipt("lit-section", section("3.2"), "3.2")),
        ("§3.2", receipt("lit-section", section("3"), "3")),  # a parent section covers its subsection
        ("Section III", receipt("mcp-read_paper_section", section("3"), "3")),  # roman reads as arabic
        ("§Results", receipt("mcp-read_paper_section", section("3.2"), "Results")),
        ("§3.2", receipt("mcp-read_paper", paper().whole())),  # a whole text covers every section
        ("§3.2", receipt("mcp-read_paper_section", section("3.2").split("\n", 1)[1], "3.2")),  # no heading served
        ("Table 1", receipt("lit-latex", "\\begin{table} " + RIGHT, "Table 1")),  # a read holding the quote
    ],
)
def test_a_claim_whose_section_a_read_served_gets_no_note(tmp_path, loc, rec):
    out = notes_of(claim(loc=loc), log(tmp_path, rec))
    assert out == [tally(out)] and "1 of 1 located claim(s) with a read that served their section" in tally(out)


@pytest.mark.parametrize(
    ("loc", "rec", "why"),
    [
        ("§3.2", None, "no read of the paper"),
        ("§3.2", receipt("lit-section", section("4"), "4"), "4 Limitations"),  # another section
        ("§3.2", receipt("lit-section", head(), "3.2"), "3.2 Results"),  # | head: the quote, under the floor
        ("§3.2", receipt("mcp-search_paper_text", RIGHT, "unsupported citation"), "search_paper_text"),  # a passage
        ("§3.2", receipt("webfetch", "3.2 Results " + RIGHT), "webfetch"),  # a summary serves no section
        ("§3.2", receipt("lit-section", section("3.2"), "3.2", "2607.09999"), "no read of the paper"),  # another paper
        ("Table 1", receipt("lit-latex", "\\begin{table} other cells", "Table 1"), "lit-latex"),  # quote not in it
    ],
)
def test_a_claim_at_a_section_no_read_served_is_a_note_never_a_problem(tmp_path, loc, rec, why):
    lg = log(tmp_path, *([rec] if rec else []))
    out = notes_of(claim(loc=loc), lg)
    [note] = [n for n in out if "no read on branch 12-x served" in n]
    assert repr(loc) in note and why in note and "a note: receipts are local" in note
    assert f"uv run dev lit read 2607.00001v1 --section '{loc}'" in note
    assert "0 of 1 located claim(s)" in tally(out)


def test_a_cut_read_holds_the_quote_under_the_floor():
    assert fulltext.contains(head(), RIGHT) and len(head()) < receipts.FLOOR * len(section("3.2"))


def test_a_served_claim_does_not_end_the_check_of_the_claims_after_it(tmp_path):
    lg = log(tmp_path, receipt("lit-section", section("3.2"), "3.2"))
    out = notes_of(claim() + claim(quote=LIMIT, loc="§4"), lg)
    assert any("served '§4'" in n for n in out) and "1 of 2 located claim(s)" in tally(out)


def test_a_section_read_must_hold_the_quote(tmp_path):
    out = notes_of(claim(quote=LIMIT), log(tmp_path, receipt("lit-section", section("3.2"), "3.2")))
    assert any("no read on branch 12-x served '§3.2'" in n for n in out)


def test_abstract_untouched_card_and_plot_claims_get_no_section_note(tmp_path):
    lg = log(tmp_path)
    assert notes_of(claim(loc="abstract"), lg) == ["read receipts (12-x): 0 of 0 quote(s) on unfetchable papers held "
                                                   "by a read's text, 0 of 0 located claim(s) with a read that served "
                                                   "their section"]  # fmt: skip
    assert len(notes_of(claim(), lg, strict=lambda c: False)) == 1


def test_a_branch_without_a_log_gets_one_note(tmp_path):
    lg = receipts.read(tmp_path / "none.jsonl", "12-x")
    assert lg.papers is None
    [note] = notes_of(claim() + claim(loc="§4", quote=LIMIT), lg)
    assert "no read receipts on branch 12-x" in note


def test_check_notes_adds_the_receipt_notes_and_no_problem(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(
        citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, ("Evaluating Citation Faithfulness", 1))
    )
    note = tmp_path / "n.md"
    note.write_text(claim() + 'against: "verifier strictness replication" → none found\n')
    texts = lambda _id: (paper(), "")  # noqa: E731
    _, problems, plain = citecheck.check_notes([note], texts=texts)
    _, problems_r, noted = citecheck.check_notes([note], texts=texts, log=log(tmp_path))
    assert problems_r == problems
    added = [n for n in noted if n not in plain]
    assert len(added) == 2 and "no read on branch 12-x served '§3.2'" in added[0] and "read receipts (12-x)" in added[1]


# ---- what counts as the same section ----


@pytest.mark.parametrize(
    ("heading", "loc", "want"),
    [
        ("3.2 Results", "§3.2", True),
        ("3 Method", "§3.2", True),
        ("3", "Section 3", True),
        ("III. Method", "§3.1", True),
        ("4", "Section IV", True),
        ("Appendix A Prompts", "Appendix A", True),
        ("Results", "§3.2 Results", True),
        ("5 Results and Discussion", "§Results", True),  # the locator's name inside the heading's
        ("Results", "§Results and Discussion", True),  # the heading's name inside the locator's
        ("III.2 Results", "§3.2", True),  # a roman section with an arabic subsection
        ("3.2 Results", "§Results", True),
        ("3.2 Results", "§3", False),  # a subsection does not cover its parent
        ("3.2 Results", "§3.21", False),
        ("7 Discussion", "§2.3", False),
        ("Appendix C", "§100", False),  # an appendix letter is no roman numeral
        ("", "§3.2", False),
        ("A", "§Results", False),
    ],
)
def test_covers(heading, loc, want):
    assert receipts.covers(heading, loc) is want


@given(st.lists(st.integers(1, 30), min_size=1, max_size=4), st.lists(st.integers(1, 30), max_size=3))
def test_a_numbered_section_covers_itself_and_every_subsection(parent, rest):
    num = ".".join(map(str, parent))
    assert receipts.covers(f"{num} Heading", f"§{num}")
    assert receipts.covers(num, "§" + ".".join(map(str, parent + rest)))
    assert not receipts.covers(f"{num}.{parent[0]}", f"§{num}")


def test_load_reads_the_log_of_the_current_branch_and_a_detached_head_is_head(tmp_path, monkeypatch):
    path = tmp_path / "HEAD.jsonl"
    path.write_text(json.dumps(receipt("lit-section", section("3.2"), "3.2")) + "\n")
    monkeypatch.setattr(receipts, "git", lambda *a, **k: "")
    monkeypatch.setattr(receipts, "log_file", lambda branch: tmp_path / f"{branch}.jsonl")
    lg = receipts.load({"2607.00001"})
    assert lg.branch == "HEAD" and list(lg.papers or {}) == ["2607.00001"]
