"""#708 r1: tallies for the note. (1) The quote-rule findings of `uv run dev cite-check docs/research/*.md` on main
(saved output citecheck_all_2026-11-30.txt: every one is a note, because the rule is strict only on touched lines);
(2) the Wilson 95% interval of the manual fidelity sample.

Usage: python3 -I tally.py citecheck_all_2026-11-30.txt
"""

import collections
import math
import re
import sys

KINDS = [
    ("no verbatim quote", r"has no verbatim quote"),
    ("no locator", r"the quote has no locator"),
    ("quote too short", r"too short to prove anything"),
    ("no full text, untagged", r"no full text reachable"),
    (
        "numeric/limitation claim on abstract, full text reachable",
        r"rests on the abstract, but the full text is reachable",
    ),
    ("locator not in outline", r"is not in the outline of"),
    ("quote not found", r"quote not found in the full text"),
    ("quote in another section", r"but elsewhere in"),
    ("no against line", r"no `against:` line"),
]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def main() -> None:
    with open(sys.argv[1]) as fh:
        text = fh.read()
    tally = collections.Counter()
    for line in text.splitlines():
        for name, rx in KINDS:
            if re.search(rx, line):
                tally[name] += 1
                break
    counts = [
        tuple(map(int, m))
        for m in re.findall(r"(\d+) claims, (\d+) quoted, (\d+) abstract-only, (\d+) in full text", text)
    ]
    tot = [sum(c[i] for c in counts) for i in range(4)]
    print("quote-rule findings on main (all reported as notes on untouched lines):", dict(tally.most_common()))
    print(
        f"per-note counts summed over {len(counts)} notes: claims {tot[0]}, quoted {tot[1]}, abstract-only {tot[2]}, quote found in full text {tot[3]} ({tot[3] / tot[0]:.1%})"
    )
    print(re.search(r"RESULT: .*", text).group(0))
    # manual fidelity sample (r1-reading-today.md §4): 15 sampled claims checked; not fully supported: 4
    for k, n, what in (
        (4, 15, "sample claims not fully supported"),
        (3, 15, "partly supported"),
        (61, 256, "newly cited papers read in full in-run"),
        (0, 15, "sample claims contradicted outright"),
    ):
        lo, hi = wilson(k, n)
        print(f"{what}: {k}/{n} = {k / n:.0%}, Wilson 95% [{lo:.0%}, {hi:.0%}]")


if __name__ == "__main__":
    main()
