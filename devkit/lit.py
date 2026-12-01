"""Literature search shared by every agent on this machine (`uv run dev lit search|get|read|refs|cited-by`).

Parallel researchers on one IP got 429s from OpenAlex and Semantic Scholar and spent OpenAlex's daily budget, then
fell back to weaker sources. Every call here goes through one client:

- a token bucket per source under flock in the per-user state dir (paths.user_state_dir), so all processes of every
  repository on the machine together stay under each API's documented rate, which counts a key or an IP, not a
  repository; a 429 sets a cooldown that every process honours;
- a response cache in <git-common-dir>/devkit/lit/, shared by all worktrees, for CACHE_DAYS (only 200 answers);
- free API keys (OPENALEX_API_KEY, S2_API_KEY) from the environment, else from a private secrets file
  (DEVKIT_SECRETS_FILE, default ~/.config/api-keys.env, mode 600), since subagents and Claude Code's Bash tool do not
  source the shell profile; a key never reaches the cache key, the output or a log (#23);
- backoff on 429/5xx through devkit.backoff (#25): Retry-After when given, else full jitter for a 5xx and, for a
  throttle, a shared cooldown that doubles on each consecutive throttle and resets on a 200; each waiter wakes at a
  random 0-20 % past a cooldown's end, so a shared cooldown does not release every process at once; a source whose
  wait exceeds MAX_WAIT is skipped, so the others still answer; a cooldown is recorded for the keyed or the keyless
  pool, and only holds callers of that pool off;
- a fallback chain (`--source auto`, the default): OpenAlex and S2, then Crossref, Europe PMC and arXiv in turn
  until n papers are in hand, with a note naming the fallbacks that answered;
- `search --also <paraphrase>` (repeatable) searches each paraphrase too and merges the lists by rank, deduped (#194);
- compact output: one record per paper (title, year, venue, citations, ids, abstract snippet), capped; `get`
  adds authors, an open-access link and the full abstract, asks the next source only while the abstract or
  authors are missing, and batches several DOIs or W-ids into one OpenAlex call (#30, #174);
- `refs` and `cited-by`: backward and forward citation chasing (snowballing) through OpenAlex filters (#193);
- `read`: a paper's full text, cached as sections (devkit.fulltext): the outline, or one section, so an agent reads
  what a claim rests on, not the abstract or the whole paper (#512); a DOI whose record names no readable copy is
  looked up in Europe PMC (PMC, PubMed's open full texts), Unpaywall (with a contact email) and CORE (#9);
- `dev lit status`: each source's health from a live probe; OK while at least one default source answers (partial
  names the ones down), DEGRADED and exit 1 only when all are down, so a research round never starts on the weaker
  fallbacks alone without knowing it (#8, #23). `dev lit search` prints the same verdict for the sources it asked
  as its first line and exits 1 on DEGRADED, so no separate status call is needed (#266).

stdlib only: pyalex and semanticscholar each cover one API and retry in-process, which does not share a rate limit
or a cache across processes, the part that failed.
"""

import contextlib
import dataclasses
import fcntl
import hashlib
import html
import json
import os
import random
import re
import stat
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from devkit import backoff, config, fulltext, netsafe, oa
from devkit.paths import state_dir, user_state_dir

UA = "agent-harness-devkit-lit/0.1 (research tooling; mailto:noreply@example.invalid)"
CACHE_DAYS = 7
MAX_N = 25
DEFAULT_N = 8
MAX_AUTHORS = 25  # `get` names this many authors, then counts the rest
SNIPPET = 240  # characters of abstract per record
MAX_WAIT = 60.0  # seconds: a longer Retry-After (a spent daily budget) gives up on that source for this call
TRIES = 4
# Requests per second and burst, per source, for the whole machine. Below the documented limits on purpose: OpenAlex
# allows 10/s, Crossref 1/s for searches in its public pool since 2026-07-21 (community.crossref.org/t/
# refining-rest-api-limits-for-improved-stability-and-reliability/16137), arXiv asks for one request per 3 s, and
# Semantic Scholar's shared unauthenticated pool throttles hard, and a key gets 1/s cumulative across all endpoints,
# counted per key, not per machine (its key e-mail asks clients to stay below that; semanticscholar.org/product/api/
# tutorial), so 0.8/s, burst 1, leaves room for clock and network jitter. Europe PMC's REST page
# (europepmc.org/RestfulWebService) states no number; its team confirmed the limit is per IP and a user quoted
# 10/s or 500/min (groups.google.com/a/ebi.ac.uk/g/epmc-webservices/c/cZLnV1JhCj8, 2024-12), and it was seen
# throttling after a few rapid requests with a 503 and no Retry-After (github.com/hherb/bmlibrarian_lite/issues/341),
# so 1/s, burst 1, and its 503 counts as a 429.
RATES: dict[str, tuple[float, float]] = {
    "openalex": (5.0, 5.0),
    "s2": (0.8, 1.0),
    "crossref": (0.5, 1.0),
    "europepmc": (1.0, 1.0),
    "arxiv": (1 / 3, 1.0),
}
SOURCES = tuple(RATES)
# Full texts (`full_text`) from an open-access host other than arXiv's and Europe PMC's buckets: one per second, shared.
# Open-access locators (devkit.oa, #9) have their own buckets; their downloads share the ones above.
TEXT_RATES = {"fulltext": (1.0, 2.0), **oa.LOCATOR_RATES}
TEXT_CAP = fulltext.PDF_MAX_BYTES + 1  # bytes read of one full text: one more than a PDF may have, to refuse it
DEFAULT_SOURCES = ("openalex", "s2")
# Asked in order, after DEFAULT_SOURCES, only while fewer than n papers are in hand (`--source auto`, the CLI default).
FALLBACK_SOURCES = ("crossref", "europepmc", "arxiv")
THROTTLE_503 = {"europepmc"}  # sources whose 503 means "slow down"
KEYS = {"openalex": "OPENALEX_API_KEY", "s2": "S2_API_KEY"}  # free keys raise a source above its shared pool
KEYED = {**KEYS, "unpaywall": oa.CONTACT_ENV, "core": oa.CORE_KEY_ENV}  # every source a secret enables or raises
SECRET_NAMES = tuple(KEYED.values())  # what the secrets file may set
WITHOUT = {  # what dev lit loses without each one (dev doctor, dev lit status)
    "OPENALEX_API_KEY": "dev lit searches OpenAlex's shared, rate-limited pool",
    "S2_API_KEY": "dev lit searches Semantic Scholar's shared, rate-limited pool",
    oa.CONTACT_ENV: "dev lit read never asks Unpaywall for an open-access copy",
    oa.CORE_KEY_ENV: "dev lit read gets no full text from CORE",
}
SECRETS_FILE = "~/.config/api-keys.env"  # DEVKIT_SECRETS_FILE overrides
KEYS_DOC = "docs/SETUP.md#research-api-keys"
WHO_SETS = f"the owner sets it ({KEYS_DOC}); an agent reports it to the lead, never asks for a key"

Get = Callable[[str, dict[str, str]], tuple[int, dict[str, str], str]]  # (url, headers) -> (status, headers, body)
GetBytes = Callable[[str, dict[str, str]], tuple[int, dict[str, str], bytes]]


class SourceError(Exception):
    pass


TRANSIENT = r"tries|rate limited|unreachable"  # a SourceError message that says "ask again later"


