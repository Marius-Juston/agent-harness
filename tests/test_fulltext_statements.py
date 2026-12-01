"""Theorems, lemmas and definitions by the paper's own numbering (#851). arXiv's HTML (LaTeXML) can number a
statement as the paper does not: arXiv 1807.09705 (svproc class, one counter per kind) has Theorem 1 in its PDF and
'Theorem 4.1' in its HTML, and a downstream thesis copied the HTML's number. The fixture is an excerpt of that
paper's e-print and of its arXiv HTML, as fetched on 2026-12-01. No network."""

import gzip
import io
import tarfile
from pathlib import Path

import pytest

from devkit import citecheck, cli, eprint, fulltext, lit, litfind

ID = "1807.09705"
EPRINT = f"https://arxiv.org/e-print/{ID}"
HTML_URL = f"https://arxiv.org/html/{ID}"

# The e-print's ms.tex, cut to its statements and headings (svproc predefines theorem, lemma, definition, ...).
HUSTER_TEX = r"""\documentclass{svproc}
\usepackage{mathtools}
\begin{document}
\title{Limitations of the Lipschitz constant as a defense against adversarial examples}
\section{Introduction}
Several recent papers have discussed utilizing Lipschitz constants.
\section{Lipschitz Bounds}\label{sec:Lipschitz}
\begin{definition}\label{def:Lipschitz}
Let a function $f$ be called $k$-Lipschitz continuous if
\begin{eqnarray}
\forall x_{1}, x_{2} \in X: d_{Y}(f(x_{1}),f(x_{2})) \leq k d_{X} (x_{1},x_{2})
\end{eqnarray}
\end{definition}
\begin{proposition}\label{prop:lip}
There exists a $\frac{2}{c}$-Lipschitz function $f: X \rightarrow \mathbb{R}$.
\end{proposition}
\begin{proof}
Proof is relegated to appendix \ref{proof:prop}.
\end{proof}
\section{Atomic Lipschitz Constants}\label{sec:atomic}
\section{Limitations of Atomic Lipschitz Constants}\label{sec:alim}
\subsection{Theoretical Limitations}
\begin{definition}\label{def:nn}
Let $\mathcal{A}_k^p$ be the set of neural networks with an atomic Lipschitz bound of k in $L_p$ space.
\end{definition}
\begin{definition}\label{def:var}
For a function $f: \mathbb{R} \rightarrow \mathbb{R}$, let the total variation be defined as
\end{definition}
\begin{definition}\label{def:intrinsic}
For a function $f: \mathbb{R} \rightarrow \mathbb{R}$, define a quantity
\end{definition}
\begin{lemma}\label{lemma:lin_i}
For a linear combination of functions $f(x) = \sum_i w_i f_i(x)$,
\end{lemma}
\begin{definition}
Let a function $f:\mathbb{R} \rightarrow \mathbb{R} $ be called eventually constant if
\end{definition}
\begin{lemma}\label{lemma:relu_i}
Let $f(t)$ be a function where $f'(t)$ is eventually constant. For the ReLU activation function $g(t) = max(f(t),0)$,
\begin{equation}
I(g') \leq I(f')
\end{equation}
\end{lemma}
\begin{theorem}\label{theorem:inf_tv}
Let $f \in \mathcal{A}_k^{\infty}$ be a scalar-valued function $f: \mathbb{R}^d \rightarrow \mathbb{R}$.
For any selection of $W_0$ and $b_0$,
\begin{equation}
I(h_{W_0,b_0}') \leq 2k.
\end{equation}
\end{theorem}
\begin{proof}
Proof is relegated to appendix \ref{proof:atomic}.
\end{proof}
\section{Paired-layer Lipschitz Constants and Their Limitations}\label{sec:sdp}
\begin{definition}\label{def:sdpnn}
Let $\mathcal{M}_k$ be the set of two-layer neural networks with a paired-layer Lipschitz bound of k.
\end{definition}
\appendix
\section{Proofs}
\subsection{Proof of Theorem \ref{theorem:inf_tv}}\label{proof:atomic}
\end{document}
"""


