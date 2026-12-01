"""Open-access locators for a DOI's full text (#9): where `dev lit read` and cite-check look for a readable copy.
Europe PMC by DOI for a PMC copy (PubMed's open full texts, as JATS XML; asked before the record's own link, which is
often a PDF, #706), Unpaywall's locations (only with a contact email) and CORE's repository copies, asked in that
order and only while the ones before gave no full text. A repository or journal landing page too short to be the
paper is followed once to the copies its Highwire meta tags name (read_copy, #706). A copy whose site answers 403 or
202 (a bot challenge) is named as refused, for a person to read in their own browser, and never fetched again by any
other route; a figshare copy is read through figshare's API, which names an embargo (#712, tdm-compliance.md section
8). A copy on a host whose terms forbid automated access (netsafe.NO_AUTOMATED, that note's section 8.3) is never
fetched: the fetch raises netsafe.Forbidden, named here (#857). A copy found for a DOI is that paper's only when its
title block (its title lines, before the abstract) prints the record's title or DOI (names_paper, #908): CORE files
papers under a DOI they cite.
Pure: lit.Client fetches through its shared buckets, backoff and cache.

Rates, one machine-wide bucket each. Unpaywall's REST API (api.unpaywall.org/v2/<doi>?email=<contact>) asks for an
email on every call and is "limited to 100,000 calls per day" (unpaywall.org/api/v2, as quoted by a web search
2026-11-19; the page renders by script), so 1/s, which cannot reach that in a day. CORE's v3 API (api.core.ac.uk/v3)
documents per-window limits, as quoted by the same search: one batch or five single search requests per 10 s
(core.ac.uk/documentation/api; the page answered 403 to the fetch tool), so one request per 10 s, the strictest of
them; a free key (CORE_API_KEY) goes in an Authorization header. Europe PMC keeps lit's own `europepmc` bucket.
figshare's API documentation (docs.figshare.com, fetched 2026-11-30) asks clients to "not make more than one request
per second", so 1/s, burst 1, for its API and its file downloads alike.
"""

import contextlib
import difflib
import html
import json
import re
import unicodedata
import urllib.parse
from collections.abc import Callable
from typing import Any

from devkit import config, fulltext, netsafe
from devkit.arxivid import arxiv_link, arxiv_parts, from_doi

LOCATOR_RATES = {"unpaywall": (1.0, 1.0), "core": (0.1, 1.0), "figshare": (1.0, 1.0)}
READER = 4  # bump when full_text may reach a copy it once found none for: a cached 'none' of an older one is re-read
CONTACT_ENV = "UNPAYWALL_EMAIL"  # else [tool.devkit] contact_email; never a default, so no address ships in the repo
CORE_KEY_ENV = "CORE_API_KEY"
# CORE's works for one DOI asked at once: its first may be another paper's (#908: for 10.1137/1.9781611970777 four of
# five were papers citing the book, VERIFIED live 2026-12-01), and more cost no more requests of its rate
CORE_WORKS = 3
NAMED = 2  # bump when names_paper changes: a full text cached under an older one is checked again on read
FRONT_WORDS = 2000  # a copy's first pages, where a running header prints its DOI twice
TITLE_BLOCK_WORDS = 300  # a copy's title block at most: title, authors, affiliations, a book's title pages
TITLE_LINES = 6  # lines one printed title may wrap over
CONTENT_WORDS = 3  # a title of fewer content words ('Deep learning') is common: the block must name an author too
# a line marking the copy as about another work (a review, a commentary, a correction): never that work itself
ABOUT = re.compile(
    r"(?i)^\s*(?:(?:a|general|book)\s+)?(?:book\s+reviews?|reviews?\s+of|review(?=\s*:)|commentary(?:\s+on)?|"
    r"comments?\s+on|repl(?:y|ies)\s+to|response\s+to|corrections?\s+to|(?:corrigendum|errat(?:um|a))(?:\s+to)?|"
    r"retraction(?:\s+(?:of|note))?|retracted(?:\s+article)?|addendum(?:\s+to)?|rejoinder|discussion\s+of)"
    r"\s*(?::.*|[.:]?\s*)$"
)
# a line that goes on with a title: lower-case (but a byline, an address, a URL) or a connector, or punctuation
CONNECTOR = re.compile(
    r"^\s*(?:(?!by\b|e-?mail|https?:|www\.|\S+@)[a-z]|[:–—-]|(?i:with|for|in|via|under|using|and|or|of|on|from|to|"
    r"through|towards?|without)\b)"
)
HEADER = re.compile(r"\d|@|https?:|www\.|©|\|")  # a journal's or running header's line: volume, pages, a URL
HEADER_WORDS = 3  # a line this short ('Kybernetika', 'Research Article') is a label, never a title before the title
# title-like units a title block may hold before the copy's own title: a journal's, a series', an institute's name,
# as a cover page prints them (NBER's: 2, measured in a lit cache 2026-12-01); a contents page or a series list has more
TITLES_BEFORE = 3
TITLE_SHARE = 0.8  # of the words of a title and of the line run printing it in other words, in order (_same_words)
STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "its",
        "of",
        "on",
        "or",
        "the",
        "to",
        "via",
        "with",
    ]
)
PMC_PAGE = re.compile(
    r"(?:europepmc\.org/(?:abstract/|article/)?PMC/|ncbi\.nlm\.nih\.gov/pmc/articles/|pmc\.ncbi\.nlm\.nih\.gov/articles/)"
    r"(PMC\d+)",
    re.I,
)

