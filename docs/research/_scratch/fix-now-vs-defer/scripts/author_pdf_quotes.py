"""Quote check for papers `dev lit read` does not reach (#561): match each quote against an author-hosted PDF.

`uv run dev lit read` finds no open copy of Zampetti et al. 2018, Herzig and Zeller 2013 or Bavota et al. 2012, so
cite-check cannot hold their quotes (the note tags them `abstract-only` for the checker). Their authors host PDFs:

  zampetti: https://aserebre.win.tue.nl/MSR2018-Fiorella.pdf
  herzig:   https://www.st.cs.uni-saarland.de/publications/files/herzig-msr-2013.pdf
  bavota:   https://people.lu.usi.ch/bavotg/papers/scam2012.pdf

Download each into an empty directory, convert it with `pdftotext <name>.pdf <name>.txt` (reading order, no -layout),
then run from the repository root:

  uv run python docs/research/_scratch/fix-now-vs-defer/scripts/author_pdf_quotes.py <dir with the .txt files>

It prints FOUND or MISSING per quote (whitespace, line-end hyphens and ligatures folded, as cite-check folds them),
and recomputes Zampetti et al.'s Table 4 shares of SATD removals that came with a class or method removal.
"""

import re
import sys
from pathlib import Path

QUOTES = {
    "zampetti": [
        # abstract
        "between 20% and 50% of SATD comments are accidentally removed while entire classes or methods are dropped",
        # §3.1, RQ1 summary
        "a large percentage of removals occur when either the whole class or the method is removed",
        # §6
        "SATD removal is “documented” in commit messages in merely 8% of the cases",
    ],
    "herzig": [
        # §VI.A (RQ1)
        "between 7% and 20% of all bug fixing change sets are tangled (harmonic mean: 11.9%)",
        # §VIII
        "tangled changes make sense and should not be forbidden",
        # §VI.C (RQ3)
        "On average at least 16.6% of all source files are incorrectly associated with bug reports",
    ],
    "bavota": [
        # §IV.B (RQ2)
        "we found that 1,616 refactored classes out of the 10,969 identified (15%) have been subject to bug fixing",
        # §VII
        "where the percentage of fixes likely induced by such refactorings is around 40%",
        # §IV.A, summary for RQ1
        "In general, there is no significant difference in the proportion of classes involved in bugfix inducing "
        "changes between classes involved or not in refactorings",
    ],
}

# Zampetti et al. 2018, Table 4: (class removal, method removal, total removals) per project, in table order.
TABLE4 = {"Camel": (60, 105, 638), "Gerrit": (14, 9, 71), "Hadoop": (63, 39, 237), "Log4j": (29, 9, 63),
          "Tomcat": (334, 74, 682)}  # fmt: skip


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
    total = [0, 0]
    for project, (cls, meth, n) in TABLE4.items():
        total[0] += cls + meth
        total[1] += n
        print(f"Table 4 {project}: class or method removed {cls + meth}/{n} = {100 * (cls + meth) / n:.1f}%")
    print(f"Table 4 pooled: {total[0]}/{total[1]} = {100 * total[0] / total[1]:.1f}%")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
