"""`dev lit read --source` and cite-check against an arXiv e-print's LaTeX (#699). No network: e-prints are built here."""

import gzip
import hashlib
import html
import io
import json
import tarfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import citecheck, cli, eprint, fulltext, lit, titlematch

ID = "2607.00001"
URL = f"https://arxiv.org/e-print/{ID}"

MAIN = r"""\documentclass{article}
\newcommand{\ours}{Sieve}
\begin{document}
\title{A test paper}
\section{Introduction}
We compare models. % a comment with 77.7 in it
\input{results}
\section{Method}
\begin{equation}
  \mathrm{score}(q) = \frac{1}{n}\sum_i s_i \label{eq:score}
\end{equation}
\begin{align}
  a &= b + 1 \\
  c &= d \nonumber \\
  e &= f \tag{*}
\end{align}
\begin{algorithm}
\caption{Greedy pruning}\label{alg:prune}
\begin{algorithmic}
\State keep the 10 best candidates
\end{algorithmic}
\end{algorithm}
\iffalse
\begin{table}\caption{A dropped table}\end{table}
\fi
\end{document}
"""
RESULTS = r"""\begin{table}[t]
\caption{Scores on two test sets.}\label{tab:first}
\begin{tabular}{lcc} \toprule
Model & Set A & Set B \\ \midrule
Base \cite{x} & 12.5 & 30.1 \\
\end{tabular}
\end{table}
\begin{table*}
\centering
\caption{BLEU and cost. Empty cells were not reported.}
\label{tab:bleu}
\resizebox{\linewidth}{!}{
\begin{tabular}{lcccc}
\toprule
\multirow{2}{*}{Model} & \multicolumn{2}{c}{BLEU} & \multicolumn{2}{c}{Cost} \\
\cmidrule(lr){2-3} \cmidrule(lr){4-5}
& EN-DE & EN-FR & EN-DE & EN-FR \\
\hline
Deep Att plus PosUnk \citep{y} & & 39.2 & & $1.0\cdot10^{20}$ \\
%Ghost Model & 99.9 & 98.8 & & \\
\ours{} (big) & \textbf{28.4} & 41.8 & \multicolumn{2}{c}{$2.3\cdot10^{19}$} \\
Rate model & 3.5\% & 4\% & & \\
\bottomrule
\end{tabular}}
\end{table*}
"""


