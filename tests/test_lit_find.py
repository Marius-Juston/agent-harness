"""`dev lit read <id> --find '<quote>'` checks a quote with cite-check's own matching (#862). No network."""

import gzip

from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import cli, frontmatter, fulltext, litfind
from tests.test_fulltext import Net, client, pdf_bytes
from tests.test_lit_eprint import MAIN, RESULTS, tar_gz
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
    lines = out.splitlines()
    assert code == 0 and lines[0].startswith("found: 'Operators stop") and lines[0].endswith("in 1 Introduction")
    assert "We study alarms. Operators stop trusting automation" in lines[1] and "cry-wolf effect." in lines[1]


def test_each_quote_is_reported_and_one_missing_exits_1(tmp_path):
    found, made_up, short = "miss rate fell from 0.27 to 0.30", "the miss rate fell to zero", "fell"
    code, out = litfind.paper(html_client(tmp_path), ID, [found, made_up, short])
    lines = out.splitlines()
    assert code == 1 and lines[0].endswith("in 2 Results") and "0.27 to 0.30 across six" in lines[1]
    assert lines[2] == f"not found: {made_up!r} in https://arxiv.org/html/{ID}"
    assert lines[3].startswith("too short: 'fell'")


def test_section_limits_the_search_and_an_unknown_one_prints_the_outline(tmp_path):
    q = "miss rate fell from 0.27 to 0.30"
    code, out = litfind.paper(html_client(tmp_path), ID, [q], "1")
    assert code == 1 and out.startswith("not found") and "in 1 Introduction of" in out
    assert litfind.paper(html_client(tmp_path), ID, [q], "2")[0] == 0
    code, out = litfind.paper(html_client(tmp_path), ID, [q], "9")
    assert code == 1 and "not in the outline" in out and "2 Results (" in out


def test_no_full_text_exits_1(tmp_path):
    code, out = litfind.paper(client(tmp_path, Net({})), "2601.00009", ["any quote at all here"])
    assert code == 1 and out.startswith("no full text for 2601.00009")


# ---- --source ----

TEX = MAIN.replace("We compare models.", "We compare models; \\emph{Sieve} cuts\ncost by 54\\% on \\ours{} runs.")


def source_client(tmp_path):
    blob = tar_gz({"main.tex": TEX.encode(), "results.tex": RESULTS.encode()})
    return client(tmp_path, Net({f"https://arxiv.org/e-print/{ID}": (200, blob)}))


def test_source_finds_a_quote_across_latex_escapes_macros_and_a_line_break(tmp_path):
    code, out = litfind.source(source_client(tmp_path), ID, ["Sieve cuts cost by 54% on Sieve runs"])
    assert code == 0 and out.splitlines()[0].endswith("in 1 Introduction"), out
    code, out = litfind.source(source_client(tmp_path), ID, ["cuts cost by 54\\% on"])  # as the LaTeX writes it
    assert code == 0, out


def test_source_finds_a_table_row_by_its_cells_and_section_names_an_environment(tmp_path):
    row = "Rate model | 3.5% | 4%"
    code, out = litfind.source(source_client(tmp_path), ID, [row])
    assert out.splitlines() == [f"found: {row!r} in Table 2 [tab:bleu]", "  Rate model | 3.5% | 4% |  | "], out
    code, out = litfind.source(source_client(tmp_path), ID, [row], "Table 1")
    assert code == 1 and "not found" in out and "Table 1 [tab:first] of" in out
    assert litfind.source(source_client(tmp_path), ID, [row], "Table 2")[0] == 0
    code, out = litfind.source(source_client(tmp_path), ID, ["BLEU and cost. Empty cells"], "Table 2")
    assert code == 0 and out.splitlines()[0].endswith("in Table 2 [tab:bleu]"), out  # its caption, as prose
    code, out = litfind.source(source_client(tmp_path), ID, [row], "Table 9")
    assert code == 1 and "not in the LaTeX outline" in out


def test_source_without_an_eprint_exits_1(tmp_path):
    blob = gzip.compress(b"%PDF-1.5 ...", mtime=0)
    c = client(tmp_path, Net({f"https://arxiv.org/e-print/{ID}": (200, blob)}))
    code, out = litfind.source(c, ID, ["any quote at all here"])
    assert code == 1 and out.startswith(f"no LaTeX source for {ID}")


# ---- --page ----

PDF = pdf_bytes(["Figure 3: reward over training steps", "PPO reaches 0.62 after", "1M steps in all three runs"])


def test_page_checks_the_quote_against_that_pages_text_layer(tmp_path):
    c, _ = pdf_client(tmp_path / "lit", {AX: (200, PDF)})
    code, out = litfind.page(c, "1707.06347", ["PPO reaches 0.62 after 1M steps", "PPO reaches 0.99 after 1M"], 1)
    lines = out.splitlines()
    assert code == 1 and lines[0].endswith("in p. 1") and "reward over training steps PPO" in lines[1]
    assert lines[2].startswith("not found: 'PPO reaches 0.99") and lines[2].endswith(f"in p. 1 of {AX}")
    code, out = litfind.page(c, "1707.06347", ["PPO reaches 0.62 after 1M steps"], 2)
    assert code == 1 and "no text for page 2" in out


def test_find_is_a_repeatable_read_option_on_each_kind_of_read(tmp_path, monkeypatch, capsys):
    a = cli.build().parse_args(["lit", "read", ID, "--find", "a b c", "--find", "d e f", "--source"])
    assert a.find == ["a b c", "d e f"] and a.source
    q = "miss rate fell from 0.27 to 0.30"
    monkeypatch.setattr(cli.lit, "client", lambda: html_client(tmp_path / "html"))
    assert cli.run_lit(cli.build().parse_args(["lit", "read", ID, "--find", q, "--section", "2"])) == 0
    assert capsys.readouterr().out.startswith(f"found: {q!r} in 2 Results\n")
    monkeypatch.setattr(cli.lit, "client", lambda: source_client(tmp_path / "src"))
    assert cli.run_lit(cli.build().parse_args(["lit", "read", ID, "--source", "--find", "Rate model | 3.5% | 4%"])) == 0
    assert "in Table 2 [tab:bleu]" in capsys.readouterr().out
    c, _ = pdf_client(tmp_path / "pdf", {AX: (200, PDF)})
    monkeypatch.setattr(cli.lit, "client", lambda: c)
    assert cli.run_lit(cli.build().parse_args(["lit", "read", "1707.06347", "--page", "1", "--find", q])) == 1
    assert capsys.readouterr().out.startswith(f"not found: {q!r} in p. 1 of {AX}")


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
    assert litfind.page_text(b"%PDF-1.4 broken", 1) is None
    assert litfind.page_text(PDF, 1, seconds=1e-6) is None
