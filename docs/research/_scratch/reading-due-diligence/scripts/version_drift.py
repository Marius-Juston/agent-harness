"""#708 r2 (G1 b): would the strict quote rule have caught r1's superseded-version claim (software-discovery.md:68)?

The note (commit 39187e9, 2026-10-13) took 4.62-6.10 % and 127 names from arXiv 2605.17062 when v3 (2026-08-09) was
current; v4 (2026-11-09) withdrew both. cite-check checks a quote against the full text dev lit fetches today
(the unversioned arXiv HTML: the latest version). Looks up the v3 abstract's phrases (from the v3 abs page, fetched
2026-11-30) in today's full text with cite-check's own matcher.

Usage: uv run python docs/research/_scratch/reading-due-diligence/scripts/version_drift.py
"""

from devkit import fulltext, lit

V3 = [
    "we measure overall hallucination rates between 4.62% (Claude Haiku 4.5) and 6.10% (GPT-5.4-mini)",
    "we identify a set of 127 package names (109 on PyPI, 18 on npm) that all five evaluated models invent identically",
]
ft, why = lit.client().full_text("2605.17062")
print(ft.url if ft else why, ft.words() if ft else "")
for q in V3:
    print(f"v3 phrase in today's full text: {fulltext.contains(ft.whole(), q)}: {q[:60]!r}")
for probe in ("127", "4.62"):
    hits = [h for h, t in ft.sections if probe in t]
    print(f"{probe!r} appears in sections: {hits}")
