"""An equation's number confirmed on the paper's PDF (#889): the one printed line ending with its label '(3)', alone
on its page, prints the source's rendering of the equation symbol by symbol and in order. Under #887's rule (the
line holds the source's text whole) 1 of 235 numbered equations in the 30 cached e-prints with a PDF confirmed, and
0 of 1807.09705's: a text layer prints 'x1' for x_1, '‖' for \\|, 'V ∞ −∞' for V_{-∞}^{∞}. The printed lines below
are excerpts of the text layers of 1807.09705, 1706.03762 and math-ph/0609050 as pypdf reads them. No network."""

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import citecheck, eprint, fulltext, printed

ID = "1807.09705"
PDF_URL = f"https://arxiv.org/pdf/{ID}"
EPRINT = f"https://arxiv.org/e-print/{ID}"
HTML_URL = f"https://arxiv.org/html/{ID}"


def _source(body: str, pages: list[str], preamble: str = "") -> eprint.Source:
    src = eprint.parse(f"{preamble}\\begin{{document}}\\section{{A}}{body}\\end{{document}}", EPRINT)
    src.printed = fulltext.Printed(PDF_URL, pages)
    return src


def _eq(tex: str) -> str:
    return f"\\begin{{equation}}{tex}\\end{{equation}}"


@pytest.mark.parametrize(
    ("tex", "line"),
    [
        ("\\forall x_1, x_2 \\in X: d_Y(f(x_1),f(x_2)) \\leq k d_X (x_1,x_2)",
         "∀x1, x2 ∈ X : dY (f (x1), f (x2)) ≤ kdX (x1, x2) (1)"),
        ("\\forall i,j: y_i \\neq y_j \\rightarrow ||x_i-x_j||_p>c", "∀i, j : yi ⁄= yj → ||xi − xj ||p > c (1)"),
        ("\\|W\\|_\\infty=\\max_{w_i \\in W}\\|w_i\\|_1", "‖W ‖∞ = max wi∈W ‖wi‖1 (1)"),
        ("I(f) \\triangleq V_{-\\infty}^{\\infty}(f) + |f(\\infty)|+ |f(-\\infty)|",
         "I(f ) ≜ V ∞ −∞(f ) + |f (∞)| + |f (−∞)| (1)"),  # a superscript printed before its subscript
        ("I(h_{W_0,b_0}') \\leq 2k.", "I(h′ W0 ,b0 ) ≤ 2k. (1)"),  # a prime is a superscript too
        ("|f(x)-f(x+\\delta)| \\leq \\frac{2}{c}||\\delta||_p.", "|f (x) − f (x + δ)| ≤ 2 c ||δ||p. (1)"),
        ("\\mathrm{lrate} = d_{\\text{model}}^{-0.5} \\cdot \\min({step\\_num}^{-0.5}, {step\\_num} \\cdot "
         "{warmup\\_steps}^{-1.5})",
         "lrate = d−0.5 model · min(step_num−0.5, step_num · warmup_steps−1.5) (1)"),  # 1706.03762: '_' as itself
        ("\\mathcal{O} \\cong U(N)/ O(N).", "O ∼= U(N )/O(N ). (1)"),  # math-ph/0609050: '∼=' is how it prints ≅
        ("H_2(\\hat{\\mathbf{v}}) \\hat{\\mathbf{v}}= \\mathbf{e}_1,", "H2(ˆv)ˆv = e1, (1)"),  # an accent before
    ],
)  # fmt: skip
def test_an_equation_printed_symbol_by_symbol_under_its_label_is_confirmed(tex, line):
    src = _source(_eq(tex), [f"Let us bound it as\n{line}\nwhere it holds."])
    assert printed.unprinted(src, src.envs[0], "Eq. 1") == ""


