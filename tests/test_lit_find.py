"""`dev lit read <id> --find '<quote>'` gives cite-check's own verdict on a quote, with where it sits (#862). No
network."""

import gzip

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import cli, frontmatter, fulltext, litfind
from tests.test_fulltext import Net, client, pdf_bytes
from tests.test_lit_eprint import MAIN, PRINTED, RESULTS, arxiv_api, tar_gz
from tests.test_lit_pages import AX
from tests.test_lit_reach import client as pdf_client
from tests.test_plugin import PLUGIN

ID = "2607.00001"
FILLER = "padding words for a full paper " * 250
# #862's case: each quote began after a line break, so a one-line grep for it found nothing
HTML = f"""<html><body><article>
<h2>1 Introduction</h2><p>We study alarms.
Operators stop trusting automation
that raises false alarms, the well-
known cry-wolf effect.</p>
<h2>2 Results</h2><p>The miss rate fell from 0.27 to 0.30 across
six verifiers.</p><p>{FILLER}</p>
</article></body></html>"""


def html_client(tmp_path):
    return client(tmp_path, Net({f"https://arxiv.org/html/{ID}": (200, HTML.encode())}))


def test_a_quote_after_a_line_break_is_found_with_its_section_and_context(tmp_path):
    q = "Operators stop trusting automation that raises false alarms, the well-known cry-wolf effect."
    code, out = litfind.paper(html_client(tmp_path), ID, [q])
    assert code == 0 and out.splitlines() == [
        f"found: {q[:80]!r}... in 1 Introduction".replace("'...", "...'"),
        f"  1 Introduction We study alarms. {' '.join(q.split()).replace('well-known', 'well- known')}",
    ], out


def test_each_quote_is_reported_and_one_missing_exits_1(tmp_path):
    found, made_up, short = "miss rate fell from 0.27 to 0.30", "the miss rate fell to zero", "fell"
    code, out = litfind.paper(html_client(tmp_path), ID, [found, made_up, short])
    lines = out.splitlines()
    assert code == 1 and lines[0] == f"found: {found!r} in 2 Results"
    assert lines[1] == "  2 Results The miss rate fell from 0.27 to 0.30 across six verifiers. padding words for a full paper padding words for a full paper padding words f..."  # fmt: skip
    assert lines[2] == f"not found: {made_up!r} in https://arxiv.org/html/{ID}"
    assert lines[3].startswith("too short: 'fell'")


def test_section_limits_the_search_and_an_unknown_one_prints_the_outline(tmp_path):
    q = "miss rate fell from 0.27 to 0.30"
    code, out = litfind.paper(html_client(tmp_path), ID, [q], "1")
    assert code == 1 and out.splitlines() == [
        f"not found: {q!r} in 1 Introduction of https://arxiv.org/html/{ID}",
        f"  but in https://arxiv.org/html/{ID} at 2 Results: cite it there",
    ]
    assert litfind.paper(html_client(tmp_path), ID, [q], "2")[0] == 0
    code, out = litfind.paper(html_client(tmp_path), ID, [q], "9")
    assert code == 1 and "not in the outline" in out and "2 Results (" in out


def test_a_locator_cite_check_cannot_take_is_rejected_not_found(tmp_path):
    """#882 review nit: a quote over two sections, or in the front matter, has no locator cite-check accepts."""
    html = HTML.replace("<h2>1 Introduction</h2><p>We study alarms.", "<p>Front words of the paper.</p>"
                        "<h2>1 Introduction</h2><p>We study alarms.")  # fmt: skip
    c = client(tmp_path, Net({f"https://arxiv.org/html/{ID}": (200, html.encode())}))
    code, out = litfind.paper(c, ID, ["Front words of the paper"])
    assert code == 1 and out.startswith("rejected: 'Front words of the paper' in (front matter): "), out
    code, out = litfind.paper(c, ID, ["the well-known cry-wolf effect. 2 Results The miss rate"])
    assert code == 1 and "in across sections: " in out and out.startswith("rejected:"), out


