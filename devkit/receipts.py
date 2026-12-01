"""Read receipts (#729): the paper reads the harness-ops `read_receipt.py` hook logged on this branch, and what
cite-check notes from them.

The hook appends one JSON line per paper read to <git-common-dir>/devkit/receipts/<branch>.jsonl: the paper id, the
channel (`lit-section`, `mcp-read_paper`, `webfetch`, ...), the section asked for, the heading served, the characters
served and their SHA-256, and the text (capped, with its own SHA-256); past a size it rotates to <branch>.1.jsonl.
Two uses, both notes, never problems (receipts are local, so CI has none, and a
receipt proves a fetch, not that the text was used rightly):

- a quote on a paper `dev lit` cannot fetch is looked up in the text the branch's reads of it served;
- a claim located at a section (or a table, figure or page) with no read that served it is named. A read serves a
  section when its heading or the section it asked for is the locator or a parent of it (§3 covers §3.2, `III` reads
  as 3), it served at least FLOOR of that section's characters in `dev lit`'s full text (so `| head` does not count),
  and it holds the claim's quote. A whole-text read (FLOOR of the whole) serves every section. A table, figure or page
  needs a whole-text read or a section read holding the quote.

The design and its evidence: docs/research/_scratch/reading-due-diligence/r2-proof-of-reading.md §1.3.
"""

import dataclasses
import functools
import hashlib
import json
import re
import urllib.parse
from collections.abc import Callable, Collection
from pathlib import Path

from devkit import arxivid, fulltext, lit
from devkit.paths import git, state_dir

FLOOR = 0.8  # share of a section's characters a read must serve; ASSUMED (r2 §1.3), measured over 10 runs (#729)
SECTION = frozenset({"lit-section", "lit-latex", "mcp-read_paper_section", "mcp-get_paper_latex_section"})
WHOLE = frozenset({"mcp-read_paper", "mcp-get_paper_latex", "mcp-download_paper"})
PAPER = re.compile(r'^\{"paper": ("(?:[^"\\]|\\.)*")')  # the hook writes the paper first: a line skipped unparsed
NOTE = "a note: receipts are local and prove a fetch, not use; #729"


@dataclasses.dataclass(frozen=True)
class Receipt:
    paper: str
    channel: str
    section: str
    heading: str
    chars: int
    text: str


@dataclasses.dataclass(frozen=True)
class Log:
    branch: str
    path: Path
    papers: dict[str, list[Receipt]] | None  # key(paper id) -> its reads; None when the branch has no log


def key(ident: str) -> str:
    """One spelling per paper: an arXiv id without its version or an old id's subject class (a DOI
    10.48550/arXiv.<id> as that id), a DOI in lower case."""
    s = urllib.parse.unquote(ident).strip().rstrip(".")
    if m := re.search(r"10\.48550/arxiv\.(\S+)", s, re.I):
        s = m.group(1)
    return ax[1] if (ax := arxivid.arxiv_parts(s)) else s.lower()


def log_file(branch: str) -> Path:
    return state_dir("receipts") / f"{urllib.parse.quote(branch, safe='')}.jsonl"


def read(path: Path, branch: str = "", papers: Collection[str] | None = None) -> Log:
    """The log at `path` (its older generation <branch>.1.jsonl first), streamed line by line; with `papers` (keys),
    only those papers' reads are parsed and kept. A line that does not parse, or whose stored text does not hash to
    its `text_sha256`, is skipped."""
    files = [path.with_name(path.name.removesuffix(".jsonl") + ".1.jsonl"), path]
    if not any(f.is_file() for f in files):
        return Log(branch, path, None)
    found: dict[str, list[Receipt]] = {}
    for f in (f for f in files if f.is_file()):
        with f.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if papers is not None and (m := PAPER.match(line)) and key(json.loads(m.group(1))) not in papers:
                    continue
                try:
                    rec = json.loads(line)
                    text = str(rec["text"])
                    if hashlib.sha256(text.encode()).hexdigest() != rec["text_sha256"]:
                        continue
                    r = Receipt(str(rec["paper"]), str(rec["channel"]), str(rec.get("section") or ""),
                                str(rec["heading"]), int(rec["chars"]), text)  # fmt: skip
                except (ValueError, KeyError, TypeError):
                    continue
                found.setdefault(key(r.paper), []).append(r)
    return Log(branch, path, found)


def load(papers: Collection[str] | None = None) -> Log:
    """This branch's log ('HEAD' when detached, as the hook names it), only the reads of `papers` (keys) if given."""
    branch = git("symbolic-ref", "--short", "-q", "HEAD", check=False) or "HEAD"
    return read(log_file(branch), branch, papers)


ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50}