@pytest.mark.parametrize(
    ("tex", "line", "why"),
    [
        ("y \\leq 2k + 7", "y ≤ 7k + 2 (1)", "the same symbols in another order"),
        ("y \\leq 2k + 7", "y ≥ 2k + 7 (1)", "another relation"),
        ("a \\neq b + c", "a = b + c (1)", "a negation's slash is a symbol"),
        ("y \\leq 2k + 7", "x + y ≤ 2k + 7 (1)", "the line holds more than the equation"),
        ("x + y \\leq 2k + 7", "y ≤ 2k + 7 (1)", "the line holds part of it"),
        ("y \\leq 2k + 7", "y ≤ 2k + 7 (2)", "another label"),
        ("y \\leq 2k + 7", "g = y ≤ 2k + 7(1)", "'(1)' run on to the text is no label"),
        ("x = 2k", "x = 2k (1)", "too short to tell one equation from another"),
    ],
)  # fmt: skip
def test_a_line_that_does_not_print_the_equation_whole_and_in_order_confirms_nothing(tex, line, why):
    src = _source(_eq(tex), [f"1 Intro\n{line}\nwhere y is the load."])
    assert "prints no one line labelled (1)" in printed.unprinted(src, src.envs[0], "Eq. 1"), why


def test_a_label_printed_twice_on_its_page_confirms_nothing():
    src = _source(_eq("y \\leq 2k + 7"), ["y ≤ 2k + 7 (1)\nas in the bound of\n(1)"])
    assert printed.unprinted(src, src.envs[0], "Eq. 1") != ""
    src = _source(_eq("y \\leq 2k + 7"), ["y ≤ 2k + 7 (1)", "as in the bound of\n(1)"])
    assert printed.unprinted(src, src.envs[0], "Eq. 1") == ""  # a reference on another page is not its rival


IFFULL = "\\newif\\iffull\\fullfalse"


def test_a_never_typeset_iffull_equation_takes_no_label():
    """#887's probe: a never-typeset \\iffull 'x = 2k' is the source's Eq. 1; the PDF prints 'y ≤ 2k + 7 (1)'.
    Neither the hidden equation nor the typeset one (the source's Eq. 2) is confirmed as Eq. 1 or Eq. 2."""
    src = _source(f"\\iffull{_eq('x = 2k')}\\fi{_eq('y \\leq 2k + 7')}", ["1 Intro\ny ≤ 2k + 7 (1)"], IFFULL)
    hidden, shown = src.envs
    assert "prints no one line labelled (1)" in printed.unprinted(src, hidden, "Eq. 1")
    assert "prints no one line labelled (2)" in printed.unprinted(src, shown, "Eq. 2")


@pytest.mark.parametrize(
    "hidden",
    ["y \\leq 2k + 7", "y \\le 2k+7", "{y} \\leq {2k} + 7", "y \\leq 2 k + 7."],  # the same symbols, spelt otherwise
)
def test_a_never_typeset_lookalike_of_the_printed_line_confirms_neither(hidden):
    """#887's lookalike: a hidden \\iffull equation alike in every symbol to the typeset one is the source's Eq. 1;
    the PDF prints 'y ≤ 2k + 7 (1)'. Both fit that line, so it confirms neither: the note, never a problem."""
    src = _source(f"\\iffull{_eq(hidden)}\\fi{_eq('y \\leq 2k + 7')}", ["1 Intro\ny ≤ 2k + 7 (1)"], IFFULL)
    assert all(printed.unprinted(src, e, f"Eq. {e.numbers[0]}") != "" for e in src.envs)
    ft = fulltext.from_text("1 Introduction\n" + "We study the load here. " * 60 + "\ny ≤ 2k + 7 (1)", HTML_URL, "html")
    c = citecheck.Claim(Path("n.md"), 1, f"https://arxiv.org/abs/{ID}", ID, "Eq. 1", "y ≤ 2k + 7", "y", frozenset())
    problems, notes, _ = citecheck.check_quotes([c], lambda _id: (ft, ""), sources=lambda _id: (src, ""))
    assert problems == [] and "prints no one line labelled (1)" in notes[0]


