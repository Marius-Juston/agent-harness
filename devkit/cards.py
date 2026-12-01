"""Per-paper extraction cards (#728): `uv run dev research card <card>` and the card checks cite-check runs.

A card is one TOML file per paper under `[tool.devkit] papers_dir`, named by the paper (`arxiv-2507.00788.toml`,
`doi-10.1186-s12874-017-0431-4.toml`), so one card serves every note that cites the paper. Each field holds a value,
a verbatim quote (or one per number) and a locator; an effect also names its outcome, the population it was measured
on and its conditions (`given`):

    paper = "arXiv:2507.00788"
    version = "v2"                       # the arXiv version read; a DOI card says "journal" or "preprint"
    read = { date = "2026-11-30", copy = "arxiv-html", sections = ["Abstract", "4.1.2", "6.4"] }
    not_reported = ["a confidence interval for e1"]
    [design]                             # its id is "design" unless it sets one
    [[population]]   id, value, at, quote
    [[effect]]       id, outcome, population, given, value, at, quote; optional interval, cell
    [[limitation]]   id, value, at, quote
    [[conflicts]]    id, value, at, quote: where the paper disagrees with itself (text vs table)

A note's claim cites the fields it rests on inside its citation, `(SOURCED, [Title](url), Borg et al. 2025, §4.1.2;
card [e1, lim1](papers/arxiv-2507.00788.toml))`, and then needs no quote of its own. cite-check runs three checks on
such a claim (docs/research/reading-due-diligence.md §4.4):

- A, card against paper: each field's quote is in the section its `at` names (citecheck.check_cards, through the
  same quote check as a note's own quotes, so the abstract cannot back a numeric field when the full text is
  reachable);
- C, card against itself: each number the writer wrote (value, interval, given, outcome) is in that field's quotes
  (check_values), so no unquoted number can reach a claim through the card;
- B, claim against card: each number in the claim's own words is in the fields it cites or the populations their
  effects name, and a cited population is one the cited effects were measured on (check_claim). Locators and issue
  numbers are not findings; years and numbers in model names are, so a claim naming one cites the field holding it.

The checks prove a chain of quotes, not that the card picked the right group or conditional: a writer fills the card.
A blind second reader tests that: `--blind` prints the card's ids, kinds, locators and outcome names and none of its
values, quotes, conditions or populations, the reader answers open questions from the paper, and `--diff` compares
those answers with the card by number and population, for the auditor to adjudicate against the paper.
"""

import argparse
import datetime
import hashlib
import json
import random
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from devkit import config, fulltext
from devkit.paths import root

# TOML table -> field kind; `design` is one table, the others arrays of tables
TABLES = {
    "design": "design",
    "population": "population",
    "effect": "effect",
    "limitation": "limitation",
    "conflicts": "conflict",
}
TOP = {"paper", "title", "version", "read", "not_reported", *TABLES}
KEYS = {"id", "value", "at", "quote", "cell"}
EFFECT_KEYS = KEYS | {"outcome", "population", "given", "interval"}
PAPER = re.compile(r"^(?:arXiv:(?:\d{4}\.\d{4,5}|[a-z-]+/\d{7})|doi:10\.\d{4,9}/\S+)$")
VERSION = re.compile(r"^v\d+$")
ID = re.compile(r"^[\w.-]+$")
NUM = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")  # "13,392" is one number, "4.62–6.10" two
MD_LINK = re.compile(r"\[([^\]]*)\]\([^()\s]*(?:\([^()\s]*\)[^()\s]*)*\)")
NOT_A_FINDING = re.compile(rf"#\d+|{fulltext.LOCATOR.pattern}", re.I)  # issue numbers and locators
QUESTIONS = {
    "design": "What is the study's design: its type, randomisation, comparator and preregistration?",
    "population": "Who or what was studied here, how many, and counted how (assigned, analysed, valid)?",
    "effect": "What value and interval does it report for this outcome, on which population (a population id listed here), "
    "under which conditions (model, dataset, split, metric, analysis set)?",
    "limitation": "What limitations do the authors state here?",
    "conflict": "Where does the paper disagree with itself here, and with which values?",
}


