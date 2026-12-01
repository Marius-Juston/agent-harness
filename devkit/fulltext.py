"""A paper's full text as an outline of sections, and verbatim quote matching against one of them (#512).

`dev cite-check` checks a recommendation-driving claim's quote against the section its locator names, and
`dev lit read` prints a paper's outline or one section, so an agent reads the part a claim rests on rather than the
abstract or the whole paper. Formats: arXiv's HTML rendering (LaTeXML) or any HTML page, Europe PMC's JATS XML,
PDF (pypdf), and plain text extracted from a PDF (CORE's `fullText`). Pure: lit.Client.full_text does the fetching and caching.

Numbers must survive (#698): LaTeXML math reads as its LaTeX (`alttext`), so 1.0·10^20 is `1.0\\cdot 10^{20}`, not
'1.0⋅1020'; a table row is one line with its cells joined by ` | ` and empty cells kept, so a number keeps its column;
a footnote mark reads `[^4]` and its text `[footnote 4: ...]`, never a digit glued to the number before it.
"""

import io
import json
import re
import subprocess
import sys
import unicodedata
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser

# Kinds whose sections come from heading-looking lines of extracted text, so a section boundary is a guess.
APPROXIMATE = frozenset({"pdf", "text"})
FORMAT = 3  # bump when parsing changes what a cached full text holds: older cache records are then read again (#698)
MARKUP = frozenset({"html", "xml"})  # the kinds a FORMAT bump re-reads (2: #698, 3: #849); cached PDF or text reads
MIN_WORDS = 1000  # fewer words is a landing page or an abstract, not a paper
FULLTEXT_META = ("citation_pdf_url", "citation_fulltext_html_url")  # a landing page's links to the paper, best first
MAX_META_LINKS = 3  # of them followed from one landing page
# A PDF is untrusted input: refused above PDF_MAX_BYTES, parsed in a subprocess limited to PDF_MEMORY and killed
# after PDF_SECONDS, and only its first MAX_PAGES pages are read. A refusal or a kill counts as no full text.
PDF_MAX_BYTES = 50_000_000
PDF_SECONDS = 30.0
PDF_MEMORY = 1_000_000_000  # bytes of address space the PDF subprocess may map
MAX_PAGES = 120
QUOTE_MIN_WORDS = 3  # a quote shorter than this proves little
PIECE_MIN_WORDS = 4  # each fragment of an elided quote ("a ... b", "[x] b")

ROMAN = r"(?-i:(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3}))"  # I to XXXIX: an IEEE section or table number
# A section number: 3.2, A.1, or an IEEE one, a Roman section with a lettered subsection and a numbered one (V-E2)
SECTION_NUMBER = rf"(?:{ROMAN}-[A-Z]\d*|\d+|[A-Z]|{ROMAN})(?:\.\d+)*"
# One table or figure number, and a list or range of them after a plural: 'Tables 2 and 4', 'Figs. 1-3' (#743)
TABLE_NUMBER = rf"(?:[A-Z]?\d+|{ROMAN}\b)"
TABLES = rf"[ \t]*{TABLE_NUMBER}(?:[ \t]*(?:,|and|&|to|[-–—])[ \t]*{TABLE_NUMBER})*"
# A numbered statement (a theorem-like environment) as notes write it, each word to the kind it names (#851)
STATEMENT_KINDS = {"theorem": "Theorem", "thm": "Theorem", "lemma": "Lemma", "lem": "Lemma", "proposition":
                   "Proposition", "prop": "Proposition", "corollary": "Corollary", "cor": "Corollary", "definition":
                   "Definition", "defn": "Definition", "def": "Definition", "conjecture": "Conjecture", "assumption":
                   "Assumption", "remark": "Remark"}  # fmt: skip