def tar_gz(members: dict[str, bytes]) -> bytes:
    """A gzipped tar of `members`, the same bytes on every run (gzip's header time is 0): test ids stay stable."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)


def paper() -> bytes:
    return tar_gz({"main.tex": MAIN.encode(), "results.tex": RESULTS.encode(), "fig.png": b"\x89PNG" + b"0" * 100})


class Net:
    def __init__(self, answers: dict[str, tuple[int, bytes]]):
        self.answers, self.calls = answers, []

    def __call__(self, url, headers):
        self.calls.append(url)
        status, body = self.answers.get(url, (404, b""))
        return status, {}, body


def arxiv_api(title: str = "A test paper", asked: list[str] | None = None):
    """The arXiv API at the network edge: every id asked for is titled `title` (the main file's \\title must match it,
    #916); any other URL is not found. `asked` gathers the URLs."""

    def get(url, headers):
        (asked if asked is not None else []).append(url)
        if not url.startswith("https://export.arxiv.org/api/query?id_list="):
            return 404, {}, ""
        aid = url.split("id_list=", 1)[1]
        entry = f"<entry><id>http://arxiv.org/abs/{aid}</id><title>{html.escape(title)}</title></entry>"
        return 200, {}, f'<feed xmlns="http://www.w3.org/2005/Atom">{entry}</feed>'

    return get


def client(tmp_path, net: Net, title: str = "A test paper") -> lit.Client:
    clock = [1_000_000.0]
    return lit.Client(
        tmp_path,
        get=arxiv_api(title),
        get_bytes=net,
        clock=lambda: clock[0],
        sleep=lambda s: clock.__setitem__(0, clock[0] + s),
        env={},
    )


# The paper's PDF text layer: it prints the source's Table 1 and 2, Eq. 1 and Algorithm 1 under those numbers, which
# confirms them (#851: the source's numbering never decides alone)
PRINTED = [
    "Table 1: Scores on two test sets.\nTable 2: BLEU and cost. Empty cells were not reported.",
    "score(q) = 1/n∑_i s_i (1)\nAlgorithm 1 Greedy pruning\nkeep the 10 best candidates",
]


def source(pages: list[str] | None = PRINTED) -> eprint.Source:
    tex, why = eprint.files(paper())
    assert why == ""
    main, doc = eprint.document(tex)
    src = eprint.parse(doc, URL, main, len(tex))
    src.printed = fulltext.Printed(f"https://arxiv.org/pdf/{ID}", pages) if pages is not None else None
    return src


# ---- the archive ----


def test_an_eprint_is_read_in_memory_and_only_its_tex_files_kept():
    tex, why = eprint.files(paper())
    assert sorted(tex) == ["main.tex", "results.tex"] and why == ""


def test_a_single_gzipped_tex_file_is_the_main_file():
    tex, why = eprint.files(gzip.compress(MAIN.encode()))
    assert list(tex) == ["main.tex"] and why == ""


@pytest.mark.parametrize(
    ("blob", "why"),
    [
        (b"%PDF-1.5 ...", "is a PDF"),
        (b"PK\x03\x04", "neither a gzipped archive nor a PDF"),
        (gzip.compress(b"%PDF-1.5 ...", mtime=0), "a PDF or over the size cap"),
        (b"\x1f\x8b\x08\x00broken", "does not unpack"),
    ],
)
def test_an_eprint_without_latex_gives_no_files_and_says_why(blob, why):
    tex, said = eprint.files(blob)
    assert tex == {} and why in said


def test_an_archive_that_unpacks_past_the_cap_is_refused(monkeypatch):
    """A decompression bomb stops at MAX_UNPACKED, wherever its .tex files sit."""
    monkeypatch.setattr(eprint, "MAX_UNPACKED", 50_000)
    blob = tar_gz({"pad.bin": b"\0" * 200_000, "main.tex": MAIN.encode()})
    assert len(blob) < 5_000
    tex, why = eprint.files(blob)
    assert tex == {} and "unpacks to over 50000 bytes" in why


def test_a_tex_file_over_its_cap_is_skipped_and_too_many_files_are_refused(monkeypatch):
    monkeypatch.setattr(eprint, "MAX_TEX", 1_000)
    tex, _ = eprint.files(tar_gz({"big.tex": b"x" * 2_000, "main.tex": b"\\begin{document}\\end{document}"}))
    assert list(tex) == ["main.tex"]
    monkeypatch.setattr(eprint, "MAX_MEMBERS", 3)
    tex, why = eprint.files(tar_gz({f"{i}.tex": b"x" for i in range(5)}))
    assert tex == {} and "over 3 files" in why
    monkeypatch.setattr(eprint, "MAX_TEXT", 1_500)
    tex, why = eprint.files(tar_gz({"a.tex": b"x" * 900, "b.tex": b"y" * 900}))
    assert tex == {} and "hold over 1500 bytes" in why


# ---- one document ----


def test_comments_go_but_an_escaped_percent_stays():
    tex = "a % gone\n% whole line\nb 3.5\\% kept % gone\n\\\\% after a line break: gone\nc"
    assert eprint.strip_comments(tex) == "a \nb 3.5\\% kept \n\\\\\nc"


def test_comment_environments_and_iffalse_blocks_go_with_their_nested_conditionals():
    tex = "keep \\begin{comment}x\\end{comment} \\iffalse a \\ifx\\y\\z b \\fi c \\fi d $p \\iff q$"
    assert eprint.strip_comments(tex) == "keep   d $p \\iff q$"
    # \newif declares a conditional's name; it opens nothing, so the \iffalse block still ends at its own \fi
    assert eprint.strip_comments("\\iffalse \\newif\\ifdraft x \\fi kept") == " kept"


def test_inputs_are_resolved_but_a_commented_or_missing_one_is_not():
    files = {
        "ms.tex": "\\begin{document}\\input{sec/a}\n%\\input{b}\n\\include{missing}\\end{document}",
        "sec/a.tex": "A \\input{c}",  # relative to the main file's directory, as LaTeX reads it
        "c.tex": "C",
        "b.tex": "B",
    }
    main, doc = eprint.document(files)
    assert main == "ms.tex" and "A C" in doc and "B" not in doc and "\\include{missing}" in doc


def test_an_input_cycle_ends():
    main, doc = eprint.document({"m.tex": "\\begin{document}\\input{x}\\end{document}", "x.tex": "X\\input{x}"})
    assert main == "m.tex" and doc.count("X") == 1


def test_a_file_input_twice_at_each_level_cannot_grow_the_document_past_its_cap(monkeypatch):
    """Sixteen files each inputting the next one twice would make 2^16 copies of the last; the budget stops it."""
    monkeypatch.setattr(eprint, "MAX_TEXT", 10_000)
    files = {f"f{i}.tex": f"\\input{{f{i + 1}}}\\input{{f{i + 1}}}" for i in range(16)}
    files |= {"f16.tex": "x" * 100, "m.tex": "\\begin{document}\\input{f0}\\end{document}"}
    _, doc = eprint.document(files)
    assert "x" * 100 in doc and len(doc) < 12_000


def test_a_paper_redefining_a_heading_or_caption_macro_is_still_numbered():
    src = eprint.parse(
        "\\renewcommand{\\section}{X}\\newcommand{\\caption}[1]{#1}\\begin{document}\\section{A}"
        "\\begin{table}\\caption{T}\\end{table}\\end{document}",
        URL,
    )
    assert [h for h, _ in src.text.sections] == ["", "1 A"] and src.find("Table 1")


def test_the_main_file_is_the_one_with_a_document_body():
    main, _ = eprint.document({"style.tex": "\\documentclass{x}", "paper.tex": "\\begin{document}hi\\end{document}"})
    assert main == "paper.tex"
    assert eprint.document({"a.tex": "no body"}) == ("", "")


def test_text_never_reads_a_file_from_disk(tmp_path):
    """An \\input left unresolved names a path on this machine: the text converter must not read it."""
    secret = tmp_path / "secret.tex"
    secret.write_text("do-not-read")
    src = eprint.parse(f"\\begin{{document}}\\section{{A}}\\input{{{secret}}}\\end{{document}}", URL)
    assert "do-not-read" not in src.plain(f"\\input{{{secret}}}") + src.outline()


# ---- environments, numbered as LaTeX numbers them ----


def test_floats_are_numbered_by_caption_and_found_by_number_or_label():
    src = source()
    assert [e.name() for e in src.envs if e.kind == "Table"] == ["Table 1 [tab:first]", "Table 2 [tab:bleu]"]
    assert src.find("Table 2") is src.find("Tab. 2") is src.find("tab:bleu") is src.find("\\ref{tab:bleu}")
    assert src.find("Algorithm 1") is src.find("alg:prune") and src.find("Table 3") is None  # the \iffalse table


def test_equations_number_each_numbered_line():
    src = source()
    assert [e.numbers for e in src.envs if e.kind == "Eq."] == [["1"], ["2", "*"]]
    assert src.find("Eq. (1)") is src.find("eq:score") is src.find("Equation 1")
    assert src.find("Eq. 2") is not None and src.find("Eq. 3") is None  # \nonumber and \tag take no number


def test_subfloat_captions_and_appendix_and_section_numbering():
    doc = r"""\documentclass{article}\numberwithin{equation}{section}\begin{document}
\section{One}\begin{equation}x=1\end{equation}
\begin{table}\begin{subtable}{.5\linewidth}\caption{left}\end{subtable}\caption{Both halves}\end{table}
\section*{Unnumbered}
\appendix\section{Extra}\begin{equation}y=2\end{equation}\begin{table}\caption{Late}\end{table}
\end{document}"""
    src = eprint.parse(doc, URL)
    assert [e.name() for e in src.envs] == ["Eq. 1.1", "Table 1", "Eq. A.1", "Table 2"]
    assert [h for h, _ in src.text.sections] == ["", "1 One", "Unnumbered", "A Extra"]


def test_subequations_number_their_lines_a_b_and_captionof_counts_a_table():
    doc = r"""\begin{document}\begin{equation}z\end{equation}
\begin{subequations}\label{eq:pair}\begin{align}p &= 1\\ q &= 2\end{align}\end{subequations}
\begin{equation}r\end{equation}
\begin{minipage}{x}\captionof{table}{Outside a float}\end{minipage}\begin{table}\caption{Next}\end{table}
\end{document}"""
    src = eprint.parse(doc, URL)
    assert [e.name() for e in src.envs] == ["Eq. 1", "Eq. 2 [eq:pair]", "Eq. 2a, 2b", "Eq. 3", "Table 2"]
    pair = src.find("Eq. 2")
    assert pair is not None and pair.rows == [["p = 1"], ["q = 2"]] and src.find("Eq. 2b") is not None


def test_a_table_reads_as_rows_of_cells_with_macros_read_as_text():
    env = source().find("Table 2")
    assert env is not None
    rows = env.rows
    assert ["Deep Att plus PosUnk", "", "39.2", "", "1.0·10^20"] in rows
    assert ["Sieve (big)", "28.4", "41.8", "2.3·10^19"] in rows  # \ours, \textbf, \multicolumn
    assert not any("Ghost" in c for r in rows for c in r)  # a commented-out row


# ---- dev lit read --source ----


def test_lit_read_source_prints_the_outline_then_one_environment_as_written(tmp_path):
    net = Net({URL: (200, paper())})
    code, out = eprint.read(client(tmp_path, net), ID)
    assert code == 0 and "2 tables, 3 equations, 1 algorithms" in out
    assert "    Table 2 [tab:bleu]: BLEU and cost." in out and "  2 Method (" in out
    code, out = eprint.read(client(tmp_path, net), ID, "Table 2")
    assert code == 0 and "\\multicolumn{2}{c}{BLEU}" in out and "Ghost" not in out and "\\cmidrule(lr)" in out
    code, out = eprint.read(client(tmp_path, net), f"arXiv:{ID}", "Eq. 1")
    assert code == 0 and "\\mathrm{score}" in out
    code, out = eprint.read(client(tmp_path, net), ID, "alg:prune")
    assert code == 0 and "keep the 10 best" in out
    code, out = eprint.read(client(tmp_path, net), ID, "2")
    assert code == 0 and "\\section{Method}" not in out and "\\begin{align}" in out  # a section, by number
    code, out = eprint.read(client(tmp_path, net), ID, "Table 9")
    assert code == 1 and "not in the LaTeX outline" in out
    assert net.calls == [URL]  # read once, then from the cache


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ((200, tar_gz({"w.tex": b"\\begin{document}\\includepdf[pages=-]{paper.pdf}\\end{document}"})), "wraps a PDF"),
        ((200, b"%PDF-1.4"), "is a PDF"),
        ((404, b""), "HTTP 404"),
    ],
)
def test_lit_read_source_without_latex_says_why_and_caches_it(tmp_path, answer, why):
    net = Net({URL: answer})
    code, out = eprint.read(client(tmp_path, net), ID)
    assert code == 1 and why in out and f"`uv run dev lit read {ID}` reads its HTML or PDF" in out
    assert eprint.read(client(tmp_path, Net({})), ID) == (code, out)


