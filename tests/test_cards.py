"""#728: per-paper extraction cards. The 7 prototype cards of #708 round 2 (docs/research/_scratch/
reading-due-diligence/scripts/cards/, here in the shipped schema with the same values, quotes and locators) and r1's
10 sampled claims as merged: check C flags the 4 fields whose value carries a number its quote lacks, check B flags
the wrong-N and superseded-version claims and passes the 6 supported ones. No network."""

import re
import tomllib
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import cards, cli, fulltext

CARDS = {
    "arxiv-2406.10279": """
paper = "arXiv:2406.10279"
title = "We Have a Package for You! A Comprehensive Analysis of Package Hallucinations by Code Generating LLMs"
version = "v3"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["4.2", "5.1", "5.3", "5.4"] }

[[population]]
id = "samples"
value = "16 Python and 14 JavaScript tests, 576,000 code samples"
at = "5.1"
quote = "producing a combined 576,000 code samples using both the Stack Overflow and LLM-generated datasets"

[[effect]]
id = "rate"
outcome = "hallucination rate"
population = "samples"
given = "GPT-series (commercial) vs open-source models, share of packages hallucinated"
value = "5.2% commercial (GPT series) vs 21.7% open-source"
at = "5.1"
quote = "with a hallucination rate of 5.2% compared to 21.7%"

[[effect]]
id = "repeat"
outcome = "hallucinations repeated across re-queries"
population = "samples"
given = "a prompt that produced a hallucination, re-queried 10 times"
value = "43% repeated in all 10 queries; 39% never repeated"
at = "5.3"
quote = "43% of hallucinated packages were repeated in all 10 queries, while 39% did not repeat at all across the 10 queries"

[[effect]]
id = "distance"
outcome = "Levenshtein distance"
population = "samples"
given = "hallucinated names vs nearest real package"
value = "13.4% (10,263 of 76,489) within Levenshtein distance 1 or 2"
at = "5.4"
quote = "only 13.4% (10,263 of 76,489) have a Levenshtein distance of 1 or 2"
""",
    "arxiv-2507.00788": """
paper = "arXiv:2507.00788"
title = "Echoes of AI: Investigating the Downstream Effects of AI Assistants on Software Maintainability"
version = "v2"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["Abstract", "4.1.2", "6.4"] }

[design]
value = "two-phase preregistered controlled experiment; only Phase 2 is randomised"
at = "Abstract"
quote = "In Phase 2, a randomized controlled trial, new participants evolved these solutions without AI assistance"

[[population]]
id = "n-all"
value = "151 participants across both phases, 95% professional developers"
at = "Abstract"
quote = "controlled experiment involving 151 participants, 95% of whom were professional developers"

[[population]]
id = "n-rct"
value = "75 Phase 2 (RCT) participants with valid solutions, of 225 assigned"
at = "4.1.2"
quote = "75 out of 225 (33.3%) assigned participants submitted valid Task 2 solutions"

[[effect]]
id = "e1"
outcome = "completion time and quality of the later evolution"
population = "n-rct"
given = "Phase 2: developers evolve, without AI, code written with vs without AI"
value = "no significant difference in completion time or code quality"
at = "Abstract"
quote = "Phase 2 revealed no significant differences in subsequent evolution with respect to completion time or code quality"

[[limitation]]
id = "lim1"
value = "80% power only for large standardized mean differences: rules out large effects, not small or moderate ones"
at = "6.4"
quote = "our realized sample size of 75 Phase 2 participants yields 80% power only for relatively large standardized mean differences"
""",
    "arxiv-2601.14470": """
paper = "arXiv:2601.14470"
title = "Tokenomics: Quantifying Where Tokens Are Used in Agentic Software Engineering"
version = "v1"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["2.2", "3.1"] }

[design]
id = "model"
value = "GPT-5 reasoning model as every agent's backbone"
at = "2.2"
quote = "The GPT-5 reasoning model was selected as the backbone for all agents"

[[population]]
id = "setting"
value = "30 ChatDev tasks, GPT-5 (gpt-5-2025-08-07)"
at = "3.1"
quote = "The Code Review phase is the largest consumer, responsible for an average of 59.4% of tokens across all 30 tasks"

[[effect]]
id = "review"
outcome = "token consumption by stage"
population = "setting"
given = "share of all tokens by phase, mean over tasks"
value = "Code Review 59.4% of tokens"
at = "3.1"
quote = "The Code Review phase is the largest consumer, responsible for an average of 59.4% of tokens across all 30 tasks"
""",
    "arxiv-2602.14878": """
paper = "arXiv:2602.14878"
title = "Model Context Protocol (MCP) Tool Descriptions Are Smelly! Towards Improving AI Agent Efficiency with Augmented MCP Tool Descriptions"
version = "v1"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["1", "5.1"] }

[[population]]
id = "tools"
value = "856 tools on 103 MCP servers"
at = "1"
quote = "On a dataset of 103 major MCP servers comprising 856 tools"

[[effect]]
id = "smell"
outcome = "tool descriptions with at least one smell"
population = "tools"
given = "FM-based scanner with the authors' rubric"
value = "97.1% of tool descriptions have at least one smell"
at = "5.1"
quote = "with 97.1% containing at least one description smell"
""",
    "arxiv-2605.07135": """
paper = "arXiv:2605.07135"
title = "Demystifying and Detecting Agentic Workflow Injection Vulnerabilities in GitHub Actions"
version = "v1"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["I", "VI-B"] }

[[population]]
id = "workflows"
value = "13,392 agentic workflows from 10,792 repositories"
at = "I"
quote = "We evaluate TaintAWI on 13,392 real-world agentic workflows from 10,792 repositories"

[[effect]]
id = "exploitable"
outcome = "reported cases confirmed exploitable"
population = "workflows"
given = "TaintAWI reports, manually reviewed under the authors' threat model"
value = "519 reported, 496 exploitable, 23 false positives, precision 95.6%"
at = "VI-B"
quote = "We manually reviewed all reported cases and found that 496 were exploitable under our threat model, while 23 were false positives"
""",
    "arxiv-2605.15184": """
paper = "arXiv:2605.15184"
title = "Is Grep All You Need? How Agent Harnesses Reshape Agentic Search"
version = "v1"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["3.1", "4.1.3"] }

[[population]]
id = "questions"
value = "116-question subset of LongMemEval (conversation memory)"
at = "3.1"
quote = "We evaluate on a 116-question representative subset of the LongMemEval benchmark"

[[effect]]
id = "inline"
outcome = "answer accuracy, grep vs vector retrieval"
population = "questions"
given = "inline tool results"
value = "grep ahead of vector; Codex GPT-5.4 inline grep 93.1% vs inline vector 75.9%"
at = "4.1.3"
quote = "Codex with GPT-5.4 ties the strongest Chronos inline grep (93.1%) while its inline vector accuracy is 75.9%"

[[effect]]
id = "programmatic"
outcome = "answer accuracy, grep vs vector retrieval"
population = "questions"
given = "programmatic (file-based) tool results"
value = "vector beats grep on five of ten harness-model pairs"
at = "4.1.3"
quote = "programmatic vector exceeds programmatic grep on five of ten harness"
""",
    "arxiv-2605.17062": """
paper = "arXiv:2605.17062"
title = "The Range Shrinks, the Threat Remains: Re-evaluating LLM Package Hallucinations on the 2026 Frontier-Model Cohort"
version = "v4"
read = { date = "2026-11-30", copy = "arxiv-pdf", sections = ["1", "5.1", "7"] }

[[population]]
id = "gen"
value = "five frontier LLMs released October 2025 to March 2026, 199,840 generations"
at = "1"
quote = "on five frontier LLMs released between October 2025 and March 2026 (199,840 generations)"

[[effect]]
id = "rate"
outcome = "per-model hallucination rate"
population = "gen"
given = "share of package mentions, live registry revalidation"
value = "per-model hallucination rate 3.63% (Claude Haiku 4.5) to 5.02% (GPT-5.4-mini)"
at = "5.1"
quote = "Per-model mention-level rates range from 3.63% (Claude Haiku 4.5) to 5.02% (GPT-5.4-mini)"

[[effect]]
id = "universal"
outcome = "invented package count shared across the cohort"
population = "gen"
given = "names hallucinated by all five models"
value = "104 names (88 PyPI, 16 npm)"
at = "1"
quote = "104 package names (88 PyPI, 16 npm) are hallucinated by all five models"

[[limitation]]
id = "lim-versions"
value = "earlier versions' 4.62-6.10% and 127 names are withdrawn: not reproducible"
at = "7"
quote = "The exact rates of earlier versions (4.62–6.10%) are not reproducible even with the earlier method"
""",
}

