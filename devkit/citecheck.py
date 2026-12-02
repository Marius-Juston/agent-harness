"""Verify the sources a research note cites (`uv run dev cite-check <note>...`).

A model can produce a fluent citation to a paper that does not exist, or a real arXiv id under the wrong title.
This resolves every link and, where an authoritative record exists, compares the cited title with it:

- arXiv ids (abs/, html/, pdf/, e-print/ links; an old id such as math-ph/0609050 too, #850): one batched query to
  the arXiv API; link text that looks like a title must match the record's title. The entry names the latest version, so a link pinned to an older one is a note, a version
  past it a problem, and a SOURCED claim's link that pins none a note (#701).
- DOIs (doi.org links): the Crossref record, else DataCite's (same title comparison), else the doi.org handle.
  A Crossref record whose `updated-by` lists a retraction, withdrawal or removal (from the publisher or from
  Retraction Watch) is a problem naming the notice; an expression of concern or a partial retraction is a note.
- GitHub repositories: the API record (exists, archived?).
- Any other http(s) link: answers with a status below 400.

Results are cached per URL in the shared git dir for CACHE_DAYS, so re-checks and other worktrees cost nothing. Only
definite answers are cached: a timeout, 5xx or 429 is retried once in the run (full jitter, or the server's
Retry-After, through devkit.backoff) and again next run; a 429 or 5xx that outlives the retry is a note naming the
source, no answer at all a problem (#818). A 401/403 (paywall, bot wall) proves nothing
about the page, so it is reported as unverified, never as ok.

Then each SOURCED claim resting on a paper (an arXiv or DOI link, or a direct PDF link whose citation names neither,
#857: a proceedings file, an author's copy, an NSF PAR copy, read by dev lit as that copy; a PDF tagged `not-a-paper`,
a licence or terms, is checked as a docs page is) must quote it verbatim with a locator, and the quote must be in that
section of the paper's full text (check_quotes, #512), the pinned version's when an arXiv link pins one (#701), and
so must each other quote of the sentence its citation closes or of the citation (#781); a note line per file counts
its abstract-only claims, and its `read-from-plot` ones (a value read off a rendered page's figure: the value has no
text to check, a quote beside it is checked, #700). A quote located at a table, equation or
algorithm is held to that environment's cells in the arXiv e-print's LaTeX, column by column, when the paper has one (devkit.eprint, #699).
Each such claim also records one search for contrary findings or failed replications on an `against:` line (#592). A
SOURCED quote on a docs or web page is checked against the page's raw HTML, not a model's extract of it (check_pages,
#703); a github.com file view against the raw file (#817). An arXiv or DOI link in body text whose citation carries no label, in a sentence holding a number, is a claim
no rule above sees: it is reported too (unlabelled, #725). A claim citing fields of a per-paper extraction card
(`card [e1, lim1](papers/<paper>.toml)` in its citation) needs no quote of its own: the card's quotes are checked in
the paper instead, and the claim's numbers against the fields it cites (check_cards, devkit.cards, #728). Read
receipts, the paper reads a hook logged on the branch, add notes only: a quote on a paper `dev lit` cannot fetch
against the text a read served, and a claim at a section no read served (devkit.receipts, #729).
"""

import concurrent.futures
import contextlib
import dataclasses
import difflib
import fcntl
import functools
import hashlib
import itertools
import json
import os
import random
import re
import sys
import time
import typing
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Collection, Iterable, Iterator
from pathlib import Path

from devkit import backoff, cards, config, diffparse, fulltext, lit, netsafe, oa, printed, receipts
from devkit.arxivid import ARXIV, BARE_ARXIV, arxiv_canon, arxiv_link
from devkit.citeplace import PLOT, UNTOUCHED, LatexSource, TextSource, _route, check_quotes
from devkit.citeplace import _judge as _judge  # litfind's quote check
from devkit.paths import root, state_dir

CACHE_DAYS = 14
UA = "agent-harness-devkit-citecheck/0.1 (research verification; mailto:noreply@example.invalid)"
LINK = re.compile(r"\[([^\]]+)\]\((https?://(?:[^()\s]|\([^()\s]*\))+)\)")  # a DOI may hold "(83)"
BARE = re.compile(r"(?<![(\[])\bhttps?://(?:[^\s()<>\]`'\"]|\([^\s()]*\))+")
CODE = re.compile(r"(```|~~~).*?\1|`[^`\n]*`", re.S)
FENCE = re.compile(r"(```|~~~).*?\1", re.S)
DOI = re.compile(r"doi\.org/(10\.\d{4,9}/[^\s?#]+)")
GITHUB = re.compile(r"^https?://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
BLOB = re.compile(r"^https?://github\.com/([\w.-]+)/([\w.-]+)/blob/([^?#]+)")  # a file view: its text is in JSON
FLAKY = ("eur-lex.europa.eu", "federalregister.gov")  # answer 404/202 to CI runners for pages that exist
TITLE_MIN_WORDS = 4
MATCH_FLOOR = 0.55
# Crossmark update types (https://www.crossref.org/documentation/crossmark/participating-in-crossmark/)
RETRACTED = ("retraction", "withdrawal", "removal")
CONCERN = ("expression_of_concern", "partial_retraction")


def _get(url: str, timeout: int = 20) -> tuple[int, dict[str, str], str]:
    return netsafe.http_get(url, ua=UA, timeout=timeout, cap=400_000, opener=netsafe.OPENER)


TRIES = 2  # one retry of a transient answer; the next run retries again
MAX_WAIT = 30.0  # seconds: a longer Retry-After leaves the link unchecked for this run instead of stalling it
SLEEP: Callable[[float], None] = time.sleep
RNG = random.Random()  # noqa: S311 - retry jitter, not a secret


def _fetch(url: str, timeout: int = 20, also: tuple[int, ...] = ()) -> tuple[int, str]:
    """(status, body) of `url`, retried through devkit.backoff while the answer is transient (or in `also`)."""

    def hint(res: tuple[int, dict[str, str], str]) -> float | None:
        status, headers, body = res
        retry = (transient(status) and not _tls(status, body)) or status in also
        return backoff.hinted(headers, time.time()) if retry else None

    status, _, body = backoff.retry(
        lambda: _get(url, timeout), hint, tries=TRIES, sleep=SLEEP, rng=RNG, max_wait=MAX_WAIT
    )
    return status, body


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower())


