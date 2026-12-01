"""#729 DONE WHEN 3: how often is a cite-check section note false (the read happened, the receipt log missed it)?

Joins the live read-receipt logs (<git-common-dir>/devkit/receipts/*.jsonl, written by the harness-ops read_receipt.py
hook) to the researcher transcripts of the same window as remeasure.py (#741 merged .. END), by tool_use_id.

1. Coverage per call. A transcript call the hook should log (the hook's own `read_of` accepts it and the call
   returned text) is logged when a receipt carries its tool_use_id. Other paper reads (a compound `dev lit read`
   line, pdftotext, `--page`, `--find`) are out of the hook's scope by design and are counted by reason.
2. Section notes. For each SOURCED claim a run wrote (Write content / Edit new_string, devkit.citecheck.claims) that
   is located at a section, table, figure or page (not the abstract, no card, not read-from-plot), cite-check's own
   judge (devkit.receipts._served, dev lit's full text for the 80 % floor) is applied twice:
   - LOG: the receipts of the run's note branch, up to the run's end, as cite-check would have read them;
   - TRUTH: pseudo-receipts built from the reads in the run's transcript and its lead's (up to the run's end), the
     result text standing for the served text. Variant A maps only the channels the hook could log; variant B also
     credits a pdftotext of the paper as a whole-text read.
   A note is LOG-unserved; a false note is a note TRUTH serves. A branch with no log gets cite-check's single
   'no read receipts' note instead of per-claim notes: those claims are counted apart.

Prints COUNTS ONLY: no paper text, no quotes, no project names (H = this harness, P* = others).

Usage: uv run python -I docs/research/_scratch/reading-due-diligence/scripts/receipts_live.py [--hook <read_receipt.py>] [--coverage-only]
(run from the worktree root; --hook replays another version's scope, e.g. the one a project had installed)
"""

import collections
import dataclasses
import functools
import glob
import importlib.util
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.getcwd()]
import remeasure as RM  # noqa: E402  (patches transcripts.classify for --find / --page)
import transcripts as T  # noqa: E402
from synthesis_numbers import wilson  # noqa: E402

from devkit import citecheck as cc  # noqa: E402
from devkit import fulltext, lit, receipts  # noqa: E402

HOOK = sys.argv[sys.argv.index("--hook") + 1] if "--hook" in sys.argv else "plugins/harness-ops/scripts/read_receipt.py"
_spec = importlib.util.spec_from_file_location("read_receipt", HOOK)
H = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(H)
_spec = importlib.util.spec_from_file_location("read_receipt_now", "plugins/harness-ops/scripts/read_receipt.py")
HNOW = importlib.util.module_from_spec(_spec)  # this repository's hook: variant C simulates its scope
_spec.loader.exec_module(HNOW)


