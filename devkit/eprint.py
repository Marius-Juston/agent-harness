"""A paper's LaTeX source from its arXiv e-print: the reference for a table's cells, an equation or an algorithm (#699).

arXiv's HTML and a PDF's text can lose what a claim from a table rests on: which column a number sits in (#698). The
e-print (https://arxiv.org/e-print/<id>) holds the LaTeX, so `dev lit read <id> --source` prints its outline and one
table, equation or algorithm, and cite-check compares a quote located at one with that environment's cells, column
by column (holds): an empty cell between two quoted cells has to be quoted (` | ` or ` & `), so a number read one
column off fails.

The archive is untrusted input: read in memory and never extracted, under caps (MAX_UNPACKED bytes unpacked,
MAX_MEMBERS members, MAX_TEX bytes per .tex file, MAX_TEXT bytes in all). Comments, `comment` environments and
`\\iffalse` blocks are dropped and `\\input`/`\\include` resolved before anything is read. Numbering follows the
counters as LaTeX sets them: one per float `\\caption` (a subfloat's does not count), one per numbered line of an
equation environment, `\\numberwithin` a section; a class that numbers otherwise can be off, so cite-check takes a
locator the source lacks as a note, never a problem.

Numbered statements (theorems, lemmas, definitions: #851) number as the paper's `\\newtheorem`, `\\spnewtheorem` and
`\\declaretheorem` lines, or its llncs or svproc class, say. That is the paper's numbering, which arXiv's HTML can
lack, so `dev lit read <id> --section 'Theorem 1'` and cite-check find a statement by it (placed) and say when the
HTML numbers it otherwise. A number is the paper's only when the walk proves it (#887): a counter the paper sets by
hand, aliases, restates or shares from a file not read numbers nothing (Source.unproven), and the HTML's numbering
decides with a note. A float or equation counter set by hand alike.
"""

import contextlib
import dataclasses
import gzip
import hashlib
import io
import itertools
import json
import logging
import posixpath
import re
import tarfile
from collections.abc import Callable

from pylatexenc import latex2text, latexwalker, macrospec

from devkit import fulltext, lit, netsafe

logging.getLogger("pylatexenc").setLevel(logging.ERROR)  # tolerant parsing warns on every odd macro; the text stands

URL = "https://arxiv.org/e-print/{}"
MAX_UNPACKED = 200_000_000  # bytes the gzip stream may unpack to (figures included); more is refused
MAX_MEMBERS = 10_000
MAX_TEX = 5_000_000  # bytes of one .tex file
MAX_TEXT = 20_000_000  # bytes of .tex files in all, and of the document once its \input files are resolved
MAX_DEPTH = 20  # \input nesting

FLOATS = {"table": "Table", "sidewaystable": "Table", "wraptable": "Table", "figure": "Figure",
          "sidewaysfigure": "Figure", "wrapfigure": "Figure", "algorithm": "Algorithm"}  # fmt: skip
SUBFLOATS = {"subtable", "subfigure", "subfloat"}  # their captions number (a), (b), not the float
TABULAR = {"tabular", "tabular*", "tabularx", "tabulary", "longtable", "array", "supertabular", "NiceTabular"}
EQUATION_ONE = {"equation", "multline"}  # one number for the environment
EQUATION_ROWS = {"align", "gather", "eqnarray", "flalign", "alignat", "xalignat"}  # one per line
HEADS = {"section": 1, "subsection": 2, "subsubsection": 3}
KINDS = {"table": "Table", "tab": "Table", "figure": "Figure", "fig": "Figure", "eq": "Eq.", "eqn": "Eq.",
         "equation": "Eq.", "alg": "Algorithm", "algorithm": "Algorithm"}  # fmt: skip
COUNTER = {"Table": "table", "Figure": "figure", "Algorithm": "algorithm", "Eq.": "equation"}
ENV_LOCATOR = re.compile(
    r"(?i)^(table|tab|figure|fig|equation|eqn|eq|algorithm|alg)\.?\s*\(?([A-Z]?\d+(?:\.\d+)*[a-z]?)\)?$"
)
WITHIN = re.compile(r"\\(?:numberwithin|counterwithin)\*?\s*\{\s*(\w+)\s*\}\s*\{\s*(\w+)\s*\}")
# The paper sets a counter by hand, aliases it or redefines how it prints: the walk cannot prove its numbers (#851)
SET_COUNTER = re.compile(
    r"\\(?:setcounter|addtocounter|stepcounter|refstepcounter|counterwithout|newaliascnt)\*?\s*\{\s*(\w+)\s*\}"
    r"(?:\s*\{\s*(\w+)\s*\})?|\\(?:(?:re)?newcommand\*?\s*\{?|def)\s*\\the(\w+)"
)
RESTATABLE = re.compile(r"\\begin\s*\{restatable\*?\}")  # thmtools' (thm-restate): numbered by where it first is
SIBLING, PARENT, NAME = ("sibling", "numberlike", "sharenumber"), ("parent", "numberwithin", "within"), ("name", "title", "heading")  # fmt: skip
# thmtools' \declaretheorem keys, each with its synonyms
# \newtheorem{env}[shared]{Title}[within], amsthm's alike, and Springer's \spnewtheorem (its fonts follow); a star:
# unnumbered
NEWTHEOREM = re.compile(
    r"\\(?:sp)?newtheorem(\*?)\s*\{\s*([\w*]+)\s*\}\s*(?:\[\s*(\w+)\s*\]\s*)?\{((?:[^{}]|\{[^{}]*\})*)\}"
    r"(?:\s*\[\s*(\w+)\s*\])?"
)
DECLARETHEOREM = re.compile(r"\\declaretheorem\s*(?:\[([^\]]*)\])?\s*\{([^{}]+)\}(?:\s*\[([^\]]*)\])?")  # thmtools
# Classes that number statements without a \newtheorem in the paper (docs/research/agent-harness.md, statement
# numbering). llncs: each its own counter, all sharing theorem's with the envcountsame option, within sections with
# envcountsect, reset at each section with envcountreset. svproc without options numbers alike (arXiv 1807.09705's
# PDF); its options are not known, so svproc with an envcount option proves no number.
SPRINGER = {"llncs", "svproc"}
ENVCOUNT = ("envcountsame", "envcountsect", "envcountreset")
SPRINGER_STATEMENTS = ("theorem", "case", "conjecture", "corollary", "definition", "example", "exercise", "lemma",
                       "note", "problem", "property", "proposition", "question", "solution", "remark")  # fmt: skip
