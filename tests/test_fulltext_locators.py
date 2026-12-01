"""Section locators and the quote normaliser: Roman and hyphenated section numbers (#800, #759), plural table and
figure locators (#743), unnumbered paragraph headings under a numbered section (#736), whitespace beside a decimal
point (#780), and quotes holding parentheses (#759). Fixture outlines, no network."""

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import citecheck, fulltext

PAPER = "https://arxiv.org/abs/2607.00001"

# An IEEE-style outline: Roman sections, lettered subsections, numbered subsubsections (arXiv 2501.03440,
# 2606.15828 and 2610.27381 number theirs so). Each section's text names the section, so a test sees which it got.
IEEE = [
    ("I Introduction", 1),
    ("II Background", 1),
    ("III Methods", 1),
    ("III-A Literature Review", 2),
    ("IV Results", 1),
    ("IV-A RQ1: Prevalence of Documentation Drift", 2),
    ("V Detection Heuristics", 1),
    ("V-A Threats to Validity", 2),
    ("V-E Heuristic Variants", 2),
    ("V-E1 Lines of Code", 3),
    ("V-E2 Language Models", 3),
    ("VI Configuration Smells in the Wild", 1),
    ("VI-F Conflicting Instructions", 2),
    ("IX Implementation", 1),
    ("IX-A Core Service", 2),
    ("X Evaluation", 1),
    ("X-A Resource Usage", 2),
    ("XII Limitations and Future Work", 1),
    ("References", 1),
]


def body(head: str) -> str:
    return f"the words of section {head.split()[0]} are here, then more words of it."


def ieee(levels: bool = True) -> fulltext.FullText:
    """The outline with its heading levels (an HTML page's h2-h4), or without (levels from the numbers alone)."""
    sections = [(h, body(h)) for h, _ in IEEE]
    return fulltext.FullText(
        "https://arxiv.org/html/2607.00001", "html", sections, [n for _, n in IEEE] if levels else []
    )


def claim(quote: str, locator: str) -> citecheck.Claim:
    return citecheck.Claim(Path("note.md"), 3, PAPER, "2607.00001", locator, quote, quote, frozenset())


def run(c: citecheck.Claim, ft: fulltext.FullText):
    return citecheck.check_quotes([c], lambda _id: (ft, ""))


# ---- Roman and hyphenated section numbers (#800, #759) ----


@pytest.mark.parametrize("levels", [True, False])
@pytest.mark.parametrize(
    ("locator", "head", "holds", "lacks"),
    [
        ("§X-A", "X-A Resource Usage", [], ["IX-A"]),  # not IX-A: 'x a' is inside 'ix a'
        ("X-B", None, [], []),  # this outline has no X-B, and IX-B is not it
        ("§X", "X Evaluation", ["X-A"], ["IX", "XII"]),
        ("§II", "II Background", [], ["XII", "III"]),
        ("§XII", "XII Limitations and Future Work", [], []),
        ("§V-A", "V-A Threats to Validity", [], ["IV-A"]),  # 2610.27381: V-A printed IV-A
        ("§VI", "VI Configuration Smells in the Wild", ["VI-F"], ["III-A", "IX"]),  # 2606.15828: VI was III-A (Review)
        ("§V-E2", "V-E2 Language Models", [], ["V-E1", "VI"]),
        ("§V-E", "V-E Heuristic Variants", ["V-E1", "V-E2"], ["VI", "V-A"]),
        ("§VI-F", "VI-F Conflicting Instructions", [], ["IX"]),
        ("Section V-E2", "V-E2 Language Models", [], []),
        ("§X-A Resource Usage", "X-A Resource Usage", [], ["IX-A"]),
        ("§VI Configuration Smells", "VI Configuration Smells in the Wild", ["VI-F"], []),
        ("§Resource Usage", "X-A Resource Usage", [], []),
        ("§VII", None, [], []),  # not in the outline: never a heading whose number merely holds it
    ],
)
def test_a_roman_locator_finds_its_own_section_never_one_whose_number_holds_it(levels, locator, head, holds, lacks):
    found = ieee(levels).locate(locator)
    if head is None:
        assert found is None
        return
    assert found is not None and found[0] == head
    for n in [head.split()[0], *holds]:
        assert f"section {n} are" in found[1]
    for n in lacks:
        assert f"section {n} are" not in found[1]