REFUSED = (403, 202)  # the site refuses a script: a person may read it, no other client may try (#712)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FIGSHARE_API = "https://api.figshare.com/v2/articles/"
FIGSHARE_FILE = re.compile(
    r"^https://(?:ndownloader\.figshare\.com|(?:[\w-]+\.)*figshare\.com/ndownloader)/files/\d+(?:[?#]|$)"
)

Copy = tuple[str, str, str]  # (bucket, URL, text already in hand or '' to fetch)
Locator = tuple[str, str, Callable[[str], list[Copy]]]  # (bucket, URL to ask, its answer -> copies)


def unpaywall_url(doi: str) -> str:
    return f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi, safe='/')}"


def core_url(doi: str) -> str:
    query = urllib.parse.quote(f'doi:"{doi}"', safe="")
    return f"https://api.core.ac.uk/v3/search/works?q={query}&limit={CORE_WORKS}"


def parse_unpaywall(body: str) -> list[str]:
    """An Unpaywall record's open-access URLs, best first: the best location's PDF, then its page, then every other
    location's (oa_locations), deduped."""
    data = json.loads(body)
    locs = [data.get("best_oa_location") or {}, *(data.get("oa_locations") or [])]
    urls = [u for loc in locs if isinstance(loc, dict) for k in ("url_for_pdf", "url") if (u := loc.get(k))]
    return list(dict.fromkeys(u for u in urls if isinstance(u, str)))


def parse_core(body: str, title: str = "") -> list[tuple[str, str]]:
    """(URL, text) of each copy CORE names: the text it extracted from the PDF it holds (`fullText`, named by the
    download URL, else the CORE page), else ('<download URL>', '') to fetch. A `fullText` under fulltext.MIN_WORDS is
    not a paper: without a key CORE answers "Not available for public API users." there (seen 2026-11-19). The works
    whose own title is `title` come first: CORE gives a DOI to repository records of the papers that cite it (#908)."""
    out = []
    for w in json.loads(body).get("results") or []:
        text, url, name = w.get("fullText") or "", w.get("downloadUrl") or "", w.get("title") or ""
        if not (isinstance(text, str) and isinstance(url, str) and isinstance(name, str)):
            continue
        same = not title or fold(name) in (fold(title), fold(_main(title)))
        if len(text.split()) >= fulltext.MIN_WORDS:
            out.append((not same, (url or f"https://core.ac.uk/works/{w.get('id')}", text)))
        elif url:
            out.append((not same, (url, "")))
    return [copy for _, copy in sorted(out, key=lambda x: x[0])]


GREEK = (
    "alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi rho sigma tau"
    " upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega"
)
TEX_LETTERS = dict(zip(GREEK.split(), "αβγδεεζηθθικλμνξπρστυφφχψωΓΔΘΛΞΠΣΥΦΨΩ", strict=True))
TEX_MACRO = re.compile(r"\\([A-Za-z]+)")
TEX_FUNCTIONS = (
    "arg cos cosh cot deg det dim exp gcd inf ker lg lim liminf limsup ln log max min Pr sec sin sinh sup tan tanh"
)
TEX_WORDS = {n: f" {n} " for n in TEX_FUNCTIONS.split()} | {"ell": "l"}  # macros that print a word