# request headers that carry a key (authorization: dev reuse's GitHub token)
KEY_HEADERS = {"x-api-key", "authorization"}


class KeepKeysOnHost(netsafe.HttpOnlyRedirects):
    """A redirect to another host does not take the key header with it (urllib copies every header by default)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            for store in (new.headers, new.unredirected_hdrs):
                for name in [h for h in store if h.lower() in KEY_HEADERS]:
                    del store[name]
        return new


OPENER = urllib.request.build_opener(KeepKeysOnHost)


def http_get(url: str, headers: dict[str, str], timeout: int = 30) -> tuple[int, dict[str, str], str]:
    try:
        return netsafe.http_get(url, ua=UA, headers=headers, timeout=timeout, cap=2_000_000, opener=OPENER)
    except (ValueError, UnicodeEncodeError):  # a header or url urllib cannot send; its message may quote the key
        raise SourceError("key contains non-ASCII characters (or a control character); fix the secrets file") from None


def http_get_bytes(url: str, headers: dict[str, str], timeout: int = 60) -> tuple[int, dict[str, str], bytes]:
    return netsafe.http_get_bytes(url, ua=UA, headers=headers, timeout=timeout, cap=TEXT_CAP, opener=OPENER)


# ---- rate limit: token bucket shared through a locked file ----


def hold_field(keyed: bool) -> str:
    """Where a cooldown is kept: a 429 to the keyless shared pool says nothing about a key's own limit, and back."""
    return "until_key" if keyed else "until"


def streak_fields(keyed: bool) -> tuple[str, str]:
    """(consecutive throttles, time of the last one) for the keyed or keyless pool."""
    f = hold_field(keyed)
    return f + "_streak", f + "_last"


def take(state: dict, now: float, rate: float, burst: float, keyed: bool = False) -> tuple[dict, float]:
    """One token from a bucket: (new state, seconds to wait first; 0 = granted now). Pure.

    state = {"tokens": float, "t": last refill time, "until"/"until_key": cooldown end of the keyless/keyed pool}. A
    refused call does not consume. Only the caller's own pool's cooldown holds it off."""
    tokens = min(burst, state.get("tokens", burst) + max(0.0, now - state.get("t", now)) * rate)
    new = {**state, "tokens": tokens, "t": now}
    cooldown = state.get(hold_field(keyed), 0.0) - now
    if cooldown > 0:
        return new, cooldown
    # A sleep of exactly the wait can leave 0.999... tokens; a wait below the clock's resolution would never pass.
    if tokens >= 1 or now + (1 - tokens) / rate == now:
        new["tokens"] = max(0.0, tokens - 1)
        return new, 0.0
    return new, (1 - tokens) / rate


