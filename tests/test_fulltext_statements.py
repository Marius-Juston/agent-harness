"""Theorems, lemmas and definitions by the number the paper prints (#851). arXiv's HTML (LaTeXML) can number a
statement as the paper does not: arXiv 1807.09705 prints Theorem 1 on page 7 of its PDF where its HTML says
'Theorem 4.1', and a downstream thesis copied the HTML's number. A number is the paper's only when the PDF's text
layer prints the heading before that statement's own words (#887's reconsider verdict); else the HTML's numbering
stands with a note to read the page. The fixtures are excerpts of that paper's arXiv HTML and of its PDF's text
layer as pypdf reads it, fetched on 2026-12-01, plus small generated PDFs. No network."""

import json
from pathlib import Path

import pytest

from devkit import citecheck, cli, eprint, fulltext, lit, litfind, printed
from tests.test_fulltext import pdf_bytes

ID = "1807.09705"
HTML_URL = f"https://arxiv.org/html/{ID}"
PDF_URL = f"https://arxiv.org/pdf/{ID}"
EPRINT = f"https://arxiv.org/e-print/{ID}"
HUSTER_TITLE = "Limitations of the Lipschitz constant as a defense against adversarial examples"


def _thm(kind: str, n: str, text: str) -> str:
    """One statement as arXiv's LaTeXML writes it: a run-in h6 title, then its paragraph."""
    tag = kind.lower()
    return (
        f'<div id="Thm{tag}{n}" class="ltx_theorem ltx_theorem_{tag}">\n<h6 class="ltx_title ltx_runin '
        f'ltx_title_theorem"><span class="ltx_tag ltx_tag_theorem"><span class="ltx_text ltx_font_bold">{kind} {n}'
        f'</span></span></h6>\n<div class="ltx_para"><p class="ltx_p">{text}</p></div></div>\n'
    )