def test_a_confirmed_equation_holds_the_quote_to_its_cells():
    """The confirmed path end to end: a quote of another equation's numbers at the confirmed Eq. 1 is a problem."""
    src = _source(_eq("y \\leq 2k + 7") + _eq("z = 3m - 1"), ["1 Intro\ny ≤ 2k + 7 (1)\nz = 3m − 1 (2)"])
    ft = fulltext.from_text(
        "1 Introduction\n" + "We study the load here. " * 60 + "\ny ≤ 2k + 7 (1)\nz = 3m − 1 (2)", HTML_URL, "html"
    )

    def check(quote: str) -> tuple[list[str], list[str]]:
        c = citecheck.Claim(Path("n.md"), 1, f"https://arxiv.org/abs/{ID}", ID, "Eq. 1", quote, "y", frozenset())
        problems, notes, _ = citecheck.check_quotes([c], lambda _id: (ft, ""), sources=lambda _id: (src, ""))
        return problems, notes

    assert check("y \\leq 2k + 7") == ([], [])
    problems, _ = check("z = 3m - 1")
    assert "3, 1 not in the cells of Eq. 1" in problems[0]


def test_a_row_of_an_align_confirms_its_environment_and_identical_rows_confirm_neither():
    rows = "\\begin{align}p(c) = a + b_1 \\\\ q(c) = a - b_2\\end{align}"
    src = _source(rows, ["p(c) = a + b1 (1)\nq(c) = a − b2 (2)"])
    (env,) = src.envs
    assert printed.unprinted(src, env, "Eq. 1") == printed.unprinted(src, env, "Eq. 2") == ""
    src = _source(_eq("I(g') \\leq I(f')") + _eq("I(g') \\leq I(f')"), ["I(g′) ≤ I(f ′) (1)", "I(g′) ≤ I(f ′) (2)"])
    assert all(printed.unprinted(src, e, f"Eq. {e.numbers[0]}") != "" for e in src.envs)  # 1807.09705's (14), (34)


TOKENS = st.lists(st.sampled_from(["x", "y", "2", "k", "+", "=", "≤", "(", ")", "∈", "α", "_1", "^2", "_i", "'"]),
                  min_size=1, max_size=14)  # fmt: skip


@given(TOKENS, TOKENS)
def test_typeset_never_invents_or_drops_a_symbol(a, b):
    """Whatever the order: a match needs the same symbols, each as often, scripts and all."""
    row, line = "".join(a), "".join(b).replace("_", "").replace("^", "")
    bare = sorted(printed._flat(row).replace("_", "").replace("^", ""))
    if printed.typeset(row, line):
        assert bare == sorted(printed._flat(line))


@given(TOKENS)
def test_typeset_reads_a_row_printed_as_written(a):
    """A row printed with its script marks dropped, in its own order, always matches (if long enough)."""
    row = "".join(a)
    line = row.replace("_", "").replace("^", "")
    assert printed.typeset(row, line) == (len(printed._flat(line)) >= fulltext.LABELLED_MIN)


def test_a_superscript_moves_only_to_just_before_its_subscript():
    assert printed.typeset("V_a^b(f) + 1", "V b a(f) + 1")
    assert not printed.typeset("V_a^b(f) + 1", "b V a(f) + 1")  # not before its base
    assert not printed.typeset("V_a^b(f) + 1", "V a(f) b + 1")  # nor past what follows it
    far = "x_" + "a" * (printed.SCRIPT_MAX + 1)
    assert not printed.typeset(f"{far}^b + 1", f"x b {far[2:]} + 1")  # a subscript is short


def test_a_hidden_twin_with_its_scripts_swapped_confirms_neither():
    """#909 review round 1: the swap went one way only, so only the hidden x_2^{-1} fit a printed 'x −1 2'."""
    for hidden, shown in [("y = x_{2}^{-1} + k", "y = x^{2}_{-1} + k"), ("y = x^{2}_{-1} + k", "y = x_{2}^{-1} + k")]:
        src = _source(f"\\iffull{_eq(hidden)}\\fi{_eq(shown)}", ["y = x −1 2 + k (1)"], IFFULL)
        assert all(printed.unprinted(src, e, f"Eq. {e.numbers[0]}") != "" for e in src.envs)
    assert printed.typeset("y = x^{2}_{-1} + k", "y = x −1 2 + k")
    assert printed.typeset("y = x_{2}^{-1} + k", "y = x 2 −1 + k")