def epoch(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def common_dir(cwd: str) -> str | None:
    """<git-common-dir> of the checkout holding `cwd`, from the .git file or directory (no git call)."""
    d = Path(cwd)
    for p in (d, *d.parents):
        g = p / ".git"
        if g.is_dir():
            return str(g)
        if g.is_file():
            gitdir = Path(g.read_text().split("gitdir:", 1)[1].strip())
            cd = gitdir / "commondir"
            return str((gitdir / cd.read_text().strip()).resolve()) if cd.is_file() else str(gitdir)
    return None


@dataclasses.dataclass
class Call:
    id: str
    name: str
    inp: dict
    ts: float
    cwd: str
    branch: str
    err: bool = False
    out: str = ""


def parse(path: str) -> tuple[list[Call], str]:
    calls: dict[str, Call] = {}
    prompt, ts = "", 0.0
    with open(path) as fh:
        for line in fh:
            e = json.loads(line)
            ts = epoch(e["timestamp"]) if e.get("timestamp") else ts  # a few lines carry none: the last one seen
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
                if c.get("type") == "tool_use" and c.get("id") not in calls:
                    calls[c["id"]] = Call(c["id"], c.get("name", ""), c.get("input") or {}, ts,
                                          e.get("cwd", ""), e.get("g" + "itBranch", ""))  # fmt: skip
                elif c.get("type") == "tool_result" and c.get("tool_use_id") in calls:
                    k = calls[c["tool_use_id"]]
                    k.err, k.out = bool(c.get("is_error")), T.text_of(c.get("content"))
    return list(calls.values()), prompt


def load_logs(dirs: set[str]) -> tuple[dict, dict]:
    """(tool_use_id -> (log file, record), log file -> [(t, Receipt)]) over every receipt log in `dirs`."""
    by_id, by_file = {}, collections.defaultdict(list)
    for d in sorted(dirs):
        for f in sorted(glob.glob(os.path.join(d, "devkit", "receipts", "*.jsonl"))):
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        rec = json.loads(line)
                        r = receipts.Receipt(str(rec["paper"]), str(rec["channel"]), str(rec.get("section") or ""),
                                             str(rec["heading"]), int(rec["chars"]), str(rec["text"]))  # fmt: skip
                    except (ValueError, KeyError, TypeError):
                        continue
                    by_file[f].append((float(rec.get("t", 0)), r))
                    if rec.get("tool_use_id"):
                        by_id[rec["tool_use_id"]] = (f, rec)
    return by_id, by_file


def failed(k: Call) -> bool:
    return k.err or bool(re.match(r"\s*(error|no full text|\{\"status\": \"error)", k.out[:200], re.I))


def pseudo(k: Call, variant: str) -> receipts.Receipt | None:
    """The receipt a read in a transcript stands for (TRUTH); None when it is no paper read."""
    if failed(k) or not k.out.strip():
        return None
    kind, pid, sec = T.classify(k.name, k.inp)
    if k.name.startswith("mcp__arxiv__"):
        tool = k.name.removeprefix("mcp__arxiv__")
        pid = H.paper_id(str(k.inp.get("paper_id") or ""))
        if tool not in H.MCP_READS or not pid:
            return None
        channel = f"mcp-{tool}"
        sec = str(k.inp.get("section_id") or k.inp.get("query") or "")
    elif k.name == "Bash" and kind in ("section", "outline", "abstract", "find", "page") and pid:
        cmd = k.inp.get("command", "")
        channel = {"find": "lit-find", "page": "lit-page"}.get(kind) or (
            "lit-latex" if "--source" in cmd else "lit-section" if kind in ("section", "abstract") else "lit-outline"
        )
    elif k.name == "Bash" and kind == "pdftotext" and pid and variant == "B":
        channel = "mcp-read_paper"  # a whole text: the same floor against dev lit's whole text
    elif k.name == "WebFetch" and pid:
        channel = "webfetch"
    else:
        return None
    text = k.out
    return receipts.Receipt(pid, channel, sec, text.lstrip().split("\n", 1)[0].strip()[:200], len(text), text)


def in_scope(k: Call, hook=None) -> bool:
    """The hook would log this call: its read_of accepts it and the call returned text."""
    try:
        read = (hook or H).read_of({"tool_name": k.name, "tool_input": k.inp})
    except Exception:  # a replayed hook version may not parse every input
        read = None
    return bool(read) and not k.err and bool(k.out.strip())


def shape(cmd: str) -> str:
    """What makes a `dev lit read` line compound, coarsely (the first that applies)."""
    n = len(re.findall(r"dev\s+lit\s+read\b", cmd))
    if re.search(r"\bfor\b.*\bdo\b|\bwhile\b", cmd, re.S):
        return "a loop"
    if n > 1:
        return "several reads in one line"
    if re.search(r"[^2]>|>>", cmd.replace("2>&1", "").replace("2>/dev/null", "")):
        return "a redirection to a file"
    if "2>/dev/null" in cmd:
        return "stderr to /dev/null"
    if re.search(r"\|", cmd.replace("||", "")):
        return "a pipe the hook refuses (several filters, awk, python, ...)"
    if re.search(r";|&&|\n", cmd):
        return "another command before or after it"
    return "other"


def why_out(k: Call) -> str | None:
    """Why a paper read the hook does not log is out of its scope; None when it is no paper read."""
    kind, _, _ = T.classify(k.name, k.inp)
    if failed(k) or kind not in (*T.ANY_READ, "find", "page"):
        return None
    if k.name == "Bash":
        cmd = k.inp.get("command", "")
        if kind in ("find", "page"):
            return f"dev lit read --{kind}"
        if kind == "pdftotext":
            return "pdftotext"
        if re.search(r"dev\s+lit\s+read", cmd):
            return "dev lit read in a compound line: " + shape(cmd)
        return "other bash"
    if k.name == "WebFetch":
        return "WebFetch of a non-paper URL (publisher page, PDF host)"
    return f"{k.name} (no paper id)"


def pct(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.0f} % [{100 * lo:.0f}, {100 * hi:.0f}])" if n else f"{k}/0"