def test_lit_read_source_of_a_doi_without_an_arxiv_id_says_so(tmp_path):
    code, out = eprint.read(client(tmp_path, Net({})), "10.1000/x")
    assert code == 1 and "not an arXiv paper" in out
    net = Net({URL: (200, paper())})
    assert eprint.read(client(tmp_path, net), f"10.48550/arXiv.{ID}")[0] == 0 and net.calls == [URL]


def test_a_transient_eprint_answer_is_not_cached(tmp_path):
    net = Net({URL: (503, b"")})
    code, out = eprint.read(client(tmp_path, net), ID)
    assert code == 1 and "try again later" in out and not list((tmp_path / "eprint").glob("*.json"))


def test_lit_read_source_is_an_option():
    a = cli.build().parse_args(["lit", "read", ID, "--source", "--section", "Table 2"])
    assert (a.sub, a.id, a.source, a.section) == ("read", ID, True, "Table 2")


# ---- cite-check against the cells ----

# The HTML full text the quote checks fall back to: a cell-blind rendering of Table 2 (#698's old reading).
HTML = fulltext.FullText(
    "https://arxiv.org/html/2607.00001",
    "html",
    [
        ("1 Introduction", "We compare models. " * 20),
        ("Table 2", "Deep Att plus PosUnk 39.2 1.0\\cdot 10^{20} Ghost Model 99.9"),
    ],
    [1, 1],
)


def claim(quote: str, locator: str) -> citecheck.Claim:
    return citecheck.Claim(Path("note.md"), 3, f"https://arxiv.org/abs/{ID}", ID, locator, quote, quote, frozenset())