# ---- a multi-row display: Eq. N is the row numbered N, and a quote is held to that row (#909 review round 1) ----

SUMS = "1 Introduction\n" + "We study sums of reals in detail here. " * 60
ALIGN = "\\begin{align}a + b &= c + 1 \\\\ e + f &= g + 2\\end{align}"
PAGE = "a + b = c + 1 (1)\ne + f = g + 2 (2)"


def _check(src: eprint.Source, locator: str, quote: str, page: str) -> tuple[list[str], list[str]]:
    ft = fulltext.from_text(f"{SUMS}\n{page}", HTML_URL, "html")
    c = citecheck.Claim(Path("n.md"), 1, f"https://arxiv.org/abs/{ID}", ID, locator, quote, quote, frozenset())
    problems, notes, _ = citecheck.check_quotes([c], lambda _id: (ft, ""), sources=lambda _id: (src, ""))
    return problems, notes


def test_a_row_quoted_at_its_neighbours_number_is_a_problem():
    """Reviewer's reproduction (b): the paper prints the align's rows (1), (2); row (1) cited as 'Eq. 2' passed
    silently, as the line (2) printed a row of that align and the quote was held to the whole display."""
    src = _source(ALIGN, [f"1 Intro\n{PAGE}\nwhere all are reals."])
    problems, _ = _check(src, "Eq. 2", "a + b = c + 1", PAGE)
    assert "the quote is Eq. 1 of the LaTeX source" in problems[0] and "not Eq. 2" in problems[0]
    assert _check(src, "Eq. 2", "e + f = g + 2", PAGE) == ([], [])
    assert _check(src, "Eq. 1", "a + b = c + 1", PAGE) == ([], [])


def test_a_hidden_iffull_equation_shifting_an_aligns_rows_confirms_neither_row():
    """Reviewer's reproduction (a): a never-typeset \\iffull equation makes the source number the align's rows 2, 3
    while the paper prints (1), (2). Its Eq. 2 (row (1)) was confirmed by row (2)'s line; now neither row is."""
    src = _source(f"\\iffull{_eq('h = 0')}\\fi{ALIGN}", [f"1 Intro\n{PAGE}\nwhere all are reals."], IFFULL)
    problems, notes = _check(src, "Eq. 2", "a + b = c + 1", PAGE)
    assert problems == [] and "prints no one line labelled (2)" in notes[0]
    assert printed.unprinted(src, src.envs[-1], "Eq. 3") != ""


@pytest.mark.parametrize(
    ("tex", "page"),
    [
        (ALIGN, PAGE),
        ("\\begin{gather}a + b = c + 1 \\\\ e + f = g + 2\\end{gather}", PAGE),
        ("\\begin{eqnarray}a + b &=& c + 1 \\\\ e + f &=& g + 2\\end{eqnarray}", PAGE),
        ("\\begin{flalign}a + b &= c + 1 \\\\ e + f &= g + 2\\end{flalign}", PAGE),
        ("\\begin{align}a + b &= c + 1 \\tag{1} \\\\ e + f &= g + 2 \\tag{2}\\end{align}", PAGE),
        ("\\begin{align}a + b &= c + 1 \\\\ z &= 0 \\nonumber \\\\ e + f &= g + 2\\end{align}",
         "a + b = c + 1 (1)\nz = 0\ne + f = g + 2 (2)"),
        ("\\begin{align}a + b &= c + 1 \\\\ z &= 0 \\notag \\\\ e + f &= g + 2\\end{align}",
         "a + b = c + 1 (1)\nz = 0\ne + f = g + 2 (2)"),
        ("\\begin{subequations}\\begin{align}a + b &= c + 1 \\\\ e + f &= g + 2\\end{align}\\end{subequations}",
         PAGE.replace("(1)", "(1a)").replace("(2)", "(1b)")),
    ],
)  # fmt: skip
def test_every_multi_row_display_confirms_a_number_by_its_own_row(tex, page):
    src = _source(tex, [page])
    one, two = ("Eq. 1a", "Eq. 1b") if "subequations" in tex else ("Eq. 1", "Eq. 2")
    assert _check(src, one, "a + b = c + 1", page) == ([], [])
    assert _check(src, two, "e + f = g + 2", page) == ([], [])
    problems, _ = _check(src, two, "a + b = c + 1", page)
    assert f"the quote is {one} of the LaTeX source" in problems[0]
    problems, _ = _check(src, one, "e + f = g + 2", page)
    assert f"the quote is {two} of the LaTeX source" in problems[0]


