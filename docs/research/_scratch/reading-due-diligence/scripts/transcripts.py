"""#708 r1: how harness-ops researcher / research-auditor subagents read papers, measured from local transcripts.

Reads ~/.claude/projects/*/*/subagents/agent-*.jsonl whose .meta.json names agentType harness-ops:researcher or
harness-ops:research-auditor. Prints COUNTS ONLY: no transcript content, no project names (projects are anonymised
as P1..Pn, the harness itself as H).

Usage: python3 -I transcripts.py [--json out.json]
"""

import collections
import glob
import json
import os
import re
import statistics
import sys

ROOT = os.path.expanduser("~/.claude/projects")
TYPES = {"harness-ops:researcher", "harness-ops:research-auditor"}
HARNESS_DIR = "-home-marius-GitHub-agent-harness"

ARXIV = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(?:v\d+)?(?![\d])")
ARXIV_OLD = re.compile(r"arxiv\.org/(?:abs|pdf|html)/([a-z\-]+(?:\.[A-Z]{2})?/\d{7})")
DOI = re.compile(r"(10\.\d{4,9}/[^\s\"'<>)\]`,;]+)", re.I)
CITE_LINK = re.compile(r"\]\((https?://[^)\s]+)\)")


def norm_id(s: str) -> str | None:
    s = s.strip().rstrip(".")
    m = re.search(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", s, re.I)
    if m:
        return "arxiv:" + m.group(1)
    m = ARXIV_OLD.search(s)
    if m:
        return "arxiv:" + m.group(1)
    m = DOI.search(s)
    if m:
        return "doi:" + m.group(1).lower().rstrip(".").removesuffix(".pdf")
    m = ARXIV.search(s)
    if m:
        return "arxiv:" + m.group(1)
    return None


def ids_in(text: str) -> set[str]:
    out = set()
    for m in re.finditer(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", text, re.I):
        out.add("arxiv:" + m.group(1))
    for m in re.finditer(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})", text, re.I):
        out.add("arxiv:" + m.group(1))
    for m in ARXIV_OLD.finditer(text):
        out.add("arxiv:" + m.group(1))
    for m in DOI.finditer(text):
        d = m.group(1).lower().rstrip(".")
        if d.startswith("10.48550/arxiv."):
            continue
        out.add("doi:" + d.removesuffix(".pdf"))
    return out


def cited_ids(text: str) -> set[str]:
    """Paper identifiers in markdown link targets (what a note cites)."""
    out = set()
    for url in CITE_LINK.findall(text):
        out |= ids_in(url)
    return out


def classify(name: str, inp: dict) -> tuple[str, str | None, str]:
    """(kind, paper id, section) of a tool call. kind: section, outline, whole, abstract, meta, pdf_fetch,
    web_fetch, citecheck, write, other."""
    if name == "Bash":
        cmd = inp.get("command", "")
        if re.search(r"dev\s+cite-check", cmd):
            return "citecheck", None, ""
        m = re.search(r"dev\s+lit\s+read\s+(\S+)(.*)", cmd)
        if m:
            pid = norm_id(m.group(1).strip("'\""))
            sec = re.search(r"--section[ =]+(?:'([^']*)'|\"([^\"]*)\"|(\S+))", m.group(2))
            if sec:
                s = next(g for g in sec.groups() if g is not None)
                return ("abstract" if s.lower() == "abstract" else "section"), pid, s
            return "outline", pid, ""
        if re.search(r"dev\s+lit\s+get", cmd):
            return "meta", None, ""
        if re.search(r"dev\s+lit\s+search", cmd):
            return "search", None, ""
        if "pdftotext" in cmd:
            return "pdftotext", norm_id(cmd), ""
        if re.search(r"curl\b.*(arxiv|semanticscholar|openalex|crossref)", cmd):
            return "curl_api", None, ""
        return "bash", None, ""
    if name.startswith("mcp__arxiv__"):
        tool = name.removeprefix("mcp__arxiv__")
        pid = norm_id(str(inp.get("paper_id", inp.get("id", ""))))
        sec = str(inp.get("section_id", inp.get("section", "")) or "")
        if tool == "search_paper_text":
            sec = "q:" + str(inp.get("query", ""))[:40]
        kind = {
            "read_paper_section": "section",
            "get_paper_latex_section": "section",
            "get_paper_outline": "outline",
            "list_paper_latex_sections": "outline",
            "read_paper": "whole",
            "get_paper_latex": "whole",
            "search_paper_text": "search_text",
            "get_abstract": "abstract",
            "download_paper": "download",
        }.get(tool, "arxiv_other")
        return kind, pid, sec
    if name == "WebFetch":
        url = inp.get("url", "")
        pid = norm_id(url)
        if re.search(
            r"\.pdf($|\?)|arxiv\.org/(pdf|html)/|/doi/(full|pdf)/|aclanthology\.org/.*\.pdf|openreview\.net/pdf",
            url,
            re.I,
        ):
            return "pdf_fetch", pid, ""
        if re.search(r"arxiv\.org/abs/", url):
            return "abstract", pid, ""
        return "web_fetch", pid, ""
    if name in ("Write", "Edit", "MultiEdit"):
        return "write", None, inp.get("file_path", "")
    return "other", None, ""


QPROB = [
    ("quote_not_found", re.compile(r"quote not found in the full text")),
    ("quote_wrong_section", re.compile(r"the quote is not in .{0,200} but elsewhere")),
    ("locator_not_in_outline", re.compile(r"is not in the outline of")),
    ("no_quote", re.compile(r"has no verbatim quote")),
    ("no_locator", re.compile(r"the quote has no locator")),
    ("quote_too_short", re.compile(r"too short to prove anything")),
    ("needs_abstract_only_tag", re.compile(r"no full text reachable .{0,200}tag the claim")),
    ("kind_on_abstract", re.compile(r"rests on the abstract, but the full text is reachable")),
    ("no_against", re.compile(r"no `against:` line|against: .*(query|result)")),
    ("title_mismatch", re.compile(r"link text does not match")),
]
PLACEMENT = ("quote_not_found", "quote_wrong_section", "locator_not_in_outline")
FULL = (
    "section",
    "whole",
    "pdf_fetch",
    "search_text",
    "pdftotext",
)  # calls that put full-text content in front of the agent
ANY_READ = (*FULL, "outline", "abstract", "download", "web_fetch")


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in content)
    return str(content)


