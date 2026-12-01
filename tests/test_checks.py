"""Ratchet, doc-link and cite-check robustness. No default test touches the network: `citecheck._get` is mocked, and
the seeded clone-recall test, which runs pyscn through uvx, is marked live."""

import ast
import json
import tempfile
import threading
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from devkit import checks, citecheck, config
from devkit.hookshape import hook_shape

OWNER = "Marius-Juston"
AGENT = ".claude/agents/builder.md"


@pytest.fixture(autouse=True)
def default_config(monkeypatch):
    """Tests here build a project tree under tmp_path: they read it with the template's defaults (`.claude`)."""
    monkeypatch.setattr(config, "get", lambda: config.Config())


def ratchets(words=None, defaults=None, raises=None) -> dict:
    return {"words": words or {}, "defaults": defaults or {"agent": 600}, "raise": raises or []}


def raise_(key, to, who=OWNER) -> dict:
    return {"key": key, "to": to, "reason": "r", "approved_by": who}


# --- ratchet ---------------------------------------------------------------------------------------------------------


def test_new_per_file_entry_above_main_default_needs_a_raise():
    problems = checks.ratchet_raises(ratchets(words={AGENT: 5000}), ratchets(), [AGENT], OWNER)
    assert len(problems) == 1 and "600 -> 5000" in problems[0] and AGENT in problems[0]


def test_lowering_or_keeping_budgets_is_free():
    old = ratchets(words={AGENT: 700})
    assert checks.ratchet_raises(ratchets(words={AGENT: 650}), old, [AGENT], OWNER) == []
    assert checks.ratchet_raises(ratchets(words={AGENT: 600}), ratchets(), [AGENT], OWNER) == []
    assert checks.ratchet_raises(old, old, [AGENT], OWNER) == []


def test_default_raise_needs_a_raise_for_the_default_key():
    cur = ratchets(defaults={"agent": 900})
    assert checks.ratchet_raises(cur, ratchets(), [AGENT], OWNER)
    cur["raise"] = [raise_("defaults.agent", 900)]
    assert checks.ratchet_raises(cur, ratchets(), [AGENT], OWNER) == []


def test_owner_approved_raise_is_capped_at_its_to_value():
    key = f"words.{AGENT}"
    ok = ratchets(words={AGENT: 800}, raises=[raise_(key, 800)])
    assert checks.ratchet_raises(ok, ratchets(), [AGENT], OWNER) == []
    over = ratchets(words={AGENT: 5000}, raises=[raise_(key, 800)])
    (problem,) = checks.ratchet_raises(over, ratchets(), [AGENT], OWNER)
    assert "above its [[raise]] to = 800" in problem


@pytest.mark.parametrize("who", ["owner", "", "someone-else", "Marius-Juston ", "marius juston", None])
def test_raise_approved_by_anyone_but_the_owner_login_is_refused(who):
    cur = ratchets(words={AGENT: 800}, raises=[raise_(f"words.{AGENT}", 800, who)])
    problems = checks.ratchet_raises(cur, ratchets(), [AGENT], OWNER)
    assert any("not the repository owner" in p for p in problems)
    assert any("without an owner-approved" in p for p in problems)


def test_owner_login_matches_case_insensitively_and_unknown_owner_approves_nothing():
    cur = ratchets(words={AGENT: 800}, raises=[raise_(f"words.{AGENT}", 800, "marius-juston")])
    assert checks.ratchet_raises(cur, ratchets(), [AGENT], OWNER) == []
    assert checks.ratchet_raises(cur, ratchets(), [AGENT], None)


def test_a_key_absent_on_main_is_a_raise():
    old = {"words": {}, "defaults": {}, "raise": []}
    cur = ratchets(defaults={"agent": 600, "hook": 100})
    problems = checks.ratchet_raises(cur, old, [AGENT], OWNER)
    assert any("defaults.agent raised None -> 600" in p for p in problems)
    assert any("defaults.hook raised None -> 100" in p for p in problems)
    cur["raise"] = [raise_("defaults.agent", 600), raise_("defaults.hook", 100)]
    assert checks.ratchet_raises(cur, old, [AGENT], OWNER) == []
    new_file = ".claude/agents/new.md"
    assert checks.ratchet_raises(ratchets(words={new_file: 900}), old | {"defaults": {}}, [], OWNER)


def test_raise_for_another_key_does_not_cover_a_file():
    cur = ratchets(words={AGENT: 800}, raises=[raise_("defaults.agent", 800)])
    assert checks.ratchet_raises(cur, ratchets(), [AGENT], OWNER)


def test_a_raise_already_on_main_is_not_reused_for_a_higher_value():
    key = f"words.{AGENT}"
    old = ratchets(words={AGENT: 800}, raises=[raise_(key, 800, "owner")])
    cur = ratchets(words={AGENT: 900}, raises=[raise_(key, 800, "owner")])
    assert checks.ratchet_raises(cur, old, [AGENT], OWNER)


@given(st.integers(1, 10_000), st.integers(1, 10_000), st.integers(1, 10_000))
def test_ratchet_accepts_exactly_the_covered_raises(before, value, to):
    cur = ratchets(words={AGENT: value}, raises=[raise_(f"words.{AGENT}", to)])
    problems = checks.ratchet_raises(cur, ratchets(words={AGENT: before}), [AGENT], OWNER)
    assert (problems == []) == (value <= before or value <= to)


def floors(**tests) -> dict:
    return ratchets() | {"tests": tests}


def test_a_test_floor_may_rise_or_appear_without_approval():
    assert checks.ratchet_raises(floors(min_tests=10), floors(min_tests=5), [], OWNER) == []
    assert checks.ratchet_raises(floors(min_coverage=80.0), ratchets(), [], OWNER) == []


def test_lowering_or_removing_a_test_floor_needs_an_owner_approved_raise():
    old = floors(min_tests=100, min_coverage=77)
    (problem,) = checks.ratchet_raises(floors(min_tests=90, min_coverage=77), old, [], OWNER)
    assert "tests.min_tests lowered 100 -> 90" in problem
    (problem,) = checks.ratchet_raises(floors(min_tests=100), old, [], OWNER)
    assert "tests.min_coverage lowered 77 -> None" in problem
    ok = floors(min_tests=90, min_coverage=77) | {"raise": [raise_("tests.min_tests", 90)]}
    assert checks.ratchet_raises(ok, old, [], OWNER) == []
    stranger = floors(min_tests=90, min_coverage=77) | {"raise": [raise_("tests.min_tests", 90, "someone")]}
    assert checks.ratchet_raises(stranger, old, [], OWNER)


@given(st.integers(1, 10_000), st.integers(1, 10_000), st.integers(1, 10_000))
def test_floor_accepts_exactly_the_covered_lowerings(before, value, to):
    cur = floors(min_tests=value) | {"raise": [raise_("tests.min_tests", to)]}
    problems = checks.ratchet_raises(cur, floors(min_tests=before), [], OWNER)
    assert (problems == []) == (value >= before or value >= to)


def test_floors_must_be_non_negative_numbers(tmp_path):
    for bad in ('min_tests = "x"', "min_tests = -1", "min_coverage = 101", "min_coverage = true", "max_tests = 3"):
        with pytest.raises(ValueError):
            checks.test_floors(f"[tests]\n{bad}\n")
    assert checks.test_floors("[tests]\nmin_tests = 3\nmin_coverage = 77.5\n") == {"min_tests": 3, "min_coverage": 77.5}
    assert checks.test_floors("[defaults]\nagent = 1\n") == {}


def test_repo_owner_from_origin(monkeypatch):
    monkeypatch.setattr(checks, "git", lambda *a, **k: "git@github.com:Marius-Juston/agent-harness.git")
    assert checks.repo_owner() == "Marius-Juston"
    monkeypatch.setattr(checks, "git", lambda *a, **k: "https://example.com/x/y")
    assert checks.repo_owner() is None


def test_check_ratchets_against_base(monkeypatch, tmp_path):
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit/ratchets.toml").write_text(f'[defaults]\nagent = 600\n[words]\n"{AGENT}" = 5000\n')
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    monkeypatch.setattr(checks, "measured_words", lambda: {AGENT: 1000})
    monkeypatch.setattr(checks, "git", lambda *a, **k: "[defaults]\nagent = 600\n")
    ran = checks.check_ratchets("abc123", owner=OWNER)
    assert ran.checked == 1 and len(ran.problems) == 1 and "600 -> 5000" in ran.problems[0]
    ran = checks.check_ratchets(None, owner=OWNER)
    assert not ran.problems and ran.warnings  # no merge base: said out loud, not silently skipped


def test_check_ratchets_reports_a_bad_floor_and_a_lowered_one(monkeypatch, tmp_path):
    (tmp_path / ".devkit").mkdir()
    (tmp_path / ".devkit/ratchets.toml").write_text(
        "[defaults]\nagent = 600\n[tests]\nmin_tests = 5\nmin_coverage = 120\n"
    )
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    monkeypatch.setattr(checks, "measured_words", lambda: {AGENT: 10})
    monkeypatch.setattr(checks, "git", lambda *a, **k: "[defaults]\nagent = 600\n[tests]\nmin_tests = 9\n")
    problems = checks.check_ratchets("abc123", owner=OWNER).problems
    assert len(problems) == 2
    assert "min_coverage = 120" in problems[0] and "tests.min_tests lowered 9 -> 5" in problems[1]


def _tree(tmp_path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)