STATEMENT_NUMBER = r"(?:[A-Z]\.)?\d+(?:\.\d+)*(?![\w-])"  # 1, 4.1, A.2: never 'Theorem 1' of 'Theorem 10'
STATEMENT_WORD = r"(?:Theorem|Thm\.?|Lemma|Lem\.?|Proposition|Prop\.?|Corollary|Cor\.?|Definition|Defn?\.?|Conjecture|Assumption|Remark)"
STATEMENT = re.compile(rf"(?i)^\s*({STATEMENT_WORD})[ \t]*({STATEMENT_NUMBER})")
# A locator as notes write it: "abstract", "§3.2", "§V-E2", "§Results", "Section 4", "Appendix B", "Table 2",
# "Tables 2 and 4", "Fig. 3", "Eq. (1)", "Algorithm 1", "p. 7", "Theorem 1", "Lemma 4.2".
LOCATOR = re.compile(
    r"\babstract\b|§\s*[A-Za-z0-9][\w.]*(?:-[A-Za-z]\w*)*(?-i:(?:(?<![\d.])[ \t]+[A-Z][a-z]+)*)"
    r"|\b(?:Section|Sec\.)[ \t]+[\w.]+(?:-[A-Za-z]\w*)*|\bAppendix[ \t]+[A-Z0-9][\w.]*"
    rf"|\b(?:Tables|Figures|Figs\.){TABLES}|\b(?:Table|Tab\.|Figure|Fig\.)[ \t]*{TABLE_NUMBER}|\bpp?\.[ \t]*\d+"
    r"|\b(?:Equation|Eqn?\.|Algorithm|Alg\.)[ \t]*\(?[A-Z]?\d+(?:\.\d+)*[a-z]?\)?"
    rf"|\b{STATEMENT_WORD}[ \t]*{STATEMENT_NUMBER}",
    re.I,
)
# captions, equations, algorithms and pages: the whole text (and the LaTeX source's environment, devkit.eprint)
SECTIONLESS = re.compile(r"^(?:Table|Tab\.|Figure|Figs?\.|Equation|Eqn?\.|Algorithm|Alg\.|pp?\.)", re.I)
NUMBER = re.compile(rf"^\s*({SECTION_NUMBER})\.?(?:\s|$)")
NUMBERED = rf"(?:\d+|{ROMAN})(?:-[A-Z]\d*)?(?:\.\d+)*(?=[\s.]|$)"  # a locator's number before its name
# where a copy's body starts: a heading, or a line of its own ('Abstract', 'Abstract: We ...', '1. Introduction')
BODY_HEAD = re.compile(
    r"(?i)^\s*(?:[\dIVX]+\.?\s+)?(?:abstract|introduction|(?:table\s+of\s+)?contents|preface|foreword|summary|"
    r"keywords|index\s+terms)\s*(?:[:.—–-].*)?$"
)
BACK_MATTER = re.compile(r"\b(references|bibliography|acknowledge?ments?)\b", re.I)


@dataclass
class FullText:
    url: str
    kind: str  # "html", "xml" or "pdf"
    sections: list[tuple[str, str]]  # (heading, text) in reading order; the first heading may be "" (front matter)
    levels: list[int] = field(default_factory=list)  # each heading's depth: h1-h6, JATS <sec> nesting, 3.2 -> 2

    def words(self) -> int:
        return sum(len(t.split()) for _, t in self.sections)

    def outline(self) -> str:
        lines = [f"{self.url} ({self.kind}, {self.words()} words)"]
        lines += [f"  {h or '(front matter)'} ({len(t.split())} words)" for h, t in self.sections]
        return "\n".join(lines)

    def whole(self) -> str:
        return "\n".join(f"{h}\n{t}" for h, t in self.sections)

    def locate(self, locator: str) -> tuple[str, str] | None:
        """(the heading found, the text of that section and its subsections) for a section locator, else None."""
        loc = re.sub(r"^(?:§|Section\b|Sec\.)\s*", "", locator.strip(), flags=re.I).strip()
        if SECTIONLESS.match(loc):
            return None
        heads = [h for h, _ in self.sections]
        if said := statement(loc):  # 'Theorem 1': the heading that numbers it so, never 'Theorem 1.1' (#851)
            start = next((i for i, h in enumerate(heads) if statement(h) == said), None)
            return None if start is None else (heads[start], self.sections[start][1])
        if loc.lower() == "abstract":
            start = next((i for i, h in enumerate(heads) if re.search(r"\babstract\b", h, re.I)), None)
            return None if start is None else (heads[start], self.sections[start][1])
        app = re.match(r"(?i)appendix\s+(\S+)", loc)
        key = (app.group(1) if app else loc).rstrip(".:")
        number = re.fullmatch(SECTION_NUMBER, key) or re.match(NUMBERED, key)  # "3.1 Resampling" -> 3.1
        start = None
        if app:  # a heading that says so before a subsection numbered alike: 'Appendix B: Details', not 'B. Model'
            start = next(
                (i for i, h in enumerate(heads) if re.search(rf"(?i)\bappendix\s+{re.escape(key)}\b", h)), None
            )
        if start is None and number:  # by number only: X-A is never IX-A, nor VI III-A (#800, #759)
            same = [i for i, h in enumerate(heads) if _number(h) == number.group(0)]
            name = _fold(loc[number.end() :]) if not app else ""  # numbered twice (an appendix's own I, II): by name
            start = next((i for i in same if name and f" {name}" in f" {_fold(heads[i])}"), same[0] if same else None)
        if start is None and not re.fullmatch(SECTION_NUMBER, key):  # by name, from the start of a word
            want = _fold(key)
            start = next((i for i, h in enumerate(heads) if want and f" {want}" in f" {_fold(h)}"), None)
        if start is None:
            return None
        flat = len(self.levels) != len(heads)  # no levels kept: a cache record from before them
        levels = [_depth(h) for h in heads] if flat else self.levels
        # there every heading looks top-level, so an unnumbered one (a LaTeX \paragraph, which arXiv's HTML nests one
        # level deeper) belongs to the numbered section before it (#736)
        numbered = flat and bool(_number(heads[start]))
        end = start + 1
        while end < len(heads) and not BACK_MATTER.search(heads[end]):
            if not (levels[end] > levels[start] or (numbered and not _number(heads[end]))):
                break
            end += 1
        return heads[start], "\n".join(f"{h}\n{t}" for h, t in self.sections[start:end])