SEP = "\ue000"  # a cell boundary in compared text: a private-use character normalise() keeps
CELL_BAR = re.compile(r"(?<!\\)&|\|")  # a cell boundary as a quote writes it: ` | ` (the HTML) or ` & ` (the LaTeX)
NUMBERS = re.compile(r"\d+(?:[.,]\d+)*")

WALK_MACROS = [
    macrospec.MacroSpec("caption", "*[{"),
    macrospec.MacroSpec("captionof", "*{[{"),
    macrospec.MacroSpec("tag", "*{"),
    macrospec.MacroSpec("multicolumn", "{{{"),
    macrospec.MacroSpec("multirow", "[{[{[{"),
    macrospec.MacroSpec("makecell", "[{"),
    macrospec.MacroSpec("cmidrule", "[{"),
    macrospec.MacroSpec("cline", "{"),
    macrospec.MacroSpec("hhline", "{"),
    macrospec.MacroSpec("addlinespace", "["),
    macrospec.MacroSpec("specialrule", "{{{"),
    macrospec.MacroSpec("numberwithin", "[{{"),
    macrospec.MacroSpec("counterwithin", "*{{"),
    macrospec.MacroSpec("rule", "[{{"),
]
# read as nothing: a citation or reference (the HTML's [39] is an elision in a quote), a label, a rule, a caption
# (a row of its own)
SILENT = ("cite", "citep", "citet", "citealp", "citealt", "citeauthor", "citeyear", "ref", "eqref", "autoref", "cref",
          "Cref", "label", "tag", "nonumber", "notag", "cmidrule", "cline", "hhline", "addlinespace", "specialrule",
          "toprule", "midrule", "bottomrule", "hline", "caption", "captionof", "rule")  # fmt: skip
TEXT_MACROS = [latex2text.MacroTextSpec(name, simplify_repl="") for name in SILENT] + [
    latex2text.MacroTextSpec("multicolumn", simplify_repl="%(3)s"),
    latex2text.MacroTextSpec("multirow", simplify_repl="%(6)s"),
    latex2text.MacroTextSpec("makecell", simplify_repl="%(2)s"),
]


# ---- the archive, read in memory under caps ----


class _Capped(io.RawIOBase):
    """A stream that refuses to give more than `cap` bytes in all (a decompression bomb stops at the cap)."""

    def __init__(self, f: io.BufferedIOBase, cap: int) -> None:
        super().__init__()
        self.f, self.cap, self.n = f, cap, 0

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        data = self.f.read(min(len(b), self.cap + 1 - self.n))
        self.n += len(data)
        if self.n > self.cap:
            raise OverflowError(f"unpacks to over {self.cap} bytes")
        b[: len(data)] = data
        return len(data)


def files(blob: bytes) -> tuple[dict[str, str], str]:
    """(name -> text of each .tex file, why there are none) of an e-print: a gzipped tar, or one gzipped .tex file,
    read in memory under the caps. A PDF, or an archive over a cap, gives none."""
    if blob.startswith(b"%PDF"):
        return {}, "the e-print is a PDF, not LaTeX"
    if not blob.startswith(b"\x1f\x8b"):
        return {}, "the e-print is neither a gzipped archive nor a PDF"
    found: dict[str, str] = {}
    total = 0
    try:
        with tarfile.open(fileobj=_Capped(gzip.GzipFile(fileobj=io.BytesIO(blob)), MAX_UNPACKED), mode="r|") as tar:
            for i, m in enumerate(tar):
                if i >= MAX_MEMBERS:
                    return {}, f"the e-print has over {MAX_MEMBERS} files"
                if not (m.isfile() and m.name.endswith(".tex")) or m.size > MAX_TEX:
                    continue
                total += m.size
                if total > MAX_TEXT:
                    return {}, f"the e-print's .tex files hold over {MAX_TEXT} bytes"
                if f := tar.extractfile(m):
                    found[posixpath.normpath(m.name)] = f.read(MAX_TEX).decode("utf-8", "replace")
    except OverflowError as exc:
        return {}, f"the e-print {exc}"
    except tarfile.ReadError:  # not a tar: arXiv gzips a single-file submission alone
        try:
            data = gzip.GzipFile(fileobj=io.BytesIO(blob)).read(MAX_TEX + 1)
        except (OSError, EOFError) as exc:
            return {}, f"the e-print does not unpack ({exc})"
        if len(data) > MAX_TEX or data.startswith(b"%PDF"):
            return {}, "the e-print is a PDF or over the size cap, not LaTeX"
        return {"main.tex": data.decode("utf-8", "replace")}, ""
    except (tarfile.TarError, OSError, EOFError) as exc:
        return {}, f"the e-print does not unpack ({exc})"
    return found, "" if found else "the e-print holds no .tex file"


# ---- one document: comments dropped, \input resolved ----

