"""An arXiv id, as `dev lit` (devkit.lit, devkit.eprint, devkit.pdfpage), cite-check and read receipts parse it (#850).

Since April 2007 an id is YYMM.NNNNN (2507.00788); before, archive/YYMMNNN (math-ph/0609050), sometimes written
with a subject class (math.PR/0601001) that the arXiv API does not find, so it is dropped. Either may pin a version
(vN). https://info.arxiv.org/help/arxiv_identifier.html
"""

import re

# arXiv's archives while an id was archive/YYMMNNN: a closed list, so text holding "src/1234567" is not read as a paper
OLD_ARCHIVES = (
    "acc-phys|adap-org|alg-geom|ao-sci|astro-ph|atom-ph|bayes-an|chao-dyn|chem-ph|cmp-lg|comp-gas|cond-mat|cs|dg-ga|"
    "funct-an|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|math|math-ph|mtrl-th|nlin|nucl-ex|nucl-th|patt-sol|physics|plasm-ph|"
    "q-alg|q-bio|quant-ph|solv-int|supr-con"
)
# a paper's bare arXiv id: YYMM.NNNNN, or an old archive/YYMMNNN that may name a subject class (math.PR/0601001)
ARXIV_BARE = rf"(?:\d{{4}}\.\d{{4,5}}|(?:{OLD_ARCHIVES})(?:\.[A-Za-z-]+)?/\d{{7}})"
# group 1: the id as given, with its version when pinned (a full text, an e-print: #701); group 2: the paper's bare id
ARXIV_ID = re.compile(rf"^(?:arxiv:)?(({ARXIV_BARE})(?:v\d+)?)$", re.I)
# an id in a note's text; one right after '.', '/', '-' or a word character is part of a DOI or a path, not an arXiv id
BARE_ARXIV = re.compile(rf"(?:\barXiv[: ]*|(?<![\w./-]))({ARXIV_BARE})(?:v\d+)?\b")
# an arXiv link: the id (in any spelling: arxiv_link), the pinned version
ARXIV = re.compile(rf"arxiv\.org/(?:abs|html|pdf|e-print|src)/({ARXIV_BARE})(?:v(\d+))?")


def arxiv_canon(aid: str) -> str:
    """An arXiv id as arXiv files it: in lower case, an old id's subject class dropped (the arXiv API finds
    math/0601001 and nothing for math.PR/0601001)."""
    return re.sub(r"^([a-z-]+)\.[a-z-]+/", r"\1/", aid, flags=re.I).lower()


def arxiv_parts(ident: str) -> tuple[str, str] | None:
    """(the id with its pinned version if any, the bare id), both canonical, for an arXiv id; None for anything else."""
    m = ARXIV_ID.match(ident.strip())
    return (arxiv_canon(m.group(1)), arxiv_canon(m.group(2))) if m else None


def arxiv_link(url: str) -> tuple[str, int] | None:
    """(the paper's canonical arXiv id, the version the link pins or 0) for an arXiv abs, html, pdf or e-print link.
    None for any other URL."""
    m = ARXIV.search(url)
    return (arxiv_canon(m.group(1)), int(m.group(2) or 0)) if m else None


def from_doi(doi: str) -> str:
    """The arXiv id of an arXiv DataCite DOI (10.48550/arXiv.<id>), else ''."""
    m = re.match(r"10\.48550/arxiv\.(.+)$", doi, flags=re.I)
    return arxiv_canon(m.group(1)) if m else ""
