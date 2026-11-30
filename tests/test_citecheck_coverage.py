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
    monkeypatch.setattr(citecheck, "arxiv_titles", lambda ids: dict.fromkeys(ids, "Evaluating Citation Faithfulness"))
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


@settings(max_examples=200, deadline=None)
@given(
    parts=st.lists(
        st.tuples(st.booleans(), st.sampled_from(["", "SOURCED", "BELIEVED", "VERIFIED"])), min_size=1, max_size=6
    )
)
def test_each_link_takes_its_own_parts_label_else_the_first_of_the_linkless_parts_after_it(parts):
    """Any ';'-separated citation: a link's label is the first one in its own part or in the link-less parts that
    follow it up to the next link (a lone label of the block otherwise, as before)."""
    text, links = "", 0
    for has_link, label in parts:
        link = f"[P{links}](https://arxiv.org/abs/2601.{links:05d})" if has_link else "x"
        text += ("; " if text else "") + ", ".join(x for x in (label, link) if x)
        links += has_link
    distinct = {label for _, label in parts if label}
    want = []
    for i, (has_link, label) in enumerate(parts):
        if not has_link:
            continue
        span = [label]
        for h, lab in parts[i + 1 :]:
            if h:
                break
            span.append(lab)
        own = next((x for x in span if x), "")
        want.append((own or (next(iter(distinct)) if len(distinct) == 1 else "")) == "SOURCED")
    got = {c.ident for c in found(f"- A claim ({text}).\n")}
    sourced = [f"2601.{i:05d}" for i, w in enumerate(want) if w]
    assert got == set(sourced)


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


def test_an_unlabelled_numeric_link_is_a_problem_on_a_touched_line_and_a_note_elsewhere(tmp_path, monkeypatch):
    problems, notes = check(tmp_path, monkeypatch, BODY, changed={5})
    [bad] = [p for p in problems if "no label" in p]
    assert bad.startswith(f"n.md:5: {URL}: a paper link beside a number has no label in its citation")
    assert any("n.md:11:" in n and "no label" in n and "untouched line" in n for n in notes)
    problems, _ = check(tmp_path, monkeypatch, BODY, changed=None)
    assert len([p for p in problems if "no label" in p]) == 2
