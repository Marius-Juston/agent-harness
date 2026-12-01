"""`dev lit read <id> --find '<quote>'`: whether cite-check will accept a quote, and where it sits (#862).

An auditor checking quotes with grep reported a false rendering bug: its pattern needed each quote on one line, and
each began after a line break. `--find` gives cite-check's own verdict instead: the quote is located in the full text
cite-check checks (`lit.Client.full_text`: arXiv's HTML, else the PDF or the open-access copy), then judged at that
locator by citecheck's own judgement (`_judge`: `_placed` for a section or page, `_in_cells` for a table, equation or
algorithm of the LaTeX source). A quote that only the LaTeX source (--source) or one PDF page's text layer (--page)
holds is never found: a line says so, since cite-check will reject it (#882 review). Each quote prints found (its
locator and ~CONTEXT characters around it), rejected (cite-check's problem) or not found; the exit code is 1 unless
every quote is found.
"""

import dataclasses
import json
import subprocess
import sys
from pathlib import Path

from devkit import citecheck, eprint, fulltext, lit, pdfpage, printed

CONTEXT = 200  # characters printed around a found quote, half on each side
ONLY = "cite-check checks {url} and will not find this quote; quote the HTML/PDF wording"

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


def judge(
    ident: str, ft: fulltext.FullText, quote: str, locator: str, src: eprint.Source | None = None
) -> tuple[list[str], list[str]]:
    """(problems, notes) cite-check gives a SOURCED claim quoting `quote` at `locator` of `ident`, its full text
    `ft` (and its LaTeX source `src` for a table, equation or algorithm locator)."""
    c = citecheck.Claim(Path("--find"), 0, ft.url, ident, locator, quote, quote, frozenset())
    notes: list[str] = []
    problems, _ = citecheck._judge(c, ft, "", "", None, notes, (src, "") if src else None)
    return [p.removeprefix(f"{c.where()}: ") for p in problems], [n.removeprefix(f"{c.where()}: ") for n in notes]


def verdict(ident: str, ft: fulltext.FullText, q: str, at: Hit | None, where: str = "",
            other: tuple[Scope, str] = ([], ""), src: eprint.Source | None = None) -> tuple[bool, list[str]]:  # fmt: skip
    """(found, lines) for one quote located `at` (None: nowhere in `where`, the text searched, else the full text).
    `other`: a text cite-check does not check (the LaTeX source, a PDF page) and its name: a quote only it holds is
    said so, never found."""
    shown = repr(q[:80] + "..." * (len(q) > 80))
    if short := fulltext.too_short(q):
        return False, [f"too short: {shown}: {short}, so cite-check refuses it too"]
    if at is None:
        lines = [f"not found: {shown} in {where or ft.url}"]
        if where and (hit := locate(_sections(ft, "")[0] or [], q)):
            lines.append(f"  but in {ft.url} at {hit[0]}: cite it there")
    else:
        problems, notes = judge(ident, ft, q, at[0], src)
        if not problems:
            return True, [f"found: {shown} in {at[0]}", f"  {at[1]}", *(f"  note: {n}" for n in notes)]
        lines = [f"rejected: {shown} in {at[0]}: {'; '.join(problems)}"]
    scope, name = other
    if scope and not fulltext.contains(ft.whole(), q) and (hit := locate(scope, q)):
        lines.append(f"  in {name} only ({hit[0]}): {ONLY.format(url=ft.url)}")
    return False, lines


def report(results: list[tuple[bool, list[str]]]) -> tuple[int, str]:
    return int(not all(ok for ok, _ in results)), "\n".join(x for _, lines in results for x in lines)


def _sections(ft: fulltext.FullText, section: str) -> tuple[Scope | None, str]:
    """The scope `section` names in `ft` (all its sections when ''); None and why when the outline lacks it."""
    if not section:
        return [(h or "(front matter)", f"{h}\n{t}") for h, t in ft.sections], ""
    found = ft.locate(section)
    if found is None:
        return None, f"{section!r} is not in the outline:\n{ft.outline()}"
    return [(section, found[1])], f"{found[0]} of {ft.url}"


def _full_text(c: lit.Client, ident: str) -> tuple[fulltext.FullText | None, str]:
    try:
        ft, why = c.full_text(ident)
    except lit.SourceError as exc:
        return None, f"no full text for {ident} now ({exc}): try again later"
    return ft, "" if ft else f"no full text for {ident}: {why}; cite-check accepts only an `abstract-only` claim"


