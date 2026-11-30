"""#708 round 2 (G3): prototype of the two deterministic extraction-card checks, run on r1's sampled claims.

Check A (card against paper): every card field's quote is found, by devkit.fulltext.contains, in the section its
`at` locates (devkit's own matcher and locator, as cite-check uses them).
Check C (card against itself): every number in a field's value is in that field's quote.
Check B (claim against card): every number in a note's claim appears in the card fields it cites, or in the
population field an effect names. Years and numbers inside model names count too: no exemptions, so false alarms show. A claim that cites a population
field and an effect measured on another population is flagged (the effect binds its population).

It also measures what a card costs to read: the characters of the sections each card cites (chars / 4 ~ tokens,
ASSUMED ratio for English prose) against the whole paper.

Usage (worktree root): uv run python docs/research/_scratch/reading-due-diligence/scripts/r2_card_check.py
"""

import re
import sys
import tomllib
from pathlib import Path

from devkit import fulltext, lit

CARDS = Path(__file__).parent / "cards"
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")

# (label, the claim as merged in a note, the card, the fields it cites, r1's verdict)
CLAIMS = [
    (
        "C1 Borg F10",
        "an RCT with 151 participants found no significant maintainability penalty when other developers "
        "later evolved AI-assisted code",
        "arxiv-2507.00788",
        ["e1"],
        "wrong N",
    ),
    (
        "C1' Borg fixed",
        "an RCT with 75 participants found no significant difference in completion time or code "
        "quality, powered only for large effects",
        "arxiv-2507.00788",
        ["e1", "lim1"],
        "supported",
    ),
    (
        "C2 Churilov F13",
        "A replication of that method on five frontier models released October 2025 to March 2026, "
        "including Claude Sonnet 4.6, measured 4.62% to 6.10%, and found 127 invented names shared by all five models",
        "arxiv-2605.17062",
        ["rate", "universal"],
        "superseded version",
    ),
    (
        "C1'' Borg F10, both populations cited",
        "an RCT with 151 participants found no significant maintainability "
        "penalty when other developers later evolved AI-assisted code",
        "arxiv-2507.00788",
        ["e1", "n-all"],
        "wrong N",
    ),
    (
        "C3 Spracklen",
        "≥5.2% of packages hallucinated by commercial models and 21.7% by open ones; 43% of "
        "hallucinations repeat in all 10 re-prompts",
        "arxiv-2406.10279",
        ["rate", "repeat"],
        "supported",
    ),
    (
        "C4 Spracklen",
        "Only 13.4% are within edit distance 1-2 of a real name",
        "arxiv-2406.10279",
        ["distance"],
        "supported",
    ),
    (
        "C5 Salim",
        "the iterative code-review stage took 59.4 % of tokens in ChatDev runs of 30 tasks on GPT-5",
        "arxiv-2601.14470",
        ["review", "model"],
        "supported",
    ),
    (
        "C6 Hasan",
        "97.1% of 856 MCP tools had at least one description smell",
        "arxiv-2602.14878",
        ["smell"],
        "supported",
    ),
    (
        "C7 Wang",
        "496 confirmed exploitable of 519 flagged across 13,392 workflows",
        "arxiv-2605.07135",
        ["exploitable"],
        "supported",
    ),
    (
        "C8 Sen F12",
        "on 116 LongMemEval questions (conversation memory, not code), grep was generally more accurate "
        "than vector retrieval across a custom harness, Claude Code, Codex and Gemini CLI",
        "arxiv-2605.15184",
        ["inline"],
        "abstract over-generalisation",
    ),
]


def numbers(text: str) -> set[float]:
    return {float(m.replace(",", "")) for m in NUM.findall(text)}


def field_text(card: dict, name: str) -> str:
    f = card["f"][name]
    text = " ".join(str(f.get(k, "")) for k in ("value", "given", "quote"))
    if pop := f.get("population"):
        text += " " + field_text(card, pop)
    return text


def main() -> int:
    client = lit.client()
    cards, texts = {}, {}
    print("Check A: card quote in the cited section")
    tot_read = tot_paper = 0
    for path in sorted(CARDS.glob("*.toml")):
        card = tomllib.loads(path.read_text())
        cards[path.stem] = card
        ident = card["paper"].removeprefix("arXiv:")
        ft, why = client.full_text(ident)
        texts[path.stem] = ft
        if ft is None:
            print(f"  {path.stem}: no full text ({why})")
            continue
        read = {}
        for name, f in card["f"].items():
            loc = ft.locate(f["at"])
            ok = loc is not None and fulltext.contains(loc[1], f["quote"])
            anywhere = fulltext.contains(ft.whole(), f["quote"])
            if loc:
                read[loc[0]] = len(loc[1])
            print(
                f"  {path.stem}#{name}: {'OK' if ok else 'FAIL'}"
                + ("" if ok else f" (section {'found' if loc else 'NOT found'}; quote anywhere: {anywhere})")
            )
        chars, whole = sum(read.values()), len(ft.whole())
        tot_read, tot_paper = tot_read + chars, tot_paper + whole
        print(
            f"    sections read {len(read)}: {chars} chars ~{chars // 4} tokens; whole paper {whole} chars "
            f"~{whole // 4} tokens ({ft.kind})"
        )
    print(
        f"  total over {len(cards)} cards: cited sections ~{tot_read // 4} tokens, whole papers ~{tot_paper // 4}"
        f" tokens, mean per card ~{tot_read // 4 // len(cards)} vs ~{tot_paper // 4 // len(cards)}"
    )

    print("\nCheck C: every number in a card field's value is in its own quote (the value is read off the quote)")
    for stem, card in cards.items():
        for name, f in card["f"].items():
            extra = sorted(numbers(f["value"]) - numbers(f["quote"]))
            if extra:
                print(f"  {stem}#{name}: FLAG value numbers not in its quote {extra}")
    print("  (fields not listed pass)")

    print("\nCheck B: every number in the claim is in the cited card fields")
    for label, claim, stem, fields, verdict in CLAIMS:
        have = set().union(*(numbers(field_text(cards[stem], f)) for f in fields))
        missing = sorted(numbers(claim) - have)
        f = cards[stem]["f"]
        bound = {f[x]["population"] for x in fields if f[x].get("population")}
        unbound = [x for x in fields if f[x]["kind"] == "population" and bound and x not in bound]
        why = ([f"missing {missing}"] if missing else []) + (
            [f"population {unbound} is not the one the cited effects were measured on {sorted(bound)}"]
            if unbound
            else []
        )
        print(f"  {label} [{verdict}]: {'FLAG ' + '; '.join(why) if why else 'pass'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