def fold(s: str) -> str:
    """`s` as letters and digits only, case and accents folded, markup tags, entities and TeX read: a title then
    compares equal across PDF line breaks and hyphenation, small caps, ligatures and a record's <i>, $L_2$ or
    $\\mathcal{H}_\\infty$ (a Greek macro reads as its letter, any other macro as nothing; #908)."""
    return "".join(_words(s))


def _main(title: str) -> str:
    """A title's main title: the part before a subtitle's ':', '?', '!' or spaced dash."""
    return re.split(r"[:?!]|\s[-–—]\s", title, maxsplit=1)[0]


def _words(s: str) -> list[str]:
    """`s`'s words, folded as fold() says: '&' reads 'and', a TeX macro that prints a word or letter as that ($\\log$,
    $\\ell$), any other as nothing ($\\mathcal$), and a PDF's increment sign (U+2206) as the Greek capital delta."""
    s = html.unescape(re.sub(r"<[^>]*>", " ", s)).replace("&", " and ")
    s = TEX_MACRO.sub(lambda m: TEX_LETTERS.get(m[1]) or TEX_WORDS.get(m[1], " "), s)
    s = unicodedata.normalize("NFKD", s.replace("\u2206", "\u0394")).casefold()
    words = re.split(r"[\W_]+", "".join(c for c in s if not unicodedata.combining(c)))
    return [w for w in words if w]


def title_block(ft: fulltext.FullText) -> list[str]:
    """The lines where a copy prints its own title: those before its first body heading (Abstract, Introduction,
    Contents, Preface ...: fulltext.BODY_HEAD, as a heading or a line of its own), at most TITLE_BLOCK_WORDS words."""
    return [line for line, _ in _block(ft)]


def _block(ft: fulltext.FullText) -> list[tuple[str, bool]]:
    """title_block's lines, each with whether it is a heading (an element of its own, never going on in the next)."""
    lines: list[tuple[str, bool]] = []
    left = TITLE_BLOCK_WORDS
    for head, text in ft.sections:
        for k, line in enumerate(([head] if head else []) + text.split("\n")):
            if fulltext.BODY_HEAD.match(line):
                return lines
            if words := line.split()[:left]:
                label = re.sub(r"(?i)^title\s*:\s*", "", " ".join(words))  # a preprint's "Title: X" label
                lines.append((label, bool(head) and k == 0))
                left -= len(words)
            if not left:
                return lines
    return lines


def names_paper(ft: fulltext.FullText, title: str, doi: str, authors: tuple[str, ...] | list[str] = ()) -> bool:
    """`ft` prints the record's title as whole lines of its title block (title_block), or the DOI there or twice in
    its first pages (a running header): else it is another paper's copy, as CORE serves for a DOI its repository
    records misattribute (#908). A run of lines is the title folded, or the title in other words (_same_words: a
    preprint's 'AI' for the record's 'Artificial Intelligence'). A title of under CONTENT_WORDS content words ('Deep
    learning'), and a match by a main title only (either side's subtitle missing), also need an author's surname in
    the block. Never a title quoted in prose, nor one inside a longer title ('Event-triggered distributed consensus'
    for 'Distributed consensus', 'Commentary: X' for X)."""
    marked = _block(ft)
    lines = [line for line, _ in marked]
    block = "\n".join(lines)
    if doi:
        named = re.compile(re.escape(doi) + r"(?![\w/-]|\.\w)", re.I)
        front = " ".join(ft.whole().split()[:FRONT_WORDS])
        if named.search(block) or len(named.findall(front)) >= 2:
            return True
    whole, main = _words(title), "".join(_words(_main(title)))
    surnames = {f for a in authors if a.split() and len(f := fold(a.split()[-1])) > 1}
    authored = bool(surnames & set(_words(block)))
    if not whole or (len([w for w in whole if w not in STOP]) < CONTENT_WORDS and not authored):
        return False
    # the first line naming the copy a review of, a comment on, a correction to another work (unless the record's is)
    about = len(lines) if ABOUT.match(title) else next((i for i, x in enumerate(lines) if ABOUT.match(x)), len(lines))
    words = [_words(line) for line in lines]
    goes_on = [
        j + 1 < len(lines) and not marked[j][1] and _continues(lines[j], lines[j + 1]) for j in range(len(lines))
    ]
    starts = [i for i in range(len(lines)) if not i or not goes_on[i - 1]]  # where each unit of lines begins
    units = {i: " ".join(lines[i : next((k for k in starts if k > i), len(lines))]) for i in starts}
    before = 0  # title-like units so far: only a journal's or a running header's may come before the title
    for i in range(about):  # a title after such a line is the other work's
        got: list[str] = []
        for j in range(i, min(len(lines), i + TITLE_LINES)):
            got += words[j]
            if goes_on[j]:
                continue  # the copy's own title goes on: the record's is only a part of it
            if "".join(got) == "".join(whole) or _same_words(whole, got):
                return True
            page_main = "".join(_words(_main(" ".join(lines[i : j + 1]))))
            if authored and (main in ("".join(got), page_main) or page_main == "".join(whole)):
                return True
        before += i in units and _title_like(units[i])
        if before > TITLES_BEFORE:
            return False  # a contents page, a series list: other titles come first
    return False