COMMENT = re.compile(r"(?<!\\)((?:\\\\)*)%.*")
COMMENT_ENV = re.compile(r"\\begin\{comment\}.*?\\end\{comment\}", re.S)
IF_TOKEN = re.compile(r"(?<!\\newif)\\(if(?!f\b)[a-zA-Z@]*|fi)\b")  # not \iff, nor the name \newif declares
INPUT = re.compile(
    r"\\(?:input|include|subfile)\s*\{([^{}]+)\}|\\input\s+([^\s{}\\]+)|\\(?:sub)?import\s*\{([^{}]*)\}\s*\{([^{}]+)\}"
)
BEGIN_DOC, END_DOC = r"\begin{document}", r"\end{document}"


def strip_comments(tex: str) -> str:
    """`tex` without its comments: a line that is only a comment goes, a trailing `% ...` goes (not `\\%`), and so do
    `comment` environments and `\\iffalse ... \\fi` (nested conditionals counted)."""
    lines = []
    for line in tex.splitlines():
        if line.lstrip().startswith("%"):
            continue
        lines.append(COMMENT.sub(r"\1", line))
    return _drop_iffalse(COMMENT_ENV.sub("", "\n".join(lines)))


def _drop_iffalse(tex: str) -> str:
    out, at = [], 0
    while (start := tex.find("\\iffalse", at)) >= 0:
        out.append(tex[at:start])
        depth, end = 0, len(tex)
        for m in IF_TOKEN.finditer(tex, start):
            depth += 1 if m.group(1) != "fi" else -1
            if depth == 0:
                end = m.end()
                break
        at = end
    return "".join(out) + tex[at:]


def document(tex_files: dict[str, str]) -> tuple[str, str]:
    """(the main file's name, its text with comments dropped and \\input files resolved). The main file has
    `\\begin{document}`; of several, the longest once resolved. ('', '') when none has."""
    clean = {name: strip_comments(text) for name, text in tex_files.items()}
    best = ("", "")
    for name, text in clean.items():
        if BEGIN_DOC in text:
            whole = _resolve(text, posixpath.dirname(name), clean, 0, {name}, [MAX_TEXT])
            if len(whole) > len(best[1]):
                best = (name, whole)
    return best


def _resolve(text: str, here: str, clean: dict[str, str], depth: int, seen: set[str], budget: list[int]) -> str:
    """`text` with each \\input file in place while `budget` (bytes still to add, shared by the whole document)
    lasts: a file input twice in each of 20 nested files cannot multiply the document past MAX_TEXT."""

    def repl(m: re.Match) -> str:
        ref = m.group(1) or m.group(2) or posixpath.join(m.group(3) or "", m.group(4) or "")
        for base in (here, ""):
            for cand in (ref.strip(), ref.strip() + ".tex"):
                name = posixpath.normpath(posixpath.join(base, cand))
                if name in clean and name not in seen and depth < MAX_DEPTH and budget[0] >= len(clean[name]):
                    budget[0] -= len(clean[name])
                    return _resolve(clean[name], posixpath.dirname(name), clean, depth + 1, seen | {name}, budget)
        return m.group(0)  # a missing file, a .bbl or a figure's .tikz: kept as written, read as nothing

    return INPUT.sub(repl, text)


# ---- environments, numbered as LaTeX numbers them ----


@dataclasses.dataclass
class Env:
    kind: str  # "Table", "Figure", "Algorithm" or "Eq."
    numbers: list[str]
    labels: list[str]
    caption: str
    latex: str  # as written, comments dropped
    rows: list[list[str]]  # each row's cells as plain text (the caption is a row of one cell); equations: a line each
    section: int  # index of the section it sits in

    def name(self) -> str:
        nums = ", ".join(self.numbers) or "unnumbered"
        return f"{self.kind} {nums}" + (f" [{', '.join(self.labels)}]" if self.labels else "")


@dataclasses.dataclass
class Source:
    url: str
    main: str
    nfiles: int
    envs: list[Env]
    text: fulltext.FullText  # its sections as LaTeX (kind "latex"), so FullText.locate finds '3.2' or 'Results'
    plain: Callable[[str], str]  # LaTeX to text, with the paper's own macros
    unproven: dict[str, str] = dataclasses.field(default_factory=dict)  # kind -> why no number of it is proven

    def outline(self) -> str:
        count = {k: sum(len(e.numbers) for e in self.envs if e.kind == k) for k in ("Table", "Eq.", "Algorithm")}
        said = sum(len(e.numbers) for e in self.envs if e.kind not in COUNTER)
        lines = [f"{self.url} (LaTeX source, {self.main} of {self.nfiles} .tex files; "
                 f"{count['Table']} tables, {count['Eq.']} equations, {count['Algorithm']} algorithms, "
                 f"{said} numbered statements)"]  # fmt: skip
        for i, (head, body) in enumerate(self.text.sections):
            lines.append(f"  {head or '(front matter)'} ({len(body.split())} words)")
            for e in (e for e in self.envs if e.section == i):
                what = e.caption or (e.rows[0][0] if e.rows and e.rows[0] else "")
                lines.append(f"    {e.name()}: {' '.join(what.split())[:90]}")
        return "\n".join(lines)

    def doubt(self, kind: str) -> str:
        """Why the walk cannot prove the numbers of `kind` ('Theorem'), '' when it can."""
        return next((why for k, why in self.unproven.items() if k.casefold() == kind.casefold()), "")

    def find(self, locator: str) -> Env | None:
        """The environment a locator names: 'Table 2', 'Eq. (3)', 'Algorithm 1', 'Theorem 1', or one of its \\label
        keys."""
        loc = locator.strip()
        if m := ENV_LOCATOR.match(loc):
            return next((e for e in self.envs if e.kind == kind(loc) and m.group(2) in e.numbers), None)
        if said := fulltext.statement(loc):
            if self.doubt(said[0]):
                return None
            return next(
                (e for e in self.envs if e.kind.casefold() == said[0].casefold() and said[1] in e.numbers), None
            )
        key = re.sub(r"^\\(?:ref|eqref|label)\{(.*)\}$", r"\1", loc)
        return next((e for e in self.envs if key in e.labels), None)