# (label, the claim as merged in a note, the card, the fields it cites, r1's verdict): r2_card_check.py's CLAIMS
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


def card(stem: str, path: Path | None = None) -> cards.Card:
    return cards.parse(tomllib.loads(CARDS[stem]), path or Path(f"papers/{stem}.toml"))


def write(tmp_path: Path, stem: str, text: str | None = None) -> Path:
    path = tmp_path / f"{stem}.toml"
    path.write_text(CARDS[stem] if text is None else text)
    return path


# ---- the schema ----


@pytest.mark.parametrize("stem", sorted(CARDS))
def test_each_prototype_card_parses_in_the_shipped_schema(stem):
    c = card(stem)
    assert c.problems == []
    assert c.paper == "arXiv:" + stem.removeprefix("arxiv-") and c.version.startswith("v")
    assert all(f.quotes and f.at for f in c.fields.values())


def test_the_schema_holds_design_populations_effects_limitations_omissions_and_conflicts():
    text = (
        'not_reported = ["a confidence interval or effect size for e1"]\n'
        + CARDS["arxiv-2507.00788"]
        + """
[[conflicts]]
id = "n-text-table"
value = "the text gives 75 valid solutions, a table 74"
at = ["4.1.2", "Table 3"]
quote = ["75 out of 225 (33.3%) assigned participants", "Valid solutions 74 of 225"]
"""
    )
    c = cards.parse(tomllib.loads(text), Path("papers/arxiv-2507.00788.toml"))
    assert c.problems == []
    assert {f.kind for f in c.fields.values()} == {"design", "population", "effect", "limitation", "conflict"}
    assert c.not_reported == ("a confidence interval or effect size for e1",)
    e1, conflict = c.fields["e1"], c.fields["n-text-table"]
    assert (e1.population, e1.given) == (
        "n-rct",
        "Phase 2: developers evolve, without AI, code written with vs without AI",
    )
    assert conflict.located() == [
        ("4.1.2", "75 out of 225 (33.3%) assigned participants"),
        ("Table 3", "Valid solutions 74 of 225"),
    ]


