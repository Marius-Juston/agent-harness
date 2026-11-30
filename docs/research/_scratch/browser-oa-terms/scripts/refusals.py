"""Count the HTTP 403 / 202 refusals in #706's reach measurement, by host.

Usage: python refusals.py <reach.jsonl>
reach.jsonl is the 191-paper measurement of #706 (one JSON object per paper; a refused fetch appears in "why" as
"<url>: HTTP <code>"). Prints each refused (paper, kind, host, code, url) and the counts per code, host and paper.
"""

import json
import re
import sys
from collections import Counter
from urllib.parse import urlparse

hits = []
with open(sys.argv[1], encoding="utf-8") as fh:
    for line in fh:
        r = json.loads(line)
        for url, code in re.findall(r"(https?://\S+?): HTTP (403|202)", r.get("why") or ""):
            hits.append((r.get("doi") or r["key"], r["kind"], urlparse(url).hostname, code, url))

for h in hits:
    print(*h, sep=" | ")
print()
print("refusals:", len(hits), dict(Counter(h[3] for h in hits)))
print("papers with a refusal:", len({h[0] for h in hits}))
print("of them abstract-only (kind=none):", len({h[0] for h in hits if h[1] == "none"}))
print("by host and code:")
for (host, code), n in sorted(Counter((h[2], h[3]) for h in hits).items(), key=lambda x: -x[1]):
    print(f"  {host} {code}: {n}")
