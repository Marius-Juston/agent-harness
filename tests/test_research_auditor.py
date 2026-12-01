"""The research-auditor's full audit of table, figure, equation, algorithm and numeric claims (#702), and the severity
and reading rules for numeric claims (#726)."""

from devkit import checks, fixloop, frontmatter
from devkit.paths import root

AUDITOR = root() / "plugins/harness-ops/agents/research-auditor.md"
AUDITED_LINE = '<locator> "<claim>" (read: <section>)'  # #726: each verdict names the section it was read in


def test_the_auditor_audits_every_located_or_numeric_claim_in_full_and_samples_the_rest():
    """#702: a wrong number from a table or a mistranscribed algorithm is the error a reader cannot catch, so every
    such claim is re-read in the source (LaTeX first, the rendered page for a figure or a PDF-only paper) and its
    verdict listed in the review; the sample of at least 8 covers the other claims (#698 measured the text loss)."""
    _, body = frontmatter.read(AUDITOR)
    sample = body.split("\n2. ", 1)[1].split("\n3. ", 1)[0]
    head = sample.split("\n", 1)[0]
    assert "at least 8" in head and "other" in head
    full, rest = head.split(";", 1)  # #714: the full-audit rule leads step 2, the sample rule follows
    assert full.startswith("Audit in full every claim")
    assert all(loc in full for loc in ("Table", "Fig.", "Eq.", "Algorithm")) and "a number" in full
    assert "at least 8" in rest
    read = next(x for x in sample.splitlines() if "re-read" in x)
    assert "LaTeX source first" in read and "`get_paper_latex_section`" in read
    assert "rendered page" in read and "PDF-only" in read and "figure" in read
    review = body.split("Post every round", 1)[1]
    assert "every fully audited claim (all numeric ones) with the section read and its verdict" in review
    assert f"{AUDITED_LINE}: supports|partly supports|does not support|unsourced" in review


def test_the_per_claim_verdicts_sit_under_an_audited_heading_not_as_bullets():
    """#714: a bullet in a verdict review reads as a finding, so the per-claim lines follow an `Audited:` line and are
    not bullets; every bullet in the template is a tagged finding."""
    _, body = frontmatter.read(AUDITOR)
    template = body.split("<<'VERDICT_END'\n", 1)[1].split("\nVERDICT_END", 1)[0].splitlines()
    claims = [i for i, x in enumerate(template) if x.startswith(f"{AUDITED_LINE}: supports|")]
    assert claims and template[claims[0] - 1] == "Audited:"
    assert all(fixloop.FINDING_TAG.match(x) for x in template if x.lstrip().startswith(("-", "*")))


def test_a_wrong_number_n_population_condition_or_version_is_blocking():
    """#726: the #708 pilot caught 7 of 9 planted errors but tagged two wrong-N plants Nit, and a Nit never sends a
    note back (r2-audit-pilot.md §5): a partly-supported claim whose fault is the value or its setting is Blocking."""
    _, body = frontmatter.read(AUDITOR)
    blocking = next(x for x in body.splitlines() if x.startswith("- **Blocking**"))
    rule = blocking.split("**partly supports**", 1)[1].split(";", 1)[0]
    assert all(f in rule for f in ("wrong number", "N,", "population", "condition", "paper version"))


def test_a_numeric_claim_is_held_only_after_its_body_section_is_read_and_reported_before_the_comparison():
    """#726: both pilot misses were coverage (a paper never fetched, a claim held after §1 when §3.3 decides it), and
    a verifier that sees the claim tends to confirm it, so it answers an open question first (chain-of-verification,
    Dhuliawala et al. 2024 §4.3, cited in reading-due-diligence.md)."""
    _, body = frontmatter.read(AUDITOR)
    lines = body.split("\n2. ", 1)[1].split("\n3. ", 1)[0].splitlines()
    first = next(i for i, x in enumerate(lines) if "Answer first" in x)
    answer = lines[first]
    assert "before holding a numeric claim" in answer
    assert "its cited body section (never the abstract alone)" in answer
    assert all(f in answer for f in ("value", "N", "population", "conditions", "paper version"))
    assert answer.index("write what") < answer.index("reports (") < answer.index("only then compare it with the claim")
    decide = next(i for i, x in enumerate(lines) if "decide: it **supports**, **partly supports**" in x)
    assert first < decide  # the section's own answer is on the page before the verdict is weighed


def test_the_auditor_stays_within_its_word_budget():
    assert checks.measured_words()["plugins/harness-ops/agents/research-auditor.md"] <= 600


def test_a_read_from_plot_claim_is_checked_on_its_rendered_page_and_an_imprecise_value_is_blocking():
    """#772: a value read off a figure has no text to re-read, so the auditor renders the cited page (#700's
    `dev lit read --page`) and reads the figure itself; a value off by more than the precision the note states is a
    wrong number, so Blocking."""
    _, body = frontmatter.read(AUDITOR)
    sample = body.split("\n2. ", 1)[1].split("\n3. ", 1)[0]
    read = next(x for x in sample.splitlines() if "re-read" in x)
    assert "`read-from-plot`" in read and "`uv run dev lit read <id> --page <n>`" in read and "read the figure" in read
    blocking = next(x for x in body.splitlines() if x.startswith("- **Blocking**"))
    assert "`read-from-plot` value off by more than its stated precision" in blocking
