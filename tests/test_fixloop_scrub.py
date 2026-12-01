"""fixloop.scrubbed() on the gitleaks-ported vendor rules: a token ends where its own characters do, so any
following character outside them leaves it cut (#778). gitleaks' trailing delimiter allowlist missed a token followed
by `,` `)` `]` `}` `&` `/` `>` `?` or `:` (arXiv:2609.02983 §X); docs/research/_scratch/devkit-reuse-survey/scripts/
c_scrub_terminators.py measured 44 of 80 such tokens leaking. What comes before a token (an ANSI code, a JSON escape,
`%3D`, `_`, a letter) and an ANSI escape inside one no longer keep it whole either (#788). Tokens are built from split literals so this file holds
no secret-shaped string for the gitleaks pre-commit hook to flag."""

import time
from string import ascii_letters, digits

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from devkit import fixloop, workflow
from tests.test_gate import actions, clock, fake_integrate  # noqa: F401 - fixtures
from tests.test_workflow import GATE_OUT, _gate_says, _github_keeps_comments

# rule -> (one synthetic token, the characters a token of that rule is made of: ASCII only, spelled out rather than
# as a regex class, so this oracle does not share a Unicode `\w` with the pattern it checks)
RULES = {
    "gcp-api-key": ("AI" + "za" + "A" * 35, ascii_letters + digits + "_-"),
    "npm-access-token": ("np" + "m_" + "a1" * 18, ascii_letters + digits),
    "stripe-access-token": ("sk" + "_live_" + "x" * 24, ascii_letters + digits),
    "huggingface-access-token": ("h" + "f_" + "a" * 34, ascii_letters),
    "jwt": ("ey" + "J" + "a" * 20 + ".ey" + "J" + "b" * 20 + "." + "c" * 20, ascii_letters + digits + "_/\\=-"),
}
# non-ASCII characters Python's Unicode `\w` (or a case-folded `[a-z]`) counts as word characters: a CJK ideograph, a
# Latin accent, a superscript digit, Cyrillic a, the Kelvin sign and long s (which fold to k and s), Arabic-Indic 3
NON_ASCII = ["中", "é", "²", "а", "\u212a", "\u017f", "\u0663"]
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
    kept = terminator if terminator not in RULES[rule][1] else ""  # `/` is a JWT character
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
    more = next(c for c in "Aa0_" if c in chars)
    line = f"x={tok}{more * 80}"  # past each rule's longest token (stripe's 99)
    assert fixloop.scrubbed(line) == line


@given(st.sampled_from(sorted(RULES)), st.characters(), st.text(max_size=8))
def test_any_character_outside_the_token_ends_it(rule, after, tail):
    tok, chars = RULES[rule]
    assume(after not in chars)
    assert tok not in fixloop.scrubbed(f"x={tok}{after}{tail}")


@pytest.mark.parametrize("after", NON_ASCII, ids=ascii)
@pytest.mark.parametrize("rule", sorted(RULES))
def test_a_non_ascii_word_character_ends_a_token(rule, after):
    tok = RULES[rule][0]
    assert fixloop.scrubbed(f"x={tok}{after}") == f"x={fixloop.REDACTED}{after}"
    assert fixloop.scrubbed(f"{after}{tok}") == f"{after}{fixloop.REDACTED}"  # nor starts one: `\b` is ASCII too


def test_no_basic_plane_character_above_ascii_keeps_a_token_whole():
    for rule, (tok, _) in RULES.items():
        leaks = [hex(i) for i in range(0x80, 0x10000) if tok in fixloop.scrubbed(f"x={tok}{chr(i)}")]
        assert not leaks, (rule, len(leaks), leaks[:5])


