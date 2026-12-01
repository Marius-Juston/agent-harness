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
