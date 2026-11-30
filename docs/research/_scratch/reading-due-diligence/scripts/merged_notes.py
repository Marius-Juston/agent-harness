"""#708 r1: the SOURCED paper claims of the merged notes in docs/research/ (main at this worktree's base), offline.

Uses devkit.citecheck.claims (the parser cite-check runs), so the counts are what cite-check sees. Also counts paper-like
links cite-check's quote rule never parses (not arXiv / DOI) and draws a seeded sample of claims for a manual
fidelity check against the full text.

Usage (from the worktree root): uv run python docs/research/_scratch/reading-due-diligence/scripts/merged_notes.py [--sample N]
"""

import collections
import random
import re
import sys
from pathlib import Path

from devkit import citecheck, fulltext

NOTES = sorted(p for p in Path("docs/research").glob("*.md") if p.name != "INDEX.md")
PAPERISH = re.compile(
    r"\]\((https?://(?:aclanthology\.org|openreview\.net|proceedings\.(?:neurips|mlr)|dl\.acm\.org|ieeexplore|"
    r"link\.springer|www\.sciencedirect|onlinelibrary\.wiley|www\.tandfonline|papers\.nips|ojs\.aaai|"
    r"www\.usenix\.org/conference|[^)]*\.pdf)[^)]*)\)",
    re.I,
)
PAPER_LINK = re.compile(r"\]\((https?://(?:arxiv\.org/(?:abs|pdf|html)/|(?:dx\.)?doi\.org/10\.)[^)]*)\)", re.I)
LABELS = re.compile(r"\b(VERIFIED|SOURCED|BELIEVED|ASSUMED)\b")


def main() -> None:
    n_sample = int(sys.argv[sys.argv.index("--sample") + 1]) if "--sample" in sys.argv else 0
    tot = collections.Counter()
    allc = []
    print(f"notes: {len(NOTES)}")
    print(
        f"{'note':34} {'paperlinks':>10} {'other-paper':>11} {'SRC-claims':>10} {'quoted':>6} {'locator':>7} {'§/Table':>7} {'abstract':>8} {'abs-only':>8} {'against':>7}"
    )
    for p in NOTES:
        text = p.read_text(encoding="utf-8")
        cs = citecheck.claims(p, text)
        allc += cs
        links = PAPER_LINK.findall(text)
        other = PAPERISH.findall(text)
        row = collections.Counter(
            paperlinks=len(links),
            other=len(other),
            claims=len(cs),
            quoted=sum(bool(c.quote) for c in cs),
            locator=sum(bool(c.locator) for c in cs),
            section=sum(bool(c.locator) and c.locator.lower() != "abstract" for c in cs),
            abstract=sum(c.locator.lower() == "abstract" for c in cs),
            abs_only=sum("abstract-only" in c.tags for c in cs),
            against=sum(c.against is not None for c in cs),
            sourced_labels=len(re.findall(r"\bSOURCED\b", text)),
        )
        tot += row
        print(
            f"{p.name:34} {row['paperlinks']:>10} {row['other']:>11} {row['claims']:>10} {row['quoted']:>6} {row['locator']:>7} {row['section']:>7} {row['abstract']:>8} {row['abs_only']:>8} {row['against']:>7}"
        )
    print(f"TOTAL: {dict(tot)}")
    c = tot["claims"]
    print(
        f"of {c} SOURCED paper claims: quoted {tot['quoted']} ({tot['quoted'] / c:.0%}); section/table/page locator "
        f"{tot['section']} ({tot['section'] / c:.0%}); locator 'abstract' {tot['abstract']} ({tot['abstract'] / c:.0%}); "
        f"`abstract-only` tag {tot['abs_only']}; against line {tot['against']} ({tot['against'] / c:.0%})"
    )
    kinds = collections.Counter(c.kind() or "plain" for c in allc)
    on_abs = collections.Counter(c.kind() or "plain" for c in allc if c.abstract())
    print(f"claim kinds (cite-check's classifier): {dict(kinds)}; resting on the abstract: {dict(on_abs)}")
    ok = [c for c in allc if c.quote and not fulltext.too_short(c.quote)]
    print(f"claims with a usable quote: {len(ok)}")
    if n_sample:
        rnd = random.Random(708)  # noqa: S311 - a reproducible sample, not a secret
        uniq = list({(c.path.name, c.line, c.ident): c for c in allc}.values())
        pick = rnd.sample(uniq, min(n_sample, len(uniq)))
        for c in pick:
            print(f"SAMPLE {c.path.name}:{c.line} {c.ident} loc={c.locator!r} kind={c.kind() or 'plain'}")


if __name__ == "__main__":
    main()