def test_no_full_text_exits_1(tmp_path):
    code, out = litfind.paper(client(tmp_path, Net({})), "2601.00009", ["any quote at all here"])
    assert code == 1 and out.startswith("no full text for 2601.00009") and "`abstract-only`" in out


# ---- --source: cite-check judges the HTML (or PDF) full text, and the LaTeX only for a cell locator ----

# #882 review's probe: sentences written one way in the LaTeX and another in the HTML cite-check reads
PROBE = (
    "As shown by \\citet{smith20}, the rate model wins on cost in every run. "
    "Table~\\ref{tab:bleu} reports the rate model's cost against all baselines. "
    "We set $\\lambda_{\\text{reg}}=0.5$ for every reported experiment here."
)
TEX = MAIN.replace(
    "We compare models.", "We compare models; \\emph{Sieve} cuts\ncost by 54\\% on \\ours{} runs. " + PROBE
)
SRC_HTML = f"""<html><body><article>
<h2>1 Introduction</h2><p>We compare models; <em>Sieve</em> cuts
cost by 54% on Sieve runs. As shown by Smith et al. (2020), the rate model wins on cost in every run.
Table 2 reports the rate model's cost against all baselines.
We set λ_reg=0.5 for every reported experiment here.</p>
<h2>2 Method</h2><p>{FILLER}</p>
</article></body></html>"""


def source_client(tmp_path, html: str = SRC_HTML):
    blob = tar_gz({"main.tex": TEX.encode(), "results.tex": RESULTS.encode()})
    answers = {f"https://arxiv.org/e-print/{ID}": (200, blob), f"https://arxiv.org/html/{ID}": (200, html.encode())}
    # its PDF prints the source's Table 2, which confirms the number cite-check holds the cells of (#851)
    answers[f"https://arxiv.org/pdf/{ID}"] = (200, pdf_bytes("\n".join(PRINTED).splitlines()))
    return client(tmp_path, Net(answers), get=arxiv_api())  # MAIN's \\title is arXiv's (#916)


def test_source_judges_a_prose_quote_against_the_html_across_a_line_break(tmp_path):
    code, out = litfind.source(source_client(tmp_path), ID, ["Sieve cuts cost by 54% on Sieve runs"])
    assert code == 0 and out.splitlines()[0].endswith("in 1 Introduction"), out


@pytest.mark.parametrize(
    ("quote", "latex"),
    [
        ("As shown by \\citet{smith20}, the rate model wins on cost", True),
        ("As shown by , the rate model wins on cost in every run", False),  # Source.plain may drop \citet
        ("Table~\\ref{tab:bleu} reports the rate model's cost against all baselines", True),
        ("We set \\lambda_{\\text{reg}}=0.5 for every reported experiment", True),
        ("cuts cost by 54\\% on \\ours{} runs", True),
    ],
)
def test_a_quote_only_the_latex_source_holds_is_never_found(tmp_path, quote, latex):
    """#882 review, Blocking 1 (probe_source.py): cite-check checks a prose quote against the HTML, never the LaTeX,
    so --source --find agrees with fulltext.contains over the HTML on every probe sentence."""
    assert not fulltext.contains(SRC_HTML, quote)
    code, out = litfind.source(source_client(tmp_path), ID, [quote])
    lines = out.splitlines()
    assert code == 1 and lines[0] == f"not found: {quote!r} in https://arxiv.org/html/{ID}", out
    only = (
        f"  in the LaTeX source only (1 Introduction): cite-check checks https://arxiv.org/html/{ID} and will not "
        "find this quote; quote the HTML/PDF wording"
    )
    assert lines[1:] == ([only] if latex else [])


