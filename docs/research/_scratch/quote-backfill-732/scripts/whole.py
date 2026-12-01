"""Print the whole cached full text of a paper. `dev lit read` shows one section at a time, and an unnamed
front-matter section (a PDF parsed without headings) cannot be asked for by name.

Usage: uv run python docs/research/_scratch/quote-backfill-732/scripts/whole.py <DOI or arXiv id>
"""

import sys

from devkit import lit

text, why = lit.client().full_text(sys.argv[1])
print(text.whole() if text else f"no full text: {why}")
