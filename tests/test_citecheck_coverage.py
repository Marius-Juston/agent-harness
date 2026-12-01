"""#725: cite-check sees every paper claim. A label after a ';' in a citation stays with its link, a claim is
classified from its own words wherever the link sits, and an unlabelled arXiv/DOI link beside a number in body text
is reported. Fixture notes and papers, no network."""

import json
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import citecheck, fulltext

PAPERS = Path(__file__).parent / "fixtures" / "papers"
URL = "https://arxiv.org/abs/2607.00001"
QUOTE = '"the agent answered most of them correctly in our runs"'


def html() -> fulltext.FullText:
    return fulltext.from_markup((PAPERS / "latexml.html").read_text(), "https://arxiv.org/html/2607.00001")


def found(text: str) -> list[citecheck.Claim]:
    return citecheck.claims(Path("n.md"), text)


def check(tmp_path, monkeypatch, text: str, changed=None) -> tuple[list[str], list[str]]:
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(
        citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, ("Evaluating Citation Faithfulness", 1))
    )
    crossref = json.dumps({"message": {"title": ["Agentless"]}})
    monkeypatch.setattr(citecheck, "_get", lambda url, timeout=20: (200, {}, crossref if "crossref" in url else ""))
    note = tmp_path / "n.md"
    note.write_text(text)
    _, problems, notes = citecheck.check_notes(
        [note], texts=lambda ident: (html(), ""), changed=None if changed is None else {note: changed}
    )
    return problems, notes


# ---- (a) a label after a ';' ----


def test_a_label_after_a_semicolon_stays_with_its_link():
    """'(Author 2026, [Title](url), Table 2; SOURCED)': the label sat in a segment of its own, so the claim was lost
    whenever the block held a second label."""
    cite = f"(Zhong 2025, [ImpossibleBench]({URL}), Table 2; SOURCED)"
    [c] = found(f"- Cheating fell to 9 % {QUOTE} {cite}. Most agents cheat (BELIEVED).\n")
    assert c.ident == "2607.00001" and c.locator == "Table 2" and c.quote.startswith("the agent answered")


def test_a_following_part_with_a_link_of_its_own_keeps_its_own_label():
    text = f"- A rate {QUOTE} (SOURCED, [A]({URL}), §3; BELIEVED, [B](https://arxiv.org/abs/2601.00002)).\n"
    assert [c.ident for c in found(text)] == ["2607.00001"]


def test_a_part_without_a_link_before_the_link_does_not_lend_it_a_label():
    """'(READU in §6; Gao 2026, [T](url), abstract; SOURCED)': the leading aside is no source of its own."""
    [c] = found(f"- Rate 28 % {QUOTE} (READU in §6; Gao 2026, [T]({URL}), abstract, 28%; SOURCED). So (BELIEVED).\n")
    assert c.locator == "abstract"


def test_a_part_that_has_a_label_does_not_run_on_into_the_next():
    """'(SOURCED, [T](url), key; VERIFIED, Table 4 "...")': the VERIFIED part's locator and quote are not the paper's."""
    [c] = found(f'- A rate (SOURCED, [T]({URL}), key; VERIFIED, Table 4 "the second quote is right here").\n')
    assert c.locator == "" and c.quote == ""


def test_a_part_without_a_label_runs_on_to_the_label_but_not_past_the_next_link():
    second = "https://arxiv.org/abs/2601.00002"
    [c] = found(f"- Fell to 9 % (Zhong 2025, [T]({URL}); Table 2; SOURCED). Most do (BELIEVED).\n")
    assert c.locator == "Table 2"
    both = found(f"- Fell to 9 % ([A]({URL}); [B]({second}), Table 4; SOURCED). Most do (BELIEVED).\n")
    assert [c.url for c in both] == [second]  # A's part has no label, and B's link ends its run