@pytest.mark.parametrize(
    ("edit", "problem"),
    [
        (lambda t: t.replace('population = "n-rct"\n', ""), "e1: an effect names the population it was measured on"),
        (
            lambda t: t.replace('population = "n-rct"', 'population = "n-x"'),
            "e1: population 'n-x' is not a population id",
        ),
        (lambda t: t.replace('given = "Phase 2: developers', 'gven = "Phase 2: developers'), "e1: unknown key 'gven'"),
        (lambda t: t.replace('id = "lim1"', 'id = "e1"'), "e1: id used twice"),
        (lambda t: t.replace('version = "v2"\n', ""), "version: the version read is required"),
        (lambda t: t.replace('version = "v2"', 'version = "unknown"'), "version: an arXiv card pins the version read"),
        (lambda t: t.replace("[[effect]]", "[[effects]]"), "unknown key 'effects'"),
        (lambda t: t.replace('at = "6.4"', 'at = "6.5"'), "lim1: at '6.5' is not in read.sections"),
        (
            lambda t: t.replace('outcome = "completion time', 'outcme = "completion time'),
            "e1: an effect names its outcome",
        ),
    ],
)
def test_a_card_that_breaks_the_schema_names_the_field_and_the_rule(edit, problem):
    c = cards.parse(tomllib.loads(edit(CARDS["arxiv-2507.00788"])), Path("papers/arxiv-2507.00788.toml"))
    assert any(problem in p for p in c.problems), c.problems