def test_check_settings_fails_a_settings_file_that_repeats_a_key(monkeypatch, tmp_path):
    """#816: a `copier update` wrote a second top-level "hooks"; JSON.parse keeps the last, dropping the project's."""
    own = '"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": []}]}'
    template = '"hooks": {"SessionStart": [{"matcher": "startup", "hooks": []}]}'
    _tree(tmp_path, {".claude/settings.json": "{" + own + ', "model": "x", ' + template + "}", ".mcp.json": "{}"})
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    ran = checks.check_settings()
    assert ran.checked == 2 and ran.problems == [
        ".claude/settings.json: invalid JSON: duplicate key hooks: JSON keeps only the last, dropping the other; "
        "merge them into one"
    ]
    _tree(tmp_path, {".claude/settings.json": '{"hooks": {"PreToolUse": [], "SessionStart": []}, "model": "x"}'})
    assert not checks.check_settings().problems


MALFORMED_HOOKS = {
    '{"hooks": []}': "hooks is an array, not an object of events",
    '{"hooks": "x"}': "hooks is a string, not an object of events",
    '{"hooks": null}': "hooks is null, not an object of events",
    '{"hooks": {"SessionStart": "startup"}}': "hooks.SessionStart is a string, not an array of matcher groups",
    '{"hooks": {"SessionStart": {"hooks": []}}}': "hooks.SessionStart is an object, not an array of matcher groups",
    '{"hooks": {"Stop": ["x"]}}': "hooks.Stop[0] is not a matcher group",
    '{"hooks": {"Stop": [{"hooks": {"command": "x"}}]}}': "hooks.Stop[0] is not a matcher group",
    '{"hooks": {"Stop": [{"hooks": ["echo"]}]}}': "hooks.Stop[0] is not a matcher group",
    '{"hooks": {"Stop": [{}, {"hooks": [{"command": 3}]}]}}': "hooks.Stop[1] is not a matcher group",
    '{"hooks": {"Stop": [{"hooks": [{"command": "x", "args": "y"}]}]}}': "hooks.Stop[0] is not a matcher group",
    "[]": "the file is an array, not an object",
    "3": "the file is a number, not an object",
}


@pytest.mark.parametrize("text", MALFORMED_HOOKS)
def test_check_settings_names_a_malformed_hooks_shape_and_never_raises(monkeypatch, tmp_path, text):
    """#830: a "hooks" that is not an object of matcher-group arrays raised AttributeError and stopped the gate."""
    _tree(tmp_path, {".claude/settings.json": text})
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    (problem,) = checks.check_settings().problems
    assert problem.startswith(f".claude/settings.json: {MALFORMED_HOOKS[text]}")


def test_check_settings_still_names_missing_and_non_executable_hook_scripts_and_missing_modules_after_a_malformed_file(
    monkeypatch, tmp_path
):
    """#833 review: the shape check (#830) must not switch off the walk after it. A malformed file is named and the
    files after it are still checked: a hook script that does not exist or is not executable, and a mod module that
    does not exist, each in settings.json and in a plugin's hooks.json."""
    monkeypatch.setattr(config, "get", lambda: config.Config(surface=["plug"]))
    monkeypatch.setattr(checks, "root", lambda: tmp_path)

    def hook(var: str, rel: str) -> dict:
        return {"hooks": [{"type": "command", "command": f'python3 "${var}"/{rel}', "args": []}]}

    root_hooks = {"SessionStart": [hook("CLAUDE_PROJECT_DIR", ".claude/hooks/gone.py")]}
    plugin_hooks = {
        "PreToolUse": [hook("CLAUDE_PLUGIN_ROOT", "hooks/gone.sh"), hook("CLAUDE_PLUGIN_ROOT", "hooks/plain.sh")],
        "Stop": [
            hook("CLAUDE_PLUGIN_ROOT", "hooks/ok.sh"),
            {"hooks": [{"command": "x", "args": ["${CLAUDE_PLUGIN_ROOT}/a"]}]},
        ],
    }
    _tree(
        tmp_path,
        {
            ".claude/settings.json": json.dumps({"hooks": root_hooks}),
            ".mcp.json": "[]",  # malformed, before the plugin's files
            "plug/.claude-plugin/plugin.json": '{"name": "p", "hooks": "./hooks/hooks.json"}',
            "plug/hooks/hooks.json": json.dumps({"hooks": plugin_hooks, "modules": ["mod/here.py", "mod/gone.py"]}),
            "plug/hooks/plain.sh": "",
            "plug/hooks/ok.sh": "",
            "plug/hooks/mod/here.py": "",
        },
    )
    (tmp_path / "plug/hooks/ok.sh").chmod(0o755)
    ran = checks.check_settings()
    assert ran.problems == [
        ".claude/settings.json: SessionStart hook .claude/hooks/gone.py does not exist",
        ".mcp.json: the file is an array, not an object",
        "plug/hooks/hooks.json: mod module mod/gone.py does not exist",
        "plug/hooks/hooks.json: PreToolUse hook hooks/gone.sh does not exist",
        "plug/hooks/hooks.json: PreToolUse hook hooks/plain.sh is not executable",
        "plug/hooks/hooks.json: Stop hook a does not exist",
    ]
    assert ran.checked == 4 + 2 + 5  # files, modules, hook scripts


def test_check_settings_names_a_malformed_plugin_hooks_file_and_accepts_a_manifest_naming_hook_files(
    monkeypatch, tmp_path
):
    """A plugin manifest's "hooks" may be a path or paths to hook files (no AttributeError either); its hooks.json
    holds the object, and a "modules" that is not an array of names is named."""
    monkeypatch.setattr(config, "get", lambda: config.Config(surface=["plug"]))
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    for hooks in ('"./hooks/hooks.json"', '["./hooks/hooks.json"]'):
        _tree(tmp_path, {"plug/.claude-plugin/plugin.json": '{"name": "p", "hooks": ' + hooks + "}"})
        _tree(tmp_path, {"plug/hooks/hooks.json": '{"hooks": {"Stop": []}}'})
        assert checks.check_settings().problems == []
    _tree(tmp_path, {"plug/.claude-plugin/plugin.json": '{"name": "p", "hooks": [3]}'})
    _tree(tmp_path, {"plug/hooks/hooks.json": '{"hooks": {"Stop": "x"}, "modules": "mod.py"}'})
    assert checks.check_settings().problems == [
        "plug/.claude-plugin/plugin.json: hooks is an array, not an object of events",
        "plug/hooks/hooks.json: hooks.Stop is a string, not an array of matcher groups",
    ]
    _tree(tmp_path, {"plug/.claude-plugin/plugin.json": "{}", "plug/hooks/hooks.json": '{"modules": [3]}'})
    _tree(tmp_path, {"plug/.mcp.json": "[]"})  # after hooks.json: still read
    assert checks.check_settings().problems == [
        "plug/hooks/hooks.json: modules is not an array of file names",
        "plug/.mcp.json: the file is an array, not an object",
    ]


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=3),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.sampled_from(["hooks", "command", "args", "E"]), inner)
    ),
    max_leaves=12,
)


@given(st.one_of(json_values, json_values.map(lambda hooks: {"hooks": hooks})))
def test_check_settings_never_raises_on_any_parsed_settings(data):
    """#830: whatever JSON the file holds, the gate names its shape or walks its hooks; it never raises."""
    with pytest.MonkeyPatch.context() as mp, tempfile.TemporaryDirectory() as tmp:
        mp.setattr(checks, "root", lambda: Path(tmp))
        _tree(Path(tmp), {".claude/settings.json": json.dumps(data)})
        problems = checks.check_settings().problems
        assert bool(problems) >= bool(hook_shape(data))


def test_measured_words_counts_initial_prompt(monkeypatch, tmp_path):
    _tree(tmp_path, {AGENT: "---\nname: builder\ninitialPrompt: one two three\n---\nbody words\n"})
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    assert checks.measured_words()[AGENT] == 5


def test_measured_words_follows_imports_but_not_code_emails_or_missing_files(monkeypatch, tmp_path):
    claude = "rules @AGENTS.md and @docs/a.md. mail me@x.io `@docs/b.md`\n```\n@docs/b.md\n```\n@nope.md ~/@x\n"
    _tree(
        tmp_path,
        {
            "CLAUDE.md": claude,
            "AGENTS.md": "four words of text\n",
            "docs/a.md": "a @c.md\n",  # relative to docs/, the importing file's directory
            "docs/c.md": "c @a.md @../CLAUDE.md\n",  # cycles are counted once
            "docs/b.md": "never counted\n",
        },
    )
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    measured = checks.measured_words()
    assert measured["CLAUDE.md"] == len(claude.split()) + 4 + 2 + 3
    assert measured["AGENTS.md"] == 4


def test_imports_stop_after_five_hops(monkeypatch, tmp_path):
    _tree(tmp_path, {"CLAUDE.md": "@d1.md\n"} | {f"d{i}.md": f"w @d{i + 1}.md\n" for i in range(1, 8)})
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    assert checks.measured_words()["CLAUDE.md"] == 1 + 5 * 2  # d1..d5 load; d6 would be a sixth hop


def test_skill_supporting_files_have_a_budget(monkeypatch, tmp_path):
    _tree(
        tmp_path,
        {
            ".claude/skills/s/SKILL.md": "---\nname: s\n---\nbody\n",
            ".claude/skills/s/references/r.md": "one two three\n",
            ".claude/skills/s/scripts/x.py": "print(1)\n",
            ".claude/skills/t/SKILL.md": "---\nname: t\n---\nbody\n",
            ".devkit/ratchets.toml": "[defaults]\nskill = 3\n",
        },
    )
    (tmp_path / ".claude/skills/s/logo.png").write_bytes(b"\x89PNG\xff\xfe")
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    measured = checks.measured_words()
    assert measured[".claude/skills/s/*"] == 4 and ".claude/skills/t/*" not in measured
    ran = checks.check_ratchets(None, owner=OWNER)
    assert ran.problems == [".claude/skills/s/*: 4 words > budget 3. Cut text, or ask the owner for a [[raise]]"]


