"""fixloop.scrubbed() on the gitleaks-ported vendor rules: a token ends where its own characters do, so any
following character outside them leaves it cut (#778). gitleaks' trailing delimiter allowlist missed a token followed
by `,` `)` `]` `}` `&` `/` `>` `?` or `:` (arXiv:2609.02983 §X); docs/research/_scratch/devkit-reuse-survey/scripts/
c_scrub_terminators.py measured 44 of 80 such tokens leaking. Tokens are built from split literals so this file holds
no secret-shaped string for the gitleaks pre-commit hook to flag."""

import re

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from devkit import fixloop, workflow
from tests.test_gate import actions, clock, fake_integrate  # noqa: F401 - fixtures
from tests.test_workflow import GATE_OUT, _gate_says, _github_keeps_comments

# rule -> (one synthetic token, the characters a token of that rule is made of)
RULES = {
    "gcp-api-key": ("AI" + "za" + "A" * 35, r"[\w-]"),
    "npm-access-token": ("np" + "m_" + "a1" * 18, r"[A-Za-z0-9]"),
    "stripe-access-token": ("sk" + "_live_" + "x" * 24, r"[A-Za-z0-9]"),
    "huggingface-access-token": ("h" + "f_" + "a" * 34, r"[A-Za-z]"),
    "jwt": ("ey" + "J" + "a" * 20 + ".ey" + "J" + "b" * 20 + "." + "c" * 20, r"[\w/\\=-]"),
}
# the 16 terminators of the paper's delimiter probe (its Fig. 8): 8 gitleaks accepts, 8 it rejects
TERMINATORS = ["", '"', "'", " ", ";", "`", ":", "\t", ",", ")", "]", "}", "&", "/", ">", "?"]


def _cut(line: str, tok: str) -> bool:
    out = fixloop.scrubbed(line)
    return tok not in out and fixloop.REDACTED in out


@pytest.mark.parametrize("terminator", TERMINATORS, ids=repr)
@pytest.mark.parametrize("rule", sorted(RULES))
def test_a_ported_token_is_cut_before_each_of_the_16_terminators(rule, terminator):
    tok = RULES[rule][0]
    out = fixloop.scrubbed(f"x={tok}{terminator}")
    kept = "" if re.fullmatch(RULES[rule][1], terminator or "x") else terminator  # `/` is a JWT character
    assert tok not in out and out == f"x={fixloop.REDACTED}{kept}"


def test_a_gcp_key_in_a_url_query_is_cut():
    gcp = RULES["gcp-api-key"][0]
    out = fixloop.scrubbed(f"https://api.example.com/v1?key={gcp}&next=1")
    assert out == f"https://api.example.com/v1?key={fixloop.REDACTED}&next=1"


def test_a_stripe_key_as_a_call_argument_is_cut():
    stripe = RULES["stripe-access-token"][0]
    assert fixloop.scrubbed(f"client({stripe})") == f"client({fixloop.REDACTED})"
    assert _cut(f"[{stripe}, {stripe}]", stripe)


def test_a_send_back_cuts_a_token_followed_by_punctuation(fake_integrate, monkeypatch):  # noqa: F811
    posted = _github_keeps_comments(fake_integrate, monkeypatch)
    gcp, stripe, jwt = RULES["gcp-api-key"][0], RULES["stripe-access-token"][0], RULES["jwt"][0]
    gate = GATE_OUT.replace("test_a FAILED", f"test_a FAILED GET /v1?key={gcp}&next=1 client({stripe})")
    _gate_says(monkeypatch, gate.replace("test_b FAILED", f"test_b FAILED tokens=[{jwt}]"), 1)
    assert workflow.integrate(7, harness_ok=True, dry_run=False) == 1
    body = posted[0]["body"]
    assert all(tok not in body for tok in (gcp, stripe, jwt))
    assert f"client({fixloop.REDACTED})" in body and f"key={fixloop.REDACTED}&next=1" in body


@pytest.mark.parametrize("rule", sorted(RULES.keys() - {"jwt"}))  # a JWT's last segment has no length bound
def test_a_token_inside_a_longer_run_of_its_own_characters_is_not_cut(rule):
    tok, chars = RULES[rule]
    more = next(c for c in "Aa0_" if re.fullmatch(chars, c))
    line = f"x={tok}{more * 80}"  # past each rule's longest token (stripe's 99)
    assert fixloop.scrubbed(line) == line


@given(st.sampled_from(sorted(RULES)), st.characters(), st.text(max_size=8))
def test_any_character_outside_the_token_ends_it(rule, after, tail):
    tok, chars = RULES[rule]
    assume(not re.fullmatch(chars, after))
    assert tok not in fixloop.scrubbed(f"x={tok}{after}{tail}")
