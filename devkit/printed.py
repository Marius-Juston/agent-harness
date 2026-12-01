"""A theorem's, table's or equation's number as the paper prints it, read off its PDF's text layer (#851).

arXiv's HTML (LaTeXML) can number a statement as the paper does not: arXiv 1807.09705 prints Theorem 1 where its
HTML says 'Theorem 4.1', and a thesis copied the HTML's number. A reading of the LaTeX source cannot settle it either:
a class's counters, a .sty, `\\iffull` or `\\@addtoreset` change what is typeset (#887's two review rounds). So a
number is the paper's only when its PDF prints it: the heading ('Theorem 1') followed by that statement's opening
words (fulltext.Printed). Without the PDF, or when the match is not unique, the full text's own numbering stands,
with a note to read the number off the rendered page (`dev lit read <id> --page N`).

`dev lit read <id> --section 'Theorem 1'` (read_statement), `--find` (devkit.litfind) and cite-check (devkit.citecheck,
through `source`) find a statement by the paper's number this way, and cite-check holds a quote at a table, equation
or algorithm to the LaTeX cells only when the PDF confirms the source's number (unprinted).
"""

import contextlib
import functools
import hashlib
import itertools
import json
import re
import unicodedata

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


def unprinted(src: eprint.Source, env: eprint.Env, locator: str) -> str:
    """Why the paper's PDF does not confirm that `env` is what `locator` names, '' when it does (unprinted).
    An equation: the row the source numbers as `locator` names it (eprint.Env.numbered), printed symbol by symbol
    and in order (typeset) on the one line ending with its label '(3)', the only such line on its page, which no
    other row of any equation fits (#889). cite-check then holds the quote to that number's rows alone."""
    if env.kind != "Eq." or src.printed is None:
        return eprint.unprinted(src, env, locator)
    one = env.numbered(locator)
    if one is None:
        return f"{env.name()} has no one numbered row that {locator!r} names"
    row = one.rows[one.at[0]]
    others = [r[0] for e in src.envs if e.kind == "Eq." for r in e.rows if r and r is not row]
    if labelled(src.printed, one.numbers[0], row[0], others):
        return ""
    return (f"{src.printed.url} prints no one line labelled ({one.numbers[0]}) that holds this equation's symbols in "
            "order and no other equation's")  # fmt: skip


def fits(src: eprint.Source, env: eprint.Env, quote: str) -> bool:
    """`env`'s cells hold the quote: every number of it, in its cells as quoted (eprint.missing_numbers, holds)."""
    return not eprint.missing_numbers(src, env, quote) and eprint.holds(src, env, quote)


def beside(src: eprint.Source, env: eprint.Env, locator: str, quote: str) -> tuple[str, str]:
    """For a quote at a confirmed Eq. N that the row carrying N does not hold (#889): ('', why) when that row with
    the unnumbered rows next to it holds it — a \\nonumber row may continue N, the previous number or none, so the
    page decides, even when another numbered row holds it too (#909 round 3: a fragment of N's unnumbered first
    line can recur in M); else (the name of the other numbered row of `env` that holds it, '') — a quote of another
    number; else ('', ''): the row carrying N alone decides."""
    span = env.around(locator)
    if span is not None and fits(src, span, quote):
        return "", ("the quote runs into an unnumbered row next to the row numbered "
                    f"{span.numbers[0]}, which the layout, not the source, assigns to a number")  # fmt: skip
    number = env.numbered(locator)
    for m in env.numbers:
        other = env.numbered(f"Eq. {m}")
        if other is not None and number is not None and m != number.numbers[0] and fits(src, other, quote):
            return other.name(), ""
    return "", ""


def labelled(printed: fulltext.Printed, number: str, row: str, others: list[str]) -> int:
    """The page of the one printed line ending with the label '(number)' that prints `row` (an equation's line as
    the source renders it) and none of `others` (every other equation's rows), when no other line on that page ends
    with that label; else 0. Two equations alike in every symbol, the never-typeset `\\iffull` one among them, thus
    confirm neither."""
    label = f"({number})".casefold()
    lines = [
        (page, line[: -len(label)])
        for page, text in enumerate(printed.pages, 1)
        for line in (x.rstrip() for x in text.splitlines())
        if line.casefold().endswith(label) and line[: -len(label)][-1:] in ("", " ", "\t")  # not 'f(1)'
    ]
    hits = [(page, body) for page, body in lines if typeset(row, body)]
    if len(hits) != 1:
        return 0
    page, body = hits[0]
    alone = sum(p == page for p, _ in lines) == 1
    return page if alone and not any(typeset(r, body) for r in others) else 0