def test_a_multline_is_one_number_over_all_its_lines():
    src = _source("\\begin{multline}a + b + c \\\\ + d + e = 1\\end{multline}", ["a + b + c + d + e = 1 (1)"])
    assert printed.unprinted(src, src.envs[0], "Eq. 1") == ""


def test_a_number_is_its_own_row_and_no_unnumbered_row_is_assigned_to_one():
    """#909 review round 2, the lead's decision: which number a \\nonumber row continues is the layout's, not the
    source's, so Eq. N is the row carrying N alone; `around` adds the unnumbered rows next to it."""
    tex = (
        "\\begin{align}a + b &= c + 1 \\nonumber \\\\ &= g + 2 \\\\ e + f &= h + 3 \\\\ &= k + 4 \\nonumber\\end{align}"
    )
    (env,) = _source(tex, []).envs
    one, two = env.numbered("Eq. 1"), env.numbered("Eq. 2")
    assert one is not None and [r[0] for r in one.rows] == ["= g + 2"] and one.at == [0]
    assert two is not None and [r[0] for r in two.rows] == ["e + f = h + 3"]
    near = [env.around("Eq. 1"), env.around("Eq. 2")]
    assert [e.rows if e else None for e in near] == [[["a + b = c + 1 = g + 2"]], [["e + f = h + 3 = k + 4"]]]
    assert env.numbered("Eq. 3") is None and env.numbered("eq:none") is None  # two numbers: a label names neither
    assert env.around("Eq. 3") is None and env.around("eq:none") is None


# the reviewer's round-2 layouts: (a) a standalone unnumbered row between two numbers, (b) a row continuing the
# number above it, (c) the number on the last line of a two-line equation; rows quoted at each number
STANDALONE = (
    "\\begin{align} x + 1 &= 10 \\\\ y + 2 &= 20 \\nonumber \\\\ z + 3 &= 30 \\end{align}",
    "x + 1 = 10 (1)\ny + 2 = 20\nz + 3 = 30 (2)",
)
CONTINUED = (
    "\\begin{align} f &= a + 11 \\\\ &\\quad + c + 12 \\nonumber \\\\ g &= h + 13 \\end{align}",
    "f = a + 11 (1)\n+ c + 12\ng = h + 13 (2)",
)
LAST_LINE = (
    "\\begin{align} f &= a + 11 \\nonumber \\\\ &\\quad + c + 12 \\\\ g &= h + 13 \\end{align}",
    "f = a + 11\n+ c + 12 (1)\ng = h + 13 (2)",
)
# round 3: a fragment of an unnumbered row recurs in the other numbered row, (1)'s first line in (2), and mirrored
RECUR = (
    "\\begin{align} m &= a + b + c + d \\nonumber \\\\ &= u + v + w + z \\\\ s &= a + b + c + d + e \\end{align}",
    "m = a + b + c + d\n= u + v + w + z (1)\ns = a + b + c + d + e (2)",
)
MIRROR = (
    "\\begin{align} s &= a + b + c + d + e \\\\ m &= a + b + c + d \\nonumber \\\\ &= u + v + w + z \\end{align}",
    "s = a + b + c + d + e (1)\nm = a + b + c + d\n= u + v + w + z (2)",
)
PASS, NOTE = "pass", "note"


