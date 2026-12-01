"""#728: cite-check runs checks A, C and B on a note's claims that cite card fields. A claim citing a card needs no
quote of its own; the card's quotes are checked in the paper's sections (the pinned version's), its numbers against
its quotes, and the claim's numbers against the fields it cites. Fixture papers built from the cards, no network."""

import tomllib
from pathlib import Path

import pytest

from devkit import cards, citecheck, config, fulltext
from tests.test_cards import CARDS, CLAIMS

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