def _fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.casefold()).strip()


def _arabic(roman: str) -> int:
    vals = [ROMAN[c] for c in roman]
    return sum(-v if v < w else v for v, w in zip(vals, [*vals[1:], 0], strict=True))


def _number(s: str) -> tuple[str, str]:
    """(the section number of a heading or locator, its name): ('3.2', 'results') of '§3.2 Results', ('4', '') of
    'Section IV', ('B', 'proofs') of 'Appendix B Proofs'."""
    s = re.sub(r"^\s*(?:§|Section\b|Sec\.)\s*", "", s.strip(), flags=re.I)
    app = re.match(r"(?i)appendix\s+", s)
    s = s[app.end() :] if app else s
    m = re.match(r"((?:\d+|[A-Z]+)(?:\.\d+)*)[.:]?(?:\s+|$)", s)
    if not m or (m.group(1).isalpha() and len(m.group(1)) > 1 and not set(m.group(1)) <= set("IVXL")):
        return "", _fold(s)
    num, rest = m.group(1), s[m.end() :]
    head = num.split(".")[0]
    if not app and set(head) <= set("IVXL") and head.isalpha():
        num = str(_arabic(head)) + num[len(head) :]
    return num, _fold(rest)


def covers(heading: str, locator: str) -> bool:
    """A read of `heading` served `locator`: the same section or a parent of it, by number, else by name."""
    (a, an), (b, bn) = _number(heading), _number(locator)
    if a and b:
        return b == a or b.startswith(a + ".")
    names = (an or _fold(heading), bn or _fold(locator))
    return min(map(len, names)) >= 3 and (names[1] in names[0] or names[0] in names[1])


def _served(r: Receipt, loc: str, ft: "fulltext.FullText | None", quotes: tuple[str, ...]) -> bool:
    """Whether the read `r` served the claim's locator `loc` (see the module's docstring)."""
    holds = not quotes or any(fulltext.contains(r.text, q) for q in quotes)
    if r.channel in WHOLE:
        return ft is None or r.chars >= FLOOR * len(ft.whole())
    if r.channel not in SECTION:
        return False
    if fulltext.SECTIONLESS.match(loc.lstrip("§ ")):
        return holds and bool(quotes)
    if not (covers(r.heading, loc) or covers(r.section, loc)):
        return False
    found = (ft.locate(r.section) or ft.locate(r.heading) or ft.locate(loc)) if ft else None
    return holds and (not found or r.chars >= FLOOR * len(found[1]))


def notes(found: list, texts: Callable, strict: Callable, log: Log) -> list[str]:
    """Notes on the `strict` claims of `found` (citecheck.Claim) from the branch's reads, then one count line."""
    if log.papers is None:
        return [
            f"no read receipts on branch {log.branch} ({log.path}): section claims unchecked against reads ({NOTE})"
        ]

    @functools.cache
    def text(ident: str) -> "fulltext.FullText | None":
        try:
            return texts(ident)[0]
        except (lit.SourceError, OSError):
            return None

    out: list[str] = []
    held = unheld = sections = unserved = 0
    for c in found:
        if not strict(c) or c.card or "read-from-plot" in c.tags:
            continue
        reads = log.papers.get(key(c.ident), [])
        ft = text(c.ident)
        if ft is None and c.quotes():
            for q in c.quotes():
                if any(fulltext.contains(r.text, q) for r in reads):
                    held += 1
                    continue
                unheld += 1
                what = f"none of its {len(reads)} read(s) on {log.branch} served it" if reads else "no read is logged"
                out.append(f"{c.where()}: `dev lit` cannot fetch the paper and {what}: {q[:80]!r} ({NOTE})")
        if not c.locator or c.abstract():
            continue
        sections += 1
        if any(_served(r, c.locator, ft, c.quotes()) for r in reads):
            continue
        unserved += 1
        seen = "; ".join(f"{r.channel} {r.heading or r.section or '-'!r} ({r.chars} chars)" for r in reads[:3])
        out.append(
            f"{c.where()}: no read on branch {log.branch} served {c.locator!r} with the quote"
            f" ({'reads: ' + seen if seen else 'no read of the paper'}): "
            f"`uv run dev lit read {c.ident} --section '{c.locator}'` ({NOTE})"
        )
    out.append(
        f"read receipts ({log.branch}): {held} of {held + unheld} quote(s) on unfetchable papers held by a read's text,"
        f" {sections - unserved} of {sections} located claim(s) with a read that served their section"
    )
    return out
