"""How many papers that `dev lit search` returns can an agent read, and how well (#698 follow-up)?

For each query (16 across fields), take the top N papers `dev lit search` gives with its defaults, then ask
`dev lit`'s full-text reader (Client.full_text: arXiv HTML, arXiv PDF, the record's open-access link, Europe PMC,
Unpaywall, CORE) for each, and, for an arXiv paper, whether its e-print holds LaTeX. One JSON line per paper to
`out`, appended, so an interrupted run resumes. Every request goes through dev lit's shared rate buckets.

#706 re-run: full texts are read into a fresh cache beside `out` (`<out>.fulltext/`), so no text or 'none' cached by an
earlier reader is reused; the response cache (searches, records, locator answers) stays the shared one, so the same
queries give the same papers within its 7 days. A result with neither DOI nor arXiv id is now asked by its OpenAlex
W-id or S2 id (`by_id`; full_text matches its title to a work with a DOI); the baseline recorded it as `no-id` unasked.
Run from the repository root: `nice -n 19 uv run python docs/research/_scratch/fulltext-reach/measure.py <out.jsonl> [N]`.
"""

import io
import json
import sys
import tarfile
import urllib.parse
from pathlib import Path

from devkit import lit
from devkit.paths import state_dir, user_state_dir

QUERIES = {
    "cs-ml": ["large language model agents tool use", "graph neural networks molecular property prediction"],
    "software-eng": ["flaky tests empirical study", "automated code review"],
    "robotics": ["model predictive control legged robots"],
    "physics": ["quantum error correction surface code"],
    "materials": ["perovskite solar cell stability"],
    "engineering": ["lithium-ion battery degradation modeling"],
    "biology": ["CRISPR off-target effects"],
    "medicine": ["exercise intervention depression randomized controlled trial", "sepsis mortality prediction"],
    "environment": ["wildfire smoke health effects"],
    "education": ["retrieval practice classroom learning", "spaced repetition memory retention"],
    "psychology": ["ego depletion replication"],
    "economics": ["minimum wage employment effects"],
}


def kind_of(ft) -> str:
    """Where the text came from and so how well its tables and math read."""
    if ft is None:
        return "none"
    host = urllib.parse.urlsplit(ft.url).hostname or ""
    if host == "arxiv.org" or host.endswith(".arxiv.org"):
        return f"arxiv-{ft.kind}"
    if ft.kind == "xml":
        return "jats-xml"
    return f"other-{ft.kind}"


def latex(c: lit.Client, aid: str) -> str:
    """'latex', 'pdf-wrapper' (an \\includepdf shell), 'pdf' (the e-print is a PDF), or 'none'."""
    try:
        status, body = c._fetch_bytes("arxiv", f"https://arxiv.org/e-print/{aid}")
    except lit.SourceError:
        return "transient"
    if status != 200:
        return "none"
    if body.startswith(b"%PDF"):
        return "pdf"
    if body[:2] != b"\x1f\x8b":
        return "latex" if b"\\documentclass" in body[:20000] else "none"
    try:
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            tex = b"".join(
                tar.extractfile(m).read()
                for m in tar.getmembers()
                if m.isfile() and m.name.endswith(".tex") and m.size < 5_000_000
            )
    except tarfile.TarError:
        import gzip

        tex = gzip.decompress(body)
    if not tex:
        return "none"
    return "pdf-wrapper" if b"\\includepdf" in tex and b"\\section" not in tex else "latex"


def main() -> None:
    out, n = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 12
    done = {json.loads(x)["key"] for x in out.read_text().splitlines()} if out.exists() else set()
    shared = lit.client()
    fresh = out.with_name(out.name + ".fulltext")
    fresh.mkdir(exist_ok=True)
    if not (fresh / "cache").exists():
        (fresh / "cache").symlink_to(state_dir("lit") / "cache")
    c = lit.Client(fresh, env=shared.env, rate_dir=user_state_dir("lit"))
    for field, queries in QUERIES.items():
        for q in queries:
            papers, notes = c.search(q, n=n)
            for rank, p in enumerate(papers[:n], 1):
                if p.key() in done:
                    continue
                ident = next((p.ids[k] for k in ("arxiv", "doi", "openalex", "s2") if p.ids.get(k)), "")
                rec = {
                    "key": p.key(),
                    "field": field,
                    "query": q,
                    "rank": rank,
                    "title": p.title[:120],
                    "year": p.year,
                    "doi": p.ids.get("doi", ""),
                    "arxiv": p.ids.get("arxiv", ""),
                    "oa_url": bool(p.oa_url),
                    "search_notes": notes,
                    "by_id": "" if p.ids.get("arxiv") or p.ids.get("doi") else ident,
                }
                if not ident:
                    rec.update(kind="no-id", why="no DOI, arXiv id, W-id or S2 id")
                else:
                    try:
                        ft, why = c.full_text(ident)
                        rec.update(
                            kind=kind_of(ft), why=why[:300], words=ft.words() if ft else 0, url=ft.url if ft else ""
                        )
                    except lit.SourceError as exc:
                        rec.update(kind="transient", why=str(exc)[:300])
                    if p.ids.get("arxiv"):
                        rec["latex"] = latex(c, p.ids["arxiv"])
                done.add(p.key())
                with out.open("a") as f:
                    f.write(json.dumps(rec) + "\n")
                print(field, rank, rec["kind"], rec.get("latex", ""), p.title[:60], flush=True)


if __name__ == "__main__":
    main()