def test_a_card_named_for_another_paper_is_refused():
    c = cards.parse(tomllib.loads(CARDS["arxiv-2507.00788"]), Path("papers/arxiv-2507.00789.toml"))
    assert any("name it arxiv-2507.00788.toml" in p for p in c.problems)


def test_a_doi_card_is_named_by_its_slug_and_keeps_a_free_version():
    assert cards.slug("doi:10.1186/s12874-017-0431-4") == "doi-10.1186-s12874-017-0431-4"
    assert cards.slug("arXiv:2507.00788") == "arxiv-2507.00788"
    text = CARDS["arxiv-2602.14878"].replace('"arXiv:2602.14878"', '"doi:10.1186/s12874-017-0431-4"')
    c = cards.parse(tomllib.loads(text.replace('"v1"', '"journal"')), Path("p/doi-10.1186-s12874-017-0431-4.toml"))
    assert c.problems == [] and c.ident() == "10.1186/s12874-017-0431-4"
    assert card("arxiv-2605.17062").ident() == "2605.17062v4"  # the version read is the text check A reads


# ---- check C: each number in a field is in its own quote ----


def test_check_c_flags_the_4_prototype_fields_whose_value_carries_an_unquoted_number():
    flagged = {(stem, p.split(":")[0]) for stem in CARDS for p in cards.check_values(card(stem))}
    assert flagged == {
        ("arxiv-2406.10279", "samples"),
        ("arxiv-2601.14470", "setting"),
        ("arxiv-2605.07135", "exploitable"),
        ("arxiv-2605.17062", "lim-versions"),
    }
    [bad] = cards.check_values(card("arxiv-2605.07135"))
    assert "519" in bad and "95.6" in bad


def test_check_c_reads_the_given_and_the_outcome_too_so_no_number_slips_into_a_claim_through_them():
    text = CARDS["arxiv-2602.14878"].replace("with the authors' rubric", "with the authors' 12-smell rubric")
    [bad] = cards.check_values(cards.parse(tomllib.loads(text), Path("arxiv-2602.14878.toml")))
    assert bad.startswith("smell:") and "12" in bad


@given(st.lists(st.integers(0, 10**7), min_size=1, max_size=5))
def test_numbers_reads_thousands_separators_and_decimals_as_written(values):
    text = " and ".join(f"{v:,}" for v in values) + " at 4.62–6.10%"
    assert cards.numbers(text) == {float(v) for v in values} | {4.62, 6.1}


# ---- check B: each number in a claim is in the card fields it cites ----


@pytest.mark.parametrize(("label", "claim", "stem", "ids", "verdict"), CLAIMS, ids=[c[0] for c in CLAIMS])
def test_check_b_flags_r1s_wrong_n_and_superseded_version_and_passes_the_supported_claims(
    label, claim, stem, ids, verdict
):
    bad = cards.check_claim(card(stem), ids, claim)
    if verdict in ("wrong N", "superseded version"):
        assert bad, label
    else:
        # the conditional (F11) and the over-generalisation (F12, C8) are not numbers: left to the blind reader
        assert bad == [], (label, bad)


def test_check_b_names_the_missing_numbers_and_the_unbound_population():
    [missing] = cards.check_claim(card("arxiv-2605.17062"), ["rate", "universal"], CLAIMS[2][1])
    assert all(n in missing for n in ("4.6", "4.62", "6.1", "127"))
    [unbound] = cards.check_claim(card("arxiv-2507.00788"), ["e1", "n-all"], CLAIMS[3][1])
    assert "n-all" in unbound and "n-rct" in unbound


def test_check_b_refuses_an_id_the_card_lacks_and_a_claim_citing_no_field():
    assert "no field 'e9'" in cards.check_claim(card("arxiv-2507.00788"), ["e9"], "no difference")[0]
    assert "cites no field" in cards.check_claim(card("arxiv-2507.00788"), [], "no difference")[0]


