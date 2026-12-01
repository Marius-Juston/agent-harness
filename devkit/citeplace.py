"""Hold each SOURCED claim's quotes to its paper (check_quotes, #512): the full text's cited section, a table's,
equation's or algorithm's cells in the arXiv e-print's LaTeX (#699), a theorem at the number the paper's PDF prints
(#851). devkit.citecheck finds the claims (citecheck.claims) and calls this; split from it at #885.
"""

import dataclasses
import re
import typing
from collections.abc import Callable

from devkit import eprint, fulltext, lit, oa, printed

if typing.TYPE_CHECKING:
    from devkit.citecheck import Claim

# a value read off a figure or a rendered page (#700); an untouched line's problem is a note
PLOT = "read-from-plot"
PLOT_FIGURE = re.compile(r"\b(?:Figure|Fig\.)[ \t]*[A-Z]?\d", re.I)
PLOT_PAGE = re.compile(r"\bpp?\.[ \t]*\d", re.I)
UNTOUCHED = "(an untouched line: a note; `--all` fails it)"

TextSource = Callable[[str], "tuple[fulltext.FullText | None, str]"]  # ident -> (text or None, why); may raise
LatexSource = Callable[[str], "tuple[eprint.Source | None, str]"]  # ident -> (LaTeX source or None, why); may raise
CELLS = ("Table", "Eq.", "Algorithm")  # environments whose LaTeX a quote is held to (#699); a figure has no cells


def check_quotes(
    found: "list[Claim]",
    texts: TextSource,
    lenient: bool = False,
    strict: "Callable[[Claim], bool]" = lambda c: True,
    sources: LatexSource | None = None,
) -> tuple[list[str], list[str], dict[str, dict[str, int]]]:
    """(problems, notes, counts per note) for the claims' quotes against their sources' full texts, and a claim
    located at a table, equation or algorithm against that environment in the LaTeX source when `sources` has one
    (#699). A source that could not be reached now is a problem, or a note when `lenient` (CI, --offline-ok); so is
    one whose every copy refused this client or served under fulltext.MIN_WORDS (oa.blocked: a CI runner's address,
    #867), while a quote absent from a text that was read fails in any mode. A claim `strict` refuses (one on a line the branch did not touch) reports its problems as notes."""
    problems, notes = [], []
    counts: dict[str, dict[str, int]] = {}
    seen: dict[str, tuple[fulltext.FullText | None, str, str]] = {}
    latex: dict[str, tuple[eprint.Source | None, str]] = {}
    for c in found:
        n = counts.setdefault(
            str(c.path), {"claims": 0, "quoted": 0, "quotes": 0, "abstract-only": 0, "in full text": 0}
        )
        n["claims"] += 1
        plot = PLOT in c.tags
        bad = _plot_problems(c) if plot else []
        if plot:
            n[PLOT] = n.get(PLOT, 0) + 1
        if plot and not c.quote:  # a value read off a rendered page: no text to hold it to, so nothing is fetched
            _route(bad, c, strict, problems, notes)
            continue
        if c.ident not in seen:
            try:
                seen[c.ident] = (*texts(c.ident), "")
            except (lit.SourceError, OSError) as exc:  # a timeout, 5xx or 429 that outlived its retry
                seen[c.ident] = (None, "", f"full text not reachable now ({exc})")
            ft, why, _ = seen[c.ident]
            if lenient and ft is None and (hosts := oa.blocked(why)):  # the runner's address, not the paper (#867)
                said = f"full text not readable from this machine ({', '.join(hosts)}): quote unchecked here"
                seen[c.ident] = (None, why, said)
        ft, why, transient = seen[c.ident]
        if not plot and ((ft is None and not transient) or c.abstract()):
            n["abstract-only"] += 1
        n["quoted"] += bool(c.quote) and not plot  # a plot claim's quote (a caption) is checked, its value not quoted
        n["quotes"] += len(c.quotes())
        read = False
        for q in c.quotes() or ("",):  # each quote (#781); what they share (no locator, no full text) is said once
            one = dataclasses.replace(c, quote=q, more=())
            src = None
            asks = eprint.kind(c.locator) in CELLS or fulltext.statement(c.locator)  # cells, or a theorem's number
            if sources is not None and asks and ft and not fulltext.too_short(q):
                if c.ident not in latex:  # asked only for a claim the source can decide
                    try:
                        latex[c.ident] = sources(c.ident)
                    except (lit.SourceError, OSError) as exc:
                        latex[c.ident] = (None, f"the e-print was not reachable now ({exc})")
                src = latex[c.ident]
            judged, looked = _judge(one, ft, why, transient, notes if lenient else None, notes, src)
            bad += [x for x in judged if x not in bad]
            read |= looked
        n["in full text"] += read
        _route(bad, c, strict, problems, notes)
    return problems, list(dict.fromkeys(notes)), counts


