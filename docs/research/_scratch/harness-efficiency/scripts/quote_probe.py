"""Check one quote against one section of a paper's full text, as cite-check does (#562).

Usage: uv run python docs/research/_scratch/harness-efficiency/scripts/quote_probe.py <id> <locator> <quote>
Prints the heading the locator resolves to and whether the quote is in that section, in the whole text, or nowhere.
"""

import sys

from devkit import fulltext, lit

ident, loc, quote = sys.argv[1:4]
ft, why = lit.client().full_text(ident)
if ft is None:
    sys.exit(f"no full text: {why}")
found = ft.locate(loc.lstrip("§ ")) if loc != "abstract" else ft.locate(loc)
print("locator ->", found[0] if found else None)
print("in section:", bool(found) and fulltext.contains(found[1], quote))
print("in whole text:", fulltext.contains(ft.whole(), quote))