def similar(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def looks_like_title(text: str) -> bool:
    return len(text.split()) >= TITLE_MIN_WORDS and not text.lower().startswith(("http", "arxiv", "doi"))


def arxiv_entries(ids: list[str]) -> dict[str, tuple[str, int]]:
    """id -> (title, latest version) for ids that exist (one API call per 50 ids, as the arXiv API terms ask). An
    entry's id is its latest version's abs URL, so the version costs no call of its own (#701)."""
    found: dict[str, tuple[str, int]] = {}
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for i in range(0, len(ids), 50):
        chunk = ids[i : i + 50]
        status, body = _fetch(
            "https://export.arxiv.org/api/query?max_results=50&id_list=" + ",".join(chunk), timeout=40
        )
        if status != 200:
            raise RuntimeError(f"arXiv API answered {status or body}")
        for entry in netsafe.parse_xml(body).findall("a:entry", ns):
            # the entry's id is its abs URL, whose path an old id's archive is part of (math-ph/0609050v2, #850)
            m = re.fullmatch(r"(.+?)(?:v(\d+))?", (entry.findtext("a:id", "", ns) or "").rpartition("/abs/")[2])
            eid, version = (m.group(1), m.group(2) or "") if m else ("", "")
            title = " ".join((entry.findtext("a:title", "", ns) or "").split())
            if eid and title and title.lower() != "error":
                found[eid] = (title, int(version) if version.isdigit() else 0)
        if i + 50 < len(ids):
            time.sleep(3)
    return found


def _stale(rec: dict, now: float, pinned: int = 0) -> bool:
    """An arXiv record to ask for again: older than CACHE_DAYS, cached before #701 without the latest version, or
    naming a latest version below the highest one a link pins (`pinned`): a version released since it was cached."""
    old = "version" not in rec or now - rec.get("t", 0) > CACHE_DAYS * 86400
    return old or (bool(rec.get("title")) and rec["version"] < pinned)


def in_ci() -> bool:
    """Whether CI is set to a truthy value (true, 1 or yes, any case; GitHub Actions sets CI=true): CI=false, 0, no or
    empty keeps cite-check strict (#873)."""
    return os.environ.get("CI", "").strip().lower() in {"true", "1", "yes"}


def arxiv_outage(why: str, ids: list[str], cache: dict) -> str:
    """What to say when the arXiv API did not answer for `ids`: an id with a record in the cite cache (its title, or
    that it does not exist) is still checked against that record; each id without one is named as unchecked, so an
    outage under CI is never a silent pass (#929)."""
    unchecked = [i for i in ids if f"arxiv:{i}" not in cache]
    said = (
        f"arXiv API unreachable ({why}): {len(ids) - len(unchecked)} of {len(ids)} ids checked against the cite cache"
    )
    return f"{said}; unchecked: {', '.join(unchecked)}" if unchecked else said


UNPINNED = (
    "the arXiv link pins no version, so the quote is checked against whatever arXiv serves now and a revision can "
    "change or withdraw it (#701): link the version you read; the latest is"
)
UNPINNED_COUNT = "on an unversioned arXiv link (untouched lines)"


def _version(aid: str, pin: int, latest: int) -> tuple[bool, str] | None:
    """(whether it is a problem, what to say) for an arXiv link to `aid` pinned to a version other than the `latest`
    the arXiv API names, else None: an older version is a note, one past the latest a problem (#701)."""
    if not pin or not latest or pin == latest:
        return None
    if pin > latest:
        return True, f"arXiv id {aid} has no v{pin} (the latest is v{latest})"
    return False, (
        f"v{pin} is pinned, but arXiv has v{latest}: a revision can change or withdraw what v{pin} says, so check the "
        f"claim against v{latest} (`uv run dev lit read {aid}v{latest}`), then pin it"
    )


def _check_one(url: str) -> dict:
    """One check; a transient answer (timeout, 5xx, 429, GitHub's 403 rate limit) is retried by _fetch."""
    if m := DOI.search(url):
        return {**_check_doi(urllib.parse.quote(urllib.parse.unquote(m.group(1)))), "updates_checked": True}
    if m := GITHUB.match(url):
        status, body = _fetch(f"https://api.github.com/repos/{m.group(1)}/{m.group(2)}", also=(403,))
        if status == 200:
            data = json.loads(body)
            return {"ok": True, "title": data.get("full_name", ""), "note": "ARCHIVED" if data.get("archived") else ""}
        if status in (403, 429):  # GitHub's rate limit, not an answer about the repository
            return {**_unreached("GitHub API", status, body), "why": f"GitHub rate limit ({status}): unchecked"}
        if transient(status):
            return _unreached("GitHub API", status, body)
        return {"ok": False, "why": f"GitHub repo not found ({status})"}
    flaky = (urllib.parse.urlsplit(url).hostname or "").endswith(FLAKY)
    try:
        status, body = _fetch(url, also=(404, 202) if flaky else ())
    except netsafe.Forbidden as exc:  # never contacted (#857): a note, not a dead link
        return {"ok": False, "unverified": True, "why": f"not checked: {exc}"}
    if _tls(status, body):  # reachable, broken chain: never retried, never retried insecurely
        return {"ok": False, "unverified": True, "why": "unverified (TLS): the certificate chain does not verify"}
    if flaky and status in (404, 202):
        return {"ok": False, "unverified": True, "transient": True, "why": f"HTTP {status}: unverified (flaky host)"}
    if status in (401, 403, 999):  # paywalls and bot walls: the page may or may not exist
        return {"ok": False, "unverified": True, "why": f"HTTP {status}: unverified (cite a DOI or an open copy)"}
    if transient(status):
        return _unreached("HTTP", status, body)
    if status < 400:
        return {"ok": True}
    return {"ok": False, "why": f"HTTP {status}"}


def _check_doi(doi: str) -> dict:
    """Crossref, then DataCite (Zenodo, figshare, ...), then the doi.org handle server (mEDRA, JaLC, ...), which
    proves the DOI exists but gives no title. Missing only when all three say so."""
    status, body = _fetch(f"https://api.crossref.org/works/{doi}")
    if status == 200:
        msg = json.loads(body)["message"]
        return {"ok": True, "title": (msg.get("title") or [""])[0], **_updates(msg.get("updated-by") or [])}
    if transient(status):
        return _unreached("Crossref", status, body)
    status, body = _fetch(f"https://api.datacite.org/dois/{doi}")
    if status == 200:
        titles = json.loads(body)["data"]["attributes"].get("titles") or [{}]
        return {"ok": True, "title": titles[0].get("title", "")}
    if transient(status):
        return _unreached("DataCite", status, body)
    status, body = _fetch(f"https://doi.org/api/handles/{doi}")
    if status == 200:
        return {"ok": True}
    if transient(status):
        return _unreached("doi.org", status, body)
    return {"ok": False, "why": f"DOI not found at Crossref, DataCite or doi.org ({status})"}


def _unreached(source: str, status: int, body: str) -> dict:
    """A transient result that outlived its retry. A server's answer (429, 5xx) shows the host is there, so it is a
    note naming the source whatever the mode (#818); no answer at all (a timeout, an unknown or refused host) is a
    problem unless lenient, since a made-up host gives none."""
    why = f"{source} {status or body[:80]}: not reachable now"
    return {"ok": False, "transient": True, "answered": status != 0, "why": why}


def _updates(updated_by: list[dict]) -> dict:
    """`retracted` (a problem) or `note` from a Crossref `updated-by` list, naming the notice and the data source."""
    for kinds, key in ((RETRACTED, "retracted"), (CONCERN, "note")):
        for u in updated_by:
            if u.get("type") in kinds:
                notice = f"https://doi.org/{u['DOI']}" if u.get("DOI") else "no notice DOI"
                what = f"{u['type'].replace('_', ' ')} notice {notice} (source: {u.get('source', 'publisher')})"
                return {key: f"RETRACTED: {what}" if key == "retracted" else what}
    return {}


def _tls(status: int, body: str) -> bool:
    """The certificate did not verify: an answer about the server's TLS setup, not a transient outage."""
    return status == 0 and "CERTIFICATE_VERIFY_FAILED" in body


def transient(status: int) -> bool:
    """No answer (timeout, DNS, reset), a server error or a rate limit: worth retrying, never worth caching."""
    return status == 0 or status == 429 or status >= 500


@contextlib.contextmanager
def _locked(path: Path):
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


STALE_NOTES = ("content unverified", "rate limit: unchecked")  # older versions cached these as ok; re-check them


def _read_cache(path: Path) -> dict:
    try:
        cache = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return {
        k: v
        for k, v in cache.items()
        if not any(s in str(v.get("note", "")) for s in STALE_NOTES)
        and not (DOI.search(k) and not v.get("updates_checked"))  # cached before retractions were read
    }


def _expired(url: str, rec: dict, now: float) -> bool:
    """Whether a link is checked again: its record is older than CACHE_DAYS, or is a failure from before its host
    joined netsafe.NO_AUTOMATED (#934). A DOI link there keeps its good Crossref record."""
    if now - rec.get("t", 0) > CACHE_DAYS * 86400:
        return True
    return not rec.get("ok") and not rec.get("unverified") and netsafe.forbidden(url) is not None


def save_cache(path: Path, new: dict) -> None:
    """Merge `new` into the cache file under a lock and replace the file atomically: a parallel reader sees the old
    file or the new one, never half of one, and parallel writers keep each other's entries."""
    with _locked(path):
        netsafe.atomic_write(path, json.dumps(_read_cache(path) | new))


def changed_lines(diff: str, untracked: list[Path], root: Path, paths: list[Path]) -> dict[Path, set[int]]:
    """{each of `paths`: its added or changed line numbers} from a `git diff -U0` run in `root`; every line of an
    untracked note (a new note is all new)."""
    added: dict[Path, set[int]] = {}
    for f in diffparse.parse(diff):
        if f.new:
            added.setdefault((root / f.new).resolve(), set()).update(x.number for x in f.added)
    new = {p.resolve() for p in untracked}
    out = {}
    for p in paths:
        r = p.resolve()
        out[p] = set(range(1, len(p.read_text(encoding="utf-8").splitlines()) + 1)) if r in new else added.get(r, set())
    return out


def check_notes(
    paths: list[Path],
    offline_ok: bool = False,
    texts: "TextSource | None" = None,
    changed: "dict[Path, set[int]] | None" = None,
    sources: "LatexSource | None" = None,
    pages: "PageSource | None" = None,
    papers: Path | None = None,
    cards_changed: Collection[Path] = (),
    log: receipts.Log | None = None,
) -> tuple[int, list[str], list[str]]:
    """(links checked, problems, notes) for the given markdown files, then each SOURCED paper claim's quote against
    the full text from `texts` (default: dev lit's cached reader), and a claim at a table, equation or algorithm
    against the LaTeX source from `sources` (default: the e-print when `texts` is the default, else none), and each
    SOURCED quote on a docs or web page against the page from `pages` (default: page_text when `texts` is the default,
    else none; #703). Under CI
    or offline_ok, a link, full text or the arXiv API (#929) that stayed unreachable after its retry is a note, so one rate-limited site
    cannot fail the run; a link's 429 or 5xx is a note in any mode (#818). The quote rules are strict only for claims on the lines in `changed` (path -> line numbers
    the branch added or changed); a claim on an untouched line gets notes, so editing one line of an old note does
    not fail its old claims. None: all strict. `log`: the branch's read receipts, notes only (default: this branch's log
    when `texts` is the default, outside CI; devkit.receipts, #729)."""
    lenient = offline_ok or in_ci()
    cache_file = state_dir() / "cite-cache.json"
    cache = _read_cache(cache_file)
    new: dict[str, dict] = {}
    now = time.time()
    cites: list[tuple[Path, str, str]] = []
    for p in paths:
        text = CODE.sub("", p.read_text(encoding="utf-8"))  # code spans hold endpoints and examples, not citations
        found = LINK.findall(text)
        cites += [(p, label, url.rstrip(".,;")) for label, url in found]
        linked = {u for _, u in found}
        cites += [(p, "", u.rstrip(".,;")) for u in BARE.findall(text) if u not in linked]
        linked_ids = {ax[0] for u in linked if (ax := arxiv_link(u))}
        cites += [
            (p, "", f"https://arxiv.org/abs/{i}")
            for i in sorted({arxiv_canon(i) for i in BARE_ARXIV.findall(LINK.sub("", text))})
            if i not in linked_ids
        ]
    problems, notes = [], []
    links = [ax for _, _, u in cites if (ax := arxiv_link(u))]
    ids = sorted({aid for aid, _ in links})
    pins: dict[str, int] = {}  # id -> the highest version a link pins
    for aid, pin in links:
        pins[aid] = max(pins.get(aid, 0), pin)
    fresh_ids = [i for i in ids if _stale(cache.get(f"arxiv:{i}", {}), now, pins.get(i, 0))]
    if fresh_ids:
        try:
            entries = arxiv_entries(fresh_ids)
            for i in fresh_ids:
                title, version = entries.get(i, (None, 0))
                new[f"arxiv:{i}"] = {"t": now, "title": title, "version": version}
        except (RuntimeError, ET.ParseError) as exc:  # a 403, a timeout, a body that is no feed (#929)
            (notes if lenient else problems).append(arxiv_outage(str(exc), fresh_ids, cache))
    urls = sorted({u for _, _, u in cites if not arxiv_link(u)})
    todo = [u for u in urls if _expired(u, cache.get(u, {}), now)]
    fetched: dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for u, res in zip(todo, pool.map(_check_one, todo), strict=True):
            fetched[u] = {"t": now, **res}
            if not res.get("transient"):
                new[u] = fetched[u]
    if new:
        save_cache(cache_file, new)
    cache |= fetched | new
    versioned: set[str] = set()  # each link's version is reported once, however often the note repeats it
    for p, label, url in cites:
        where = f"{p.name}: [{label[:60]}]({url})" if label else f"{p.name}: {url}"
        if ax := arxiv_link(url):
            rec = cache.get(f"arxiv:{ax[0]}")
            if rec is None:
                continue
            if not rec.get("title"):
                problems.append(f"{where}: arXiv id {ax[0]} does not exist")
                continue
            if label and looks_like_title(label) and similar(label, rec["title"]) < MATCH_FLOOR:
                problems.append(f"{where}: link text does not match arXiv title {rec['title']!r}")
            if where not in versioned and (said := _version(*ax, rec.get("version") or 0)):
                versioned.add(where)
                (problems if said[0] else notes).append(f"{where}: {said[1]}")
            continue
        rec = cache.get(url, {})
        if rec.get("unverified") or (rec.get("transient") and (lenient or rec.get("answered"))):
            notes.append(f"{where}: {rec['why']}")
        elif not rec.get("ok", False):
            problems.append(f"{where}: {rec.get('why', 'unchecked')}")
        elif rec.get("retracted"):
            problems.append(f"{where}: {rec['retracted']}")
        elif (
            rec.get("title")
            and label
            and looks_like_title(label)
            and DOI.search(url)
            and similar(label, rec["title"]) < MATCH_FLOOR
        ):
            problems.append(f"{where}: link text does not match the DOI's title {rec['title']!r}")
        elif rec.get("note"):
            notes.append(f"{where}: {rec['note']}")
    found = [c for p in paths for c in claims(p, p.read_text(encoding="utf-8"))]
    on_pages = [c for p in paths for c in claims(p, p.read_text(encoding="utf-8"), pages=True)]

    edited = {p.resolve() for p in cards_changed}

    def strict(c: Claim) -> bool:
        """A claim on a changed line, or citing a changed card: the card is its evidence (#728)."""
        touched = bool(c.card) and (c.path.parent / c.card).resolve() in edited
        return changed is None or touched or bool(c.lines() & changed.get(c.path, set()))

    for p in paths:
        for line, last, url in unlabelled(p, p.read_text(encoding="utf-8")):
            bad = (
                f"{p.name}:{line}: {url}: a paper link beside a number has no label attached to it (a label "
                "leading the sentence or the paragraph does not count): put one in its citation (SOURCED with a quote "
                "and locator, VERIFIED, BELIEVED or ASSUMED), or list the paper under ## Sources (#725)"
            )
            if changed is None or set(range(line, last + 1)) & changed.get(p, set()):
                problems.append(bad)
            else:
                notes.append(f"{bad} {UNTOUCHED}")
        held = {n for c in found if c.path == p and c.card for n in range(c.line, max(c.line, c.last) + 1)}
        for line in stray_cards(p.read_text(encoding="utf-8"), held):
            bad = f"{p.name}:{line}: a card is cited outside a SOURCED paper citation: cite it beside the paper's link"
            (problems if changed is None or line in changed.get(p, set()) else notes).append(bad)

    cited = {(c.path.parent / c.card).resolve() for c in found if c.card}
    for path in sorted(edited - cited):  # a changed card no checked note cites: its schema and check C still run
        card = cards.load(path)
        problems += [f"{path.name}: {x}" for x in card.problems or cards.check_values(card)]

    if (found or on_pages) and texts is None:
        client = lit.client()
        texts, sources = client.full_text, sources or functools.partial(printed.source, client)
        pages = pages or functools.partial(page_text, client)
        log = log or (None if in_ci() else receipts.load({receipts.key(c.ident) for c in found}))
    if on_pages and pages is not None:
        more, said = check_pages(on_pages, pages, lenient, strict)
        problems += more
        notes += said
    if found and texts is not None:
        more, said, counts = check_quotes(found, texts, lenient, strict, sources)
        problems += more
        notes += said
        more, said = check_cards(found, texts, lenient, strict, sources, papers)
        problems += more
        notes += said
        for c in found:
            for bad in filter(None, (document_problem(c), against_problem(c))):
                if strict(c):
                    problems.append(bad)
                else:
                    notes.append(f"{bad} {UNTOUCHED}")
        notes += receipts.notes(found, texts, strict, log) if log else []
        for c in found:  # a claim on a touched line names its unpinned link; the note's count holds the rest
            if (ax := arxiv_link(c.url)) and not ax[1]:
                if strict(c):
                    latest = cache.get(f"arxiv:{ax[0]}", {}).get("version") or "N"
                    notes.append(f"{c.where()}: {UNPINNED} https://arxiv.org/abs/{ax[0]}v{latest}")
                else:
                    n = counts[str(c.path)]
                    n[UNPINNED_COUNT] = n.get(UNPINNED_COUNT, 0) + 1
        for p, n in counts.items():
            notes.append(f"{Path(p).name}: {', '.join(f'{v} {k}' for k, v in n.items())} (SOURCED paper claims)")
    return len(cites), problems, notes


# ---- quotes against the full text (#512) ----
# A SOURCED claim resting on a paper (an arXiv or DOI link) drives a recommendation, so it carries a verbatim quote and
# a locator: `"<quote>" (SOURCED, [Title](url), Author Year, §3.2)`. The quote is checked in the cited section of the
# paper's full text (lit.Client.full_text). The abstract cannot back a numeric, method or limitation claim when the
# full text is reachable; with none reachable, the claim says so with the `abstract-only` tag. A value read off a figure
# (or a PDF-only paper's rendered page, `dev lit read --page`, #700) is in no text: it takes the `read-from-plot` tag,
# its figure and its page, and is counted per note, never as quoted; a quote it carries (a caption) is checked like any
# other. The auditor's re-read of the page is the value's proof.
# A PDF link that is no paper (a licence, a policy, a standard, a site's terms) takes the `not-a-paper` tag (#857): its
# quotes are checked against the PDF's text as a docs page's are (check_pages), with no paper locator or `against:`
# line. A citation that names an arXiv id or a DOI is a paper's, and the tag there is refused.
DOCUMENT = "not-a-paper"
TAGS = ("abstract-only", "single-source", PLOT, DOCUMENT)

# #592: one targeted search for contrary findings or failed replications per claim, its query quoted or in code, then
# its result. It sits on its own line (a list item or a quote too) within the claim's paragraph or list item, or right
# after it; in a table, in a cell of the claim's own row.
AGAINST = re.compile(r"(^[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d+[.)])[ \t]+)?|\|[ \t]*)against:([^|\n]*)", re.M)
AGAINST_SHAPE = re.compile(r"(?:\"[^\"\n]{3,}\"|`[^`\n]{3,}`)\s*(?:→|->)\s*\S")
AGAINST_FORM = 'against: "<query>" → <result>'
LABEL = re.compile(r"\b(VERIFIED|SOURCED|BELIEVED|ASSUMED)\b")
QUOTE = re.compile(r"[\"“]([^\"“”\n]*)[\"”]")  # each pair of marks; a short one ("alpha") is skipped, not straddled
QUOTE_MIN_CHARS = 12
QUOTED = re.compile(r"[\"“][^\"“”\n]*[\"”]")
QUOTE_MIN_WORDS = 3
NUMERIC = re.compile(r"\d")
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
# years, issues, locators, and a bare arXiv id (it names a paper, as the link beside it does)
NOT_A_FINDING = re.compile(rf"{YEAR.pattern}|#\d+|{fulltext.LOCATOR.pattern}|{BARE_ARXIV.pattern}", re.I)
# a sentence's end, on a block whose link texts and quotes are masked; a table row is one claim, its number in another
# cell (#725)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[\"“(*_])")
ANY_LINK = re.compile(r"\[[^\]]+\]\((?:[^()\s]|\([^()\s]*\))+\)")  # a relative link (a script, a note) too
METHOD = re.compile(
    r"\b(method|methods|methodology|we (?:study|studied|use|used|ran|run|train|trained|measure|measured|sample|sampled|collect|"
    r"collected|evaluate|evaluated|compare|compared)|dataset|participants|sample|randomi[sz]ed|controlled|protocol|"
    r"procedure|survey|interviews?|benchmark|ablation)\b",
    re.I,
)
LIMITATION = re.compile(
    r"\b(limitations?|threats? to validity|caveats?|cannot|could not|does not|did not|fails?|failed|only|however|"
    r"bias(?:ed)?|not significant)\b",
    re.I,
)


@dataclasses.dataclass(frozen=True)
class Claim:
    path: Path
    line: int
    url: str
    ident: str  # the arXiv id or DOI
    locator: str
    quote: str
    context: str  # what decides the claim's kind: its quote and its own words
    tags: frozenset[str]
    last: int = 0  # the claim's paragraph or list item ends on this line (0: on `line`)
    against: str | None = None  # what follows `against:` in the claim's paragraph or on the line after it
    against_line: int = 0  # the line it sits on (0: none); an edit there touches the claim
    card: str = ""  # the extraction card its citation links (#728), as written
    fields: tuple[str, ...] = ()  # the card's field ids it cites
    words: str = ""  # with a card: the claim's own words, whose numbers check B holds to the fields
    field: str = ""  # a card field's quote (check_cards): its id, named in place of a line
    of: str | None = None  # a card field's kind of claim, whatever its wording (None: its wording decides)
    more: tuple[str, ...] = ()  # its other quotes (#781), each checked as `quote` is

    def quotes(self) -> tuple[str, ...]:
        return (self.quote, *self.more) if self.quote else ()

    def lines(self) -> set[int]:
        return set(range(self.line, max(self.line, self.last) + 1)) | ({self.against_line} - {0})

    def where(self) -> str:
        return f"{self.path.name}:{self.field or self.line}: {self.url}"

    def kind(self) -> str:
        """'numeric', 'method' or 'limitation' when the claim is one (the abstract cannot back it), else ''."""
        if self.of is not None:
            return self.of
        text = NOT_A_FINDING.sub(" ", self.context)
        for name, rx in (("numeric", NUMERIC), ("method", METHOD), ("limitation", LIMITATION)):
            if rx.search(text):
                return name
        return ""

    def abstract(self) -> bool:
        return self.locator.lower() == "abstract" or "abstract-only" in self.tags


def _blocks(text: str) -> list[tuple[int, int, str]]:
    """(first line number, last line number, text) of each paragraph, list item or table row."""
    out: list[tuple[int, list[str]]] = []
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            out.append((i + 1, []))
        elif re.match(r"\s*(?:[-*+]|\d+[.)])\s|\s*\|", line) or not out:
            out.append((i, [line]))
        else:
            out[-1][1].append(line)
    return [(n, n + len(lines) - 1, " ".join(lines)) for n, lines in out if lines]


def _mask(block: str) -> str:
    """`block` with each link's text replaced by as many L's, so a DOI's own parentheses or ';' do not count."""
    return LINK.sub(lambda m: "L" * len(m.group(0)), block)


def _groups(masked: str) -> list[tuple[int, int]]:
    """Outermost parenthesised spans."""
    spans, depth, start = [], 0, 0
    for i, ch in enumerate(masked):
        if ch == "(":
            start = i if depth == 0 else start
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth == 0:
                spans.append((start, i + 1))
    return spans


def _segment(masked: str, group: tuple[int, int], at: int, starts: list[int] | None = None) -> tuple[int, int]:
    """The ';'-separated part of a parenthesised group that holds position `at`: one source's label and locator. With
    `starts` (where the block's links start), a part runs on through the parts after it that hold no link: one with no
    label up to the first with a label, '([T](url), Table 2; SOURCED)' puts the label after a ';' (#725); one with a
    label up to the next label, '(SOURCED, [T](url), §3, "q1"; "q2")' holds a second quote after a ';' (#781)."""
    depth, cuts = 0, [group[0]]
    for i in range(group[0] + 1, group[1] - 1):
        depth += {"(": 1, ")": -1}.get(masked[i], 0)
        if masked[i] == ";" and depth == 0:
            cuts.append(i)
    cuts.append(group[1] - 1)
    parts = list(itertools.pairwise(cuts))
    k = next(i for i, (a, b) in enumerate(parts) if a < at < b)  # `at` is inside the group and no ';'
    end, labelled = parts[k][1], LABEL.search(masked, *parts[k])
    for a, b in parts[k + 1 :] if starts is not None else []:
        if any(a < x < b for x in starts) or (labelled and LABEL.search(masked, a, b)):
            break
        end = b
        if LABEL.search(masked, a, b):
            break
    return parts[k][0] + 1, end


def _blank(m: re.Match) -> str:
    """Code removed without moving the line numbers after it; an inline span becomes an ellipsis, so a quote holding
    code reads as elided there ("The … type counts"), never as words run together."""
    return "\n" * n if (n := m.group(0).count("\n")) else "…"


CITATION_MARKS = set('()[];"“”')  # code holding one would move a citation's groups, segments or quotes: elided


def _code_text(m: re.Match) -> str:
    """A fence blanked as in _blank; an inline span's text kept without its backticks, for a page quote: a docs page
    renders `<code>` as prose, so a quote holding code is checked as written (#703). A span holding a
    citation mark is elided as in _blank."""
    inner = m.group(0)[1:-1]
    return _blank(m) if m.group(1) or set(inner) & CITATION_MARKS else inner


def _quote_sized(q: str) -> bool:
    return len(q) >= QUOTE_MIN_CHARS and len(q.split()) >= QUOTE_MIN_WORDS


def _paper(url: str) -> bool:
    return bool(ARXIV.search(url) or DOI.search(url))


# a direct link to a paper's PDF (a proceedings file, an author's page, an NSF PAR copy, #857): a paper claim's source
# when its citation names no arXiv or DOI link, read by dev lit as that copy alone (oa.web_link)
PDF_LINK = re.compile(r"^https?://[^/?#\s]+/(?:[^?#\s]*\.pdf|servlets/purl/\d+)/?(?:[?#]|$)", re.I)


def _pdf(url: str) -> bool:
    return bool(PDF_LINK.match(url)) and not _paper(url)


def _sole_pdf(m: re.Match, every: list[re.Match], groups: list[tuple[int, int]]) -> bool:
    """Whether link `m` is a PDF link that its citation (its parenthesis, else its block) holds no arXiv or DOI link
    beside: one beside them names where the paper was read, not another source."""
    if not _pdf(m.group(2)):
        return False
    lo, hi = next(((a, b) for a, b in groups if a < m.start() < b), (0, sys.maxsize))
    return not any(lo < y.start() < hi and _paper(y.group(2)) for y in every)


class _Link(typing.NamedTuple):
    """One link of a block, with what the claim it backs is made of."""

    line: int
    last: int
    block: str
    link: re.Match
    grouped: bool  # inside a parenthesised citation
    part: str  # its ';'-separated part of the citation (not grouped: the block from it to the next link)
    before: str  # where a quote outside the citation is looked for
    words: str  # the claim's own words: what decides its kind
    label: str
    tail: str  # the citation after its part, up to the next paper link: where a `; card [...]` part sits
    sole: bool  # a PDF link its citation names no arXiv or DOI link beside (_sole_pdf)


def _prepared(text: str) -> tuple[str, dict[int, tuple[str, bool]]]:
    """`text` with fences blanked (the tags in code kept) and each `against:` line's text kept aside and blanked, so
    its query is never taken for a claim's quote; with {line: (that text, whether it is a table cell)}."""
    text = re.sub(f"`({'|'.join(TAGS)})`", r"\1", FENCE.sub(_blank, text))  # tags are code; keep them
    against: dict[int, tuple[str, bool]] = {}

    def record(m: re.Match) -> str:
        against[text.count("\n", 0, m.start()) + 1] = (m.group(2).strip(), m.group(1).startswith("|"))
        return f"{m.group(1)}against:{' ' * len(m.group(2))}"

    return AGAINST.sub(record, text), against


def _unquoted(masked: str) -> str:
    """A _mask'ed block with each quote's text masked too, so a full stop inside a quote ends no sentence."""
    return QUOTED.sub(lambda m: "Q" * len(m.group(0)), masked)


def _sentence_start(masked: str, start: int, end: int) -> int:
    """Where the sentence holding a citation at `end` starts, not before `start`: one placed right after a full stop
    belongs to the sentence before it."""
    head = _unquoted(masked[start:end]).rstrip()
    return start + max([0, *(m.end() for m in SENTENCE.finditer(head))])


def _links(text: str, pages: bool = False, pdfs: bool = False) -> Iterator[_Link]:
    """Each paper link (any link with `pages`; with `pdfs`, a PDF link too whose citation names no arXiv or DOI link:
    _sole_pdf) of each block of a _prepared `text`, with its label: the first in its own part of the citation, else
    the block's only one."""
    for line, last, block in _blocks(text):
        every = list(LINK.finditer(block))
        masked = _mask(block)
        groups = _groups(masked)
        links = [m for m in every if pages or _paper(m.group(2)) or (pdfs and _sole_pdf(m, every, groups))]
        starts = [m.start() for m in every]
        # a citation holds a link (a relative one too) or a label, or is a link's target; any other parenthesis is an
        # aside inside the claim's words (#725)
        cites = [x.start() for x in ANY_LINK.finditer(masked)]
        cited = [
            g
            for g in groups
            if any(g[0] < x < g[1] for x in cites)
            or LABEL.search(masked[g[0] : g[1]])
            or masked[g[0] - 1 : g[0]] == "]"
        ]
        labels = set(LABEL.findall(LINK.sub(" ", block)))
        prev_end, prev_group, words = 0, None, ""
        for i, m in enumerate(links):
            group = next((g for g in groups if g[0] < m.start() < g[1]), None)
            if group:
                s, e = _segment(masked, group, m.start(), starts)
                before = ""  # a later source of one citation shares the first's words, not its quote
                if group != prev_group:
                    # a quote or a number before an earlier citation (a docs page, another paper, a script) is that
                    # one's; an aside ends the claim too unless it is in the citation's own sentence
                    start = max([prev_end, *(g[1] for g in cited if g[1] <= group[0])])
                    own = _sentence_start(masked, start, group[0])
                    start = max([start, *(g[1] for g in groups if g[1] <= own)])
                    before = words = block[start : group[0]]
                prev_end, prev_group = max(prev_end, group[1]), group
            else:  # the link opens the claim: '[T](url) (A 2026): on 116 questions ... SOURCED (abstract)' (#725)
                s, e = prev_end, links[i + 1].start() if i + 1 < len(links) else len(block)
                before, prev_end, prev_group = "", e, None
                words = fulltext.LOCATOR.sub(" ", LINK.sub(" ", block[s:e]))
            labelled = LABEL.findall(LINK.sub(" ", block[s:e]))
            label = (labelled or (list(labels) if len(labels) == 1 and not pages else [""]))[0]
            nxt = min(
                [y.start() for y in links[i + 1 :] if group and y.start() < group[1]] or [group[1] if group else e]
            )
            sole = _sole_pdf(m, every, groups)
            yield _Link(line, last, block, m, bool(group), block[s:e], before, words, label, block[e:nxt], sole)


def claims(path: Path, text: str, pages: bool = False) -> list[Claim]:
    """The SOURCED claims of a note that rest on a paper, with their quote, locator, tags and `against:` line; with
    `pages`, those that rest on a docs or web page instead (#703): a link inside a parenthesised citation with its own
    SOURCED label and no paper beside it (a repository linked next to a paper is not where the paper's quote was read),
    and a PDF link tagged `not-a-paper` (DOCUMENT, #857)."""
    found: list[Claim] = []
    text, against = _prepared(text)
    for x in _links(CODE.sub(_code_text if pages else _blank, text), pages, pdfs=not pages):
        seg = CARD.sub(" ", LINK.sub(" ", x.part))
        url = x.link.group(2).rstrip(".,;")
        document = x.sole and DOCUMENT in seg
        page = x.grouped and not _pdf(url) and not any(_paper(y.group(2)) for y in LINK.finditer(x.part))
        if x.label != "SOURCED" or not ((document or page) if pages else not document):
            continue
        ax, doi = arxiv_link(url), DOI.search(url)
        # an arXiv id keeps its pinned version, so the quote is checked in that version's text (#701)
        ident = ax[0] + (f"v{ax[1]}" if ax[1] else "") if ax else urllib.parse.unquote(doi.group(1)) if doi else url
        inside = [q for q in QUOTE.findall(seg) if _quote_sized(q)]
        outside = [q for q in QUOTE.findall(x.before) if _quote_sized(q)]
        quote = inside[0] if inside else outside[-1] if outside else ""
        # every quote of the sentence the citation closes and inside it is checked (#781); an earlier sentence's is
        # another source's, or none's, and one before or in an aside is the aside's: '"q" (§2.3)', '(x.md:33, "q")'
        own = x.before[_sentence_start(_mask(x.before), 0, len(x.before)) :]
        own = own[max([0, *(g[1] for g in _groups(_unquoted(_mask(own))))]) :]  # '"18,751 (63.2%) do"' is no aside
        rest = [q for q in QUOTE.findall(own) if _quote_sized(q)] + inside
        more = tuple(q for q in dict.fromkeys(rest) if q != quote)
        loc = fulltext.LOCATOR.findall(QUOTED.sub(" ", seg))
        tags = frozenset(t for t in TAGS if t in seg or (t == DOCUMENT and _paper(url) and t in x.tail))
        # the claim's own lines, or the line right after them when it is a line of its own (another row's cell
        # belongs to that row)
        line, last = x.line, x.last
        at = next((n for n in range(line, last + 2) if n in against and (n <= last or not against[n][1])), 0)
        said = against[at][0] if at else None
        where = ", ".join(loc) if PLOT in tags else loc[0] if loc else ""  # a figure and its page, both kept
        card = None if pages else CARD.search(x.part + x.tail)
        ids = tuple(i.strip() for i in card.group(1).split(",") if i.strip()) if card else ()
        context = f"{' '.join(inside or [quote])} {x.words}"
        claim = Claim(path, line, url, ident, where, quote, context, tags, last, said, at, more=more)
        found.append(dataclasses.replace(claim, card=card.group(2), fields=ids, words=x.words) if card else claim)
    return found


CARD = re.compile(r"\bcard[ \t]+\[([^\]]*)\]\(([^()\s]+\.toml)\)")  # `card [e1, lim1](papers/<paper>.toml)` (#728)


def stray_cards(text: str, held: set[int]) -> list[int]:
    """The lines of `text` citing a card outside the lines in `held` (those of SOURCED paper claims with a card)."""
    text = CODE.sub(_blank, _prepared(text)[0])
    return sorted({n for m in CARD.finditer(text) if (n := text.count("\n", 0, m.start()) + 1) not in held})


# #725: an arXiv or DOI link in body text with no label, beside a number, is a claim that escapes every quote rule. A
# link under a Sources, References or Bibliography heading is the note's bibliography.
HEADING = re.compile(r"^(#{1,6})[ \t]")
BIBLIOGRAPHY = re.compile(r"^#{1,6}[ \t]+(?:\d+\.?[ \t]*)?(?:Sources|References|Bibliography)\b[^,;:]*$", re.I)


def _bibliography(text: str) -> set[int]:
    """The line numbers under a Sources, References or Bibliography heading, up to the next heading of its level or
    above."""
    out, level = set(), 0
    for i, ln in enumerate(text.splitlines(), 1):
        if h := HEADING.match(ln):
            level = 0 if len(h.group(1)) <= level else level
            level = level or (len(h.group(1)) if BIBLIOGRAPHY.match(ln) else 0)
        elif level:
            out.add(i)
    return out


def unlabelled(path: Path, text: str) -> list[tuple[int, int, str]]:
    """(first line, last line, url) of each arXiv or DOI link in body text whose citation carries no label and whose
    sentence holds a number (years, issue numbers and locators aside)."""
    text = CODE.sub(_blank, _prepared(text)[0])
    sources = _bibliography(text)
    out = []
    for x in _links(text):
        if x.label or x.line in sources:
            continue
        masked = _unquoted(_mask(x.block))
        start = max([0, *(c.end() for c in SENTENCE.finditer(masked) if c.end() <= x.link.start())])
        end = next((c.start() for c in SENTENCE.finditer(masked) if c.start() >= x.link.end()), len(masked))
        if NUMERIC.search(NOT_A_FINDING.sub(" ", LINK.sub(" ", x.block[start:end]))):
            out.append((x.line, x.last, x.link.group(2).rstrip(".,;")))
    return out


def document_problem(c: Claim) -> str:
    """Why a paper claim may not carry the `not-a-paper` tag (#857), or ''."""
    if DOCUMENT not in c.tags:
        return ""
    return (
        f"{c.where()}: `{DOCUMENT}` marks a PDF link that is no paper (a licence, a policy, terms), but this citation "
        "names an arXiv id or a DOI: a paper keeps the paper rules; drop the tag"
    )


def against_problem(c: Claim) -> str:
    """What is wrong with the claim's `against:` line, or ''."""
    if c.against is None:
        return (
            f"{c.where()}: no `against:` line (one search for contrary findings or failed replications): {AGAINST_FORM}"
        )
    if not AGAINST_SHAPE.match(c.against):
        return f"{c.where()}: the `against:` line needs a query and its result: {AGAINST_FORM}"
    return ""


# ---- extraction cards (#728) ----


# A card field located at the abstract is refused when the full text is reachable, by its kind, not by its wording
# (a digit-free effect is still an effect); a conflict at the abstract is the abstract disagreeing with the body.
CARD_KINDS = {
    "effect": "numeric",
    "population": "numeric",
    "design": "method",
    "limitation": "limitation",
    "conflict": "",
}


def citing(notes: Iterable[Path], edited: Collection[Path]) -> list[Path]:
    """The notes among `notes` that cite one of the `edited` card files."""
    want = {p.resolve() for p in edited}
    return [
        n
        for n in notes
        if want and any((n.parent / m.group(2)).resolve() in want for m in CARD.finditer(n.read_text(encoding="utf-8")))
    ]


def check_cards(
    found: list[Claim],
    texts: TextSource,
    lenient: bool = False,
    strict: Callable[[Claim], bool] = lambda c: True,
    sources: LatexSource | None = None,
    papers: Path | None = None,
) -> tuple[list[str], list[str]]:
    """(problems, notes) for the claims citing a card: the card's schema and check C, each field's quote in the paper
    as check_quotes holds a note's own quotes (check A), and the claim's numbers against its fields (check B). A card
    lives under `papers` (default: [tool.devkit] papers_dir); its own problems are strict when a claim citing it is."""
    problems: list[str] = []
    notes: list[str] = []
    by_card: dict[Path, list[Claim]] = {}
    for c in found:
        if c.card:
            by_card.setdefault((c.path.parent / c.card).resolve(), []).append(c)
    if by_card and papers is None:
        papers = root() / config.get().papers_dir
    for path, cs in by_card.items():
        take = next((c for c in cs if strict(c)), cs[0])
        if not path.is_file():
            for c in cs:
                _route([f"{c.where()}: card {c.card} not found"], c, strict, problems, notes)
            continue
        card = cards.load(path)
        bad = card.problems or cards.check_values(card)
        if papers is not None and not path.is_relative_to(papers.resolve()):
            bad = [*bad, f"a card lives in {papers} ([tool.devkit] papers_dir), one per paper"]
        _route([f"{path.name}: {x}" for x in bad], take, strict, problems, notes)
        if card.problems:
            continue
        quoted = [
            Claim(path, 0, card.url(), card.ident(), at, q, q, frozenset(), field=f.id, of=CARD_KINDS[f.kind])
            for f in card.fields.values()
            for at, q in f.located()
        ]
        more, said, _ = check_quotes(quoted, texts, lenient, lambda _, t=take: strict(t), sources)
        problems += more
        notes += said
        for c in cs:
            _route(
                [f"{c.where()}: {x}" for x in cards.check_claim(card, c.fields, c.words, c.ident)],
                c,
                strict,
                problems,
                notes,
            )
    return problems, notes


# ---- quotes against a docs or web page (#703) ----
# WebFetch hands an agent a small model's extracts of a page, not the page, so a quote read through it can be a
# paraphrase. A SOURCED quote on a docs or web page is checked against the page's own HTML: fetched through dev lit's
# response cache and its shared full-text rate bucket, its prose parsed by devkit.fulltext (scripts, styles, navigation
# and headers skipped). Quotes stay optional for pages; one that is given must be in the page.

PageSource = Callable[[str], "tuple[fulltext.FullText | None, str]"]  # url -> (page text or None, why); may raise
PAGE_MIN_WORDS = 100  # fewer words of prose: a page its scripts render (an empty shell), or not the page that was read
NO_QUOTE_MARKS = str.maketrans("", "", '"“”')  # a page may set code in quote marks
PAGE_CAP = 2_000_000  # bytes lit.http_get reads of one answer: a body this long was cut, and its end is missing
RAW = "https://raw.githubusercontent.com/"


def page_text(client: lit.Client, url: str) -> tuple[fulltext.FullText | None, str]:
    """(the page at `url` as text, or None and why) from its raw HTML: one request per page and CACHE_DAYS through
    lit.Client.fetch, which takes a token from the machine-wide 'fulltext' bucket. A refusal (4xx), a host whose terms
    forbid automated access (netsafe.Forbidden, #857) or a PDF is None;
    a page cut at PAGE_CAP comes with why it is partial. Raises lit.SourceError when the answer was transient."""
    url = urllib.parse.urldefrag(url).url  # a fragment names a place on the page, not another page
    if m := BLOB.match(url):  # github.com renders a file from JSON a script reads: the raw file holds its text (#817)
        url = f"{RAW}{m.group(1)}/{m.group(2)}/{m.group(3)}"
    if not url.isascii() or any(ch.isspace() or not ch.isprintable() for ch in url):  # lit would blame the secrets
        return None, "the URL holds a non-ASCII, space or control character: percent-encode it"
    if _pdf(url):  # a `not-a-paper` PDF (#857)
        return document_text(client, url)
    try:
        body = client.fetch("fulltext", url)
    except lit.SourceError as exc:
        if re.search(lit.TRANSIENT, str(exc)):
            raise
        return None, str(exc).removeprefix("fulltext: ")
    if body.lstrip().startswith("%PDF"):
        return None, "a PDF, not a page: cite the section of a paper's DOI, arXiv id or PDF link (ending .pdf) instead"
    cut = f"the page was cut at {PAGE_CAP // 1_000_000} MB" if len(body.encode()) >= PAGE_CAP else ""
    if url.startswith(RAW):  # a file, not a page: all of it is text, however short
        return fulltext.from_text(body, url, kind="raw"), cut
    return fulltext.from_markup(body, url), cut


def document_text(client: lit.Client, url: str) -> tuple[fulltext.FullText | None, str]:
    """(the PDF at `url` as text, or None and why) for a `not-a-paper` claim (#857): fetched as dev lit fetches a
    paper's copy (oa.read_copy: netsafe, the shared 'fulltext' bucket, fulltext's capped PDF subprocess), of any length,
    and cached CACHE_DAYS beside dev lit's full texts. Raises lit.SourceError when the answer was transient."""
    path = client.dir / "documents" / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".json")
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        rec = json.loads(path.read_text())
        if client.clock() - rec["t"] < lit.CACHE_DAYS * 86400:
            return fulltext.from_record(rec), rec.get("none", "")
    ft, why, _ = oa.read_copy(client._fetch_bytes, "fulltext", url, "", client._refused, least=1)
    why = why.removeprefix(f"{url}: ")
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {"none": why} if ft is None else {"format": fulltext.FORMAT, **dataclasses.asdict(ft)}
    netsafe.atomic_write(path, json.dumps({"t": client.clock(), **done}))
    return ft, why