def test_check_b_ignores_locators_and_issue_numbers_but_not_years():
    c = card("arxiv-2602.14878")
    assert cards.check_claim(c, ["smell"], "97.1% of tools smell (§5.1, Table 2, #725)") == []
    assert cards.check_claim(c, ["smell"], "in 2024, 97.1% of tools smelt") != []


# ---- the blind second reader ----

# Review round 1 of #789 (probe_b.py): two populations share one quote, the effect's quote also holds a control arm's
# number, and the effect has a sign, an interval and numbered conditions.
PROBE = """
paper = "arXiv:2507.00788"
version = "v2"
read = { date = "2026-11-30", copy = "arxiv-html", sections = ["4.1", "5"] }
[[population]]
id = "p-small"
value = "40 students"
at = "4.1"
quote = "40 students took part, and 300 professionals in the second study"
[[population]]
id = "p-pro"
value = "300 professionals"
at = "4.1"
quote = "40 students took part, and 300 professionals in the second study"
[[effect]]
id = "e1"
outcome = "task time change"
population = "p-small"
given = "with GPT-4 at k=5 on HumanEval"
value = "-12.5% (95% CI -20.1 to -4.9)"
interval = "-20.1 to -4.9"
at = "5"
quote = "time changed by −12.5% (95% CI −20.1 to −4.9) with GPT-4 at k=5 on HumanEval; the control arm took 30 minutes"
cell = "Table 3, row GPT-4 k=5, column 12.5"
"""


def probe() -> cards.Card:
    c = cards.parse(tomllib.loads(PROBE), Path("papers/arxiv-2507.00788.toml"))
    assert c.problems == [] and cards.check_values(c) == []
    return c


@pytest.mark.parametrize(
    ("words", "missing"),
    [
        ("time fell 12.5% for 300 professionals", "300"),  # a sibling population's N, in the shared quote
        ("time fell 30%", "30"),  # the control arm's number, in the effect's own quote
        ("with GPT-4 at k=1 time fell 12.5%", "1"),  # a condition's number that is not the card's
        ("time changed by +12.5%", "12.5"),  # a written sign against the card's written sign
    ],
)
def test_check_b_holds_a_claim_to_what_the_cited_fields_state_not_to_their_quotes(words, missing):
    [bad] = cards.check_claim(probe(), ["e1"], words)
    assert bad.startswith(f"{missing} in the claim") and "check B" in bad


def test_check_b_passes_the_effect_its_population_and_an_unsigned_magnitude():
    assert cards.check_claim(probe(), ["e1"], "40 students took 12.5% less time with GPT-4 at k=5") == []
    assert cards.check_claim(probe(), ["e1"], "time changed by -12.5% (CI -20.1 to -4.9)") == []


@given(st.floats(0.1, 1e6, allow_nan=False).map(lambda x: round(x, 2)), st.sampled_from(["-", "−", "+", ""]))
def test_numbers_keep_a_written_sign_but_not_a_ranges_dash(x, sign):
    want = -x if sign in ("-", "−") else x
    assert cards.numbers(f"by {sign}{x}%") == {want} and cards.numbers(f"({sign}{x})") == {want}
    assert cards.numbers(f"{x}-{x + 1}") == {x, x + 1}  # a range, and "GPT-4" is no negative four
    assert cards.numbers("GPT-4") == {4.0}


def test_check_c_refuses_a_value_whose_written_sign_contradicts_its_quote():
    text = PROBE.replace('value = "-12.5% (95% CI', 'value = "+12.5% (95% CI')
    [bad] = cards.check_values(cards.parse(tomllib.loads(text), Path("arxiv-2507.00788.toml")))
    assert bad.startswith("e1: 12.5 in what the field states")


def blind_lines(c: cards.Card) -> dict[str, str]:
    return {
        f.id: next(x for x in cards.blind(c).splitlines() if x.startswith(cards.blind_id(c, f.id)))
        for f in c.fields.values()
    }