def _title_like(unit: str) -> bool:
    """A unit of lines that may be a title: more than HEADER_WORDS words, capitalised, no header mark (a volume, a
    URL), no list of names (';' or commas) and no sentence (prose: an archive's notice, an abstract)."""
    return (
        len(unit.split()) > HEADER_WORDS
        and unit[:1].isupper()
        and not HEADER.search(unit)
        and ";" not in unit
        and unit.count(",") <= 1
        and not re.search(r"[.!?](?:\s|$)", unit)
    )


def _continues(line: str, after: str) -> bool:
    """`after` goes on with the title `line` ends: `line` ends in ':', ',' or a dash, or `after` starts lower-case
    (not a byline or an address) or with a connector ('with time-varying delays')."""
    return bool(re.search(r"[:,–—-]\s*$", line) or CONNECTOR.match(after))


def _same_words(want: list[str], got: list[str]) -> bool:
    """`got` is `want` in other words: TITLE_SHARE of the words of both alike and in order, each other word of
    either side standing in for words of the other ('AI' for 'Artificial Intelligence'), never a word only one side
    has: added ('Commentary: X' for X) or dropped ('A Multilab Replication' for 'A Multilab Preregistered
    Replication', another paper: measured in a lit cache, review round 1 of #908)."""
    if not want or not TITLE_SHARE * len(want) <= len(got) <= len(want) / TITLE_SHARE:
        return False
    run = difflib.SequenceMatcher(None, want, got, autojunk=False)
    same = sum(b.size for b in run.get_matching_blocks())
    return same >= TITLE_SHARE * max(len(want), len(got)) and all(
        op in ("equal", "replace") for op, *_ in run.get_opcodes()
    )


def checked(ident: str, ft: fulltext.FullText, lookup: Callable[[str], tuple[Any, list[str]]]) -> bool | None:
    """A copy of `ident` cached before names_paper prints its record's title or DOI, or need not (an arXiv copy, a
    link read as the copy itself); None while no record (lit.Client.lookup's Paper) answers to check it against. A
    PDF or CORE text cached before from_text kept its front matter's lines fails (one line: no title line) and is
    read again, once."""
    if arxiv_parts(ident) or from_doi(ident) or web_link(ident) or text_source(ft.url)[0] == "arxiv":
        return True
    if ft.kind in fulltext.APPROXIMATE and ft.sections and "\n" not in ft.sections[0][1]:
        return False  # parsed before from_text kept the front matter's lines: no title line to find, so read again
    paper, _ = lookup(ident)
    return None if paper is None else names_paper(ft, paper.title, paper.ids.get("doi", ""), paper.authors)


def mismatch(url: str) -> str:
    """read_copy's form of why a copy was refused by names_paper."""
    with contextlib.suppress(ValueError):
        return f"{url}: copy title mismatch: {urllib.parse.urlsplit(url).hostname or url}"
    return f"{url}: copy title mismatch: {url}"


def web_link(ident: str) -> str:
    """`ident` when it is an http(s) link to a copy (a proceedings PDF, an NSF PAR copy, an author's page) rather than
    an arXiv or DOI link, which name a paper to look up; else '' (#857)."""
    link = ident.strip()
    if not re.match(r"https?://", link, re.I) or re.match(r"https?://(?:dx\.)?doi\.org/", link, re.I):
        return ""
    return "" if arxiv_link(link) else link