def main() -> None:
    runs = []
    for proj, meta, path in T.runs():
        if meta.get("agentType") != "harness-ops:researcher":
            continue
        first, last = RM.span(path)
        if not (first >= RM.CUT and last < RM.END):
            continue
        calls, prompt = parse(path)
        if not calls or "#708" in prompt[:200]:
            continue
        lead = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(path))), path.split("/")[-3] + ".jsonl")
        runs.append((proj, path, calls, lead))
    dirs = {d for _, _, calls, _ in runs for k in calls if k.cwd and (d := common_dir(k.cwd))}
    by_id, by_file = load_logs(dirs)
    projs = sorted({r[0] for r in runs}, key=lambda s: (s != T.HARNESS_DIR, s))
    alias = {p: ("H" if p == T.HARNESS_DIR else f"P{i}") for i, p in enumerate(projs)}
    first = {}  # project -> the first receipt any of its runs' calls got: the hook was on from then
    for proj, _, calls, _ in runs:
        ts = [k.ts for k in calls if k.id in by_id]
        if ts:
            first[proj] = min(first.get(proj, ts[0]), *ts)
    print(f"hook replayed: {'repository version' if '--hook' not in sys.argv else 'given version'}")
    print(
        f"researcher runs in the window: {len(runs)}; receipt logs read: {len(by_file)} files, {len(by_id)} receipts with a tool_use_id"
    )

    # 1. coverage per call
    cov = collections.Counter()
    out_why = collections.Counter()
    miss_kind = collections.Counter()
    eligible = []
    for proj, path, calls, lead in runs:
        on = (
            proj in first and min(k.ts for k in calls) >= first[proj] - 600
        )  # hook on at the run's start (10 min slack)
        cov["runs, hook on" if on else "runs, hook not yet on"] += 1
        if not on:
            continue
        eligible.append((proj, path, calls, lead))
        for k in calls:
            if in_scope(k):
                cov["in-scope reads"] += 1
                if k.id in by_id:
                    cov["  logged"] += 1
                else:
                    miss_kind[k.name if k.name != "Bash" else "Bash dev lit read"] += 1
            elif k.id in by_id:
                cov["logged though out of the replayed scope (an older hook's scope)"] += 1
            elif w := why_out(k):
                out_why[w] += 1
    print("\n== 1. coverage per call (runs with the hook on)")
    for k, v in cov.items():
        print(f"  {k}: {v}")
    print(f"  in-scope reads logged: {pct(cov['  logged'], cov['in-scope reads'])}; misses by tool {dict(miss_kind)}")
    print(f"  paper reads out of the hook's scope, by reason: {dict(out_why.most_common())}")
    per_proj = collections.Counter(alias[p] for p, *_ in eligible)
    print(f"  eligible runs per project: {dict(per_proj)}")

    if "--coverage-only" in sys.argv:
        return
    # 2. section notes
    client = lit.client()

    @functools.cache
    def ft_of(ident: str) -> "fulltext.FullText | None":
        try:
            return client.full_text(ident)[0]
        except (lit.SourceError, OSError):
            return None

    lead_calls = {}
    tally = {v: collections.Counter() for v in ("A", "B", "C")}
    per_run = []
    for proj, _path, calls, lead in eligible:
        run_end = max(k.ts for k in calls)
        writes = [k for k in calls if k.name in ("Write", "Edit", "MultiEdit") and "docs/research" in k.inp.get("file_path", "")
                  and k.inp.get("file_path", "").endswith(".md")]  # fmt: skip
        if not writes:
            continue
        found, seen = [], set()
        for k in writes:
            new = k.inp.get("content", "") + k.inp.get("new_string", "")
            new += "".join(e.get("new_string", "") for e in k.inp.get("edits", []) or [])
            for c in cc.claims(Path(k.inp["file_path"]), new):
                if not c.locator or c.abstract() or c.card or "read-from-plot" in c.tags:
                    continue
                sig = (receipts.key(c.ident), c.locator, c.quotes())
                if sig not in seen:
                    seen.add(sig)
                    found.append(c)
        if not found:
            continue
        print(f"  [progress] run {len(per_run) + 1}: {len(found)} located claims", file=sys.stderr, flush=True)
        checks = [k for k in calls if k.name == "Bash" and "cite-check" in k.inp.get("command", "")]
        anchor = checks[-1] if checks else writes[-1]
        cdir = common_dir(anchor.cwd)
        logf = os.path.join(cdir, "devkit", "receipts", receipts.log_file(anchor.branch).name) if cdir else ""
        files = [f for f in (logf.removesuffix(".jsonl") + ".1.jsonl", logf) if f in by_file]
        log = collections.defaultdict(list)
        for f in files:
            for t, r in by_file[f]:
                if t <= run_end + 60:
                    log[receipts.key(r.paper)].append(r)
        if lead not in lead_calls:
            lead_calls[lead] = parse(lead)[0] if os.path.exists(lead) else []
        mine = [*calls, *[k for k in lead_calls[lead] if k.ts <= run_end]]
        sim = collections.defaultdict(list)  # variant C: the run's reads this repository's hook would have logged
        for k in calls:
            if k.id not in by_id and in_scope(k, HNOW) and (r := pseudo(k, "A")):
                sim[receipts.key(r.paper)].append(r)
        row = {"proj": alias[proj], "claims": len(found), "has_log": bool(files)}
        for v in ("A", "B", "C"):
            vlog = log if v != "C" else {x: log.get(x, []) + sim.get(x, []) for x in {*log, *sim}}
            vfiles = files or (v == "C" and bool(sim))
            truth = collections.defaultdict(list)
            for k in mine:
                if r := pseudo(k, v):
                    truth[receipts.key(r.paper)].append(r)
            t = tally[v]
            for c in found:
                key, ft, qs = receipts.key(c.ident), ft_of(c.ident), c.quotes()
                truly = any(receipts._served(r, c.locator, ft, qs) for r in truth.get(key, []))
                t["located claims"] += 1
                if not vfiles:
                    t["  on a branch with no log (one 'no receipts' note)"] += 1
                    t["  of which a read in the transcripts served it"] += truly
                    continue
                logged = any(receipts._served(r, c.locator, ft, qs) for r in vlog.get(key, []))
                t["  on a branch with a log"] += 1
                t["    section notes (no logged read served it)"] += not logged
                t["    false notes (a transcript read served it)"] += (not logged) and truly
                t["    served in the log, not in the transcripts (another agent's read)"] += logged and not truly
                t["    no log read and no transcript read of the paper"] += (not vlog.get(key)) and not truth.get(key)
                row[f"notes{v}"] = row.get(f"notes{v}", 0) + (not logged)
                row[f"false{v}"] = row.get(f"false{v}", 0) + ((not logged) and truly)
        row["has_logC"] = bool(files or sim)
        per_run.append(row)
    print("\n== 2. section notes (claims a run wrote, located at a section, table, figure or page)")
    print(f"  runs with such a claim: {len(per_run)}; with a log on the note's branch: {sum(r['has_log'] for r in per_run)}"
          f"; per project {dict(collections.Counter(r['proj'] for r in per_run))}")  # fmt: skip
    for v, label in (
        ("A", "hook-shaped channels only"),
        ("B", "+ pdftotext as a whole-text read"),
        ("C", "as A, the log simulated with this repository's hook scope"),
    ):
        t = tally[v]
        print(f"  variant {v} ({label}):")
        for k, n in t.items():
            print(f"    {k}: {n}")
        notes, false = (
            t["    section notes (no logged read served it)"],
            t["    false notes (a transcript read served it)"],
        )
        print(f"    false share of section notes: {pct(false, notes)}")
        runs_v = [r for r in per_run if r["has_logC" if v == "C" else "has_log"] and r.get(f"notes{v}")]
        if runs_v:
            print(
                f"    runs with a note: {len(runs_v)}; runs with a false note: {sum(1 for r in runs_v if r.get(f'false{v}'))}"
            )
    print("\nper run (project, located claims, log on branch, notes A, false A, notes B, false B, notes C, false C):")
    for r in per_run:
        print(f"  {r['proj']} {r['claims']:3} {'log' if r['has_log'] else 'none':4} "
              f"{r.get('notesA', 0):3} {r.get('falseA', 0):3} {r.get('notesB', 0):3} {r.get('falseB', 0):3}"
              f" {r.get('notesC', 0):3} {r.get('falseC', 0):3}")  # fmt: skip


if __name__ == "__main__":
    main()