def kind(locator: str) -> str:
    """'Table', 'Figure', 'Algorithm' or 'Eq.' for a locator naming one ('Tab. 2', 'Eq. (3)'), else ''."""
    m = ENV_LOCATOR.match(locator.strip())
    return KINDS[m.group(1).lower()] if m else ""


def _contexts(user: dict[str, tuple[str, str]]) -> tuple[macrospec.LatexContextDb, latex2text.LatexNodes2Text]:
    """The parser's and the text converter's macro tables: the defaults, the ones above, then the paper's own
    (`user`: name -> (argument spec, replacement text))."""
    walk = latexwalker.get_default_latex_context_db()
    walk.add_context_category(
        "eprint", prepend=True, macros=WALK_MACROS + [macrospec.MacroSpec(k, spec) for k, (spec, _) in user.items()]
    )
    text = latex2text.get_default_latex_context_db()
    mine = [latex2text.MacroTextSpec(k, simplify_repl=repl) for k, (_, repl) in user.items()]
    text.add_context_category("eprint", prepend=True, macros=mine + TEXT_MACROS)
    return walk, latex2text.LatexNodes2Text(latex_context=text, math_mode="text")


RESERVED = {*HEADS, *SILENT, *(s.macroname for s in WALK_MACROS), "appendix"}  # a paper's redefinition is not read
NEWCOMMAND = re.compile(
    r"\\(?:(?:re|provide)?newcommand|DeclareRobustCommand)\*?\s*\{?\s*\\([a-zA-Z]+)\s*\}?\s*(?:\[(\d)\])?(\[[^\]]*\])?\s*\{"
    r"|\\def\s*\\([a-zA-Z]+)\s*\{"
)


def _group(text: str, start: int) -> str | None:
    """The text of the braced group whose `{` is just before `start`, or None when it is never closed."""
    depth = 1
    for i in range(start, min(len(text), start + 10_000)):
        c = text[i]
        if c == "\\":
            continue
        if c == "{" and text[i - 1] != "\\":
            depth += 1
        elif c == "}" and text[i - 1] != "\\":
            depth -= 1
            if depth == 0:
                return text[start:i]
    return None


def _user_macros(doc: str) -> dict[str, tuple[str, str]]:
    """name -> (argument spec, text) of each macro the paper defines with \\newcommand or an argumentless \\def, its
    text read with the macros defined so far, so `\\ours` reads as the name it stands for, as in the HTML."""
    raw: dict[str, tuple[str, str]] = {}
    for m in NEWCOMMAND.finditer(doc):
        body = _group(doc, m.end())
        if body is None or len(raw) >= 2000 or (m.group(1) or m.group(4)) in RESERVED:
            continue
        name, n, opt = (m.group(1), int(m.group(2) or 0), m.group(3)) if m.group(1) else (m.group(4), 0, None)
        spec = ("[" + "{" * (n - 1)) if opt and n else "{" * n
        raw[name] = (spec, body)
    user: dict[str, tuple[str, str]] = {}
    for _ in range(2):  # a macro's text may use another macro: read twice
        _, conv = _contexts(user)
        user = {k: (spec, _repl(conv, body)) for k, (spec, body) in raw.items()}
    return user


def _repl(conv: latex2text.LatexNodes2Text, body: str) -> str:
    marked = re.sub(r"#(\d)", lambda m: f"\ue001{m.group(1)}\ue001", body)
    text = _text(conv, marked).replace("%", "%%")
    return re.sub("\ue001(\\d)\ue001", r"%(\1)s", text)


def _text(conv: latex2text.LatexNodes2Text, latex: str) -> str:
    with contextlib.suppress(latexwalker.LatexWalkerError, IndexError, KeyError, ValueError, TypeError, RecursionError):
        return conv.latex_to_text(latex, tolerant_parsing=True)
    return latex


def _statements(
    doc: str, within: dict[str, int], reset: dict[str, int]
) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """(env -> (title, counter) of each statement environment the paper declares or its class predefines, the
    counter '' when it is unnumbered; counter -> why the walk cannot prove its numbers). `within` and `reset` gain
    each counter numbered within, or reset at, a heading (level). A counter is unproven when the paper sets it in a
    way the walk does not model or shares one declared outside the files read (a .sty, another class): a statement
    on it is not numbered, so no number of it is ever called the paper's."""
    found: dict[str, tuple[str, str]] = {}
    unproven: dict[str, str] = {}
    cls = re.search(r"\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^{}]+)\}", doc)
    if cls and cls[2].strip() in SPRINGER:
        options = {o.strip() for o in (cls[1] or "").split(",")}
        for env in SPRINGER_STATEMENTS:
            counter = "theorem" if "envcountsame" in options else env
            found[env] = (env.capitalize(), counter)
            if cls[2].strip() != "llncs" and options & set(ENVCOUNT):
                unproven[counter] = f"the {cls[2].strip()} class's {', '.join(sorted(options & set(ENVCOUNT)))}"
            elif "envcountsect" in options:
                within[counter] = 1
            elif "envcountreset" in options:
                reset[counter] = 1
    for m in sorted([*NEWTHEOREM.finditer(doc), *DECLARETHEOREM.finditer(doc)], key=lambda m: m.start()):
        if m.re is NEWTHEOREM:
            star, env, shared, title, parent = m.groups()
            declared = [(env.strip(), title, "no" if star else "", shared, parent)]
        else:
            keys = dict(
                (k.strip().lower(), v.strip())
                for k, _, v in (kv.partition("=") for kv in f"{m[1] or ''},{m[3] or ''}".split(","))
            )
            shared, parent = (next((keys[k] for k in ks if keys.get(k)), None) for ks in (SIBLING, PARENT))
            declared = [
                (env.strip(), next((keys[k] for k in NAME if keys.get(k)), env.strip().capitalize()),
                 keys.get("numbered", "").lower(), shared, parent)
                for env in m[2].split(",") if env.strip()
            ]  # fmt: skip
        for env, title, numbered, shared, parent in declared:
            counter = "" if numbered == "no" else found.get(shared, ("", shared))[1] if shared else env
            found[env] = (" ".join(re.sub(r"\\[a-zA-Z]+|[{}]", " ", title).split()), counter)
            if numbered not in ("", "no", "yes"):
                unproven[counter] = f"numbered={numbered}"
            elif shared and shared not in found and shared not in COUNTER.values():
                unproven[counter] = f"it shares the counter {shared}, declared outside the LaTeX read here"
            elif counter and not shared and parent:
                if parent in HEADS:
                    within[counter] = HEADS[parent]
                else:
                    unproven[counter] = f"numbered within {parent}"
    for m in WITHIN.finditer(doc):
        if m[2] not in HEADS:
            unproven[m[1]] = f"numbered within {m[2]}"
    for m in SET_COUNTER.finditer(doc):
        for c in filter(None, m.groups()):
            unproven[c] = f"{m[0]}: set by hand"
    if any(c in unproven for c in HEADS):  # a heading's number set by hand: so is everything numbered within it
        unproven |= {c: "its section's number is set by hand" for c in within}
    preamble = doc[: doc.find(BEGIN_DOC)] if BEGIN_DOC in doc else ""
    for env, (_, counter) in found.items():  # a macro or environment that opens one: the walk counts no use of it
        if counter and re.search(rf"\\begin\s*\{{{re.escape(env)}\}}", preamble):
            unproven[counter] = f"a macro opens {env}"
    if RESTATABLE.search(doc):  # a restated statement keeps its first number: the walk counts neither alike
        unproven |= {c: "a restatable statement" for _, c in found.values() if c}
    return found, unproven