SCRIPT_MAX = 12  # characters of a script the PDF may print before the other script on its base ("V ∞ −∞" for V_-∞^∞)
TYPESET_MAX = 250  # characters of a printed line past which an equation is not compared (the matcher recurses)
# a symbol as a PDF's text layer spells it -> as the LaTeX source renders it (\mapsto, \longrightarrow, \cong, \neq,
# \mathbb{1}, \star, \ast, \cdots)
GLYPHS = {"↦→": "↦", "−→": "⟶", "∼=": "≅", "̸=": "≠", "⁄=": "≠", "⊮": "1", "★": "⋆", "∗": "*", "⋯": "···"}
# then what typeset ignores: braces, a fraction's slash, bars, spacing accents ('ˆc' for ĉ); one dash and dot each
FLAT = str.maketrans({"′": "'", "−": "-", "–": "-", "⋅": "·"} | dict.fromkeys("{}$\\/|‖⏐ˆ˜¯˙¨´`˘ˇ", None))
NEGATION = "̷̸⃒"  # combining slashes that negate a relation: kept (≠, ∉ decompose into them)


def typeset(row: str, body: str) -> bool:
    """`body` (a printed line, its label cut off) prints `row` (an equation's line as the LaTeX source renders it,
    'V_-∞^∞(f')') symbol by symbol in the same order, but for what the two text forms cannot both hold: spaces,
    braces, bars ('‖x‖' renders as 'x', '|x|' as '⏐x⏐'), the slash of a fraction (printed as a stacked '2 c') and
    trailing punctuation; and with either of a base's two scripts printed first ('V ∞ −∞' for V_-∞^∞, 'f ′ i'), as
    a text layer reads them. `_` and `^` in `row` mark scripts; a `_` may also be printed as itself
    ('step_num'). A line under fulltext.LABELLED_MIN characters is too short to tell one equation from another."""
    s, t = _flat(row).replace("'", "^'"), _flat(body)
    bare = (s.replace("^", "").replace("_", ""), t.replace("_", ""))
    if not fulltext.LABELLED_MIN <= len(t) <= TYPESET_MAX or sorted(bare[0]) != sorted(bare[1]):
        return False

    @functools.cache
    def ends(i: int, j: int, end: int) -> frozenset[int]:
        """Where in `t` a match of s[i:end] that starts at t[j] can end."""
        if i == end:
            return frozenset({j})
        if s[i] not in "_^":
            # (with the multiset check above, '>=' here would match only what '==' does: every symbol of `t` is
            # matched once, so a symbol matched by a larger one leaves one unmatched)
            return ends(i + 1, j + 1, end) if t[j : j + 1] == s[i] else frozenset()
        got = set(ends(i + 1, j, end)) | (ends(i + 1, j + 1, end) if s[i] + t[j : j + 1] == "__" else set())
        # the other script on this base ('x_2^{-1}' or 'x^{-1}_2'), printed first: either order, so twins alike
        other = s.find("^" if s[i] == "_" else "_", i + 1, end)
        if 0 < other - i <= SCRIPT_MAX + 1:
            for stop in range(other + 2, min(end, other + 1 + SCRIPT_MAX) + 1):
                for j1 in ends(other + 1, j, stop):
                    for j2 in ends(i + 1, j1, other):
                        got |= ends(stop, j2, end)
        return frozenset(got)

    return len(t) in ends(0, 0, len(s))


