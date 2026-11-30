"""Summarise measure.py's JSON lines: papers by reading grade, overall, by field and by publisher (DOI prefix).

Grades, by what a claim can rest on:
- structured: tables, math and algorithms survive (arXiv LaTeXML HTML, JATS XML, or LaTeX source on arXiv);
- prose: a PDF or a page's extracted text: prose quotes check, tables and math lose layout;
- abstract: no full text reached (paywalled, blocked, or no copy anywhere a script may fetch).
`python summarise.py <out.jsonl> [<baseline.jsonl>]`: with a baseline, the before/after comparison first (#706).
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

PREFIX = {
    "10.1109": "IEEE",
    "10.1145": "ACM",
    "10.1016": "Elsevier",
    "10.1007": "Springer",
    "10.1038": "Nature",
    "10.1002": "Wiley",
    "10.1111": "Wiley",
    "10.1371": "PLOS",
    "10.3390": "MDPI",
    "10.1080": "T&F",
    "10.1177": "SAGE",
    "10.1093": "OUP",
    "10.1017": "CUP",
    "10.1103": "APS",
    "10.1021": "ACS",
    "10.1126": "Science",
    "10.48550": "arXiv",
    "10.1101": "bioRxiv/medRxiv",
    "10.3389": "Frontiers",
    "10.1186": "BMC",
    "10.1136": "BMJ",
    "10.1001": "JAMA",
    "10.1056": "NEJM",
    "10.1037": "APA",
    "10.1257": "AEA",
    "10.3386": "NBER",
    "10.1039": "RSC",
    "10.1073": "PNAS",
    "10.1088": "IOP",
}


def grade(r: dict) -> str:
    if r.get("latex") == "latex" or r["kind"] in ("arxiv-html", "jats-xml"):
        return "structured"
    if r["kind"] in ("none", "no-id"):
        return "abstract"
    if r["kind"] == "transient":
        return "transient"
    return "prose"


def publisher(r: dict) -> str:
    if r.get("arxiv") and not r.get("doi"):
        return "arXiv"
    return PREFIX.get(r.get("doi", "").split("/")[0], "other") if r.get("doi") else "no DOI"


def table(title: str, groups: dict[str, list[dict]]) -> None:
    print(f"\n| {title} | papers | structured | prose | abstract | transient |\n|---|---|---|---|---|---|")
    for name, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        g = Counter(grade(r) for r in rs)
        n = len(rs)
        cells = " | ".join(f"{g[k]} ({100 * g[k] / n:.0f}%)" for k in ("structured", "prose", "abstract", "transient"))
        print(f"| {name} | {n} | {cells} |")


def compare(before: list[dict], after: list[dict]) -> None:
    """Before/after on the papers both runs hold: the grades side by side, the grade moves, and each changed paper's
    before -> after source, so a gain is traced to its cause (#706)."""
    old = {r["key"]: r for r in before}
    both = [r for r in after if r["key"] in old]
    print(
        f"\n{len(both)} papers in both runs ({len(after) - len(both)} only after, {len(old) - len(both)} only before)"
    )
    print("\n| run | structured | prose | abstract | transient |\n|---|---|---|---|---|")
    for name, rs in (("before", [old[r["key"]] for r in both]), ("after", both)):
        g = Counter(grade(r) for r in rs)
        cells = " | ".join(
            f"{g[k]} ({100 * g[k] / len(rs):.0f}%)" for k in ("structured", "prose", "abstract", "transient")
        )
        print(f"| {name} | {cells} |")
    moves = Counter(f"{grade(old[r['key']])} -> {grade(r)}" for r in both if grade(old[r["key"]]) != grade(r))
    print("\ngrade moves:", dict(moves))
    for r in both:
        b = old[r["key"]]
        if (b["kind"], b.get("url", "")) != (r["kind"], r.get("url", "")):
            print(
                f"- {b['field']} {r['doi'] or r.get('by_id') or r['arxiv']}: {b['kind']} {b.get('url', '')[:70]}"
                f" ({b.get('why', '')[:70]}) -> {r['kind']} {r.get('url', '')[:70]} ({r.get('why', '')[:70]})"
            )


def main() -> None:
    rs = [json.loads(x) for x in Path(sys.argv[1]).read_text().splitlines()]
    if len(sys.argv) > 2:  # `summarise.py <after.jsonl> <before.jsonl>`
        compare([json.loads(x) for x in Path(sys.argv[2]).read_text().splitlines()], rs)
    table("all", {"all": rs})
    by_field, by_pub = defaultdict(list), defaultdict(list)
    for r in rs:
        by_field[r["field"]].append(r)
        by_pub[publisher(r)].append(r)
    table("field", by_field)
    table("publisher (DOI prefix)", by_pub)
    print("\nkinds:", dict(Counter(r["kind"] for r in rs)))
    print("arXiv e-print:", dict(Counter(r["latex"] for r in rs if "latex" in r)))
    ab = [r for r in rs if grade(r) == "abstract"]
    print("OpenAlex/S2 named an open-access link but none was read:", sum(r["oa_url"] for r in ab), "of", len(ab))
    reasons = Counter()
    for r in ab:
        w = r.get("why", "")
        reasons[
            "HTTP 403"
            if "403" in w
            else "HTTP 418/429"
            if ("418" in w or "429" in w)
            else "not a full paper (landing page)"
            if "not a full paper" in w
            else "unreadable PDF"
            if "unreadable" in w
            else "no open-access copy"
            if "no open-access" in w or not w
            else "no record"
            if "no record" in w
            else "other"
        ] += 1
    print("why abstract-only:", dict(reasons))
    by_id = [r for r in rs if r.get("by_id")]  # #706: a result without DOI or arXiv id, asked by W-id or S2 id
    print("asked by W-id or S2 id:", len(by_id), "graded", dict(Counter(grade(r) for r in by_id)))
    print("full texts read from Europe PMC:", sum("europepmc" in r.get("url", "") for r in rs))


if __name__ == "__main__":
    main()