class _Walk:
    """One pass over the document in reading order, numbering sections, floats and equations as LaTeX does."""

    def __init__(self, doc: str, conv: latex2text.LatexNodes2Text) -> None:
        self.doc, self.conv = doc, conv
        self.count: dict[str, int] = {}
        self.sec = [0, 0, 0]
        self.appendix = False
        # counter -> the heading level it is numbered within (1 section, 2 subsection), and those only reset there
        self.within = {m[1]: HEADS[m[2]] for m in WITHIN.finditer(doc) if m[2] in HEADS}
        self.reset: dict[str, int] = {}
        # counter -> why its numbers are not proven: the walk numbers nothing on it (#851)
        self.statements, self.unproven = _statements(doc, self.within, self.reset)
        self.envs: list[Env] = []
        self.heads: list[tuple[int, int, str, int]] = []  # (position, where its text starts, heading, level)
        self.sub_eq: list = []  # [number, lines so far] inside subequations

    def text(self, nodes: list) -> str:
        with contextlib.suppress(IndexError, KeyError, ValueError, TypeError, AttributeError, RecursionError):
            return " ".join(self.conv.nodelist_to_text([n for n in nodes if n is not None]).split())
        return ""

    def latex(self, node) -> str:
        return self.doc[node.pos : node.pos + node.len]

    def next(self, counter: str) -> str:
        """The counter's next number as printed, '' when its numbers are not proven."""
        if counter in self.unproven:
            return ""
        self.count[counter] = self.count.get(counter, 0) + 1
        n = str(self.count[counter])
        if level := self.within.get(counter, 0):
            return ".".join([self.secnum(), *map(str, self.sec[1:level]), n])
        return n

    def secnum(self) -> str:
        return chr(64 + self.sec[0]) if self.appendix and 0 < self.sec[0] <= 26 else str(self.sec[0])

    def visit(self, nodes: list, env: Env | None = None, sub: bool = False) -> None:
        for n in nodes:
            if n is None:
                continue
            if n.isNodeType(latexwalker.LatexMacroNode):
                self.macro(n, env, sub)
                self.visit(_inner(n), env, sub)
            elif n.isNodeType(latexwalker.LatexEnvironmentNode):
                self.environment(n, env, sub)
            elif n.isNodeType(latexwalker.LatexGroupNode) or n.isNodeType(latexwalker.LatexMathNode):
                self.visit(n.nodelist, env, sub)

    def macro(self, n, env: Env | None, sub: bool) -> None:
        name, args = n.macroname, (n.nodeargd.argnlist if n.nodeargd and n.nodeargd.argnlist else [])
        if name in HEADS:
            starred = bool(args) and args[0] is not None and self.text([args[0]]) == "*"
            level, title = HEADS[name], self.text(args[-1:]) if args else ""
            if not starred:
                self.sec[level - 1] += 1
                self.sec[level:] = [0] * (3 - level)
                within = self.within | self.reset
                self.count = {k: v for k, v in self.count.items() if within.get(k, 0) < level}
                title = ".".join([self.secnum(), *map(str, self.sec[1:level])]) + " " + title
            self.heads.append((n.pos, n.pos + n.len, title, level))
        elif name == "appendix":
            self.appendix, self.sec = True, [0, 0, 0]
        elif name == "caption" and env is not None and not sub and env.kind != "Eq.":
            env.numbers += filter(None, [self.next(COUNTER[env.kind])])
            env.caption = env.caption or self.text(args[-1:])
        elif name == "captionof" and not sub and args:
            if (kind := FLOATS.get(self.text(args[1:2]).strip())) is not None:
                self.next(COUNTER[kind])

    def environment(self, n, env: Env | None, sub: bool) -> None:
        name = n.environmentname
        if name.rstrip("*") in FLOATS and env is None:
            new = Env(FLOATS[name.rstrip("*")], [], [], "", self.latex(n), [], len(self.heads))
            self.envs.append(new)
            self.visit(n.nodelist, new, False)
            new.labels = list(dict.fromkeys(self.labels(n.nodelist)))
            new.rows = [[new.caption]] + (self.table_rows(n.nodelist) or [[self.text(n.nodelist)]])
        elif name in SUBFLOATS:
            self.visit(n.nodelist, env, True)
        elif name == "subequations":
            if not (number := self.next("equation")):
                self.visit(n.nodelist, env, sub)
                return
            new = Env("Eq.", [number], self.labels(n.nodelist, shallow=True), "", self.latex(n), [], len(self.heads))
            self.envs.append(new)
            first, self.sub_eq = len(self.envs), [number, 0]
            self.visit(n.nodelist, env, sub)
            new.rows = [r for e in self.envs[first:] for r in e.rows]
            self.sub_eq = []
        elif name in EQUATION_ONE or name in EQUATION_ROWS:
            self.equation(n, name in EQUATION_ROWS)
        elif (counter := self.statements.get(name, ("", ""))[1]) and (number := self.next(counter)):  # (#851)
            title = self.statements[name][0]  # a theorem, lemma or definition its counter numbers, inside a float too
            named = re.match(r"\\begin\{[^{}]*\}\s*\[([^\]]*)\]", self.latex(n))
            new = Env(title, [number], [], _text(self.conv, named[1]).strip() if named else "",
                      self.latex(n), [], len(self.heads))  # fmt: skip
            self.envs.append(new)
            self.visit(n.nodelist, env, sub)
            new.labels, new.rows = self.labels(n.nodelist, shallow=True), [[self.text(n.nodelist)]]
        else:
            self.visit(n.nodelist, env, sub)

    def labels(self, nodes: list, shallow: bool = False) -> list[str]:
        """The \\label keys among `nodes` and inside them (`shallow`: not inside a nested environment)."""
        found = []
        for n in nodes or []:
            if _is_macro(n, "label") and n.nodeargd and n.nodeargd.argnlist:
                found.append(self.latex(n.nodeargd.argnlist[-1]).strip("{} "))
            elif n is not None and not (shallow and n.isNodeType(latexwalker.LatexEnvironmentNode)):
                found += self.labels(_inner(n), shallow)
        return found

    def equation_number(self) -> str:
        if self.sub_eq:
            self.sub_eq[1] += 1
            return f"{self.sub_eq[0]}{chr(96 + self.sub_eq[1])}"
        return self.next("equation")

    def equation(self, n, per_line: bool) -> None:
        lines = _split(n.nodelist, lambda x: _is_macro(x, "\\")) if per_line else [n.nodelist]
        numbers, labels, rows = [], [], []
        for line in lines:
            text = self.text([x for x in line if not _is_special(x, "&")])
            if not text:
                continue
            rows.append([text])
            tag = next((x for x in line if _is_macro(x, "tag")), None)
            if tag is not None and tag.nodeargd and tag.nodeargd.argnlist:
                numbers.append(self.text(tag.nodeargd.argnlist[-1:]).strip("()"))
            elif not any(_is_macro(x, "nonumber") or _is_macro(x, "notag") for x in line):
                numbers += filter(None, [self.equation_number()])
            labels += self.labels(line)
        if numbers:
            self.envs.append(Env("Eq.", numbers, labels, "", self.latex(n), rows, len(self.heads)))

    def table_rows(self, nodes: list) -> list[list[str]]:
        rows: list[list[str]] = []
        for n in nodes or []:
            if n is None:
                continue
            if n.isNodeType(latexwalker.LatexEnvironmentNode) and n.environmentname in TABULAR:
                for line in _split(n.nodelist, lambda x: _is_macro(x, "\\") or _is_macro(x, "tabularnewline")):
                    cells = [self.text(c) for c in _split(line, lambda x: _is_special(x, "&"))]
                    if any(cells):
                        rows.append(cells)
                continue
            rows += self.table_rows(_inner(n))
        return rows


