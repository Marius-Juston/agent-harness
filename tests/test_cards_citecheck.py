"""#728: cite-check runs checks A, C and B on a note's claims that cite card fields. A claim citing a card needs no
quote of its own; the card's quotes are checked in the paper's sections (the pinned version's), its numbers against
its quotes, and the claim's numbers against the fields it cites. Fixture papers built from the cards, no network."""

import tomllib
import types
from pathlib import Path

import pytest

from devkit import cards, checks, citecheck, cli, config, fulltext
from tests.test_cards import CARDS, CLAIMS
from tests.test_citecheck import git as run_git

AGAINST = '\n  against: "replication of the finding" → none contrary in 10 results\n'
TITLE = "Echoes of AI: Investigating the Downstream Effects of AI Assistants on Software Maintainability"


def paper(stem: str, skip: tuple[str, ...] = ()) -> fulltext.FullText:
    """A full text whose sections hold each field's quotes where its `at` says, but the fields in `skip`."""
    card = cards.parse(tomllib.loads(CARDS[stem]), Path(f"{stem}.toml"))
    body: dict[str, list[str]] = {}
    for f in card.fields.values():
        for at, q in f.located():
            body.setdefault(at, []).extend([] if f.id in skip else [q])
    filler = "The authors describe their setting in plain words here."
    sections = [(at if at == "Abstract" else f"{at} Section", " ".join([*qs, filler])) for at, qs in body.items()]
    return fulltext.FullText(f"https://arxiv.org/html/{card.ident()}", "html", sections)


def check(tmp_path, monkeypatch, text, stems=("arxiv-2507.00788",), changed=None, skip=(), papers=None):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, (TITLE, 2)))
    (tmp_path / "papers").mkdir(exist_ok=True)
    for stem in stems:
        (tmp_path / "papers" / f"{stem}.toml").write_text(CARDS[stem])
    note = tmp_path / "n.md"
    note.write_text(text)
    asked: list[str] = []

    def read(ident):
        asked.append(ident)
        stem = next(s for s in CARDS if s.removeprefix("arxiv-") == ident.split("v")[0])
        return paper(stem, skip), ""

    _, problems, notes = citecheck.check_notes(
        [note],
        texts=read,
        changed=None if changed is None else {note: changed},
        papers=tmp_path / "papers" if papers is None else papers,
    )
    return problems, notes, asked


def claim(words: str, ids: str, url: str = "https://arxiv.org/abs/2507.00788v2", card="arxiv-2507.00788") -> str:
    return f"# Research: x\n\n- {words} (SOURCED, [{TITLE}]({url}), Borg et al. 2025, §4.1.2; card [{ids}](papers/{card}.toml)).{AGAINST}"


def test_a_claim_citing_card_fields_needs_no_quote_of_its_own_and_passes_when_the_card_holds_it(tmp_path, monkeypatch):
    text = claim("an RCT with 75 participants found 80% power only for large effects", "n-rct, lim1")
    problems, _, asked = check(tmp_path, monkeypatch, text, skip=())
    own = [p for p in problems if p.startswith("n.md")]
    assert own == [], own
    assert set(asked) == {"2507.00788v2"}  # the card's version is the text its quotes are checked in


def test_check_b_through_cite_check_flags_the_wrong_n_on_the_claims_line(tmp_path, monkeypatch):
    problems, _, _ = check(tmp_path, monkeypatch, claim("an RCT with 151 participants found no difference", "e1"))
    [bad] = [p for p in problems if p.startswith("n.md")]
    assert bad.startswith("n.md:3: https://arxiv.org/abs/2507.00788v2: 151 in the claim") and "check B" in bad


@pytest.mark.parametrize(("label", "words", "stem", "ids", "verdict"), CLAIMS, ids=[c[0] for c in CLAIMS])
def test_cite_check_holds_r1s_claims_to_the_prototype_cards(tmp_path, monkeypatch, label, words, stem, ids, verdict):
    text = claim(words, ", ".join(ids), f"https://arxiv.org/abs/{stem.removeprefix('arxiv-')}", stem)
    problems, _, _ = check(tmp_path, monkeypatch, text, stems=(stem,))
    flagged = [p for p in problems if "check B" in p]
    assert bool(flagged) == (verdict in ("wrong N", "superseded version")), (label, flagged)


def test_check_a_names_the_card_field_whose_quote_is_not_in_its_section(tmp_path, monkeypatch):
    problems, _, _ = check(tmp_path, monkeypatch, claim("80% power only for large effects", "lim1"), skip=("lim1",))
    assert any(
        p.startswith("arxiv-2507.00788.toml:lim1: https://arxiv.org/abs/2507.00788v2: quote not found")
        for p in problems
    )