def _plot_problems(c: "Claim") -> list[str]:
    """A `read-from-plot` claim names its figure and its page, and is not also `abstract-only` (a rendered page means
    the paper's PDF was reachable). Any quote it carries (a caption) takes the normal quote check."""
    out = []
    if not (PLOT_FIGURE.search(c.locator) and PLOT_PAGE.search(c.locator)):
        out.append(
            f"{c.where()}: a `{PLOT}` claim names its figure and its page (Fig. 3, p. 7): "
            f"`uv run dev lit read {c.ident} --page N` renders the page to read it from"
        )
    if "abstract-only" in c.tags:
        out.append(f"{c.where()}: `{PLOT}` and `abstract-only` contradict: a rendered page means the PDF was reachable")
    return out


def _route(
    bad: list[str], c: "Claim", strict: "Callable[[Claim], bool]", problems: list[str], notes: list[str]
) -> None:
    """A claim's problems: problems when `strict` takes it, else notes marked UNTOUCHED."""
    if strict(c):
        problems += bad
    else:
        notes += [f"{x} {UNTOUCHED}" for x in bad]


def _judge(
    c: "Claim",
    ft: "fulltext.FullText | None",
    why: str,
    transient: str,
    soft: list[str] | None,
    notes: list[str],
    src: "tuple[eprint.Source | None, str] | None" = None,
) -> tuple[list[str], bool]:
    """(one claim's problems, whether its quote was looked up in the full text). A transient failure goes to
    `soft` when given (lenient), approximate checks to `notes`. `src`: the LaTeX source (or None and why) of a claim
    at a table, equation or algorithm, held to that environment's cells (_in_cells)."""
    if not c.quote:
        return ([] if c.card else [f"{c.where()}: SOURCED claim on a paper has no verbatim quote"]), False
    if not c.locator and "abstract-only" not in c.tags:
        return [f"{c.where()}: the quote has no locator (§3.2, Table 2, p. 7 or abstract)"], False
    if short := fulltext.too_short(c.quote):
        return [f"{c.where()}: the quote is too short to prove anything ({short}): {c.quote[:80]!r}"], False
    if transient:
        if soft is not None:
            soft.append(f"{c.where()}: {transient}")
            return [], False
        return [f"{c.where()}: {transient}"], False
    if ft is None:
        if "abstract-only" in c.tags:
            return [], False
        return [f"{c.where()}: no full text reachable ({why}): tag the claim `abstract-only`"], False
    if c.abstract() and (kind := c.kind()):
        return [
            f"{c.where()}: a {kind} claim rests on the abstract, but the full text is reachable "
            f"({ft.url}): read it and cite the section that reports it"
        ], False
    if fulltext.statement(c.locator):
        return _statement(c, ft, src or (None, ""), notes), True
    if src is not None and (bad := _in_cells(c, *src, notes)) is not None:
        return bad, True
    return _placed(c, ft, notes), True


