"""#708 r2 (G1 b, c): replay the researcher transcripts as if a read receipt had been required.

For every SOURCED paper claim a researcher run wrote into docs/research/*.md (devkit.citecheck.claims over each Write
content / Edit new_string, so only claims cite-check itself would parse), on a paper the run cites for the first time,
ask what receipt the run held at the moment of writing, from the reads before that call:

- paper    any full-text read of the paper (a section, a whole text, a passage search, a PDF fetch, pdftotext);
- served   a read that served the paper's own text, not a summary or a snippet: `dev lit read --section`, the arxiv
           MCP's read_paper_section / get_paper_latex_section / read_paper / get_paper_latex / a large download_paper,
           pdftotext (WebFetch answers through a small model, so it serves a summary; search_paper_text serves
           passages);
- section  a served read whose section is the claim's locator or a parent of it (§3 covers §3.2), or a whole text;
           a Table / Figure / page locator needs a whole text; locator `abstract`: any read of the paper;
- content  the claim's quote (when it has one) appears in a tool result the run received (fulltext.contains).

Also counts truncated section reads (`dev lit read ... | head`, `max_chars`) and prints the reads behind three of r1's
failing claims (their writing runs are in the transcripts; the fourth predates them). Counts and ids only.

Usage: uv run python -I docs/research/_scratch/reading-due-diligence/scripts/receipts_replay.py
(run from the worktree root; -I is safe: the script adds its own directory and the worktree to sys.path)
"""

import collections
import os
import re
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.getcwd()]
import transcripts as T  # noqa: E402

from devkit import citecheck as cc  # noqa: E402
from devkit import fulltext  # noqa: E402

SERVED = ("section", "whole", "pdftotext")
FAILING = {  # r1 §4.1: (paper id, a phrase of the claim)
    "arxiv:2507.00788": "151 participants",
    "doi:10.1109/wcre.2007.21": "97%",
    "arxiv:2605.15184": "generally more accurate",
}


def pid_of(c: cc.Claim) -> str:
    return ("arxiv:" + c.ident) if re.fullmatch(r"\d{4}\.\d{4,5}", c.ident) else "doi:" + c.ident.lower()


def num(s: str) -> str:
    s = re.sub(r"^(?:§|Section\b|Sec\.)\s*", "", s.strip(), flags=re.I)
    m = re.match(r"((?:\d+|[A-Z])(?:\.\d+)*)\b", s)
    return m.group(1) if m else s.lower()


def covers(read_sec: str, loc: str) -> bool:
    a, b = num(read_sec), num(loc)
    if not a or not b:
        return False
    if re.fullmatch(r"(?:\d+|[A-Z])(?:\.\d+)*", b):
        return b == a or b.startswith(a + ".")
    return b in a.lower() or a.lower() in b