def test_check_a_refuses_a_numeric_field_on_the_abstract_when_the_full_text_is_reachable(tmp_path, monkeypatch):
    problems, _, _ = check(tmp_path, monkeypatch, claim("80% power only for large effects", "lim1"))
    assert any(p.startswith("arxiv-2507.00788.toml:n-all:") and "rests on the abstract" in p for p in problems)


def test_check_c_through_cite_check_names_the_card_and_the_field(tmp_path, monkeypatch):
    text = claim(
        "496 of the reported workflows were exploitable",
        "exploitable",
        "https://arxiv.org/abs/2605.07135",
        "arxiv-2605.07135",
    )
    problems, _, _ = check(tmp_path, monkeypatch, text, stems=("arxiv-2605.07135",))
    assert any(p.startswith("arxiv-2605.07135.toml: exploitable: 95.6, 519") for p in problems), problems


def test_a_card_for_another_paper_a_missing_card_and_a_card_outside_papers_dir_are_refused(tmp_path, monkeypatch):
    other = claim("97.1% of tools smell", "smell", card="arxiv-2602.14878")
    problems, _, _ = check(tmp_path, monkeypatch, other, stems=("arxiv-2602.14878",))
    assert any("is the card of arXiv:2602.14878, but the claim links 2507.00788v2" in p for p in problems)
    problems, _, _ = check(tmp_path, monkeypatch, claim("no difference", "e1", card="arxiv-2999.00001"))
    assert any("card papers/arxiv-2999.00001.toml not found" in p for p in problems)
    problems, _, _ = check(tmp_path, monkeypatch, claim("no difference", "e1"), papers=tmp_path / "elsewhere")
    assert any("a card lives in" in p and "papers_dir" in p for p in problems)


def test_a_card_cited_outside_a_sourced_paper_citation_is_reported(tmp_path, monkeypatch):
    text = "# Research: x\n\nThe effect was small (BELIEVED; card [e1](papers/arxiv-2507.00788.toml)).\n"
    problems, _, _ = check(tmp_path, monkeypatch, text)
    assert problems == ["n.md:3: a card is cited outside a SOURCED paper citation: cite it beside the paper's link"]


def test_a_card_in_the_links_own_part_of_the_citation_counts_too(tmp_path, monkeypatch):
    text = (
        f"# Research: x\n\n- an RCT with 151 participants (SOURCED, [{TITLE}](https://arxiv.org/abs/2507.00788v2), "
        f"§4.1.2, card [e1](papers/arxiv-2507.00788.toml)).{AGAINST}"
    )
    problems, _, _ = check(tmp_path, monkeypatch, text)
    assert any(p.startswith("n.md:3:") and "151" in p for p in problems)


def test_card_problems_on_an_untouched_claim_are_notes(tmp_path, monkeypatch):
    problems, notes, _ = check(tmp_path, monkeypatch, claim("an RCT with 151 participants", "e1"), changed=set())
    assert problems == [] and any("151 in the claim" in n and n.endswith(citecheck.UNTOUCHED) for n in notes)


def test_a_card_cited_by_a_note_is_parsed_once_even_with_two_claims(tmp_path, monkeypatch):
    text = claim("an RCT with 75 participants", "n-rct") + claim("80% power only for large effects", "lim1")[13:]
    problems, _, _ = check(tmp_path, monkeypatch, text)
    assert sum("rests on the abstract" in p and ":n-all:" in p for p in problems) == 1


def test_papers_dir_defaults_to_the_templates_research_folder():
    assert config.parse({}).papers_dir == "docs/research/papers"
    assert config.parse({"papers_dir": "notes/cards"}).papers_dir == "notes/cards"


# ---- review round 1 of #789 ----

DIGIT_FREE = """
paper = "arXiv:2507.00788"
version = "v2"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["Abstract"] }
[design]
value = "experiment with later evolution"
at = "Abstract"
quote = "Experienced developers wrote the code with Copilot"
[[population]]
id = "devs"
value = "experienced developers"
at = "Abstract"
quote = "Experienced developers wrote the code with Copilot"
[[effect]]
id = "easier"
outcome = "ease of evolution"
population = "devs"
given = "later developers, no assistant"
value = "easier to evolve"
at = "Abstract"
quote = "AI-assisted code was easier to evolve by later developers"
[[limitation]]
id = "general"
value = "may not generalise"
at = "Abstract"
quote = "Results may not generalise to other languages"
[[conflicts]]
id = "abstract-vs-body"
value = "the abstract says easier, the body says no difference"
at = ["Abstract", "4"]
quote = ["AI-assisted code was easier to evolve by later developers", "no difference in how easily the code evolved"]
"""


