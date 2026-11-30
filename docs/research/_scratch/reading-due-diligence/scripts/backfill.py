"""#708 r2 (G1 d, e): the backfill. Every SOURCED paper claim cite-check parses on main, judged with the quote rule strict
(`--all`), one outcome per claim; then what fixing each class costs in reading: distinct papers, whether the full text
is reachable (dev lit's cache), and the words of the sections a fix would have to read.

Offline when the cache is warm (r1 and `dev cite-check --all` filled it). Counts only.

Usage (from the worktree root): uv run python docs/research/_scratch/reading-due-diligence/scripts/backfill.py
"""

import collections
import re
import statistics
from pathlib import Path

from devkit import citecheck as cc
from devkit import fulltext, lit

NOTES = sorted(p for p in Path("docs/research").glob("*.md") if p.name != "INDEX.md")
TOK_PER_WORD = 1.33  # ASSUMED: about 0.75 English words per token


def outcome(c: cc.Claim, ft, why, notes) -> str:
    bad, _ = cc._judge(c, ft, why, "", None, notes)
    if not bad:
        return "passes the quote rule"
    b = bad[0]
    for k, rx in (
        ("no verbatim quote", "no verbatim quote"),
        ("no locator", "has no locator"),
        ("quote too short", "too short"),
        ("no full text, untagged", "no full text reachable"),
        ("numeric/method/limitation on abstract, full text reachable", "rests on the abstract"),
        ("locator not in outline", "not in the outline"),
        ("quote not found", "quote not found"),
        ("quote in another section", "but elsewhere"),
    ):
        if rx in b:
            return k
    return "other: " + b[:60]


def main() -> None:
    client = lit.client()
    found = [c for p in NOTES for c in cc.claims(p, p.read_text(encoding="utf-8"))]
    texts: dict[str, tuple] = {}
    for c in found:
        if c.ident not in texts:
            try:
                texts[c.ident] = client.full_text(c.ident)
            except (lit.SourceError, OSError) as exc:
                texts[c.ident] = (None, f"transient: {exc}")
    res = collections.Counter()
    against_ok = 0
    full_pass = 0
    rows = []
    scratch: list[str] = []
    for c in found:
        ft, why = texts[c.ident]
        o = outcome(c, ft, why, scratch)
        a_ok = not cc.against_problem(c)
        against_ok += a_ok
        full_pass += o == "passes the quote rule" and a_ok
        res[o] += 1
        rows.append((c, o, ft))
    n = len(found)
    print(f"SOURCED paper claims parsed: {n} in {len({c.path for c in found})} notes; distinct papers {len(texts)}")
    print("quote-rule outcome per claim (first failing rule, as _judge reports it):")
    for k, v in res.most_common():
        print(f"  {v:4}  {k}")
    print(f"`against:` line well-formed: {against_ok}/{n}; claims passing the whole --all rule set: {full_pass}/{n}")

    noq = [(c, ft) for c, o, ft in rows if o == "no verbatim quote"]
    kinds = collections.Counter(c.kind() or "plain" for c, _ in noq)
    # a no-quote claim's own words are not in Claim.context (that is the quote and the text before a group); use the line
    print(
        f"\nno-quote claims ({len(noq)}): locator given {sum(bool(c.locator) for c, _ in noq)}, "
        f"locator 'abstract' {sum(c.locator.lower() == 'abstract' for c, _ in noq)}, "
        f"full text reachable {sum(ft is not None for _, ft in noq)}"
    )
    print(f"  kind by cite-check's classifier on Claim.context: {dict(kinds)}")
    line_kind = collections.Counter()
    for c, _ in noq:
        line = c.path.read_text(encoding="utf-8").splitlines()[c.line - 1]
        line_kind[
            "numeric" if re.search(r"\d", re.sub(r"\b(?:19|20)\d\d\b|\]\([^)]*\)", "", line)) else "no digit"
        ] += 1
    print(f"  the claim's first line holds a number (years and link targets removed): {dict(line_kind)}")

    # claims whose classifier input is empty: the link is not inside a parenthesis ("[Title](url) (Author): claim ...
    # SOURCED (abstract)"), so Claim.context holds no words of the claim and kind() is always '' (plain)
    empty = [c for c in found if not c.context.strip()]
    print(
        f"\nclaims with an empty classifier context: {len(empty)}; of them locator 'abstract' "
        f"{sum(c.locator.lower() == 'abstract' for c in empty)}; their line holds a number (years, link targets "
        f"removed) {sum(bool(re.search(r'[0-9]', re.sub(r'(?:19|20)[0-9][0-9]|[(]http[^)]*[)]', '', c.path.read_text(encoding='utf-8').splitlines()[c.line - 1]))) for c in empty)}"
    )

    papers_fix = {c.ident for c, o, ft in rows if o != "passes the quote rule" and ft is not None}
    papers_none = {c.ident for c, o, ft in rows if ft is None}
    words = {i: texts[i][0].words() for i in papers_fix}
    print(
        f"\npapers with a failing claim and a reachable full text: {len(papers_fix)}; with none reachable: {len(papers_none)}"
    )
    if words:
        w = sorted(words.values())
        print(
            f"  whole-paper words: median {statistics.median(w):.0f}, p25 {w[len(w) // 4]}, p75 {w[3 * len(w) // 4]}, "
            f"sum {sum(w)} (~{sum(w) * TOK_PER_WORD / 1e6:.2f} M tokens to read every one whole)"
        )
    # section sizes: every top-level and leaf section of those papers, front matter and back matter excluded
    top, leaf = [], []
    for i in papers_fix:
        ft = texts[i][0]
        for h, t in ft.sections:
            if not h or fulltext.BACK_MATTER.search(h):
                continue
            leaf.append(len(t.split()))
            if re.fullmatch(r"\d+", fulltext._number(h) or "x"):  # a numbered top-level section: "3 Method"
                got = ft.locate(fulltext._number(h))
                top.append(len(got[1].split()) if got else len(t.split()))
    for name, xs in (("top-level section (with its subsections)", top), ("single heading's own text", leaf)):
        xs = sorted(x for x in xs if x)
        if xs:
            print(
                f"  {name}: n {len(xs)}, median {statistics.median(xs):.0f} words, p75 {xs[3 * len(xs) // 4]}, p90 {xs[9 * len(xs) // 10]}"
            )
    # one section read per failing claim that needs reading, at the median top-level section
    need = [c for c, o, ft in rows if o != "passes the quote rule" and ft is not None]
    pairs = {(c.ident, c.locator.lower()) for c in need}
    if top:
        med = statistics.median(top)
        print(
            f"  failing claims with full text: {len(need)}; distinct (paper, locator) pairs {len(pairs)}; "
            f"at one median top-level section each ~{len(pairs) * med * TOK_PER_WORD / 1e3:.0f} k tokens of reading"
        )


if __name__ == "__main__":
    main()