def _in_cells(c: "Claim", src: "eprint.Source | None", why: str, notes: list[str]) -> list[str] | None:
    """Problems with a quote located at a table, equation or algorithm against that environment in the LaTeX source
    (#699): a quote holding a number must be in its cells, column by column (eprint.holds). None, with a note naming
    the fallback, when the full text's words decide instead: no LaTeX source, an environment the source's numbering
    lacks, or a quote without a number that the cells do not hold."""
    fallback = f"{c.where()}: {c.locator} checked against the full text's words, not the LaTeX source's cells"
    env = src.find(c.locator) if src else None
    if src is None or env is None:
        listed = f"`uv run dev lit read {c.ident} --source` lists what it has"
        lacks = f"the LaTeX source ({src.url}) numbers no {c.locator!r}; {listed}" if src else why
        notes.append(f"{fallback} (fallback: {lacks})")
        return None
    if unsure := printed.unprinted(src, env, c.locator):  # the source's number, unconfirmed by the paper's PDF (#851)
        notes.append(f"{fallback} (fallback: the paper's PDF does not print {env.name()} so: {unsure})")
        return None
    whole, env = env, env.numbered(c.locator) or env  # an equation's number: its own row, not the display's (#889)
    if env is not whole and not printed.fits(src, env, c.quote):
        other, near = printed.beside(src, whole, c.locator, c.quote)
        if other:
            return [f"{c.where()}: the quote is {other} of the LaTeX source ({src.url}), not {c.locator}"]
        if near:  # the source's display holds the quote; only its number is the page's to tell: a note, no problem
            notes.append(f"{c.where()}: the quote is in {whole.name()} of the LaTeX source ({src.url}), but {near}: "
                         f"read the page, `uv run dev lit read {c.ident} --page N`, to cite its number")  # fmt: skip
            return []
    if missing := eprint.missing_numbers(src, env, c.quote):  # whatever the cells' order says
        return [f"{c.where()}: {', '.join(missing)} not in the cells of {env.name()} in the LaTeX source ({src.url})"]
    if eprint.holds(src, env, c.quote):
        return []
    if not eprint.NUMBERS.search(c.quote):
        notes.append(f"{fallback} (fallback: a quote without a number, not in its cells as written)")
        return None
    return [
        f"{c.where()}: the quote's numbers are in {env.name()} of the LaTeX source ({src.url}), but not in the quoted "
        f"cells: a number in another column? Quote an empty cell between two as ` | `: {c.quote[:80]!r}"
    ]


def _statement(
    c: "Claim", ft: fulltext.FullText, src: "tuple[eprint.Source | None, str]", notes: list[str]
) -> list[str]:
    """A quote at a theorem, lemma or definition, found by the number the paper's PDF prints (#851), else by its
    full text's numbering with a note (printed.placed)."""
    pdf, why = (src[0].printed, src[0].no_pdf) if src[0] else (None, src[1])
    head, said = printed.placed(pdf, why, ft, c.locator, c.ident)
    notes += [f"{c.where()}: {said}"] if said else []
    if head is not None:
        return _placed(dataclasses.replace(c, locator=head), ft, notes)
    notes.append(f"{c.where()}: {c.locator!r} is no heading of {ft.url}; checked against the whole text")
    held = fulltext.contains(ft.whole(), c.quote)
    return [] if held else [f"{c.where()}: quote not found in the full text ({ft.url}): {c.quote[:80]!r}"]


def _placed(c: "Claim", ft: fulltext.FullText, notes: list[str]) -> list[str]:
    """Problems with where the quote sits in the full text; notes where only an approximate check was possible."""
    loc = "abstract" if c.abstract() else c.locator
    whole = loc != "abstract" and bool(fulltext.SECTIONLESS.match(loc.lstrip("§ ")))  # a table, figure or page
    located = None if whole else ft.locate(loc)
    scope = ft.whole() if whole else located[1] if located else None
    if scope is not None and fulltext.contains(scope, c.quote):
        return []
    if not whole and located is None:
        msg = f"{c.where()}: {loc!r} is not in the outline of {ft.url}"
        if ft.kind not in fulltext.APPROXIMATE:  # a made-up or mistyped locator: the cited section cannot be checked
            return [msg + " (`uv run dev lit read <id>` prints it): cite a section it has"]
        notes.append(msg + " (PDF headings are approximate); checked against the whole text")
    if not fulltext.contains(ft.whole(), c.quote):
        return [f"{c.where()}: quote not found in the full text ({ft.url}): {c.quote[:80]!r}"]
    if located:
        msg = f"{c.where()}: the quote is not in {located[0]!r} ({loc}) but elsewhere in {ft.url}: {c.quote[:80]!r}"
        if ft.kind not in fulltext.APPROXIMATE:
            return [msg]
        notes.append(msg + " (PDF section bounds are approximate)")
    return []