@pytest.mark.parametrize("text", [PROBE, *CARDS.values()], ids=["probe", *CARDS])
def test_the_blind_view_holds_no_value_given_quote_population_or_writers_id(text):
    c = cards.parse(tomllib.loads(text), Path(f"{cards.slug(tomllib.loads(text)['paper'])}.toml"))
    lines = blind_lines(c)
    for f in c.fields.values():
        line = lines[f.id]
        assert f.kind in line and all(a in line for a in f.at)
        bare = re.sub(r" at [^;:]*", " ", fulltext.LOCATOR.sub(" ", line))  # its locators aside
        assert not cards.numbers(bare) & cards.numbers(f"{f.value} {f.interval} {f.given}"), line
        assert not line.startswith(f"{f.id} ")  # the writer's id names what it holds (`n-rct`)
        for secret in (f.value, f.given, *f.quotes, f.population):
            assert not secret or not re.search(rf"\b{re.escape(secret)}\b", line), (secret, line)
    assert c.paper in cards.blind(c) and c.version in cards.blind(c)


def test_the_blind_view_names_the_table_a_cell_sits_in_but_not_its_row_or_column():
    line = blind_lines(probe())["e1"]
    assert "a cell of Table 3" in line and "task time change" in line
    assert "GPT-4" not in line and "k=5" not in line and "12.5" not in line


def test_an_outcome_that_repeats_the_value_or_the_conditions_is_a_schema_problem():
    for outcome, leak in (("task time change with GPT-4", "gpt-4"), ("time change of 12.5%", "12.5")):
        c = cards.parse(
            tomllib.loads(PROBE.replace('"task time change"', f'"{outcome}"')), Path("arxiv-2507.00788.toml")
        )
        assert any("the outcome repeats the value or the conditions" in p and leak in p for p in c.problems), c.problems


def blinded(c: cards.Card, answers: dict) -> dict:
    """`answers` keyed by the card's ids, as the blind reader writes them: under blind ids, populations too."""
    out = {}
    for k, v in answers.items():
        if isinstance(v, dict) and k in c.fields:
            v = {**v, **({"population": cards.blind_id(c, v["population"])} if v.get("population") else {})}
            k = cards.blind_id(c, k)
        out[k] = v
    return out


def test_the_diff_compares_signed_numbers_population_and_the_numbers_of_given():
    c = probe()
    right = {
        "p-small": {"value": "40"},
        "p-pro": {"value": "300"},
        "e1": {"value": "-12.5% (95% CI -20.1 to -4.9)", "population": "p-small", "given": "GPT-4, k=5, HumanEval"},
    }
    ok = cards.diff(c, blinded(c, right))
    assert ok.discordant == [] and ok.agreed == ["p-small", "p-pro", "e1"]
    assert ok.conditions == ["e1: card 'with GPT-4 at k=5 on HumanEval' / answer 'GPT-4, k=5, HumanEval'"]
    wrong = {**right, "e1": {"value": "12.5% (95% CI 20.1 to 4.9)", "population": "p-small", "given": "GPT-3.5 at k=1"}}
    report = cards.diff(c, blinded(c, wrong))  # the probe's answers: a flipped sign and other conditions
    assert [x.split(":")[0] + ":" + x.split(":")[1].split()[0] for x in report.discordant] == ["e1:numbers", "e1:given"]
    assert "e1" not in report.agreed


def test_the_blind_answers_are_diffed_against_the_card_by_number_and_population():
    c = card("arxiv-2507.00788")
    answers = {
        "design": {"value": "two-phase experiment; Phase 2 is a randomised controlled trial"},
        "n-all": {"value": "151 participants, 95% professionals"},
        "n-rct": {"value": "151 participants"},
        "e1": {"value": "no significant difference", "population": "n-all", "given": "Phase 2"},
        "extra": {"value": "a 2 week deadline"},
    }
    report = cards.diff(c, blinded(c, answers))
    assert any(line.startswith("n-rct: numbers") and "75" in line and "151" in line for line in report.discordant)
    assert any(line.startswith("e1: population card n-rct / answer n-all") for line in report.discordant)
    assert report.unanswered == ["lim1"]
    assert report.agreed == ["design", "n-all"] and report.reread in report.agreed
    assert report.extra == ["extra"]
    out = report.render()
    assert "discordant: the auditor decides" in out and "unanswered: lim1" in out and "answered beyond the card" in out
    assert out.endswith("RESULT: 5 fields, 2 agreed, 2 discordant, 1 unanswered")