# #788: what comes *before* a token. Every SECRET rule -> (a full-length synthetic token as a log line shows it, the part
# that must not survive). The `(?<=...)` rules (URL userinfo, bearer, token) are checked through their whole line.
_MIX = "Ab1" * 40  # a mixed-case alphanumeric run, as a random token is
EVERY_RULE = {
    "github-classic": ("gh" + "p_" + _MIX[:36],) * 2,
    "github-app": ("gh" + "s_" + _MIX[:36],) * 2,
    "github-fine-grained": ("github" + "_pat_" + _MIX[:22] + "_" + _MIX[:59],) * 2,
    "openai-api-key": ("sk" + "-proj-" + _MIX[:48],) * 2,
    "aws-access-key-id": ("AK" + "IA" + "Q7" * 8,) * 2,
    "slack-bot-token": ("xo" + "xb-" + "1" * 12 + "-" + "2" * 13 + "-" + _MIX[:24],) * 2,
    "pypi-upload-token": ("py" + "pi-AgEIcHlwaS5vcmc" + _MIX[:70],) * 2,
    "gitlab-pat": ("gl" + "pat-" + _MIX[:20],) * 2,
    **{rule: (tok, tok) for rule, (tok, _) in RULES.items()},
    "private-key": (
        "-----BEGIN RSA " + "PRIVATE KEY-----\\n" + _MIX[:64] + "\\n-----END RSA PRIVATE KEY-----",
        _MIX[:64],
    ),
    "url-userinfo": ("postgres://admin:" + "pw" + _MIX[:14] + "@db.example.com/app", "pw" + _MIX[:14]),
    "bearer": ("Authorization: Bearer " + "be" + _MIX[:38], "be" + _MIX[:38]),
    "token": ("Authorization: token " + "to" + _MIX[:38], "to" + _MIX[:38]),
}
# what `gh run view --log-failed` can put right before a token: an ANSI colour code (ends in `m`), a JSON-escaped
# newline, quote or `"`, a URL-encoded `=`, `_`, a letter and a digit; the first six are the reviewer's probe on #784
PREFIXES = ["\x1b[31m", "\\n", "\\u0022", "%3D", "_", "a", '\\"', "0", "\x1b[1;36m\x1b[0m"]
ANSI = ["\x1b[0m", "\x1b[31m", "\x1b[38;5;196m", "\x1b[1;4m", "\x1b[K", "\x1b]8;;https://x.example\x07", "\x1b(B"]


def _plain(text: str) -> str:
    for esc in ("\x1b[31m", "\x1b[1;36m", "\x1b[0m"):
        text = text.replace(esc, "")
    return text


def test_the_reviewers_probe_cuts_every_rule_after_every_prefix():
    leaks = {
        rule: [p for p in PREFIXES if secret in fixloop.scrubbed(p + shown)]
        for rule, (shown, secret) in EVERY_RULE.items()
    }
    assert leaks == {rule: [] for rule in EVERY_RULE}


@pytest.mark.parametrize("prefix", PREFIXES, ids=ascii)
@pytest.mark.parametrize("rule", sorted(EVERY_RULE))
def test_a_token_after_a_word_character_or_escape_is_cut(rule, prefix):
    shown, secret = EVERY_RULE[rule]
    out = fixloop.scrubbed(f"x {prefix}{shown} y")
    assert secret not in out and out == "x " + _plain(prefix) + fixloop.scrubbed(shown) + " y"
    assert fixloop.REDACTED in out and "\x1b" not in out


@pytest.mark.parametrize("esc", ANSI, ids=ascii)
@pytest.mark.parametrize("rule", sorted(EVERY_RULE))
def test_a_token_split_by_an_ansi_escape_is_cut_and_the_escape_is_not_posted(rule, esc):
    shown, secret = EVERY_RULE[rule]
    half = len(secret) // 2
    line = shown.replace(secret, secret[:half] + esc + secret[half:])
    out = fixloop.scrubbed(f"{esc}step 3: {line} done{esc}")
    assert secret[:half] not in out and secret[half:] not in out and fixloop.REDACTED in out and "\x1b" not in out
    assert out == fixloop.scrubbed(f"step 3: {shown} done")  # as if the escape had never been there


def test_a_session_trailer_split_by_an_ansi_escape_is_cut():
    line = "Claude-\x1b[1mSession\x1b[0m: " + "https://claude.ai/code/" + "session" + "_0abc"
    assert fixloop.scrubbed(f"ok\n{line}\nok") == f"ok\n{fixloop.REDACTED}\nok"


def test_an_unterminated_osc_escape_ends_at_its_line():
    assert fixloop.scrubbed("FAIL \x1b]8;;https://x.example\nnext line") == "FAIL \nnext line"


def test_ansi_escapes_are_stripped_from_ordinary_lines():
    assert (
        fixloop.scrubbed("\x1b[31mFAIL\x1b[0m ruff \x1b]8;;https://x.example\x07link\x1b]8;;\x07") == "FAIL ruff link"
    )