def check(quote: str, locator: str = "Table 2", src=None):
    sources = src or (lambda _id: (source(), ""))
    return citecheck.check_quotes([claim(quote, locator)], lambda _id: (HTML, ""), False, sources=sources)


@pytest.mark.parametrize(
    "quote",
    [
        "Deep Att plus PosUnk | | 39.2 | | 1.0\\cdot 10^{20}",  # the HTML's reading, bars and all
        "Deep Att plus PosUnk \\citep{y} & & 39.2 &",  # the LaTeX as written
        "Deep Att plus PosUnk [39] | | 39.2 | | 1.0\\cdot 10^{20}",  # the HTML's citation mark, elided
        "Sieve (big) 28.4 41.8",  # adjacent cells need no bars
        "Rate model 3.5% 4%",
    ],
)
def test_a_quote_in_the_tables_cells_passes(quote):
    problems, notes, _ = check(quote)
    assert problems == [] and notes == []


def test_a_right_number_in_the_wrong_column_fails():
    """39.2 is the model's EN-FR score; quoted right after the model's name, it reads as EN-DE. The whole-text check
    passed this quote (the HTML holds 'Deep Att plus PosUnk 39.2'), and still does without a source."""
    assert citecheck.check_quotes([claim("Deep Att plus PosUnk 39.2", "Table 2")], lambda _id: (HTML, ""))[0] == []
    problems, _, _ = check("Deep Att plus PosUnk | 39.2")
    assert len(problems) == 1 and "not in the quoted cells" in problems[0] and "Table 2 [tab:bleu]" in problems[0]
    problems, _, _ = check("Deep Att plus PosUnk 39.2")
    assert len(problems) == 1 and "another column" in problems[0]


def test_a_number_from_a_commented_out_row_fails():
    """The HTML here holds the row (as a renderer that kept the comment would): only the source's cells catch it."""
    assert citecheck.check_quotes([claim("Ghost Model 99.9", "Table 2")], lambda _id: (HTML, ""))[0] == []
    problems, _, _ = check("Ghost Model 99.9")
    assert len(problems) == 1 and "99.9 not in the cells of Table 2 [tab:bleu]" in problems[0]


def test_an_equation_and_an_algorithm_are_checked_in_their_environment():
    assert check("\\mathrm{score}(q) = \\frac{1}{n}\\sum_i s_i", "Eq. 1")[0] == []
    assert check("keep the 10 best candidates", "Algorithm 1")[0] == []
    problems, _, _ = check("keep the 12 best candidates", "Algorithm 1")
    assert "12 not in the cells of Algorithm 1" in problems[0]


@pytest.mark.parametrize(
    ("pages", "locator", "why"),
    [
        # #723: the source's Table 2 is the paper's Table 3 (a class numbering otherwise): a note, never a problem
        (["Table 1: Scores on two test sets.\nTable 3: BLEU and cost. Empty cells were not reported."], "Table 2",
         "prints its caption under Table 3"),
        (["Table 1: Scores on two test sets."], "Table 2", "prints no Table heading before words of its caption"),
        (None, "Table 2", "no PDF text was read"),
        (["score(q) = 1/n∑_i s_i (4)"], "Eq. 1", "prints no one line labelled (1)"),
    ],
)  # fmt: skip
def test_a_number_the_pdf_does_not_print_falls_back_to_the_full_text_with_a_note(pages, locator, why):
    """#851: the source's numbering never decides alone; the PDF confirms it, or the full text's words decide."""
    quote = "Deep Att plus PosUnk 39.2 1.0\\cdot 10^{20}" if locator == "Table 2" else "Deep Att plus PosUnk 39.2 1.0"
    problems, notes, _ = check(quote, locator, lambda _id: (source(pages), ""))
    assert problems == [] and len(notes) == 1 and "the paper's PDF does not print" in notes[0] and why in notes[0]
    problems, _, _ = check("Deep Att plus PosUnk | 40.0", locator, lambda _id: (source(pages), ""))
    assert "quote not found in the full text" in problems[0]  # a number in no text still fails


@pytest.mark.parametrize(
    ("src", "why"),
    [
        (lambda _id: (None, "the e-print wraps a PDF (\\includepdf), no LaTeX to read"), "wraps a PDF"),
        (lambda _id: (source(), ""), "numbers no 'Table 7'"),
    ],
)
def test_without_the_source_or_its_environment_the_full_text_decides_with_a_note(src, why):
    """No LaTeX (a PDF wrapper), or a numbering the source lacks: today's whole-text check, and a note naming it."""
    locator = "Table 7" if "Table 7" in why else "Table 2"
    problems, notes, _ = check("Deep Att plus PosUnk 39.2 1.0\\cdot 10^{20}", locator, src)
    assert problems == [] and len(notes) == 1 and "(fallback: " in notes[0] and why in notes[0]
    problems, _, _ = check("Deep Att plus PosUnk 40.0 1.0\\cdot 10^{20}", locator, src)
    assert "quote not found in the full text" in problems[0]


def test_an_unreachable_eprint_falls_back_and_a_figure_or_section_never_asks_for_it():
    def down(_id):
        raise lit.SourceError("arxiv: HTTP 503 after 2 tries")

    problems, notes, _ = check("Deep Att plus PosUnk 39.2 1.0\\cdot 10^{20}", "Table 2", down)
    assert problems == [] and "not reachable now" in notes[0] and "fallback" in notes[0]
    asked = []
    for loc in ("Fig. 2", "§1"):
        check("We compare models. We compare", loc, lambda i: asked.append(i) or (source(), ""))
    assert asked == []


def test_a_quote_without_a_number_outside_the_cells_falls_back_to_the_full_text():
    problems, notes, _ = check("We compare models. We compare", "Table 2")
    assert problems == [] and "a quote without a number" in notes[0]
    problems, _, _ = check("We contrast nothing at all here", "Table 2")
    assert "quote not found in the full text" in problems[0]