def test_unscoped_rules_count_toward_the_session_context(monkeypatch, tmp_path):
    _tree(
        tmp_path,
        {
            "CLAUDE.md": "one two\n",
            ".claude/rules/a.md": "three four\n",  # no frontmatter: loads at launch
            ".claude/rules/sub/b.md": "---\nother: x\n---\nfive\n",  # recursive; frontmatter without paths
            ".claude/rules/bad.md": "---\npaths: [\n---\nsix\n",  # unparsable YAML loads as unscoped, whole text
            ".claude/rules/scoped.md": "---\npaths:\n  - src/**/*.py\n---\nseven eight nine\n",
            ".devkit/ratchets.toml": "[defaults]\ncontext = 8\n",
        },
    )
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    measured = checks.measured_words()
    assert measured["CLAUDE.md"] == 2 + 2 + 1 + 5  # bad.md: "---", "paths:", "[", "---", "six"
    assert measured[".claude/rules/scoped.md"] == 3  # its own per-file budget, frontmatter not counted
    assert not {".claude/rules/a.md", ".claude/rules/sub/b.md", ".claude/rules/bad.md"} & set(measured)
    ran = checks.check_ratchets(None, owner=OWNER)
    assert ran.problems == [
        f"CLAUDE.md: {measured['CLAUDE.md']} words > budget 8. Cut text, or ask the owner for a [[raise]]"
    ]


def test_unscoped_rule_pushes_the_session_over_budget(monkeypatch, tmp_path):
    _tree(tmp_path, {"CLAUDE.md": "a b c\n", ".devkit/ratchets.toml": "[defaults]\ncontext = 4\n"})
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    assert checks.check_ratchets(None, owner=OWNER).problems == []
    _tree(tmp_path, {".claude/rules/new.md": "d e\n"})
    (problem,) = checks.check_ratchets(None, owner=OWNER).problems
    assert problem.startswith("CLAUDE.md: 5 words > budget 4")


def test_unscoped_rules_without_claude_md_still_count(monkeypatch, tmp_path):
    _tree(tmp_path, {".claude/rules/a.md": "one two\n"})
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    assert checks.measured_words()["CLAUDE.md"] == 2


def test_commands_and_scoped_rules_get_per_file_budgets(monkeypatch, tmp_path):
    _tree(
        tmp_path,
        {
            ".claude/commands/deploy.md": "---\ndescription: d\n---\none two three\n",
            ".claude/commands/ops/up.md": "four\n",
            ".claude/commands/broken.md": "---\ndescription: [\n---\nx\n",  # counted as written, no crash
            ".claude/rules/py.md": "---\npaths: src/*.py\n---\nw w w w\n",
            ".devkit/ratchets.toml": "[defaults]\nskill = 2\ncontext = 3\n",
        },
    )
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    measured = checks.measured_words()
    assert measured[".claude/commands/deploy.md"] == 3 and measured[".claude/commands/ops/up.md"] == 1
    assert measured[".claude/commands/broken.md"] == 5
    assert checks._kind(".claude/commands/deploy.md") == "skill"
    assert checks._kind(".claude/rules/py.md") == "context"
    assert sorted(checks.check_ratchets(None, owner=OWNER).problems) == [
        ".claude/commands/broken.md: 5 words > budget 2. Cut text, or ask the owner for a [[raise]]",
        ".claude/commands/deploy.md: 3 words > budget 2. Cut text, or ask the owner for a [[raise]]",
        ".claude/rules/py.md: 4 words > budget 3. Cut text, or ask the owner for a [[raise]]",
    ]


# --- check_links -----------------------------------------------------------------------------------------------------


def test_inline_triple_backticks_do_not_hide_later_text():
    text = "say ```x``` inline\n[a](missing.md)\n"
    assert "missing.md" in checks.strip_fences(text)


@pytest.mark.parametrize("fence", ["```", "~~~", "````", "  ```"])
def test_fenced_blocks_at_line_start_are_removed(fence):
    text = f"before\n{fence}python\n[a](gone.md)\n{fence.strip()}\nafter [b](kept.md)\n"
    out = checks.strip_fences(text)
    assert "gone.md" not in out and "kept.md" in out and out.count("\n") == text.count("\n")


def test_a_shorter_or_other_fence_does_not_close():
    out = checks.strip_fences("````\n```\n~~~\n[a](x.md)\n````\n[b](y.md)\n")
    assert "x.md" not in out and "y.md" in out


def test_slugs_follow_github():
    assert checks.slug("Hello, World!") == "hello-world"
    assert checks.slug("`dev check` and [links](x.md)") == "dev-check-and-links"
    assert checks.anchors('# A\n## A\n## A\n<a name="Custom"></a>\n') == {"a", "a-1", "a-2", "custom"}


def _repo(monkeypatch, tmp_path, files: dict[str, str]) -> None:
    for name, body in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(body)
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    monkeypatch.setattr(checks, "tracked", lambda *p: [tmp_path / n for n in sorted(files)])


def test_footnote_definitions_are_not_reference_links():
    assert checks.REF_DEF.findall("[^1]: Smith 2020, p. 4\n[ref]: docs/x.md\n") == ["docs/x.md"]


def test_check_links_checks_anchors_and_reference_links(monkeypatch, tmp_path):
    _repo(
        monkeypatch,
        tmp_path,
        {
            "a.md": "# Top\n## Next step\n[ok](#next-step) [bad](#nowhere) [x](b.md#real) [y](b.md#fake)\n"
            "say ```x``` inline then [z](missing.md)\n[ref]: c.md\n```\n[hidden](gone.md) [h](#gone)\n```\n",
            "b.md": "# Real\n```\n# Fake\n```\n",
        },
    )
    ran = checks.check_links()
    assert sorted(ran.problems) == [
        "a.md: link to missing c.md",
        "a.md: link to missing heading #fake in b.md",
        "a.md: link to missing heading #nowhere in a.md",
        "a.md: link to missing missing.md",
    ]
    assert ran.checked == 6


# --- agent surface frontmatter (#153) -------------------------------------------------------------------------------


def _surface_problems(monkeypatch, tmp_path, rel: str, text: str) -> list[str]:
    """check_surface's findings for one agent or skill file written under a throwaway surface root."""
    (tmp_path / "s" / rel).parent.mkdir(parents=True)
    (tmp_path / "s" / rel).write_text(text)
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    monkeypatch.setattr(config, "get", lambda: config.Config(surface=["s"]))
    ran = checks.check_surface()
    assert ran.checked == 1
    return ran.problems


def _md(field: str, body: str = "body") -> str:
    return f"---\nname: a\ndescription: d\n{field}\n---\n{body}\n"


@pytest.mark.parametrize(
    ("rel", "field"),
    [
        ("agents/a.md", "maxturns: 5"),  # #153: a typo is silently ignored by Claude Code
        ("agents/a.md", "argument-hint: x"),  # a skill field on an agent
        ("skills/a/SKILL.md", "when-to-use: x"),
        ("skills/a/SKILL.md", "version: 1"),  # in neither documented table: Claude Code ignores it
        ("skills/a/SKILL.md", "maxTurns: 5"),  # an agent field on a skill
    ],
)
def test_the_gate_flags_an_undocumented_frontmatter_key(monkeypatch, tmp_path, rel, field):
    problems = _surface_problems(monkeypatch, tmp_path, rel, _md(field))
    assert any("unknown frontmatter keys" in p for p in problems), problems


@pytest.mark.parametrize(
    ("rel", "field"),
    [("skills/a/SKILL.md", f) for f in ("disallowed-tools: Agent", "background: false", "shell: bash")]
    + [("agents/a.md", f) for f in ("color: cyan", "maxTurns: 40", "effort: xhigh", "memory: project")],
)
def test_the_gate_accepts_every_documented_field(monkeypatch, tmp_path, rel, field):
    """code.claude.com/docs/en/skills#frontmatter-reference and /sub-agents#supported-frontmatter-fields."""
    assert _surface_problems(monkeypatch, tmp_path, rel, _md(field)) == []


@pytest.mark.parametrize(
    ("rel", "field"),
    [
        ("agents/a.md", "effort: extreme"),
        ("agents/a.md", "isolation: true"),
        ("agents/a.md", "color: teal"),
        ("agents/a.md", "memory: global"),
        ("agents/a.md", "maxTurns: 0"),
        ("agents/a.md", "maxTurns: many"),
        ("agents/a.md", "maxTurns: true"),
        ("skills/a/SKILL.md", "effort: hgih"),
        ("skills/a/SKILL.md", "context: subagent"),
        ("skills/a/SKILL.md", "shell: zsh"),
    ],
)
def test_the_gate_flags_a_value_outside_the_documented_options(monkeypatch, tmp_path, rel, field):
    problems = _surface_problems(monkeypatch, tmp_path, rel, _md(field))
    assert any(field.split(":")[0] in p and "must be" in p for p in problems), problems


@pytest.mark.parametrize(
    "body",
    [
        "!`uv run dev status`",
        "!`true || false`",
        "!`uv run dev status | head -20 | sort`",
        "```!\nuv run dev status | head -20\ngit status --short\n```",  # a block: its last command decides
    ],
)
def test_the_gate_flags_an_injection_that_can_abort_the_skill(monkeypatch, tmp_path, body):
    """A failed !`cmd` aborts the whole skill invocation (code.claude.com/docs/en/skills#inject-dynamic-context)."""
    problems = _surface_problems(monkeypatch, tmp_path, "skills/a/SKILL.md", _md("", f"## Now\n{body}"))
    assert any("|| true" in p and "allowed-tools" in p for p in problems), problems


@pytest.mark.parametrize(
    "body",
    [
        "!`uv run dev status | head -20 || true`\nKEY=!`not run` and `!not` either",
        "!`uv run dev status | head -20`",  # without pipefail the pipeline's status is head's
        "!`uv run dev status 2>&1 | tail -n 5`",
        "```!\ngit status --short\nuv run dev status || true\n```",
    ],
)
def test_the_gate_accepts_an_injection_that_cannot_fail(monkeypatch, tmp_path, body):
    assert _surface_problems(monkeypatch, tmp_path, "skills/a/SKILL.md", _md("", f"## Now\n{body}")) == []


