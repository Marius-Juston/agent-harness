"""A paper's LaTeX source from its arXiv e-print: the reference for a table's cells, an equation or an algorithm (#699).

arXiv's HTML and a PDF's text can lose what a claim from a table rests on: which column a number sits in (#698). The
e-print (https://arxiv.org/e-print/<id>) holds the LaTeX, so `dev lit read <id> --source` prints its outline and one
table, equation or algorithm, and cite-check compares a quote located at one with that environment's cells, column
by column (holds): an empty cell between two quoted cells has to be quoted (` | ` or ` & `), so a number read one
column off fails.

The archive is untrusted input: read in memory and never extracted, under caps (MAX_UNPACKED bytes unpacked,
MAX_MEMBERS members, MAX_TEX bytes per .tex file, MAX_TEXT bytes in all). Comments, `comment` environments and
`\\iffalse` blocks are dropped and `\\input`/`\\include` resolved before anything is read. A tarball can hold another
paper's draft beside the paper's (#916): the main file read is the one whose \\title is arXiv's title, or the source
is refused ('source title mismatch'), never guessed. Numbering follows the
counters as LaTeX sets them: one per float `\\caption` (a subfloat's does not count), one per numbered line of an
equation environment, `\\numberwithin` a section; a class that numbers otherwise can be off, so cite-check takes a
locator the source lacks as a note, never a problem. Nor is that numbering taken on trust (#851): an environment is
the paper's Table 2 or Eq. 3 only when the paper's PDF prints it so (unprinted; an equation's label in devkit.printed),
else cite-check falls back alike.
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
import xml.etree.ElementTree as ET
from collections.abc import Callable

from pylatexenc import latex2text, latexwalker, macrospec

from devkit import arxivid, fulltext, lit, netsafe, titlematch

logging.getLogger("pylatexenc").setLevel(logging.ERROR)  # tolerant parsing warns on every odd macro; the text stands

URL = "https://arxiv.org/e-print/{}"
META = "https://export.arxiv.org/api/query?id_list={}"  # a pinned version's own title: a title can change
MAX_UNPACKED = 200_000_000  # bytes the gzip stream may unpack to (figures included); more is refused
MAX_MEMBERS = 10_000
MAX_TEX = 5_000_000  # bytes of one .tex file
MAX_TEXT = 20_000_000  # bytes of .tex files in all, and of the document once its \input files are resolved
MAX_DEPTH = 20  # \input nesting
FORMAT = 3  # of a cached record: 3's main file has arXiv's exact title (#916); an older record is read again
MAX_README = 100_000  # bytes of a 00README, which names the main file
README = {"00README.json", "00README.XXX", "00README"}
MAIN_NAMES = {"main", "ms", "paper", "article", "manuscript"}  # a main file's usual names: a late tie-break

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
    """(name -> text of each .tex file, and of a 00README naming the main file, why there are none) of an e-print: a
    gzipped tar, or one gzipped .tex file, read in memory under the caps. A PDF, or an archive over a cap, gives none."""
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
                readme = posixpath.basename(m.name) in README and m.size <= MAX_README
                if not (m.isfile() and (m.name.endswith(".tex") or readme)) or m.size > MAX_TEX:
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
    return found, "" if any(n.endswith(".tex") for n in found) else "the e-print holds no .tex file"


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
    """(the main file's name, its text with comments dropped and \\input files resolved): choose() without a title
    to check. ('', '') when no file has `\\begin{document}`."""
    return choose(tex_files, "")[:2]


def choose(tex_files: dict[str, str], title: str) -> tuple[str, str, str]:
    """(the main file's name, its resolved text, why there is none) of an e-print's files (#916). The main file has
    `\\begin{document}`; of several, the one a 00README declares toplevel (arXiv's own word on it), then one with
    `\\documentclass`, then the one resolving the most \\input files, then one named main.tex (ms, paper ...), then the
    longest. With `title` (arXiv's), the best-ranked file whose \\title is that title (named()) is taken; none is:
    'source title mismatch'. A tarball can hold another paper's draft beside the paper's own (2108.04062), the longer
    of the two, or a companion paper's, whose title differs by one word."""
    clean = {name: strip_comments(text) for name, text in tex_files.items() if name.endswith(".tex")}
    top = _toplevel(tex_files)
    ranked = []
    for name, text in clean.items():
        if BEGIN_DOC in text:
            used: set[str] = set()
            whole = _resolve(text, posixpath.dirname(name), clean, 0, {name}, [MAX_TEXT], used)
            stem = posixpath.splitext(posixpath.basename(name))[0].lower()
            rank = (name in top, CLASS.search(whole) is not None, len(used), stem in MAIN_NAMES, len(whole))
            ranked.append((rank, name, whole))
    if not ranked:
        return "", "", "no .tex file has \\begin{document}"
    ranked.sort(key=lambda r: r[0], reverse=True)
    if not title:
        return ranked[0][1], ranked[0][2], ""
    for _, name, whole in ranked:
        if named(whole, title):
            return name, whole, ""
    _, name, whole = ranked[0]
    said = printed_title(whole)
    has = f"\\title {' '.join(said.split())[:120]!r}" if said else "no \\title"
    return "", "", f"source title mismatch: the main file {name} has {has}, not arXiv's title {title!r}"


CLASS = re.compile(r"\\document(?:class|style)\b")  # \documentstyle: a LaTeX 2.09 paper
TITLE = re.compile(r"\\(?:title|icmltitle|Title)\b\*?\s*")  # \titlerunning, a running head, is not one
NOTE = re.compile(r"\\(?:thanks|footnote)\*?\s*(?:\[[^\]]*\])?\s*\{")


def titles(doc: str) -> list[str]:
    """The LaTeX of each title `doc` sets (`\\title`, `\\icmltitle`), in order: the argument, not
    \\title[short]{long}'s short form, without its \\thanks or \\footnote."""
    found = []
    for m in TITLE.finditer(doc):
        at = _past_option(doc, m.end())
        if at < len(doc) and doc[at] == "{" and (body := _group(doc, at + 1)) is not None:
            found.append(_drop_notes(body))
    return found


def printed_title(doc: str) -> str:
    """The LaTeX of the title the paper prints: the last of its titles() set before the first `\\maketitle` of its
    body (an appended supplement's `\\title{Supplementary Material for X}\\maketitle` is not it), '' when none. Both
    branches of an `\\ifx ... \\else ... \\fi` are kept, so a dead branch's title set later refuses: never a guess."""
    start = doc.find(BEGIN_DOC)
    cut = doc.find("\\maketitle", max(start, 0)) if start >= 0 else -1
    said = titles(doc[:cut] if cut >= 0 else doc)
    return said[-1] if said else ""


def named(doc: str, title: str) -> bool:
    """`doc` sets `title` (arXiv's) as its own: its printed_title() reads as it, with the paper's macros if need be."""
    said = printed_title(doc)
    if not said:
        return False
    want = titlematch.key(title)
    if titlematch.same(titlematch.key(said), want):
        return True
    _, conv = _contexts(_user_macros(doc))
    return titlematch.same(titlematch.key(said, lambda s: _text(conv, s)), want)


def _past_option(text: str, at: int) -> int:
    """The index past an optional `[...]` argument at `at` (brackets and braces nested) and the space after it."""
    while at < len(text) and text[at].isspace():
        at += 1
    if at < len(text) and text[at] == "[":
        depth = 0
        for i in range(at, min(len(text), at + 10_000)):
            depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(text[i], 0) if text[i - 1] != "\\" else 0
            if depth == 0:
                at = i + 1
                break
        while at < len(text) and text[at].isspace():
            at += 1
    return at


def _drop_notes(title: str) -> str:
    out, at = [], 0
    while m := NOTE.search(title, at):
        out.append(title[at : m.start()])
        body = _group(title, m.end())
        at = m.end() + len(body) + 1 if body is not None else len(title)
    return "".join(out) + title[at:]


def _toplevel(found: dict[str, str]) -> set[str]:
    """The .tex files a 00README marks toplevel: arXiv's 00README.json ('usage': 'toplevel'), or the older
    00README.XXX's '<file> toplevel' lines."""
    top: set[str] = set()
    for name, text in found.items():
        if posixpath.basename(name) == "00README.json":
            with contextlib.suppress(json.JSONDecodeError, AttributeError, TypeError):
                top |= {s["filename"] for s in json.loads(text).get("sources", []) if s.get("usage") == "toplevel"}
        elif posixpath.basename(name) in README:
            top |= {m.group(1) for m in re.finditer(r"(?m)^\s*(\S+\.tex)\s+toplevel\b", text)}
    return {posixpath.normpath(t) for t in top if isinstance(t, str)}


def _resolve(
    text: str, here: str, clean: dict[str, str], depth: int, seen: set[str], budget: list[int], used: set[str]
) -> str:
    """`text` with each \\input file in place while `budget` (bytes still to add, shared by the whole document)
    lasts: a file input twice in each of 20 nested files cannot multiply the document past MAX_TEXT. `used` gathers
    the files put in."""

    def repl(m: re.Match) -> str:
        ref = m.group(1) or m.group(2) or posixpath.join(m.group(3) or "", m.group(4) or "")
        for base in (here, ""):
            for cand in (ref.strip(), ref.strip() + ".tex"):
                name = posixpath.normpath(posixpath.join(base, cand))
                if name in clean and name not in seen and depth < MAX_DEPTH and budget[0] >= len(clean[name]):
                    budget[0] -= len(clean[name])
                    used.add(name)
                    nxt = (clean[name], posixpath.dirname(name), clean, depth + 1, seen | {name}, budget, used)
                    return _resolve(*nxt)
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
    # an equation's: per number, the index of the row that carries it; [] when its rows are not its own (subequations)
    at: list[int] = dataclasses.field(default_factory=list)

    def name(self) -> str:
        nums = ", ".join(self.numbers) or "unnumbered"
        return f"{self.kind} {nums}" + (f" [{', '.join(self.labels)}]" if self.labels else "")

    def numbered(self, locator: str) -> "Env | None":
        """An equation narrowed to the one row carrying the number `locator` names ('Eq. 2', or the \\label key of a
        one-number equation); None when no one row carries it. Any other environment is itself. Which number a
        \\nonumber row belongs to is not guessed (#889: layouts differ), so it is in no number's rows."""
        if self.kind != "Eq.":
            return self
        k = self._index(locator)
        return None if k is None else dataclasses.replace(self, numbers=[self.numbers[k]], rows=[self.rows[self.at[k]]],
                                                          at=[0])  # fmt: skip

    def around(self, locator: str) -> "Env | None":
        """An equation's row carrying the number `locator` names, with the unnumbered rows next to it on either side,
        as one row: what a quote of a display that a \\nonumber row continues can fit (#889). None as numbered."""
        k = self._index(locator) if self.kind == "Eq." else None
        if k is None:
            return None
        lo = hi = self.at[k]
        while lo > 0 and lo - 1 not in self.at:
            lo -= 1
        while hi + 1 < len(self.rows) and hi + 1 not in self.at:
            hi += 1
        row = [" ".join(r[0] for r in self.rows[lo : hi + 1] if r)]
        return dataclasses.replace(self, numbers=[self.numbers[k]], rows=[row], at=[0])

    def _index(self, locator: str) -> int | None:
        m = ENV_LOCATOR.match(locator.strip())
        number = m.group(2) if m else self.numbers[0] if len(self.numbers) == 1 else ""
        if self.numbers.count(number) != 1 or len(self.at) != len(self.numbers):
            return None
        return self.numbers.index(number)


@dataclasses.dataclass
class Source:
    url: str
    main: str
    nfiles: int
    envs: list[Env]
    text: fulltext.FullText  # its sections as LaTeX (kind "latex"), so FullText.locate finds '3.2' or 'Results'
    plain: Callable[[str], str]  # LaTeX to text, with the paper's own macros
    printed: fulltext.Printed | None = None  # the paper's PDF text layer, which confirms a number (#851)
    no_pdf: str = "no PDF text was read"  # why `printed` is None

    def outline(self) -> str:
        count = {k: sum(len(e.numbers) for e in self.envs if e.kind == k) for k in ("Table", "Eq.", "Algorithm")}
        lines = [f"{self.url} (LaTeX source, {self.main} of {self.nfiles} .tex files; "
                 f"{count['Table']} tables, {count['Eq.']} equations, {count['Algorithm']} algorithms)"]  # fmt: skip
        for i, (head, body) in enumerate(self.text.sections):
            lines.append(f"  {head or '(front matter)'} ({len(body.split())} words)")
            for e in (e for e in self.envs if e.section == i):
                what = e.caption or (e.rows[0][0] if e.rows and e.rows[0] else "")
                lines.append(f"    {e.name()}: {' '.join(what.split())[:90]}")
        return "\n".join(lines)

    def find(self, locator: str) -> Env | None:
        """The environment a locator names: 'Table 2', 'Eq. (3)', 'Algorithm 1', or one of its \\label keys."""
        loc = locator.strip()
        if m := ENV_LOCATOR.match(loc):
            return next((e for e in self.envs if e.kind == kind(loc) and m.group(2) in e.numbers), None)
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


class _Walk:
    """One pass over the document in reading order, numbering sections, floats and equations as LaTeX does."""

    def __init__(self, doc: str, conv: latex2text.LatexNodes2Text) -> None:
        self.doc, self.conv = doc, conv
        self.count: dict[str, int] = {}
        self.sec = [0, 0, 0]
        self.appendix = False
        self.within = {m.group(1) for m in re.finditer(r"\\(?:numberwithin|counterwithin)\*?\{(\w+)\}\{section\}", doc)}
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
        self.count[counter] = self.count.get(counter, 0) + 1
        n = str(self.count[counter])
        return f"{self.secnum()}.{n}" if counter in self.within else n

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
                if level == 1:
                    self.count = {k: v for k, v in self.count.items() if k not in self.within}
                title = ".".join([self.secnum(), *map(str, self.sec[1:level])]) + " " + title
            self.heads.append((n.pos, n.pos + n.len, title, level))
        elif name == "appendix":
            self.appendix, self.sec = True, [0, 0, 0]
        elif name == "caption" and env is not None and not sub and env.kind != "Eq.":
            env.numbers.append(self.next(COUNTER[env.kind]))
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
            number = self.next("equation")
            new = Env("Eq.", [number], self.labels(n.nodelist, shallow=True), "", self.latex(n), [], len(self.heads))
            self.envs.append(new)
            first, self.sub_eq = len(self.envs), [number, 0]
            self.visit(n.nodelist, env, sub)
            new.rows = [r for e in self.envs[first:] for r in e.rows]
            self.sub_eq = []
        elif name in EQUATION_ONE or name in EQUATION_ROWS:
            self.equation(n, name in EQUATION_ROWS)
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
        numbers, labels, rows, at = [], [], [], []
        for line in lines:
            text = self.text([x for x in line if not _is_special(x, "&")])
            if not text:
                continue
            rows.append([text])
            tag = next((x for x in line if _is_macro(x, "tag")), None)
            if tag is not None and tag.nodeargd and tag.nodeargd.argnlist:
                numbers.append(self.text(tag.nodeargd.argnlist[-1:]).strip("()"))
            elif not any(_is_macro(x, "nonumber") or _is_macro(x, "notag") for x in line):
                numbers.append(self.equation_number())
            at += [len(rows) - 1] * (len(numbers) - len(at))
            labels += self.labels(line)
        if numbers:
            self.envs.append(Env("Eq.", numbers, labels, "", self.latex(n), rows, len(self.heads), at))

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
    return Source(
        url, main, nfiles, w.envs, fulltext.FullText(url, "latex", sections, levels), lambda s: _text(conv, s)
    )


# ---- the e-print, fetched once through dev lit's arXiv bucket and cached ----


def arxiv_id(ident: str) -> str:
    ax = arxivid.arxiv_parts(ident)
    return ax[0] if ax else arxivid.from_doi(ident.strip())


def source(c: lit.Client, ident: str) -> tuple[Source | None, str]:
    """(the paper's LaTeX source, or None and why there is none) for an arXiv id or an arXiv DOI. The resolved
    document, and a definite 'none' (no e-print, a PDF, a wrapper around a PDF), is cached for lit.CACHE_DAYS beside
    dev lit's full texts; one cached by an older FORMAT is read again. Raises lit.SourceError when arXiv's answer was
    transient (retry later)."""
    aid = arxiv_id(ident)
    if not aid:
        return None, f"{ident} is not an arXiv paper: only arXiv e-prints carry LaTeX source"
    url = URL.format(aid)
    path = c.dir / "eprint" / (hashlib.sha256(aid.encode()).hexdigest()[:32] + ".json")
    rec: dict | None = None
    with contextlib.suppress(FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
        rec = json.loads(path.read_text())
        if c.clock() - rec["t"] >= lit.CACHE_DAYS * 86400 or rec.get("format") != FORMAT:
            rec = None
    fresh = rec is None
    if rec is None:
        rec = {"t": c.clock(), "format": FORMAT, **_fetch(c, aid)}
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


def _fetch(c: lit.Client, aid: str) -> dict:
    url = URL.format(aid)
    try:
        status, blob = c._fetch_bytes("arxiv", url)
    except netsafe.Forbidden as exc:  # a redirect onto a host whose terms forbid automated access (#857)
        return {"none": f"{url}: {exc}"}
    if status != 200:
        return {"none": f"{url}: HTTP {status}"}
    if len(blob) >= lit.TEXT_CAP:
        return {"none": f"{url}: over {lit.TEXT_CAP - 1} bytes"}
    tex, why = files(blob)
    if why:
        return {"none": f"{url}: {why}"}
    first, doc, why = choose(tex, "")
    if not first:
        return {"none": f"{url}: {why}"}
    main, text, why = choose(tex, _arxiv_title(c, aid))
    if _wraps_pdf(text if main else doc):  # the file read, or the one a refusal names
        return {"none": f"{url}: the e-print wraps a PDF (\\includepdf), no LaTeX to read"}
    if not main:
        return {"none": f"{url}: {why}"}
    return {"url": url, "main": main, "nfiles": sum(n.endswith(".tex") for n in tex), "text": text}


def _wraps_pdf(doc: str) -> bool:
    body = doc[doc.find(BEGIN_DOC) :]
    return "\\includepdf" in body and not re.search(r"\\(?:section|begin\{(?:table|equation|align|algorithm))", body)


def _arxiv_title(c: lit.Client, aid: str) -> str:
    """arXiv's title for `aid` (its version's, when pinned), which the main file's \\title must match (#916). arXiv's
    API answers an empty feed now and then for a valid id: that, or an unreadable answer, is asked again live (the
    shared cache keeps the body), and twice is transient. Raises lit.SourceError ('arXiv title unavailable')."""
    why = "an empty answer"
    for live in (False, True):
        try:
            papers = lit.parse_arxiv(c.fetch("arxiv", META.format(aid), live=live))
        except (ValueError, ET.ParseError) as exc:
            papers, why = [], f"an unreadable answer ({type(exc).__name__})"
        if papers:
            return papers[0].title
    raise lit.SourceError(f"arXiv title unavailable for {aid} ({why})")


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


def unprinted(src: Source, env: Env, locator: str) -> str:
    """Why the paper's PDF does not confirm that `env` is what `locator` names, '' when it does (#851). A float: its
    printed heading ('Table 2', 'Fig. 2') before its caption's opening words, which no other caption of its kind
    shares, and no other caption printed under that number. An equation's printed label line is matched symbol by
    symbol in devkit.printed.unprinted (#889), which cite-check calls; here it is never confirmed. The source's own
    numbering is a reading of LaTeX that a class, a .sty or a conditional can change, so it never decides alone."""
    if src.printed is None:
        return src.no_pdf
    if env.kind == "Eq.":
        return "an equation's label is confirmed only by devkit.printed.unprinted"
    m = ENV_LOCATOR.match(locator.strip())
    number = (m.group(2) if m else env.numbers[0] if len(env.numbers) == 1 else "").upper()
    alike = [e for e in src.envs if e.kind == env.kind and e is not env]
    printed = _printed_as(src, env, alike)
    if printed == {number} and not any(number in _printed_as(src, e, [x for x in alike if x is not e] + [env])
                                       for e in alike):  # fmt: skip
        return ""
    if printed == {number}:
        return f"{src.printed.url} prints another {env.kind.lower()}'s caption under {env.kind} {number} too"
    if printed:
        return f"{src.printed.url} prints its caption under {env.kind} {', '.join(sorted(printed))}"
    return f"{src.printed.url} prints no {env.kind} heading before words of its caption that no other caption holds"


def _printed_as(src: Source, env: Env, alike: list[Env]) -> set[str]:
    """The numbers the PDF prints `env`'s caption under (fulltext.Printed.numbers), its words its own among `alike`."""
    words = fulltext.opening(env.caption, [e.caption for e in alike], least=2)
    lead = fulltext.lead(env.caption)
    return {n for n, _ in src.printed.numbers(env.kind, words, lead)} if src.printed and words else set()