def test_the_eprint_is_read_once_per_paper_per_run():
    asked = []
    claims = [claim("Base 12.5 30.1", "Table 1"), claim("Deep Att plus PosUnk | | 39.2", "Table 2")]
    problems, _, _ = citecheck.check_quotes(
        claims, lambda _id: (HTML, ""), sources=lambda i: asked.append(i) or (source(), "")
    )
    assert problems == [] and asked == [ID]
    asked.clear()  # a claim that fails before its cells matter (too short, no quote) never fetches the e-print
    citecheck.check_quotes(
        [claim("39.2", "Table 2")], lambda _id: (HTML, ""), sources=lambda i: asked.append(i) or (None, "")
    )
    assert asked == []


def test_the_locator_forms_for_equations_and_algorithms_are_found_in_a_note():
    text = "x (SOURCED, [P](https://arxiv.org/abs/2607.00001), A 2026, Eq. (3)) y Algorithm 2 and Equation 4"
    assert fulltext.LOCATOR.findall(text) == ["Eq. (3)", "Algorithm 2", "Equation 4"]


VALUE = st.from_regex(r"\d{1,3}(?:\.\d)?", fullmatch=True)


@settings(max_examples=300, deadline=None)
@given(values=st.lists(st.one_of(st.just(""), VALUE), min_size=2, max_size=7), data=st.data())
def test_any_span_of_cells_quoted_with_its_bars_holds_and_never_across_an_empty_cell_without(values, data):
    """Each filled cell starts with a letter no other cell has, so a quote can only match where its cells are."""
    full = ["Row", *(f"{chr(75 + k)}{v}" if v else "" for k, v in enumerate(values))]
    row = " & ".join(full) + " \\\\"
    src = eprint.parse(f"\\begin{{document}}\\begin{{table}}\\caption{{T}}\\begin{{tabular}}{{l}}{row}"
                       "\\end{tabular}\\end{table}\\end{document}", URL)  # fmt: skip
    env = src.find("Table 1")
    assert env is not None
    i = data.draw(st.integers(0, len(full) - 2))
    span = full[i : data.draw(st.integers(i + 1, len(full) - 1)) + 1]
    filled = [c for c in span if c]
    if not filled:
        return
    assert eprint.holds(src, env, " | ".join(span))
    assert eprint.holds(src, env, " ".join(filled)) == ("" not in span[span.index(filled[0]) : span.index(filled[-1])])


# ---- review round 1 (#721) ----


def table(*rows: str) -> tuple[eprint.Source, eprint.Env]:
    body = " \\\\\n".join(rows)
    src = eprint.parse(
        f"\\begin{{document}}\\begin{{table}}\\caption{{Two models compared}}\\begin{{tabular}}{{l}}{body} \\\\"
        "\\end{tabular}\\end{table}\\end{document}",
        URL,
    )
    src.printed = fulltext.Printed(f"https://arxiv.org/pdf/{ID}", ["Table 1: Two models compared"])
    env = src.find("Table 1")
    assert env is not None
    return src, env


def test_two_adjacent_cells_never_glue_into_a_number_in_neither():
    """Blocking, round 1: cells 1 and 0.5 passed the quote 10.5, and 2 and 4.1 passed 24.1."""
    src, env = table("Big model & 1 & 0.5 & 28.4", "Small model & 2 & 4.1 & 25.0")
    assert eprint.holds(src, env, "Big model 1 0.5 28.4") and eprint.holds(src, env, "Small model | 2 | 4.1")
    assert not eprint.holds(src, env, "Big model 10.5 28.4")
    assert not eprint.holds(src, env, "Small model 24.1 25.0")
    c = claim("Big model 10.5 28.4", "Table 1")
    problems, _, _ = citecheck.check_quotes([c], lambda _id: (HTML, ""), sources=lambda _id: (src, ""))
    assert len(problems) == 1 and "10.5 not in the cells of Table 1" in problems[0]


@settings(max_examples=300, deadline=None)
@given(values=st.lists(VALUE, min_size=3, max_size=7), data=st.data())
def test_a_quote_of_numeric_cells_holds_only_with_each_number_as_written(values, data):
    """Two neighbours concatenated, or any one number changed (a later one too), never hold."""
    src, env = table("Row & " + " & ".join(values))
    assert eprint.holds(src, env, "Row " + " ".join(values))
    k = data.draw(st.integers(0, len(values) - 2))
    glued = [*values[:k], values[k] + values[k + 1], *values[k + 2 :]]
    assert not eprint.holds(src, env, "Row " + " ".join(glued))
    j = data.draw(st.integers(0, len(values) - 1))
    changed = [*values[:j], values[j] + "7", *values[j + 1 :]]
    assert not eprint.holds(src, env, "Row " + " ".join(changed))


@pytest.mark.parametrize(
    "body",
    ["{" * 500 + "x" + "}" * 500, "\\begin{itemize}" * 1000 + "x" + "\\end{itemize}" * 1000],
    ids=["braces", "environments"],
)
def test_deep_nesting_is_an_unreadable_source_that_falls_back_and_is_not_cached(tmp_path, body):
    """Blocking, round 1: a RecursionError escaped cite-check and dev lit read, and the parse was cached for 7 days."""
    doc = f"\\documentclass{{article}}\\begin{{document}}\\title{{A test paper}}\\section{{A}}{body}\\end{{document}}"
    with pytest.raises(eprint.Unreadable):
        eprint.parse(doc, URL)
    net = Net({URL: (200, tar_gz({"m.tex": doc.encode()}))})
    src, why = eprint.source(client(tmp_path, net), ID)
    assert src is None and "does not parse" in why and not list((tmp_path / "eprint").glob("*.json"))
    problems, notes, _ = check("Deep Att plus PosUnk 39.2 1.0\\cdot 10^{20}", "Table 2", lambda _id: (src, why))
    assert problems == [] and "does not parse" in notes[0] and "fallback" in notes[0]
    code, out = eprint.read(client(tmp_path, net), ID)
    assert code == 1 and "does not parse" in out


