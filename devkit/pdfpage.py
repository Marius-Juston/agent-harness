"""One page of a paper's PDF rendered as a PNG, for what the text cannot carry (#700).

A value read off a plot is in no text layer, and a PDF-only paper's text garbles math (pypdf turned PPO's minus into a
box) and loses which column a table cell sits in (#698). `dev lit read <id> --page N` writes page N as a PNG under the
worktree's .scratch/ and prints its path, so the agent reads the page itself with the Read tool, which shows an image
to the model. The image has no text, so cite-check never matches a quote against it: a claim read from it is tagged
`read-from-plot` and counted per note, like `abstract-only` (citecheck.check_quotes).

No PDF library joins devkit's core for this (reading-due-diligence.md §4.5): poppler's `pdftoppm` renders the page,
the tool Claude Code's own Read of a PDF needs too. The PDF is untrusted input, so pdftoppm runs under a time limit
and an address-space limit. The PDF comes through dev lit's shared buckets (arXiv's for an arXiv paper, else the
open-access link `dev lit get` prints, or the PDF its landing page's meta tags name) and is cached CACHE_DAYS beside
dev lit's full texts.
"""

import contextlib
import hashlib
import os
import re
import shutil
import subprocess
import urllib.parse
from collections.abc import Callable
from pathlib import Path

from devkit import eprint, fulltext, lit, netsafe

OUT_DIR = Path(".scratch") / "lit-pages"  # under the worktree root: gitignored, and the Read tool may open it
RENDERER = "pdftoppm"
LONG_EDGE = 1568  # pixels on the long side: the most Claude's vision reads before it scales an image down
SECONDS = 60.0
MEMORY = 2_000_000_000  # bytes of address space pdftoppm may map
PACKAGE = "poppler: the package poppler-utils on Debian and Ubuntu, poppler on Homebrew and conda-forge"

Run = Callable[..., subprocess.CompletedProcess]


def _limit() -> None:  # in the forked process, before pdftoppm reads anything
    import resource  # POSIX only, like the rest of devkit's process handling

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def _bucket(url: str) -> str:
    return "arxiv" if urllib.parse.urlsplit(url).hostname in ("arxiv.org", "export.arxiv.org") else "fulltext"


def _get(c: lit.Client, url: str) -> tuple[bytes | None, list[str], str]:
    """(the PDF at `url`, or None with the PDF links its landing page's meta tags name, and why not)."""
    if why := c._refused(url):  # its scheme, or a private host (#746), as dev lit read refuses a copy
        return None, [], f"{url}: {why}"
    try:
        status, body = c._fetch_bytes(_bucket(url), url)
    except netsafe.Forbidden as exc:  # its host's terms forbid automated access (#857)
        return None, [], f"{url}: {exc}"
    if status != 200:
        return None, [], f"{url}: HTTP {status}"
    if len(body) > fulltext.PDF_MAX_BYTES:
        return None, [], f"{url}: over {fulltext.PDF_MAX_BYTES} bytes"
    if body.startswith(b"%PDF"):
        return body, [], ""
    return None, fulltext.meta_links(body.decode("utf-8", "replace"), url), f"{url}: not a PDF"


def _locate(c: lit.Client, ident: str) -> tuple[bytes | None, str, str]:
    """(the paper's PDF and its URL, or None and why there is none): arXiv's PDF for an arXiv id or arXiv DOI (the
    version kept when the id names one), then for a DOI the open-access link of the paper's record, or a PDF its
    landing page names. Raises lit.SourceError when an answer was transient."""
    ax = eprint.arxiv_id(ident)
    if ax:
        urls = [f"https://arxiv.org/pdf/{ax}"]
    else:
        paper, notes = c.lookup(ident)
        if paper is None:
            if any(re.search(lit.TRANSIENT, n) for n in notes):
                raise lit.SourceError(f"no record for {ident} ({'; '.join(notes)})")
            return None, "", f"no record for {ident}"
        aid = paper.ids.get("arxiv", "")
        urls = [f"https://arxiv.org/pdf/{aid}"] if aid else []
        urls += [paper.oa_url] if paper.oa_url else []  # after arXiv's, should that one 404
    tried: list[str] = []
    for url in urls:
        data, links, why = _get(c, url)
        if data is None:
            tried.append(why)
            for link in links:  # a landing page: the PDFs it names, once
                data, _, why = _get(c, link)
                url = link
                if data is not None:
                    break
                tried.append(why)
        if data is not None:
            return data, url, ""
    return None, "", "; ".join(tried) or "no open-access link"


