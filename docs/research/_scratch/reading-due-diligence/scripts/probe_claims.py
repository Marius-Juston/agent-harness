"""#708 r1: look up the numbers and phrases of sampled merged claims in their papers' full text (dev lit's fetcher and
cache), printing each hit with its section and a window of context, so a reader can judge support.

Usage (worktree root): uv run python docs/research/_scratch/reading-due-diligence/scripts/probe_claims.py <id> <needle>...
A needle is a literal string (case-insensitive, whitespace-normalised).
"""

import re
import sys

from devkit import lit

WIN = 260


def main() -> None:
    ident, needles = sys.argv[1], sys.argv[2:]
    ft, why = lit.client().full_text(ident)
    if ft is None:
        print(f"{ident}: no full text ({why})")
        return
    print(f"{ident}: {ft.url} ({ft.kind}, {ft.words()} words)")
    for needle in needles:
        rx = re.compile(r"\s+".join(map(re.escape, needle.split())), re.I)
        hits = 0
        for title, body in ft.sections:
            for m in rx.finditer(body):
                hits += 1
                if hits > 3:
                    break
                a, b = max(0, m.start() - WIN), min(len(body), m.end() + WIN)
                ctx = re.sub(r"\s+", " ", body[a:b])
                print(f"  [{needle}] in {title[:60]!r}: ...{ctx}...")
        if not hits:
            print(f"  [{needle}] NOT FOUND")


if __name__ == "__main__":
    main()