def test_a_paper_that_includes_a_pdf_page_beside_its_latex_is_not_a_wrapper(tmp_path):
    doc = b"\\begin{document}\\title{A test paper}\\section{Intro}\\includepdf{extra.pdf}\\end{document}"
    src, why = eprint.source(client(tmp_path, Net({URL: (200, tar_gz({"m.tex": doc}))})), ID)
    assert src is not None and why == ""
    bare = b"\\begin{document}\\includepdf{paper.pdf} Some text\\end{document}"
    src, why = eprint.source(client(tmp_path / "b", Net({URL: (200, tar_gz({"m.tex": bare}))})), ID)
    assert src is None and "wraps a PDF" in why


def test_a_cached_source_is_read_again_after_the_cache_days(tmp_path):
    """The record's time is when the fetch began: the arXiv bucket's wait for the title (#916) does not shift it."""
    net, clock = Net({URL: (200, paper())}), [1_000_000.0]
    sleep = lambda s: clock.__setitem__(0, clock[0] + s)  # noqa: E731
    c = lit.Client(tmp_path, get=arxiv_api(), get_bytes=net, clock=lambda: clock[0], sleep=sleep, env={})
    eprint.source(c, ID)
    clock[0] = 1_000_000.0 + lit.CACHE_DAYS * 86400 - 1
    eprint.source(c, ID)
    assert net.calls == [URL]
    clock[0] += 2
    eprint.source(c, ID)
    assert net.calls == [URL, URL]


# ---- the main file is the paper's own: its \title names arXiv's title (#916) ----

OURS = r"""\documentclass{article}
\input{commands}
\title[Short]{Improved deterministic $l_2$ robustness on\\ CIFAR-10\thanks{Work done at X.}}
\begin{document}
\maketitle
\section{Results}
\begin{table}\caption{Ours}\begin{tabular}{lc} A & 1.0 \\ \end{tabular}\end{table}
\end{document}
"""
# another paper's draft left in the same tarball (2108.04062's iclr2022_old2.tex): longer, and \input-ing more files
THEIRS = (
    "\\documentclass{article}\n\\input{commands}\n\\input{math_commands}\n"
    "\\title{Causal ImageNet: How to discover spurious features in Deep Learning?}\n"
    "\\begin{document}\\section{Spurious}" + "word " * 5000 + "\\end{document}\n"
)
TWO_PAPERS = {
    "ours.tex": OURS,
    "old_main_file.tex": THEIRS,
    "commands.tex": "\\newcommand{\\R}{x}",
    "math_commands.tex": "",
}
L2_TITLE = "Improved deterministic l2 robustness on CIFAR-10"


def test_of_two_papers_in_one_tarball_the_one_whose_title_is_arxivs_is_the_main_file():
    """The real case: the longest file, and the one \\input-ing the most, was another paper (2108.04062)."""
    assert eprint.document(TWO_PAPERS)[0] == "old_main_file.tex"  # unchecked, the ranking alone picks it
    main, doc, why = eprint.choose(TWO_PAPERS, L2_TITLE)
    assert (main, why) == ("ours.tex", "") and "Ours" in doc
    # arXiv's title keeps its LaTeX ($l_2$) as often as not: both sides read alike
    assert eprint.choose(TWO_PAPERS, "Improved deterministic $l_2$ robustness on CIFAR-10")[0] == "ours.tex"


def test_a_tarball_without_the_papers_title_is_refused_never_guessed():
    main, doc, why = eprint.choose({"old_main_file.tex": THEIRS, "commands.tex": ""}, L2_TITLE)
    assert (main, doc) == ("", "") and why.startswith("source title mismatch: the main file old_main_file.tex")
    assert "Causal ImageNet" in why and L2_TITLE in why
    _, _, why = eprint.choose({"m.tex": "\\documentclass{article}\\begin{document}hi\\end{document}"}, L2_TITLE)
    assert "has no \\title" in why


def test_source_reads_the_papers_own_main_file_and_refuses_a_tarball_of_another(tmp_path):
    net = Net({URL: (200, tar_gz({k: v.encode() for k, v in TWO_PAPERS.items()}))})
    src, why = eprint.source(client(tmp_path, net, L2_TITLE), ID)
    assert src is not None and src.main == "ours.tex" and src.nfiles == 4 and src.find("Table 1"), why
    net = Net({URL: (200, tar_gz({"old_main_file.tex": THEIRS.encode()}))})
    code, out = eprint.read(client(tmp_path / "b", net, L2_TITLE), ID)
    assert code == 1 and "source title mismatch" in out and f"uv run dev lit read {ID}" in out
    assert eprint.read(client(tmp_path / "b", Net({}), L2_TITLE), ID) == (code, out)  # a definite 'none': cached


def paper_tex(title: str, body: str = "x") -> str:
    return f"\\documentclass{{article}}\\title{{{title}}}\\begin{{document}}{body}\\end{{document}}"


COMPANIONS = [
    ("Lower bounds for linear regression", "Upper bounds for linear regression"),
    ("A Theory of Learning, Part I", "A Theory of Learning, Part II"),
    (L2_TITLE, "Improved deterministic l2 robustness on CIFAR-100"),
    ("On the convergence of Adam", "On the divergence of Adam"),
    ("GPT-4", "GPT-5"),  # a short title: one character is another paper too
]


