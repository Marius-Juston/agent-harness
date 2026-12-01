"""Open-access locators for a DOI's full text (#9): where `dev lit read` and cite-check look for a readable copy.
Europe PMC by DOI for a PMC copy (PubMed's open full texts, as JATS XML; asked before the record's own link, which is
often a PDF, #706), Unpaywall's locations (only with a contact email) and CORE's repository copies, asked in that
order and only while the ones before gave no full text. A repository or journal landing page too short to be the
paper is followed once to the copies its Highwire meta tags name (read_copy, #706). A copy whose site answers 403 or
202 (a bot challenge) is named as refused, for a person to read in their own browser, and never fetched again by any
other route; a figshare copy is read through figshare's API, which names an embargo (#712, tdm-compliance.md section
8). A copy on a host whose terms forbid automated access (NO_AUTOMATED, that note's section 8.3) is never fetched
(#857). Pure: lit.Client fetches through its shared buckets, backoff and cache.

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
import json
import re
import urllib.parse
from collections.abc import Callable

from devkit import config, fulltext
from devkit.arxivid import arxiv_link

LOCATOR_RATES = {"unpaywall": (1.0, 1.0), "core": (0.1, 1.0), "figshare": (1.0, 1.0)}
READER = 3  # bump when full_text may reach a copy it once found none for: a cached 'none' of an older one is re-read
CONTACT_ENV = "UNPAYWALL_EMAIL"  # else [tool.devkit] contact_email; never a default, so no address ships in the repo
CORE_KEY_ENV = "CORE_API_KEY"
PMC_PAGE = re.compile(
    r"(?:europepmc\.org/(?:abstract/|article/)?PMC/|ncbi\.nlm\.nih\.gov/pmc/articles/|pmc\.ncbi\.nlm\.nih\.gov/articles/)"
    r"(PMC\d+)",
    re.I,
)

REFUSED = (403, 202)  # the site refuses a script: a person may read it, no other client may try (#712)
# Hosts (and their subdomains) whose terms, as tdm-compliance.md section 8.3 reads them, forbid automated access or
# give no route a script may take: no copy on them is fetched, by any route (#857). figshare's site is read only
# through its API (read_copy); CORE's download links stay with that note's F5.
NO_AUTOMATED = (
    "wiley.com",
    "sciencedirect.com",
    "sciencedirectassets.com",
    "ssrn.com",
    "dl.acm.org",
    "tandfonline.com",
)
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
    return f"https://api.core.ac.uk/v3/search/works?q={urllib.parse.quote(f'doi:"{doi}"', safe='')}&limit=1"


def parse_unpaywall(body: str) -> list[str]:
    """An Unpaywall record's open-access URLs, best first: the best location's PDF, then its page, then every other
    location's (oa_locations), deduped."""
    data = json.loads(body)
    locs = [data.get("best_oa_location") or {}, *(data.get("oa_locations") or [])]
    urls = [u for loc in locs if isinstance(loc, dict) for k in ("url_for_pdf", "url") if (u := loc.get(k))]
    return list(dict.fromkeys(u for u in urls if isinstance(u, str)))


def parse_core(body: str) -> list[tuple[str, str]]:
    """(URL, text) of each copy CORE names: the text it extracted from the PDF it holds (`fullText`, named by the
    download URL, else the CORE page), else ('<download URL>', '') to fetch. A `fullText` under fulltext.MIN_WORDS is
    not a paper: without a key CORE answers "Not available for public API users." there (seen 2026-11-19)."""
    out = []
    for w in json.loads(body).get("results") or []:
        text, url = w.get("fullText") or "", w.get("downloadUrl") or ""
        if not (isinstance(text, str) and isinstance(url, str)):
            continue
        if len(text.split()) >= fulltext.MIN_WORDS:
            out.append((url or f"https://core.ac.uk/works/{w.get('id')}", text))
        elif url:
            out.append((url, ""))
    return out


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


def forbidden(url: str) -> str | None:
    """Why a copy at `url` must not be fetched by a script (its host's terms, NO_AUTOMATED), or None."""
    host = ""
    with contextlib.suppress(ValueError):
        host = (urllib.parse.urlsplit(url).hostname or "").rstrip(".").lower()
    if any(host == h or host.endswith("." + h) for h in NO_AUTOMATED):
        return (
            f"{host}'s terms forbid automated access (docs/research/tdm-compliance.md section 8): never fetched; "
            "a person may read it in their own browser"
        )
    return None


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
) -> tuple[fulltext.FullText | None, str, list[Copy]]:
    """(the full text of one candidate copy, else None and why not, and for a landing page the copies its meta tags
    name, to try next). `text` already in hand is read as is; else `url` is fetched through `fetch(bucket, url)`
    (lit's shared buckets) unless its host's terms forbid it (forbidden, #857) or `refused(url)` (netsafe.refused:
    its scheme, or a private host, #746) says why not.
    A PDF, Europe PMC's XML or a page under `least` words (fulltext.MIN_WORDS) is not a paper."""
    links: list[Copy] = []
    if text:
        ft: fulltext.FullText | None = fulltext.from_text(text, url)
    elif why := forbidden(url) or refused(url):
        return None, f"{url}: {why}", []
    elif src == "figshare" and not (url.startswith(FIGSHARE_API) or FIGSHARE_FILE.match(url)):
        return None, f"{url}: a figshare page that is not an item; only figshare's API is read", []
    else:
        status, body = fetch(src, url)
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
    doi: str, env: dict[str, str], europepmc_url: str, europepmc_links: Callable[[str], list[str]]
) -> list[Locator]:
    """What to ask for `doi`, in order. Europe PMC's search (lit's own URL and parser, so its answer is the one
    `get` cached) names a PMC copy; Unpaywall is asked only with a contact email in `env`."""
    out: list[Locator] = [
        ("europepmc", europepmc_url, lambda b: [(*text_source(u), "") for u in europepmc_links(b)]),
        ("core", core_url(doi), lambda b: [("fulltext", u, t) for u, t in parse_core(b)]),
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