@dataclass
class Bucket:
    """Machine-wide bucket per source in <dir>/buckets.json, read and written under flock."""

    dir: Path
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    rng: random.Random = field(default_factory=random.Random)
    rates: dict[str, tuple[float, float]] = field(default_factory=lambda: RATES)  # dev reuse passes its own sources

    @contextlib.contextmanager
    def _state(self):
        path = self.dir / "buckets.json"
        with open(self.dir / "buckets.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                try:
                    data = json.loads(path.read_text())
                except (FileNotFoundError, json.JSONDecodeError):
                    data = {}
                yield data
                netsafe.atomic_write(path, json.dumps(data))
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def acquire(self, source: str, keyed: bool = False) -> None:
        rate, burst = self.rates[source]
        while True:
            with self._state() as data:
                now = self.clock()
                data[source], wait = take(data.get(source, {}), now, rate, burst, keyed)
                held = data[source].get(hold_field(keyed), 0.0) > now
            if wait <= 0:
                return
            if wait > MAX_WAIT:  # a cooldown from a spent budget: skip the source instead of asking again
                raise SourceError(f"{source}: rate limited for another {wait:.0f}s (daily budget spent?); skipped")
            self.sleep(backoff.spread(wait, self.rng) if held else wait)  # waiters on one cooldown wake apart

    def held_off(self, source: str, keyed: bool = False) -> float:
        """Seconds of shared cooldown left on `source` for the keyed or keyless pool (0 = none). Takes no token."""
        with self._state() as data:
            return max(0.0, data.get(source, {}).get(hold_field(keyed), 0.0) - self.clock())

    def cooldown(self, source: str, seconds: float, keyed: bool = False) -> None:
        """Every process in the same pool (keyed or not) holds off `source` for `seconds` (a 429 told one to)."""
        with self._state() as data:
            st = data.setdefault(source, {})
            f = hold_field(keyed)
            st[f] = max(st.get(f, 0.0), self.clock() + seconds)

    def throttled(self, source: str, hint: float, keyed: bool = False) -> float:
        """A throttle answer: extend the pool's shared streak (a new one after backoff.WINDOW quiet) and hold every
        caller of the pool off for the server's hint, else for the escalated cooldown. Returns the hold's seconds."""
        n, last = streak_fields(keyed)
        with self._state() as data:
            st, now = data.setdefault(source, {}), self.clock()
            st[n] = (st.get(n, 0) if now - st.get(last, now) <= backoff.WINDOW else 0) + 1
            st[last] = now
            seconds = hint or backoff.escalated(st[n])
            f = hold_field(keyed)
            st[f] = max(st.get(f, 0.0), now + seconds)
            return seconds

    def succeeded(self, source: str, keyed: bool = False) -> None:
        """A 200 ends the pool's throttle streak: the next throttle starts again at backoff.BASE."""
        n, last = streak_fields(keyed)
        with self._state() as data:
            if source in data:
                data[source].pop(n, None)
                data[source].pop(last, None)


# ---- records ----


@dataclass
class Paper:
    title: str
    year: int | None = None
    venue: str = ""
    cites: int | None = None
    ids: dict[str, str] = field(default_factory=dict)  # doi, arxiv, openalex, s2
    abstract: str = ""
    source: str = ""
    authors: list[str] = field(default_factory=list)
    oa_url: str = ""  # an open-access PDF when the source names one, else an open-access landing page

    def key(self) -> str:
        if doi := self.ids.get("doi"):
            return "doi:" + doi.lower()
        if ax := self.ids.get("arxiv"):
            return "arxiv:" + ax
        return "t:" + re.sub(r"[^a-z0-9]", "", self.title.lower())

    def line(self, snippet: int = SNIPPET) -> str:
        meta = ", ".join(
            x
            for x in (
                str(self.year or "n.d."),
                self.venue[:60],
                f"{self.cites} cites" if self.cites is not None else "",
            )
            if x
        )
        ids = " ".join(f"{k}:{v}" for k, v in self.ids.items() if v)
        out = f"- {self.title[:200]} ({meta}) [{ids}]"
        if self.abstract and snippet:
            text = " ".join(self.abstract.split())
            out += "\n  " + (text if len(text) <= snippet else text[: snippet - 1].rstrip() + "…")
        return out

    def full(self, snippet: int | None = None) -> str:
        """The `get` record: line(), then authors, open-access link and the abstract (all of it when snippet is None)."""
        out = [self.line(0)]
        if names := self.authors[:MAX_AUTHORS]:
            more = len(self.authors) - len(names)
            out.append("  authors: " + ", ".join(names) + (f" (+{more} more)" if more else ""))
        if self.oa_url:
            out.append("  open access: " + self.oa_url)
        text = " ".join(self.abstract.split())
        if text and snippet != 0:
            cut = snippet is not None and len(text) > snippet
            out.append("  " + (text[: snippet - 1].rstrip() + "…" if cut else text))
        return "\n".join(out)


def _strip_doi(doi: str | None) -> str:
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", doi or "", flags=re.I)


def inverted_to_text(index: dict[str, list[int]] | None) -> str:
    """OpenAlex stores abstracts as {word: [positions]}; rebuild the text."""
    if not index:
        return ""
    words = sorted((pos, w) for w, positions in index.items() for pos in positions)
    return " ".join(w for _, w in words)


def _arxiv_from_doi(doi: str) -> str:
    m = re.match(r"10\.48550/arxiv\.(.+)$", doi, flags=re.I)
    return arxiv_canon(m.group(1)) if m else ""


def parse_openalex(body: str) -> list[Paper]:
    data = json.loads(body)
    out = []
    for w in data.get("results", [data] if "id" in data else []):
        loc = w.get("primary_location") or {}
        doi = _strip_doi(w.get("doi") or (w.get("ids") or {}).get("doi"))
        ids = {"doi": doi, "arxiv": _arxiv_from_doi(doi), "openalex": (w.get("id") or "").rsplit("/", 1)[-1]}
        best = w.get("best_oa_location") or {}
        out.append(
            Paper(
                title=w.get("title") or w.get("display_name") or "",
                year=w.get("publication_year"),
                venue=((loc.get("source") or {}).get("display_name")) or "",
                cites=w.get("cited_by_count"),
                ids=ids,
                abstract=inverted_to_text(w.get("abstract_inverted_index")),
                source="openalex",
                authors=[n for a in w.get("authorships") or [] if (n := (a.get("author") or {}).get("display_name"))],
                oa_url=best.get("pdf_url") or (w.get("open_access") or {}).get("oa_url") or "",
            )
        )
    return out


def parse_s2(body: str) -> list[Paper]:
    data = json.loads(body)
    out = []
    for p in data.get("data", [data] if "paperId" in data else []):
        ext = p.get("externalIds") or {}
        out.append(
            Paper(
                title=p.get("title") or "",
                year=p.get("year"),
                venue=p.get("venue") or "",
                cites=p.get("citationCount"),
                ids={"doi": ext.get("DOI") or "", "arxiv": ext.get("ArXiv") or "", "s2": p.get("paperId") or ""},
                abstract=p.get("abstract") or "",
                source="s2",
                authors=[n for a in p.get("authors") or [] if (n := a.get("name"))],
                oa_url=(p.get("openAccessPdf") or {}).get("url") or "",
            )
        )
    return out


def parse_crossref(body: str) -> list[Paper]:
    msg = json.loads(body).get("message", {})
    out = []
    for it in msg.get("items", [msg] if "DOI" in msg else []):
        parts = ((it.get("issued") or {}).get("date-parts") or [[None]])[0]
        abstract = html.unescape(re.sub(r"<[^>]+>", " ", it.get("abstract") or ""))
        out.append(
            Paper(
                title=" ".join(it.get("title") or [""]),
                year=parts[0] if parts else None,
                venue=" ".join(it.get("container-title") or []),
                cites=it.get("is-referenced-by-count"),
                ids={"doi": it.get("DOI") or "", "arxiv": _arxiv_from_doi(it.get("DOI") or "")},
                abstract=abstract,
                source="crossref",
                authors=[n for a in it.get("author") or [] if (n := a.get("name") or _person(a))],
            )
        )
    return out


def _person(a: dict) -> str:
    return " ".join(x for x in (a.get("given"), a.get("family")) if x)


def parse_arxiv(body: str) -> list[Paper]:
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    out = []
    for e in netsafe.parse_xml(body).findall("a:entry", ns):
        aid = re.sub(r"v\d+$", "", (e.findtext("a:id", "", ns) or "").rsplit("/abs/", 1)[-1])
        title = " ".join((e.findtext("a:title", "", ns) or "").split())
        if not aid or not title or title.lower() == "error":
            continue
        out.append(
            Paper(
                title=title,
                year=int(y) if (y := (e.findtext("a:published", "", ns) or "")[:4]).isdigit() else None,
                venue=e.findtext("x:journal_ref", "", ns) or "arXiv",
                ids={"doi": e.findtext("x:doi", "", ns) or "", "arxiv": aid},
                abstract=e.findtext("a:summary", "", ns) or "",
                source="arxiv",
                authors=[n for a in e.findall("a:author", ns) if (n := " ".join(a.findtext("a:name", "", ns).split()))],
                oa_url=f"https://arxiv.org/pdf/{aid}",
            )
        )
    return out


def parse_europepmc(body: str) -> list[Paper]:
    """Europe PMC search, resultType=core: PubMed (source MED), PMC and preprints (source PPR)."""
    out = []
    for r in (json.loads(body).get("resultList") or {}).get("result", []):
        journal = ((r.get("journalInfo") or {}).get("journal") or {}).get("title") or r.get("journalTitle") or ""
        year = str(r.get("pubYear") or "")
        out.append(
            Paper(
                title=" ".join((r.get("title") or "").split()),
                year=int(year) if year.isdigit() else None,
                venue=journal or ("preprint" if r.get("source") == "PPR" else ""),
                cites=r.get("citedByCount"),
                ids={"doi": r.get("doi") or "", "pmid": r.get("pmid") or "", "pmcid": r.get("pmcid") or ""},
                abstract=html.unescape(re.sub(r"<[^>]+>", " ", r.get("abstractText") or "")),
                source="europepmc",
                authors=[a.strip() for a in (r.get("authorString") or "").rstrip(".").split(",") if a.strip()],
                oa_url=f"https://europepmc.org/article/PMC/{r['pmcid']}"
                if r.get("pmcid") and r.get("isOpenAccess") == "Y"
                else "",
            )
        )
    return out


PARSE = {
    "openalex": parse_openalex,
    "s2": parse_s2,
    "crossref": parse_crossref,
    "europepmc": parse_europepmc,
    "arxiv": parse_arxiv,
}


# ---- requests ----


def _years(years: str) -> tuple[str, str]:
    """'2015-', '-2020', '2015-2020' or '2019' -> (from, to), either may be ''."""
    if not re.fullmatch(r"\d{4}|\d{4}-|-\d{4}|\d{4}-\d{4}", years):
        raise ValueError(f"--years wants 2019, 2015-, -2020 or 2015-2020, not {years!r}")
    lo, _, hi = years.partition("-") if "-" in years else (years, "", years)
    return lo, hi


def _oa_years(lo: str, hi: str) -> str:
    return "publication_year:" + (f"{lo}-{hi}" if lo != hi else lo)


def search_url(source: str, query: str, n: int, years: str = "") -> str:
    q = urllib.parse.quote(query)
    lo, hi = _years(years) if years else ("", "")
    match source:
        case "openalex":
            url = (
                f"https://api.openalex.org/works?search={q}&per_page={n}"
                "&select=id,doi,title,publication_year,primary_location,cited_by_count,abstract_inverted_index"
            )
            return url + ("&filter=" + _oa_years(lo, hi) if lo or hi else "")
        case "s2":
            url = (
                f"https://api.semanticscholar.org/graph/v1/paper/search?query={q}&limit={n}"
                "&fields=title,year,venue,citationCount,externalIds,abstract"
            )
            return url + (f"&year={lo}-{hi}" if lo or hi else "")
        case "crossref":
            url = (
                f"https://api.crossref.org/works?query={q}&rows={n}"
                "&select=DOI,title,issued,container-title,is-referenced-by-count,abstract"
            )
            filt = [f"from-pub-date:{lo}" if lo else "", f"until-pub-date:{hi}" if hi else ""]
            return url + ("&filter=" + ",".join(f for f in filt if f) if lo or hi else "")
        case "europepmc":
            if lo or hi:
                q = urllib.parse.quote(f"{query} AND PUB_YEAR:[{lo or '*'} TO {hi or '*'}]", safe="")
            return (
                f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={q}"
                f"&format=json&resultType=core&pageSize={n}"
            )
        case "arxiv":
            return f"https://export.arxiv.org/api/query?search_query=all:{q}&max_results={n}"
    raise ValueError(f"unknown source {source!r}; one of {', '.join(SOURCES)}")


S2_GET_FIELDS = "fields=title,year,venue,citationCount,externalIds,abstract,authors,openAccessPdf"
OA_GET_SELECT = (
    "select=id,doi,title,publication_year,primary_location,cited_by_count,abstract_inverted_index,"
    "authorships,open_access,best_oa_location"
)
OA_BATCH = 50  # ids per OpenAlex OR-filter call (its documented cap is 100 values)
# arXiv's archives while an id was archive/YYMMNNN (until March 2007): a closed list, so text holding "src/1234567"
# is not read as a paper (https://info.arxiv.org/help/arxiv_identifier.html, #850)
OLD_ARCHIVES = (
    "acc-phys|adap-org|alg-geom|ao-sci|astro-ph|atom-ph|bayes-an|chao-dyn|chem-ph|cmp-lg|comp-gas|cond-mat|cs|dg-ga|"
    "funct-an|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|math|math-ph|mtrl-th|nlin|nucl-ex|nucl-th|patt-sol|physics|plasm-ph|"
    "q-alg|q-bio|quant-ph|solv-int|supr-con"
)
# a paper's bare arXiv id: YYMM.NNNNN, or an old archive/YYMMNNN that may name a subject class (math.PR/0601001)
ARXIV_BARE = rf"(?:\d{{4}}\.\d{{4,5}}|(?:{OLD_ARCHIVES})(?:\.[A-Za-z-]+)?/\d{{7}})"
# group 1: the id as given, with its version when pinned (a full text, an e-print: #701); group 2: the paper's bare id
ARXIV_ID = re.compile(rf"^(?:arxiv:)?(({ARXIV_BARE})(?:v\d+)?)$", re.I)


def arxiv_canon(aid: str) -> str:
    """An arXiv id as arXiv files it: an old id's archive in lower case and its subject class dropped (the arXiv API
    finds math/0601001 and nothing for math.PR/0601001, #850)."""
    return re.sub(r"^([a-z-]+)\.[a-z-]+/", r"\1/", aid, flags=re.I).lower()


def arxiv_parts(ident: str) -> tuple[str, str] | None:
    """(the id with its pinned version if any, the bare id), both canonical, for an arXiv id; None for anything else."""
    m = ARXIV_ID.match(ident.strip())
    return (arxiv_canon(m.group(1)), arxiv_canon(m.group(2))) if m else None


DOI_ID = re.compile(r"^(?:doi:|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S+)$", re.I)


def get_urls(ident: str) -> list[tuple[str, str]]:
    """(source, url) candidates for one paper id, best first: DOI, arXiv id, OpenAlex W-id or S2 paper id."""
    ident = ident.strip()
    s2_fields = S2_GET_FIELDS
    oa_sel = OA_GET_SELECT
    if ax := arxiv_parts(ident):
        aid = ax[1]
        return [
            ("s2", f"https://api.semanticscholar.org/graph/v1/paper/ARXIV:{aid}?{s2_fields}"),
            ("arxiv", f"https://export.arxiv.org/api/query?id_list={aid}"),
        ]
    if m := DOI_ID.match(ident):
        doi = urllib.parse.quote(m.group(1), safe="/")
        return [
            ("openalex", f"https://api.openalex.org/works/doi:{doi}?{oa_sel}"),
            ("s2", f"https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}?{s2_fields}"),
            ("crossref", f"https://api.crossref.org/works/{doi}"),
            ("europepmc", search_url("europepmc", f'DOI:"{m.group(1)}"', 1)),
        ]
    if re.fullmatch(r"W\d+", ident, flags=re.I):
        return [("openalex", f"https://api.openalex.org/works/{ident.upper()}?{oa_sel}")]
    if re.fullmatch(r"[0-9a-f]{40}", ident):
        return [("s2", f"https://api.semanticscholar.org/graph/v1/paper/{ident}?{s2_fields}")]
    raise ValueError(f"not a DOI, arXiv id, OpenAlex W-id or S2 paper id: {ident!r}")


def openalex_key(ident: str) -> tuple[str, str] | None:
    """(OpenAlex filter field, value) for an id an OpenAlex OR-filter can batch: a DOI (without `|` or `,`, which the
    filter syntax reserves) or a W-id. None for any other id."""
    ident = ident.strip()
    if (m := DOI_ID.match(ident)) and not re.search(r"[|,]", m.group(1)):
        return "doi", m.group(1).lower()
    if re.fullmatch(r"W\d+", ident, flags=re.I):
        return "openalex", ident.upper()
    return None


def batch_url(field_name: str, values: list[str]) -> str:
    q = urllib.parse.quote("|".join(values), safe="/")
    return f"https://api.openalex.org/works?filter={field_name}:{q}&per_page={len(values)}&{OA_GET_SELECT}"


def parse_secrets(text: str) -> dict[str, str]:
    """SECRET_NAMES values from `KEY=value` or `export KEY=value` lines, as a shell reads them: a quoted value ends at its
    closing quote, an unquoted one at ` #` (a comment). Every other line is ignored."""
    out = {}
    for line in text.splitlines():
        line = re.sub(r"^export\s+", "", line.strip())
        name, eq, value = line.partition("=")
        value = value.strip()
        if value[:1] in ("'", '"'):
            end = value.find(value[0], 1)
            value = value[1:end] if end > 0 else ""
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        if eq and name.strip() in SECRET_NAMES and value:
            out[name.strip()] = value
    return out


def secrets_path(env: dict[str, str]) -> Path:
    return Path(env.get("DEVKIT_SECRETS_FILE") or SECRETS_FILE).expanduser()


def read_secrets(path: Path) -> tuple[dict[str, str], str]:
    """(keys in the file, problem). A missing file is no problem. Read only when it is a regular file (not a symlink
    or a FIFO), owned by this user, and nobody else may access it; the checks are made on the open handle, so the file
    cannot be swapped between check and read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}, ""
    except OSError as exc:
        return {}, f"{path}: not read ({exc.strerror}; a symlink is refused)"
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        mode = st.st_mode & 0o777
        if not stat.S_ISREG(st.st_mode):
            return {}, f"{path} is not a regular file, so it is not read"
        if st.st_uid != os.getuid():
            return {}, f"{path} is owned by another user (uid {st.st_uid}), so it is not read"
        if mode & 0o077:
            return {}, f"{path} is readable by group or others (mode {mode:o}), so it is not read: chmod 600 {path}"
        try:
            return parse_secrets(f.read(65536).decode("utf-8-sig")), ""
        except (OSError, UnicodeDecodeError) as exc:
            return {}, f"{path}: unreadable ({type(exc).__name__})"


def with_secrets(env: dict[str, str]) -> tuple[dict[str, str], str]:
    """`env` with each unset key filled from the secrets file (read only when a key is unset), and its problem."""
    if all(env.get(k) for k in SECRET_NAMES):
        return dict(env), ""
    found, problem = read_secrets(secrets_path(env))
    return {**env, **{k: v for k, v in found.items() if not env.get(k)}}, problem


def key_report(env: dict[str, str], contact: str = "") -> tuple[dict[str, str], str]:
    """For `dev doctor`: each secret's origin ("environment", "secrets file", "project config" for a contact email
    from [tool.devkit], or "missing"), never its value; a problem."""
    found, problem = ({}, "") if all(env.get(k) for k in SECRET_NAMES) else read_secrets(secrets_path(env))
    where = {k: "environment" if env.get(k) else "secrets file" if found.get(k) else "missing" for k in SECRET_NAMES}
    if contact and where[oa.CONTACT_ENV] == "missing":
        where[oa.CONTACT_ENV] = "project config"
    return where, problem


def keys_line(env: dict[str, str]) -> str:
    """`dev lit status`'s keys line: each keyed source keyed or not (never a value), and who sets a missing key."""
    missing = [name for name in SECRET_NAMES if not env.get(name)]
    line = "keys: " + ", ".join(f"{src} {'not ' * (name in missing)}keyed" for src, name in KEYED.items())
    return line + (f" ({', '.join(missing)} missing: {WHO_SETS})" if missing else "")