@pytest.mark.parametrize(("ours", "sibling"), COMPANIONS)
def test_a_companion_papers_longer_draft_whose_title_differs_by_one_word_is_never_the_main_file(ours, sibling):
    """Review round 1, Blocking 1: a ratio of 0.9 took `draft_other.tex` (the sibling title, longer) over `lb.tex`
    (arXiv's exact title). One other word, number or numeral is another paper."""
    files = {"lb.tex": paper_tex(ours), "draft_other.tex": paper_tex(sibling, "w " * 2000)}
    assert eprint.choose(files, ours)[0] == "lb.tex"
    main, _, why = eprint.choose({"draft_other.tex": files["draft_other.tex"]}, ours)
    assert main == "" and why.startswith("source title mismatch") and sibling in why
    assert not titlematch.same(titlematch.key(sibling), titlematch.key(ours))


def test_the_title_latex_prints_is_the_last_one_set():
    """Review round 1, nit: a file that sets another title after the paper's (or in a dead \\if branch) is refused."""
    body = "\\begin{document}\\end{document}"
    assert eprint.named("\\title{Other paper}\\title{Ours paper}" + body, "Ours paper")
    assert not eprint.named("\\title{Ours paper}\\title{Other paper}" + body, "Ours paper")
    assert not eprint.named("\\ifold\\title{Ours paper}\\else\\title{Other paper}\\fi" + body, "Ours paper")


def test_an_appended_supplements_title_after_the_first_maketitle_is_not_the_papers():
    """Review round 2, nit: `\\appendix\\title{Supplementary Material for X}\\maketitle` set after the paper's
    \\maketitle is not the title it prints first; a title set before that \\maketitle still decides."""
    paper = (
        "\\documentclass{article}\\let\\oldmaketitle\\maketitle\\title{Ours paper}\\begin{document}\\maketitle"
        "\\section{A}\\appendix\\title{Supplementary Material for Ours paper}\\maketitle\\section{B}\\end{document}"
    )
    assert eprint.named(paper, "Ours paper") and eprint.choose({"m.tex": paper}, "Ours paper")[0] == "m.tex"
    late = "\\begin{document}\\title{Ours paper}\\maketitle x\\end{document}"  # set in the body, before \maketitle
    assert eprint.named(late, "Ours paper")
    dead = "\\ifold\\title{Ours paper}\\else\\title{Other paper}\\fi\\begin{document}\\maketitle\\end{document}"
    assert not eprint.named(dead, "Ours paper")
    assert not eprint.named(paper.replace("{Ours paper}\\begin", "{Other paper}\\begin"), "Ours paper")


def test_a_source_cached_before_the_title_check_is_read_again(tmp_path):
    """A cached record of an older FORMAT may hold another paper's file: it is fetched again, then checked."""
    net = Net({URL: (200, tar_gz({"old_main_file.tex": THEIRS.encode()}))})
    c = client(tmp_path, net, L2_TITLE)
    (tmp_path / "eprint").mkdir()
    stale = {"t": c.clock(), "format": 2, "url": URL, "main": "old_main_file.tex", "nfiles": 1, "text": THEIRS}
    (tmp_path / "eprint" / (hashlib.sha256(ID.encode()).hexdigest()[:32] + ".json")).write_text(json.dumps(stale))
    src, why = eprint.source(c, ID)
    assert src is None and "source title mismatch" in why and net.calls == [URL]


def test_the_title_is_asked_of_arxiv_for_the_pinned_version_and_only_for_latex(tmp_path):
    asked: list[str] = []
    c = client(tmp_path, Net({f"{URL}v2": (200, paper()), URL: (200, b"%PDF-1.5")}))
    c.get = arxiv_api(asked=asked)
    assert eprint.source(c, f"{ID}v2")[0] is not None
    assert asked == [f"https://export.arxiv.org/api/query?id_list={ID}v2"]
    assert eprint.source(c, ID)[0] is None and len(asked) == 1  # a PDF e-print: no title to check
    for path in (tmp_path / "eprint").glob("*.json"):
        path.unlink()
    assert eprint.source(c, f"{ID}v2")[0] is not None and len(asked) == 1  # a title in the shared cache: not asked


def test_a_title_arxiv_cannot_give_now_is_transient_and_not_cached(tmp_path):
    c = client(tmp_path, Net({URL: (200, paper())}))
    c.get = lambda url, headers: (503, {}, "")
    code, out = eprint.read(c, ID)
    assert code == 1 and "try again later" in out and not list((tmp_path / "eprint").glob("*.json"))


@pytest.mark.parametrize("answer", ['<feed xmlns="http://www.w3.org/2005/Atom"></feed>', "<feed"], ids=["empty", "bad"])
def test_an_empty_or_unreadable_title_answer_is_asked_again_never_cached_as_a_refusal(tmp_path, answer):
    """Review round 1, Blocking 2: arXiv's API answers an empty feed now and then for a valid id; that was cached as
    'source title mismatch' for 7 days, and the empty body in the shared cache kept it so."""
    asked: list[str] = []
    c = client(tmp_path, Net({URL: (200, paper())}))
    c.get = lambda url, headers: (asked.append(url), (200, {}, answer))[1]
    code, out = eprint.read(c, ID)
    assert code == 1 and "arXiv title unavailable" in out and "try again later" in out, out
    assert len(asked) == 2 and not list((tmp_path / "eprint").glob("*.json"))  # the cached body, then live
    c.get = arxiv_api()
    src, why = eprint.source(c, ID)
    assert src is not None and src.main == "main.tex", why