def test_check_a_refuses_any_field_but_a_conflict_at_the_abstract_whatever_its_wording(tmp_path, monkeypatch):
    """The abstract rule keyed on a digit or a method word let a digit-free effect at the abstract pass."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, (TITLE, 2)))
    (tmp_path / "papers").mkdir()
    text = DIGIT_FREE.replace('sections = ["Abstract"]', 'sections = ["Abstract", "4"]')
    (tmp_path / "papers/arxiv-2507.00788.toml").write_text(text)
    abstract = (
        "AI-assisted code was easier to evolve by later developers. Results may not generalise to other languages. "
        "Experienced developers wrote the code with Copilot."
    )
    body = "We found no difference in how easily the code evolved. " + "More words of the body follow here. " * 30
    ft = fulltext.FullText("https://arxiv.org/html/2507.00788v2", "html", [("Abstract", abstract), ("4 Body", body)])
    note = tmp_path / "n.md"
    note.write_text(claim("the code was easier to evolve", "easier"))
    _, problems, _ = citecheck.check_notes([note], texts=lambda i: (ft, ""), papers=tmp_path / "papers")
    refused = {p.split(":")[1] for p in problems if "rests on the abstract" in p}
    assert refused == {"design", "devs", "easier", "general"}, problems
    assert not [p for p in problems if "abstract-vs-body" in p]


def test_a_changed_card_makes_every_claim_citing_it_strict(tmp_path, monkeypatch):
    text = claim("an RCT with 151 participants", "e1")
    card = tmp_path / "papers" / "arxiv-2507.00788.toml"
    problems, _, _ = check(tmp_path, monkeypatch, text, changed=set())  # an untouched claim: notes only
    assert problems == []
    _, problems, _ = citecheck.check_notes(
        [tmp_path / "n.md"],
        texts=lambda i: (paper("arxiv-2507.00788"), ""),
        changed={tmp_path / "n.md": set()},
        papers=tmp_path / "papers",
        cards_changed=[card],
    )
    assert any(p.startswith("n.md:3:") and "151 in the claim" in p for p in problems)


def test_a_changed_card_no_checked_note_cites_still_gets_its_schema_and_check_c(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    card = tmp_path / "papers" / "arxiv-2605.07135.toml"
    card.parent.mkdir()
    card.write_text(CARDS["arxiv-2605.07135"])
    n, problems, _ = citecheck.check_notes([], texts=lambda i: (None, ""), cards_changed=[card])
    assert n == 0
    assert problems == [
        "arxiv-2605.07135.toml: exploitable: 95.6, 519 in what the field states but in none of its quotes (check C): "
        "quote the sentence or cell that gives each number, one quote per number when they sit apart"
    ]


def test_citing_finds_the_notes_that_link_a_card(tmp_path):
    (tmp_path / "papers").mkdir()
    card = tmp_path / "papers/arxiv-2507.00788.toml"
    (tmp_path / "a.md").write_text(claim("no difference", "e1"))
    (tmp_path / "b.md").write_text("# Research: b\n\nno card here\n")
    assert citecheck.citing([tmp_path / "a.md", tmp_path / "b.md"], [card]) == [tmp_path / "a.md"]
    assert citecheck.citing([tmp_path / "a.md"], []) == []


def test_a_branch_editing_only_a_card_fails_cite_check_and_the_gate(tmp_path, monkeypatch, capsys):
    """An edit to a card alone ran no check: cite-check found no changed note and exited 0."""
    monkeypatch.setattr(config, "get", lambda: config.Config())
    run_git(tmp_path, "init", "-q", "-b", "main")
    run_git(tmp_path, "config", "user.email", "t@example.com")
    run_git(tmp_path, "config", "user.name", "t")
    papers = tmp_path / "docs/research/papers"
    papers.mkdir(parents=True)
    (papers / "arxiv-2507.00788.toml").write_text(CARDS["arxiv-2507.00788"])
    (tmp_path / "docs/research/n.md").write_text(claim("an RCT with 75 participants", "n-rct"))
    run_git(tmp_path, "add", ".")
    run_git(tmp_path, "commit", "-qm", "base")
    run_git(tmp_path, "checkout", "-qb", "feature")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, (TITLE, 2)))
    reader = types.SimpleNamespace(full_text=lambda i: (paper("arxiv-2507.00788"), ""))
    monkeypatch.setattr(citecheck.lit, "client", lambda: reader)
    edited = CARDS["arxiv-2507.00788"].replace('value = "75 Phase 2 (RCT)', 'value = "76 Phase 2 (RCT)')
    (papers / "arxiv-2507.00788.toml").write_text(edited)
    code = cli.run(cli.build().parse_args(["cite-check"]))
    out = capsys.readouterr().out
    assert code == 1 and "FAIL arxiv-2507.00788.toml: n-rct: 76 in what the field states" in out
    assert "FAIL n.md:3:" in out and "75 in the claim" in out  # the claim no longer matches its card
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    ran = checks.check_research_notes()
    assert any(p.startswith("docs/research/papers/arxiv-2507.00788.toml: n-rct: 76") for p in ran.problems)