def test_an_unanswered_field_before_an_answered_one_does_not_end_the_diff():
    c = card("arxiv-2507.00788")
    answers = {i: {"value": c.fields[i].value} for i in ("lim1",)}
    report = cards.diff(c, {**blinded(c, answers), "not_reported": ["an interval for the effect"]})
    assert report.unanswered == ["design", "n-all", "n-rct", "e1"] and report.agreed == ["lim1"]
    assert "not reported, per the reader: an interval for the effect" in report.render()


def test_the_field_to_re_read_is_seeded_by_the_answers_not_by_a_clock():
    c = card("arxiv-2406.10279")
    answers = blinded(
        c, {f.id: {"value": f.value, "population": f.population, "given": f.given} for f in c.fields.values()}
    )
    first = cards.diff(c, answers)
    assert first.agreed == list(c.fields) and first.reread in first.agreed
    assert cards.diff(c, dict(reversed(answers.items()))).reread == first.reread  # same answers, same draw
    # different answers (a reader's not_reported list) draw different fields: the writer cannot know which ahead
    drawn = {cards.diff(c, {**answers, "not_reported": [f"item {i}"]}).reread for i in range(40)}
    assert drawn == set(c.fields)


def test_the_card_command_checks_a_card_prints_the_blind_view_and_diffs_answers(tmp_path, capsys):
    path = write(tmp_path, "arxiv-2605.07135")
    assert cards.main([str(path)]) == 1  # check C flags `exploitable`
    assert "exploitable" in capsys.readouterr().out
    assert cards.main([str(path), "--blind"]) == 0
    out = capsys.readouterr().out
    c = cards.load(path)
    assert cards.blind_id(c, "exploitable") in out and "496" not in out and "\nexploitable (" not in out
    w, e = cards.blind_id(c, "workflows"), cards.blind_id(c, "exploitable")
    answers = tmp_path / "answers.toml"
    answers.write_text(
        f'[{w}]\nvalue = "13,392 workflows, 10,792 repositories"\n[{e}]\nvalue = "496 of 519"\npopulation = "{w}"\n'
    )
    assert cards.main([str(path), "--diff", str(answers)]) == 1  # 23 and 95.6 are on the card, not in the answer
    assert "exploitable: numbers" in capsys.readouterr().out


def test_the_card_command_finds_a_bare_card_name_in_papers_dir(tmp_path, monkeypatch, capsys):
    write(tmp_path, "arxiv-2602.14878")
    monkeypatch.setattr(cards, "papers_dir", lambda: tmp_path)
    assert cards.main(["arxiv-2602.14878", "--blind"]) == 0
    assert "tool descriptions with at least one smell" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("edit", "problem"),
    [
        (
            lambda t: t.replace('paper = "arXiv:2507.00788"', 'paper = "2507.00788"'),
            "paper: 'arXiv:<id>' or 'doi:<doi>'",
        ),
        (
            lambda t: t.replace("read = { date", 'read = "today"\nx_read = { date'),
            "read: a table of date, copy and sections",
        ),
        (lambda t: t.replace('date = "2026-11-30", ', ""), "read.date: the date the paper was read is required"),
        (lambda t: t.replace('copy = "arxiv-html", ', ""), "read.copy: the copy read is required"),
        (lambda t: t.replace('sections = ["Abstract", "4.1.2", "6.4"]', "sections = []"), "read.sections: a non-empty"),
        (lambda t: t.replace('id = "n-rct"', 'id = "n rct"'), "n rct: an id of letters, digits"),
        (
            lambda t: t.replace('id = "lim1"\nvalue = "80%', 'id = "lim1"\nvalue = ""\nx = "80%'),
            "lim1: a value is required",
        ),
        (
            lambda t: t.replace('id = "lim1"\nvalue = "80%', 'id = "lim1"\nvalue = 80\nx = "80%'),
            "lim1: value is a string",
        ),
        (
            lambda t: t.replace('at = "6.4"', 'at = ["6.4", "Abstract"]'),
            "lim1: one `at` for every quote, or one per quote",
        ),
        (
            lambda t: t.replace('quote = "our realized', 'quote = ["", "our realized').replace(
                'differences"\n', 'differences"]\n'
            ),
            "lim1: quote: a non-empty",
        ),
        (lambda t: 'not_reported = "no CI"\n' + t, None),
        (lambda t: "not_reported = [1]\n" + t, "not_reported: a non-empty string or list of strings"),
        (
            lambda t: "population = 3\n" + t.replace("[[population]]", "[[x_population]]"),
            "population: an array of tables",
        ),
        (lambda t: "design = 3\n" + t.replace("[design]", "[x_design]"), "design: a table of value, at and quote"),
    ],
)
def test_each_schema_rule_reports_in_the_writers_terms(edit, problem):
    c = cards.parse(tomllib.loads(edit(CARDS["arxiv-2507.00788"])), Path("papers/arxiv-2507.00788.toml"))
    if problem is None:
        assert not [p for p in c.problems if "not_reported" in p] and c.not_reported == ("no CI",)
    else:
        assert any(problem in p for p in c.problems), c.problems