def check_pages(
    found: list[Claim], pages: PageSource, lenient: bool = False, strict: Callable[[Claim], bool] = lambda c: True
) -> tuple[list[str], list[str]]:
    """(problems, notes) for page claims' quotes against their pages' text. A quote passes when any page its citation
    names holds it. A page that returned under PAGE_MIN_WORDS words without the quote, or that could not be read (a
    refusal, a PDF) or only in part, is a note: nothing was checked. A quote too short to prove anything is a problem,
    as a paper's is. A transient failure is a problem, or a note when `lenient`."""
    problems, notes = [], []
    seen: dict[str, tuple[fulltext.FullText | None, str, str]] = {}
    groups: dict[tuple[Path, int, str], list[Claim]] = {}
    for c in found:
        for q in c.quotes():  # quotes are optional for a page; each one given is checked (#781)
            groups.setdefault((c.path, c.line, q), []).append(dataclasses.replace(c, quote=q, more=()))
    for cited in groups.values():
        said: list[tuple[str, bool]] = []  # (message, is a problem)
        if short := fulltext.too_short(cited[0].quote):  # given, so checked: never skipped in silence
            said.append(
                (f"{cited[0].where()}: the quote is too short to check ({short}): {cited[0].quote[:80]!r}", True)
            )
        for c in [] if short else cited:
            if c.url not in seen:
                try:
                    seen[c.url] = (*pages(c.url), "")
                except (lit.SourceError, OSError) as exc:
                    seen[c.url] = (None, "", f"page not reachable now ({exc})")
            ft, why, transient = seen[c.url]
            # a note's quote holds no quote marks (QUOTE ends at one), and a page may set code in them
            if ft is not None and fulltext.contains(ft.whole().translate(NO_QUOTE_MARKS), c.quote):
                said = []
                break
            if transient:
                said.append((f"{c.where()}: {transient}", not lenient))
            elif ft is None:
                said.append((f"{c.where()}: the page could not be read ({why}): quote unchecked", False))
            elif why:  # read only in part: the quote may be in the missing end
                said.append((f"{c.where()}: {why} and the quote is not in the part read: quote unchecked", False))
            elif ft.kind not in ("raw", "pdf") and (words := len(ft.whole().split())) < PAGE_MIN_WORDS:
                said.append(
                    (
                        f"{c.where()}: the page's HTML holds {words} words of prose (rendered by its scripts?): "
                        f"quote unchecked; quote a page that serves its text, or drop the quote",
                        False,
                    )
                )
            else:
                said.append(
                    (
                        f"{c.where()}: quote not in the page's text (its raw HTML, not a model's extract): "
                        f"{c.quote[:80]!r}",
                        True,
                    )
                )
        for msg, bad in said:
            if not bad:
                notes.append(msg)
            elif strict(cited[0]):
                problems.append(msg)
            else:
                notes.append(f"{msg} {UNTOUCHED}")
    return problems, notes