def _thm(kind: str, n: str, text: str) -> str:
    """One statement as arXiv's LaTeXML writes it: a run-in h6 title, then its paragraph."""
    tag = kind.lower()
    return (
        f'<div id="Thm{tag}{n}" class="ltx_theorem ltx_theorem_{tag}">\n<h6 class="ltx_title ltx_runin '
        f'ltx_title_theorem"><span class="ltx_tag ltx_tag_theorem"><span class="ltx_text ltx_font_bold">{kind} {n}'
        f'</span></span></h6>\n<div class="ltx_para"><p class="ltx_p">{text}</p></div></div>\n'
    )


# Its arXiv HTML, cut alike: the headings and statement titles verbatim, the intro padded past fulltext.MIN_WORDS.
HUSTER_HTML = (
    '<html><body><article class="ltx_document"><section class="ltx_section"><h2 class="ltx_title">'
    '<span class="ltx_tag">1 </span>Introduction</h2><p>'
    + "Several recent papers have discussed utilizing Lipschitz constants to limit adversarial examples. "
    * 90
    + '</p></section><section class="ltx_section"><h2 class="ltx_title"><span class="ltx_tag">2 </span>Lipschitz '
    "Bounds</h2>"
    + _thm("Definition", "1", "Let a function f be called k-Lipschitz continuous if")
    + _thm("Proposition", "1", "There exists a \\frac{2}{c}-Lipschitz function f:X\\rightarrow\\mathbb{R}.")
    + '</section><section class="ltx_section"><h2 class="ltx_title"><span class="ltx_tag">4 </span>Limitations of '
    'Atomic Lipschitz Constants</h2><section class="ltx_subsection"><h3 class="ltx_title"><span class="ltx_tag">4.2 '
    "</span>Theoretical Limitations</h3>"
    + _thm("Definition", "2", "Let \\mathcal{A}_{k}^{p} be the set of neural networks with an atomic Lipschitz bound")
    + _thm("Definition", "3", "For a function f, let the total variation be defined as")
    + _thm("Definition", "4", "For a function f, define a quantity")
    + _thm("Lemma", "1", "For a linear combination of functions f(x)=\\sum_{i}w_{i}f_{i}(x),")
    + _thm("Definition", "5", "Let a function f be called eventually constant if")
    + _thm("Lemma", "2", "Let f(t) be a function where f^{\\prime}(t) is eventually constant. For the ReLU activation")
    + _thm(
        "Theorem",
        "4.1",
        "Let f\\in\\mathcal{A}_{k}^{\\infty} be a scalar-valued function f:\\mathbb{R}^{d}\\rightarrow\\mathbb{R}. "
        "For any selection of W_{0} and b_{0}, I(h_{W_{0},b_{0}}^{\\prime})\\leq 2k.",
    )
    + '</section></section><section class="ltx_section"><h2 class="ltx_title"><span class="ltx_tag">5 </span>'
    "Paired-layer Lipschitz Constants and Their Limitations</h2>"
    + _thm("Definition", "6", "Let \\mathcal{M}_{k} be the set of two-layer neural networks with a paired-layer bound")
    + '</section><section class="ltx_appendix"><h2 class="ltx_title"><span class="ltx_tag">Appendix A </span>Proofs'
    '</h2><section class="ltx_subsection"><h3 class="ltx_title"><span class="ltx_tag">A.4 </span>Proof of Theorem '
    "4.1</h3><p>We prove it by induction on the layers of the network here.</p></section></section>"
    "</article></body></html>"
)
THEOREM = "For any selection of W_{0} and b_{0}, I(h_{W_{0},b_{0}}^{\\prime})\\leq 2k"  # the HTML's words


def huster() -> eprint.Source:
    return eprint.parse(eprint.document({"ms.tex": HUSTER_TEX})[1], EPRINT, "ms.tex", 14)


def html() -> fulltext.FullText:
    return fulltext.from_markup(HUSTER_HTML, HTML_URL)