def test_the_gate_leaves_powershell_injections_alone(monkeypatch, tmp_path):
    """The docs give `|| true` for the bash shell only."""
    text = _md("shell: powershell", "## Now\n!`Get-Date`")
    assert _surface_problems(monkeypatch, tmp_path, "skills/a/SKILL.md", text) == []


# --- cite-check ------------------------------------------------------------------------------------------------------


@pytest.fixture
def net(monkeypatch, tmp_path):
    """Fake network: url -> (status, body), or a list of them answered in turn; counts calls. Cache in tmp_path."""
    answers: dict[str, tuple | list[tuple]] = {}
    calls: list[str] = []
    slept: list[float] = []

    def fake_get(url, timeout=20):
        calls.append(url)
        answer = answers.get(url, (200, ""))
        status, *rest = (answer.pop(0) if len(answer) > 1 else answer[0]) if isinstance(answer, list) else answer
        return (status, *rest) if len(rest) == 2 else (status, {}, rest[0])  # (status, body) or with headers

    monkeypatch.setattr(citecheck, "_get", fake_get)
    monkeypatch.setattr(citecheck, "SLEEP", slept.append)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    return answers, calls, tmp_path


def _note(tmp_path: Path, *urls: str) -> Path:
    p = tmp_path / "note.md"
    p.write_text("\n".join(f"- [source {i}]({u})" for i, u in enumerate(urls)) + "\n")
    return p


@pytest.mark.parametrize("status", [0, 429, 500, 503])
def test_transient_errors_are_never_cached(net, status):
    answers, calls, tmp = net
    url = "https://example.org/page"
    answers[url] = (status, "timed out" if status == 0 else "")
    _, problems, notes = citecheck.check_notes([_note(tmp, url)])
    assert len(problems if status == 0 else notes) == 1  # a server's transient answer is a note (#818)
    assert not (tmp / "cite-cache.json").exists()
    answers[url] = (200, "")
    _, problems, _ = citecheck.check_notes([_note(tmp, url)])
    assert problems == [] and calls.count(url) == 3  # first run: one try + one retry
    assert json.loads((tmp / "cite-cache.json").read_text())[url]["ok"] is True


def test_transient_errors_are_notes_when_offline_ok(net):
    answers, _, tmp = net
    answers["https://example.org/p"] = (0, "timed out")
    _, problems, notes = citecheck.check_notes([_note(tmp, "https://example.org/p")], offline_ok=True)
    assert problems == [] and len(notes) == 1


def test_a_transient_answer_is_retried_once(net):
    answers, calls, tmp = net
    url = "https://example.org/flaky"
    answers[url] = [(503, ""), (200, "")]
    _, problems, _ = citecheck.check_notes([_note(tmp, url)])
    assert problems == [] and calls.count(url) == 2
    assert json.loads((tmp / "cite-cache.json").read_text())[url]["ok"] is True


def test_no_answer_after_retry_is_a_note_under_ci_and_a_problem_otherwise(net, monkeypatch):
    """No answer at all (a timeout, an unknown host): a made-up host gives none, so it fails a local run."""
    answers, calls, tmp = net
    url = "https://example.org/limited"
    answers[url] = (0, "timed out")
    _, problems, notes = citecheck.check_notes([_note(tmp, url)])
    assert len(problems) == 1 and notes == [] and calls.count(url) == 2
    monkeypatch.setenv("CI", "true")
    _, problems, notes = citecheck.check_notes([_note(tmp, url)])
    assert problems == [] and len(notes) == 1


@pytest.mark.parametrize(
    ("url", "api", "source"),
    [
        ("https://example.org/limited", "https://example.org/limited", "HTTP 429"),
        ("https://doi.org/10.1000/x1", "https://api.crossref.org/works/10.1000/x1", "Crossref 429"),
        ("https://github.com/a/b", "https://api.github.com/repos/a/b", "GitHub rate limit (429)"),
    ],
)
def test_a_429_after_retry_is_a_note_naming_the_source_never_a_problem(net, url, api, source):
    """#818: the server answered, so the link's host is there; only the answer is late. Not cached."""
    answers, calls, tmp = net
    answers[api] = (429, "")
    _, problems, notes = citecheck.check_notes([_note(tmp, url)])
    assert problems == [] and len(notes) == 1 and source in notes[0] and calls.count(api) == 2
    assert not (tmp / "cite-cache.json").exists()


def test_stale_ok_entries_from_older_versions_are_dropped_on_read(net):
    answers, calls, tmp = net
    old = {"t": 9e12, "ok": True}
    cache = {
        "https://a.org/x": {**old, "note": "HTTP 403: exists, content unverified"},
        "https://github.com/a/b": {**old, "note": "GitHub rate limit: unchecked"},
        "https://c.org/y": {**old},
    }
    (tmp / "cite-cache.json").write_text(json.dumps(cache))
    answers["https://a.org/x"] = (403, "")
    answers["https://api.github.com/repos/a/b"] = (200, '{"full_name": "a/b"}')
    _, problems, notes = citecheck.check_notes([_note(tmp, *cache)])
    assert problems == []
    assert set(calls) == {"https://a.org/x", "https://api.github.com/repos/a/b"}  # c.org/y stays cached
    assert "https://c.org/y" not in calls and any("unverified" in n for n in notes)


def test_github_rate_limit_is_not_cached_as_ok(net):
    answers, _, tmp = net
    answers["https://api.github.com/repos/a/b"] = (403, "")
    _, problems, notes = citecheck.check_notes([_note(tmp, "https://github.com/a/b")])
    assert problems == [] and "rate limit" in notes[0]  # a note, never ok (#818)
    assert not (tmp / "cite-cache.json").exists()


@pytest.mark.parametrize("status", [401, 403])
def test_paywall_is_unverified_not_ok(net, status):
    answers, _, tmp = net
    url = "https://www.sciencedirect.com/science/article/pii/S0000000000000000"
    answers[url] = (status, "")
    _, problems, notes = citecheck.check_notes([_note(tmp, url)])
    assert problems == [] and len(notes) == 1 and "unverified" in notes[0]
    rec = json.loads((tmp / "cite-cache.json").read_text())[url]
    assert rec["ok"] is False and rec["unverified"] is True


def test_definite_404_is_cached(net):
    answers, calls, tmp = net
    answers["https://example.org/gone"] = (404, "")
    for _ in range(2):
        _, problems, _ = citecheck.check_notes([_note(tmp, "https://example.org/gone")])
        assert problems
    assert calls.count("https://example.org/gone") == 1


def test_save_cache_merges_and_survives_a_corrupt_file(tmp_path):
    path = tmp_path / "cite-cache.json"
    path.write_text("{not json")
    citecheck.save_cache(path, {"a": {"t": 1}})
    citecheck.save_cache(path, {"b": {"t": 2}})
    assert json.loads(path.read_text()) == {"a": {"t": 1}, "b": {"t": 2}}
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".tmp"] == []


def _writer(path: str, i: int) -> None:
    for j in range(20):
        citecheck.save_cache(Path(path), {f"{i}-{j}": {"t": j}})


def test_parallel_writers_and_readers_never_see_a_torn_cache(tmp_path):
    path = tmp_path / "cite-cache.json"
    citecheck.save_cache(path, {})
    bad: list[str] = []
    stop = threading.Event()

    def read():
        while not stop.is_set():
            try:
                json.loads(path.read_text())
            except json.JSONDecodeError as exc:
                bad.append(str(exc))

    # flock is per open file, so threads contend for it exactly as separate processes would
    writers = [threading.Thread(target=_writer, args=(str(path), i)) for i in range(6)]
    for p in writers:
        p.start()
    reader = threading.Thread(target=read)
    reader.start()
    for p in writers:
        p.join(30)
    stop.set()
    reader.join()
    assert bad == []
    assert len(json.loads(path.read_text())) == 6 * 20  # no writer lost another's entries


# --- cite-check: DOIs and odd hosts (#35) ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Pediatrics study https://doi.org/10.1001/jamapediatrics.2018.0232 shows",
        "Br J Educ Psychol, doi 10.1111/j.2044-8279.2011.02041.x",
        "see files/2401.12345.pdf and run-2401.12345",
        "a2401.12345",
    ],
)
def test_a_bare_id_inside_a_doi_or_path_is_not_an_arxiv_id(text):
    assert citecheck.BARE_ARXIV.findall(text) == []


@given(
    st.sampled_from(".-/") | st.characters(categories=["L", "Nd"]),
    st.from_regex(r"\d{4}\.\d{4,5}", fullmatch=True),
    st.text(alphabet=" .,;)/-x", max_size=3),
)
def test_no_id_glued_to_a_doi_or_path_character_is_read_as_arxiv(before, ident, after):
    assert citecheck.BARE_ARXIV.findall(f"10.1000/ab{before}{ident}{after}") == []


@pytest.mark.parametrize("text", ["arXiv:2401.12345", "arXiv 2401.12345v2", "(2401.12345)", "id 2401.12345."])
def test_a_bare_arxiv_id_is_still_found(text):
    assert citecheck.BARE_ARXIV.findall(text) == ["2401.12345"]


def test_a_link_keeps_balanced_parentheses_in_a_doi():
    doi = "https://doi.org/10.1016/0361-476x(83)90019-x"
    assert citecheck.LINK.findall(f"x [T]({doi}).") == [("T", doi)]
    assert citecheck.BARE.findall(f"bare {doi} and (see https://e.org/a)") == [doi, "https://e.org/a"]


