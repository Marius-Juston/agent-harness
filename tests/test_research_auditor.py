"""The research-auditor's full audit of table, figure, equation, algorithm and numeric claims (#702)."""

from devkit import checks, fixloop, frontmatter
from devkit.paths import root

AUDITOR = root() / "plugins/harness-ops/agents/research-auditor.md"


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
    assert "every fully audited claim with its verdict" in review
    assert '<locator> "<claim>": supports|partly supports|does not support|unsourced' in review


def test_the_per_claim_verdicts_sit_under_an_audited_heading_not_as_bullets():
    """#714: a bullet in a verdict review reads as a finding, so the per-claim lines follow an `Audited:` line and are
    not bullets; every bullet in the template is a tagged finding."""
    _, body = frontmatter.read(AUDITOR)
    template = body.split("<<'VERDICT_END'\n", 1)[1].split("\nVERDICT_END", 1)[0].splitlines()
    claims = [i for i, x in enumerate(template) if x.startswith('<locator> "<claim>": supports|')]
    assert claims and template[claims[0] - 1] == "Audited:"
    assert all(fixloop.FINDING_TAG.match(x) for x in template if x.lstrip().startswith(("-", "*")))


def test_the_auditor_stays_within_its_word_budget():
    assert checks.measured_words()["plugins/harness-ops/agents/research-auditor.md"] <= 600
