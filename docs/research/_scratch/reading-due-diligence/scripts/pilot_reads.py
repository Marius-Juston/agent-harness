"""#708 r2 G2: what an auditor transcript read, per paper, and what the run cost.

Prints, for each arXiv id given, the tool calls that fetched it (`dev lit read --section <s>`, an outline, `dev lit get`,
an MCP section read), and turns, tokens, wall time and list-price cost. A loop such as
`for id in A B; do dev lit read $id --section abstract` is credited to every id it lists.

Void check: every absolute path in any tool input that is not under the audited checkout, with the calls that name it
and whether a call looks like a write to it (Write/Edit, mkdir, `>`, `-o`, `tee`, `cp`, `mv`); and, for each
`--flag NAME` (an answer key's file name, the pilot's original note), every tool input and every tool result that
contains it. A path only in a tool result (an `ls` listing) is reported through `--flag`, not as a path.

Usage: uv run python pilot_reads.py <transcript.jsonl> <checkout-path> [--flag NAME]... <arxiv-id>...
"""

import json
import re
import sys


def main() -> None:
    path, checkout, rest = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3:]
    flags = [rest[i + 1] for i, a in enumerate(rest) if a == "--flag"]
    ids = [a for i, a in enumerate(rest) if a != "--flag" and (i == 0 or rest[i - 1] != "--flag")]
    with open(path, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    calls, seen, usage, stamps, results = [], set(), {}, [], []
    for r in rows:
        if r.get("timestamp"):
            stamps.append(r["timestamp"])
        content = (r.get("message") or {}).get("content")
        if r.get("type") == "user" and isinstance(content, list):
            results += [json.dumps(c.get("content")) for c in content if c.get("type") == "tool_result"]
        if r.get("type") != "assistant":
            continue
        m = r["message"]
        if m.get("usage"):
            usage[m.get("id")] = {**m["usage"], "_model": m.get("model", "")}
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
    void_check(calls, results, checkout, flags)
    tok = {
        k: sum((u.get(k) or 0) for u in usage.values())
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    }
    print(f"tool calls {len(calls)}, API turns {len(usage)}, tokens {tok}")
    print(f"first {min(stamps)} last {max(stamps)}")
    print(f"priced at devkit's list prices (config.PRICES, by model, cache writes by TTL): ${price(usage):.2f}")


PATH = re.compile(r"(?<![\w.~$:/])(/(?:[\w.@%+~-]+/?)+)")
WRITE = r"(?:mkdir(?:\s+-p)?|>>?|-o|--output|tee|cp|mv)\s+[\"']?"


def void_check(calls: list, results: list, checkout: str, flags: list) -> None:
    """Print every absolute path outside the checkout that a tool input names, and every hit of a flagged name."""
    seen: dict[str, list[str]] = {}
    for i, (name, inp) in enumerate(calls, 1):
        text = json.loads(inp)
        text = " ".join(str(v) for v in text.values()) if isinstance(text, dict) else str(text)
        for p in set(PATH.findall(text)):
            p = p.rstrip("/")
            if p == checkout or p.startswith(checkout + "/") or p in ("/dev/null",):
                continue
            wrote = name in ("Write", "Edit") or re.search(WRITE + re.escape(p), text)
            seen.setdefault(p, []).append(f"#{i}{' WRITE' if wrote else ''}")
    roots = [f"#{i}" for i, (_, inp) in enumerate(calls, 1) if re.search(r"\bfind\s+/(?:\s|\\)", inp)]
    print(f"filesystem-wide searches (`find /`): {roots}")
    print(f"absolute paths outside the checkout named in tool inputs: {len(seen)}")
    for p, where in sorted(seen.items()):
        print(f"  {p}: {', '.join(where)}")
    for f in flags:
        ins = [f"#{i}" for i, (_, inp) in enumerate(calls, 1) if f in inp]
        outs = sum(f in r for r in results)
        print(f"flag {f!r}: in {len(ins)} tool inputs {ins}; in {outs} tool results")


def price(usage: dict) -> float:
    """List-price $ of the run's API turns; a model devkit does not price counts $0."""
    try:
        from devkit.config import PRICES
    except ImportError:  # run outside the project's environment
        return float("nan")
    total = 0.0
    for u in usage.values():
        p = PRICES.get(u.get("_model", ""), {})
        if not p:
            continue
        cc = u.get("cache_creation") or {}
        w5 = cc.get("ephemeral_5m_input_tokens", u.get("cache_creation_input_tokens") or 0)
        w1 = cc.get("ephemeral_1h_input_tokens", 0)
        total += (
            (u.get("input_tokens") or 0) * p["input"]
            + w5 * p["cache_write_5m"]
            + w1 * p["cache_write_1h"]
            + (u.get("cache_read_input_tokens") or 0) * p["cache_read"]
            + (u.get("output_tokens") or 0) * p["output"]
        ) / 1e6
    return total


if __name__ == "__main__":
    main()