@settings(max_examples=300, deadline=None)
@given(
    parts=st.lists(
        st.tuples(
            st.booleans(),  # holds a link
            st.sampled_from(["", "SOURCED", "BELIEVED", "VERIFIED"]),
            st.booleans(),  # the label comes after the link
            st.booleans(),  # holds a locator
            st.booleans(),  # holds a quote
        ),
        min_size=1,
        max_size=6,
    )
)
def test_each_link_reads_its_label_locator_and_quote_from_its_part_and_the_unlabelled_run_after_it(parts):
    """Any ';'-separated citation, labels before or after the link: a link's part runs on through the link-less parts
    after it, up to the first with a label when it has none (that one included), up to the next label when it has one
    (#781; that one excluded); its label, locator and quote are the first in that span (the block's lone label
    otherwise, as before), and its quotes all those in the span."""
    pieces, links = [], 0
    for i, (has_link, label, after, loc, quote) in enumerate(parts):
        link = f"[P{links}](https://arxiv.org/abs/2601.{links:05d})" if has_link else "x"
        words = [link, f"§{i + 1}" if loc else "", f'"the quote of part {i} here"' if quote else ""]
        words = [*words, label] if after else [label, *words]
        pieces.append(", ".join(w for w in words if w))
        links += has_link
    distinct = {label for _, label, *_ in parts if label}
    want, n = {}, 0
    for i, (has_link, label, *_) in enumerate(parts):
        if not has_link:
            continue
        span = [i]
        for j in range(i + 1, len(parts)):
            if parts[j][0] or (label and parts[j][1]):
                break
            span.append(j)
            if parts[j][1]:
                break
        own = next((parts[j][1] for j in span if parts[j][1]), "")
        if (own or (next(iter(distinct)) if len(distinct) == 1 else "")) == "SOURCED":
            loc = next((f"§{j + 1}" for j in span if parts[j][3]), "")
            quotes = tuple(f"the quote of part {j} here" for j in span if parts[j][4])
            want[f"2601.{n:05d}"] = (loc, quotes[0] if quotes else "", quotes)
        n += 1
    got = {c.ident: (c.locator, c.quote, c.quotes()) for c in found(f"- A claim ({'; '.join(pieces)}).\n")}
    assert got == want


# ---- (b) a claim's kind from its own words ----


def test_a_claim_whose_link_opens_the_sentence_is_classified_from_its_own_words():
    text = f"- [T]({URL}) (A 2026): on 116 questions {QUOTE}. SOURCED (abstract).\n"
    [c] = found(text)
    assert c.kind() == "numeric"
    problems, _, _ = citecheck.check_quotes([c], lambda _id: (html(), ""))
    assert len(problems) == 1 and "a numeric claim rests on the abstract" in problems[0]


def test_an_aside_in_parentheses_does_not_cut_the_claim_off_its_words():
    """'... ranged from 3 % to 18 % (agreement 0.27-0.30) (SOURCED, [T](url), abstract)': the aside holds no source."""
    text = f"- The rate ranged widely {QUOTE} (an aside) (SOURCED, Goo 2026, [T]({URL}), abstract). Then 12 more.\n"
    [c] = found(text)
    assert c.kind() == "" and c.quote.startswith("the agent answered")
    [c] = found(f"- The rate ranged from 3 % to 18 % (an aside) (SOURCED, Goo 2026, [T]({URL}), abstract).\n")
    assert c.kind() == "numeric"


def test_the_second_link_of_a_citation_shares_the_claims_words_but_not_its_quote():
    """'[A](u1), [B](u2), SOURCED': both rest on the words before the group; a quote is only the first source's."""
    text = (
        f"- Up to 85% under time-based wording {QUOTE} ([Twist 2025]({URL}), §2; "
        "[Djire 2026](https://arxiv.org/abs/2608.22652), abstract, SOURCED).\n"
    )
    first, second = found(text)
    assert first.kind() == second.kind() == "numeric"
    assert second.quote == ""


# The four claims of main's notes the first round of #725 misread (review of #745): a citation holding only a relative
# link, or an aside in an earlier sentence, bounds a claim's words and quote.


