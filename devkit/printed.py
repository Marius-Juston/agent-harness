"""A theorem's, table's or equation's number as the paper prints it, read off its PDF's text layer (#851).

arXiv's HTML (LaTeXML) can number a statement as the paper does not: arXiv 1807.09705 prints Theorem 1 where its
HTML says 'Theorem 4.1', and a thesis copied the HTML's number. A reading of the LaTeX source cannot settle it either:
a class's counters, a .sty, `\\iffull` or `\\@addtoreset` change what is typeset (#887's two review rounds). So a
number is the paper's only when its PDF prints it: the heading ('Theorem 1') followed by that statement's opening
words (fulltext.Printed). Without the PDF, or when the match is not unique, the full text's own numbering stands,
with a note to read the number off the rendered page (`dev lit read <id> --page N`).

`dev lit read <id> --section 'Theorem 1'` (read_statement), `--find` (devkit.litfind) and cite-check (devkit.citecheck,
through `source`) find a statement by the paper's number this way, and cite-check holds a quote at a table, equation
or algorithm to the LaTeX cells only when the PDF confirms the source's number (eprint.unprinted).
"""

import contextlib
import hashlib
import json

from devkit import eprint, fulltext, lit, netsafe, pdfpage


def pages(c: lit.Client, ident: str) -> tuple[fulltext.Printed | None, str]:
    """(the PDF's text layer, or None and why) for a paper, its pages read once per PDF (cached beside it, keyed by
    the PDF's hash, so a pinned arXiv version keeps its own)."""
    try:
        pdf, url, why = pdfpage.fetch(c, ident)
    except lit.SourceError as exc:
        return None, f"its PDF was not reachable now ({exc})"
    if pdf is None:
        return None, f"no PDF ({why})"
    data = pdf.read_bytes()
    digest, cache = hashlib.sha256(data).hexdigest(), pdf.with_suffix(".pages.json")
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        rec = json.loads(cache.read_text())
        if rec["sha256"] == digest:
            return fulltext.Printed(url, list(rec["pages"])), ""
    got = fulltext.pdf_pages(data)
    if got is None:
        return None, f"{url}'s text layer did not read"
    netsafe.atomic_write(cache, json.dumps({"sha256": digest, "pages": got}))
    return fulltext.Printed(url, got), ""


def source(c: lit.Client, ident: str) -> tuple[eprint.Source | None, str]:
    """eprint.source with the paper's PDF text layer attached, which confirms its numbers (cite-check's default)."""
    src, why = eprint.source(c, ident)
    if src is not None:
        src.printed, src.no_pdf = pages(c, ident)
    return src, why


def placed(printed: fulltext.Printed | None, why: str, ft: fulltext.FullText, locator: str, ident: str = "<id>"
           ) -> tuple[str | None, str]:  # fmt: skip
    """(the heading of `ft` holding the statement `locator` names, or None; a note, '' when `ft` and the PDF number
    it alike). Each of `ft`'s statement headings of that kind is read off the PDF: its opening words, shared by no
    other, after one printed heading, give the paper's number. The locator is the paper's number first; else
    `ft`'s, named with the paper's; else unconfirmed, so `ft`'s numbering with a note. `why`: why there is no PDF."""
    said = fulltext.statement(locator)
    if said is None:
        return None, ""
    k, num = said
    found = ft.locate(locator)
    unsure = (f"{k} {num} numbered as {ft.url} numbers it, which can differ from the paper's ({{}}): read that page, "
              f"`uv run dev lit read {ident} --page N`, and cite the number printed there")  # fmt: skip
    if printed is None:
        return (found[0] if found else None), unsure.format(why or "no PDF text")
    heads = [(h, t, s[1]) for h, t in ft.sections if (s := fulltext.statement(h)) and s[0] == k]
    texts = [t for _, t, _ in heads]
    paper: dict[str, tuple[str, int, str]] = {}  # heading -> (the number its PDF prints, the page, ft's number)
    for i, (h, t, theirs) in enumerate(heads):
        hits = printed.numbers(k, fulltext.opening(t, texts[:i] + texts[i + 1 :], most=8))
        if len({n for n, _ in hits}) == 1:
            paper[h] = (*hits[0], theirs)
    mine = [h for h, (n, _, _) in paper.items() if n == num.upper()]
    if len(mine) == 1:
        _, page, theirs = paper[mine[0]]
        moved = f"{k} {num} is the paper's number ({printed.url}, p. {page}); {ft.url} numbers it {k} {theirs}"
        return mine[0], "" if theirs.upper() == num.upper() else moved
    if not mine and found and found[0] in paper:
        n, page, _ = paper[found[0]]
        told = f"{k} {num} is {ft.url}'s number; the paper prints it {k} {n} ({printed.url}, p. {page}): cite {k} {n}"
        return found[0], told
    reason = "two statements print it" if mine else f"{printed.url} does not print it before that statement's words"
    return (found[0] if found else None), unsure.format(reason)


def read_statement(c: lit.Client, ident: str, section: str) -> tuple[int, str]:
    """`dev lit read <id> --section 'Theorem 1'`: (exit code, text): the statement the paper's PDF prints as Theorem 1
    (placed), under a line naming the numbering used, or the full text's own with a note to read the page."""
    ft, why = c.full_text(ident)
    if ft is None:
        return 1, f"no full text for {ident}: {why}"
    printed, no_pdf = pages(c, ident)
    head, note = placed(printed, no_pdf, ft, section, ident)
    if found := ft.locate(head) if head else None:
        alike = f"{head}: numbered alike by {ft.url} and the paper's PDF"
        return 0, f"{note or alike}\n{found[1]}"
    return 1, f"{note}\n{section!r} is not in the outline:\n{ft.outline()}"
