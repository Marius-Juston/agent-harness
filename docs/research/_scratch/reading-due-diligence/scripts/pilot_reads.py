"""#708 r2 G2: what an auditor transcript read, per paper, and what the run cost.

Prints, for each arXiv id given, the tool calls that fetched it (`dev lit read --section <s>`, an outline, `dev lit get`,
an MCP section read), the calls that touched paths outside the audited checkout (void check), and turns, tokens and wall
time. A loop such as `for id in A B; do dev lit read $id --section abstract` is credited to every id it lists.

Usage: python -I pilot_reads.py <transcript.jsonl> <checkout-path> <arxiv-id>...
"""

import json
import re
import sys


def main() -> None:
    path, checkout, ids = sys.argv[1], sys.argv[2], sys.argv[3:]
    with open(path, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    calls, seen, usage, stamps = [], set(), {}, []
    for r in rows:
        if r.get("timestamp"):
            stamps.append(r["timestamp"])
        if r.get("type") != "assistant":
            continue
        m = r["message"]
        if m.get("usage"):
            usage[m.get("id")] = m["usage"]
        for c in m.get("content", []):
            if c.get("type") == "tool_use" and c["id"] not in seen:
                seen.add(c["id"])
                calls.append((c["name"], json.dumps(c["input"])))
    for pid in ids:
        reads = []
        for i, (name, inp) in enumerate(calls, 1):
            if pid not in inp:
                continue
            secs = re.findall(r"--section\s+('[^']*'|\\\"[^\"]*\\\"|\S+)", inp)
            if name.startswith("mcp__arxiv__"):
                kind = name.removeprefix("mcp__arxiv__")
            elif "dev lit get" in inp:
                kind = "get(abstract)"
            elif "dev lit read" in inp:
                kind = "read " + (",".join(s.strip("'\\\"") for s in secs) if secs else "outline")
            else:
                kind = "mention"
            reads.append(f"#{i} {kind}")
        print(f"{pid}: {'; '.join(reads) or 'NOT FETCHED'}")
    outside = [
        (i, inp[:160])
        for i, (name, inp) in enumerate(calls, 1)
        if re.search(r"/home/[^\"' ]*/GitHub|software-discovery\.md|reading-due-diligence|find /", inp)
        and checkout not in inp.split("&&")[-1]
    ]
    print(f"calls outside the checkout or searching the filesystem: {len(outside)}")
    for i, s in outside:
        print(f"  #{i} {s}")
    tok = {
        k: sum((u.get(k) or 0) for u in usage.values())
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    }
    print(f"tool calls {len(calls)}, API turns {len(usage)}, tokens {tok}")
    print(f"first {min(stamps)} last {max(stamps)}")


if __name__ == "__main__":
    main()