def test_a_citation_of_a_script_ends_the_claim_before_it():
    """command-sequences.md:71 and decision-records-and-drift.md:207: the earlier sentence's numbers stay with the
    script or note that measured them."""
    text = (
        "- Of the 583 pairs, our model has -C losing in 434 ([harness-efficiency.md](harness-efficiency.md) §5). "
        'How agents navigate is an interface question: SWE-agent showed that an interface "significantly enhances an '
        f"agent's ability to navigate repositories\" (SOURCED, Yang et al., NeurIPS 2024 ([arXiv 2405.15793]({URL})), "
        "abstract).\n"
        "- One researcher fell back to an older model for 94 of its 145 turns ([cc_versions.py](_scratch/s.py); the "
        f"trigger is not in the record). Hosted-model behaviour can shift (Chen 2023, [T]({URL}), SOURCED abstract).\n"
    )
    first, second = found(text)
    assert first.kind() == "" and first.quote.startswith("significantly enhances")
    assert second.kind() == ""


def test_a_script_citation_in_the_same_sentence_ends_the_claim_too():
    [c] = found(f"- It ran 94 turns ([s.py](_scratch/s.py)); behaviour can shift (SOURCED, [T]({URL}), abstract).\n")
    assert c.kind() == ""
    [c] = found(f"- It ran 94 turns per [s.py](_scratch/s.py), and it can shift (SOURCED, [T]({URL}), abstract).\n")
    assert c.kind() == ""  # the link's target is a citation, not an aside


def test_a_quote_in_an_earlier_sentences_aside_or_before_a_script_citation_is_not_the_claims():
    """decision-records-and-drift.md:201 and :211: two of the `; SOURCED` claims took another sentence's quote."""
    text = (
        '- The sweep found extra stale claims (versions, defaults, "no offline cache", test counts). Semantic '
        f"detectors sit at 28-75% precision (READU in §6; Gao et al. 2026, [T]({URL}), abstract, 28%; SOURCED). "
        "Generated files drift least (VERIFIED counts; effect BELIEVED, no control).\n"
        '- "suite audit due" was shown 80 times and "consolidation review due" 62 times ([lint.py](_scratch/l.py)). '
        "The odds of accepting a reminder fell 30% per reminder (Ancker et al. 2017, "
        "[Effects of workload](https://doi.org/10.1186/s12911-017-0430-8), abstract; SOURCED).\n"
    )
    first, second = found(text)
    assert (first.quote, first.locator, first.kind()) == ("", "abstract", "numeric")
    assert (second.quote, second.locator, second.kind()) == ("", "abstract", "numeric")


def test_a_labelled_parenthesis_ends_the_claim_before_it():
    [c] = found(f'- It said "a quote that is not this one" (BELIEVED), and it rose (SOURCED, [T]({URL}), abstract).\n')
    assert c.quote == "" and c.kind() == ""


def test_a_quote_two_sentences_before_its_citation_is_still_the_claims():
    """harness-metrics.md:61: a quote, then what the paper did, then the citation, with no citation or aside between."""
    text = (
        '- "Repeated runs of the same agent on the same task differ widely in cost". That preprint replays 13,681 '
        f"attempts (SOURCED, Murphy 2026, [Restart Economics]({URL}), abstract).\n"
    )
    [c] = found(text)
    assert c.quote.startswith("Repeated runs") and c.kind() == "numeric"


def test_an_aside_is_skipped_only_in_the_citations_own_sentence():
    """An aside after an earlier citation still ends the claim when it sits in an earlier sentence; one inside the
    citation's sentence does not, even after an earlier link or with a full stop inside the citation."""
    [c] = found(f"- X (BELIEVED). An aside (12 runs) came first. Then it rose (SOURCED, [T]({URL}), abstract).\n")
    assert c.kind() == ""
    [c] = found(f"- See [s.py](_scratch/s.py). Rates went 3 to 18 (aside) (SOURCED, Goo, [T]({URL}), abstract).\n")
    assert c.kind() == "numeric"
    [c] = found(f"- Rates went 3 to 18 (an aside) per run (SOURCED, [T]({URL}), abstract. Read twice).\n")
    assert c.kind() == "numeric"


def test_a_paragraph_that_opens_with_the_quote_keeps_it():
    [c] = found(f'"Repeated runs differ widely in cost" (SOURCED, [T]({URL}), §2).\n')
    assert c.quote == "Repeated runs differ widely in cost"


