"""#708 r2 (G1 d): why cite-check's claim parser sees 135 SOURCED paper claims for 309 arXiv / DOI links on main.

Replays devkit.citecheck.claims' own walk (same blocks, groups, segments and label rule) and records, for every arXiv or
DOI link occurrence in a merged note, why it did or did not become a SOURCED claim; then, for every SOURCED label, what
(if anything) it is attached to. Counts only.

Usage (from the worktree root): uv run python docs/research/_scratch/reading-due-diligence/scripts/link_gap.py
"""

import collections
import re
from pathlib import Path
from urllib.parse import urlsplit

from devkit import citecheck as cc

NOTES = sorted(p for p in Path("docs/research").glob("*.md") if p.name != "INDEX.md")
RAW_PAPER = re.compile(r"\]\((https?://(?:arxiv\.org/(?:abs|pdf|html)/|(?:dx\.)?doi\.org/10\.)[^)]*)\)", re.I)
SOURCES_HEAD = re.compile(r"^#{1,3}\s+(?:\d+\.\s*)?(Sources|References|Bibliography|Sources fetched)\b", re.I | re.M)


def section_of(text: str, line: int) -> str:
    """'sources' when `line` is under a Sources / References heading, else 'body'."""
    head = "body"
    for i, ln in enumerate(text.splitlines(), 1):
        if i > line:
            break
        if ln.startswith("#"):
            head = "sources" if SOURCES_HEAD.match(ln) else "body"
    return head


def main() -> None:
    why = collections.Counter()
    by_note = collections.defaultdict(collections.Counter)
    raw_total = 0
    sourced_labels = 0
    label_attach = collections.Counter()
    body_kind = collections.Counter()
    for p in NOTES:
        raw = p.read_text(encoding="utf-8")
        raw_total += len(RAW_PAPER.findall(raw))
        text = re.sub(r"`(abstract-only|single-source)`", r"\1", cc.FENCE.sub(cc._blank, raw))
        text = cc.AGAINST.sub(lambda m: f"{m.group(1)}against:{' ' * len(m.group(2))}", text)
        nocode = cc.CODE.sub(cc._blank, text)
        # links inside code spans / fences are invisible to the parser
        code_links = len(RAW_PAPER.findall(raw)) - len(
            RAW_PAPER.findall(cc.CODE.sub(cc._blank, cc.FENCE.sub(cc._blank, raw)))
        )
        why["in code span or fence"] += code_links
        by_note[p.name]["in code span or fence"] += code_links
        for line, _last, block in cc._blocks(nocode):
            links = [m for m in cc.LINK.finditer(block) if cc.ARXIV.search(m.group(2)) or cc.DOI.search(m.group(2))]
            masked = cc._mask(block)
            groups = cc._groups(masked)
            labels = set(cc.LABEL.findall(cc.LINK.sub(" ", block)))
            where = section_of(text, line)
            sourced_labels += len(re.findall(r"\bSOURCED\b", cc.LINK.sub(" ", block)))
            prev_end = 0
            for i, m in enumerate(links):
                group = next((g for g in groups if g[0] < m.start() < g[1]), None)
                if group:
                    s, e = cc._segment(masked, group, m.start())
                    prev_end = max(prev_end, group[1])
                else:
                    s, e = prev_end, links[i + 1].start() if i + 1 < len(links) else len(block)
                    prev_end = e
                seg = cc.LINK.sub(" ", block[s:e])
                own = cc.LABEL.findall(seg)
                if own:
                    label, how = own[0], "label in its own segment"
                elif len(labels) == 1:
                    label, how = next(iter(labels)), "single label of the block"
                else:
                    label = ""
                    how = (
                        "no label in the block"
                        if not labels
                        else f"block has {len(labels)} labels, none in its segment"
                    )
                if label == "SOURCED":
                    k = f"parsed as SOURCED claim ({how})"
                elif label:
                    k = f"label {label} ({how})"
                else:
                    k = f"{how} [{where}]"
                if where == "body" and label != "SOURCED" and not label:
                    # what the unparsed body citation says: the 200 characters before the link, years removed
                    ctx = re.sub(r"\b(?:19|20)\d\d\b", "", cc.LINK.sub(" ", block[max(0, m.start() - 200) : m.start()]))
                    body_kind[
                        ("numeric" if re.search(r"\d", ctx) else "other")
                        + (
                            ", has a verbatim quote"
                            if cc.QUOTE.search(block[max(0, m.start() - 300) : m.end()])
                            else ""
                        )
                    ] += 1
                    if group and re.search(r";\s*SOURCED\b", block[group[0] : group[1]]):
                        body_kind["of which: label after a ';' in the same parenthesis (split off by _segment)"] += 1
                why[k] += 1
                by_note[p.name][k] += 1
        # SOURCED labels: what they are attached to (the segment's links)
        for _line, _last, block in cc._blocks(nocode):
            masked = cc._mask(block)
            for lm in re.finditer(r"\bSOURCED\b", masked):
                grp = next((g for g in cc._groups(masked) if g[0] < lm.start() < g[1]), None)
                span = block[slice(*cc._segment(masked, grp, lm.start()))] if grp else block
                urls = [u for _, u in cc.LINK.findall(span)]
                if any(cc.ARXIV.search(u) or cc.DOI.search(u) for u in urls):
                    kind = "an arXiv / DOI link in its segment"
                elif any(
                    re.search(
                        r"aclanthology|openreview|proceedings|dl\.acm|ieeexplore|springer|sciencedirect|wiley|usenix|\.pdf",
                        u,
                        re.I,
                    )
                    for u in urls
                ):
                    kind = "a paper on another host (ACL, OpenReview, publisher, PDF)"
                elif any((urlsplit(u).hostname or "").removeprefix("www.") == "github.com" for u in urls):
                    kind = "a GitHub repository"
                elif urls:
                    kind = "a web page or docs (no paper link)"
                elif grp is None:
                    kind = "no link in its segment (a header, a legend, prose about the label)"
                else:
                    kind = "no link in its parenthesis (cites a file, a round, or a link elsewhere in the block)"
                label_attach[kind] += 1
    total = sum(v for k, v in why.items())
    print(f"arXiv/DOI link occurrences in markdown links: {raw_total}; walked {total}")
    for k, v in why.most_common():
        print(f"  {v:4}  {k}")
    print(
        "\nunlabelled body links (no label, or several labels and none in the link's segment), by what precedes them:"
    )
    for k, v in body_kind.most_common():
        print(f"  {v:4}  {k}")
    print(f"\nSOURCED labels outside link text: {sourced_labels}")
    for k, v in label_attach.most_common():
        print(f"  {v:4}  {k}")


if __name__ == "__main__":
    main()