def runs():
    for meta in sorted(glob.glob(f"{ROOT}/*/*/subagents/*.meta.json")):
        with open(meta) as fh:
            m = json.load(fh)
        if m.get("agentType") not in TYPES:
            continue
        path = meta.replace(".meta.json", ".jsonl")
        if os.path.exists(path):
            yield meta.split("/")[-4], m, path


def parse(path: str) -> dict:
    calls, results, first_ts, prompt, seen = [], {}, None, "", set()
    with open(path) as fh:
        for line in fh:
            e = json.loads(line)
            first_ts = first_ts or e.get("timestamp")
            msg = e.get("message")
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if e.get("type") == "user" and isinstance(content, str) and not prompt:
                prompt = content
            if not isinstance(content, list):
                continue
            for c in content:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use" and c.get("id") not in seen:  # a message can be logged more than once
                    seen.add(c.get("id"))
                    calls.append((c.get("id"), c.get("name"), c.get("input") or {}))
                elif c.get("type") == "tool_result":
                    results[c.get("tool_use_id")] = (bool(c.get("is_error")), text_of(c.get("content")))
    return {"calls": calls, "results": results, "ts": first_ts or "", "prompt": prompt}


def analyse(proj: str, meta: dict, path: str) -> dict:
    p = parse(path)
    r = {
        "proj": proj,
        "type": meta["agentType"].split(":")[1],
        "ts": p["ts"][:10],
        "inflight": "#708" in p["prompt"][:200],
        "mode": "round" if "_scratch" in p["prompt"] or "Round mode" in p["prompt"] else "issue",
        "kinds": collections.Counter(),
        "reads": collections.defaultdict(list),  # pid -> [(kind, section)] that succeeded
        "failed_reads": 0,
        "unmatched_full": 0,  # full-text reads with no paper id (a local PDF, a publisher page)
        "seen_in_notes": set(),  # ids already in a note the run read (an Edit's old text, a Read of the note)
        "new_cited": set(),
        "citecheck": [],
        "episodes": [],
    }
    order = []
    for cid, name, inp in p["calls"]:
        kind, pid, sec = classify(name, inp)
        err, out = p["results"].get(cid, (False, ""))
        if kind == "download":  # download_paper returns up to max_chars of the text: a read when it returned much
            m = re.search(r'"returned_chars":\s*(\d+)', out)
            kind = "whole" if m and int(m.group(1)) >= 2000 else "download"
        if kind == "pdftotext" and not pid:
            r["unmatched_full"] += 1
        r["kinds"][kind] += 1
        failed = err or bool(re.match(r"\s*(error|no full text|\{\"status\": \"error)", out[:200], re.I))
        if kind == "meta":  # dev lit get <ids...>: metadata and the abstract
            m = re.search(r"dev\s+lit\s+get\s+([^|;&>]*)", inp.get("command", ""))
            for tok in m.group(1).split() if m else []:
                if (x := norm_id(tok.strip("'\""))) and not failed:
                    r["reads"][x].append(("abstract", ""))
        if kind in ANY_READ:
            if failed:
                r["failed_reads"] += 1
            elif pid:
                r["reads"][pid].append((kind, sec))
            elif kind in FULL:
                r["unmatched_full"] += 1
        if name == "Read" and "docs/research" in inp.get("file_path", ""):
            r["seen_in_notes"] |= cited_ids(out)
        if (
            kind == "bash"
            and "docs/research" in inp.get("command", "")
            and re.search(r"\b(cat|sed|head|grep|rg)\b", inp.get("command", ""))
        ):
            r["seen_in_notes"] |= cited_ids(out)
        if kind == "write" and sec.endswith(".md") and "docs/research" in sec:
            new = inp.get("content", "") + inp.get("new_string", "")
            old = inp.get("old_string", "")
            for ed in inp.get("edits", []) or []:
                new += ed.get("new_string", "")
                old += ed.get("old_string", "")
            r["seen_in_notes"] |= cited_ids(old)
            r["new_cited"] |= cited_ids(new) - r["seen_in_notes"]
        if kind == "citecheck":
            probs = collections.Counter()
            fail_ids = set()
            for ln in out.splitlines():
                if ln.lstrip().startswith("note"):
                    continue  # untouched lines and unverified links are notes, not problems
                for k, rx in QPROB:
                    if rx.search(ln):
                        probs[k] += 1
                        if k in PLACEMENT:
                            fail_ids |= ids_in(ln)
                        break
            counts = re.findall(r"(\d+) claims, (\d+) quoted, (\d+) abstract-only, (\d+) in full text", out)
            r["citecheck"].append(
                {"probs": probs, "fail_ids": fail_ids, "counts": [tuple(map(int, c)) for c in counts]}
            )
        order.append((kind, pid, sec, name, inp))
    r["new_cited"] -= set()
    cc_idx = [i for i, o in enumerate(order) if o[0] == "citecheck"]
    for n, i in enumerate(cc_idx):
        cc = r["citecheck"][n]
        bad = sum(
            cc["probs"][k]
            for k in (
                *PLACEMENT,
                "no_quote",
                "no_locator",
                "quote_too_short",
                "kind_on_abstract",
                "needs_abstract_only_tag",
            )
        )
        if not bad:
            continue
        j = cc_idx[n + 1] if n + 1 < len(cc_idx) else len(order)
        between = order[i + 1 : j]
        fulls = {o[1] for o in between if o[0] in FULL}
        edits = [o[4] for o in between if o[0] == "write"]
        added_abs = any(
            "abstract-only" in (e.get("new_string", "") + e.get("content", ""))
            and "abstract-only" not in e.get("old_string", "")
            for e in edits
        )
        relabel = any(
            re.search(r"\bBELIEVED\b", e.get("new_string", "")) and "SOURCED" in e.get("old_string", "") for e in edits
        )
        r["episodes"].append(
            {
                "kinds": dict(cc["probs"]),
                "fulltext_read_between": bool(fulls),
                "reread_failing_paper": bool(cc["fail_ids"] & fulls),
                "edits": len(edits),
                "added_abstract_only": added_abs,
                "relabelled_believed": relabel,
                "rechecked": n + 1 < len(cc_idx),
            }
        )
    return r