def test_a_paper_quote_holding_code_reads_it_as_elided_and_a_page_quote_keeps_it():
    text = '- The type matters: "The `Sub` type counts more" (SOURCED, [{}]({}), §2).\n'
    [c] = found(text.format("T", URL))
    assert c.quote == "The … type counts more"
    [page] = citecheck.claims(Path("n.md"), text.format("Docs", "https://example.org/d"), pages=True)
    assert page.quote == "The Sub type counts more"


def test_a_page_link_outside_a_citation_is_not_a_page_claim():
    text = '- [Docs](https://example.org/d) says "the page says so in words" SOURCED.\n'
    assert citecheck.claims(Path("n.md"), text, pages=True) == []


def test_issue_numbers_and_locators_are_not_a_claims_numbers():
    """harness-gap-survey.md:43: 'A red-team set for #509 can borrow ...' is not a numeric claim."""
    [c] = found(f"- A red-team set for #509 can borrow its structure, see §3 (SOURCED, [T]({URL}), abstract).\n")
    assert c.kind() == ""


# ---- (c) an unlabelled arXiv / DOI link beside a number ----

BODY = f"""# Research: x

## 2. Findings

- Grep beat vectors on 116 questions ([Sen 2026]({URL})).
- Grep is a fine default ([Sen 2026]({URL})).
- Cheating fell to 9 % (BELIEVED, [Sen 2026]({URL})).
- Published in 2026 ([Sen 2026]({URL})).
| tool | rate | source |
|---|---|---|
| grep | 61 % | [Sen 2026](https://doi.org/10.1145/3715754) |

## Sources
- Sen et al. 2026, 116 questions, [Is Grep All You Need?]({URL}).

### Papers

- Xia et al. 2025, 3 phases, [Agentless](https://doi.org/10.1145/3715754).
"""


def test_an_unlabelled_paper_link_beside_a_number_in_body_text_is_listed():
    got = citecheck.unlabelled(Path("n.md"), BODY)
    assert [(line, url) for line, _, url in got] == [(5, URL), (11, "https://doi.org/10.1145/3715754")]


def test_a_sources_heading_with_more_words_after_a_comma_is_body_text():
    text = f"## 7. Sources, the index, and what would reopen it\n- Grep won 3 of 4 runs ([Sen 2026]({URL})).\n"
    assert [line for line, _, _ in citecheck.unlabelled(Path("n.md"), text)] == [2]


def test_only_the_links_sentence_counts():
    text = f"- We ran 12 trials. Grep is a fine default ([Sen 2026]({URL})). It took 3 days.\n"
    assert citecheck.unlabelled(Path("n.md"), text) == []
    text = f"- We ran 12 trials. [Sen 2026]({URL}) finds grep a fine default.\n"  # the link opens its sentence
    assert citecheck.unlabelled(Path("n.md"), text) == []
    text = f'- We ran trials. Grep won 12 "times. In" a row ([Sen 2026]({URL})). Done.\n'  # a quote ends no sentence
    assert [line for line, _, _ in citecheck.unlabelled(Path("n.md"), text)] == [1]


def test_a_higher_heading_ends_the_sources_section():
    text = f"## Sources\n- [A]({URL}), 3 runs.\n# Appendix\n- Grep won 3 of 4 runs ([Sen 2026]({URL})).\n"
    assert [line for line, _, _ in citecheck.unlabelled(Path("n.md"), text)] == [4]


def test_an_unlabelled_numeric_link_is_a_problem_on_a_touched_line_and_a_note_elsewhere(tmp_path, monkeypatch):
    problems, notes = check(tmp_path, monkeypatch, BODY, changed={5})
    [bad] = [p for p in problems if "no label" in p]
    assert bad.startswith(f"n.md:5: {URL}: a paper link beside a number has no label attached to it")
    assert any("n.md:11:" in n and "no label" in n and "untouched line" in n for n in notes)
    problems, _ = check(tmp_path, monkeypatch, BODY, changed=None)
    assert len([p for p in problems if "no label" in p]) == 2