@dataclass(frozen=True)
class Field:
    id: str
    kind: str  # design, population, effect, limitation or conflict
    value: str
    at: tuple[str, ...]  # one locator for every quote, or one per quote
    quotes: tuple[str, ...]
    outcome: str = ""
    population: str = ""  # an effect's population id
    given: str = ""  # an effect's conditions
    interval: str = ""
    cell: str = ""  # "Table 3, row Omission, column RD" when the value is a table cell

    def located(self) -> list[tuple[str, str]]:
        """(locator, quote) for each quote."""
        at = self.at * len(self.quotes) if len(self.at) == 1 else self.at
        return list(zip(at, self.quotes, strict=True))

    def written(self) -> str:
        """What the writer wrote rather than quoted: check C holds its numbers to the quotes."""
        return " ".join((self.value, self.interval, self.given, self.outcome))


@dataclass(frozen=True)
class Card:
    path: Path
    paper: str  # "arXiv:2507.00788" or "doi:10.1186/..."
    version: str
    read: dict
    fields: dict[str, Field]
    not_reported: tuple[str, ...] = ()
    title: str = ""
    problems: list[str] = field(default_factory=list)  # schema problems; the checks need a card without any

    def ident(self) -> str:
        """The id the full text is read by: an arXiv id pinned to the version read (#701), or the DOI."""
        bare = self.paper.split(":", 1)[-1]
        return bare + self.version if self.paper.startswith("arXiv:") and VERSION.match(self.version) else bare

    def url(self) -> str:
        bare = self.paper.split(":", 1)[-1]
        return f"https://arxiv.org/abs/{self.ident()}" if self.paper.startswith("arXiv:") else f"https://doi.org/{bare}"


def slug(paper: str) -> str:
    """The card's file name for a paper id: arXiv:2507.00788 -> arxiv-2507.00788."""
    return re.sub(r"[^\w.-]", "-", paper.lower().replace(":", "-", 1))


def numbers(text: str) -> set[float]:
    return {float(m.replace(",", "")) for m in NUM.findall(text)}


def _show(xs: set[float]) -> str:
    return ", ".join(f"{x:g}" if x != int(x) else str(int(x)) for x in sorted(xs)) or "none"


def _strings(v, what: str, bad: list[str]) -> tuple[str, ...]:
    """A string or a list of strings as a tuple; a problem named `what` otherwise."""
    items = [v] if isinstance(v, str) else v if isinstance(v, list) else None
    if not items or not all(isinstance(x, str) and x.strip() for x in items):
        bad.append(f"{what}: a non-empty string or list of strings")
        return ()
    return tuple(items)


def _field(raw, kind: str, bad: list[str]) -> Field | None:
    if not isinstance(raw, dict):
        bad.append(f"{kind}: a table of value, at and quote")
        return None
    fid = raw.get("id", "design" if kind == "design" else "")
    name = fid if isinstance(fid, str) and fid else f"a {kind} field"
    if not (isinstance(fid, str) and ID.match(fid)):
        bad.append(f"{name}: an id of letters, digits, '.', '_' or '-' is required")
    bad += [f"{name}: unknown key {k!r}" for k in sorted(set(raw) - (EFFECT_KEYS if kind == "effect" else KEYS))]
    text = {k: raw.get(k, "") for k in ("value", "outcome", "population", "given", "interval", "cell")}
    bad += [f"{name}: {k} is a string" for k, v in text.items() if not isinstance(v, str)]
    text = {k: v if isinstance(v, str) else "" for k, v in text.items()}
    if not text["value"].strip():
        bad.append(f"{name}: a value is required")
    if kind == "effect":
        for key, rule in (
            ("outcome", "an effect names its outcome"),
            ("population", "an effect names the population it was measured on"),
            ("given", "an effect states its conditions (model, dataset, split, metric, analysis set)"),
        ):
            if not text[key].strip():
                bad.append(f"{name}: {rule} ({key})")
    at, quotes = _strings(raw.get("at"), f"{name}: at", bad), _strings(raw.get("quote"), f"{name}: quote", bad)
    if at and quotes and len(at) not in (1, len(quotes)):
        bad.append(f"{name}: one `at` for every quote, or one per quote")
        at = at[:1]
    return Field(fid if isinstance(fid, str) else "", kind, at=at, quotes=quotes, **text)


