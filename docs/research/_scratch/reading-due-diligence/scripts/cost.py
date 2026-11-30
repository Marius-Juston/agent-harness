"""#708 r2 (G1 e): what reading costs in a researcher run today, from the transcripts' own usage records.

Per researcher run (not #708's own): the tokens the API reports (input, cache writes, cache reads, output, summed over
assistant messages, each message id once) and the context at the run's last message; and the size of what each kind of
read returned (characters of the tool result; ~4 characters a token, ASSUMED). Counts only.

Usage: uv run python -I docs/research/_scratch/reading-due-diligence/scripts/cost.py
"""

import collections
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import transcripts as T  # noqa: E402


def usage(path: str) -> tuple[dict, int]:
    tot, seen, last_ctx = collections.Counter(), set(), 0
    with open(path) as fh:
        for line in fh:
            e = json.loads(line)
            m = e.get("message")
            if not isinstance(m, dict) or m.get("role") != "assistant" or not m.get("usage"):
                continue
            if m.get("id") in seen:
                continue
            seen.add(m.get("id"))
            u = m["usage"]
            for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"):
                tot[k] += u.get(k) or 0
            last_ctx = (
                (u.get("input_tokens") or 0)
                + (u.get("cache_creation_input_tokens") or 0)
                + (u.get("cache_read_input_tokens") or 0)
            )
    return tot, last_ctx


def q(xs: list[float]) -> str:
    xs = sorted(xs)
    return f"n {len(xs)}, median {statistics.median(xs):,.0f}, p25 {xs[len(xs) // 4]:,.0f}, p75 {xs[3 * len(xs) // 4]:,.0f}"


def main() -> None:
    per_run, ctx_end, sizes = [], [], collections.defaultdict(list)
    for _proj, meta, path in T.runs():
        if meta.get("agentType") != "harness-ops:researcher":
            continue
        p = T.parse(path)
        if "#708" in p["prompt"][:200]:
            continue
        tot, last = usage(path)
        per_run.append(tot)
        ctx_end.append(last)
        for cid, name, inp in p["calls"]:
            kind, _pid, _sec = T.classify(name, inp)
            err, out = p["results"].get(cid, (False, ""))
            if err or not out:
                continue
            if kind in (
                "section",
                "outline",
                "abstract",
                "meta",
                "search",
                "search_text",
                "pdf_fetch",
                "pdftotext",
                "whole",
            ):
                sizes[kind].append(len(out))
    billed = [t["input_tokens"] + t["cache_creation_input_tokens"] + t["cache_read_input_tokens"] for t in per_run]
    print(f"researcher runs: {len(per_run)}")
    print(f"  input tokens processed per run (input + cache writes + cache reads): {q(billed)}")
    print(f"  cache writes per run: {q([t['cache_creation_input_tokens'] for t in per_run])}")
    print(f"  output tokens per run: {q([t['output_tokens'] for t in per_run])}")
    print(f"  context at the last message: {q(ctx_end)}")
    print("characters a read returned, by kind (tokens ~ chars / 4):")
    for k, v in sorted(sizes.items()):
        print(f"  {k:12} {q(v)}")


if __name__ == "__main__":
    main()