def with_key(source: str, url: str, env: dict[str, str]) -> tuple[str, dict[str, str]]:
    """The url and headers to send: API keys from env, added here so they never reach the cache key."""
    if source == "openalex" and (k := env.get("OPENALEX_API_KEY")):
        return url + ("&" if "?" in url else "?") + "api_key=" + urllib.parse.quote(k), {}
    if source == "s2" and (k := env.get("S2_API_KEY")):
        return url, {"x-api-key": k}
    return oa.auth(source, url, env) or (url, {})


def limit_403(status: int, headers: dict[str, str]) -> bool:
    """GitHub answers a spent rate limit with 403 and x-ratelimit-remaining 0, and a secondary limit with 403 and
    Retry-After: both are throttles, not refusals."""
    h = {k.lower(): v.strip() for k, v in headers.items()}
    return status == 403 and (h.get("x-ratelimit-remaining") == "0" or "retry-after" in h)


# `refs` and `cited-by` (#193): snowballing through OpenAlex filters (cited_by:W = the works W cites, cites:W = the works
# citing W), most cited first, so the call that reads the list is one cached, rate-limited request. VERIFIED live
# 2026-10-13: /works?filter=cited_by:W2741809807 and filter=cites:W2741809807 with sort=cited_by_count:desc answer.
CHASE = {"refs": ("cited_by", "references"), "cited-by": ("cites", "citing works")}
OA_LIST_SELECT = "select=id,doi,title,publication_year,primary_location,cited_by_count,abstract_inverted_index"