def from_record(rec: dict) -> FullText | None:
    """The FullText a cache record holds (lit.Client.full_text writes `t` plus the dataclass's fields), None for a
    cached 'none'. Raises KeyError or TypeError on a record of another shape. Records from before `levels` read."""
    if "none" in rec:
        return None
    if rec.get("format", 1) != FORMAT and rec["kind"] in MARKUP:
        raise KeyError("format")  # markup parsed by another parser version: read the paper again
    return FullText(rec["url"], rec["kind"], [tuple(s) for s in rec["sections"]], rec.get("levels") or [])


def statement(locator: str) -> tuple[str, str] | None:
    """(kind, number) of a numbered statement a locator or heading names: ('Theorem', '4.1') of 'Thm. 4.1' or of
    'Theorem 4.1 (Bound).'; None for anything else."""
    m = STATEMENT.match(locator)
    return (STATEMENT_KINDS[m.group(1).rstrip(".").lower()], m.group(2)) if m else None


def _number(heading: str) -> str:
    """'3.2' of '3.2 Results', 'A.1' of 'A.1 Proofs' or of 'Appendix A.1 Proofs'; '' when unnumbered."""
    m = NUMBER.match(re.sub(r"(?i)^\s*appendix\s+", "", heading))
    return m.group(1) if m else ""


def _depth(heading: str) -> int:
    """A heading's depth from its number alone: 1 for '3 Method', 'V Results' or an unnumbered heading, 2 for
    '3.2 Results' or 'V-E Variants', 3 for 'V-E2 Models'."""
    return len(re.findall(r"[.-]|(?<=[A-Z])(?=\d)", _number(heading))) + 1


def _fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.casefold()).strip()


# ---- verbatim matching ----

DASHES = {ord(c): "-" for c in "‐‑‒–—−"}
TRANSLATE = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "­": None, "|": None, "$": None}) | DASHES
LATEX_ESCAPE = re.compile(r"\\([%&_#$])")  # LaTeXML math reads as its alttext (#698), so 54% is '54\%' there (#763)
GAP = re.compile(r"\s*(?:\.\.\.|…|\[[^\]]*\])\s*")  # an ellipsis or an editorial [insertion] in a quote
DECIMAL_GAP = re.compile(r"(?<=\d)(\s*)([.,])(\s*)(?=\d)")  # a decimal mark between digits, with the space beside it
KEPT = "\u2060"  # marks a space normalise() keeps; a format character, so the text holds none by then