def test_a_00readme_toplevel_outranks_the_documentclass_the_input_count_and_the_length():
    """A same-titled supplement with more \\input files, or a longer file, loses to the file arXiv's 00README names."""
    main = "\\documentclass{article}\\title{T}\\begin{document}main\\end{document}"
    supp = (
        "\\documentclass{article}\\title{T}\\input{a}\\input{b}\\begin{document}supplement"
        + "y" * 99
        + "\\end{document}"
    )
    files = {"main.tex": main, "supp.tex": supp, "a.tex": "", "b.tex": ""}
    assert eprint.choose(files, "T")[0] == "supp.tex"
    readme = '{"sources": [{"filename": "main.tex", "usage": "toplevel"}, {"filename": "supp.tex", "usage": "ignore"}]}'
    name, doc, _ = eprint.choose(files | {"00README.json": readme}, "T")
    assert name == "main.tex" and "supplement" not in doc and "main" in doc
    name, doc = eprint.document(files | {"00README.XXX": "supp.tex ignore\nmain.tex toplevel\n"})
    assert name == "main.tex" and "supplement" not in doc
    bare = {"main.tex": main.replace("\\documentclass{article}", ""), "supp.tex": supp}
    assert eprint.document(bare | {"00README.json": readme})[0] == "main.tex"


def test_the_main_file_has_a_documentclass_then_the_most_inputs_then_a_main_name():
    body = "\\begin{document}x\\end{document}"
    files = {"a.tex": body + "y" * 50, "b.tex": "\\documentclass{article}" + body}
    assert eprint.document(files) == ("b.tex", files["b.tex"])
    files = {
        "a.tex": "\\documentclass{article}" + body + "y" * 50,
        "b.tex": "\\documentclass{article}\\input{s}" + body,
    }
    assert eprint.document(files | {"s.tex": "S"}) == ("b.tex", "\\documentclass{article}S" + body)
    same = {"a.tex": "\\documentclass{article}" + body + "y" * 50, "main.tex": "\\documentclass{article}" + body}
    assert eprint.document(same) == ("main.tex", same["main.tex"])
    assert eprint.document({"old.tex": "\\documentstyle{article}" + body, "x.tex": body + "y" * 50})[0] == "old.tex"


def test_a_readme_is_read_from_the_tarball_but_is_not_a_tex_file():
    readme = b'{"sources": [{"filename": "a.tex", "usage": "toplevel"}]}'
    tex, why = eprint.files(tar_gz({"00README.json": readme, "a.tex": b"x"}))
    assert why == "" and tex["00README.json"] == readme.decode()
    assert eprint.files(tar_gz({"00README.json": readme}))[1] == "the e-print holds no .tex file"


@pytest.mark.parametrize(
    ("latex", "meta"),
    [
        ("Harness$^2$: Recursive Agent Harnessing", "Harness^2: Recursive Agent Harnessing"),
        ("\\textsc{Sieve}: Fast\\\\ Pruning of \\emph{Large} Models", "Sieve: fast pruning of large models"),
        ("R\\'esum\\'e of Large Models\\footnote{Extended version.}", "Résumé of large models"),
        ("Self-Super-\nvised Learning of Everything", "Self-supervised learning of everything"),
        ("Robustness on $\\ell_2$\\thanks{Code: \\url{x}}", "Robustness on l2"),
    ],
)
def test_a_title_in_latex_reads_as_arxivs(latex, meta):
    doc = f"\\documentclass{{article}}\\title{{{latex}}}\\begin{{document}}\\end{{document}}"
    assert eprint.named(doc, meta)
    assert not eprint.named(doc, "Attention Is All You Need")


def test_a_title_set_by_another_macro_or_a_papers_own_macro_is_read():
    body = "\\begin{document}\\end{document}"
    assert eprint.named("\\twocolumn[\\icmltitle{Should We Be Going MAD?}]" + body, "Should we be going MAD?")
    ours = "\\newcommand{\\ours}{SWE-agent}\\title{\\ours: Agent-Computer Interfaces}" + body
    assert eprint.named(ours, "SWE-agent: Agent-Computer Interfaces")
    assert eprint.titles("\\newcommand{\\title}{x}\\titlerunning{Short}\\title [A [b] {c}] {Long}") == ["Long"]
    assert titlematch.key("On \\textbf{bold") == "onbold"  # an unclosed group is read leniently, its macro dropped


WORDS = st.lists(st.text("abcdefghij0123456789", min_size=1, max_size=8), min_size=1, max_size=10)


@settings(max_examples=200, deadline=None)
@given(words=WORDS, data=st.data())
def test_a_title_matches_itself_through_case_line_breaks_and_hyphenation(words, data):
    k = data.draw(st.integers(0, len(words) - 1))
    broken = " ".join(words[:k]) + " \\\\\n " + " ".join(w.upper() for w in words[k:])
    cut = data.draw(st.integers(0, len(words[0])))
    hyphenated = words[0][:cut] + "-\n" + words[0][cut:] + broken[len(words[0]) :] if k else broken
    assert titlematch.same(titlematch.key(hyphenated), titlematch.key(" ".join(words)))


@settings(max_examples=300, deadline=None)
@given(words=WORDS, data=st.data())
def test_a_title_with_one_word_swapped_added_or_dropped_is_another_paper(words, data):
    """Review round 1, Blocking 1 and 3: one other word (Upper/Lower), number (10/100) or numeral (I/II) is another
    paper, however long the title, and a short title is held to that too."""
    title = " ".join(words)
    i = data.draw(st.integers(0, len(words) - 1))
    other = data.draw(st.text("abcdefghij0123456789", min_size=1, max_size=8).filter(lambda w: w != words[i]))
    for changed in ([*words[:i], other, *words[i + 1 :]], [*words[:i], other, *words[i:]], words[:i] + words[i + 1 :]):
        assert not titlematch.same(titlematch.key(" ".join(changed)), titlematch.key(title))