def test_source_judges_a_table_row_by_its_cells_as_cite_check_does(tmp_path):
    row = "Rate model | 3.5% | 4%"
    code, out = litfind.source(source_client(tmp_path), ID, [row])
    assert code == 0 and out.splitlines() == [f"found: {row!r} in Table 2", "  Rate model | 3.5% | 4% |  | "], out
    code, out = litfind.source(source_client(tmp_path), ID, [row], "Table 1")  # numbers not in Table 1's cells
    assert code == 1 and out.startswith(f"rejected: {row!r} in Table 1: 3.5, 4 not in the cells of Table 1"), out
    assert litfind.source(source_client(tmp_path), ID, [row], "Table 2")[0] == 0
    code, out = litfind.source(source_client(tmp_path), ID, [row], "9")
    assert code == 1 and "not in the outline" in out


def test_source_without_an_eprint_exits_1(tmp_path):
    blob = gzip.compress(b"%PDF-1.5 ...", mtime=0)
    answers = {f"https://arxiv.org/e-print/{ID}": (200, blob), f"https://arxiv.org/html/{ID}": (200, HTML.encode())}
    code, out = litfind.source(client(tmp_path, Net(answers)), ID, ["any quote at all here"])
    assert code == 1 and out.startswith(f"no LaTeX source for {ID}")


def test_a_transient_failure_says_try_again_later(tmp_path):
    c = client(tmp_path, Net({f"https://arxiv.org/html/{ID}": (503, b"")}))
    for find in (litfind.paper, litfind.source):
        code, out = find(c, ID, ["any quote at all here"])
        assert code == 1 and "try again later" in out
    answers = {f"https://arxiv.org/html/{ID}": (200, HTML.encode()), f"https://arxiv.org/e-print/{ID}": (503, b"")}
    code, out = litfind.source(client(tmp_path / "e", Net(answers)), ID, ["any quote at all here"])
    assert code == 1 and out.startswith(f"no LaTeX source for {ID} now")


# ---- --page: the page's text layer locates, cite-check's full text decides ----

PDF = pdf_bytes(["Figure 3: reward over training steps", "PPO reaches 0.62 after", "1M steps in all three runs"])
PPO = "1707.06347"
PAGE_HTML = (
    "<html><body><article><h2>1 Results</h2><p>Figure 3: reward over training steps.</p><p>"
    + "padding words for a full paper " * 250
    + "</p></article></body></html>"
)


def page_client(tmp_path, html: str = PAGE_HTML):
    return pdf_client(tmp_path, {f"https://arxiv.org/html/{PPO}": (200, html), AX: (200, PDF)})[0]


def test_a_quote_only_the_pdf_page_holds_is_never_found(tmp_path):
    """#882 review, Blocking 2 (probe_page.py): figure text on the page is not in the HTML cite-check checks."""
    q = "PPO reaches 0.62 after 1M steps"
    code, out = litfind.page(page_client(tmp_path), PPO, [q], 1)
    lines = out.splitlines()
    assert code == 1 and lines[0].startswith(f"rejected: {q!r} in p. 1: quote not found in the full text"), out
    assert lines[1].startswith(f"  in p. 1's text layer of {AX} only (p. 1): cite-check checks https://arxiv.org/html")


def test_page_finds_a_quote_both_the_page_and_the_full_text_hold(tmp_path):
    c = page_client(tmp_path)
    code, out = litfind.page(c, PPO, ["Figure 3: reward over training steps"], 1)
    assert code == 0 and out.splitlines()[0].endswith("in p. 1"), out
    code, out = litfind.page(c, PPO, ["PPO reaches 0.99 after 1M"], 1)
    assert code == 1 and out == f"not found: 'PPO reaches 0.99 after 1M' in p. 1's text layer of {AX}"
    code, out = litfind.page(c, PPO, ["any quote at all here"], 2)
    assert code == 1 and "no text for page 2" in out


def test_a_quote_off_the_page_names_where_the_full_text_holds_it(tmp_path):
    html = PAGE_HTML.replace("<h2>1 Results", "<h2>2 Training</h2><p>Each run lasted ten hours.</p><h2>1 Results")
    code, out = litfind.page(page_client(tmp_path, html), PPO, ["Each run lasted ten hours"], 1)
    assert code == 1 and out.splitlines()[1] == f"  but in https://arxiv.org/html/{PPO} at 2 Training: cite it there"