@pytest.mark.parametrize(
    ("layout", "locator", "quote", "want"),
    [
        (STANDALONE, "Eq. 1", "x + 1 = 10", PASS),
        (STANDALONE, "Eq. 2", "z + 3 = 30", PASS),
        (STANDALONE, "Eq. 2", "y + 2 = 20", NOTE),  # reproduction (a): it passed silently
        (STANDALONE, "Eq. 1", "y + 2 = 20", NOTE),
        (STANDALONE, "Eq. 2", "x + 1 = 10", "the quote is Eq. 1"),
        (STANDALONE, "Eq. 1", "z + 3 = 30", "the quote is Eq. 2"),
        (CONTINUED, "Eq. 1", "f = a + 11", PASS),
        (CONTINUED, "Eq. 1", "f = a + 11 + c + 12", NOTE),  # reproduction (b): the right citation got a problem
        (CONTINUED, "Eq. 2", "+ c + 12", NOTE),  # reproduction (b): it passed
        (CONTINUED, "Eq. 2", "g = h + 13", PASS),
        (CONTINUED, "Eq. 2", "f = a + 11", "the quote is Eq. 1"),
        (LAST_LINE, "Eq. 1", "+ c + 12", PASS),
        (LAST_LINE, "Eq. 1", "f = a + 11 + c + 12", NOTE),
        (LAST_LINE, "Eq. 1", "f = a + 11", NOTE),
        (LAST_LINE, "Eq. 2", "+ c + 12", "the quote is Eq. 1"),
        (LAST_LINE, "Eq. 2", "g = h + 13", PASS),
        (RECUR, "Eq. 1", "a + b + c + d", NOTE),  # round-3 reproduction: it was "the quote is Eq. 2, not Eq. 1"
        (RECUR, "Eq. 1", "m = a + b + c + d", NOTE),
        (RECUR, "Eq. 2", "a + b + c + d + e", PASS),
        (RECUR, "Eq. 2", "a + b + c + d", PASS),  # row 2 holds it: row N decides
        (RECUR, "Eq. 2", "= u + v + w + z", "the quote is Eq. 1"),
        (MIRROR, "Eq. 2", "a + b + c + d", NOTE),  # the mirror: in (2)'s unnumbered row and in row (1)
        (MIRROR, "Eq. 1", "a + b + c + d", PASS),
        (MIRROR, "Eq. 1", "= u + v + w + z", "the quote is Eq. 2"),
    ],
)  # fmt: skip
def test_a_quote_at_eq_n_passes_on_row_n_alone_is_a_problem_at_another_number_and_else_the_note(
    layout, locator, quote, want
):
    tex, page = layout
    problems, notes = _check(_source(tex, [page]), locator, quote, page)
    if want == PASS:
        assert (problems, notes) == ([], [])
    elif want == NOTE:
        assert problems == [] and "an unnumbered row next to the row numbered" in notes[0] and "--page" in notes[0]
    else:
        assert want in problems[0] and f"not {locator}" in problems[0]


def test_a_subequations_parent_number_has_no_row_of_its_own():
    tex = "\\begin{subequations}\\begin{align}a + b &= c + 1 \\\\ e + f &= g + 2\\end{align}\\end{subequations}"
    src = _source(tex, ["a + b = c + 1 (1)"])
    env = src.find("Eq. 1")
    assert env is not None and "has no one numbered row" in printed.unprinted(src, env, "Eq. 1")


def test_a_one_number_equation_named_by_its_label_key_is_confirmed():
    src = _source(_eq("y \\leq 2k + 7 \\label{eq:load}"), ["y ≤ 2k + 7 (1)"])
    env = src.find("eq:load")
    assert env is not None and printed.unprinted(src, env, "eq:load") == ""


@pytest.mark.parametrize("kind", ["table", "figure", "algorithm"])
def test_a_float_is_its_own_numbered_rows(kind):
    src = _source(f"\\begin{{{kind}}}\\caption{{Greedy pruning of the candidates}}\\end{{{kind}}}", [])
    (env,) = src.envs
    assert env.numbered(f"{env.kind} 1") is env


def test_without_the_pdf_no_equation_is_confirmed():
    src = _source(_eq("y \\leq 2k + 7"), [])
    src.printed, src.no_pdf = None, "no PDF (a 403)"
    assert printed.unprinted(src, src.envs[0], "Eq. 1") == "no PDF (a 403)"