def numbered(tex: str) -> dict[str, list[str]]:
    """'Kind number' of each numbered statement in `tex`, by kind."""
    src = eprint.parse(tex, EPRINT)
    out: dict[str, list[str]] = {}
    for e in src.envs:
        if e.kind not in eprint.COUNTER:
            out.setdefault(e.kind, []).extend(e.numbers)
    return out


# ---- the source numbers statements as LaTeX does ----


def test_the_regression_paper_numbers_each_kind_on_its_own_counter_as_its_pdf_does():
    src = huster()
    assert numbered(HUSTER_TEX) == {
        "Definition": ["1", "2", "3", "4", "5", "6"],
        "Proposition": ["1"],
        "Lemma": ["1", "2"],
        "Theorem": ["1"],
    }
    thm = src.find("Theorem 1")
    assert thm is not None and thm.labels == ["theorem:inf_tv"] and "2k" in thm.rows[0][0]
    assert src.find("Thm. 1") is thm and src.find("theorem:inf_tv") is thm and src.find("Theorem 4.1") is None
    assert src.find("Eq. 3") is not None  # the equation inside Lemma 2 still numbers (eqnarray 1, Lemma 2's 2, 3)
    assert "    Theorem 1 [theorem:inf_tv]:" in src.outline() and "10 numbered statements" in src.outline()


DOC = "\\begin{document}\n\\section{One}\n%s\n\\section{Two}\n%s\n\\end{document}"


@pytest.mark.parametrize(
    ("preamble", "want"),
    [
        # each its own counter; a shared one; within a section; unnumbered (starred, and \begin{proof})
        ("\\newtheorem{theorem}{Theorem}\\newtheorem{lemma}{Lemma}", {"Theorem": ["1", "2"], "Lemma": ["1", "2"]}),
        (
            "\\newtheorem{theorem}{Theorem}\\newtheorem{lemma}[theorem]{Lemma}",
            {"Theorem": ["1", "3"], "Lemma": ["2", "4"]},
        ),
        (
            "\\newtheorem{theorem}{Theorem}[section]\\newtheorem{lemma}[theorem]{Lemma}",
            {"Theorem": ["1.1", "2.1"], "Lemma": ["1.2", "2.2"]},
        ),
        (
            "\\newtheorem{theorem}{Theorem}\\numberwithin{theorem}{section}\\newtheorem*{lemma}{Lemma}",
            {"Theorem": ["1.1", "2.1"]},
        ),
        # thmtools, and Springer's classes with their options (llncs.cls)
        (
            "\\declaretheorem[numberwithin=section]{theorem}\\declaretheorem[name=Lemma, sibling=theorem]{lemma}",
            {"Theorem": ["1.1", "2.1"], "Lemma": ["1.2", "2.2"]},
        ),
        (  # thmtools' synonyms of numberwithin, sibling and name
            "\\declaretheorem[parent=section]{theorem}\\declaretheorem[title=Hilfssatz, numberlike=theorem]{lemma}",
            {"Theorem": ["1.1", "2.1"], "Hilfssatz": ["1.2", "2.2"]},
        ),
        (
            "\\declaretheorem[within=section]{theorem}\\declaretheorem[heading=Hilfssatz, sharenumber=theorem]{lemma}",
            {"Theorem": ["1.1", "2.1"], "Hilfssatz": ["1.2", "2.2"]},
        ),
        ("\\declaretheorem[numbered=no]{theorem}\\declaretheorem[numbered=yes]{lemma}", {"Lemma": ["1", "2"]}),
        ("\\documentclass{llncs}", {"Theorem": ["1", "2"], "Lemma": ["1", "2"]}),
        ("\\documentclass[envcountsame]{llncs}", {"Theorem": ["1", "3"], "Lemma": ["2", "4"]}),
        ("\\documentclass[envcountsect]{llncs}", {"Theorem": ["1.1", "2.1"], "Lemma": ["1.1", "2.1"]}),
        ("\\documentclass[envcountreset]{llncs}", {"Theorem": ["1", "1"], "Lemma": ["1", "1"]}),
        # a class whose numbering the preamble cannot show: not numbered, never guessed
        ("\\documentclass{article}\\usepackage{mythms}", {}),
    ],
)
def test_statements_number_as_their_declarations_say(preamble, want):
    body = "\\begin{theorem}A.\\end{theorem}\\begin{lemma}B.\\end{lemma}\\begin{proof}C.\\end{proof}"
    assert numbered(preamble + DOC % (body, body)) == want