def _latex(c: lit.Client, ident: str) -> tuple[eprint.Source | None, str]:
    """The LaTeX source with the PDF's text layer, which confirms a statement's number (printed.source)."""
    try:
        return printed.source(c, ident)
    except lit.SourceError as exc:
        return None, f"the e-print was not reachable now ({exc})"


def paper(c: lit.Client, ident: str, quotes: list[str], section: str = "") -> tuple[int, str]:
    """`dev lit read <id> [--section S] --find Q`: each quote judged at the section it sits in (or at S). A theorem,
    lemma or definition is found by the number the paper's PDF prints, as cite-check finds it (#851)."""
    ft, why = _full_text(c, ident)
    if ft is None:
        return 1, why
    src: eprint.Source | None = None
    said, asked = "", bool(fulltext.statement(section))
    if asked:
        src, why = _latex(c, ident)
        pdf, no_pdf = (src.printed, src.no_pdf) if src else (None, why)
        head, said = printed.placed(pdf, no_pdf, ft, section, ident)
        found = ft.locate(head) if head else None
        if found is None:
            return 1, f"{said}\n{section!r} is not in the outline:\n{ft.outline()}".lstrip()
        scope, where = [(section, found[1])], f"{found[0]} of {ft.url}"
    else:
        scope, where = _sections(ft, section)
    if scope is None:
        return 1, where
    hits = [locate(scope, q) for q in quotes]
    if not asked and any(h and fulltext.statement(h[0]) for h in hits):  # at a statement the HTML numbers
        src = _latex(c, ident)[0]
    code, text = report([verdict(ident, ft, q, h, where, src=src) for q, h in zip(quotes, hits, strict=True)])
    return code, f"note: {said}\n{text}" if said and src is None else text  # a source's notes come per quote


def source(c: lit.Client, ident: str, quotes: list[str], section: str = "") -> tuple[int, str]:
    """`dev lit read <id> --source --find Q`: a quote marking cells (` | ` or ` & `) judged at the table, equation or
    algorithm row that holds it (or at environment S), as cite-check holds it to the LaTeX cells; any other quote as
    `paper` judges it, with a line when only the LaTeX source holds it."""
    ft, why = _full_text(c, ident)
    if ft is None:
        return 1, why
    try:
        src, why = printed.source(c, ident)  # with the PDF, which confirms an environment's number (#851)
    except lit.SourceError as exc:
        return 1, f"no LaTeX source for {ident} now ({exc}): try again later"
    if src is None:
        return 1, f"no LaTeX source for {ident}: {why}"
    env = src.find(section) if section else None
    scope, where = ([], "") if env else _sections(ft, section)
    if scope is None:
        return 1, where
    envs, held = ([env] if env else src.envs), src  # the closure below sees `held` narrowed
    latex = [(h or "(front matter)", x) for h, t in src.text.sections for x in (t, src.plain(t))]

    def cells(q: str) -> Hit | None:  # the first environment row that holds it, cell by cell
        for e in envs:
            row = next((r for r in e.rows if eprint.holds(held, dataclasses.replace(e, rows=[r]), q)), None)
            if row is not None:
                return f"{e.kind} {e.numbers[0]}" if e.numbers else e.name(), " | ".join(row)[:CONTEXT]
        return None

    def at(q: str) -> Hit | None:
        found = (cells(q) if eprint.CELL_BAR.search(q) else None) or locate(scope, q)
        if env:  # judged at environment S whatever holds it: cite-check reads its cells, else the full text
            found = (section, (cells(q) or locate(_sections(ft, "")[0] or [], q) or ("", ""))[1])
        return found

    return report([verdict(ident, ft, q, at(q), where, (latex, "the LaTeX source"), src) for q in quotes])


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
    """`dev lit read <id> --page N --find Q`: a quote on page N's text layer judged at `p. N` (cite-check then checks
    the whole full text); a quote only the page holds is said so, never found. No PNG is rendered."""
    ft, why = _full_text(c, ident)
    if ft is None:
        return 1, why
    pdf, url, why = pdfpage.fetch(c, ident)
    if pdf is None:
        return 1, f"no PDF for {ident}: {why}"
    text = page_text(pdf.read_bytes(), n)
    if text is None:
        return 1, f"{ident}: no text for page {n} of {url} (past its last page or MAX_PAGES, or unreadable)"
    scope = [(f"p. {n}", text)]
    where = f"p. {n}'s text layer of {url}"
    return report([verdict(ident, ft, q, locate(scope, q), where, (scope, where)) for q in quotes])