def test_lit_read_section_x_a_prints_x_a(monkeypatch):
    """#800's DONE WHEN, offline: `dev lit read <id> --section X-A` prints X-A Resource Usage."""
    from devkit import lit

    monkeypatch.setattr(lit.Client, "full_text", lambda self, ident: (ieee(), ""))
    code, out = lit.read(lit.Client.__new__(lit.Client), "2501.03440v2", "X-A")
    assert code == 0 and out.startswith("X-A Resource Usage") and "IX-A" not in out


def test_a_quote_cited_at_x_a_that_sits_only_in_ix_a_is_not_in_its_section():
    quote = "the words of section IX-A are here"
    problems, _, _ = run(claim(quote, "§X-A"), ieee())
    assert len(problems) == 1 and "not in 'X-A Resource Usage' (§X-A) but elsewhere" in problems[0]
    assert run(claim(quote, "§IX-A"), ieee())[0] == []
    assert run(claim("the words of section X-A are here", "§X-A"), ieee())[0] == []


@pytest.mark.parametrize(
    ("locator", "quote", "ok"),
    [
        ("§V-E2", "the words of section V-E2 are here", True),
        ("§V-E2", "the words of section V-E1 are here", False),  # once cut at the hyphen: §V held both
        ("§VI-F", "the words of section VI-F are here", True),
        ("§VI-F", "the words of section VI are here", False),
        ("§VI", "the words of section VI-F are here", True),
        ("§VI", "the words of section III-A are here", False),
    ],
)
def test_a_claim_at_a_hyphenated_subsection_is_checked_against_that_subsection(locator, quote, ok):
    note = f'- It found "{quote}" (SOURCED, [T]({PAPER}), {locator}).\n'
    [c] = citecheck.claims(Path("n.md"), note)
    assert c.locator == locator
    problems, _, _ = run(c, ieee())
    assert (problems == []) == ok, problems


@pytest.mark.parametrize(
    ("text", "locators"),
    [
        ("(§V-E2, §VI-F.)", ["§V-E2", "§VI-F"]),
        ("§IV-C1 and §IV-C3", ["§IV-C1", "§IV-C3"]),
        ("§X-A Resource Usage shows", ["§X-A Resource Usage"]),
        ("Section V-E2 and Sec. III-A", ["Section V-E2", "Sec. III-A"]),
        ("§3.2-4 and §3-4", ["§3.2", "§3"]),  # a range of numbers is not a hyphenated number
    ],
)
def test_a_hyphenated_locator_is_read_whole(text, locators):
    assert fulltext.LOCATOR.findall(text) == locators


@pytest.mark.parametrize(
    ("heads", "locator", "head"),
    [
        # found by locating every cached heading on main and on this branch: a name inside another word
        (["2 Preferences", "References"], "References", "References"),
        (["Unchanged Code", "Changed Code"], "Changed Code", "Changed Code"),
        # a supplement numbered again from I (arXiv 2408.13687): number and name together pick the second III
        (["III Logical error sensitivity", "IV Outlook", "III Decoding"], "III Decoding", "III Decoding"),
        (["III Logical error sensitivity", "IV Outlook", "III Decoding"], "§III", "III Logical error sensitivity"),
        # a PDF's appendix heading after a subsection numbered alike (arXiv 1908.03579), with a colon after its letter
        (["Abstract", "A. GKP qubit", "B. The surface code", "Appendix B: Simulation details"], "Appendix B:", None),
        (["Abstract", "A. GKP qubit", "B. The surface code", "Appendix B: Simulation details"], "Appendix B", None),
    ],
)
def test_a_name_matches_from_the_start_of_a_word_and_a_number_with_its_name(heads, locator, head):
    ft = fulltext.FullText("u", "pdf", [(h, f"text of {h}") for h in heads])
    found = ft.locate(locator)
    assert found is not None and found[0] == (head or heads[-1])


# ---- plural table and figure locators (#743) ----