THM_LEMMA = "\\newtheorem{theorem}{Theorem}\\newtheorem{lemma}{Lemma}"
BODY = "\\begin{theorem}A.\\end{theorem}\\begin{lemma}B.\\end{lemma}"


@pytest.mark.parametrize(
    ("preamble", "one", "two", "proven", "doubted"),
    [
        # review round 1 (#887): each a counter feature the walk does not model, once numbered with confidence
        (THM_LEMMA + "\\setcounter{theorem}{4}", BODY, BODY, {"Lemma": ["1", "2"]}, "\\setcounter{theorem}"),
        (THM_LEMMA + "\\addtocounter{theorem}{1}", BODY, BODY, {"Lemma": ["1", "2"]}, "\\addtocounter{theorem}"),
        (THM_LEMMA, BODY + "\\stepcounter{theorem}", BODY, {"Lemma": ["1", "2"]}, "\\stepcounter{theorem}"),
        (THM_LEMMA, BODY + "\\refstepcounter{theorem}", BODY, {"Lemma": ["1", "2"]}, "\\refstepcounter{theorem}"),
        ("\\newtheorem{theorem}{Theorem}[chapter]\\newtheorem{lemma}[theorem]{Lemma}", BODY, BODY, {}, "chapter"),
        (THM_LEMMA + "\\numberwithin{theorem}{chapter}", BODY, BODY, {"Lemma": ["1", "2"]}, "within chapter"),
        ("\\usepackage{mythms}\\newtheorem{lemma}[theorem]{Lemma}", BODY, BODY, {}, "shares the counter theorem"),
        (
            "\\newtheorem{theorem}{Theorem}[section]\\newaliascnt{lemma}{theorem}\\newtheorem{lemma}[lemma]{Lemma}",
            BODY,
            BODY,
            {},
            "\\newaliascnt",
        ),
        (
            THM_LEMMA + "\\renewcommand{\\thetheorem}{\\Alph{theorem}}",
            BODY,
            BODY,
            {"Lemma": ["1", "2"]},
            "\\thetheorem",
        ),
        (THM_LEMMA + "\\def\\thetheorem{\\Roman{theorem}}", BODY, BODY, {"Lemma": ["1", "2"]}, "\\thetheorem"),
        (
            "\\declaretheorem[numbered=unless unique]{theorem}\\declaretheorem{lemma}",
            BODY,
            BODY,
            {"Lemma": ["1", "2"]},
            "unless unique",
        ),
        (
            "\\newtheorem{theorem}{Theorem}[section]\\newtheorem{lemma}{Lemma}\\setcounter{section}{2}",
            BODY,
            BODY,
            {"Lemma": ["1", "2"]},
            "section's number is set by hand",
        ),
        (
            THM_LEMMA + "\\newcommand{\\mainresult}{\\begin{theorem}A.\\end{theorem}}",
            BODY,
            "\\mainresult",
            {"Lemma": ["1"]},
            "a macro opens theorem",
        ),
        # thm-restate: the restated \mainthm* in section Two keeps Theorem 1's number, so later ones would shift
        (
            THM_LEMMA,
            "\\begin{restatable}{theorem}{mainthm}A.\\end{restatable}" + BODY,
            "\\mainthm*" + BODY,
            {},
            "restatable",
        ),
        ("\\documentclass[envcountsame]{svproc}", BODY, BODY, {}, "svproc class's envcountsame"),
    ],
)
def test_a_counter_the_walk_cannot_prove_numbers_nothing_and_says_why(preamble, one, two, proven, doubted):
    """The principle (#887): a number is called the paper's only when the walk can prove it."""
    tex = preamble + DOC % (one, two)
    assert numbered(tex) == proven
    src = eprint.parse(tex, EPRINT)
    assert doubted in src.doubt("Theorem") + src.doubt("Lemma")
    for kind in ("Theorem", "Lemma"):
        assert (src.find(f"{kind} 1") is not None) == (kind in proven)