@pytest.mark.parametrize(
    "line",
    [  # the short forms of the three loose rules (gh*, sk-, Stripe's) keep needing a word boundary before them
        "laughs_at_it; weighs_more; highs_and_lows",
        "risk-assessment-review-of-the-gate-and-its-ci-checks-in-detail",
        "flask-sqlalchemy-utils and dask-kubernetes; task-runner-v2",
        "test_disk_test_aggregation and task_prod_deployment_steps",
        "read_github_pat_from_env and the_github_pat_is_unset",
        "the keyring.eyedropper and journey.eyes modules",
    ],
)
def test_a_loose_rule_inside_an_identifier_is_not_cut(line):
    assert fixloop.scrubbed(line) == line


@given(st.sampled_from(sorted(EVERY_RULE)), st.characters(codec="ascii"), st.text(max_size=8))
def test_any_ascii_character_before_a_token_leaves_it_cut(rule, before, head):
    shown, secret = EVERY_RULE[rule]
    assert secret[1:] not in fixloop.scrubbed(f"{head}{before}{shown} done")  # [1:]: nor is its first letter eaten


@pytest.mark.parametrize("rule", sorted(EVERY_RULE))
def test_a_lone_esc_before_a_token_goes_and_leaves_the_token_cut(rule):
    shown, secret = EVERY_RULE[rule]
    out = fixloop.scrubbed(f"x \x1b{shown} y")
    assert secret[1:] not in out and out == "x " + fixloop.scrubbed(shown) + " y"


@pytest.mark.parametrize("stray", ["\x1b[", "\x1b(", "\x1b)", "\x1b+", "\x1b"], ids=ascii)
@pytest.mark.parametrize("rule", sorted(EVERY_RULE))
def test_a_stray_escape_start_does_not_take_a_tokens_first_letter(rule, stray):
    # `ESC[` + `AKIA...` reads as the escape `ESC[A` (cursor up) and `KIA...`; the reading without ESC bytes sees `AKIA`
    shown, secret = EVERY_RULE[rule]
    out = fixloop.scrubbed(f"x {stray}{shown} y")
    assert secret[1:] not in out and fixloop.REDACTED in out and "\x1b" not in out


@pytest.mark.parametrize("esc", [*ANSI, "\x1b"], ids=ascii)
@pytest.mark.parametrize("rule", sorted(RULES))
def test_an_escape_after_a_token_still_ends_it_before_its_own_characters(rule, esc):
    # stripping the escape alone would join the token to the `0` after it, a longer run its rule leaves whole (Stripe's
    # 24 to 99 takes the `0` in too, which only cuts one character more)
    tok = RULES[rule][0]
    out = fixloop.scrubbed(f"x={tok}{esc}0 errors")
    assert tok not in out and out in (f"x={fixloop.REDACTED}0 errors", f"x={fixloop.REDACTED} errors")


@given(
    st.sampled_from(sorted(EVERY_RULE)),
    st.lists(st.tuples(st.integers(min_value=1), st.sampled_from(ANSI)), min_size=1, max_size=3),
)
def test_ansi_escapes_anywhere_inside_a_token_leave_it_cut(rule, cuts):
    shown, secret = EVERY_RULE[rule]
    split, last = "", 0
    for at, esc in sorted((at % len(secret), esc) for at, esc in cuts):
        split, last = split + secret[last:at] + esc, at
    assert fixloop.scrubbed(shown.replace(secret, split + secret[last:])) == fixloop.scrubbed(shown)


# #799 round 1: a PR's author writes its CI log, so one line repeating a rule's start must not cost quadratic time.
# Each is a run every SECRET rule could start in again and again; `ey` and `ask-` took 9.6 s and 26.4 s at 200 KB.
ADVERSARIAL = {
    "jwt-start": "ey",
    "jwt-first-segment": "ey" + "A" * 17 + ".ey",
    "jwt-chain": "ey" + "A" * 17 + ".ey" + "B" * 17 + "_",
    "sk-lowercase": "ask-",
    "sk-boundary": "-sk-a",
    "github": "gh" + "p_",
    "github-long": "gh" + "p_" + "A" * 30,
    "github-fine-grained": "github" + "_pat_",
    "stripe": "sk" + "_test_",
    "stripe-in-word": "ask" + "_test_" + "a" * 20,
    "aws": "AK" + "IA",
    "slack": "xo" + "xb-" + "1" * 11 + "-",
    "pypi": "py" + "pi-AgEIcHlwaS5vcmc",
    "gitlab": "gl" + "pat-",
    "gcp": "AI" + "za",
    "huggingface": "hf" + "_",
    "npm": "np" + "m_",
    "private-key": "-----BEGIN PRIVATE " + "KEY-----",
    "private-key-unclosed": "-----BEGIN PRIVATE " + "KEY-----" + "A" * 70,
    "url-userinfo": "://a:b",
    "bearer": "Bearer ",
    "token": "Token ",
    "lone-esc": "\x1b",
    "csi-start": "\x1b[",
    "osc-start": "\x1b]",
}