def fetch(c: lit.Client, ident: str) -> tuple[Path | None, str, str]:
    """(the cached PDF's path and its URL, or None and why there is none). Raises lit.SourceError when transient."""
    key = ident.strip().lower()
    path = c.dir / "pdf" / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".pdf")
    url_path = path.with_suffix(".url")
    with contextlib.suppress(OSError):
        if c.clock() - path.stat().st_mtime < lit.CACHE_DAYS * 86400:
            return path, url_path.read_text(encoding="utf-8"), ""
    data, url, why = _locate(c, ident)
    if data is None:
        return None, "", why
    path.parent.mkdir(exist_ok=True)  # under the client's dir, which Client creates
    netsafe.atomic_write(url_path, url)
    netsafe.atomic_write(path, data)
    os.utime(path, (c.clock(), c.clock()))  # its age on the client's clock, as dev lit's other caches keep it
    return path, url, ""


def render(
    pdf: Path, page: int, out: Path, run: Run = subprocess.run, which: Callable[[str], str | None] = shutil.which
) -> str:
    """Write page `page` (from 1) of `pdf` to `out` (a .png path) at most LONG_EDGE pixels on its long side; '' when
    it was written, else why not (no pdftoppm, no such page, a broken PDF, over SECONDS or MEMORY)."""
    exe = which(RENDERER)
    if exe is None:
        return (
            f"{RENDERER} is not on PATH; it ships with {PACKAGE}. Ask the owner to add it (Claude Code's Read of a PDF "
            "needs it too; `uv run dev doctor` names the install)"
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)  # an earlier render of this page is never mistaken for this one
    cmd = [exe, "-f", str(page), "-l", str(page), "-png", "-singlefile", "-scale-to", str(LONG_EDGE)]
    try:
        done = run([*cmd, str(pdf), str(out.with_suffix(""))], capture_output=True, timeout=SECONDS,
                   check=False, preexec_fn=_limit)  # fmt: skip
    except subprocess.TimeoutExpired:
        return f"{RENDERER} did not render page {page} within {SECONDS:.0f} s"
    if done.returncode != 0 or not out.is_file():
        err = (done.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        return f"{RENDERER} could not render page {page} (exit {done.returncode}): {err[-1] if err else 'no output'}"
    return ""


def read(c: lit.Client, ident: str, page: int, out_dir: Path, run: Run = subprocess.run,
         which: Callable[[str], str | None] = shutil.which) -> tuple[int, str]:  # fmt: skip
    """`dev lit read <id> --page N`: (exit code, text): the PNG's path, then where the page came from."""
    if page < 1:
        return 1, f"--page counts from 1, not {page}"
    pdf, url, why = fetch(c, ident)
    if pdf is None:
        return 1, f"no PDF for {ident}: {why}"
    out = out_dir / f"{re.sub(r'[^A-Za-z0-9.-]+', '_', ident.strip())}-p{page}.png"
    if why := render(pdf, page, out, run, which):
        return 1, f"{ident}: {why}"
    return 0, (
        f"{out.resolve()}\npage {page} of {url}: Read the image; it has no text for cite-check, so a value read off "
        "a figure is tagged `read-from-plot` with the precision read"
    )
