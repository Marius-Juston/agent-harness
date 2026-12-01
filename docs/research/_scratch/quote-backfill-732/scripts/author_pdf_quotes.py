"""Quote check for papers `dev lit read` does not reach (#732): match each quote against an author-hosted PDF.

`uv run dev lit read` finds no open copy of these three papers, so cite-check cannot hold their quotes (the notes tag
them `abstract-only` for the checker). Public copies exist:

  shi: Shi, Zhao, Marinov, ISSRE 2019    https://par.nsf.gov/servlets/purl/10175678 (NSF public-access copy)
  cai: Cai et al., ICSE 2025             https://par.nsf.gov/servlets/purl/10590984 (NSF public-access copy)
  mo:  Mo et al., ICSE 2016              https://www.cs.drexel.edu/~yc349/papers/2016/icse2016-DL.pdf (author's page;
       its TLS chain is incomplete for curl, so it was saved through a browser)

Download each into its own empty directory, convert it with `pdftotext <name>.pdf <name>.txt` (reading order, no
-layout), gather the .txt files in one directory, then run from the repository root:

  uv run python docs/research/_scratch/quote-backfill-732/scripts/author_pdf_quotes.py <dir with the .txt files>

It prints FOUND or MISSING per quote, folding whitespace, line-end hyphens and ligatures as cite-check does, and
recomputes Mo et al.'s Table 5 range.
"""

import re
import sys
from pathlib import Path

QUOTES = {
    "shi": [
        # §I (introduction, summary of results)
        "GIB, Ekstazi, and GIBstazi take 79.7% 76.0%, and 77.4%, respectively, of the total RetestAll build time",
        # §I
        "We find that almost all the test failures (38 out of 39) from RetestAll that any RTS technique missed are "
        "undesirable, flaky test failures",
        # §I
        "On the 22 projects and the 935 build jobs we replayed",
    ],
    "cai": [
        # §IV.E (statistical analyses: the complexity-activity regression)
        "PC is negatively correlated with feature-over-bug ratio measured using both LOC and active coding time (ACT)",
        # §IV.E
        "To our surprise, there is no significant correlation between DL and any maintenance activity metrics",
        # §IV.E
        "Package Cycle does not seem to have significant impact on any of the maintenance activity",
        # §VI (threats to validity)
        "we were not able to directly assess the correlation between architectural complexity and developer sentiment",
    ],
    "mo": [
        # §4.3.3
        "We chose 38 out of the 108 open source projects and 3 out of the 21 commercial projects as the subjects for "
        "horizontal evaluation",
        # §4.3.4
        "these measures have the highest negative correlation with DL, meaning the higher the DL, the better the "
        "maintainability",
    ],
}

# Mo et al. 2016, Table 5: Pearson r of DL with the six maintainability measures (41 projects).
MO_TABLE5_DL = {"CCOR": -0.74, "BCOR": -0.77, "CCFOR": -0.67, "BCFOR": -0.70, "CPCO": -0.61, "BPCO": -0.63}


def fold(text: str) -> str:
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("ﬀ", "ff").replace("’", "'")
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)  # a word hyphenated at a line end
    return re.sub(r"\s+", " ", text).strip().lower()


def main(folder: Path) -> int:
    missing = 0
    for name, quotes in QUOTES.items():
        text = fold((folder / f"{name}.txt").read_text(errors="replace"))
        for q in quotes:
            hit = fold(q) in text
            missing += not hit
            print(f"{'FOUND  ' if hit else 'MISSING'} {name}: {q[:90]}")
    r = MO_TABLE5_DL.values()
    print(f"Mo Table 5: DL Pearson r from {max(r)} to {min(r)} over {len(MO_TABLE5_DL)} measures")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