def _section(locator: str) -> str:
    return re.sub(r"^(?:§|Section\b|Sec\.)\s*", "", locator.strip(), flags=re.I).strip().lower()


def parse(data: dict, path: Path) -> Card:
    """The card in `data` (a parsed TOML file at `path`), with every schema problem it has."""
    bad = [f"unknown key {k!r} (keys: {', '.join(sorted(TOP))})" for k in sorted(set(data) - TOP)]
    paper = data.get("paper", "")
    if not (isinstance(paper, str) and PAPER.match(paper)):
        bad.append("paper: 'arXiv:<id>' or 'doi:<doi>' is required")
        paper = ""
    elif path.stem != slug(paper):
        bad.append(f"paper: a card is named for its paper, name it {slug(paper)}.toml")
    version = data.get("version", "")
    if not (isinstance(version, str) and version.strip()):
        bad.append("version: the version read is required (vN for arXiv, journal or preprint for a DOI)")
        version = ""
    elif paper.startswith("arXiv:") and not VERSION.match(version):
        bad.append(f"version: an arXiv card pins the version read, vN, not {version!r}")
    read = data.get("read", {})
    if not isinstance(read, dict):
        bad.append("read: a table of date, copy and sections")
        read = {}
    if not isinstance(read.get("date"), str | datetime.date) or not str(read.get("date")).strip():
        bad.append("read.date: the date the paper was read is required")
    if not (isinstance(read.get("copy"), str) and read["copy"].strip()):
        bad.append("read.copy: the copy read is required (latex, arxiv-html, jats, pdf-text, rendered-page)")
    sections = _strings(read.get("sections"), "read.sections", bad)
    found: list[Field] = []
    for table, kind in TABLES.items():
        raw = data.get(table, {} if kind == "design" else [])
        if kind == "design":
            raw = [raw] if raw else []
        if not isinstance(raw, list):
            bad.append(f"{table}: an array of tables ([[{table}]])")
            continue
        found += [f for f in (_field(r, kind, bad) for r in raw) if f]
    fields: dict[str, Field] = {}
    for f in found:
        if f.id in fields:
            bad.append(f"{f.id}: id used twice")
        fields[f.id] = f
    read_ = {_section(s) for s in sections}
    for f in found:
        named = fields.get(f.population)
        if f.kind == "effect" and f.population and (named is None or named.kind != "population"):
            bad.append(f"{f.id}: population {f.population!r} is not a population id of this card")
        for at in f.at:
            if sections and not fulltext.SECTIONLESS.match(_section(at)) and _section(at) not in read_:
                bad.append(f"{f.id}: at {at!r} is not in read.sections: record every section read")
    if not fields:
        bad.append("the card has no fields")
    omitted = data.get("not_reported", [])
    not_reported = _strings(omitted, "not_reported", bad) if omitted else ()
    title = data.get("title", "")
    return Card(path, paper, version, read, fields, not_reported, title if isinstance(title, str) else "", bad)


def load(path: Path) -> Card:
    try:
        return parse(tomllib.loads(path.read_text(encoding="utf-8")), path)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return Card(path, "", "", {}, {}, problems=[f"not a readable TOML card ({exc})"])


