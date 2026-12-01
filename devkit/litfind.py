"""`dev lit read <id> --find '<quote>'`: whether a paper holds a quote, by cite-check's own matching (#862).

An auditor checking quotes with grep reported a false rendering bug: its pattern needed each quote on one line, and
each began after a line break. cite-check matches after fulltext.normalise (whitespace, hyphenation, quote and dash
styles, LaTeX escapes), so `--find` runs that same fulltext.contains over the text the read would print: the paper's
sections (or the one --section names), the LaTeX source's sections and environments (--source), or one PDF page's
text layer (--page). Each quote prints found (its section and ~CONTEXT characters around it) or not found; the exit
code is 1 when any is missing or too short to prove anything, or the text is unreachable.
"""

import dataclasses
import json
import subprocess
import sys
from collections.abc import Callable

from devkit import eprint, fulltext, lit, pdfpage

CONTEXT = 200  # characters printed around a found quote, half on each side

Scope = list[tuple[str, str]]  # (locator, text) in reading order
Hit = tuple[str, str]  # (locator, context)


def span(text: str, quote: str) -> tuple[int, int]:
    """(start, end) of the shortest stretch of `text` that fulltext.contains finds `quote` in, for context only:
    the shortest prefix that holds it, then the shortest suffix of that prefix. normalise() is not quite prefix-
    monotone (a hyphen at the cut), so a stretch that fails the check widens to the whole text."""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if fulltext.contains(text[:mid], quote) else (mid + 1, hi)
    end, lo, hi = hi, 0, hi
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if fulltext.contains(text[mid:end], quote) else (lo, mid - 1)
    return (lo, end) if fulltext.contains(text[lo:end], quote) else (0, len(text))


def context(text: str, start: int, end: int, width: int = CONTEXT) -> str:
    """The match with width/2 characters either side, on one line, '...' where it was cut."""
    a, b = max(0, start - width // 2), min(len(text), end + width // 2)
    return f"{'...' * (a > 0)}{' '.join(text[a:b].split())}{'...' * (b < len(text))}"


def locate(scope: Scope, quote: str) -> Hit | None:
    """The first locator in `scope` whose text holds `quote`, with context; 'across sections' when only the joined
    text does (a quote over a section boundary)."""
    hit = next(((loc, t) for loc, t in scope if fulltext.contains(t, quote)), None)
    whole = "\n".join(t for _, t in scope)
    if hit is None and fulltext.contains(whole, quote):
        hit = ("across sections", whole)
    return (hit[0], context(hit[1], *span(hit[1], quote))) if hit else None


def find(
    scope: Scope, where: str, quotes: list[str], first: Callable[[str], Hit | None] = lambda q: None
) -> tuple[int, str]:
    """(exit code, report): each quote found by `first`, else in `scope`, else not found in `where`."""
    lines, code = [], 0
    for q in quotes:
        shown = repr(q[:80] + "..." * (len(q) > 80))
        if short := fulltext.too_short(q):
            lines.append(f"too short: {shown}: {short}, so cite-check refuses it too")
            code = 1
        elif hit := first(q) or locate(scope, q):
            lines += [f"found: {shown} in {hit[0]}", f"  {hit[1]}"]
        else:
            lines.append(f"not found: {shown} in {where}")
            code = 1
    return code, "\n".join(lines)


def _sections(ft: fulltext.FullText, section: str) -> tuple[Scope | None, str]:
    """The scope `section` names in `ft` (all its sections when ''), and what it is; None and why when no section."""
    if not section:
        return [(h or "(front matter)", f"{h}\n{t}") for h, t in ft.sections], ft.url
    found = ft.locate(section)
    if found is None:
        return None, f"{section!r} is not in the outline:\n{ft.outline()}"
    return [found], f"{found[0]} of {ft.url}"


def paper(c: lit.Client, ident: str, quotes: list[str], section: str = "") -> tuple[int, str]:
    """`dev lit read <id> [--section S] --find Q`: the quotes against the full text `dev lit read` prints."""
    ft, why = c.full_text(ident)
    if ft is None:
        return 1, f"no full text for {ident}: {why}"
    scope, where = _sections(ft, section)
    return (1, where) if scope is None else find(scope, where, quotes)


def source(c: lit.Client, ident: str, quotes: list[str], section: str = "") -> tuple[int, str]:
    """`dev lit read <id> --source --find Q`: the quotes against the LaTeX source's sections, each as written and as
    text (Source.plain); a quote marking cells (` | ` or ` & `) first against each table, equation or algorithm row,
    as cite-check holds them (eprint.holds). --section limits the search to one environment or section."""
    try:
        src, why = eprint.source(c, ident)
    except lit.SourceError as exc:
        return 1, f"no LaTeX source for {ident} now ({exc}): try again later"
    if src is None:
        return 1, f"no LaTeX source for {ident}: {why}"
    held: eprint.Source = src  # the closure below sees it narrowed
    env = src.find(section) if section else None
    envs = [env] if env else [] if section else src.envs
    scope, where = ([(env.name(), env.latex)], f"{env.name()} of {src.url}") if env else _sections(src.text, section)
    if scope is None:
        return 1, where.replace("outline", "LaTeX outline")

    def cells(q: str) -> Hit | None:  # a quote marking cells: the first row that holds it, cell by cell
        if not eprint.CELL_BAR.search(q):
            return None
        rows = ((e, r) for e in envs for r in e.rows if eprint.holds(held, dataclasses.replace(e, rows=[r]), q))
        e, row = next(rows, (None, []))
        return (e.name(), " | ".join(row)[:CONTEXT]) if e else None

    return find([x for loc, t in scope for x in ((loc, t), (loc, _plain(src, t)))], where, quotes, cells)


def _plain(src: eprint.Source, latex: str) -> str:
    """`latex` as text (Source.plain); line by line when the whole does not convert (Source.plain then returns it as
    written: pylatexenc raises on some macro tables' replacements), so one bad line leaves the prose around it
    readable."""
    text = src.plain(latex)
    return "\n".join(map(src.plain, latex.split("\n"))) if text == latex else text


def page_text(pdf: bytes, page: int, seconds: float = fulltext.PDF_SECONDS) -> str | None:
    """Page `page` (from 1) of a PDF's text layer, through fulltext's sandboxed pypdf subprocess; None when the PDF
    is broken, slow, or shorter than that."""
    if not 1 <= page <= fulltext.MAX_PAGES:
        return None
    cmd = [sys.executable, "-I", "-m", "devkit.fulltext", str(page), str(fulltext.PDF_MEMORY)]
    try:
        out = subprocess.run(cmd, input=pdf, capture_output=True, timeout=seconds, check=False)
    except subprocess.TimeoutExpired:
        return None
    pages = json.loads(out.stdout) if out.returncode == 0 else []
    return pages[page - 1] if len(pages) >= page else None


def page(c: lit.Client, ident: str, quotes: list[str], n: int) -> tuple[int, str]:
    """`dev lit read <id> --page N --find Q`: the quotes against page N's text layer (no PNG is rendered)."""
    pdf, url, why = pdfpage.fetch(c, ident)
    if pdf is None:
        return 1, f"no PDF for {ident}: {why}"
    text = page_text(pdf.read_bytes(), n)
    if text is None:
        return 1, f"{ident}: no text for page {n} of {url} (past its last page or MAX_PAGES, or unreadable)"
    return find([(f"p. {n}", text)], f"p. {n} of {url}", quotes)
