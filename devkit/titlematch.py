"""Does a paper's own title, as LaTeX or as extracted text, name the paper a metadata record names? (#916)

Both sides are read the same way (key): LaTeX as text (`$l_2$` and `l_2` alike, macros dropped, `\\\\` a space),
accents dropped, then letters and digits only, lowercased, so line breaks, hyphenation, case and spacing never count.
Two keys are the same title when they differ by at most an edit here or there (same): a stray macro or a dropped
symbol, never another paper's title.
"""

import contextlib
import difflib
import re
import unicodedata
from collections.abc import Callable

from pylatexenc import latex2text, latexwalker

_CONV = latex2text.LatexNodes2Text(math_mode="text")
RATIO = 0.9  # least difflib ratio of two keys that name one title
SHORTEST = 8  # characters of a key below which a title says too little to match


def plain(latex: str) -> str:
    """`latex` read as text by pylatexenc's defaults; as written when it does not parse."""
    with contextlib.suppress(latexwalker.LatexWalkerError, IndexError, KeyError, ValueError, TypeError, RecursionError):
        return _CONV.latex_to_text(latex, tolerant_parsing=True)
    return latex


def key(title: str, to_text: Callable[[str], str] = plain) -> str:
    """`title` as lowercase letters and digits alone, read as text by `to_text` first (LaTeX by default)."""
    text = unicodedata.normalize("NFKD", to_text(title))
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in text if not unicodedata.combining(c)).lower())


def same(a: str, b: str) -> bool:
    """Two keys (key()) name one title: equal, or alike to RATIO, and neither too short to tell."""
    if min(len(a), len(b)) < SHORTEST:
        return bool(a) and a == b
    return a == b or difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= RATIO