def check_values(card: Card) -> list[str]:
    """Check C: each number of a field's value, interval, given or outcome is in its own quotes."""
    out = []
    for f in card.fields.values():
        if extra := numbers(f.written()) - numbers(" ".join(f.quotes)):
            out.append(
                f"{f.id}: {_show(extra)} in what the field states but in none of its quotes (check C): quote the "
                "sentence or cell that gives each number, one quote per number when they sit apart"
            )
    return out


def _support(card: Card, f: Field) -> str:
    text = f"{f.written()} {' '.join(f.quotes)}"
    if f.kind == "effect" and (pop := card.fields.get(f.population)):
        text += f" {_support(card, pop)}"
    return text


def check_claim(card: Card, ids: list[str] | tuple[str, ...], words: str, ident: str = "") -> list[str]:
    """Check B: what is wrong with a claim (its own `words`, linking paper `ident`) citing fields `ids` of `card`."""
    if not ids:
        return [f"the claim cites no field of {card.path.name}: card [<id>, ...](<path>)"]
    if unknown := [i for i in ids if i not in card.fields]:
        return [f"{card.path.name} has no field {i!r} (its ids: {', '.join(card.fields)})" for i in unknown]
    out = []
    if ident:
        theirs, ours = ident.lower(), card.ident().lower()
        if re.sub(r"v\d+$", "", theirs) != re.sub(r"v\d+$", "", ours):
            out.append(f"{card.path.name} is the card of {card.paper}, but the claim links {ident}")
        elif theirs != ours and re.search(r"v\d+$", theirs) and re.search(r"v\d+$", ours):
            out.append(f"the claim links {ident}, but {card.path.name} was read from {card.ident()}")
    claim = numbers(NOT_A_FINDING.sub(" ", MD_LINK.sub(r"\1", words)))
    if missing := claim - set().union(*(numbers(_support(card, card.fields[i])) for i in ids)):
        out.append(
            f"{_show(missing)} in the claim but in none of the cited fields ({', '.join(ids)}) nor the populations "
            "their effects name (check B): cite the field that gives each number, or correct the claim"
        )
    bound = {card.fields[i].population for i in ids if card.fields[i].kind == "effect"}
    for i in ids:
        if bound and card.fields[i].kind == "population" and i not in bound:
            out.append(
                f"population {i} is not the one the cited effects were measured on ({', '.join(sorted(bound))}): "
                "an effect holds for its own population only (check B)"
            )
    return out


def blind(card: Card) -> str:
    """What the blind second reader gets: the paper, the version, and per field its id, kind, locators, outcome and
    table cell, with an open question; never a value, quote, condition or an effect's population."""
    ident = card.ident()
    lines = [
        f"blind card: {card.paper} {card.version} ({card.path.name}), {len(card.fields)} fields",
        f"Read each section named below in the paper (`uv run dev lit read {ident} --section <at>`) and answer every "
        "field from the text alone. You have not seen the card or the note, and should not look for them.",
        "Answer in TOML, one table per id: value = what the text reports, every number with its interval and unit; "
        "population = the population id it was measured on (effects); given = its conditions; quote = the sentence "
        "or cell you read it from. Add a table for anything these ids miss, and not_reported = [...] for what the "
        "paper does not give (an interval, an N, a denominator, a version).",
        "",
    ]
    for f in card.fields.values():
        head = f"{f.id} ({f.kind}) at {', '.join(f.at)}"
        head += f"; outcome: {f.outcome}" if f.outcome else ""
        head += f"; cell: {f.cell}" if f.cell else ""
        lines.append(f"{head}: {QUESTIONS[f.kind]}")
    return "\n".join(lines)