def test_find_is_a_repeatable_read_option_on_each_kind_of_read(tmp_path, monkeypatch, capsys):
    a = cli.build().parse_args(["lit", "read", ID, "--find", "a b c", "--find", "d e f", "--source"])
    assert a.find == ["a b c", "d e f"] and a.source
    q = "miss rate fell from 0.27 to 0.30"
    monkeypatch.setattr(cli.lit, "client", lambda: html_client(tmp_path / "html"))
    assert cli.run_lit(cli.build().parse_args(["lit", "read", ID, "--find", q, "--section", "2"])) == 0
    assert capsys.readouterr().out.startswith(f"found: {q!r} in 2\n")
    monkeypatch.setattr(cli.lit, "client", lambda: source_client(tmp_path / "src"))
    assert cli.run_lit(cli.build().parse_args(["lit", "read", ID, "--source", "--find", "Rate model | 3.5% | 4%"])) == 0
    assert "in Table 2\n" in capsys.readouterr().out
    c = page_client(tmp_path / "pdf")
    monkeypatch.setattr(cli.lit, "client", lambda: c)
    assert cli.run_lit(cli.build().parse_args(["lit", "read", PPO, "--page", "1", "--find", q])) == 1
    assert capsys.readouterr().out.startswith(f"not found: {q!r} in p. 1's text layer of {AX}")


# ---- the match's place, for context ----

WORD = st.text(alphabet="abcdefghij", min_size=1, max_size=6)


@settings(max_examples=60, deadline=None)
@given(st.lists(WORD, max_size=30), st.lists(WORD, min_size=3, max_size=8), st.lists(WORD, max_size=30),
       st.lists(st.sampled_from([" ", "\n", "  \n "]), min_size=8, max_size=8))  # fmt: skip
def test_a_quote_broken_anyhow_by_whitespace_is_found_and_its_span_holds_it(before, quote, after, gaps):
    text = " ".join(before) + "\n" + "".join(w + g for w, g in zip(quote, gaps, strict=False)) + " ".join(after)
    q = " ".join(quote)
    hit = litfind.locate([("s", text)], q)
    assert hit is not None and hit[0] == "s"
    start, end = litfind.span(text, q)
    assert fulltext.contains(text[start:end], q)


def test_the_span_is_the_quote_exactly_and_context_cuts_either_side():
    """#882 review nit: pin the context of a quote mid-text, so span's two searches are each held to their bound."""
    text = "x" * 300 + " alpha beta gamma delta " + "y" * 300
    start, end = litfind.span(text, "alpha beta gamma delta")
    assert text[start:end] == "alpha beta gamma delta"
    assert litfind.context(text, start, end, 20) == "...xxxxxxxxx alpha beta gamma delta yyyyyyyyy..."
    assert litfind.span("ab well-\nknown cd ef", "well-known cd ef") == (3, 20)


def test_the_researcher_and_auditor_check_quotes_with_find_not_grep():
    """DONE WHEN: both agents' read step names --find where an agent reached for grep."""
    for rel, step in (
        ("researcher.md", "**Read papers, not abstracts.**"),
        ("research-auditor.md", "re-read the cited"),
    ):
        _, body = frontmatter.read(PLUGIN / "agents" / rel)
        line = next(x for x in body.splitlines() if step in x)
        assert "--find '<quote>'`, never grep" in line, rel


def test_a_quote_over_a_section_boundary_is_found_across_sections():
    hit = litfind.locate([("1 Intro", "one two three"), ("2 Method", "four five six")], "two three four five")
    assert hit == ("across sections", "one two three four five six")


def test_page_text_is_none_for_a_page_out_of_range_a_broken_pdf_or_a_timeout():
    assert litfind.page_text(PDF, 1) and litfind.page_text(PDF, 0) is None and litfind.page_text(PDF, 2) is None
    assert litfind.page_text(PDF, litfind.fulltext.MAX_PAGES + 1) is None
    assert litfind.page_text(b"%PDF-1.4 broken", 1) is None
    assert litfind.page_text(PDF, 1, seconds=1e-6) is None