def text_source(url: str) -> tuple[str, str]:
    """(the bucket, the URL to fetch) for an open-access link: a PMC page becomes Europe PMC's JATS XML of it; arXiv
    keeps arXiv's bucket; a figshare item page becomes its record in figshare's API; any other host shares the
    `fulltext` one."""
    if m := PMC_PAGE.search(url):
        return "europepmc", f"https://www.ebi.ac.uk/europepmc/webservices/rest/{m.group(1).upper()}/fullTextXML"
    with contextlib.suppress(ValueError):  # a link urlsplit cannot read goes on to be refused by netsafe, by name
        host = urllib.parse.urlsplit(url).hostname or ""
        if host in ("arxiv.org", "export.arxiv.org"):
            return "arxiv", url
        if host == "figshare.com" or host.endswith(".figshare.com"):
            return "figshare", FIGSHARE_API + item if (item := figshare_item(url)) else url
    return "fulltext", url


def figshare_item(url: str) -> str:
    """The item id of a figshare item page (/articles/<type>/<slug>/<id>[/<version>], or the older
    /articles/<slug>/<id>), else ''."""
    parts = [p for p in urllib.parse.urlsplit(url).path.split("/") if p]
    if len(parts) < 3 or parts[0] != "articles" or not parts[-1].isdigit():
        return ""
    return parts[-2] if parts[-2].isdigit() else parts[-1]


def parse_figshare(body: str) -> tuple[str, list[str]]:
    """(the embargo date, '' when none; the download URLs of its files, PDFs first) of a figshare API item. A file
    that is only a link elsewhere is skipped: figshare does not hold it."""
    data = json.loads(body)
    if data.get("is_embargoed"):
        date = data.get("embargo_date")  # untrusted: echoed into the cache and the output only as a bare date
        return date if isinstance(date, str) and DATE.fullmatch(date) else "an unstated date", []
    files = [f for f in data.get("files") or [] if isinstance(f, dict) and not f.get("is_link_only")]
    files.sort(key=lambda f: f.get("mimetype") != "application/pdf")
    return "", [u for f in files if isinstance(u := f.get("download_url"), str) and FIGSHARE_FILE.match(u)]


def title_url(title: str, select: str) -> str:
    """OpenAlex's works whose title holds `title` as a phrase (#706): for a record with no DOI or arXiv id, a
    duplicate that has one (lit keeps only a work of exactly that title)."""
    phrase = '"' + " ".join(title.replace('"', " ").split()) + '"'
    return f"https://api.openalex.org/works?search.title={urllib.parse.quote(phrase, safe='')}&per_page=5&{select}"


def read_copy(
    fetch: Callable[[str, str], tuple[int, bytes]],
    src: str,
    url: str,
    text: str,
    refused: Callable[[str], str | None],
    least: int = fulltext.MIN_WORDS,
    named: tuple[str, str, tuple[str, ...]] | None = None,
) -> tuple[fulltext.FullText | None, str, list[Copy]]:
    """(the full text of one candidate copy, else None and why not, and for a landing page the copies its meta tags
    name, to try next). `text` already in hand is read as is; else `url` is fetched through `fetch(bucket, url)`
    (lit's shared buckets) unless `refused(url)` (netsafe.refused: its scheme, or a private host, #746) says why not;
    a host whose terms forbid automated access (netsafe.Forbidden, raised by the fetch, #857) is named so.
    A PDF, Europe PMC's XML or a page under `least` words (fulltext.MIN_WORDS) is not a paper, nor one that does not
    print the (title, DOI, authors) `named` gives (names_paper, #908)."""
    links: list[Copy] = []
    if text:
        ft: fulltext.FullText | None = fulltext.from_text(text, url)
    elif why := refused(url):
        return None, f"{url}: {why}", []
    elif src == "figshare" and not (url.startswith(FIGSHARE_API) or FIGSHARE_FILE.match(url)):
        return None, f"{url}: a figshare page that is not an item; only figshare's API is read", []
    else:
        try:
            status, body = fetch(src, url)
        except netsafe.Forbidden as exc:
            return None, f"{url}: {exc}", []
        if status in REFUSED:
            return None, f"{url}: refused by the site (HTTP {status}); a person may read it in their own browser", []
        if status != 200:
            return None, f"{url}: HTTP {status}", []
        if url.startswith(FIGSHARE_API):
            return read_figshare(url, body)
        if body.startswith(b"%PDF"):
            ft = fulltext.from_pdf(body, url)
        else:
            markup, kind = body.decode("utf-8", "replace"), "xml" if src == "europepmc" else "html"
            ft = fulltext.from_markup(markup, url, kind)
            links = [(*text_source(u), "") for u in fulltext.meta_links(markup, url)] if kind == "html" else []
    if ft is None:
        why = f"over {fulltext.PDF_MAX_BYTES} bytes or over {fulltext.PDF_SECONDS:.0f} s to parse"
        return None, f"{url}: unreadable PDF (broken, {why})", []
    if ft.words() >= least and named and not names_paper(ft, *named):
        return None, mismatch(url), []
    if ft.words() >= least:
        return ft, "", []
    return None, f"{url}: {ft.words()} words of text, not a full paper", links