def chase_url(direction: str, wid: str, n: int, years: str = "") -> str:
    if direction not in CHASE:
        raise ValueError(f"direction is one of {', '.join(CHASE)}, not {direction!r}")
    filt = f"{CHASE[direction][0]}:{wid}" + ("," + _oa_years(*_years(years)) if years else "")
    return f"https://api.openalex.org/works?filter={filt}&sort=cited_by_count:desc&per_page={n}&{OA_LIST_SELECT}"


def chase_target(ident: str) -> str:
    """The W-id itself, or the DOI to resolve to one (an arXiv id through its DataCite DOI). ValueError for an id
    OpenAlex cannot look up (an S2 paper id)."""
    ident = ident.strip()
    if re.fullmatch(r"W\d+", ident, flags=re.I):
        return ident.upper()
    if ax := arxiv_parts(ident):
        return "10.48550/arXiv." + ax[1]
    if m := DOI_ID.match(ident):
        return m.group(1)
    raise ValueError(f"refs and cited-by need a DOI, arXiv id or OpenAlex W-id, not {ident!r}")


@dataclass
class Client:
    dir: Path
    get: Get = http_get
    get_bytes: GetBytes = http_get_bytes
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    env: dict[str, str] = field(default_factory=lambda: dict(os.environ))
    rng: random.Random = field(default_factory=random.Random)
    resolve: netsafe.Resolve = netsafe.addresses  # host -> addresses, to refuse a copy on a private host (#746)
    # Another tool's sources (dev reuse) share this cache, buckets and backoff with their own rates, keys and auth.
    rates: dict[str, tuple[float, float]] = field(default_factory=lambda: RATES)
    keys: dict[str, str] = field(default_factory=lambda: KEYS)
    auth: Callable[[str, str, dict[str, str]], tuple[str, dict[str, str]]] = with_key
    rate_dir: Path | None = None  # the buckets' dir (default: dir); the CLIs pass one shared by every repository

    def __post_init__(self) -> None:
        (self.dir / "cache").mkdir(parents=True, exist_ok=True)
        rates = TEXT_RATES | self.rates
        self.bucket = Bucket(self.rate_dir or self.dir, self.clock, self.sleep, self.rng, rates)

    def _cache_path(self, url: str) -> Path:
        return self.dir / "cache" / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".json")

    def fetch(
        self, source: str, url: str, *, live: bool = False, tries: int = TRIES, max_age: float = CACHE_DAYS * 86400
    ) -> str:
        """Body of a 200 answer for `url`, from the shared cache when younger than `max_age` seconds (never when
        `live`). Raises SourceError otherwise."""
        send, headers = self.auth(source, url, self.env)
        # a locator answers a keyed caller differently (CORE's keyless fullText is a placeholder): cached apart
        url_id = url + "#keyed" if source in oa.LOCATOR_RATES and (send, headers) != (url, {}) else url
        path = self._cache_path(url_id)
        if not live and (body := self._cached(url_id, max_age)) is not None:
            return body
        keyed = self.keyed(source)
        status, body = 0, ""
        for attempt in range(tries):
            self.bucket.acquire(source, keyed)
            try:
                status, resp_headers, body = self.get(send, headers)
            except SourceError as exc:
                raise SourceError(f"{source}: {exc}") from None
            if status == 200:
                self.bucket.succeeded(source, keyed)
                netsafe.atomic_write(path, json.dumps({"t": self.clock(), "url": url, "body": body}))
                return body
            if status == 404:
                raise SourceError(f"{source}: not found")
            throttled = status == 429 or (status == 503 and source in THROTTLE_503) or limit_403(status, resp_headers)
            if not throttled and status != 0 and status < 500:
                raise SourceError(f"{source}: HTTP {status}")
            hint = backoff.hinted(resp_headers, self.clock())
            held = self.bucket.throttled(source, hint, keyed) if throttled else hint
            if held > MAX_WAIT:
                raise SourceError(f"{source}: rate limited for {held:.0f}s (daily budget spent?); skipped")
            if not throttled and attempt + 1 < tries:  # a throttle's wait is the cooldown, which acquire() honours
                self.sleep(backoff.wait(attempt, hint, self.rng, cap=MAX_WAIT))
        raise SourceError(f"{source}: {'HTTP ' + str(status) if status else 'unreachable'} after {tries} tries")

    def _cached(self, url: str, max_age: float = CACHE_DAYS * 86400) -> str | None:
        """The cached body for `url` when younger than `max_age` seconds, else None."""
        with contextlib.suppress(FileNotFoundError, json.JSONDecodeError, KeyError):
            rec = json.loads(self._cache_path(url).read_text())
            if self.clock() - rec["t"] < max_age:
                return rec["body"]
        return None

    def keyed(self, source: str) -> bool:
        return bool(self.env.get(self.keys.get(source, "")))

    def status(self, sources: tuple[str, ...] = SOURCES) -> list["Health"]:
        """Each source's health now: a shared cooldown, else one live, uncached probe search (one try, through the
        shared bucket, so a 429 here also holds every other process off)."""
        out = []
        for src in sources:
            keyed = "" if src not in KEYS else (" (key)" if self.keyed(src) else " (no key: shared pool)")
            if (left := self.bucket.held_off(src, self.keyed(src))) > 0:
                out.append(Health(src, False, f"rate limited for another {left:.0f}s{keyed}"))
                continue
            try:
                PARSE[src](self.fetch(src, search_url(src, PROBE, 1), live=True, tries=1))
            except SourceError as exc:
                out.append(Health(src, False, str(exc).removeprefix(f"{src}: ") + keyed))
            except (ValueError, ET.ParseError) as exc:
                out.append(Health(src, False, f"unreadable answer ({type(exc).__name__}){keyed}"))
            else:
                out.append(Health(src, True, "ok" + keyed))
        return out

    def search(
        self,
        query: str,
        sources: tuple[str, ...] = DEFAULT_SOURCES,
        n: int = DEFAULT_N,
        years: str = "",
        *,
        fallback: tuple[str, ...] = (),
        also: tuple[str, ...] = (),
    ):
        """(papers, notes) of search_coverage."""
        papers, notes, _ = self.search_coverage(query, sources, n, years, fallback=fallback, also=also)
        return papers, notes

    def search_coverage(
        self,
        query: str,
        sources: tuple[str, ...] = DEFAULT_SOURCES,
        n: int = DEFAULT_N,
        years: str = "",
        *,
        fallback: tuple[str, ...] = (),
        also: tuple[str, ...] = (),
    ) -> tuple[list[Paper], list[str], list["Health"]]:
        """(papers merged across sources in rank order, alternating sources, at most n; notes on failed sources;
        the Health of each source asked: ok when it answered any query, so `dev lit search` can print the coverage
        header that `dev lit status` probed for separately, #266). An answer served from the cache says nothing about
        the source now: a source that answered only from the cache is ok with detail "cached", and the line says so.

        Each `also` paraphrase is searched too (#194, as `dev reuse --also`: paraphrases doubled package recall in
        #169); every (query, source) list takes its turn at each rank, so a paper several of them find is listed
        once. While fewer than n papers are in hand, each `fallback` source is asked in turn, for each query, and its
        papers appended; a note says which of them answered."""
        n = max(1, min(n, MAX_N))
        queries = list(dict.fromkeys((query, *also)))
        merged: dict[str, Paper] = {}
        notes: list[str] = []
        answers = []

        def ask(src: str, q: str) -> list[Paper] | None:
            live = self._cached(search_url(src, q, n, years)) is None
            answers.append((src, got := self._ranked(src, q, n, years, notes), live))
            return got

        ranked = [r for q in queries for src in sources if (r := ask(src, q)) is not None]
        health = {src: Health(src, False, "no answer") for src in sources}
        for i in range(max(map(len, ranked), default=0)):
            for papers in ranked:
                if i < len(papers):
                    _merge(merged, papers[i])
        answered = []
        for src in fallback:
            if len(merged) >= n:
                break
            before = len(merged)
            health[src] = Health(src, False, "no answer")
            for q in queries:
                if len(merged) >= n:
                    break
                for p in ask(src, q) or []:
                    if len(merged) >= n:
                        break
                    _merge(merged, p)
            if len(merged) > before:
                answered.append(f"{src} ({len(merged) - before})")
        if answered:
            notes.append("fallback: answered by " + ", ".join(answered))
        for src, got, live in answers:
            if got is not None and not (health[src].ok and health[src].detail == "ok"):
                health[src] = Health(src, True, "ok" if live else "cached")
        return list(merged.values())[:n], notes, list(health.values())

    def _ranked(self, src: str, query: str, n: int, years: str, notes: list[str]) -> list[Paper] | None:
        """One source's papers in its rank order, or None (with a note) when it failed."""
        try:
            papers = PARSE[src](self.fetch(src, search_url(src, query, n, years)))
        except SourceError as exc:
            notes.append(str(exc))
            return None
        except (ValueError, ET.ParseError) as exc:  # json.JSONDecodeError is a ValueError
            notes.append(f"{src}: unreadable answer ({type(exc).__name__})")
            return None
        return [p for p in papers if p.title]

    def lookup(
        self, ident: str, found: Paper | None = None, skip: tuple[str, ...] = ()
    ) -> tuple[Paper | None, list[str]]:
        """One paper by id: each source in get_urls order (but `skip`, and S2 while its pool is held off) fills what the
        record still lacks, until it has an abstract (authors alone are not worth more calls). `found` is a record
        already in hand."""
        notes: list[str] = []
        for src, url in get_urls(ident):
            if found and found.abstract:
                break
            if src in skip:
                continue
            if src == "s2" and (left := self.bucket.held_off(src, self.keyed(src))) > 0:
                notes.append(f"s2: rate limited for another {left:.0f}s; skipped")
                continue
            try:
                papers = PARSE[src](self.fetch(src, url))
            except SourceError as exc:
                notes.append(str(exc))
                continue
            except (ValueError, ET.ParseError) as exc:
                notes.append(f"{src}: unreadable answer ({type(exc).__name__})")
                continue
            if papers and papers[0].title:
                found = fill(found, papers[0]) if found else papers[0]
        return found, notes

    def lookup_many(self, idents: list[str]) -> tuple[list[Paper | None], list[str]]:
        """Papers for several ids, in order (None where none was found, with a note). Two or more DOIs or W-ids go to
        OpenAlex in OR-filter batches; each id still incomplete then goes through lookup() without OpenAlex."""
        for ident in idents:
            get_urls(ident)  # a bad id fails before any call
        notes: list[str] = []
        keys = {i: openalex_key(i) for i in idents}
        batched = {k for k in keys.values() if k} if len(set(filter(None, keys.values()))) > 1 else set()
        found: dict[object, Paper] = {}
        for name in ("doi", "openalex"):
            values = sorted(v for f, v in batched if f == name)
            for i in range(0, len(values), OA_BATCH):
                try:
                    papers = parse_openalex(self.fetch("openalex", batch_url(name, values[i : i + OA_BATCH])))
                except SourceError as exc:
                    notes.append(str(exc))
                    continue
                except ValueError as exc:
                    notes.append(f"openalex: unreadable answer ({type(exc).__name__})")
                    continue
                for p in papers:
                    found[(name, p.ids["doi"].lower() if name == "doi" else p.ids["openalex"].upper())] = p
        done: dict[object, Paper | None] = {}  # one lookup per paper, however often its id repeats
        for ident in idents:
            if (k := keys[ident] or ident) not in done:
                # a failed batch is not retried per id either: OpenAlex is limited or down
                skip = ("openalex",) if keys[ident] in batched else ()
                done[k], more = self.lookup(ident, found.get(keys[ident]), skip)
                notes += more + ([] if done[k] else [f"not found: {ident}"])
        return [done[keys[i] or i] for i in idents], notes

    def chase(self, ident: str, direction: str, n: int = DEFAULT_N, years: str = "") -> tuple[list[Paper], list[str]]:
        """(the works `ident` cites (`refs`) or that cite it (`cited-by`), most cited first, at most n; notes): a DOI or
        arXiv id costs one more OpenAlex call (shared with `get`'s cache) to find its W-id. A failure is a note."""
        n = max(1, min(n, MAX_N))
        target = chase_target(ident)
        chase_url(direction, "W0", n, years)  # a bad direction or --years fails before any call
        try:
            if not target.startswith("W"):
                (url,) = [u for src, u in get_urls(target) if src == "openalex"]
                works = parse_openalex(self.fetch("openalex", url))
                if not works or not works[0].ids.get("openalex"):
                    return [], [f"openalex: no work for {ident}"]
                target = works[0].ids["openalex"]
            body = self.fetch("openalex", chase_url(direction, target, n, years))
            papers = [p for p in parse_openalex(body) if p.title]
            count = (json.loads(body).get("meta") or {}).get("count", len(papers))
        except SourceError as exc:
            return [], [str(exc)]
        except ValueError as exc:
            return [], [f"openalex: unreadable answer ({type(exc).__name__})"]
        if not papers and direction == "refs" and count == 0:  # OpenAlex often has no reference list for a preprint
            return [], [
                f"OpenAlex lists no references for {target} (common for arXiv preprints); "
                "try the published version's DOI or the arxiv MCP"
            ]
        if not papers:
            return [], []
        return papers, [f"{len(papers)} of {count} {CHASE[direction][1]} of {target}, most cited first"]

    def full_text(self, ident: str) -> tuple[fulltext.FullText | None, str]:
        """(the paper's full text as sections, or None and why there is none) for an arXiv id (one pinned to a version,
        `<id>v3`, reads that version's copy and caches it apart: #701), a DOI, or a W-id or S2 id (whose record without
        either is matched by exact title to an OpenAlex work with one, #706): arXiv's HTML, else its PDF; for another DOI
        Europe PMC's PMC copy (JATS XML), the open-access link `get` prints, then the other locators' copies
        (_candidates); a short landing page's meta tags are followed once (oa.read_copy). The parsed text, and a
        definite 'none' (no open-access copy, 404, 403), is cached CACHE_DAYS beside the responses, apart for each set
        of locator keys (a 'none' found without one, or by an older oa.READER, is asked again). Raises SourceError when
        the answer was transient (retry later)."""
        key = (ax[0] if (ax := arxiv_parts(ident)) else _arxiv_from_doi(ident)) or ident.lower()
        key += "".join(f"|{name}" for name in (oa.CONTACT_ENV, oa.CORE_KEY_ENV) if self.env.get(name))
        path = self.dir / "fulltext" / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")
        with contextlib.suppress(FileNotFoundError, json.JSONDecodeError, KeyError):
            rec = json.loads(path.read_text())
            if self.clock() - rec["t"] < CACHE_DAYS * 86400 and rec.get("reader", oa.READER) == oa.READER:
                return fulltext.from_record(rec), rec.get("none", "")
        ft, why = self._read_full_text(ident)
        path.parent.mkdir(parents=True, exist_ok=True)
        rec = (
            {"t": self.clock(), "none": why, "reader": oa.READER}
            if ft is None
            else {"t": self.clock(), "format": fulltext.FORMAT, **dataclasses.asdict(ft)}
        )
        netsafe.atomic_write(path, json.dumps(rec))
        return ft, why

    def _read_full_text(self, ident: str) -> tuple[fulltext.FullText | None, str]:
        m = arxiv_parts(ident)
        ax, oa_link, tried = m[0] if m else _arxiv_from_doi(ident), "", []
        doi = (d.group(1) if (d := DOI_ID.match(ident.strip())) else "") if not m else ""
        transient: list[str] = []
        if not ax:
            paper, notes = self.lookup(ident)
            if paper is None and any(re.search(TRANSIENT, n) for n in notes):
                raise SourceError(f"no record for {ident} ({'; '.join(notes)})")
            if paper is None:  # every source answered and none knows it: definite
                return None, f"no record for {ident}"
            if not (doi or paper.ids.get("doi") or paper.ids.get("arxiv")) and paper.title:
                paper = self._by_title(paper, transient)
            ax, oa_link, doi = paper.ids.get("arxiv", ""), paper.oa_url, doi or paper.ids.get("doi", "")
        urls = [("arxiv", f"https://arxiv.org/html/{ax}"), ("arxiv", f"https://arxiv.org/pdf/{ax}")] if ax else []
        if not ax and oa_link:
            urls.append(oa.text_source(oa_link))
        seen: set[str] = set()
        for copy in self._candidates(urls, "" if ax else doi, transient):
            links = [copy]
            for _ in range(2):  # the copy, then once the copies its landing page's meta tags name
                found: list[oa.Copy] = []
                for src, url, text in links:
                    if url not in seen:
                        seen.add(url)
                        ft, why, more = oa.read_copy(self._fetch_bytes, src, url, text, self._refused)
                        if ft:
                            return ft, ""
                        tried.append(why)
                        found += more
                links = found
        if transient:  # a locator that may know a copy did not answer: retry later rather than cache 'none'
            raise SourceError("; ".join(tried + transient))
        return None, "; ".join(tried) or "no open-access copy"

    def _refused(self, url: str) -> str | None:
        """Why netsafe refuses `url`, but not for a name that resolves to nothing: it may resolve later, so it goes on
        to the fetch, which refuses it too (status 0) and _fetch_bytes counts as transient: no 'none' is cached."""
        why = netsafe.refused(url, self.resolve)
        return None if why == netsafe.NO_ADDRESS else why

    def _by_title(self, paper: Paper, transient: list[str]) -> Paper:
        """`paper` filled from an OpenAlex work of exactly its title that has a DOI or an arXiv id, when one exists."""
        try:
            works = parse_openalex(self.fetch("openalex", oa.title_url(paper.title, OA_GET_SELECT)))
        except SourceError as exc:  # 'not found' or another 4xx: no such work, so no copy to find by title
            if re.search(TRANSIENT, str(exc)):
                transient.append(str(exc))
            return paper
        except ValueError as exc:
            transient.append(f"openalex: unreadable answer ({type(exc).__name__})")
            return paper
        match = next((w for w in works if _same_title(w, paper) and (w.ids["doi"] or w.ids["arxiv"])), None)
        return fill(paper, match) if match else paper

    def _candidates(
        self, urls: list[tuple[str, str]], doi: str, transient: list[str]
    ) -> Iterator[tuple[str, str, str]]:
        """(bucket, URL, text already in hand or '') to try in turn, each open-access locator asked only once the ones
        before it gave no full text: for a DOI Europe PMC's PMC copy (PubMed's open full texts, JATS XML, so before a
        PDF link, #706), then `urls`, then Unpaywall's locations (only with a contact email) and CORE's repository
        copies. A locator that failed transiently is named in `transient`; one that answered 'not found' or another
        4xx is skipped quietly."""
        epmc = search_url("europepmc", f'DOI:"{doi}"', 1)
        locs = oa.locators(doi, self.env, epmc, lambda b: [p.oa_url for p in parse_europepmc(b) if p.oa_url])
        locators = locs if doi else []
        for src, url, parse in [*locators[:1], *((s, u, None) for s, u in urls), *locators[1:]]:
            if parse is None:
                yield src, url, ""
                continue
            try:
                copies = parse(self.fetch(src, url))
            except SourceError as exc:
                if re.search(TRANSIENT, str(exc)):
                    transient.append(str(exc))
                continue
            except (ValueError, AttributeError, TypeError) as exc:
                transient.append(f"{src}: unreadable answer ({type(exc).__name__})")
                continue
            yield from copies

    def _fetch_bytes(self, src: str, url: str) -> tuple[int, bytes]:
        """(status, body) of a definite answer, through the shared bucket; a transient one twice raises SourceError."""
        status = 0
        for attempt in range(2):
            self.bucket.acquire(src)
            status, headers, body = self.get_bytes(url, {})
            if not (status == 0 or status == 429 or status >= 500):
                return status, body
            if attempt == 0:
                self.sleep(backoff.wait(0, backoff.hinted(headers, self.clock()), self.rng, cap=MAX_WAIT))
        raise SourceError(f"{url}: {'HTTP ' + str(status) if status else 'unreachable'} after 2 tries")