def test_a_float_or_equation_counter_set_by_hand_numbers_none_of_them():
    """The same class for floats and equations (#887's pre-existing finding): \\setcounter{equation}{4} makes the
    next one Eq. 5, which the walk never claimed to be Eq. 1."""
    tex = "\\setcounter{equation}{4}" + DOC % (
        "\\begin{equation}x\\end{equation}\\begin{table}\\caption{T}\\end{table}",
        "\\begin{subequations}\\begin{align}a &= b \\\\ c &= d \\label{eq:cd}\\end{align}\\end{subequations}",
    )
    src = eprint.parse(tex, EPRINT)
    assert src.find("Eq. 1") is None and src.find("Eq. 5") is None and src.find("Table 1") is not None
    assert src.find("eq:cd") is None and not [e for e in src.envs if e.kind == "Eq."]
    assert "\\setcounter{equation}" in src.doubt("Eq.")
    figures = eprint.parse("\\setcounter{figure}{2}" + DOC % ("\\begin{figure}\\caption{F}\\end{figure}", ""), EPRINT)
    (fig,) = figures.envs
    assert fig.numbers == [] and figures.find("Figure 1") is None


def test_a_title_on_a_proven_and_an_unproven_counter_is_doubted_whole():
    """Two environments print 'Theorem', one on a counter set by hand: no Theorem number is the paper's."""
    tex = "\\newtheorem{theorem}{Theorem}\\newtheorem{thm}{Theorem}\\setcounter{theorem}{2}" + DOC % (
        "\\begin{thm}A.\\end{thm}\\begin{theorem}B.\\end{theorem}",
        "",
    )
    src = eprint.parse(tex, EPRINT)
    ft = fulltext.FullText(HTML_URL, "html", [("Theorem 1", "A.")], [6])  # pairs with thm, were the title trusted
    assert src.doubt("Theorem") and src.find("Theorem 1") is None and eprint.pairs(src, ft) == []


def test_a_named_statement_keeps_its_name_and_never_takes_a_float_number():
    tex = "\\newtheorem{theorem}{Theorem}" + DOC % ("\\begin{theorem}[Main bound] A \\end{theorem}", "")
    src = eprint.parse(tex, EPRINT)
    (thm,) = src.envs
    assert (thm.kind, thm.numbers, thm.caption) == ("Theorem", ["1"], "Main bound")


# ---- locators ----


def test_statement_locators_are_found_in_a_note_and_name_their_kind():
    text = "(SOURCED, [P](https://arxiv.org/abs/1807.09705), Huster 2018, Thm 1) and Lemma 4.2, Prop. 3, Definition A.1"
    assert fulltext.LOCATOR.findall(text) == ["Thm 1", "Lemma 4.2", "Prop. 3", "Definition A.1"]
    assert [fulltext.statement(x) for x in ("Thm 1", "Theorem 4.1 (Bound).", "Defn. 2", "Theorems", "Theorem")] == [
        ("Theorem", "1"),
        ("Theorem", "4.1"),
        ("Definition", "2"),
        None,
        None,
    ]
    assert fulltext.LOCATOR.findall("the Default 3 and Core 2 and Proportion 4") == []


def test_a_statement_locator_names_exactly_its_heading_never_a_longer_number():
    ft = fulltext.FullText(
        HTML_URL, "html", [("Theorem 1.1", "one one"), ("Theorem 10", "ten"), ("Theorem 1", "one")], [6, 6, 6]
    )
    assert ft.locate("Theorem 1") == ("Theorem 1", "one")
    assert ft.locate("Thm. 1.1") == ("Theorem 1.1", "one one")
    assert ft.locate("Theorem 2") is None


# ---- the HTML paired with the source ----