def _cpu_seconds(line: str) -> float:
    start = time.process_time()
    fixloop.scrubbed(line)
    return time.process_time() - start


def _fastest(short: str, long: str, ratio: float, floor: float = 0.005) -> tuple[float, float]:
    """(fastest CPU seconds of `long`, of `short` but at least `floor`), timed in turns, five rounds and up to twenty
    while `long` is between `ratio` and 1.5 `ratio` times `short` (#848). CPU time leaves out the waits a machine whose
    load is above its core count puts between a process's slices; taking turns gives both lines the same cache and SMT
    neighbours; noise only adds time, so more rounds only bring each fastest closer to its true cost and a quadratic
    rule (16 times at 4n) stays over 8 times however many run. One past 1.5 `ratio` is no noise: it stops at five."""
    fast_short = fast_long = float("inf")
    for done in range(1, 21):
        fast_short = min(fast_short, _cpu_seconds(short))
        fast_long = min(fast_long, _cpu_seconds(long))
        if done >= 5 and not ratio <= fast_long / max(fast_short, floor) < 1.5 * ratio:
            break
    return fast_long, max(fast_short, floor)


@pytest.mark.parametrize("esc", ["", "\x1b[31m"], ids=["plain", "with-an-escape"])
@pytest.mark.parametrize("form", sorted(ADVERSARIAL))
def test_a_line_repeating_a_rules_start_is_scrubbed_in_linear_time(form, esc):
    # time(4n) / time(n): about 4 when linear, 16 when quadratic, whatever the machine's speed or load. scrubbed()
    # reads the whole line (LINE_CAP only bounds what it posts), so a quadratic rule shows here.
    unit = ADVERSARIAL[form]
    line = esc + "a" + unit * (128_000 // len(unit))
    long, short = _fastest(line, line + line[len(esc) :] * 3, 8)
    assert long < 8 * short


_PEM_BODY = [("Q" + str(i % 10) + "zW") * 16 for i in range(25)]  # 25 base64 lines of 64, as a 2048-bit RSA key has
CAPPED = {  # every SECRET rule, and a private key printed on one line two ways (#799 round 2)
    **EVERY_RULE,
    "private-key-spaced": (
        "-----BEGIN RSA " + "PRIVATE KEY----- " + " ".join(_PEM_BODY) + " -----END RSA PRIVATE KEY-----",
        " ".join(_PEM_BODY),
    ),
    "private-key-escaped-newlines": (
        "-----BEGIN RSA " + "PRIVATE KEY-----\\n" + "\\n".join(_PEM_BODY) + "\\n-----END RSA PRIVATE KEY-----",
        "\\n".join(_PEM_BODY),
    ),
}


@pytest.mark.parametrize("filler", [" ", "x", "x "], ids=repr)
@pytest.mark.parametrize("rule", sorted(CAPPED))
def test_no_cap_position_posts_a_piece_of_a_token(rule, filler):
    shown, secret = CAPPED[rule]
    pieces = {secret[i : i + 8] for i in range(len(secret) - 7)} - {""}
    for at in range(max(fixloop.LINE_CAP - len(shown), 0), fixloop.LINE_CAP + 4):  # the cap before, in and after it
        head = (filler * at)[:at]
        line = f"{head}{shown} tail" + " more" * 50
        out = fixloop.scrubbed(line)
        benign = fixloop.scrubbed(line.replace(shown, " " * len(shown)))  # a filler like `x` is in Stripe's token too
        assert not [p for p in pieces if p in out and p not in benign], (at, out[-80:])
        assert len(out) <= fixloop.LINE_CAP + 40


def test_a_line_at_the_cap_is_kept_whole():
    line = "w" * fixloop.LINE_CAP
    assert fixloop.scrubbed(line) == line
    assert fixloop.scrubbed(line + " next").startswith(line + "[")