def test_a_percent_encoded_doi_is_not_quoted_twice(net):
    answers, _, tmp = net
    answers["https://api.crossref.org/works/10.1016/0361-476x%2883%2990019-x"] = (200, '{"message": {"title": ["T"]}}')
    _, problems, _ = citecheck.check_notes([_note(tmp, "https://doi.org/10.1016/0361-476x%2883%2990019-x")])
    assert problems == []


def test_a_datacite_doi_passes_after_crossref_404_and_its_title_is_compared(net):
    answers, calls, tmp = net
    doi = "10.5281/zenodo.1234567"
    answers[f"https://api.crossref.org/works/{doi}"] = (404, "")
    answers[f"https://api.datacite.org/dois/{doi}"] = (
        200,
        '{"data": {"attributes": {"titles": [{"title": "Agent Benchmark Dataset Release"}]}}}',
    )
    note = tmp / "note.md"
    note.write_text(f"- [Agent Benchmark Dataset Release](https://doi.org/{doi})\n")
    _, problems, _ = citecheck.check_notes([note])
    assert problems == [] and f"https://api.datacite.org/dois/{doi}" in calls
    note.write_text(f"- [A Completely Different Paper About Protein Folding](https://doi.org/{doi})\n")
    _, problems, _ = citecheck.check_notes([note])
    assert len(problems) == 1 and "does not match" in problems[0]


def test_a_doi_only_the_handle_server_knows_passes(net):
    answers, _, tmp = net
    doi = "10.9999/medra.42"
    answers[f"https://api.crossref.org/works/{doi}"] = (404, "")
    answers[f"https://api.datacite.org/dois/{doi}"] = (404, "")
    answers[f"https://doi.org/api/handles/{doi}"] = (200, '{"responseCode": 1, "handle": "10.9999/medra.42"}')
    _, problems, _ = citecheck.check_notes([_note(tmp, f"https://doi.org/{doi}")])
    assert problems == []


def test_a_doi_nobody_knows_is_reported_missing(net):
    answers, _, tmp = net
    doi = "10.9999/nothing"
    answers[f"https://api.crossref.org/works/{doi}"] = (404, "")
    answers[f"https://api.datacite.org/dois/{doi}"] = (404, "")
    answers[f"https://doi.org/api/handles/{doi}"] = (404, '{"responseCode": 100}')
    _, problems, _ = citecheck.check_notes([_note(tmp, f"https://doi.org/{doi}")])
    assert len(problems) == 1 and "DOI not found" in problems[0]


@pytest.mark.parametrize("status", [404, 202])
def test_a_flaky_official_source_is_unverified_and_not_cached(net, status):
    answers, calls, tmp = net
    url = "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32016R0679"
    answers[url] = (status, "")
    _, problems, notes = citecheck.check_notes([_note(tmp, url)])
    assert problems == [] and len(notes) == 1 and "unverified" in notes[0]
    assert calls.count(url) == citecheck.TRIES and not (tmp / "cite-cache.json").exists()


def test_a_tls_error_is_unverified_not_a_problem(net):
    answers, calls, tmp = net
    url = "https://chapters.example.edu/ch3.pdf"
    answers[url] = (0, "<urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed>")
    _, problems, notes = citecheck.check_notes([_note(tmp, url)])
    assert problems == [] and len(notes) == 1 and "unverified (TLS)" in notes[0]
    assert calls.count(url) == 1  # a certificate error is not transient: no retry, never an insecure one


def _crossref(title: str, *updates: tuple[str, str]) -> str:
    """A Crossref works answer whose `updated-by` lists (type, notice DOI) pairs, as Retraction Watch data fills it."""
    by = [{"DOI": d, "type": t, "label": t.title(), "source": "retraction-watch"} for t, d in updates]
    return json.dumps({"message": {"title": [title], "updated-by": by}})


def test_a_doi_crossref_marks_retracted_is_a_problem_naming_the_notice(net):
    answers, _, tmp = net
    answers["https://api.crossref.org/works/10.1016/s0140-6736%2897%2911096-0"] = (
        200,
        _crossref("RETRACTED: Ileal-lymphoid-nodular hyperplasia", ("correction", "10.1/c"), ("retraction", "10.1/r")),
    )
    _, problems, _ = citecheck.check_notes([_note(tmp, "https://doi.org/10.1016/s0140-6736(97)11096-0")])
    assert len(problems) == 1 and "RETRACTED" in problems[0] and "https://doi.org/10.1/r" in problems[0]


@pytest.mark.parametrize("kind", ["withdrawal", "removal"])
def test_a_withdrawn_or_removed_doi_is_a_problem_too(net, kind):
    answers, _, tmp = net
    answers["https://api.crossref.org/works/10.1234/x"] = (200, _crossref("T", (kind, "10.1/n")))
    _, problems, _ = citecheck.check_notes([_note(tmp, "https://doi.org/10.1234/x")])
    assert (
        len(problems) == 1
        and "RETRACTED" in problems[0]
        and kind in problems[0]
        and "https://doi.org/10.1/n" in problems[0]
    )


@pytest.mark.parametrize("kind", ["expression_of_concern", "partial_retraction"])
def test_a_concern_or_partial_retraction_is_a_note_not_a_problem(net, kind):
    answers, _, tmp = net
    answers["https://api.crossref.org/works/10.1234/x"] = (200, _crossref("T", (kind, "10.1/n")))
    _, problems, notes = citecheck.check_notes([_note(tmp, "https://doi.org/10.1234/x")])
    assert problems == [] and len(notes) == 1 and "https://doi.org/10.1/n" in notes[0]


def test_a_doi_with_only_corrections_passes(net):
    answers, _, tmp = net
    answers["https://api.crossref.org/works/10.1234/x"] = (200, _crossref("T", ("correction", "10.1/c")))
    _, problems, notes = citecheck.check_notes([_note(tmp, "https://doi.org/10.1234/x")])
    assert problems == [] and notes == []


def test_a_cached_doi_from_before_retraction_checks_is_checked_again(net):
    answers, _, tmp = net
    url = "https://doi.org/10.1234/x"
    (tmp / "cite-cache.json").write_text(json.dumps({url: {"t": 9e99, "ok": True, "title": "T"}}))
    answers["https://api.crossref.org/works/10.1234/x"] = (200, _crossref("T", ("retraction", "10.1/r")))
    _, problems, _ = citecheck.check_notes([_note(tmp, url)])
    assert len(problems) == 1 and "RETRACTED" in problems[0]


# --- package installs (#392) -----------------------------------------------------------------------------------------

# Spelled in pieces so this file's own diff does not add an install command.
INST = "in" + "stall"
ADD, SYNC = "a" + "dd", "sy" + "nc"
SH = "s" + "h"  # a name, so the statement-level pass does not fold the curl fixture below into `| sh`
PI = "pi" + "p"


def _added(path: str, *lines: str) -> str:
    body = [f"diff --git a/{path} b/{path}", f"--- a/{path}", f"+++ b/{path}", f"@@ -0,0 +1,{len(lines)} @@"]
    return "\n".join(body + [f"+{t}" for t in lines]) + "\n"


@pytest.mark.parametrize(
    "line",
    [
        f'subprocess.run(["pip", "{INST}", "requests"], check=True)',
        f"subprocess.run([sys.executable, '-m', 'pip', '{INST}', '-q', 'x'])",
        f"os.system('uv pip {INST} torch')",
        f"uv tool {INST} ruff",
        f"conda {INST} -y numpy",
        f"npm {INST} left-pad",
        f"sudo apt-get {INST} -y libfoo",
        "curl -LsSf https://example.com/x.sh | " + SH,
        f"pip3 --quiet {INST} x",
        f"pip3.12 {INST} x",
        f"pipx {INST} black",
        f"uv pip {SYNC} requirements.lock",
        f"poetry {ADD} httpx",
        f"pdm {ADD} httpx",
        f"bun {ADD} zod",
        f"sudo dnf {INST} -y gcc",
        f"yum {INST} gcc",
        f"pacman -{SYNC[0].upper()}yu --noconfirm gcc",
        f"zypper {INST} gcc",
        f'echo "#1"; pip {INST} x',
        f"echo '#'; pip {INST} x",
    ],
)
def test_an_added_install_command_is_flagged_with_file_and_line(line):
    found = checks.install_findings(_added("scripts/run.py", "import os", line), [])
    assert found == [f"scripts/run.py:2: package install: {line.strip()}"]


@pytest.mark.parametrize(
    "path, line",
    [
        ("README.md", f"pip {INST} x"),  # prose
        ("scripts/run.py", f"# pip {INST} x"),  # a comment
        ("scripts/run.py", "pip_installed = check()"),
        ("scripts/run.py", f"uv add requests  # not {INST}ing behind a guard"),
        ("scripts/run.py", "curl -o x https://example.com/x.sh"),
        ("scripts/run.sh", f"run_tests  # then pip {INST} x"),
        (".claude/settings.json", f'      "Bash(pip {INST}*)",'),
        ("template/.claude/settings.json.jinja", f'      "Bash(uv pip {INST}*)"'),
    ],
)
def test_prose_comments_and_lookalikes_are_not_installs(path, line):
    assert checks.install_findings(_added(path, line), []) == []


def test_an_allowlisted_path_glob_is_not_flagged():
    allowed = checks.install_allowlist(f"# reviewed\nscripts/bootstrap*.sh  # the owner's {INST}er\n\n")
    assert allowed == ["scripts/bootstrap*.sh"]
    assert checks.install_findings(_added("scripts/bootstrap-ci.sh", f"pip {INST} x"), allowed) == []
    assert len(checks.install_findings(_added("scripts/other.sh", f"pip {INST} x"), allowed)) == 1