@pytest.mark.parametrize(
    ("text", "locators"),
    [
        ("Tables 2 and 4; SOURCED", ["Tables 2 and 4"]),
        ("Tables 1-3; SOURCED", ["Tables 1-3"]),
        ("Tables 1–3 and the Figure 2 caption", ["Tables 1–3", "Figure 2"]),
        ("Figures 2-3, §4", ["Figures 2-3", "§4"]),
        ("Figs. 2 and 3", ["Figs. 2 and 3"]),
        ("Tables 2, 3 and 5", ["Tables 2, 3 and 5"]),
        ("Tables I and II", ["Tables I and II"]),
        ("Tables II–IV", ["Tables II–IV"]),
        ("Table II", ["Table II"]),
        ("Table 2, 3 runs", ["Table 2"]),  # one table: what follows its comma is the claim's
        ("Tables 1 and 3 read", ["Tables 1 and 3"]),
    ],
)
def test_a_plural_table_or_figure_locator_is_read_whole(text, locators):
    assert fulltext.LOCATOR.findall(text) == locators


def test_a_claim_cited_at_several_tables_gets_them_as_its_locator_and_its_quote_is_checked_in_the_whole_text():
    """decision-records-and-drift.md's shape: '(Duan et al. 2026, [Repo2Skill-Evo](...), Tables 2 and 4; SOURCED)'."""
    quote = "the words of section IV-A are here"
    for where in ("Tables 2 and 4", "Tables 1-3", "Figs. 2 and 3"):
        note = f'- The best agent reached "{quote}" (Duan et al. 2026, [Repo2Skill-Evo]({PAPER}), {where}; SOURCED).\n'
        [c] = citecheck.claims(Path("n.md"), note)
        assert c.locator == where and fulltext.SECTIONLESS.match(where)
        assert run(c, ieee())[0] == []
    assert fulltext.SECTIONLESS.match("Figs. 2 and 3") and ieee().locate("Tables 2 and 4") is None


# ---- an unnumbered paragraph heading under a numbered section (#736) ----

# arXiv 2607.11192: '5.3 Failure Analysis (0 words)' then LaTeX \paragraph headings, which the outline lists as its
# siblings; arXiv's HTML nests them one level deeper (h4 under h3), a PDF or a cache record without levels does not
FAILURES = [
    ("5 Evaluation", "", 2),
    ("5.2 Main Results", "Models fail most on long tables in every domain.", 3),
    ("5.3 Failure Analysis", "", 3),
    ("Table alignment failures.", "Rows are read against the wrong column header in long tables.", 4),
    ("Prior knowledge overrides the document.", "Models answer from memory when the document says otherwise.", 4),
    ("6 Discussion", "", 2),
    ("Standard scores can be misleading.", "A high average hides the failures on hard documents.", 4),
    ("7 Conclusion", "We release the benchmark.", 2),
    ("References", "A. Author. 2020.", 2),
]


@pytest.mark.parametrize("levels", [True, False])
def test_an_unnumbered_heading_belongs_to_the_numbered_section_before_it(levels):
    """#736: with no levels (a PDF, an older cache record) every heading looked like 5.3's sibling, and ended it."""
    ft = fulltext.FullText(
        "https://arxiv.org/html/2607.11192",
        "html",
        [(h, t) for h, t, _ in FAILURES],
        [n for *_, n in FAILURES] if levels else [],
    )
    quote = "Models answer from memory when the document says otherwise"
    assert run(claim(quote, "§5.3"), ft)[0] == []
    assert run(claim(quote, "§5"), ft)[0] == []
    other = "A high average hides the failures on hard documents"
    problems, _, _ = run(claim(other, "§5.3"), ft)
    assert len(problems) == 1 and "not in '5.3 Failure Analysis'" in problems[0]  # §6's paragraph is not §5.3's
    assert run(claim(other, "§6"), ft)[0] == []
    found = ft.locate("§5.2")
    assert found and "Rows are read" not in found[1]  # 5.3's paragraphs are not 5.2's
    found = ft.locate("§7")
    assert found and "A. Author" not in found[1]  # back matter ends it


def test_with_levels_from_markup_an_unnumbered_heading_no_deeper_than_the_section_ends_it():
    """An unnumbered \\section*{Limitations} after the last numbered section is not that section's."""
    sections = [("5 Conclusion", "x"), ("5.1 Future Work", "y"), ("Limitations", "only one language here")]
    ft = fulltext.FullText("u", "html", sections, [2, 3, 2])
    for locator in ("§5.1", "§5"):
        found = ft.locate(locator)
        assert found and "only one language" not in found[1]


