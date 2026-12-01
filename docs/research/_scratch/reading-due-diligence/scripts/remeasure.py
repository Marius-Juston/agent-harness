"""#727 DONE WHEN 2: r1's read-share measure (transcripts.py) re-run over researcher runs started after #741 merged.

Same definitions as r1 (transcripts.py, reading-due-diligence.md §2.1): a paper is newly cited when its arXiv id or
DOI becomes a link target in a Write or Edit to docs/research/*.md and was not in a note the run read; a full-text
read is a section read, a passage search, a whole download of >= 2,000 characters, a WebFetch of a PDF or arXiv HTML
page, or pdftotext. Two additions for calls r1 never saw: `dev lit read --find` (#862, v0.1.22) and `--page` (#700)
are counted as their own kinds, `find` and `page`, and the share is printed with and without them.

Window: runs whose first event is at or after #741's merge (2026-11-30T23:32:53Z) and whose last is before END (runs
still going when this was measured, this one included, are left out). Prints COUNTS ONLY, projects anonymised (H = this harness).

Usage: python3 -I docs/research/_scratch/reading-due-diligence/scripts/remeasure.py
"""

import collections
import json
import os
import random
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]
import transcripts as T  # noqa: E402
from synthesis_numbers import wilson  # noqa: E402

CUT = "2026-11-30T23:32:53"  # PR #741 merged (gh pr view 741 --json mergedAt)
END = "2026-12-01T18:00:00"  # measurement start: later runs were still in flight
BASE = (61, 256)  # r1 (§2.1): full text in-run, all 38 runs
BASE_ONE = (29, 61)  # r1: full-text-read papers with exactly one section or passage
_classify = T.classify


def classify(name: str, inp: dict) -> tuple[str, str | None, str]:
    kind, pid, sec = _classify(name, inp)
    if name == "Bash" and re.search(r"dev\s+lit\s+read\b", cmd := inp.get("command", "")):
        if "--find" in cmd:
            return "find", pid, sec or "find"
        if "--page" in cmd:
            return "page", pid, "page:" + (re.search(r"--page[ =]+(\S+)", cmd) or ["", ""])[1]
    return kind, pid, sec


T.classify = classify
WITH_FIND = (*T.FULL, "find", "page")


def span(path: str) -> tuple[str, str]:
    """(first, last) event timestamps of a transcript."""
    ts = []
    with open(path) as fh:
        for line in fh:
            if t := json.loads(line).get("timestamp"):
                ts.append(t)
    return (min(ts), max(ts)) if ts else ("", "")


def rows_of(runs: list[dict], alias: dict, full_kinds: tuple[str, ...]) -> list[dict]:
    rows = []
    for r in runs:
        if r["type"] != "researcher" or not r["new_cited"]:
            continue
        c = r["new_cited"]
        full = {x for x in c if any(k in full_kinds for k, _ in r["reads"].get(x, []))}
        outl = {x for x in c - full if any(k == "outline" for k, _ in r["reads"].get(x, []))}
        absd = {x for x in c - full - outl if r["reads"].get(x)}
        secs = [len({s for k, s in r["reads"][x] if k in full_kinds}) for x in full]
        wf = sum(1 for x in full if {k for k, _ in r["reads"].get(x, []) if k in full_kinds} == {"pdf_fetch"})
        rows.append(
            {
                "proj": alias[r["proj"]],
                "ts": r["ts"],
                "mode": r["mode"],
                "cited": len(c),
                "full": len(full),
                "outline": len(outl),
                "abs": len(absd),
                "none": len(c - full - outl - absd),
                "secs": secs,
                "wf_only": wf,
                "unmatched_full": r["unmatched_full"],
            }
        )
    return rows


def pct(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.0f} % [{100 * lo:.0f}, {100 * hi:.0f}])" if n else f"{k}/0"


