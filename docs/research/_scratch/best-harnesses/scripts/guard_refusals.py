"""Count Bash tool calls and PreToolUse:Bash hook refusals in Claude Code transcripts under the given dirs."""

import collections
import json
import pathlib
import re
import sys

bash, refused, reasons, files = 0, 0, collections.Counter(), 0
first, last = None, None


def blocks(entry: dict) -> list[dict]:
    content = (entry.get("message") or {}).get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


for d in sys.argv[1:]:
    for p in pathlib.Path(d).rglob("*.jsonl"):
        files += 1
        for line in p.open(errors="replace"):
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                e = {}
            if ts := e.get("timestamp"):
                first, last = min(first or ts, ts), max(last or ts, ts)
            for b in blocks(e):
                if b.get("type") == "tool_use" and b.get("name") == "Bash":
                    bash += 1
                if b.get("type") == "tool_result" and b.get("is_error"):
                    t = b.get("content")
                    if isinstance(t, list):
                        t = " ".join(x.get("text", "") for x in t if isinstance(x, dict))
                    t = str(t)
                    if t.startswith("PreToolUse:Bash hook error"):
                        refused += 1
                        r = re.sub(r"^PreToolUse:Bash hook error: \[[^\]]*\]: (Blocked by project rule: )?", "", t)
                        reasons[" ".join(r.split()[:6])] += 1
print(f"files {files}  span {first} .. {last}")
print(f"Bash tool_use {bash}  PreToolUse:Bash refusals {refused}  rate {refused / bash:.4f}")
for r, n in reasons.most_common(12):
    print(n, r)
