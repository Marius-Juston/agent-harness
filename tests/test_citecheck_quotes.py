"""#781: every quoted span attached to a SOURCED claim is checked, not only its first. Fixture texts, no network."""

from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from devkit import citecheck, fulltext

PAPERS = Path(__file__).parent / "fixtures" / "papers"
PAPER = "https://arxiv.org/abs/2607.00001"
DOCS = "https://docs.example.org/billing"
RIGHT = "the unsupported-citation rate ranged from 3 % to 18 %"  # §3.2's words
REWORDED = "the rate of unsupported citations varied from 3 % to 18 %"  # §3.2's sense, not its words
ELSEWHERE = "We compare six verifiers at a matched catch rate"  # §3.1's words


def paper() -> fulltext.FullText:
    return fulltext.from_markup((PAPERS / "latexml.html").read_text(), "https://arxiv.org/html/2607.00001")


def page() -> fulltext.FullText:
    body = "<p>GitHub Actions usage is free for self-hosted runners.</p>" + "<p>Words about storage.</p>" * 40
    return fulltext.from_markup(f"<html><body><main>{body}</main></body></html>", DOCS)


def check(note: str, path: Path = Path("n.md")):
    return citecheck.check_quotes(citecheck.claims(path, note), lambda _id: (paper(), ""))


def test_a_claim_keeps_every_quote_it_carries_first_one_first():
    for note in (
        f'- Strictness decides: "{RIGHT}" and "{REWORDED}" (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), §3.2).\n',
        f'- Strictness decides (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), §3.2, "{RIGHT}", "{REWORDED}").\n',
    ):
        [c] = citecheck.claims(Path("n.md"), note)
        assert len(c.quotes()) == 2 and set(c.quotes()) == {RIGHT, REWORDED} and c.quotes()[0] == c.quote


def test_a_correct_first_quote_and_a_reworded_second_fails():
    for note in (
        f'- Strictness decides: "{RIGHT}" and "{REWORDED}" (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), §3.2).\n',
        f'- Strictness decides: "{REWORDED}" and "{RIGHT}" (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), §3.2).\n',
        f'- Strictness decides (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), §3.2, "{RIGHT}"; "{REWORDED}").\n',
        f'- Strictness decides: "{REWORDED}" (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), §3.2, "{RIGHT}").\n',
    ):
        problems, _, _ = check(note)
        assert len(problems) == 1, note
        assert "quote not found in the full text" in problems[0] and REWORDED[:40] in problems[0]


def test_a_second_quote_from_another_section_fails():
    note = f'- Strictness decides: "{RIGHT}" and "{ELSEWHERE}" (SOURCED, [Evaluating]({PAPER}), §3.2).\n'
    problems, _, _ = check(note)
    assert len(problems) == 1 and "not in '3.2 Results'" in problems[0] and ELSEWHERE[:40] in problems[0]


def test_every_quote_in_its_cited_section_passes_and_the_claim_counts_once():
    note = f'- Strictness decides: "{RIGHT}" and "depending only on the verifier’s strictness" (SOURCED, [E]({PAPER}), §3.2).\n'
    problems, notes, counts = check(note)
    assert problems == [] and notes == []
    assert counts["n.md"] == {"claims": 1, "quoted": 1, "quotes": 2, "abstract-only": 0, "in full text": 1}


def test_a_claim_problem_that_is_not_about_a_quote_is_reported_once():
    note = f'- Strictness decides: "{RIGHT}" and "{REWORDED}" (SOURCED, [Evaluating Citation Faithfulness]({PAPER})).\n'
    problems, _, _ = check(note)
    assert len(problems) == 1 and "no locator" in problems[0]


def test_a_repeated_quote_is_one_quote():
    note = f'- "{RIGHT}", that is, "{RIGHT}" (SOURCED, [Evaluating Citation Faithfulness]({PAPER}), §3.2).\n'
    [c] = citecheck.claims(Path("n.md"), note)
    assert c.quotes() == (RIGHT,)


def test_the_kind_of_a_claim_reads_every_quote_inside_its_citation():
    """A numeric second quote makes the claim numeric: the abstract cannot back it when the paper is reachable."""
    words = "Verifiers disagree on which citations to flag"
    note = f'- Verifiers vary (SOURCED, [E]({PAPER}), abstract, "{words}"; "a matched catch rate of 0.9 on the gold set").\n'
    [c] = citecheck.claims(Path("n.md"), note)
    assert c.kind() == "numeric"