def _flat(text: str) -> str:
    """`text` compatibility-normalised, its symbols spelt alike (GLYPHS), and what typeset ignores dropped (FLAT):
    combining accents and spaces too, but not a negation's slash ('≠' is not '=')."""
    for pdf, tex in GLYPHS.items():
        text = text.replace(pdf, tex)
    text = unicodedata.normalize("NFKD", text).translate(FLAT)
    keep = "".join(c for c in text if not c.isspace() and unicodedata.category(c) != "Cf" and (
        unicodedata.category(c) != "Mn" or c in NEGATION))  # fmt: skip
    return unicodedata.normalize("NFC", keep).rstrip(".,;:")


def placed(printed: fulltext.Printed | None, why: str, ft: fulltext.FullText, locator: str, ident: str = "<id>"
           ) -> tuple[str | None, str]:  # fmt: skip
    """(the heading of `ft` holding the statement `locator` names, or None; a note, '' when `ft` and the PDF number
    it alike). The locator is the paper's number first (`paper`), else `ft`'s named with the paper's, else `ft`'s
    with a note to read the page. `why`: why there is no PDF."""
    said = fulltext.statement(locator)
    if said is None:
        return None, ""
    k, num = said
    found = ft.locate(locator)
    unsure = (f"{k} {num} numbered as {ft.url} numbers it, which can differ from the paper's ({{}}): read that page, "
              f"`uv run dev lit read {ident} --page N`, and cite the number printed there")  # fmt: skip
    if printed is None:
        return (found[0] if found else None), unsure.format(why or "no PDF text")
    heads = [(h, t) for h, t in ft.sections if (s := fulltext.statement(h)) and s[0] == k]
    if not heads:
        return (found[0] if found else None), unsure.format(f"{ft.url} has no {k} headings to match the PDF's with")
    pages = paper(printed, k, heads)
    mine = [i for i, (n, _) in pages.items() if n == num.upper()]
    if mine:
        (h, _), page = heads[mine[0]], pages[mine[0]][1]
        theirs = (fulltext.statement(h) or ("", ""))[1]
        moved = f"{k} {num} is the paper's number ({printed.url}, p. {page}); {ft.url} numbers it {k} {theirs}"
        return h, "" if theirs.upper() == num.upper() else moved
    at = next((i for i, (h, _) in enumerate(heads) if found and h == found[0]), None)
    if at in pages:
        n, page = pages[at]
        told = f"{k} {num} is {ft.url}'s number; the paper prints it {k} {n} ({printed.url}, p. {page}): cite {k} {n}"
        return heads[at][0], told
    return (found[0] if found else None), unsure.format(f"{printed.url} does not print it clearly before its words")


def paper(printed: fulltext.Printed, kind: str, heads: list[tuple[str, str]]) -> dict[int, tuple[str, int]]:
    """Index of each of `heads` (a full text's `kind` statements in reading order) -> (the number the PDF prints it
    under, the page), for those the whole map confirms: its own opening words after one printed number, a number no
    other statement takes, and numbers in the same reading order as the full text's (a statement out of order, and
    the one it crosses, are dropped)."""
    texts = [t for _, t in heads]
    hits: dict[int, tuple[str, int, int]] = {}
    for i, (_, t) in enumerate(heads):
        got = printed.places(kind, fulltext.opening(t, texts[:i] + texts[i + 1 :], most=8), fulltext.lead(t))
        if got and len({n for n, _, _ in got}) == 1:
            hits[i] = got[0]
    taken = [n for n, _, _ in hits.values()]
    bad = {i for i, (n, _, _) in hits.items() if taken.count(n) > 1}
    for i, j in itertools.combinations(sorted(hits), 2):
        (ni, pi, ai), (nj, pj, aj) = hits[i], hits[j]
        if (pi, ai) >= (pj, aj) or _later(ni, nj):  # j reads after i in the full text: it must print after it
            bad |= {i, j}
    return {i: (n, p) for i, (n, p, _) in hits.items() if i not in bad}


def _later(a: str, b: str) -> bool:
    """`a` numbers after `b` ('3' after '2', '2.1' after '1.4'); False when either is lettered (an appendix's A.1)."""
    if not (re.fullmatch(r"\d+(?:\.\d+)*", a) and re.fullmatch(r"\d+(?:\.\d+)*", b)):
        return False
    return tuple(map(int, a.split("."))) > tuple(map(int, b.split(".")))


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