def normalise(s: str) -> str:
    """Compatibility forms (ligatures), one quote and dash style, table cell bars dropped, a hyphen between letters dropped (line-break
    hyphenation, 'well-known' = 'wellknown'), case folded, format characters (LaTeXML's zero-width spaces) and
    whitespace dropped: PDF and HTML text of the same sentence then compare equal. Digits keep their hyphens and the
    space between them, so '3-5%' and '3 5' never read as '35', and the space beside a decimal mark between them, so
    '5 .5', '5. 5' and '1, 2' never read as '5.5' or '1,2' (#780: in the cached full texts that space is a sentence's
    end, a list or two table cells far more often than a break inside one number). A LaTeX escape of a plain
    character ('54\\%') reads as the character and '$' (a math delimiter or currency sign) is dropped, so '$54\\%$' =
    '54%', but between two digits it is a space ('5$10' is '5 10', never '510'), also with a zero-width space beside
    it or as a fullwidth '＄'."""
    s = unicodedata.normalize("NFKC", LATEX_ESCAPE.sub(r"\1", s))
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    s = re.sub(r"(?<=\d)[\s$]*\$[\s$]*(?=\d)", " ", s).translate(TRANSLATE)  # '5$10' keeps two numbers
    s = re.sub(r"(?<=\d)\s+(?=\d)", KEPT, re.sub(r"(?<=[^\W\d])-\s*(?=[^\W\d])", "", s).casefold())
    s = DECIMAL_GAP.sub(lambda m: f"{KEPT * bool(m[1])}{m[2]}{KEPT * bool(m[3])}", s)
    return re.sub(r"\s+", "", s).replace(KEPT, " ")


def too_short(quote: str) -> str:
    """Why `quote` is too short to prove anything ('' when it is long enough): at least QUOTE_MIN_WORDS words of
    verbatim text, and PIECE_MIN_WORDS in each fragment of an elided quote."""
    pieces = [p.split() for p in GAP.split(quote)]
    pieces = [p for p in pieces if p]
    if sum(map(len, pieces)) < QUOTE_MIN_WORDS:
        return f"under {QUOTE_MIN_WORDS} words of verbatim text"
    if len(pieces) > 1 and min(map(len, pieces)) < PIECE_MIN_WORDS:
        return f"an elided quote needs {PIECE_MIN_WORDS} words in each fragment"
    return ""


def contains(text: str, quote: str) -> bool:
    """The quote is long enough (too_short) and its pieces (split at ellipses and [insertions]) appear in `text` in
    order, after normalise()."""
    if too_short(quote):
        return False
    hay, at = normalise(text), 0
    pieces = [normalise(p) for p in GAP.split(quote)]
    pieces = [p for p in pieces if p]
    if not pieces:
        return False
    for p in pieces:
        at = hay.find(p, at)
        if at < 0:
            return False
        at += len(p)
    return True


# ---- parsers ----

BLOCK = {"p", "div", "li", "td", "th", "tr", "br", "section", "figcaption", "caption", "table", "blockquote", "dd"}
SKIP = {"script", "style", "nav", "header", "footer", "head", "annotation", "annotation-xml", "button", "form"}
CELL = " | "  # between a table row's cells; normalise() drops it, so a quote of a row's words still matches
LAYOUT_TABLE = re.compile(r"\bltx_eqn|\bltx_equation")  # LaTeXML lays a displayed equation out as a table
JATS_SECTIONS = {"sec", "abstract", "ref-list", "app", "ack"}
# The MathML elements that hold a formula's characters. Only their text is dropped under a <math> read as its
# alttext: text anywhere else in it (after a <math> left unclosed) is prose and reads, as a browser shows it (#849).
MATH_TOKENS = {"mi", "mn", "mo", "mtext", "ms", "mspace", "mglyph"}