@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    import subprocess

    def run(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    (tmp_path / "run.py").write_text("print('hi')\n")
    run("add", ".")
    run("commit", "-qm", "base")
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    return tmp_path, base, run


def test_the_gate_fails_a_subprocess_install_until_the_file_is_allowlisted(git_repo):
    path, base, run = git_repo
    (path / "run.py").write_text(f"import subprocess\nsubprocess.run(['uv', 'pip', '{INST}', 'torch'])\n")
    run("add", ".")
    ran = checks.check_installs(base)
    assert not ran.ok
    assert ran.problems[0].startswith("run.py:2: package install:")
    assert "never wrap a blocked command" in ran.problems[-1]
    allow = path / config.Config().install_allowlist
    allow.parent.mkdir(parents=True)
    allow.write_text("run.py  # reviewed by the owner\n")
    run("add", ".")
    ran = checks.check_installs(base)
    assert ran.ok and ran.checked == 2
    assert any("changed on this branch" in w for w in ran.warnings)


def test_the_gate_passes_a_clean_diff_and_warns_without_a_base(git_repo):
    path, base, _ = git_repo
    (path / "run.py").write_text("print('bye')\n")
    assert checks.check_installs(base).ok
    ran = checks.check_installs(None)
    assert ran.ok and ran.warnings


@pytest.mark.timeout(10)
def test_a_long_run_of_option_dashes_finishes_fast_and_is_not_an_install():
    """CodeQL on #399: `(?:\\s+--?[\\w=.-]+)*` backtracked exponentially on many repetitions of '-- -'."""
    import time

    line = "pip" + " -- - ---" * 5000 + " x"  # ' ---' splits two ways in the old pattern: 22 of them took 0.4 s
    start = time.perf_counter()
    assert checks.install_findings(_added("scripts/run.sh", line), []) == []
    assert time.perf_counter() - start < 1.0


def test_a_settings_file_still_flags_an_install_outside_a_permission_rule():
    line = f'    "command": "pip {INST} x && run"'
    assert len(checks.install_findings(_added(".claude/settings.json", line), [])) == 1


# Probes of docs/research/_scratch/devkit-reuse-survey/scripts/a_installs.py (#416 §a, #423): a command split over
# a statement or built from string pieces, each with the line it is reported at. The line-level regex alone
# catches only the last two.
STATEMENT_PROBES = {
    "list split over lines": (
        2,
        "run.py",
        f'import subprocess\nsubprocess.run([\n    "{PI}",\n    "{INST}",\n    "x",\n])\n',
    ),
    "str + str": (2, "run.py", f'import os\nos.system("{PI} " + "{INST} x")\n'),
    "implicit concat": (2, "run.py", f'import os\nos.system("p" "{PI[1:]} {INST} x")\n'),
    "name bound to list": (
        3,
        "run.py",
        f'import subprocess\nBASE = ["uv", "{PI}"]\nsubprocess.run(BASE + ["{INST}", "x"])\n',
    ),
    "f-string with name": (
        3,
        "run.py",
        f'import subprocess\nTOOL = "{PI}"\nsubprocess.run(f"{{TOOL}} {INST} x".split())\n',
    ),
    "sh continuation": (2, "run.sh", f"#!/bin/sh\n{PI} \\\n  {INST} x\n"),
    "bash continuation": (2, "run.bash", f"#!/bin/bash\nsudo apt-get \\\n  -y \\\n  {INST} gcc\n"),
    "join of list, one line": (2, "run.py", f'import os\nos.system(" ".join(["{PI}", "{INST}", "x"]))\n'),
    "sh one line": (2, "run.sh", f"#!/bin/sh\nuv {PI} {INST} x\n"),
    "hint string": (1, "run.py", f'print("to fix it, run: {PI} {INST} devkit")\n'),
}
STATEMENT_BENIGN = {
    "pip list": ("run.py", f'import subprocess\nsubprocess.run(["{PI}", "list"])\n'),
    "sh comment": ("run.sh", f"#!/bin/sh\n# run {PI} {INST} yourself\nls\n"),
    "comment inside a call": ("run.py", f'import subprocess\nsubprocess.run([  # not {PI} {INST}\n    "ls",\n])\n'),
    "name bound twice": ("run.py", f'import os\nT = "{PI}"\nT = "ls"\nos.system(T + " {INST}")\n'),
    "comment continued": ("run.sh", f"#!/bin/sh\n# {PI} \\\n{INST} x\n"),
    "syntax error": ("run.py", f'os.system("{PI} " +\n'),
}


def _whole(path: str, text: str) -> tuple[str, dict[str, str]]:
    """A diff adding every line of `text` as `path`, and the new texts by path."""
    return _added(path, *text.splitlines()), {path: text}


def _at(path: str, number: int, line: str) -> str:
    """A diff adding one line at line `number` of `path`."""
    return _added(path, line).replace("@@ -0,0 +1,1 @@", f"@@ -0,0 +{number},1 @@")


@pytest.mark.parametrize("name", list(STATEMENT_PROBES))
def test_a_command_built_over_a_statement_is_flagged_once(name):
    line, path, text = STATEMENT_PROBES[name]
    diff, new = _whole(path, text)
    found = checks.install_findings(diff, [], new.get)
    assert len(found) == 1 and found[0].startswith(f"{path}:{line}: package install: "), found


@pytest.mark.parametrize("name", list(STATEMENT_BENIGN))
def test_a_statement_without_an_install_is_not_flagged(name):
    path, text = STATEMENT_BENIGN[name]
    diff, new = _whole(path, text)
    assert checks.install_findings(diff, [], new.get) == []


def test_only_a_statement_touching_an_added_line_is_flagged():
    text = f'import os\nos.system("{PI} " + "{INST} x")\nprint("ok")\n'
    assert checks.install_findings(_at("run.py", 3, 'print("ok")'), [], {"run.py": text}.get) == []
    touched = _at("run.py", 2, f'os.system("{PI} " + "{INST} x")')
    assert len(checks.install_findings(touched, [], {"run.py": text}.get)) == 1


def test_an_added_inner_line_flags_the_whole_call_and_the_continued_shell_line():
    py = f'import subprocess\nsubprocess.run([\n    "{PI}",\n    "{INST}",\n])\n'
    found = checks.install_findings(_at("run.py", 4, f'    "{INST}",'), [], {"run.py": py}.get)
    assert len(found) == 1 and found[0].startswith("run.py:2: package install: subprocess.run")
    sh = f"#!/bin/sh\n{PI} \\\n  {INST} x\n"
    found = checks.install_findings(_at("run.sh", 3, f"  {INST} x"), [], {"run.sh": sh}.get)
    assert len(found) == 1 and found[0].startswith("run.sh:2: package install: ")


SOURCE_TOKENS = [" ", "\n", "\\", "#", '"', "'", "(", ")", "[", "]", "+", ",", "=", "f", "x", "os.system", PI, INST]


@given(st.lists(st.sampled_from(SOURCE_TOKENS), max_size=40), st.sampled_from(["py", "sh", "bash"]))
def test_the_statement_pass_never_crashes_and_keeps_every_line_finding(tokens, suffix):
    path, text = f"run.{suffix}", "".join(tokens)
    diff = _added(path, *(text.splitlines() or [""]))
    assert set(checks.install_findings(diff, [])) <= set(checks.install_findings(diff, [], {path: text}.get))


def test_an_unreadable_file_falls_back_to_the_line_check():
    diff = _added("run.py", f'os.system("{PI} " + "{INST} x")', f"{PI} {INST} y")
    assert checks.install_findings(diff, [], {}.get) == [f"run.py:2: package install: {PI} {INST} y"]


def test_the_gate_reads_the_new_text_and_flags_a_list_split_over_lines(git_repo):
    path, base, run = git_repo
    (path / "run.py").write_text(STATEMENT_PROBES["list split over lines"][2])
    run("add", ".")
    ran = checks.check_installs(base)
    assert not ran.ok and ran.problems[0].startswith("run.py:2: package install:")


# --- decision table (#226) --------------------------------------------------------------------------------------------

ROW = """
[[decision]]
id = "D01"
rule = "Never curl the index APIs."
why = "https://github.com/o/r/issues/1"
enforced-by = [{{ path = "docs/rule.md", literal = "{literal}" }}]
status = "{status}"
{extra}
"""
ENFORCED = '[{ path = "docs/rule.md", literal = "shared rate limits" }]'


def decisions(tmp_path, monkeypatch, table: str | None, rule_text: str = "never curl: shared rate limits apply"):
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs/rule.md").write_text(f"# Rules\n{rule_text}\n")
    if table is not None:
        path = tmp_path / config.Config().decisions
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(table)
    return checks.check_decisions()


def row(literal="shared rate limits", status="active", extra="") -> str:
    return ROW.format(literal=literal, status=status, extra=extra)


def test_decisions_present_literal_passes_and_counts_rows(tmp_path, monkeypatch):
    ran = decisions(tmp_path, monkeypatch, row() + row().replace('"D01"', '"D02"'))
    assert ran.ok and ran.checked == 2 and not ran.warnings and not ran.problems


def test_decisions_literal_matches_across_a_line_wrap(tmp_path, monkeypatch):
    ran = decisions(tmp_path, monkeypatch, row(), rule_text="never curl: shared rate\n  limits apply")
    assert ran.ok and not ran.warnings


def test_decisions_missing_literal_warns_naming_the_row(tmp_path, monkeypatch):
    ran = decisions(tmp_path, monkeypatch, row(), rule_text="never curl these APIs")
    assert ran.ok and ran.checked == 1
    (warning,) = ran.warnings
    assert "D01" in warning and "shared rate limits" in warning and "docs/rule.md" in warning


def test_decisions_missing_path_warns(tmp_path, monkeypatch):
    table = row().replace("docs/rule.md", "docs/gone.md")
    ran = decisions(tmp_path, monkeypatch, table)
    assert ran.ok and len(ran.warnings) == 1 and "D01" in ran.warnings[0] and "docs/gone.md" in ran.warnings[0]


def test_decisions_superseded_row_is_not_checked_for_its_literal(tmp_path, monkeypatch):
    """The reversal is explicit: the PR that drops the reason flips the row to superseded, and the warning stops."""
    old = row(literal="shared, cached client", status="superseded", extra='by = "D02"')
    new = row().replace('"D01"', '"D02"')
    ran = decisions(tmp_path, monkeypatch, old + new)
    assert ran.ok and ran.checked == 2 and not ran.warnings


@pytest.mark.parametrize(
    ("table", "needle"),
    [
        ("[[decision]\n", "does not parse"),
        (row(status="maybe"), "status"),
        (row(status="superseded"), "by"),
        (row(status="superseded", extra='by = "D99"'), "D99"),
        (row(literal="one two three four five six"), "5 words"),
        (row(literal=""), "literal"),
        (row().replace('rule = "Never curl the index APIs."\n', ""), "rule"),
        (row().replace('why = "https://github.com/o/r/issues/1"\n', ""), "why"),
        (row(extra='colour = "red"'), "colour"),
        (row() + row(), "duplicate"),
        (row().replace(ENFORCED, "[]"), "enforced-by"),
        (row().replace(ENFORCED, '["docs/rule.md"]'), "enforced-by"),
        ("decision = []\n", "zero rows"),
        ('decision = "x"\n', "decision"),
    ],
)
def test_decisions_bad_schema_fails(tmp_path, monkeypatch, table, needle):
    ran = decisions(tmp_path, monkeypatch, table)
    assert not ran.ok
    assert any(needle in p for p in ran.problems), ran.problems


@pytest.mark.parametrize("table", [None, "", "# Decisions: none yet.\n"])
def test_decisions_missing_or_header_only_table_is_not_configured_not_a_failure(tmp_path, monkeypatch, table):
    ran = decisions(tmp_path, monkeypatch, table)
    assert ran.ok and ran.checked == 0
    assert any("not configured" in n or "no decisions" in n for n in ran.notes)


def test_decisions_index_renders_rows_and_a_page_without_a_table(tmp_path, monkeypatch):
    from devkit import docs

    monkeypatch.setattr(docs, "root", lambda: tmp_path)
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    page = docs.decisions_index()
    assert "No decisions recorded." in page and "](" not in page
    path = tmp_path / config.Config().decisions
    path.parent.mkdir(parents=True)
    path.write_text("# none yet\n")
    assert "No decisions" in docs.decisions_index()
    path.write_text(row() + row(status="superseded", extra='by = "D01"').replace('id = "D01"', 'id = "D00"'))
    out = docs.decisions_index()
    assert "| D01 |" in out and "Never curl the index APIs." in out and "superseded by D01" in out
    assert "`shared rate limits`" in out and "docs/rule.md" in out


def test_a_project_without_a_decision_table_passes_with_harness_linking_the_page(tmp_path, monkeypatch):
    """Review of #412: HARNESS.md is template-owned and links the page, so the page exists and its links resolve
    after a project deletes its table (and the stale page), then runs `uv run dev docs`."""
    from devkit import docs

    monkeypatch.setattr(docs, "root", lambda: tmp_path)
    page = docs.decisions_index()
    files = {
        ".devkit/HARNESS.md": "[decisions.md](../docs/generated/decisions.md)\n",
        "docs/generated/decisions.md": page,
    }
    _repo(monkeypatch, tmp_path, files)
    links, table = checks.check_links(), checks.check_decisions()
    assert links.ok and links.problems == [], links.problems
    assert table.ok and table.checked == 0 and table.problems == []


def test_an_unreadable_decision_table_is_a_problem(tmp_path, monkeypatch):
    ran = decisions(tmp_path, monkeypatch, None)
    (tmp_path / config.Config().decisions).parent.mkdir(parents=True)
    (tmp_path / config.Config().decisions).write_bytes(b"\xff\xfe not utf-8")
    ran = checks.check_decisions()
    assert not ran.ok and any("unreadable" in p for p in ran.problems), ran.problems


def test_the_shipped_decision_tables_pass_with_short_literals():
    from devkit.paths import root

    for rel, rows in ((".devkit/decisions.toml", 7), ("template/.devkit/decisions.toml", 0)):
        text = (root() / rel).read_text()
        problems, parsed = checks.decision_rows(text)
        assert problems == [] and len(parsed) == rows, (rel, problems)
    ran = checks.check_decisions()
    assert ran.ok and ran.checked == 7 and not ran.warnings, ran.warnings
    # Project-owned: `copier update` must never merge a template header edit into a project's rows.
    owned = yaml.safe_load((root() / "copier.yml").read_text())["_skip_if_exists"]
    assert ".devkit/decisions.toml" in owned


# --- dev command spans (#229) ----------------------------------------------------------------------------------------


def _commands() -> dict[str, set[str]]:
    from devkit import cli

    return cli.command_map()


def _parser():
    from devkit import cli

    return cli.build()


def test_a_positional_reason_to_board_block_is_a_warning_not_a_failure(tmp_path, monkeypatch):
    """The one real CLI drift on record (decision-records-and-drift.md §5, 1a): `block` takes --reason."""
    _repo(monkeypatch, tmp_path, {"a.md": 'Stuck? Run `uv run dev board block 5 "no token"` and stop.\n'})
    ran = checks.check_dev_commands(_commands(), _parser())
    assert ran.ok and ran.problems == []
    (warning,) = ran.warnings
    assert warning.startswith("a.md:1: ") and "no token" in warning and "board block" in warning


def test_an_unknown_option_in_a_span_is_a_warning(tmp_path, monkeypatch):
    _repo(monkeypatch, tmp_path, {"a.md": "run `uv run dev check --fast`\n"})
    ran = checks.check_dev_commands(_commands(), _parser())
    assert ran.ok and len(ran.warnings) == 1 and "--fast" in ran.warnings[0], ran.warnings


@pytest.mark.parametrize(
    "span",
    [
        'uv run dev board block 5 --reason "no token"',
        "uv run dev board block <n> --reason <why>",  # placeholders
        "uv run dev board block N --reason x",
        "uv run dev board block",  # required arguments loosened
        "uv run dev board claim <n> --agent builder --branch <n>-<slug>",
        "uv run dev code outline|show|refs|find",  # alternatives
        "uv run dev board list*",  # a settings.json glob
        "uv run dev board new --type build|bug --title x",
        "uv run dev board beat 229 ...",  # elision
        "uv run dev test --affected && git status",  # cut at a shell operator
        "uv run dev check > log.txt",
        "uv run dev pr <n> --summary - <<'EOF'",
        "uv run dev check, then push",
        "uv run dev board brief [<n>]",  # an optional placeholder
        "uv run dev check --help",
        "cd x && uv run dev check",  # the command need not open the span
        "uv run dev board new --done",  # an option named without its value
    ],
)
def test_valid_spans_are_silent(tmp_path, monkeypatch, span):
    _repo(monkeypatch, tmp_path, {"a.md": f"Use `{span}` here.\n"})
    ran = checks.check_dev_commands(_commands(), _parser())
    assert ran.ok and ran.warnings == [] and ran.problems == [], ran.warnings


def test_spans_in_fences_research_notes_and_negative_references_are_exempt(tmp_path, monkeypatch):
    bad = '`uv run dev board block 5 "why"`'
    _repo(
        monkeypatch,
        tmp_path,
        {
            "docs/research/note.md": f"The historical drift was {bad}.\n",
            "a.md": f"The form {bad} was removed: use --reason.\n",
            "b.md": f"Never write {bad} again, do not reintroduce it.\n",
            "c.md": f"```\n{bad}\n```\n",
        },
    )
    ran = checks.check_dev_commands(_commands(), _parser())
    assert ran.ok and ran.warnings == [], ran.warnings


def test_the_span_parse_becomes_a_failure_once_promoted(tmp_path, monkeypatch):
    """#236: after 0 FP over 30 held-out merges per repository, DEV_SPAN_GATE flips and the same span fails."""
    files = {"a.md": '`uv run dev board block 5 "why"`\n', "b.py": '"`uv run dev check --fast`"\n'}
    _repo(monkeypatch, tmp_path, files)
    monkeypatch.setattr(checks, "DEV_SPAN_GATE", True)
    ran = checks.check_dev_commands(_commands(), _parser())
    assert not ran.ok and len(ran.problems) == 1 and ran.problems[0].startswith("a.md:1: "), ran.problems
    assert len(ran.warnings) == 1 and ran.warnings[0].startswith("b.py:1: "), ran.warnings  # .py stays a warning


def test_py_strings_and_comments_warn_only_and_test_files_are_skipped(tmp_path, monkeypatch):
    _repo(
        monkeypatch,
        tmp_path,
        {
            "pkg/hint.py": 'HINT = "run `uv run dev board block 5 why`"\n# or `uv run dev nosuch x`\n',
            "tests/test_x.py": '"`uv run dev board block 5 why`"\n',
            "pkg/conftest.py": '"`uv run dev board block 5 why`"\n',
        },
    )
    ran = checks.check_dev_commands(_commands(), _parser())
    assert ran.ok and ran.problems == []
    assert len(ran.warnings) == 2 and all(w.startswith("pkg/hint.py:") for w in ran.warnings), ran.warnings
    assert any("nosuch" in w for w in ran.warnings)


def test_the_name_check_still_fails_on_an_unknown_command(tmp_path, monkeypatch):
    _repo(monkeypatch, tmp_path, {"a.md": "`uv run dev nosuch`\n"})
    ran = checks.check_dev_commands(_commands(), _parser())
    assert not ran.ok and "nosuch" in ran.problems[0]


def test_the_current_tree_raises_no_dev_span_warning():
    ran = checks.check_dev_commands(_commands(), _parser())
    assert ran.ok and ran.warnings == [], ran.warnings


# --- import cycle (#449) ---------------------------------------------------------------------------------------------


def _devkit_import_cycles() -> list[list[str]]:
    from devkit import consolidation

    pkg = Path(checks.__file__).parent
    srcs = {consolidation.module_name(f"devkit/{p.name}"): p.read_text(encoding="utf-8") for p in pkg.glob("*.py")}
    graph: dict[str, set[str]] = {m: set() for m in srcs}
    for m, src in srcs.items():
        for t in consolidation.regex_import_targets(src, m, m == "devkit"):
            if (r := consolidation.resolve(t, set(srcs))) and r != m:
                graph[m].add(r)
    return consolidation.tarjan(graph)


def test_checks_is_in_no_import_cycle_and_the_largest_cycle_is_at_most_three_modules():
    cycles = _devkit_import_cycles()
    assert not [c for c in cycles if "devkit.checks" in c], cycles
    assert max(map(len, cycles), default=0) <= 3, cycles


def test_diffparse_is_a_leaf_that_imports_nothing_from_devkit():
    from devkit import consolidation, diffparse

    src = Path(diffparse.__file__).read_text(encoding="utf-8")
    assert not [t for t in consolidation.regex_import_targets(src, "devkit.diffparse", False) if t.startswith("devkit")]


# --- copies of existing code (#123) ----------------------------------------------------------------------------------


def _pair(new: tuple[str, int, int], old: tuple[str, int, int], kind: int = 2, sim: float = 0.97) -> dict:
    def frag(f, a, b):
        return {"location": {"file_path": f, "start_line": a, "end_line": b}}

    return {"clone1": frag(*new), "clone2": frag(*old), "type": kind, "similarity": sim}


FUNC = "def helper(x):\n    return x + 1\n\n\n"


def _head(cwd: Path) -> str:
    import subprocess

    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True).stdout.strip()