def _inner(n) -> list:
    """The nodes inside `n` in reading order: its arguments, then its body."""
    args = n.nodeargd.argnlist if getattr(n, "nodeargd", None) and n.nodeargd.argnlist else []
    return [a for a in args if a is not None] + list(getattr(n, "nodelist", None) or [])


def _is_macro(n, name: str) -> bool:
    return n is not None and n.isNodeType(latexwalker.LatexMacroNode) and n.macroname == name


def _is_special(n, chars: str) -> bool:
    return n is not None and n.isNodeType(latexwalker.LatexSpecialsNode) and n.specials_chars == chars


def _split(nodes: list, at: Callable) -> list[list]:
    out: list[list] = [[]]
    for n in nodes or []:
        if at(n):
            out.append([])
        else:
            out[-1].append(n)
    return out


TRIM = re.compile(r"(\\cmidrule(?:\[[^\]]*\])?)(\([a-z]*\))")  # booktabs' (lr) trim: no argument the parser knows


class Unreadable(Exception):
    """The LaTeX does not parse: nesting deeper than the parser's recursion allows, or a parser error."""


def parse(doc: str, url: str, main: str = "main.tex", nfiles: int = 1) -> Source:
    """The Source of one resolved document (document()). Raises Unreadable when it does not parse: the source is
    untrusted, and 500 nested braces exhaust the recursion of a parser that reads it."""
    try:
        user = _user_macros(doc)
        walk_db, conv = _contexts(user)
        # the parser reads (lr) blanked out, at the same length, so every position still points into `doc`
        parsed = TRIM.sub(lambda m: m.group(1) + " " * len(m.group(2)), doc)
        start = doc.find(BEGIN_DOC)
        end = doc.find(END_DOC, max(start, 0))
        w = _Walk(doc, conv)
        nodes, _, _ = latexwalker.LatexWalker(parsed, latex_context=walk_db, tolerant_parsing=True).get_latex_nodes(
            pos=max(start, 0), stop_upon_end_environment="document" if start >= 0 else None
        )
        w.visit(nodes)
    except (RecursionError, latexwalker.LatexWalkerError) as exc:
        raise Unreadable(f"the LaTeX does not parse ({type(exc).__name__})") from None
    body_end = end if end >= 0 else len(doc)
    cuts = [(0, max(start, 0), "", 0), *w.heads, (body_end, 0, "", 0)]
    sections, levels = [], []
    for (_, after, head, level), (nxt, _, _, _) in itertools.pairwise(cuts):
        sections.append((head, doc[after:nxt]))
        levels.append(level)
    kinds = [*((t, c) for t, c in w.statements.values()), *((k, c) for k, c in COUNTER.items())]
    unproven = {k: w.unproven[c] for k, c in kinds if c in w.unproven}
    text = fulltext.FullText(url, "latex", sections, levels)
    return Source(url, main, nfiles, w.envs, text, lambda s: _text(conv, s), unproven)