def _merge(merged: dict[str, Paper], p: Paper) -> None:
    """Same paper from two sources: keep one record with the union of ids, the higher citation count, any abstract."""
    k = p.key()
    alt = next((key for key, q in merged.items() if q.key() == k or _same_title(q, p)), None)
    if alt is None:
        merged[k] = p
        return
    fill(merged[alt], p)


def fill(q: Paper, p: Paper) -> Paper:
    """Merge p into q: the union of ids, the higher citation count, and each field q lacks taken from p."""
    q.ids = {**{a: b for a, b in p.ids.items() if b}, **{a: b for a, b in q.ids.items() if b}}
    q.cites = max(q.cites or 0, p.cites or 0) if q.cites is not None or p.cites is not None else None
    q.abstract = q.abstract or p.abstract
    q.venue = q.venue or p.venue
    q.year = q.year or p.year
    q.authors = q.authors or p.authors
    q.oa_url = q.oa_url or p.oa_url
    return q


def _same_title(a: Paper, b: Paper) -> bool:
    ta, tb = (re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", x.title).lower()) for x in (a, b))
    return bool(ta) and ta == tb and (a.year is None or b.year is None or abs(a.year - b.year) <= 1)


def client(settings: Callable[[], config.Config] = config.get) -> Client:
    env, problem = with_secrets(dict(os.environ))
    if problem:
        print(f"dev lit: {problem}", file=sys.stderr)
    if not env.get(oa.CONTACT_ENV) and (email := oa.contact_email(settings)):
        env[oa.CONTACT_ENV] = email
    return Client(state_dir("lit"), env=env, rate_dir=user_state_dir("lit"))


def cached_full_texts(lit_dir: Path) -> list[fulltext.FullText]:
    """Every full text `Client.full_text` has cached under `lit_dir` (the client's dir), whatever its age, for
    `dev research search`: a cached 'none' or an unreadable record is skipped."""
    found = []
    for path in sorted((lit_dir / "fulltext").glob("*.json")):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            if ft := fulltext.from_record(json.loads(path.read_text(encoding="utf-8"))):
                found.append(ft)
    return found


def read(c: Client, ident: str, section: str = "") -> tuple[int, str]:
    """`dev lit read`: (exit code, text): the paper's outline, or the one section `section` locates."""
    ft, why = c.full_text(ident)
    if ft is None:
        unasked = [name for name in (oa.CONTACT_ENV, oa.CORE_KEY_ENV) if not c.env.get(name)]
        hint = f"\n{', '.join(unasked)} missing, so fewer open-access copies were asked: {WHO_SETS}" if unasked else ""
        return 1, f"no full text for {ident}: {why}{hint}"
    if not section:
        return 0, ft.outline()
    found = ft.locate(section)
    return (0, found[1]) if found else (1, f"{section!r} is not in the outline:\n{ft.outline()}")


def render(papers: list[Paper], notes: list[str], snippet: int = SNIPPET) -> str:
    lines = [p.line(snippet) for p in papers] or ["no results"]
    lines += [f"note: {n}" for n in notes]
    return "\n".join(lines)


def render_full(papers: list[Paper], notes: list[str], snippet: int | None = None) -> str:
    """`dev lit get`: each paper's full record (Paper.full)."""
    lines = [p.full(snippet) for p in papers] or ["no results"]
    lines += [f"note: {n}" for n in notes]
    return "\n".join(lines)


PROBE = "memory"  # the query `status` searches for; any common word answers on every source


@dataclass
class Health:
    source: str
    ok: bool
    detail: str  # "ok" or why not (a cooldown, an HTTP status, unreachable), then "(key)" or "(no key: shared pool)"


def down(health: list[Health]) -> list[str]:
    """The default sources that are down."""
    return [h.source for h in health if not h.ok and h.source in DEFAULT_SOURCES]


def degraded(health: list[Health]) -> bool:
    """No default source answers: discovery leans on them, and the fallbacks alone are weaker (#8). One working
    major index is enough (#23)."""
    defaults = [h for h in health if h.source in DEFAULT_SOURCES]
    return bool(defaults) and not any(h.ok for h in defaults)


def discovery(health: list[Health]) -> str:
    """The verdict after `discovery:`: DEGRADED, OK, partial or OK, naming the sources down and those that answered."""
    answered = ", ".join(h.source + (" (cached)" if h.detail == "cached" else "") for h in health if h.ok) or "none"
    if degraded(health):
        return f"DEGRADED ({', '.join(down(health))} down; {answered} answered): do not start a research round; wait and re-run"
    if not any(h.ok for h in health):  # only an explicit --source list without a default source gets here
        return f"no answer ({', '.join(h.source for h in health)} down)"
    if bad := down(health):
        return f"OK, partial ({', '.join(bad)} down; {answered} answered)"
    return f"OK ({answered} answered)"


def render_status(health: list[Health], env: dict[str, str] | None = None) -> str:
    lines = [f"{h.source:<10} {'ok  ' if h.ok else 'DOWN'}  {h.detail}" for h in health]
    return "\n".join([*lines, *([keys_line(env)] if env is not None else []), "discovery: " + discovery(health)])


def coverage_line(health: list[Health], now: float) -> str:
    """`dev lit search`'s first line, dated so a researcher copies it into the note's `Search coverage:` (#266)."""
    return f"discovery {time.strftime('%Y-%m-%d', time.gmtime(now))}: {discovery(health)}"


def plan(spec: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """--source to (sources, fallback): 'auto' (or empty) is DEFAULT_SOURCES, then FALLBACK_SOURCES until n papers;
    an explicit list or 'all' asks exactly those."""
    if spec.strip() in ("", "auto"):
        return DEFAULT_SOURCES, FALLBACK_SOURCES
    return parse_sources(spec), ()


def parse_sources(spec: str) -> tuple[str, ...]:
    if spec == "all":
        return SOURCES
    out = tuple(s.strip() for s in spec.split(",") if s.strip())
    if bad := [s for s in out if s not in RATES]:
        raise ValueError(f"unknown source(s) {', '.join(bad)}; use {', '.join(SOURCES)}, all or auto")
    return out or DEFAULT_SOURCES