BLOCKED = (401, 451, *REFUSED)  # an answer to this client, not about the paper: another machine may be let in
_BLOCKED_WHY = re.compile(
    r"refused by the site \(HTTP (?P<refused>\d+)\).*|HTTP (?P<status>\d+)|(?P<words>\d+) words of text, not a full paper"
)


def blocked(why: str) -> list[str]:
    """'<host> <what>' for each copy in a full-text 'none' reason (read_copy's, joined by '; ') when every copy tried
    was refused to this client (BLOCKED) or served under fulltext.MIN_WORDS: what a CI runner's address meets where a
    person's does not (#867). [] when any copy failed otherwise (404, no copy, an unreadable PDF): that is about the
    paper, from any machine."""
    out = []
    for part in re.split(r"; (?=[a-z][a-z0-9+.-]*://)", why) if why else []:  # a reason may hold '; ' too
        url, _, reason = part.partition(": ")
        m = _BLOCKED_WHY.fullmatch(reason)
        code = int(m.group("refused") or m.group("status") or 0) if m else 0
        if not m or (not m.group("words") and code not in BLOCKED):
            return []
        host = url
        with contextlib.suppress(ValueError):
            host = urllib.parse.urlsplit(url).hostname or url
        out.append(f"{host} {m.group('words')} words" if m.group("words") else f"{host} HTTP {code}")
    return out


def read_figshare(url: str, body: bytes) -> tuple[None, str, list[Copy]]:
    """(None, why, the item's files to fetch next) for a figshare API item; an embargoed one names its date."""
    try:
        until, files = parse_figshare(body.decode("utf-8", "replace"))
    except (ValueError, AttributeError, TypeError):
        return None, f"{url}: unreadable figshare record", []
    if until:
        return None, f"{url}: embargoed until {until}", []
    return None, f"{url}: figshare item with {len(files)} files", [("figshare", u, "") for u in files]


def locators(
    doi: str, env: dict[str, str], europepmc_url: str, europepmc_links: Callable[[str], list[str]], title: str = ""
) -> list[Locator]:
    """What to ask for `doi` (whose record is titled `title`), in order. Europe PMC's search (lit's own URL and
    parser, so its answer is the one `get` cached) names a PMC copy; Unpaywall is asked only with a contact email in
    `env`."""
    out: list[Locator] = [
        ("europepmc", europepmc_url, lambda b: [(*text_source(u), "") for u in europepmc_links(b)]),
        ("core", core_url(doi), lambda b: [("fulltext", u, t) for u, t in parse_core(b, title)]),
    ]
    if env.get(CONTACT_ENV):
        out.insert(1, ("unpaywall", unpaywall_url(doi), lambda b: [(*text_source(u), "") for u in parse_unpaywall(b)]))
    return out


def auth(source: str, url: str, env: dict[str, str]) -> tuple[str, dict[str, str]] | None:
    """The url and headers for a locator's call (None: not a locator): the contact address and the key are added
    here, after the cache key is taken, so neither is stored."""
    if source == "unpaywall" and (k := env.get(CONTACT_ENV)):
        return url + ("&" if "?" in url else "?") + "email=" + urllib.parse.quote(k), {}
    if source == "core" and (k := env.get(CORE_KEY_ENV)):
        return url, {"authorization": "Bearer " + k}
    return None


def contact_email(settings: Callable[[], config.Config] = config.get) -> str:
    """[tool.devkit] contact_email, or '' when unset or the config does not parse (lit still works without it)."""
    try:
        return settings().contact_email
    except (config.ConfigError, OSError, RuntimeError, ValueError):
        return ""