# ---- the e-print, fetched once through dev lit's arXiv bucket and cached ----


def arxiv_id(ident: str) -> str:
    m = lit.ARXIV_ID.match(ident.strip())
    return m.group(1) if m else lit._arxiv_from_doi(ident.strip())


def source(c: lit.Client, ident: str) -> tuple[Source | None, str]:
    """(the paper's LaTeX source, or None and why there is none) for an arXiv id or an arXiv DOI. The resolved
    document, and a definite 'none' (no e-print, a PDF, a wrapper around a PDF), is cached for lit.CACHE_DAYS beside
    dev lit's full texts. Raises lit.SourceError when arXiv's answer was transient (retry later)."""
    aid = arxiv_id(ident)
    if not aid:
        return None, f"{ident} is not an arXiv paper: only arXiv e-prints carry LaTeX source"
    url = URL.format(aid)
    path = c.dir / "eprint" / (hashlib.sha256(aid.encode()).hexdigest()[:32] + ".json")
    rec: dict | None = None
    with contextlib.suppress(FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
        rec = json.loads(path.read_text())
        if c.clock() - rec["t"] >= lit.CACHE_DAYS * 86400:
            rec = None
    fresh = rec is None
    if rec is None:
        rec = {"t": c.clock(), **_fetch(c, url)}
    if "none" in rec:
        src, why = None, rec["none"]
    else:
        try:
            src, why = parse(rec["text"], url, rec["main"], rec["nfiles"]), ""
        except Unreadable as exc:
            return None, f"{url}: {exc}"  # never cached: a later parser may read it
    if fresh:
        path.parent.mkdir(parents=True, exist_ok=True)
        netsafe.atomic_write(path, json.dumps(rec))
    return src, why


def _fetch(c: lit.Client, url: str) -> dict:
    status, blob = c._fetch_bytes("arxiv", url)
    if status != 200:
        return {"none": f"{url}: HTTP {status}"}
    if len(blob) >= lit.TEXT_CAP:
        return {"none": f"{url}: over {lit.TEXT_CAP - 1} bytes"}
    tex, why = files(blob)
    if not tex:
        return {"none": f"{url}: {why}"}
    main, doc = document(tex)
    if not main:
        return {"none": f"{url}: no .tex file has \\begin{{document}}"}
    body = doc[doc.find(BEGIN_DOC) :]
    if "\\includepdf" in body and not re.search(r"\\(?:section|begin\{(?:table|equation|align|algorithm))", body):
        return {"none": f"{url}: the e-print wraps a PDF (\\includepdf), no LaTeX to read"}
    return {"url": url, "main": main, "nfiles": len(tex), "text": doc}


def read(c: lit.Client, ident: str, section: str = "") -> tuple[int, str]:
    """`dev lit read --source`: (exit code, text): the LaTeX outline, one environment ('Table 2', 'Eq. 1',
    'Algorithm 1' or a \\label key) as written, or one section's LaTeX."""
    try:
        src, why = source(c, ident)
    except lit.SourceError as exc:
        return 1, f"no LaTeX source for {ident} now ({exc}): try again later"
    if src is None:
        return 1, f"no LaTeX source for {ident}: {why}. `uv run dev lit read {ident}` reads its HTML or PDF"
    if not section:
        return 0, src.outline()
    if env := src.find(section):
        return 0, f"{env.name()} ({src.url})\n{env.latex}"
    if not ENV_LOCATOR.match(section.strip()) and (found := src.text.locate(section)):
        return 0, found[1]
    return 1, f"{section!r} is not in the LaTeX outline:\n{src.outline()}"


# ---- a numbered statement by the paper's own numbering (#851) ----
# arXiv's HTML (LaTeXML) can number a theorem as the paper does not: 1807.09705's Theorem 1 is its HTML's Theorem
# 4.1, since LaTeXML does not know the class that numbers it. The LaTeX source's numbering is the paper's.


def pairs(src: Source, ft: fulltext.FullText) -> list[tuple[str, str, str, str]]:
    """(kind, the source's number, the full text's number, its heading) of each numbered statement, paired in
    reading order kind by kind; a kind the two count differently (a statement restated, one the source does not
    number) pairs none."""
    heads = [(said, h) for h, _ in ft.sections if (said := fulltext.statement(h))]
    out = []
    for k in dict.fromkeys(e.kind for e in src.envs if e.kind not in COUNTER and not src.doubt(e.kind)):
        mine = [n for e in src.envs if e.kind == k for n in e.numbers]
        theirs = [(said[1], h) for said, h in heads if said[0].casefold() == k.casefold()]
        if len(mine) == len(theirs):
            out += [(k, n, t, h) for n, (t, h) in zip(mine, theirs, strict=True)]
    return out


def placed(src: Source | None, why: str, ft: fulltext.FullText, locator: str) -> tuple[str | None, str]:
    """(the heading of `ft` holding the statement `locator` names, or None; which numbering found it, '' when `ft`
    and the paper number it alike). The paper's numbering, its LaTeX source's, decides when the source numbers
    statements of that kind; `ft`'s own otherwise. `why`: why there is no source ('' when none was asked)."""
    said = fulltext.statement(locator)
    if said is None:
        return None, ""
    k, num = said
    # (the source's number, the full text's number, its heading) of each statement of this kind
    paired = [(n, t, h) for kk, n, t, h in (pairs(src, ft) if src else []) if kk.casefold() == k.casefold()]
    if src is not None and src.find(locator):
        head, theirs = next(((h, t) for n, t, h in paired if n == num), (None, ""))
        say = f"numbers its {k.lower()}s otherwise, so none is paired with it" if head is None else ""
        say = f"numbers it {k} {theirs}" if head is not None and theirs != num else say
        return head, say and f"{k} {num} is the paper's number (its LaTeX source, {src.url}); {ft.url} {say}"
    if src is not None and (doubt := src.doubt(k)):
        why = f"{src.url} does not prove its {k.lower()} numbers: {doubt}"
    elif src is not None:
        if mine := next(((n, h) for n, t, h in paired if t == num), None):
            return mine[1], (f"{k} {num} is {ft.url}'s number; the paper's LaTeX source ({src.url}) numbers it "
                             f"{k} {mine[0]}: cite {k} {mine[0]}")  # fmt: skip
        why = f"{src.url} numbers no {k} {num}"
    found = ft.locate(locator)
    said_so = why and (f"{k} {num} numbered as {ft.url} numbers it, not by the paper's LaTeX source ({why}); check "
                       "the number on the paper's PDF page: `uv run dev lit read <id> --page N`")  # fmt: skip
    return (found[0] if found else None), said_so


def read_statement(c: lit.Client, ident: str, section: str) -> tuple[int, str]:
    """`dev lit read <id> --section 'Theorem 1'`: (exit code, text): the statement the paper numbers so, found by
    its LaTeX source's numbering when it has one, its full text's otherwise, under a line naming the numbering."""
    try:
        src, why = source(c, ident)
    except lit.SourceError as exc:
        src, why = None, f"the e-print was not reachable now ({exc})"
    env = src.find(section) if src is not None else None
    ours = f"{env.name()}: the paper's number (its LaTeX source, {src.url})" if src is not None and env else ""
    ft, no_text = c.full_text(ident)
    if ft is None and env is not None:
        return 0, f"{ours}; no full text ({no_text}), so its LaTeX as written:\n{env.latex}"
    if ft is None:
        return 1, f"no full text for {ident}: {no_text}"
    head, note = placed(src, why, ft, section)
    note = note or (f"{ours}, and {ft.url}'s" if ours else f"{head}: numbered as {ft.url} numbers it")
    if found := ft.locate(head) if head else None:
        return 0, f"{note}\n{found[1]}"
    if env is not None:
        return 0, f"{note}; its LaTeX as written:\n{env.latex}"
    return 1, f"{note}\n{section!r} is not in the outline:\n{ft.outline()}"


# ---- a quote against an environment's cells ----


def _key(cells: list[str]) -> str:
    """Cells as compared: each normalised (fulltext.normalise), joined by SEP, so an empty cell stays a cell."""
    return SEP.join(fulltext.normalise(x) for x in cells)


def _pattern(piece: str) -> str:
    """A regex for one normalised quote piece: an explicit cell boundary matches one boundary, and between two other
    characters one boundary may sit (a quote of adjacent cells need not mark them), never an empty cell, and never
    inside a number: cells 1 and 0.5 are not the quoted 10.5. The space normalise() keeps between two numbers stands
    for a space or one boundary."""

    def numeric(i: int) -> bool:
        ch = piece[i]
        near = piece[i - 1 : i] + piece[i + 1 : i + 2]
        return ch.isdigit() or (ch in ".," and any(x.isdigit() for x in near))

    out = []
    for i, ch in enumerate(piece):
        if ch == " ":
            out.append(f"[ {SEP}]")
            continue
        out.append(re.escape(ch))
        nxt = i + 1 < len(piece) and piece[i + 1] not in (SEP, " ")
        if ch != SEP and nxt and not (numeric(i) and numeric(i + 1)):
            out.append(f"{SEP}?")
    return "".join(out)


GAP_RX = f"(?:[^{SEP}]|(?<!{SEP}){SEP}(?!{SEP}))*?"  # an elision: across filled cells, never an empty one


def holds(src: Source, env: Env, quote: str) -> bool:
    """The quote is in one row of `env`, cell for cell: its ` | ` or ` & ` marks are cell boundaries, an elision
    (`...`, `[39]`) skips text within a row but never an empty cell, and both sides read as text (Source.plain)."""
    pieces = [p for p in fulltext.GAP.split(quote) if p.strip()]
    keys = [_key([src.plain(_escape(x)) for x in CELL_BAR.split(p)]) for p in pieces]
    keys = [k for k in keys if k.strip(SEP)]
    if not keys:
        return False
    rx = re.compile(GAP_RX.join(_pattern(k) for k in keys))
    return any(rx.search(_key(row)) for row in env.rows)


def missing_numbers(src: Source, env: Env, quote: str) -> list[str]:
    """The quote's numbers that are in no cell of `env` (an elision's [39] or [^4] is not the quote's)."""
    have = {n for row in env.rows for x in row for n in NUMBERS.findall(x)}
    said = " ".join(src.plain(_escape(p)) for p in fulltext.GAP.split(quote))
    return [n for n in NUMBERS.findall(said) if n not in have]


def _escape(s: str) -> str:
    """A quote's `%` read as a per cent sign, not a LaTeX comment."""
    return re.sub(r"(?<!\\)%", r"\\%", s)