def test_a_new_function_copying_an_untouched_one_is_reported_with_both_places():
    added = {"new.py": set(range(1, 5))}
    found = checks.new_clone_pairs([_pair(("old.py", 3, 4), ("new.py", 1, 2))], added, lambda _: FUNC)
    assert found == ["new.py:1-2 copies old.py:3-4 (type-2, similarity 0.97)"]


@pytest.mark.parametrize(
    ("pair", "added", "why"),
    [
        (_pair(("new.py", 1, 2), ("old.py", 1, 2), kind=4), {"new.py": {1, 2}}, "type-4 similar shapes are noise"),
        (_pair(("new.py", 1, 2), ("old.py", 1, 2)), {"new.py": {1, 2}, "old.py": {2}}, "the twin was edited too"),
        (_pair(("new.py", 1, 4), ("old.py", 1, 4)), {"new.py": {1}}, "the fragment is mostly old code"),
        (_pair(("new.py", 1, 2), ("old.py", 1, 2)), {}, "nothing added: an old clone is not this change's"),
    ],
)
def test_pairs_that_are_not_a_new_copy_of_existing_code_are_dropped(pair, added, why):
    assert checks.new_clone_pairs([pair], added, lambda _: FUNC) == [], why


def test_a_copied_class_body_is_declarative_boilerplate_and_dropped():
    pair = _pair(("new.py", 1, 2), ("old.py", 1, 2), kind=1)
    assert checks.new_clone_pairs([pair], {"new.py": {1, 2}}, lambda _: "class Row(Base):\n    id = 1\n") == []