R_TO_R = "f:\\mathbb{R}\\rightarrow\\mathbb{R}"
# Its arXiv HTML, cut to the statements and headings (verbatim titles), the intro padded past fulltext.MIN_WORDS.
HUSTER_HTML = (
    '<html><body><article class="ltx_document"><section class="ltx_section"><h2 class="ltx_title">'
    '<span class="ltx_tag">1 </span>Introduction</h2><p>'
    + "Several recent papers have discussed utilizing Lipschitz constants to limit adversarial examples. "
    * 90
    + '</p></section><section class="ltx_section"><h2 class="ltx_title"><span class="ltx_tag">2 </span>Lipschitz '
    "Bounds</h2>"
    + _thm("Definition", "1", "Let a function f be called k-Lipschitz continuous if")
    + _thm("Proposition", "1", "Let \\mathcal{D} be a dataset \\mathcal{D}=\\{(x_{i},y_{i})\\}. There exists a")
    + '</section><section class="ltx_section"><h2 class="ltx_title"><span class="ltx_tag">4 </span>Limitations of '
    'Atomic Lipschitz Constants</h2><section class="ltx_subsection"><h3 class="ltx_title"><span class="ltx_tag">4.2 '
    "</span>Theoretical Limitations</h3>"
    + _thm("Definition", "2", "Let \\mathcal{A}_{k}^{p} be the set of neural networks with an atomic Lipschitz bound")
    + _thm("Definition", "3", f"For a function {R_TO_R}, let the total variation be defined as")
    + _thm("Definition", "4", f"For a function {R_TO_R}, define a quantity")
    + _thm("Lemma", "1", "For a linear combination of functions f(x)=\\sum_{i}w_{i}f_{i}(x),")
    + _thm("Definition", "5", f"Let a function {R_TO_R} be called eventually constant if")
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

# Its PDF's text layer as pypdf reads it, cut to the statements' lines (verbatim, ligatures and all).
HUSTER_PDF = [
    "Limitations of the Lipschitz constant as a defense against adversarial examples",
    "Deﬁnition 1. Let a function f be called k-Lipschitz continuous if\n"
    "∀x1, x2 ∈ X : dY (f (x1), f (x2)) ≤ kdX (x1, x2) (1)\n"
    "Proposition 1. Let D be a dataset D = {(xi, yi)}. There exists a 2\nc -Lipschitz function",
    "Proposition 1 implies the existence of a classiﬁer that is provably robust for",
    "",
    "Deﬁnition 2. Let Ap k be the set of neural networks with an atomic Lipschitz\nbound of k in Lp space:",
    "Deﬁnition 3. For a function f : R → R, let the total variation be deﬁned as\n"
    "Deﬁnition 4. For a function f : R → R, deﬁne a quantity\n"
    "Lemma 1. For a linear combination of functions f (x) = ∑ i wi fi(x),\n"
    "Deﬁnition 5. Let a function f : R → R be called eventually constant if",
    "Lemma 2. Let f (t) be a function where f ′(t) is eventually constant. For the\n"
    "ReLU activation function g(t) = max(f (t), 0),\nI(g′) ≤ I(f ′) (14)\nProof. Proof is relegated to appendix A.3\n"
    "Theorem 1. Let f ∈ A∞ k be a scalar-valued function f : Rd → R.\n"
    "Let hW0,b0 = f ◦ lW0,b0 where W0 ∈ Rd×1, b0 ∈ Rd and ‖W0‖∞ = 1. For any\nselection of W0 and b0,\n"
    "I(h′ W0 ,b0 ) ≤ 2k. (15)",
    "Deﬁnition 6. Let Mk be the set of two-layer neural networks with a paired-\nlayer Lipschitz bound of k in L∞ space:",
]


def html() -> fulltext.FullText:
    return fulltext.from_markup(HUSTER_HTML, HTML_URL)


def huster_pdf() -> fulltext.Printed:
    return fulltext.Printed(PDF_URL, HUSTER_PDF)


def outline(*heads: tuple[str, str]) -> fulltext.FullText:
    """An HTML outline of run-in statement headings (level 6, as LaTeXML's h6)."""
    return fulltext.FullText(HTML_URL, "html", list(heads), [6] * len(heads))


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
    ft = outline(("Theorem 1.1", "one one"), ("Theorem 10", "ten"), ("Theorem 1", "one"))
    assert ft.locate("Theorem 1") == ("Theorem 1", "one")
    assert ft.locate("Thm. 1.1") == ("Theorem 1.1", "one one")
    assert ft.locate("Theorem 2") is None


# ---- reading a number off the PDF's text layer ----


def test_opening_words_are_a_run_of_prose_no_peer_holds():
    assert (
        fulltext.opening("Let f\\in\\mathcal{A} be a scalar-valued function f:X", []) == "be a scalar-valued function"
    )
    shared = "Let a function f be called k-Lipschitz continuous if"
    assert fulltext.opening(shared, ["Let a function f be called eventually constant"]) == (
        "a function f be called k-Lipschitz"
    )  # the first stretch a peer also opens with is skipped
    assert (
        fulltext.opening("x = y + z", []) == "" and fulltext.opening("Greedy pruning", [], least=2) == "Greedy pruning"
    )
    assert fulltext.opening("Main result holds for all inputs", ["Main result holds for all inputs"]) == ""


def test_the_pdf_prints_each_huster_statement_under_its_own_number():
    pr = huster_pdf()
    assert pr.numbers("Theorem", "be a scalar-valued function", "Let") == [("1", 7)]
    assert pr.numbers("Lemma", "is eventually constant. For the ReLU", "Let") == [("2", 7)]  # across a line break
    assert pr.numbers("Definition", "be called eventually constant if", "Let a") == [("5", 6)]  # 'Deﬁnition'
    assert pr.numbers("Proposition", "There exists a", "Let") == [("1", 2)]  # page 3's line-start mention: none
    assert pr.numbers("Lemma", "be a scalar-valued function", "Let") == []  # Theorem 1's words: no Lemma before
    assert pr.numbers("Theorem", "", "Let") == [] and pr.numbers("Theorem", "be a scalar-valued function", "") == []
    assert pr.numbers("Theorem", "be a scalar-valued function", "Assume") == []  # it opens otherwise


WORDS, LEAD = "be a prime above two always", "Let x"


@pytest.mark.parametrize(
    ("page", "want"),
    [
        ("Theorem 2. Let x be a prime above two always.", [("2", 1)]),
        ("Theorem A.3 (Bound). Let x be a prime above two always.", [("A.3", 1)]),  # a titled heading
        ("Theorem 2.\nLet x be a\nprime above two always.", [("2", 1)]),  # its words wrap to the next lines
        ("Theorem 2: Let\nx be a prime above two always.", [("2", 1)]),
        ("as Theorem 3 shows. Let x be a prime above two always.", []),  # a reference mid-line
        ("Theorem 2. Some other statement.\nLemma 4. Let x be a prime above two always.", []),  # another between
        ("Theorem 2 (see\nTheorem 1) Let x be a prime above two always.", []),  # a heading word in its title
        ("Theorem 2.\n" + "filler words here " * 40 + "Let x be a prime above two always.", []),  # past WINDOW
        ("Theorem. Let x be a prime above two always.", []),  # unnumbered
        ("Theorem 2 Let x be a prime above two always.", []),  # no '.', ':' or '(' ends its number: a reference
        # #887 new-cycle round 2: a reference that ends a sentence, before a heading the text layer splits
        ("shown after\nTheorem 1. We now turn to graphs.\nTheorem\n2. Let x be a prime above two always.", []),
        ("Theorem 1. We now turn to graphs. Let x be a prime above two always.", []),  # opens with other words
    ],
)
def test_a_printed_number_is_the_heading_its_item_opens_right_after(page, want):
    assert fulltext.Printed(PDF_URL, [page]).numbers("Theorem", WORDS, LEAD) == want


def test_a_lemma_reference_ending_a_sentence_is_no_heading():
    page = "We recall the bound of\nLemma 3: it is tight.\nLemma\n4. Let x be a prime above two always."
    assert fulltext.Printed(PDF_URL, [page]).numbers("Lemma", WORDS, LEAD) == []


def test_figures_and_tables_print_abbreviated_and_an_equation_by_its_label():
    pr = fulltext.Printed(PDF_URL, ["Fig. 2. The absolute value function (left)\nTable 1: Scores on two test sets.\n"
                                    "score(q) = 1/n sum s_i (1)\nscore(q) alone\nx = y (2)\nx = y (2)"])  # fmt: skip
    assert pr.numbers("Figure", "The absolute value function", "The absolute") == [("2", 1)]
    assert pr.numbers("Table", "Scores on two test sets.", "Scores on") == [("1", 1)]
    assert pr.labelled("1", "score(q) = 1/n sum s_i", []) == 1 and pr.labelled("2", "score(q) = 1/n sum s_i", []) == 0
    assert pr.labelled("1", "score(q) = 1/n sum s_i", ["sum s_i"]) == 0  # another equation fits that line too
    assert pr.labelled("1", "s_i", []) == 0  # too short to tell one equation from another
    assert pr.labelled("2", "x = y", []) == 0  # two lines print it: neither is its alone


def test_lead_is_the_plain_words_an_item_starts_with():
    assert [fulltext.lead(x) for x in ("Let f\\in X be", "Let a function f", "$x$ is", "")] == ["Let", "Let a", "", ""]


# ---- the paper's number: confirmed on the PDF, or the HTML's with a note ----


def test_huster_theorem_1_is_the_papers_number_and_4_1_the_htmls():
    ft, pr = html(), huster_pdf()
    assert printed.placed(pr, "", ft, "Theorem 1", ID) == (
        "Theorem 4.1",
        f"Theorem 1 is the paper's number ({PDF_URL}, p. 7); {HTML_URL} numbers it Theorem 4.1",
    )
    head, note = printed.placed(pr, "", ft, "Thm 4.1", ID)
    assert head == "Theorem 4.1" and note.endswith(
        "the paper prints it Theorem 1 (https://arxiv.org/pdf/1807.09705, p. 7): cite Theorem 1"
    )
    for loc in ("Lemma 1", "Lemma 2", "Proposition 1", *(f"Definition {n}" for n in range(1, 7))):
        assert printed.placed(pr, "", ft, loc, ID) == (loc, ""), loc  # numbered alike: nothing to say


def test_without_the_pdf_the_htmls_numbering_stands_with_a_note_to_read_the_page():
    head, note = printed.placed(None, "no PDF (HTTP 404)", html(), "Theorem 4.1", ID)
    assert head == "Theorem 4.1" and "which can differ from the paper's (no PDF (HTTP 404))" in note
    assert f"`uv run dev lit read {ID} --page N`, and cite the number printed there" in note
    head, note = printed.placed(None, "", html(), "Theorem 1", ID)
    assert head is None and "--page N" in note


THM = "Every bounded monotone sequence converges in the reals"
GAMMA = "Gamma statement words for the second section"


# Each reproduction of #887's review rounds 1 and 2: the HTML's numbering (LaTeXML's reading) and what the PDF
# prints (LaTeX's). Every one ends in the PDF-confirmed number or the note, never a wrong number.
@pytest.mark.parametrize(
    ("heads", "page", "locator", "head", "said"),
    [
        # \iffull ... \fi: LaTeXML typesets a draft theorem the PDF lacks
        ([("Theorem 1", "DRAFT ONLY a claim never typeset"), ("Theorem 2", THM)], f"Theorem 1. {THM}.", "Theorem 1",
         "Theorem 2", "Theorem 1 is the paper's number (https://arxiv.org/pdf/1807.09705, p. 1); https://arxiv.org/html/1807.09705 numbers it Theorem 2"),
        ([("Theorem 1", "DRAFT ONLY a claim never typeset"), ("Theorem 2", THM)], f"Theorem 1. {THM}.", "Theorem 2",
         "Theorem 2", "cite Theorem 1"),
        # report/book: \chapter with [section] numbering
        ([("Theorem 2.1", THM)], f"Theorem 2.1.1. {THM}.", "Theorem 2.1.1", "Theorem 2.1", "is the paper's number"),
        ([("Theorem 2.1", THM)], f"Theorem 2.1.1. {THM}.", "Theorem 2.1", "Theorem 2.1", "cite Theorem 2.1.1"),
        # \@addtoreset{theorem}{section}: the PDF prints Theorem 1 twice, so its 'Theorem 1' names no one statement
        ([("Theorem 1", "Alpha statement words for the first section"), ("Theorem 2", GAMMA)],
         f"Theorem 1. Alpha statement words for the first section.\n2 Next\nTheorem 1. {GAMMA}.", "Theorem 1",
         "Theorem 1", "--page N"),
        # \setcounter{secnumdepth}{0} with [section]
        ([("Theorem 1.1", THM)], f"Theorem 0.1. {THM}.", "Theorem 0.1", "Theorem 1.1", "is the paper's number"),
        # a .sty's lemma shares the theorem counter: the visible theorem prints as 2
        ([("Theorem 1", THM)], f"Lemma 1. Some lemma the style file holds.\nTheorem 2. {THM}.", "Theorem 1",
         "Theorem 1", "cite Theorem 2"),
        # restatable: the restated copy reads as the first, so neither is the paper's by its words
        ([("Theorem 1", THM), ("Theorem 2", GAMMA), ("Theorem 1", THM)],
         f"Theorem 1. {THM}.\nTheorem 2. {GAMMA}.\nTheorem 1 (restated). {THM}.", "Theorem 1", "Theorem 1",
         "--page N"),
        ([("Theorem 1", THM), ("Theorem 2", GAMMA), ("Theorem 1", THM)],
         f"Theorem 1. {THM}.\nTheorem 2. {GAMMA}.\nTheorem 1 (restated). {THM}.", "Theorem 2", "Theorem 2", ""),
        # \setcounter{theorem}{4}
        ([("Theorem 1", THM)], f"Theorem 5. {THM}.", "Theorem 5", "Theorem 1", "is the paper's number"),
        ([("Theorem 1", THM)], f"Theorem 5. {THM}.", "Theorem 1", "Theorem 1", "cite Theorem 5"),
        # \newaliascnt / a shared counter LaTeXML read right: alike, nothing to say
        ([("Theorem 1.1", THM), ("Lemma 1.2", GAMMA)], f"Theorem 1.1. {THM}.\nLemma 1.2. {GAMMA}.", "Lemma 1.2",
         "Lemma 1.2", ""),
        # \renewcommand\thetheorem{\Alph{theorem}}, and numbered=unless unique: no number the walk could read
        ([("Theorem 1", THM)], f"Theorem A. {THM}.", "Theorem 1", "Theorem 1", "--page N"),
        ([("Theorem 1", THM)], f"Theorem. {THM}.", "Theorem 1", "Theorem 1", "--page N"),
    ],
)  # fmt: skip
def test_every_review_reproduction_ends_in_the_pdfs_number_or_the_note(heads, page, locator, head, said):
    got_head, note = printed.placed(fulltext.Printed(PDF_URL, [page]), "", outline(*heads), locator, ID)
    assert got_head == head and (said in note if said else note == "")
    if "--page N" in note:
        assert "is the paper's number" not in note and "cite" not in note.split(":")[0]


# ---- dev lit read --section 'Theorem 1', end to end through a generated PDF ----


class Net:
    def __init__(self, answers: dict[str, tuple[int, bytes]]):
        self.answers, self.calls = answers, []

    def __call__(self, url, headers):
        self.calls.append(url)
        status, body = self.answers.get(url, (404, b""))
        return status, {"content-type": "text/html"}, body


def client(tmp_path, answers) -> lit.Client:
    from tests.test_lit_eprint import arxiv_api

    clock = [1_000_000.0]  # a retry's sleep moves it on, so a backoff ends
    return lit.Client(
        tmp_path,
        get=arxiv_api(HUSTER_TITLE),  # the e-print's \\title is checked against arXiv's (#916)
        get_bytes=Net(answers),
        clock=lambda: clock[0],
        sleep=lambda s: clock.__setitem__(0, clock[0] + s),
        env={},
        resolve=lambda host: ["151.101.3.42"],
    )


# page 7 of the PDF, in ASCII as the generated PDF's Helvetica carries it
PAGE_7 = (
    "Lemma 2. Let f (t) be a function where f'(t) is eventually constant. For the\n"
    "ReLU activation function g(t) = max(f (t), 0),\nProof. Proof is relegated to appendix A.3\n"
    "Theorem 1. Let f in A k be a scalar-valued function f : Rd -> R.\nFor any selection of W0 and b0,"
)
PAGE_7_PDF = pdf_bytes([str(line) for line in PAGE_7.splitlines()])


def huster_client(tmp_path, pdf_answer=None) -> lit.Client:
    answers = {HTML_URL: (200, HUSTER_HTML.encode()), PDF_URL: pdf_answer or (200, PAGE_7_PDF)}
    return client(tmp_path, answers)


def test_lit_read_finds_a_theorem_by_the_number_its_pdf_prints(tmp_path, monkeypatch):
    c = huster_client(tmp_path)
    code, out = printed.read_statement(c, ID, "Theorem 1")
    assert code == 0 and out.splitlines()[0] == (
        f"Theorem 1 is the paper's number ({PDF_URL}, p. 1); {HTML_URL} numbers it Theorem 4.1"
    )
    assert "2k" in out
    code, out = printed.read_statement(c, ID, "Theorem 4.1")
    assert code == 0 and out.splitlines()[0].endswith("cite Theorem 1") and "2k" in out
    code, out = printed.read_statement(c, ID, "Lemma 2")
    assert code == 0 and out.splitlines()[0] == f"Lemma 2: numbered alike by {HTML_URL} and the paper's PDF"
    assert len(list(tmp_path.glob("pdf/*.pages.json"))) == 1
    monkeypatch.setattr(fulltext, "pdf_pages", lambda *a: None)  # the text layer is read once, then kept
    kept, _ = printed.pages(c, ID)
    assert kept is not None and kept.url == PDF_URL and "Theorem 1. Let f in A k be" in kept.pages[0]


def test_lit_read_of_a_theorem_without_a_pdf_says_the_htmls_numbering_is_unconfirmed(tmp_path):
    c = huster_client(tmp_path, (404, b""))
    code, out = printed.read_statement(c, ID, "Theorem 4.1")
    assert code == 0 and "which can differ from the paper's" in out.splitlines()[0] and "2k" in out
    code, out = printed.read_statement(c, ID, "Theorem 1")
    assert code == 1 and "--page N" in out and "not in the outline" in out
    code, out = printed.read_statement(client(tmp_path / "none", {}), ID, "Theorem 1")
    assert code == 1 and f"no full text for {ID}" in out


def test_a_broken_pdf_is_no_pdf_and_says_so(tmp_path):
    assert printed.pages(huster_client(tmp_path, (200, b"%PDF-1.4 broken")), ID) == (
        None,
        f"{PDF_URL}'s text layer did not read",
    )
    pdf, why = printed.pages(huster_client(tmp_path / "down", (503, b"")), ID)
    assert pdf is None and why.startswith("its PDF was not reachable now")
    assert printed.placed(huster_pdf(), "", html(), "Table 1", ID) == (None, "")  # no statement: nothing to place


def test_a_caption_with_no_words_of_its_own_is_unconfirmed():
    tex = "\\begin{document}" + "\\begin{figure}\\caption{A neural network that implements it}\\end{figure}" * 2
    src = eprint.parse(tex + "\\end{document}", EPRINT)
    src.printed = fulltext.Printed(PDF_URL, ["Fig. 1. A neural network that implements it"])
    assert "before words of its caption that no other caption holds" in eprint.unprinted(src, src.envs[0], "Figure 1")


def test_the_cli_reads_a_statement_locator_through_the_pdf(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(lit, "client", lambda: huster_client(tmp_path))
    assert cli.run_lit(cli.build().parse_args(["lit", "read", ID, "--section", "Thm 1"])) == 0
    assert "numbers it Theorem 4.1" in capsys.readouterr().out


def test_lit_find_judges_a_statement_by_the_papers_number_as_cite_check_does(tmp_path):
    from tests.test_lit_eprint import tar_gz

    tex = f"\\documentclass{{svproc}}\\title{{{HUSTER_TITLE}}}\\begin{{document}}\\section{{A}}\\end{{document}}"
    answers = {HTML_URL: (200, HUSTER_HTML.encode()), PDF_URL: (200, PAGE_7_PDF),
               EPRINT: (200, tar_gz({"ms.tex": tex.encode()}))}  # fmt: skip
    c = client(tmp_path, answers)
    code, out = litfind.paper(c, ID, [THEOREM], "Theorem 1")
    assert code == 0 and out.startswith(f"found: {THEOREM[:80]!r} in Theorem 1") and "numbers it Theorem 4.1" in out
    code, out = litfind.paper(c, ID, [THEOREM])  # no section: found at the HTML's heading, told the paper's number
    assert code == 0 and "in Theorem 4.1" in out and "cite Theorem 1" in out
    code, out = litfind.paper(c, ID, [THEOREM], "Lemma 2")
    assert code == 1 and "not found" in out and "Theorem 4.1" in out
    code, out = litfind.paper(c, ID, [THEOREM], "Theorem 7")
    assert code == 1 and "--page N" in out and "is not in the outline" in out
    c = client(tmp_path / "down", {HTML_URL: (200, HUSTER_HTML.encode()), EPRINT: (503, b"")})
    code, out = litfind.paper(c, ID, [THEOREM], "Theorem 4.1")
    assert code == 0 and "the e-print was not reachable now" in out


# ---- cite-check ----


def claim(locator: str, quote: str = THEOREM) -> citecheck.Claim:
    return citecheck.Claim(Path("thesis.md"), 3, f"https://arxiv.org/abs/{ID}", ID, locator, quote, quote, frozenset())


def with_pdf(pages: list[str] | None, why: str = "") -> eprint.Source:
    src = eprint.parse("\\begin{document}\\section{A}\\end{document}", EPRINT)
    src.printed, src.no_pdf = (fulltext.Printed(PDF_URL, pages) if pages is not None else None), why
    return src


def check(locator: str, quote: str = THEOREM, pages: list[str] | None = HUSTER_PDF, why: str = ""):
    return citecheck.check_quotes(
        [claim(locator, quote)], lambda _id: (html(), ""), sources=lambda _id: (with_pdf(pages, why), "")
    )


def test_cite_check_takes_the_number_the_pdf_prints_and_notes_the_htmls():
    problems, notes, _ = check("Theorem 1")
    assert problems == [] and len(notes) == 1 and "numbers it Theorem 4.1" in notes[0]
    problems, notes, _ = check("Theorem 4.1")
    assert problems == [] and len(notes) == 1 and "cite Theorem 1" in notes[0]


def test_cite_check_still_fails_a_quote_the_statement_does_not_hold():
    problems, _, _ = check("Theorem 1", "For any selection of W_{0} and b_{0}, I(h)\\leq 3k")
    assert len(problems) == 1 and "quote not found" in problems[0]
    problems, _, _ = check("Lemma 2", THEOREM)  # in the full text, but not in Lemma 2
    assert len(problems) == 1 and "but elsewhere" in problems[0]


def test_cite_check_without_a_pdf_uses_the_htmls_numbering_with_a_note():
    problems, notes, _ = check("Theorem 4.1", pages=None, why="no PDF (HTTP 404)")
    assert problems == [] and "HTTP 404" in notes[0] and "--page N" in notes[0]
    problems, notes, _ = check("Theorem 7", pages=None, why="no PDF (HTTP 404)")
    assert problems == [] and any("no heading of" in n for n in notes)
    problems, notes, _ = citecheck.check_quotes(
        [claim("Theorem 4.1")], lambda _id: (html(), ""), sources=lambda _id: (None, "the e-print is a PDF")
    )
    assert problems == [] and "the e-print is a PDF" in notes[0]


def test_cite_check_reads_the_pdf_through_its_default_source(tmp_path, monkeypatch):
    """The production path: sources left default (printed.source over lit.client()), so the PDF confirms."""
    from tests.test_lit_eprint import tar_gz

    tex = (
        f"\\documentclass{{svproc}}\\title{{{HUSTER_TITLE}}}\\begin{{document}}\\section{{A}}\\end{{document}}".encode()
    )
    answers = {
        HTML_URL: (200, HUSTER_HTML.encode()),
        PDF_URL: (200, PAGE_7_PDF),
        EPRINT: (200, tar_gz({"ms.tex": tex})),
    }
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "_get", lambda url, timeout=20: (200, {}, ""))
    monkeypatch.setattr(citecheck.lit, "client", lambda: client(tmp_path / "lit", answers))
    note = tmp_path / "n.md"
    note.write_text(
        f'# x\n\n- Bound: "{THEOREM}" (SOURCED, [Limits](https://arxiv.org/abs/{ID}), Huster 2018, Theorem 1).\n'
    )
    _, _, notes = citecheck.check_notes([note])
    assert any(f"Theorem 1 is the paper's number ({PDF_URL}, p. 1)" in n for n in notes), notes


def test_the_pages_cache_is_kept_only_for_the_same_pdf(tmp_path):
    c = huster_client(tmp_path)
    first, _ = printed.pages(c, ID)
    (cache,) = tmp_path.glob("pdf/*.pages.json")
    rec = json.loads(cache.read_text())
    cache.write_text(json.dumps({**rec, "pages": ["kept"]}))
    assert printed.pages(c, ID)[0] == fulltext.Printed(PDF_URL, ["kept"])  # the same PDF: its pages are kept
    cache.write_text(json.dumps({"sha256": "0" * 64, "pages": ["another version's"]}))
    assert printed.pages(c, ID)[0] == first  # another PDF's pages are read again


# #887 new-cycle round 1: a line-start reference stood in for a heading the text layer splits ('Theorem' / '2.')
T1_WORDS = "Let H be a finite group acting on a set. Then the orbits partition it."
T2_WORDS = "Let G be a connected graph with n vertices and m edges. Then G has a spanning tree."
SPLIT = (
    "Theorem 1. {t1}\nAs in\nTheorem 1 we let G be a connected graph with n vertices and m edges.\nTheorem\n2. "
    + T2_WORDS
)


# round 2: a reference that ends a sentence ('Theorem 1. We now turn ...') before the split heading
ENDS = (
    "Theorem 1. {t1}\nThe constant is sharp, as shown after\nTheorem 1. We now turn to graphs.\nTheorem\n2. " + T2_WORDS
)
MATH = "\\frac{a}{b}\\leq c \\cdot d^{2} for all integers"  # the true Theorem 1 opens with math


@pytest.mark.parametrize(("t1", "page"), [(T1_WORDS, SPLIT), (MATH, SPLIT), (T1_WORDS, ENDS), (MATH, ENDS)])
def test_a_line_start_reference_never_stands_in_for_a_hidden_heading(t1, page):
    ft = outline(("Theorem 1", t1), ("Theorem 2", T2_WORDS))
    pr = fulltext.Printed(PDF_URL, [page.format(t1=t1)])
    head, note = printed.placed(pr, "", ft, "Theorem 2", ID)
    assert head == "Theorem 2" and "cite" not in note.split(":")[0] and "--page N" in note
    head, note = printed.placed(pr, "", ft, "Theorem 1", ID)
    assert head == "Theorem 1" and "Theorem 2" not in note


def test_a_lone_lemma_after_a_reference_is_not_confirmed():
    pr = fulltext.Printed(PDF_URL, ["We recall the bound of\nLemma 3: it is tight.\nLemma\n4. " + T2_WORDS])
    head, note = printed.placed(pr, "", outline(("Lemma 4", T2_WORDS)), "Lemma 4", ID)
    assert head == "Lemma 4" and "--page N" in note and "cite" not in note.split(":")[0]


def test_words_printed_under_two_numbers_confirm_neither():
    pr = fulltext.Printed(PDF_URL, [f"Theorem 1. {T2_WORDS}\nTheorem 3. {T2_WORDS}"])
    assert printed.paper(pr, "Theorem", [("Theorem 2", T2_WORDS)]) == {}


def test_a_statement_restated_later_is_ordered_by_its_first_print():
    """The PDF restates Theorem 1 after Theorem 2 (the HTML once): Theorem 1's first print keeps the order."""
    pr = fulltext.Printed(PDF_URL, [f"Theorem 1. {T1_WORDS}\nTheorem 2. {T2_WORDS}\nTheorem 1 (restated). {T1_WORDS}"])
    ft = outline(("Theorem 1", T1_WORDS), ("Theorem 2", T2_WORDS))
    assert printed.paper(pr, "Theorem", list(ft.sections)) == {0: ("1", 1), 1: ("2", 1)}


@pytest.mark.parametrize(
    ("page", "why"),
    [
        (f"Theorem 2. {T1_WORDS}\nTheorem 1. {T2_WORDS}", "out of order"),  # numbers fall in reading order
        (f"Theorem 1. {T2_WORDS}\nTheorem 1. {T1_WORDS}", "printed after"),  # positions cross the full text's order
        (f"Theorem 1. {T1_WORDS}\nTheorem 1. {T2_WORDS}", "one number twice"),
    ],
)
def test_a_map_that_is_not_one_to_one_and_in_order_confirms_none_of_it(page, why):
    ft = outline(("Theorem 1", T1_WORDS), ("Theorem 2", T2_WORDS))
    assert printed.paper(fulltext.Printed(PDF_URL, [page]), "Theorem", list(ft.sections)) == {}, why
    for loc in ("Theorem 1", "Theorem 2"):
        assert "--page N" in printed.placed(fulltext.Printed(PDF_URL, [page]), "", ft, loc, ID)[1], why


def test_an_appendix_number_after_a_numbered_one_is_in_order():
    ft = outline(("Theorem 2", T1_WORDS), ("Theorem A.1", T2_WORDS))
    page = f"Theorem 2. {T1_WORDS}\nTheorem A.1. {T2_WORDS}"
    assert printed.paper(fulltext.Printed(PDF_URL, [page]), "Theorem", list(ft.sections)) == {
        0: ("2", 1),
        1: ("A.1", 1),
    }


def test_a_full_text_without_statement_headings_says_so():
    """1412.6980 (Adam): its full text is the PDF, whose outline has no 'Theorem 4.1' heading."""
    ft = fulltext.FullText(PDF_URL, "pdf", [("1 Introduction", "words"), ("4 Convergence analysis", "Theorem 4.1")])
    head, note = printed.placed(huster_pdf(), "", ft, "Theorem 4.1", ID)
    assert head is None and f"{PDF_URL} has no Theorem headings to match the PDF's with" in note


def test_an_equation_another_equation_could_be_is_not_confirmed():
    """#887 new-cycle round 1: a never-typeset \\iffull equation 'x = 2k' took the PDF's '(1)' line by its one name;
    an equation is confirmed only by its whole text, so the correct quote of the typeset one is never failed."""
    tex = "\\newif\\iffull\\fullfalse\\begin{document}\\section{A}\\iffull\\begin{equation}x = 2k\\end{equation}\\fi"
    tex += "\\begin{equation}y \\leq 2k + 7\\end{equation}\\end{document}"
    src = eprint.parse(tex, EPRINT)
    src.printed = fulltext.Printed(PDF_URL, ["1 Intro\ny ≤ 2k + 7 (1)\nwhere y is the load."])
    ft = fulltext.from_text("1 Introduction\n" + "We study the load here. " * 60 + "\ny ≤ 2k + 7 (1)", HTML_URL, "html")
    c = citecheck.Claim(Path("n.md"), 1, f"https://arxiv.org/abs/{ID}", ID, "Eq. 1", "y ≤ 2k + 7", "y", frozenset())
    problems, notes, _ = citecheck.check_quotes([c], lambda _id: (ft, ""), sources=lambda _id: (src, ""))
    assert problems == [] and "prints no one line labelled (1)" in notes[0]


def test_an_equation_of_several_numbers_named_by_its_label_is_not_confirmed():
    """A \\label key names the whole align, not one of its numbers: no label line can confirm it."""
    tex = "\\begin{document}\\begin{align}a + b = c \\label{eq:pair} \\\\ d + e = f\\end{align}\\end{document}"
    src = eprint.parse(tex, EPRINT)
    src.printed = fulltext.Printed(PDF_URL, ["a + b = c (1)\nd + e = f (2)"])
    (env,) = src.envs
    assert printed.unprinted(src, env, "Eq. 1") == "" and "no one numbered row" in printed.unprinted(
        src, env, "eq:pair"
    )
    assert eprint.unprinted(src, env, "Eq. 1") != ""  # an equation's label is matched in devkit.printed alone (#889)


def test_a_number_two_captions_print_under_is_not_confirmed():
    tex = "\\begin{document}\\begin{table}\\caption{Scores on the first set}\\end{table}"
    tex += "\\begin{table}\\caption{Costs on the second set}\\end{table}\\end{document}"
    src = eprint.parse(tex, EPRINT)
    src.printed = fulltext.Printed(PDF_URL, ["Table 1: Scores on the first set\nTable 1: Costs on the second set"])
    assert "prints another table's caption under Table 1 too" in eprint.unprinted(src, src.envs[0], "Table 1")