class _Sections(HTMLParser):
    """Sections of an HTML page (h1-h6) or a JATS article (a <title> directly inside <sec>, <abstract>, ...)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[tuple[str, list[str]]] = [("", [])]
        self.levels: list[int] = [0]
        self.depth = 0  # JATS <sec> nesting
        self.level = 0  # the open heading's
        self.stack: list[str] = []
        self.skip = 0
        self.heading: list[str] | None = None
        self.closers: list[str] = []  # text each open element writes when it closes, parallel to `stack`
        self.cells: list[int | None] = []  # per open table: cells so far in its current row; None for a layout table
        self.rows: list[int] = []  # per open table: rows so far
        self.open_cells = 0  # data cells open now: a table inside one keeps its rows on the cell's line, joined by /
        self.note = 0  # open footnote bodies (LaTeXML ltx_note_outer)
        self.math = 0  # open <math> elements read as their alttext
        self.tokens = 0  # open MathML tokens inside one: their text is the alttext's, so dropped

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "img", "hr", "meta", "link", "input"):
            self._text(" ")
            return
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag in ("td", "th", "tr") and self.stack and self.stack[-1] in ("td", "th"):
            self.handle_endtag(self.stack[-1])  # HTML lets a cell end where the next cell or row starts
        if tag == "tr" and self.stack and self.stack[-1] == "tr":
            self.handle_endtag("tr")
        parent = self.stack[-1] if self.stack else ""
        self.stack.append(tag)
        self.closers.append("")
        if tag in JATS_SECTIONS:
            self.depth += 1
        if tag == "math" and a.get("alttext") and not self.skip and not self.math:  # its LaTeX, not the MathML tokens
            self._text(a["alttext"])
            self.math += 1
            self.closers[-1] = "\0math"
        elif self.math and tag in MATH_TOKENS:
            self.tokens += 1
            self.closers[-1] = "\0token"
        elif tag == "table":
            self.cells.append(None if LAYOUT_TABLE.search(cls) else 0)
            self.rows.append(0)
        elif tag == "tr" and self.cells and self.cells[-1] is not None:
            self.cells[-1] = 0
            if self.open_cells:  # a table inside a cell: its rows stay on the outer row's line
                self._text(" / " if self.rows[-1] else "")
            else:
                self._text("\n")
                self.closers[-1] = "\n"
            self.rows[-1] += 1
        elif tag in ("td", "th") and self.cells and self.cells[-1] is not None:
            if self.cells[-1]:
                self._text(CELL)
            self.cells[-1] += 1
            self.open_cells += 1
            spans = [f"{a.get(k)} {w}" for k, w in (("colspan", "columns"), ("rowspan", "rows"))
                     if (a.get(k) or "").isdigit() and int(a[k]) > 1]  # fmt: skip
            self.closers[-1] = "\0cell" + "".join(f" [spans {x}]" for x in spans)
        elif "ltx_note_mark" in cls:  # [^4] in the text; the copy repeated inside the note body is dropped
            self._text("[^" if not self.note else "")
            self.closers[-1] = "]" if not self.note else "\0skip"
            if self.note:
                self.skip += 1
        elif "ltx_note_outer" in cls:
            self.note += 1
            self._text(" [footnote ")
            self.closers[-1] = "\0note"
        elif "ltx_tag_note" in cls:
            self.closers[-1] = ": "
        if tag in SKIP:
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag) or (tag == "title" and parent in JATS_SECTIONS):
            self.heading, self.level = [], int(tag[1]) if tag[0] == "h" else self.depth
        elif tag == "abstract":
            self.sections.append(("Abstract", []))
            self.levels.append(self.depth)
        if tag in BLOCK:
            self._text(" ")

    def handle_endtag(self, tag):
        if tag not in self.stack:
            return
        while self.stack:
            top, closer = self.stack.pop(), self.closers.pop()
            if closer.startswith("\0cell"):
                self.open_cells -= 1
                self._text(closer[len("\0cell") :])
            elif closer == "\0skip":
                self.skip -= 1
            elif closer == "\0math":
                self.math -= 1
            elif closer == "\0token":
                self.tokens -= 1
            elif closer == "\0note":
                self.note -= 1
                self._text("] ")
            elif closer:
                self._text(closer)
            if top == "table" and self.cells:
                self.cells.pop()
                self.rows.pop()
                self._text("" if self.open_cells else "\n")
            if top in JATS_SECTIONS:
                self.depth -= 1
            if top in SKIP:
                self.skip -= 1
            if (re.fullmatch(r"h[1-6]", top) or top == "title") and self.heading is not None:
                head = " ".join("".join(self.heading).split())
                self.heading = None
                last, body = self.sections[-1]
                if head and not (last.lower() == head.lower() and not "".join(body).strip()):
                    self.sections.append((head, []))
                    self.levels.append(self.level)
            if top == tag:
                break
        if tag in BLOCK:
            self._text(" ")

    def handle_data(self, data):
        self._text(data.replace("\n", " "))  # source line breaks are layout; rows and tables write their own

    def _text(self, s: str) -> None:
        if self.skip or self.tokens:
            return
        (self.heading if self.heading is not None else self.sections[-1][1]).append(s)


def _lines(text: str) -> str:
    """Whitespace collapsed within each line; the line breaks that tables wrote are kept, empty lines dropped."""
    return "\n".join(ln for ln in (" ".join(x.split()) for x in text.split("\n")) if ln)


def from_markup(body: str, url: str, kind: str = "html") -> FullText:
    p = _Sections()
    p.feed(body)
    p.close()
    kept = [(h, _lines("".join(t)), n) for (h, t), n in zip(p.sections, p.levels, strict=True)]
    kept = [x for x in kept if x[0] or x[1]]
    return FullText(url, kind, [(h, t) for h, t, _ in kept], [n for _, _, n in kept])


class _Meta(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: dict[str, list[str]] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if (
            tag == "meta"
            and (name := (a.get("name") or "").lower()) in FULLTEXT_META
            and (a.get("content") or "").strip()
        ):
            self.found.setdefault(name, []).append((a["content"] or "").strip())


def meta_links(body: str, url: str) -> list[str]:
    """The full-text URLs a landing page's Highwire meta tags name (citation_pdf_url, then citation_fulltext_html_url,
    as repositories and journal platforms write them for Google Scholar, #706), resolved against `url`, deduped,
    without `url` itself and at most MAX_META_LINKS."""
    p = _Meta()
    p.feed(body)
    p.close()
    links = [_join(url, u) for name in FULLTEXT_META for u in p.found.get(name, [])]
    return [u for u in dict.fromkeys(links) if u.split("#")[0] != url.split("#")[0]][:MAX_META_LINKS]


def _join(base: str, link: str) -> str:
    """`link` resolved against `base`; one whose authority urljoin cannot read (https://[/x) is kept as written, for
    netsafe to refuse by name rather than crash the read (#746)."""
    try:
        return urllib.parse.urljoin(base, link)
    except ValueError:
        return link


PDF_HEAD = re.compile(
    r"^(?:(?:\d{1,2}(?:\.\d{1,2})*|[A-H](?:\.\d{1,2})*)\.?[ \t]+[A-Z][^\n]{1,70}"
    r"|(?:Abstract|ABSTRACT|Introduction|INTRODUCTION|References|REFERENCES|Acknowledge?ments?|Conclusions?)"
    r"|Appendix[ \t]+[A-Z][^\n]{0,70})$"
)


def from_pdf(data: bytes, url: str, seconds: float = PDF_SECONDS, memory: int = PDF_MEMORY) -> FullText | None:
    """Sections of a PDF by heading-looking lines (numbered titles, Abstract, References ...): approximate, so
    cite-check reports a quote outside the located section of a PDF as a note, not a problem. None when the PDF is
    over PDF_MAX_BYTES, broken, or not parsed within `seconds` and `memory` bytes (pypdf runs in a subprocess under
    an address-space limit, killed at the time limit)."""
    pages = pdf_pages(data, seconds, memory)
    return None if pages is None else from_text("\n".join(pages), url, "pdf")


def pdf_pages(data: bytes, seconds: float = PDF_SECONDS, memory: int = PDF_MEMORY) -> list[str] | None:
    """The text layer of each of a PDF's first MAX_PAGES pages, read in the sandboxed subprocess from_pdf uses; None
    when the PDF is over PDF_MAX_BYTES, broken, or not read within `seconds` and `memory` bytes."""
    if len(data) > PDF_MAX_BYTES:
        return None
    cmd = [sys.executable, "-I", "-m", "devkit.fulltext", str(MAX_PAGES), str(memory)]
    try:
        out = subprocess.run(cmd, input=data, capture_output=True, timeout=seconds, check=False)
    except subprocess.TimeoutExpired:
        return None
    return json.loads(out.stdout) if out.returncode == 0 else None


# ---- a number as the paper prints it (#851) ----
# arXiv's HTML can number a theorem, table or equation as the paper does not, and a LaTeX source can typeset in ways
# a reader of it does not model (\iffull, a class's counters, a .sty). The PDF's text layer is what the paper prints:
# a number is the paper's only when the PDF shows its heading ('Theorem 1', 'Table 2') followed, within WINDOW
# normalised characters and with no other heading between, by that item's opening words.

WINDOW = 400  # normalised characters from a printed heading to its item's opening words
LINE = "\ue002"  # marks where a line of the text layer starts: a printed heading starts one, a reference seldom
# each kind's heading as normalise() reads it, abbreviations too ('Fig. 3')
PRINTED_KINDS = {"theorem": "theorem", "lemma": "lemma", "proposition": "proposition", "corollary": "corollary",
                 "definition": "definition", "conjecture": "conjecture", "assumption": "assumption", "remark": "remark",
                 "example": "example", "claim": "claim", "table": r"table|tab\.", "figure": r"figure|fig\.",
                 "algorithm": "algorithm"}  # fmt: skip
# after normalise(): 'theorem4.1.' gives '4.1', 'a.2' too; a reference ('Theorem 1, ...', '(see Theorem 1)') is none
PRINTED_NUMBER = r"((?:[a-z]\.)?\d+(?:\.\d+)*)(?![\d,);])"
ANY_HEAD = re.compile(rf"{LINE}(?:{'|'.join(PRINTED_KINDS.values())}){PRINTED_NUMBER}")
PLAIN_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*[,.;:]?")  # prose; math (alttext, LaTeX, PDF glyphs) reads otherwise


OPENING_SPAN = 25  # words of a statement or caption its opening run is taken from: well inside WINDOW


def opening(text: str, others: list[str], least: int = 3, most: int = 6) -> str:
    """Words that open `text` (a statement or a caption) and no text of `others` (its peers) holds: of the runs of
    plain words among its first OPENING_SPAN words, longest first, the first stretch of up to `most` words that is
    in no peer. Plain words read alike in the PDF, the HTML and the LaTeX, where math does not. '' when no stretch
    of `least` words is its own."""
    runs: list[list[str]] = [[]]
    for word in text.split()[:OPENING_SPAN]:
        if PLAIN_WORD.fullmatch(word):
            runs[-1].append(word)
        elif runs[-1]:
            runs.append([])
    peers = [normalise(x) for x in others]
    for run in sorted((r for r in runs if len(r) >= least), key=len, reverse=True):
        for at in range(max(1, len(run) - most + 1)):
            words = " ".join(run[at : at + most])
            if not any(normalise(words) in p for p in peers):
                return words
    return ""


@dataclass
class Printed:
    """A PDF's text layer, page by page: where the paper's own numbers can be read."""

    url: str
    pages: list[str]

    def places(self, kind: str, words: str, lead: str) -> list[tuple[str, int, int]]:
        """(number, page, where on the page) of each place the PDF prints a `kind` heading ('Theorem') right before
        its item: the heading starts a line, ends its number with '.', ':', '(' or the line ('Theorem 1 we let' is a
        reference), and the item starts at once with `lead` (its first plain words), after only that punctuation and
        a parenthesised title ('Theorem 1 (Bound).'); then its own `words` follow within WINDOW characters with no
        heading, nor a split or hidden one ('Theorem' / '2.'), between. A reference ending a sentence ('Theorem 1. We
        now turn ...') opens with other words. [] when `words` or `lead` is ''."""
        word = PRINTED_KINDS.get(kind.casefold(), re.escape(kind.casefold()))
        want, first, head = normalise(words), normalise(lead), re.compile(rf"{LINE}(?:{word}){PRINTED_NUMBER}")
        found: list[tuple[str, int, int]] = []
        for page, text in enumerate(self.pages, 1):
            flat = normalise("".join(LINE + line + "\n" for line in text.splitlines()))
            keep = [i for i, ch in enumerate(flat) if ch != LINE]  # the words are found across line starts
            prose = "".join(flat[i] for i in keep)
            at = prose.find(want) if want and first else -1
            while at >= 0:
                start = keep[at]
                heads = [m for m in ANY_HEAD.finditer(flat, max(0, start - WINDOW), start) if _heading(flat, m, start)]
                h = heads[-1] if heads else None
                if h and head.fullmatch(h[0]) and start - h.end() <= WINDOW and _opens(flat, h.end(), start, first):
                    found.append((h[1].upper(), page, h.start()))
                at = prose.find(want, at + 1)
        return list(dict.fromkeys(found))

    def numbers(self, kind: str, words: str, lead: str) -> list[tuple[str, int]]:
        """(number, page) of each place `places` finds."""
        return list(dict.fromkeys((n, page) for n, page, _ in self.places(kind, words, lead)))

    def labelled(self, number: str, content: str, others: list[str]) -> int:
        """The page of the one line that ends with the equation label '(number)' and holds `content` (an equation's
        whole text, normalised) and no text of `others` (the other equations); 0 when no line, or more than one,
        does, or when `content` is under LABELLED_MIN characters (too short to tell one equation from another)."""
        label, want = f"({number})".casefold(), normalise(content)
        rivals = [x for x in map(normalise, others) if x]
        pages = [
            page
            for page, text in enumerate(self.pages, 1)
            for flat in map(normalise, text.splitlines())
            if flat.endswith(label) and want in flat[: -len(label)] and not any(x in flat for x in rivals)
        ]
        return pages[0] if len(want) >= LABELLED_MIN and len(pages) == 1 else 0


LABELLED_MIN = 5  # normalised characters an equation needs before its printed line can confirm its label


def _heading(flat: str, m: re.Match, before: int) -> bool:
    """`m` (an ANY_HEAD match) is a printed heading before position `before`: its number ends at '.', ':', '(' or
    the line's end, or, for an algorithm (whose caption runs on: 'Algorithm 1 Greedy pruning'), at a letter."""
    after = flat[m.end() : m.end() + 1]
    return m.end() <= before and (
        after in (".", ":", "(", LINE, "") or (m[0][1:].startswith("algorithm") and after.isalpha())
    )


# what may sit between a heading's number and its item: its punctuation and a title, '(Johnson & Zhang (2013))' too
TITLE = re.compile(r"[.:]?(?:\((?:[^()]|\([^()]*\))*\)[.:]?)?")
# a heading's word with a number starting a line, or split from it by a line break: a hidden or split heading leaves
# one; mid-line ('Suppose that Assumption 1 holds') it is the item's own reference
HEAD_WORD = re.compile(rf"{LINE}(?:{'|'.join(PRINTED_KINDS.values())}){LINE}?(?:[a-z]\.)?\d")


def _opens(flat: str, end: int, start: int, first: str) -> bool:
    """The item opens right after a heading's number (which ends at `end`) with `first`, after only TITLE and line
    breaks, and no heading word sits between it and its words at `start`."""
    rest = flat[end : end + WINDOW + len(first)].replace(LINE, "")
    title = TITLE.match(rest)
    return rest[title.end() if title else 0 :].startswith(first) and not HEAD_WORD.search(flat, end, start)


def lead(text: str, most: int = 2) -> str:
    """The plain words `text` (a statement or a caption) starts with, up to `most`: '' when it opens with math."""
    words = []
    for word in text.split()[:most]:
        if not PLAIN_WORD.fullmatch(word):
            break
        words.append(word)
    return " ".join(words)


def from_text(text: str, url: str, kind: str = "text") -> FullText:
    """Sections of plain text extracted from a PDF (a PDF's pages, or CORE's `fullText`), split at heading-looking
    lines as from_pdf does: approximate (APPROXIMATE). The sections before the body (BODY_HEAD) keep their lines, so
    a title is lines of its own (oa.names_paper, #908); each later section is one line. A text with no body heading
    keeps every line break (quote matching ignores whitespace)."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        s = line.strip()
        if PDF_HEAD.match(s) and len(s.split()) <= 12 and not s.endswith((".", ",")):
            sections.append((s, []))
        else:
            sections[-1][1].append(s)
    body = next((i for i, (h, _) in enumerate(sections) if BODY_HEAD.match(h)), len(sections))
    kept = [(h, ("\n" if i < body else " ").join(" ".join(ln.split()) for ln in t if ln))
            for i, (h, t) in enumerate(sections) if h or t]  # fmt: skip
    return FullText(url, kind, kept, [_depth(h) if h else 0 for h, _ in kept])


def _pdf_pages(data: bytes, max_pages: int) -> list[str]:
    """The text of each of the first `max_pages` pages (the subprocess's work; pypdf also caps decompression)."""
    import pypdf  # only the subprocess parses PDFs

    reader = pypdf.PdfReader(io.BytesIO(data))
    return [(pg.extract_text() or "") for pg in reader.pages[:max_pages]]


if __name__ == "__main__":  # `python -I -m devkit.fulltext <max pages> <memory>` < pdf bytes: JSON page texts
    import resource  # POSIX only, like the rest of devkit's process handling

    resource.setrlimit(resource.RLIMIT_AS, (int(sys.argv[2]), int(sys.argv[2])))  # before pypdf allocates anything
    print(json.dumps(_pdf_pages(sys.stdin.buffer.read(), int(sys.argv[1]))))