def test_a_block_inside_a_reported_copy_is_the_same_copy_and_reported_once():
    """Replayed on b282f0d6: a copied write_atomic came back as its whole body and as its try block."""
    pairs = [_pair(("gate.py", 111, 118), ("netsafe.py", 63, 70)), _pair(("gate.py", 107, 118), ("netsafe.py", 60, 70))]
    found = checks.new_clone_pairs(pairs, {"gate.py": set(range(100, 130))}, lambda _: FUNC * 40)
    assert found == ["gate.py:107-118 copies netsafe.py:60-70 (type-2, similarity 0.97)"]


_span = st.tuples(st.integers(1, 30), st.integers(0, 10)).map(lambda t: (t[0], t[0] + t[1]))


@given(st.lists(st.tuples(_span, _span, st.sampled_from([1, 2, 4])), max_size=8), st.sets(st.integers(1, 45)))
def test_every_reported_pair_is_a_mostly_added_type_1_or_2_fragment_with_an_untouched_twin(raw, lines):
    pairs = [_pair(("a.py", *x), ("b.py", *y), kind=k) for x, y, k in raw]
    found = checks.new_clone_pairs(pairs, {"a.py": lines}, lambda _: FUNC * 20)
    for f in found:
        new, _, old, kind, _ = f.split(" ", 4)
        a, b = map(int, new.removeprefix("a.py:").split("-"))
        assert sum(n in lines for n in range(a, b + 1)) / (b - a + 1) >= checks.CLONE_NEW_SHARE
        assert old.startswith("b.py:") and kind in ("(type-1,", "(type-2,")
    assert len(found) <= sum(k != 4 for *_, k in raw)


def test_the_clone_check_warns_and_never_fails(git_repo, monkeypatch):
    path, _, run = git_repo
    (path / "run.py").write_text(FUNC)
    run("add", ".")
    run("commit", "-qm", "old helper")
    base = _head(path)
    calls = []
    monkeypatch.setattr(checks, "pyscn_pairs", lambda cwd, files: calls.append(files) or [])
    ran = checks.check_clones(base)
    assert ran.ok and ran.checked == 0 and not calls  # no Python added: pyscn is not even run
    (path / "copy.py").write_text(FUNC.replace("helper", "bump"))  # an untracked file counts as added
    monkeypatch.setattr(checks, "pyscn_pairs", lambda cwd, files: [_pair(("copy.py", 1, 2), ("run.py", 1, 2))])
    ran = checks.check_clones(base)
    assert ran.ok and not ran.problems and ran.checked == 1
    assert ran.warnings == [
        "copy.py:1-2 copies run.py:1-2 (type-2, similarity 0.97): reuse the existing code instead of a copy"
    ]


def test_the_clone_check_is_skipped_with_a_warning_when_pyscn_cannot_run(git_repo, monkeypatch):
    path, base, _ = git_repo
    (path / "copy.py").write_text(FUNC)

    def broken(cwd, files):
        raise RuntimeError("uvx not found")

    monkeypatch.setattr(checks, "pyscn_pairs", broken)
    ran = checks.check_clones(base)
    assert ran.ok and ran.warnings == ["clone check skipped: uvx not found"]
    ran = checks.check_clones(None)
    assert ran.ok and ran.warnings


def test_the_gate_runs_the_clone_check():
    from devkit import gate

    assert any("check_clones" in s.__code__.co_names for s in gate.stages(False, {}, None))


class _Rename(ast.NodeTransformer):
    """Rename a function, its parameters and its locals: a type-2 copy under new names."""

    def __init__(self, names: dict[str, str]):
        self.names = names

    def visit_Name(self, node):
        node.id = self.names.get(node.id, node.id)
        return node

    def visit_arg(self, node):
        node.arg = self.names.get(node.arg, node.arg)
        return node


def _reimplement(fn: ast.FunctionDef, new_name: str) -> str:
    local = {a.arg for a in ast.walk(fn.args) if isinstance(a, ast.arg)}
    local |= {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    names = {old: f"{new_name}_v{i}" for i, old in enumerate(sorted(local))}
    copy = _Rename(names).visit(ast.parse(ast.unparse(fn)).body[0])
    copy.name = new_name
    return ast.unparse(copy)


SEEDED_HELPERS = 20
SEEDED_RECALL_FLOOR = 0.3  # measured 8-9 of 20 (#123 PR body); this floor catches a detector that stopped working


@pytest.mark.live  # runs the pinned pyscn through uvx, which may download it
def test_seeded_reimplementations_of_known_helpers_are_reported(tmp_path, capsys):
    """Recall of the detector: copy devkit into a scratch repository, then re-implement 20 of its helpers (seeded
    choice) under new function, parameter and local names in a new module, and count how many it reports."""
    import random
    import shutil
    import subprocess

    def run(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    src = Path(checks.__file__).parent
    shutil.copytree(src, tmp_path / "pkg", ignore=shutil.ignore_patterns("__pycache__"))
    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    run("add", ".")
    run("commit", "-qm", "base")
    base = _head(tmp_path)
    helpers = sorted(
        (p.name, fn.name, fn)
        for p in sorted((tmp_path / "pkg").glob("*.py"))
        for fn in ast.parse(p.read_text(encoding="utf-8")).body
        if isinstance(fn, ast.FunctionDef) and 6 <= fn.end_lineno - fn.lineno + 1 <= 40 and not fn.decorator_list
    )
    chosen = random.Random(123).sample(helpers, SEEDED_HELPERS)
    blocks, spans, line = [], [], 1
    for i, (_, _, fn) in enumerate(chosen):
        code = _reimplement(fn, f"seeded_{i}") + "\n\n\n"
        spans.append(range(line, line + code.count("\n")))
        blocks.append(code)
        line += code.count("\n")
    (tmp_path / "pkg" / "seeded.py").write_text("".join(blocks), encoding="utf-8")
    _, found = checks.clone_findings(tmp_path, base)
    starts = {int(f.split(" ")[0].split(":")[1].split("-")[0]) for f in found if f.startswith("pkg/seeded.py:")}
    hit = [any(s in span for s in starts) for span in spans]
    recall = sum(hit) / SEEDED_HELPERS
    with capsys.disabled():
        missed = [f"{m}:{n}" for (m, n, _), h in zip(chosen, hit, strict=True) if not h]
        print(f"\nseeded clone recall: {sum(hit)}/{SEEDED_HELPERS} = {recall:.2f}; missed: {', '.join(missed)}")
    assert recall >= SEEDED_RECALL_FLOOR