def main() -> None:
    tally = collections.Counter()
    by_paper: dict[tuple[str, str], dict] = {}
    trunc = collections.Counter()
    detail = []
    unseen: list[tuple[str, str, str]] = []
    for _proj, meta, path in T.runs():
        p = T.parse(path)
        if meta.get("agentType") != "harness-ops:researcher" or "#708" in p["prompt"][:200]:
            continue
        reads: list[tuple[str, str, str, str]] = []  # (pid, kind, section, result text)
        seen: set[str] = set()
        results_text: list[str] = []
        for cid, name, inp in p["calls"]:
            kind, pid, sec = T.classify(name, inp)
            err, out = p["results"].get(cid, (False, ""))
            if kind == "download":
                m = re.search(r'"returned_chars":\s*(\d+)', out)
                kind = "whole" if m and int(m.group(1)) >= 2000 else "download"
            if kind == "section":
                cmd = inp.get("command", "")
                if re.search(r"\|\s*(head|tail|sed -n|cut)\b", cmd):
                    trunc["piped to head/tail/sed/cut"] += 1
                elif inp.get("max_chars"):
                    trunc["max_chars set"] += 1
                    m = re.search(r'"(?:truncated|returned_chars)":\s*(true|\d+)', out)
                    trunc["max_chars set, answer says truncated"] += bool(re.search(r'"truncated":\s*true', out))
                trunc["section reads"] += 1
            failed = err or bool(re.match(r"\s*(error|no full text|\{\"status\": \"error)", out[:200], re.I))
            if kind == "meta" and not failed:
                m = re.search(r"dev\s+lit\s+get\s+([^|;&>]*)", inp.get("command", ""))
                for tok in m.group(1).split() if m else []:
                    if x := T.norm_id(tok.strip("'\"")):
                        reads.append((x, "abstract", "", ""))
            elif pid and not failed and kind in (*T.ANY_READ,):
                reads.append((pid, kind, sec, out))
            if name == "Read" and "docs/research" in inp.get("file_path", ""):
                seen |= T.cited_ids(out)
            if kind == "write" and sec.endswith(".md") and "docs/research" in sec:
                new = inp.get("content", "") + inp.get("new_string", "")
                seen |= T.cited_ids(inp.get("old_string", ""))
                for c in cc.claims(Path(sec), new):
                    pid_c = pid_of(c)
                    if pid_c in seen:
                        continue
                    mine = [r for r in reads if r[0] == pid_c]
                    full = [r for r in mine if r[1] in T.FULL]
                    served = [r for r in mine if r[1] in SERVED]
                    loc = c.locator
                    if not loc:
                        sec_ok = None
                    elif loc.lower() == "abstract":
                        sec_ok = bool(mine)
                    elif fulltext.SECTIONLESS.match(loc):
                        sec_ok = any(r[1] in ("whole", "pdftotext") for r in served)
                    else:
                        sec_ok = any(r[1] in ("whole", "pdftotext") or covers(r[2], loc) for r in served)
                    content = bool(c.quote) and any(fulltext.contains(t, c.quote) for t in results_text if t)
                    if c.quote:
                        unseen.append((c.ident, c.locator, c.quote, content))
                    if c.quote and not content:
                        tally["quoted, quote in no tool result; in the run's prompt"] += fulltext.contains(
                            p["prompt"], c.quote
                        )
                    tally["claims"] += 1
                    tally["paper: any full-text read"] += bool(full)
                    tally["served: the paper's own text"] += bool(served)
                    tally["has a locator"] += bool(loc)
                    tally["locator abstract"] += loc.lower() == "abstract"
                    tally["section: receipt names the locator's section"] += bool(sec_ok)
                    if loc and loc.lower() != "abstract":
                        tally["locator is a section, table or page"] += 1
                        tally["  of which a section receipt"] += bool(sec_ok)
                        tally["  of which the quote seen in a tool result"] += content
                        if "--debug" in sys.argv:
                            print("DEBUG", loc, bool(c.quote), content, [(r[1], r[2][:20]) for r in mine])
                    tally["has a quote"] += bool(c.quote)
                    tally["content: quote seen in a tool result"] += content
                    key = (path, pid_c)
                    agg = by_paper.setdefault(key, {"full": False, "served": False, "sec": []})
                    agg["full"] |= bool(full)
                    agg["served"] |= bool(served)
                    agg["sec"].append(sec_ok)
                for fp, phrase in FAILING.items():
                    if phrase in new and fp in T.cited_ids(new):
                        before = [(r[1], r[2][:30]) for r in reads if r[0] == fp]
                        parsed = [c for c in cc.claims(Path(sec), new) if pid_of(c) == fp]
                        detail.append(
                            (
                                fp,
                                os.path.basename(path)[:16],
                                "parsed" if parsed else "NOT parsed",
                                parsed[0].locator if parsed else "-",
                                fp in seen,
                                before,
                            )
                        )
                seen |= T.cited_ids(new)
            if out:
                results_text.append(out)
    n = tally["claims"]
    print(
        f"SOURCED paper claims written on a newly cited paper: {n} in {len({k[0] for k in by_paper})} runs, "
        f"{len(by_paper)} (run, paper) pairs"
    )
    for k, v in tally.items():
        if k != "claims":
            print(f"  {k}: {v} ({v / n:.0%})")
    lo = [s for a in by_paper.values() for s in a["sec"] if s is not None]
    print(f"  of claims with a locator: section receipt {sum(lo)}/{len(lo)}")
    print(
        f"papers: any full read {sum(a['full'] for a in by_paper.values())}/{len(by_paper)}, "
        f"own text served {sum(a['served'] for a in by_paper.values())}/{len(by_paper)}"
    )
    print(f"section reads: {dict(trunc)}")
    if "--unseen" in sys.argv:  # is a quote the run never received in the paper's full text? (dev lit's cache)
        from devkit import lit

        client = lit.client()
        found = collections.Counter()
        for ident, loc, q, seen_it in unseen:
            try:
                ft, _ = client.full_text(ident)
            except (lit.SourceError, OSError):
                ft = None
            where = (
                "no full text"
                if ft is None
                else ("in the full text" if fulltext.contains(ft.whole(), q) else "NOT in the full text")
            )
            found[("seen in a tool result" if seen_it else "never received", where)] += 1
            if not seen_it:
                print(f"  unseen quote: {ident} {loc!r}: {where}" + (f" | {q[:110]!r}" if "--show" in sys.argv else ""))
        for k, v in sorted(found.items()):
            print(f"  quotes {k[0]}: {k[1]}: {v}")
    print(
        "\nreads behind r1's failing claims (paper, run, parsed by cite-check?, locator, already in a note the run read?, reads of that paper before the write):"
    )
    for d in detail:
        print("  ", d)


if __name__ == "__main__":
    main()
