"""A value read off a figure, or a PDF-only paper's rendered page (#700): the page is an image with no text, so
cite-check never quote-checks a `read-from-plot` claim; it holds the claim to a figure and a page and counts it per
note, like `abstract-only`. No network."""

from pathlib import Path

from devkit import citecheck, frontmatter

NOTE = """# Research: x

- PPO's reward plateaus near 0.62 after 1M steps (± 0.02, read at the plot's gridlines) (SOURCED,
  [Proximal Policy Optimization Algorithms](https://arxiv.org/abs/1707.06347), Schulman 2017, Fig. 3, p. 7,
  `read-from-plot`, `single-source`).
  against: "PPO reward plateau replication" → none found
- Off a figure with no page (SOURCED, [A paper](https://arxiv.org/abs/2601.00004), Fig. 2, `read-from-plot`).
- Off a section, not a figure (SOURCED, [A paper](https://arxiv.org/abs/2601.00005), §3.2, p. 4, `read-from-plot`).
"""


def texts_never_asked(ident: str):
    raise AssertionError(f"a read-from-plot claim's full text was fetched ({ident})")


def test_the_tag_and_both_locators_are_read_from_the_citation(tmp_path):
    ppo = citecheck.claims(tmp_path / "n.md", NOTE)[0]
    assert ppo.ident == "1707.06347" and ppo.tags == {"read-from-plot", "single-source"}
    assert ppo.locator == "Fig. 3, p. 7" and ppo.quote == ""


def test_a_read_from_plot_claim_is_counted_never_quote_checked_and_needs_its_figure_and_page(tmp_path):
    found = citecheck.claims(tmp_path / "n.md", NOTE)
    problems, notes, counts = citecheck.check_quotes(found, texts_never_asked)
    assert counts[str(tmp_path / "n.md")] == {
        "claims": 3,
        "quoted": 0,
        "abstract-only": 0,
        "in full text": 0,
        "read-from-plot": 3,
    }
    assert notes == []
    assert len(problems) == 2
    assert all("names its figure and its page (Fig. 3, p. 7)" in p for p in problems)
    assert "n.md:7: https://arxiv.org/abs/2601.00004" in problems[0]
    assert "n.md:8: https://arxiv.org/abs/2601.00005" in problems[1]


def test_an_untouched_read_from_plot_claim_reports_its_problem_as_a_note(tmp_path):
    found = citecheck.claims(tmp_path / "n.md", NOTE)
    problems, notes, _ = citecheck.check_quotes(found, texts_never_asked, strict=lambda c: c.line != 7)
    assert len(problems) == 1 and "2601.00005" in problems[0]
    assert len(notes) == 1 and "2601.00004" in notes[0] and notes[0].endswith(citecheck.UNTOUCHED)


def test_the_note_line_names_the_read_from_plot_count_only_when_a_note_has_one(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, ("Proximal Policy Optimization", 1)))
    note = tmp_path / "n.md"
    note.write_text(NOTE)
    _, _, said = citecheck.check_notes([note], texts=texts_never_asked)
    assert "n.md: 3 claims, 0 quoted, 0 abstract-only, 0 in full text, 3 read-from-plot (SOURCED paper claims)" in said
    plain = citecheck.Claim(Path("m.md"), 1, "https://arxiv.org/abs/2601.00009", "2601.00009", "abstract",
                            "disuse is commonly caused by false alarms", "", frozenset({"abstract-only"}))  # fmt: skip
    _, _, counts = citecheck.check_quotes([plain], lambda _i: (None, "no open-access copy"))
    assert "read-from-plot" not in counts["m.md"]


def test_the_researcher_is_told_the_form_cite_check_holds_a_figure_claim_to():
    """DONE WHEN: a figure claim takes a Fig. locator, a page, the tag and the precision read; a PDF-only paper's
    formula or algorithm is read from its rendered page."""
    _, body = frontmatter.read(Path(__file__).parents[1] / "plugins/harness-ops/agents/researcher.md")
    rule = next(x for x in body.splitlines() if "recommendation-driving claim" in x)
    figure = rule[rule.index("a value read off a figure") :]
    assert "`Fig. 3, p. 7`" in figure and f"`{citecheck.PLOT}`" in figure and "precision (±" in figure
    read = next(x for x in body.splitlines() if "**Read papers, not abstracts.**" in x)
    assert (
        "equations, algorithms" in read
        and "a PDF-only paper's from the PNG `uv run dev lit read <id> --page <n>`" in read
    )
    cited = "- x (SOURCED, [T](https://arxiv.org/abs/1707.06347), Fig. 3, p. 7, `read-from-plot`)."
    problems, _, _ = citecheck.check_quotes(citecheck.claims(Path("n.md"), cited), texts_never_asked)
    assert problems == []