# ---- whitespace beside a decimal point (#780) ----


@pytest.mark.parametrize("split", ["5 .5", "5. 5", "5 . 5", "5\n.5", "5 ,5", "5, 5"])
def test_whitespace_beside_a_decimal_point_keeps_two_numbers(split):
    joined = split.replace(" ", "").replace("\n", "")
    assert fulltext.normalise(split) != fulltext.normalise(joined)
    assert not fulltext.contains(f"the rate was {split} points in all runs", f"the rate was {joined} points in all")
    assert fulltext.contains(f"the rate was {split} points in all runs", f"the rate was {split} points in all")


def test_a_sentence_end_before_a_number_is_not_a_decimal():
    """The survey of cached full texts: 'Section 4.\\n4 Experiments' and '1977. 1981' are two numbers each."""
    assert not fulltext.contains("described in Section 4.\n4 Experiments We ran", "in Section 4.4 Experiments")
    assert fulltext.contains("described in Section 4.\n4 Experiments We ran", "in Section 4. 4 Experiments")


@pytest.mark.parametrize("dollar", ["​$", "$​", "＄", "​＄​"])
def test_a_dollar_between_digits_is_a_space_after_compatibility_folding(dollar):
    """#780's comment: a zero-width space or a fullwidth dollar beside it read '5$10' as '510'."""
    assert not fulltext.contains(f"the costs were 5{dollar}10 per run in total", "the costs were 510 per run in total")
    assert fulltext.contains(f"the costs were 5{dollar}10 per run in total", "the costs were 5 10 per run in total")


NUMBER = st.from_regex(r"\d{1,3}[.,]\d{1,3}", fullmatch=True)
GAP = st.sampled_from([" ", "\n", "  ", " \n "])


@given(a=st.integers(0, 999), b=st.integers(0, 999), mark=st.sampled_from(".,"), gap=GAP, before=st.booleans())
def test_no_whitespace_around_a_decimal_mark_merges_two_numbers(a, b, mark, gap, before):
    split = f"{a}{gap}{mark}{b}" if before else f"{a}{mark}{gap}{b}"
    assert fulltext.normalise(split) != fulltext.normalise(f"{a}{mark}{b}")


@given(n=NUMBER)
def test_a_number_written_whole_still_matches_itself(n):
    assert fulltext.contains(f"we found {n} points across runs", f"found {n} points across")


# ---- quotes holding parentheses (#759) ----

Q1 = "Of the 29,669 PRs analysed, 18,751 (63.2%) do not include a documentation co-change"
Q2 = "agree on which to flag only weakly (negative-specific agreement 0.27–0.30)"


@pytest.mark.parametrize(
    "note",
    [
        f'"{Q1}" (SOURCED, [T]({PAPER}), A 2026, §IV).',
        f'It found "{Q1}" (an aside) (SOURCED, [T]({PAPER}), §IV).',
        f'It found (SOURCED, [T]({PAPER}), §IV, "{Q1}").',
    ],
)
def test_a_quote_holding_parentheses_is_found(note):
    [c] = citecheck.claims(Path("n.md"), note)
    assert c.quote == Q1 and c.locator == "§IV"


@pytest.mark.parametrize(("first", "second"), [(Q1, Q2), (Q2, Q1), (Q1, "a second quote without any parentheses")])
def test_a_quote_holding_parentheses_does_not_hide_the_quote_before_it(first, second):
    """Found in #759: a parenthesis inside a later quote was taken for an aside that the earlier quote sat before."""
    [c] = citecheck.claims(Path("n.md"), f'- It found "{first}" and "{second}" (SOURCED, [T]({PAPER}), §IV).\n')
    assert set(c.quotes()) == {first, second}


WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz.,%()0123456789", min_size=4, max_size=9)
SPAN = st.lists(WORD, min_size=3, max_size=8).map(" ".join)


@given(before=st.lists(SPAN, min_size=1, max_size=3))
def test_every_quote_before_the_citation_is_kept_whatever_parentheses_it_holds(before):
    lead = " and ".join(f'"{q}"' for q in before)
    [c] = citecheck.claims(Path("n.md"), f"- It found {lead} (SOURCED, [E]({PAPER}), §3.2).\n")
    assert sorted(c.quotes()) == sorted(dict.fromkeys(before))