def test_every_page_quote_is_checked_against_the_page():
    good = "GitHub Actions usage is free for self-hosted runners"
    bad = "self-hosted runners cost nothing at all"
    for first, second in ((good, bad), (bad, good)):
        note = f'- Free: "{first}" and "{second}" (SOURCED, [Billing]({DOCS}), GitHub Docs).\n'
        found = citecheck.claims(Path("n.md"), note, pages=True)
        problems, _ = citecheck.check_pages(found, lambda _u: (page(), ""))
        assert len(problems) == 1 and bad in problems[0]
    note = f'- Free: "{good}" and "Words about storage. Words about storage." (SOURCED, [Billing]({DOCS})).\n'
    assert citecheck.check_pages(citecheck.claims(Path("n.md"), note, pages=True), lambda _u: (page(), "")) == ([], [])


def test_a_part_after_a_semicolon_with_its_own_label_or_link_is_not_this_sources():
    other = "an owner's guess that is not in the paper"
    for tail in (f'BELIEVED, "{other}"', f'SOURCED, [Billing]({DOCS}), "{other}"'):
        note = f'- Strictness decides (SOURCED, [Evaluating]({PAPER}), §3.2, "{RIGHT}"; {tail}).\n'
        [c] = citecheck.claims(Path("n.md"), note)
        assert c.quotes() == (RIGHT,)
        assert check(note)[0] == []


def test_a_quote_in_an_earlier_sentence_is_not_a_second_quote_of_the_next_citation():
    """Found by the --all run: an earlier sentence's quote belongs to a source cited before it, or to none."""
    for lead in ("Reads default to", "Not, e.g. here, but it is", 'It says "one. Two three" and'):
        note = (
            f'- Docs (SOURCED, [Docs]({DOCS})). {lead} "most of the machine, including credential files". '
            f'They measured "{RIGHT}" internally (SOURCED, [E]({PAPER}), §3.2).\n'
        )
        [c] = citecheck.claims(Path("n.md"), note)
        assert c.quotes() == (RIGHT,), lead
    # a sentence break inside a quote does not cut the sentence
    note = f'- Strictness decides: "{REWORDED}. And more" and "{RIGHT}" (SOURCED, [E]({PAPER}), §3.2).\n'
    [c] = citecheck.claims(Path("n.md"), note)
    assert set(c.quotes()) == {f"{REWORDED}. And more", RIGHT}


def test_a_quote_before_or_inside_an_aside_of_the_sentence_is_the_asides():
    """Found by the --all run: issue-pr-automation.md:119 '"an extended version of BM25F" (§2.3), ...: "<q>" (SOURCED,
    ..., §5.2)' and reading-due-diligence.md:131 '(architecture-consolidation.md:33, "an RCT with 151 participants")'."""
    for aside in (f'"{ELSEWHERE}" (§3.1), and', f'(other.md:33, "{ELSEWHERE}") and'):
        note = f'- REP, which uses {aside} won: "{RIGHT}" (SOURCED, [E]({PAPER}), §3.2).\n'
        [c] = citecheck.claims(Path("n.md"), note)
        assert c.quotes() == (RIGHT,), aside
        assert check(note)[0] == []
    # one after the aside is still the citation's
    note = f'- REP (n = 6) won: "{RIGHT}" and "{REWORDED}" (SOURCED, [E]({PAPER}), §3.2).\n'
    assert len(check(note)[0]) == 1


WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz.,%0123456789", min_size=4, max_size=9)
SPAN = st.lists(WORD, min_size=3, max_size=8).map(" ".join)


@given(before=st.lists(SPAN, max_size=4), inside=st.lists(SPAN, max_size=4), joiner=st.sampled_from([", ", "; "]))
def test_every_quote_in_the_citing_sentence_and_its_citation_is_kept_once(before, inside, joiner):
    """Lowercase words never start a sentence, so every quote here is the claim's, wherever it sits."""
    lead = " and ".join(f'"{q}"' for q in before)
    tail = "".join(f'{joiner}"{q}"' for q in inside)
    note = f"- It found {lead} (SOURCED, [E]({PAPER}), §3.2{tail}).\n"
    [c] = citecheck.claims(Path("n.md"), note)
    assert sorted(c.quotes()) == sorted(dict.fromkeys(before + inside))