def test_the_html_number_is_paired_with_the_papers_by_order_within_each_kind():
    ft = html()
    assert [h for h, _ in ft.sections if h.startswith("Theorem")] == ["Theorem 4.1"]
    paired = eprint.pairs(huster(), ft)
    assert ("Theorem", "1", "4.1", "Theorem 4.1") in paired and ("Lemma", "2", "2", "Lemma 2") in paired
    assert eprint.placed(huster(), "", ft, "Theorem 1") == (
        "Theorem 4.1",
        f"Theorem 1 is the paper's number (its LaTeX source, {EPRINT}); {HTML_URL} numbers it Theorem 4.1",
    )
    head, note = eprint.placed(huster(), "", ft, "Theorem 4.1")
    assert head == "Theorem 4.1" and "the paper's LaTeX source" in note and "cite Theorem 1" in note
    assert eprint.placed(huster(), "", ft, "Lemma 2") == ("Lemma 2", "")  # numbered alike: nothing to say


def test_a_kind_counted_differently_pairs_none_and_says_so():
    ft = fulltext.FullText(HTML_URL, "html", [("Theorem 4.1", "a"), ("Theorem 4.2", "b")], [6, 6])
    assert eprint.pairs(huster(), ft) == []
    head, note = eprint.placed(huster(), "", ft, "Theorem 1")
    assert head is None and "none is paired with it" in note


def test_without_a_source_the_full_texts_numbering_decides_and_says_so():
    head, note = eprint.placed(None, "the e-print is a PDF, not LaTeX", html(), "Theorem 4.1")
    assert head == "Theorem 4.1" and "numbered as" in note and "is a PDF" in note
    assert eprint.placed(None, "", html(), "Theorem 4.1") == ("Theorem 4.1", "")


# ---- dev lit read --section 'Theorem 1' ----


class Net:
    def __init__(self, answers: dict[str, tuple[int, bytes]]):
        self.answers = answers

    def __call__(self, url, headers):
        status, body = self.answers.get(url, (404, b""))
        return status, {"content-type": "text/html"}, body


def client(tmp_path, answers) -> lit.Client:
    clock = [1_000_000.0]  # a retry's sleep moves it on, so a backoff ends
    return lit.Client(
        tmp_path,
        get=lambda url, headers: (404, {}, ""),
        get_bytes=Net(answers),
        clock=lambda: clock[0],
        sleep=lambda s: clock.__setitem__(0, clock[0] + s),
        env={},
    )


def eprint_blob(tex: str = HUSTER_TEX) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        data = tex.encode()
        info = tarfile.TarInfo("ms.tex")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)


def test_lit_read_finds_a_theorem_by_the_papers_number_and_names_the_numbering(tmp_path):
    c = client(tmp_path, {EPRINT: (200, eprint_blob()), HTML_URL: (200, HUSTER_HTML.encode())})
    code, out = eprint.read_statement(c, ID, "Theorem 1")
    head = out.splitlines()[0]
    assert code == 0 and head == (
        f"Theorem 1 is the paper's number (its LaTeX source, {EPRINT}); {HTML_URL} numbers it Theorem 4.1"
    )
    assert "2k" in out
    code, out = eprint.read_statement(c, ID, "Theorem 4.1")
    assert code == 0 and "cite Theorem 1" in out.splitlines()[0] and "2k" in out
    code, out = eprint.read_statement(c, ID, "Lemma 2")
    assert code == 0 and out.splitlines()[0] == (
        f"Lemma 2 [lemma:relu_i]: the paper's number (its LaTeX source, {EPRINT}), and {HTML_URL}'s"
    )


def test_lit_read_of_a_theorem_without_a_source_says_the_numbering_is_the_full_texts(tmp_path):
    c = client(tmp_path, {EPRINT: (200, b"%PDF-1.4"), HTML_URL: (200, HUSTER_HTML.encode())})
    code, out = eprint.read_statement(c, ID, "Theorem 4.1")
    assert (
        code == 0
        and f"numbered as {HTML_URL} numbers it, not by the paper's LaTeX source (" in out
        and "is a PDF" in out
    )
    code, out = eprint.read_statement(c, ID, "Theorem 1")
    assert code == 1 and "not in the outline" in out