@dataclass
class Diff:
    agreed: list[str] = field(default_factory=list)
    discordant: list[str] = field(default_factory=list)
    unanswered: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)  # answered ids the card lacks: a field it may have omitted
    not_reported: list[str] = field(default_factory=list)
    reread: str = ""  # one agreed field to re-read in full: agreement is not proof

    def render(self) -> str:
        out = ["discordant: the auditor decides each against the paper, never by vote"] if self.discordant else []
        out += [f"  {x}" for x in self.discordant]
        out += [f"unanswered: {', '.join(self.unanswered)}"] if self.unanswered else []
        if self.agreed:
            out.append(f"agreed: {', '.join(self.agreed)}; re-read in full anyway: {self.reread}")
        out += [f"answered beyond the card (did it omit them?): {', '.join(self.extra)}"] if self.extra else []
        out += [f"not reported, per the reader: {'; '.join(self.not_reported)}"] if self.not_reported else []
        bad = len({x.split(":")[0] for x in self.discordant})
        total = len(self.agreed) + bad + len(self.unanswered)
        out.append(
            f"RESULT: {total} fields, {len(self.agreed)} agreed, {bad} discordant, {len(self.unanswered)} unanswered"
        )
        return "\n".join(out)


def diff(card: Card, answers: dict) -> Diff:
    """The blind reader's `answers` (one table per field id) against `card`: numbers of the value and interval, and
    an effect's population. The field to re-read is drawn from the agreed ones, seeded by the answers."""
    d = Diff()
    for f in card.fields.values():
        a = answers.get(f.id)
        if not isinstance(a, dict):
            d.unanswered.append(f.id)
            continue
        ours, theirs = numbers(f"{f.value} {f.interval}"), numbers(f"{a.get('value', '')} {a.get('interval', '')}")
        bad = [f"{f.id}: numbers card {_show(ours)} / answer {_show(theirs)}"] if ours != theirs else []
        if f.kind == "effect" and a.get("population") != f.population:
            bad.append(f"{f.id}: population card {f.population} / answer {a.get('population') or 'none'}")
        d.discordant += bad
        if not bad:
            d.agreed.append(f.id)
    d.extra = [k for k, v in answers.items() if isinstance(v, dict) and k not in card.fields]
    omitted = answers.get("not_reported", [])
    d.not_reported = [str(x) for x in omitted] if isinstance(omitted, list) else [str(omitted)]
    seed = hashlib.sha256(json.dumps(answers, sort_keys=True, default=str).encode()).hexdigest()
    d.reread = random.Random(seed).choice(d.agreed) if d.agreed else ""  # noqa: S311 - a seeded draw, not a secret
    return d


def papers_dir() -> Path:
    return root() / config.get().papers_dir


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("card", help="a card's path, or its name under [tool.devkit] papers_dir (arxiv-2507.00788)")
    how = p.add_mutually_exclusive_group()
    how.add_argument(
        "--blind",
        action="store_true",
        help="what the blind second reader gets: ids, kinds, "
        "locators and outcome names, no values, quotes, conditions or populations",
    )
    how.add_argument(
        "--diff",
        metavar="ANSWERS",
        help="the blind reader's answers (TOML, a table per id) against the card, by number and population",
    )


def run(a: argparse.Namespace) -> int:
    path = Path(a.card)
    if not path.is_file():
        path = papers_dir() / (a.card if a.card.endswith(".toml") else f"{a.card}.toml")
    if not path.is_file():
        print(f"no card {a.card} (looked in {papers_dir()})", file=sys.stderr)
        return 2
    card = load(path)
    if a.blind or a.diff:
        if card.problems:
            print("\n".join(f"FAIL {path.name}: {p}" for p in card.problems))
            return 1
        if a.blind:
            print(blind(card))
            return 0
        try:
            answers = tomllib.loads(Path(a.diff).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            print(f"the answers are not readable TOML ({exc})", file=sys.stderr)
            return 2
        d = diff(card, answers)
        print(d.render())
        return 1 if d.discordant or d.unanswered else 0
    problems = card.problems or check_values(card)
    for p in problems:
        print(f"FAIL {path.name}: {p}")
    print(
        f"RESULT: {path.name}: {len(card.fields)} fields, {len(problems)} problem(s) (schema and check C; "
        "cite-check on a note citing it reads the paper: checks A and B)"
    )
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="dev research card")
    add_arguments(p)
    return run(p.parse_args(argv))
