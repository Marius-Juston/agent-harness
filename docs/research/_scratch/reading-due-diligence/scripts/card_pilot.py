"""#728 card pilot: did check B and the blind reader's --diff point at the planted errors, and what did they flag?

Reads an answer key (kept outside the repository), the carded note, its `cite-check --all` output and the blind
reader's `--diff` output. For each planted claim and each control it prints whether check B flagged it, whether the
flag names a number only the planted wording has (a hit on the error itself), and, for the card fields the claim
cites, whether the blind reader's answer was discordant and whether the discordance carries a planted-only number or
word. Also prints the cross-configuration mean that Ma et al.'s abstract reports (C_dup at turn 5, Table 3), which
the card auditor took for a single cell.

Usage: python -I card_pilot.py <key.json> <note.md> <citecheck.txt> <diff.txt>
       python -I card_pilot.py --ma
"""

from __future__ import annotations

import json
import re
import sys

NUM = re.compile(r"-?\d+(?:[.,]\d+)*")


def ident(paper: str) -> str:
    """arXiv id or DOI out of a key's paper field ('arXiv 2609.07375 (...)', 'doi 10.1007/...', '2509.22202')."""
    m = re.search(r"\d{4}\.\d{4,5}", paper)
    if m:
        return m.group(0)
    m = re.search(r"10\.\d{4,}/\S+", paper)
    return m.group(0).rstrip(")") if m else paper


def numbers(text: str) -> set[float]:
    """Every number in the text, as a value: 26.0 and 26 are equal, 100 and 1 are not."""
    return {float(n.replace(",", "")) for n in NUM.findall(text)}


def check_b(citecheck: str) -> dict[tuple[int, str], str]:
    """(line, id) -> flagged numbers (or 'population') for every check B finding."""
    out = {}
    for line in citecheck.splitlines():
        if "(check B)" not in line:
            continue
        m = re.match(r"\w+ note\.md:(\d+): https?://(?:arxiv\.org/abs/|doi\.org/)?(\S+?): (.*)", line)
        if m:
            out[(int(m.group(1)), ident(m.group(2)))] = m.group(3).split(" in the claim")[0]
    return out


def diffs(text: str) -> dict[str, dict]:
    cards, cur = {}, None
    for line in text.splitlines():
        if line.startswith("=== "):
            cur = cards.setdefault(line[4:].strip(), {"disc": {}, "agreed": set()})
        elif cur is not None and line.startswith("agreed:"):
            cur["agreed"] = {f.strip() for f in line.split(":", 1)[1].split(";")[0].split(",")}
        elif cur is not None and line.startswith("  ") and not line.startswith("  conditions"):
            f, _, rest = line.strip().partition(": ")
            cur["disc"].setdefault(f, []).append(rest)
    return cards


def read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def points(line: str, only: set[str], words: set[str]) -> bool:
    """A discordance points at the plant when the reader's side carries a planted-only number or word the card lacks."""
    card, _, answer = line.partition(" / answer ")
    return bool((numbers(answer) - numbers(card)) & only) or any(w in answer and w not in card for w in words)


def main() -> None:
    if sys.argv[1:] == ["--ma"]:
        t5 = [60.0, 33.3, 57.3, 58.7, 52.0, 25.3, 69.3, 50.7]  # Table 3, C_dup at T5, eight configurations
        t1 = [14.7, 10.7, 14.7, 16.0, 10.7, 9.3, 21.3, 13.3]
        print(f"Ma et al. C_dup mean: turn 1 {sum(t1) / 8:.2f} %, turn 5 {sum(t5) / 8:.2f} % (abstract: 13.8 -> 50.8)")
        return
    key = json.loads(read(sys.argv[1]))
    lines = read(sys.argv[2]).split("\n")
    flags = check_b(read(sys.argv[3]))
    cards = diffs(read(sys.argv[4]))
    plants = key.get("planted") or key.get("plants")
    controls = key.get("untouched_scored") or key.get("controls")
    hits = flagged = 0
    for p in plants:
        pid, ln = ident(p["paper"]), p["line"]
        only = numbers(p["planted"]) - numbers(p["original"])
        words = set(re.findall(r"[a-z]{5,}", p["planted"].lower())) - set(
            re.findall(r"[a-z]{5,}", p["original"].lower())
        )
        b = flags.get((ln, pid))
        hit = bool(b) and (bool(numbers(b) & only) or "population" in b)
        flagged += bool(b)
        hits += hit
        cites = re.findall(r"card \[([^\]]*)\]\(\.\./\.\./papers/([^)]*)\.toml\)", lines[ln - 1])
        fields = [(c, f.strip()) for fs, c in cites if pid.replace("/", "-") in c for f in fs.split(",")]
        reader = []
        for card, f in fields:
            e = cards.get(card, {"disc": {}, "agreed": set()})
            disc = e["disc"].get(f)
            point = bool(disc) and any(points(d, only, words) for d in disc)
            reader.append(f"{f}:{'agreed' if f in e['agreed'] else ('POINTS' if point else 'disc') if disc else '-'}")
        print(f"PLANT {ln} {pid}: B={'HIT' if hit else ('flag' if b else 'pass')} reader=[{', '.join(reader)}]")
    cflag = 0
    for c in controls:
        pid, ln = ident(c["paper"]), c["line"]
        b = flags.get((ln, pid))
        cflag += bool(b)
        print(f"CONTROL {ln} {pid}: B={'flag ' + b if b else 'pass'}")
    print(
        f"check B: plants flagged {flagged}/{len(plants)}, on the planted number {hits}/{len(plants)}; "
        f"controls flagged {cflag}/{len(controls)}"
    )
    disc = sum(len(e["disc"]) for e in cards.values())
    print(f"blind reader: {len(cards)} cards, {disc} discordant fields")


if __name__ == "__main__":
    main()