def test_the_cli_reads_a_statement_locator_by_the_source(monkeypatch, capsys, tmp_path):
    c = client(tmp_path, {EPRINT: (200, eprint_blob()), HTML_URL: (200, HUSTER_HTML.encode())})
    monkeypatch.setattr(lit, "client", lambda: c)
    assert cli.run_lit(cli.build().parse_args(["lit", "read", ID, "--section", "Thm 1"])) == 0
    assert "numbers it Theorem 4.1" in capsys.readouterr().out


# ---- cite-check ----


def claim(locator: str, quote: str = THEOREM) -> citecheck.Claim:
    return citecheck.Claim(Path("thesis.md"), 3, f"https://arxiv.org/abs/{ID}", ID, locator, quote, quote, frozenset())


def check(locator: str, quote: str = THEOREM, src=None):
    sources = src or (lambda _id: (huster(), ""))
    return citecheck.check_quotes([claim(locator, quote)], lambda _id: (html(), ""), sources=sources)


def test_cite_check_takes_the_papers_number_and_notes_the_htmls():
    problems, notes, _ = check("Theorem 1")
    assert problems == [] and len(notes) == 1 and "numbers it Theorem 4.1" in notes[0]


def test_cite_check_notes_a_locator_with_the_htmls_number_and_names_the_papers():
    problems, notes, _ = check("Theorem 4.1")
    assert problems == [] and len(notes) == 1 and "cite Theorem 1" in notes[0]


def test_cite_check_still_fails_a_quote_the_statement_does_not_hold():
    problems, _, _ = check("Theorem 1", "For any selection of W_{0} and b_{0}, I(h)\\leq 3k")
    assert len(problems) == 1 and "quote not found" in problems[0]
    problems, _, _ = check("Lemma 2", THEOREM)  # in the full text, but not in Lemma 2
    assert len(problems) == 1 and "but elsewhere" in problems[0]


def test_cite_check_without_a_source_uses_the_htmls_numbering_with_a_note():
    problems, notes, _ = check("Theorem 4.1", src=lambda _id: (None, "the e-print is a PDF, not LaTeX"))
    assert problems == [] and "numbered as" in notes[0] and "is a PDF" in notes[0]
    problems, notes, _ = check("Theorem 7", src=lambda _id: (None, "the e-print is a PDF, not LaTeX"))
    assert problems == [] and any("no heading of" in n for n in notes)
    problems, notes, _ = citecheck.check_quotes([claim("Theorem 4.1")], lambda _id: (html(), ""))
    assert problems == [] and notes == []  # no source asked: the full text alone, nothing to say


def test_lit_read_of_a_theorem_falls_back_to_the_latex_or_says_why(tmp_path):
    """No full text: the source's statement as written; a full text that pairs nothing with it: the same; an
    unreachable e-print: the full text's numbering, saying so; neither: why."""
    c = client(tmp_path / "a", {EPRINT: (200, eprint_blob())})
    code, out = eprint.read_statement(c, ID, "Theorem 1")
    assert code == 0 and "the paper's number (its LaTeX source" in out and "\\begin{theorem}" in out
    code, out = eprint.read_statement(c, ID, "Theorem 2")
    assert code == 1 and f"no full text for {ID}" in out
    flat = HUSTER_HTML.replace("Theorem 4.1", "Proof 4.1")  # the HTML shows no theorem heading
    c = client(tmp_path / "b", {EPRINT: (200, eprint_blob()), HTML_URL: (200, flat.encode())})
    code, out = eprint.read_statement(c, ID, "Theorem 1")
    assert code == 0 and "none is paired with it; its LaTeX as written:" in out and "\\begin{theorem}" in out
    c = client(tmp_path / "c", {EPRINT: (503, b""), HTML_URL: (200, HUSTER_HTML.encode())})
    code, out = eprint.read_statement(c, ID, "Theorem 4.1")
    assert code == 0 and "the e-print was not reachable now" in out and "2k" in out