def newcombe(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float, float]:
    """Difference p1 - p2 with Newcombe's hybrid score interval (method 10)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    d = p1 - p2
    return d, d - ((p1 - l1) ** 2 + (u2 - p2) ** 2) ** 0.5, d + ((u1 - p1) ** 2 + (p2 - l2) ** 2) ** 0.5


def cluster_boot(rows: list[dict], n: int = 10000, seed: int = 727) -> tuple[float, float]:
    """95 % percentile interval of the pooled share, resampling runs (papers within a run are not independent)."""
    rng = random.Random(seed)  # noqa: S311 (a bootstrap, not a secret)
    out = []
    for _ in range(n):
        s = [rng.choice(rows) for _ in rows]
        c = sum(x["cited"] for x in s)
        out.append(sum(x["full"] for x in s) / c if c else 0.0)
    out.sort()
    return out[int(0.025 * n)], out[int(0.975 * n) - 1]


def report(label: str, sub: list[dict]) -> None:
    if not sub:
        print(f"\n{label}: no runs")
        return
    C = sum(x["cited"] for x in sub)
    F = sum(x["full"] for x in sub)
    wf = sum(x["wf_only"] for x in sub)
    secs = [s for x in sub for s in x["secs"]]
    shares = [x["full"] / x["cited"] for x in sub]
    gap = sum(min(x["unmatched_full"], x["cited"] - x["full"]) for x in sub)
    print(f"\n{label}: runs {len(sub)}; newly cited papers {C}")
    print(f"  full text read in-run {pct(F, C)}")
    print(
        f"  outline only {pct(sum(x['outline'] for x in sub), C)}; abstract/landing only {pct(sum(x['abs'] for x in sub), C)}"
    )
    print(f"  no read of that id in-run {pct(sum(x['none'] for x in sub), C)}")
    print(f"  only full-text read a WebFetch (a model's answer): {wf}; without them {pct(F - wf, C)}")
    print(f"  upper bound crediting id-less full-text reads: {pct(F + gap, C)}")
    lo, hi = cluster_boot(sub)
    print(f"  run-clustered bootstrap 95 % interval of the pooled share: [{100 * lo:.0f}, {100 * hi:.0f}]")
    d, dl, dh = newcombe(F, C, *BASE)
    print(f"  difference from r1's 61/256: {100 * d:+.0f} points [{100 * dl:+.0f}, {100 * dh:+.0f}] (Newcombe)")
    print(
        f"  per-run share: median {statistics.median(shares):.2f}; runs at 0: {sum(1 for s in shares if s == 0)};"
        f" at 1: {sum(1 for s in shares if s == 1)}"
    )
    if secs:
        print(
            f"  distinct sections/passages per full-text-read paper: median {statistics.median(secs)},"
            f" mean {statistics.mean(secs):.2f}, max {max(secs)}; exactly 1: {pct(sum(1 for s in secs if s == 1), len(secs))}"
            f" (r1: {BASE_ONE[0]}/{BASE_ONE[1]}, median 2, max 6)"
        )


def main() -> None:
    runs = []
    for proj, meta, path in T.runs():
        first, last = span(path)
        if not (first >= CUT and last < END):
            continue
        r = T.analyse(proj, meta, path)
        if r["inflight"]:
            continue
        runs.append(r)
    projs = sorted({r["proj"] for r in runs}, key=lambda s: (s != T.HARNESS_DIR, s))
    alias = {p: ("H" if p == T.HARNESS_DIR else f"P{i}") for i, p in enumerate(projs)}
    res = [r for r in runs if r["type"] == "researcher"]
    print(
        f"window {CUT}Z .. {END}Z; researcher runs {len(res)}; per project {dict(collections.Counter(alias[r['proj']] for r in res))}"
    )
    print(f"modes {dict(collections.Counter(r['mode'] for r in res))}")
    tot = collections.Counter()
    for r in res:
        tot += r["kinds"]
    print("paper-reading calls:", {k: tot[k] for k in (*T.ANY_READ, "find", "page", "meta", "search", "citecheck")})
    nfull = [sum(r["kinds"][k] for k in T.FULL) for r in res]
    print(
        f"full-text calls per run: median {statistics.median(nfull)}, runs with none {sum(1 for x in nfull if not x)}/{len(res)}"
    )
    for full_kinds, tag in ((T.FULL, "r1 definition"), (WITH_FIND, "r1 definition + --find/--page")):
        rows = rows_of(runs, alias, full_kinds)
        print(f"\n######## {tag}: researcher runs that newly cited a paper: {len(rows)} of {len(res)}")
        report("all", rows)
        for p in sorted({x["proj"] for x in rows}):
            report(f"project {p}", [x for x in rows if x["proj"] == p])
        report("issue mode", [x for x in rows if x["mode"] == "issue"])
        report("round mode", [x for x in rows if x["mode"] == "round"])
    print("\nper run (project, date, mode, cited, full, outline, abstract, none, id-less full reads):")
    for x in sorted(rows_of(runs, alias, T.FULL), key=lambda x: (x["proj"], x["ts"])):
        print(
            f"  {x['proj']} {x['ts']} {x['mode']:5} cited {x['cited']:3} full {x['full']:3} outline {x['outline']:2}"
            f" abs {x['abs']:3} none {x['none']:2} id-less-full {x['unmatched_full']}"
        )


if __name__ == "__main__":
    main()
