"""#849: the prose beside LaTeXML inline math survives, whatever shape the <math> element takes. Fixtures, no network."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import fulltext

# Each shape of <math> a page may hold, with a sentence before, between and after them; the footnote and the table
# cell hold math too. The unclosed <math> leaves its sentence inside it, as a browser shows it.
SHAPES = """<html><body><article><section><h2>3 Method</h2>
<div class="ltx_para"><p class="ltx_p">Sentence one comes first <math alttext="a" display="inline"><semantics><mrow>
<mrow><mi>a</mi><mo>+</mo><mn>1</mn></mrow></mrow><annotation-xml encoding="MathML-Content"><apply><plus/><ci>a</ci>
<cn type="integer">1</cn></apply></annotation-xml><annotation encoding="application/x-tex">a+1</annotation></semantics>
</math> sentence two sits between <math alttext="b"/> sentence three follows a self-closed one
<math alttext="c"><mi>c</mi> sentence four sits inside an unclosed one.</p>
<p class="ltx_p">Sentence five opens a paragraph <math alttext="d"><semantics><mi>d</mi><annotation-xml
encoding="MathML-Content"><ci>d</ci></annotation-xml></semantics></math><span class="ltx_note ltx_role_footnote"><sup
class="ltx_note_mark">1</sup><span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">1
</sup><span class="ltx_tag ltx_tag_note">1</span>Sentence six is a footnote <math alttext="e"><mi>e</mi></math>
sentence seven ends it.</span></span></span> sentence eight follows the footnote.</p></div>
<table class="ltx_tabular"><tr><td>Sentence nine in a cell <math alttext="f"><mrow><mi>f</mi></mrow></math>
sentence ten after it</td><td><math alttext="g"><mn>2</mn></math> sentence eleven in the next cell</td></tr></table>
<p class="ltx_p">Sentence twelve closes the section.</p></section></article></body></html>"""


def shapes() -> str:
    return fulltext.from_markup(SHAPES, "https://arxiv.org/html/2607.00001").whole()


@pytest.mark.parametrize("n", range(1, 13))
def test_every_sentence_beside_math_of_any_shape_renders(n):
    words = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
    assert re.search(rf"(?i)\bsentence {words[n - 1]}\b", shapes())


def test_math_inside_the_footnote_and_the_cell_reads_as_its_latex_and_its_tokens_do_not():
    text = shapes()
    assert "[footnote 1: Sentence six is a footnote e sentence seven ends it.]" in text
    assert "Sentence nine in a cell f sentence ten after it | g sentence eleven in the next cell" in text
    assert "a+1" not in text and "plus" not in text  # neither the TeX annotation nor the content MathML


# ---- a real paragraph (#849) ----

# arXiv 2512.08296 §4.3, verbatim: ten inline <math> elements between short runs of prose, one in the heading. The
# 236 arXiv papers in the lit cache (27,827 inline math elements) lose no prose beside math to either parser.
SCALING = (
    '<h4 class="ltx_title ltx_title_paragraph">The Efficiency-Tools Interaction Emerges as a Consistent '
    'Directional Pattern (<math id="S4.SS3.SSS0.Px2.m1" class="ltx_Math" alttext="\\hat{\\beta}=-0.096" '
    'display="inline" intent=":literal"><semantics><mrow><mover accent="true"><mi>β</mi><mo>^</mo>'
    "</mover><mo>=</mo><mrow><mo>−</mo><mn>0.096</mn></mrow></mrow><annotation "
    'encoding="application/x-tex">\\hat{\\beta}=-0.096</annotation></semantics></math>, <math '
    'id="S4.SS3.SSS0.Px2.m2" class="ltx_Math" alttext="p=0.002" display="inline" intent=":literal">'
    '<semantics><mrow><mi>p</mi><mo>=</mo><mn>0.002</mn></mrow><annotation encoding="application/x-tex">'
    'p=0.002</annotation></semantics></math>).</h4><p id="S4.SS3.SSS0.Px2.p5.1" class="ltx_p"><span '
    'id="S4.SS3.SSS0.Px2.p5.1.1" class="ltx_text ltx_font_bold">Error Amplification Exhibits '
    'Architecture-Dependent Catastrophic Failure Modes.</span> Table <a href="#S4.T5" title="Table 5 ‣ '
    "The Scaling Principle Enables Quantitative Architecture Selection. ‣ 4.3 Scaling principles ‣ 4 "
    'Experiments &amp; Results ‣ Towards a Science of Scaling Agent Systems" class="ltx_ref"><span '
    'class="ltx_text ltx_ref_tag">5</span></a> reveals dramatic variance in trace-level error '
    'amplification factors: single-agent (<math id="S4.SS3.SSS0.Px2.p5.m1" class="ltx_Math" '
    'alttext="A_{e}^{\\text{trace}}=1.0" display="inline" intent=":literal"><semantics><mrow><msubsup><mi>'
    "A</mi><mi>e</mi><mtext>trace</mtext></msubsup><mo>=</mo><mn>1.0</mn></mrow><annotation "
    'encoding="application/x-tex">A_{e}^{\\text{trace}}=1.0</annotation></semantics></math>), centralized '
    '(<math id="S4.SS3.SSS0.Px2.p5.m2" class="ltx_Math" alttext="A_{e}^{\\text{trace}}=4.4" '
    'display="inline" intent=":literal"><semantics><mrow><msubsup><mi>A</mi><mi>e</mi><mtext>'
    'trace</mtext></msubsup><mo>=</mo><mn>4.4</mn></mrow><annotation encoding="application/x-tex">'
    "A_{e}^{\\text{trace}}=4.4</annotation></semantics></math>), decentralized (<math "
    'id="S4.SS3.SSS0.Px2.p5.m3" class="ltx_Math" alttext="A_{e}^{\\text{trace}}=7.8" display="inline" '
    'intent=":literal"><semantics><mrow><msubsup><mi>A</mi><mi>e</mi><mtext>trace</mtext></msubsup><mo>'
    '=</mo><mn>7.8</mn></mrow><annotation encoding="application/x-tex">'
    'A_{e}^{\\text{trace}}=7.8</annotation></semantics></math>), hybrid (<math id="S4.SS3.SSS0.Px2.p5.m4" '
    'class="ltx_Math" alttext="A_{e}^{\\text{trace}}=5.1" display="inline" intent=":literal"><semantics>'
    "<mrow><msubsup><mi>A</mi><mi>e</mi><mtext>trace</mtext></msubsup><mo>=</mo><mn>5.1</mn></mrow>"
    '<annotation encoding="application/x-tex">A_{e}^{\\text{trace}}=5.1</annotation></semantics></math>), '
    'and independent multi-agent (<math id="S4.SS3.SSS0.Px2.p5.m5" class="ltx_Math" '
    'alttext="A_{e}^{\\text{trace}}=17.2" display="inline" intent=":literal"><semantics><mrow><msubsup>'
    "<mi>A</mi><mi>e</mi><mtext>trace</mtext></msubsup><mo>=</mo><mn>17.2</mn></mrow><annotation "
    'encoding="application/x-tex">A_{e}^{\\text{trace}}=17.2</annotation></semantics></math>). After '
    "controlling for other coordination metrics, neither the main effect of error amplification (<math "
    'id="S4.SS3.SSS0.Px2.p5.m6" class="ltx_Math" alttext="\\hat{\\beta}=0.014" display="inline" '
    'intent=":literal"><semantics><mrow><mover accent="true"><mi>β</mi><mo>^</mo></mover><mo>=</mo><mn>'
    '0.014</mn></mrow><annotation encoding="application/x-tex">\\hat{\\beta}=0.014</annotation></semantics>'
    '</math>, <math id="S4.SS3.SSS0.Px2.p5.m7" class="ltx_Math" alttext="p=0.658" display="inline" '
    'intent=":literal"><semantics><mrow><mi>p</mi><mo>=</mo><mn>0.658</mn></mrow><annotation '
    'encoding="application/x-tex">p=0.658</annotation></semantics></math>) nor its interaction with tool '
    'count (<math id="S4.SS3.SSS0.Px2.p5.m8" class="ltx_Math" alttext="A_{e}^{\\text{trace}}\\times T" '
    'display="inline" intent=":literal"><semantics><mrow><msubsup><mi>A</mi><mi>e</mi><mtext>'
    'trace</mtext></msubsup><mo lspace="0.222em" rspace="0.222em">×</mo><mi>T</mi></mrow><annotation '
    'encoding="application/x-tex">A_{e}^{\\text{trace}}\\times T</annotation></semantics></math>: <math '
    'id="S4.SS3.SSS0.Px2.p5.m9" class="ltx_Math" alttext="\\hat{\\beta}=0.022" display="inline" '
    'intent=":literal"><semantics><mrow><mover accent="true"><mi>β</mi><mo>^</mo></mover><mo>=</mo><mn>'
    '0.022</mn></mrow><annotation encoding="application/x-tex">\\hat{\\beta}=0.022</annotation></semantics>'
    '</math>, <math id="S4.SS3.SSS0.Px2.p5.m10" class="ltx_Math" alttext="p=0.332" display="inline" '
    'intent=":literal"><semantics><mrow><mi>p</mi><mo>=</mo><mn>0.332</mn></mrow><annotation '
    'encoding="application/x-tex">p=0.332</annotation></semantics></math>) reaches statistical '
    "significance.</p>"
)


def scaling() -> str:
    return fulltext.from_markup(f"<section>{SCALING}</section>", "https://arxiv.org/html/2512.08296").whole()


@pytest.mark.parametrize("prose", re.split(r"<math\b.*?</math>", SCALING, flags=re.S))
def test_every_run_of_a_real_paragraphs_prose_reads_between_its_math(prose):
    assert fulltext.normalise(re.sub(r"<[^>]+>", "", prose)) in fulltext.normalise(scaling())


def test_a_quote_across_a_real_paragraphs_math_matches_its_latex():
    assert scaling().endswith(
        "neither the main effect of error amplification (\\hat{\\beta}=0.014, p=0.658) nor its interaction with tool count"
        " (A_{e}^{\\text{trace}}\\times T: \\hat{\\beta}=0.022, p=0.332) reaches statistical significance."
    )
    assert fulltext.contains(
        scaling(), "trace-level error amplification factors: single-agent ($A_{e}^{\\text{trace}}=1.0$)"
    )


# ---- removing the math leaves the prose (#849) ----

MARK = "MATHX"  # every generated alttext: the text minus it is the text of the page without its math
WORDS = st.lists(
    st.sampled_from(["the", "model", "reaches", "at", "step", "and", "fails", "(", ")", ",", "."]), max_size=6
)
TOKEN = st.builds(
    lambda tag, s: f"<{tag}>{s}</{tag}>",
    st.sampled_from(["mi", "mn", "mo", "mtext"]),
    st.text(alphabet="xyzQ019+=<&", min_size=1, max_size=3).map(lambda s: s.replace("&", "&amp;").replace("<", "&lt;")),
)
# MathML as LaTeXML writes it: tokens nested in mrow/msup/semantics, with self-closed and annotation elements inside
MATHML = st.recursive(
    TOKEN
    | st.sampled_from(
        ["<mspace width='0.2em'/>", "<none/>", "<annotation encoding='application/x-tex'>q</annotation>"]
    ),
    lambda inner: st.builds(
        lambda tag, kids: f"<{tag}>{''.join(kids)}</{tag}>",
        st.sampled_from(["mrow", "msup", "msub", "mfrac", "semantics", "annotation-xml"]),
        st.lists(inner, max_size=3),
    ),
    max_leaves=8,
)
MATH = st.one_of(
    MATHML.map(lambda body: f'<math alttext="{MARK}" display="inline">{body}</math>'),
    st.just(f'<math alttext="{MARK}"/>'),
    MATHML.map(lambda body: f'<math alttext="{MARK}">{body}'),  # unclosed: what follows stays inside it
)
CONTAINERS = [
    "<p class='ltx_p'>{body}</p>",
    "<h3 class='ltx_title'>4.{n} {body}</h3>",  # numbered apart: a heading repeating the last one is dropped
    "<p>x<span class='ltx_note ltx_role_footnote'><sup class='ltx_note_mark'>2</sup><span class='ltx_note_outer'>"
    "<span class='ltx_note_content'><sup class='ltx_note_mark'>2</sup>{body}</span></span></span> y</p>",
    "<table class='ltx_tabular'><tr><td>{body}</td><td>z</td></tr></table>",
]


@st.composite
def page(draw) -> tuple[str, str]:
    """(a LaTeXML-like page, the same page with every <math> element removed)."""
    full, bare = [], []
    for n in range(draw(st.integers(1, 4))):
        box = draw(st.sampled_from(CONTAINERS))
        pieces = draw(st.lists(st.tuples(WORDS.map(" ".join), MATH, st.sampled_from(["", " "])), max_size=4))
        tail = " ".join(draw(WORDS))
        full.append(box.format(n=n, body="".join(f"{w}{sp}{m}{sp}" for w, m, sp in pieces) + tail))
        bare.append(box.format(n=n, body="".join(f"{w}{sp}{sp}" for w, _, sp in pieces) + tail))
    wrap = "<html><body><article><section><h2>1 Intro</h2>{}</section></article></body></html>"
    return wrap.format("\n".join(full)), wrap.format("\n".join(bare))


@settings(max_examples=300, deadline=None)
@given(page())
def test_removing_every_math_element_never_changes_the_text_outside_them(pages):
    full, bare = pages
    read = fulltext.from_markup(full, "u")
    plain = fulltext.from_markup(bare, "u")
    stripped = [(h.replace(MARK, "").split(), t.replace(MARK, "").split()) for h, t in read.sections]
    assert stripped == [(h.split(), t.split()) for h, t in plain.sections]