def test_an_unreadable_card_and_an_empty_one_are_problems_not_crashes(tmp_path):
    bad = tmp_path / "arxiv-2507.00788.toml"
    bad.write_text("paper = [")
    assert cards.load(bad).problems[0].startswith("not a readable TOML card")
    assert "the card has no fields" in cards.parse({}, Path("x.toml")).problems


def test_check_b_names_a_claim_linking_another_version_than_the_card_read():
    [bad] = cards.check_claim(card("arxiv-2605.17062"), ["universal"], "104 names", ident="2605.17062v2")
    assert bad == "the claim links 2605.17062v2, but arxiv-2605.17062.toml was read from 2605.17062v4"
    assert cards.check_claim(card("arxiv-2605.17062"), ["universal"], "104 names", ident="2605.17062") == []


def test_the_card_command_refuses_a_missing_card_a_broken_card_and_unreadable_answers(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cards, "papers_dir", lambda: tmp_path)
    assert cards.main(["arxiv-2999.00001"]) == 2
    broken = write(tmp_path, "arxiv-2507.00788", CARDS["arxiv-2507.00788"].replace('version = "v2"', 'version = "x"'))
    assert cards.main([str(broken), "--blind"]) == 1
    assert "version" in capsys.readouterr().out
    path = write(tmp_path, "arxiv-2602.14878")
    (tmp_path / "answers.toml").write_text("[smell")
    assert cards.main([str(path), "--diff", str(tmp_path / "answers.toml")]) == 2
    assert cards.main([str(path)]) == 0
    assert "RESULT: arxiv-2602.14878.toml: 2 fields, 0 problem(s)" in capsys.readouterr().out


def test_dev_research_card_runs_the_card_command(tmp_path, capsys):
    path = write(tmp_path, "arxiv-2602.14878")
    assert cli.run(cli.parse(["research", "card", str(path), "--blind"])) == 0
    assert f"{cards.blind_id(cards.load(path), 'smell')} (effect) at 5.1" in capsys.readouterr().out


@pytest.mark.parametrize("ident", ["2507.00787v2", "2507.00789v2", "2507.00788v2x"])
def test_check_b_refuses_a_card_of_another_paper_whichever_way_the_ids_sort(ident):
    [bad] = cards.check_claim(card("arxiv-2507.00788"), ["e1"], "no difference", ident=ident)
    assert bad == f"arxiv-2507.00788.toml is the card of arXiv:2507.00788, but the claim links {ident}"


def test_a_deeply_nested_card_is_a_problem_not_a_crash(tmp_path):
    path = tmp_path / "arxiv-2507.00788.toml"
    path.write_text("x = " + "[" * 100_000 + "]" * 100_000)
    assert cards.load(path).problems[0].startswith("not a readable TOML card (RecursionError")