def share(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.0%})" if b else f"{a}/0"


def main():
    all_runs = [analyse(*x) for x in runs()]
    all_runs = [r for r in all_runs if not r["inflight"]]  # this round's own runs (#708) are still running
    projs = sorted({r["proj"] for r in all_runs}, key=lambda s: (s != HARNESS_DIR, s))
    alias = {p: ("H" if p == HARNESS_DIR else f"P{i}") for i, p in enumerate(projs)}
    print(f"runs: {len(all_runs)}  projects: {len(projs)} (H = this harness, P* = other projects, anonymised)")
    for t in ("researcher", "research-auditor"):
        rs = [r for r in all_runs if r["type"] == t]
        print(f"\n=== {t}: {len(rs)} runs; per project {dict(collections.Counter(alias[r['proj']] for r in rs))}")
        print(
            f"dates {min(r['ts'] for r in rs)}..{max(r['ts'] for r in rs)}; modes {dict(collections.Counter(r['mode'] for r in rs))}"
        )
        tot = collections.Counter()
        for r in rs:
            tot += r["kinds"]
        print(
            "paper-reading calls (all runs):",
            {k: tot[k] for k in (*ANY_READ, "meta", "search", "curl_api", "citecheck")},
        )
        print("runs with >=1 call:", {k: sum(1 for r in rs if r["kinds"][k]) for k in (*ANY_READ, "citecheck")})
        nfull = [sum(r["kinds"][k] for k in FULL) for r in rs]
        print(
            f"full-text calls per run: median {statistics.median(nfull)}, runs with none {sum(1 for x in nfull if not x)}/{len(rs)}"
        )
    print(
        "\n=== researcher runs: papers newly cited (in a Write/Edit to docs/research, not already in a note the run read)"
    )
    rows = []
    for r in all_runs:
        if r["type"] != "researcher" or not r["new_cited"]:
            continue
        c = r["new_cited"]
        full = {x for x in c if any(k in FULL for k, _ in r["reads"].get(x, []))}
        outl = {x for x in c - full if any(k == "outline" for k, _ in r["reads"].get(x, []))}
        absd = {x for x in c - full - outl if r["reads"].get(x)}
        secs = [len({s for k, s in r["reads"][x] if k in FULL}) for x in full]
        rows.append(
            {
                "proj": alias[r["proj"]],
                "ts": r["ts"],
                "mode": r["mode"],
                "cited": len(c),
                "full": len(full),
                "outline": len(outl),
                "abs": len(absd),
                "none": len(c - full - outl - absd),
                "secs": secs,
                # full-text-read papers whose only full-text read was a WebFetch (a small model's answer, not the text)
                "wf_only": sum(1 for x in full if {k for k, _ in r["reads"].get(x, []) if k in FULL} == {"pdf_fetch"}),
                "unmatched_full": r["unmatched_full"],
            }
        )
    for era, pred in (
        ("all", lambda x: True),
        ("before #512 (<2026-11-20)", lambda x: x["ts"] < "2026-11-20"),
        ("after #512 (>=2026-11-20)", lambda x: x["ts"] >= "2026-11-20"),
        ("harness repo only", lambda x: x["proj"] == "H"),
    ):
        sub = [x for x in rows if pred(x)]
        if not sub:
            continue
        C = sum(x["cited"] for x in sub)
        secs = [s for x in sub for s in x["secs"]]
        shares = [x["full"] / x["cited"] for x in sub]
        print(f"\n{era}: runs {len(sub)}; newly cited papers {C}")
        print(
            f"  full text read in-run {share(sum(x['full'] for x in sub), C)}; outline only {share(sum(x['outline'] for x in sub), C)}; abstract/landing only {share(sum(x['abs'] for x in sub), C)}; no read of that id in-run {share(sum(x['none'] for x in sub), C)}"
        )
        print(
            f"  per-run full-text share: median {statistics.median(shares):.2f}; runs at 0: {sum(1 for s in shares if s == 0)}; at 1: {sum(1 for s in shares if s == 1)}; runs with unmatched full-text reads (local PDF etc.): {sum(1 for x in sub if x['unmatched_full'])}"
        )
        wf = sum(x["wf_only"] for x in sub)
        print(
            f"  of which the only full-text read was a WebFetch (model answer): {wf}; without them {share(sum(x['full'] for x in sub) - wf, C)}"
        )
        gap = sum(min(x["unmatched_full"], x["cited"] - x["full"]) for x in sub)
        print(
            f"  upper bound if every id-less full-text read (local PDF, publisher page) covered another cited paper: {share(sum(x['full'] for x in sub) + gap, C)}"
        )
        if secs:
            print(
                f"  distinct sections/passages per full-text-read paper: median {statistics.median(secs)}, mean {statistics.mean(secs):.2f}, max {max(secs)}; exactly 1: {sum(1 for s in secs if s == 1)}/{len(secs)}"
            )
    print("\nper run (project, date, mode, cited, full, abstract-only, unmatched full reads):")
    for x in sorted(rows, key=lambda x: x["ts"]):
        print(
            f"  {x['proj']} {x['ts']} {x['mode']:5} cited {x['cited']:3} full {x['full']:3} abs {x['abs']:3} none {x['none']:2} id-less-full {x['unmatched_full']}"
        )
    print("\n=== cite-check inside researcher runs (problems = FAIL lines; 'note' lines excluded)")
    rs = [r for r in all_runs if r["type"] == "researcher"]
    cc = [c for r in rs for c in r["citecheck"]]
    probs = collections.Counter()
    for c in cc:
        probs.update(c["probs"])
    print(
        f"invocations {len(cc)} in {sum(1 for r in rs if r['citecheck'])}/{len(rs)} runs; problem lines by kind: {dict(probs.most_common())}"
    )
    last = [r["citecheck"][-1]["counts"] for r in rs if r["citecheck"] and r["citecheck"][-1]["counts"]]
    agg = [sum(c[i] for cs in last for c in cs) for i in range(4)]
    print(
        f"runs whose last cite-check printed per-note claim counts: {len(last)}; summed: claims {agg[0]}, quoted {agg[1]}, abstract-only {agg[2]}, in full text {agg[3]}"
    )
    eps = [e for r in rs for e in r["episodes"]]
    print(
        f"episodes (a check with a quote-rule problem): {len(eps)}; kinds {dict(sum((collections.Counter(e['kinds']) for e in eps), collections.Counter()))}"
    )
    if eps:
        print(
            f"  resolved by: a full-text read before the next check {sum(e['fulltext_read_between'] for e in eps)}; re-read the failing paper {sum(e['reread_failing_paper'] for e in eps)}; edits without any full-text read {sum(1 for e in eps if e['edits'] and not e['fulltext_read_between'])}; added `abstract-only` {sum(e['added_abstract_only'] for e in eps)}; SOURCED->BELIEVED {sum(e['relabelled_believed'] for e in eps)}; never rechecked {sum(1 for e in eps if not e['rechecked'])}"
        )
    aud = [r for r in all_runs if r["type"] == "research-auditor"]
    print(f"\n=== research-auditor: {len(aud)} runs")
    print(
        f"runs with no full-text call {sum(1 for r in aud if not any(r['kinds'][k] for k in FULL))}; with no section-level call {sum(1 for r in aud if not (r['kinds']['section'] + r['kinds']['search_text']))}; papers read in full per run median {statistics.median([sum(1 for x in r['reads'].values() if any(k in FULL for k, _ in x)) for r in aud])}; runs running cite-check {sum(1 for r in aud if r['citecheck'])}"
    )
    if "--json" in sys.argv:
        with open(sys.argv[sys.argv.index("--json") + 1], "w") as fh:
            json.dump({"rows": rows, "episodes": eps}, fh, indent=1)


if __name__ == "__main__":
    main()