def test_a_number_neither_numbering_has_is_named_with_the_sources():
    head, note = eprint.placed(huster(), "", html(), "Theorem 7")
    assert head is None and f"({EPRINT} numbers no Theorem 7)" in note
    assert eprint.placed(huster(), "", html(), "Table 1") == (None, "")


def test_a_counter_the_walk_cannot_prove_never_says_cite_and_lit_read_prints_the_htmls_statement(tmp_path):
    """Huster's source with its theorem counter set by hand: the HTML's numbering decides, with a note sending the
    agent to the PDF page and no 'cite' (#887); lit read prints the HTML's statement, never a guessed one."""
    tex = HUSTER_TEX.replace("\\begin{document}", "\\setcounter{theorem}{3}\\begin{document}")
    src = eprint.parse(eprint.document({"ms.tex": tex})[1], EPRINT, "ms.tex", 1)
    assert all(k != "Theorem" for k, *_ in eprint.pairs(src, html()))
    for loc in ("Theorem 1", "Theorem 4.1", "Theorem 4"):
        head, note = eprint.placed(src, "", html(), loc)
        assert "cite" not in note and "does not prove its theorem numbers: \\setcounter{theorem}" in note
        assert "--page N" in note and head == ("Theorem 4.1" if loc == "Theorem 4.1" else None)
    assert eprint.placed(src, "", html(), "Lemma 2") == ("Lemma 2", "")  # its own counter is still proven
    c = client(tmp_path, {EPRINT: (200, eprint_blob(tex)), HTML_URL: (200, HUSTER_HTML.encode())})
    code, out = eprint.read_statement(c, ID, "Theorem 4.1")
    assert code == 0 and "does not prove" in out.splitlines()[0] and "2k" in out and "\\begin{theorem}" not in out
    code, out = eprint.read_statement(c, ID, "Theorem 1")
    assert code == 1 and "does not prove" in out and "\\begin{theorem}" not in out
    problems, notes, _ = citecheck.check_quotes(
        [claim("Theorem 4.1")], lambda _id: (html(), ""), sources=lambda _id: (src, "")
    )
    assert problems == [] and len(notes) == 1 and "--page N" in notes[0] and "cite" not in notes[0]


def test_lit_find_judges_a_statement_by_the_papers_number_as_cite_check_does(tmp_path):
    """`dev lit read <id> --find Q --section 'Theorem 1'` (#882) finds the statement the paper numbers 1, the
    HTML's 'Theorem 4.1', and a quote found at the HTML's number is told the paper's (#851)."""
    c = client(tmp_path, {EPRINT: (200, eprint_blob()), HTML_URL: (200, HUSTER_HTML.encode())})
    code, out = litfind.paper(c, ID, [THEOREM], "Theorem 1")
    assert code == 0 and out.startswith(f"found: {THEOREM[:80]!r} in Theorem 1") and "numbers it Theorem 4.1" in out
    code, out = litfind.paper(c, ID, [THEOREM], "Thm 4.1")
    assert code == 0 and "cite Theorem 1" in out
    code, out = litfind.paper(c, ID, [THEOREM])  # no section: found at the HTML's heading, told the paper's number
    assert code == 0 and "in Theorem 4.1" in out and "cite Theorem 1" in out
    code, out = litfind.paper(c, ID, [THEOREM], "Lemma 2")  # its number agrees: no note, but not in Lemma 2
    assert code == 1 and "not found" in out and "but in" in out and "Theorem 4.1" in out
    code, out = litfind.paper(c, ID, [THEOREM], "Theorem 7")
    assert code == 1 and f"({EPRINT} numbers no Theorem 7)" in out and "is not in the outline" in out
    c = client(tmp_path / "down", {EPRINT: (503, b""), HTML_URL: (200, HUSTER_HTML.encode())})
    code, out = litfind.paper(c, ID, [THEOREM], "Theorem 4.1")  # no source now: the HTML's numbering, said so
    assert code == 0 and "found:" in out and "the e-print was not reachable now" in out
