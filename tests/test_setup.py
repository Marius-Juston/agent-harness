"""`dev doctor` warns when the Copier template or the plugin pin is behind the latest release, fails when the installed
plugin is not the pinned release's build (#296), and names each research API key as found or missing, never its value.
`dev setup` re-pins a skewed plugin."""

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import jinja2
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import checks, lit, paths, quota, setup

SRC = "https://github.com/Marius-Juston/agent-harness"
PIN = {"harness-ops@agent-harness": "Marius-Juston/agent-harness@v0.1.1", "astral@astral-sh": "astral-sh/x"}
HERE = Path("/p")
PLUGIN_SRC = Path(__file__).resolve().parents[1] / "plugins/harness-ops"
HOOK = Path(__file__).resolve().parents[1] / "template/.claude/hooks/plugin_check.py"


def tags(*names):
    return lambda url: list(names) if url == SRC else []


def installed(version, path="/p", install_path=""):
    record = {"id": "harness-ops@agent-harness", "version": version, "scope": "project", "projectPath": path}
    return [record | ({"installPath": str(install_path)} if install_path else {})]


def build(tmp_path, name: str, version: str = "0.1.1", agent: str = "body") -> Path:
    """A plugin tree: a manifest with `version` and one agent file."""
    root = tmp_path / name
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin/plugin.json").write_text(json.dumps({"name": "harness-ops", "version": version}))
    (root / "agents").mkdir()
    (root / "agents/builder.md").write_text(agent)
    return root


def test_latest_release_is_the_highest_semver_tag():
    assert setup.latest_release(["v0.1.0", "v0.10.0", "v0.9.3", "nightly", "v1.0.0-rc1"]) == "v0.10.0"
    assert setup.latest_release(["x"]) is None


@given(st.lists(st.tuples(st.integers(0, 99), st.integers(0, 99), st.integers(0, 99)), min_size=1))
def test_latest_release_matches_tuple_order(versions):
    names = [f"v{a}.{b}.{c}" for a, b, c in versions]
    assert setup.latest_release(names) == "v{}.{}.{}".format(*max(versions))


def test_repo_url_forms():
    assert setup.repo_url("gh:Marius-Juston/agent-harness") == SRC
    assert setup.repo_url("Marius-Juston/agent-harness") == SRC
    assert setup.repo_url(SRC + ".git") == SRC + ".git"
    assert setup.repo_url("/abs/checkout") == "/abs/checkout"


def test_up_to_date_has_no_warning():
    answers = {"_commit": "v0.1.1", "_src_path": "gh:Marius-Juston/agent-harness"}
    assert setup.staleness(answers, PIN, tags("v0.1.0", "v0.1.1")) == []


def test_template_behind_warns_with_the_fix():
    answers = {"_commit": "v0.1.0", "_src_path": "gh:Marius-Juston/agent-harness"}
    out = setup.staleness(answers, {}, tags("v0.1.0", "v0.1.1"))
    assert len(out) == 1 and "v0.1.0" in out[0] and "v0.1.1" in out[0] and "copier update" in out[0]


def test_pins_stuck_behind_the_template_warn_with_the_explicit_ref():
    """#163: before v0.1.15 `copier update` reused the stored harness_ref answer, so the template moved while the
    devkit and plugin pins stayed; a plain update does not repair that state, so the hint names the ref."""
    answers = {"_commit": "v0.1.14", "_src_path": "gh:Marius-Juston/agent-harness", "harness_ref": "v0.1.10"}
    out = setup.staleness(answers, {}, tags("v0.1.14"))
    assert len(out) == 1 and "v0.1.10" in out[0] and "--data harness_ref=v0.1.14" in out[0]
    offline = setup.staleness(answers, {}, lambda url: [])
    assert len(offline) == 1 and "--data harness_ref=v0.1.14" in offline[0]
    ahead = setup.staleness(answers, {}, tags("v0.1.14", "v0.1.15"))
    assert any("--data harness_ref=v0.1.15" in line for line in ahead)
    assert setup.staleness({**answers, "harness_ref": "v0.1.14"}, {}, tags("v0.1.14")) == []


def test_plugin_pin_behind_warns():
    out = setup.staleness({}, PIN, tags("v0.1.1", "v0.2.0"))
    assert len(out) == 1 and "harness-ops@agent-harness" in out[0] and "v0.2.0" in out[0]


def test_installed_plugin_older_than_pin_is_a_failure(tmp_path):
    pinned = build(tmp_path, "pinned")
    out = setup.build_skew(PIN, installed("0.1.0"), {str(HERE)}, pinned)
    assert len(out) == 1 and "installed 0.1.0" in out[0] and "v0.1.1" in out[0]


def test_same_version_string_with_other_content_is_a_failure(tmp_path):
    """#296: the marketplace installed main's head as "0.1.9"; only the content tells the builds apart."""
    pinned, head = build(tmp_path, "pinned"), build(tmp_path, "head", agent="newer body")
    out = setup.build_skew(PIN, installed("0.1.1", install_path=head), {str(HERE)}, pinned)
    assert len(out) == 1 and "content" in out[0] and "v0.1.1" in out[0]
    assert setup.build_skew(PIN, installed("0.1.1", install_path=build(tmp_path, "same")), {str(HERE)}, pinned) == []


def test_another_projects_install_is_ignored_and_an_unpinned_plugin_never_fails(tmp_path):
    pinned = build(tmp_path, "pinned")
    assert setup.build_skew(PIN, installed("0.1.0", "/other"), {str(HERE)}, pinned) == []
    unpinned = {"harness-ops@agent-harness": "Marius-Juston/agent-harness"}
    assert setup.build_skew(unpinned, installed("0.1.0"), {str(HERE)}, pinned) == []


def test_digest_skips_claude_code_markers_and_bytecode_but_sees_paths_and_content(tmp_path):
    root = build(tmp_path, "p")
    before = setup.plugin_digest(root)
    (root / ".in_use").mkdir()
    (root / ".in_use/123").write_text("pid")
    (root / ".orphaned_at").write_text("1760000000")
    (root / "scripts/__pycache__").mkdir(parents=True)
    (root / "scripts/__pycache__/x.pyc").write_bytes(b"\0")
    assert setup.plugin_digest(root) == before
    (root / "agents/builder.md").rename(root / "agents/tester.md")
    assert setup.plugin_digest(root) != before


def test_the_pinned_tree_of_a_source_checkout_is_its_plugin():
    root = setup.pinned_plugin_root()
    assert root is not None and setup.plugin_digest(root) == setup.plugin_digest(PLUGIN_SRC)


def test_unreachable_remote_or_no_answers_never_warns():
    answers = {"_commit": "v0.1.0", "_src_path": "gh:Marius-Juston/agent-harness"}
    assert setup.staleness(answers, PIN, lambda url: []) == []
    assert setup.staleness({}, {}, tags("v9.9.9")) == []


def test_doctor_names_each_key_found_or_missing_never_its_value_and_points_to_the_docs():
    lines = setup.key_lines({"OPENALEX_API_KEY": "secrets file", "S2_API_KEY": "missing"}, "")
    assert lines[0] == (True, "OPENALEX_API_KEY found (secrets file)", "")
    assert lines[1][0] is None and "S2_API_KEY missing" in lines[1][1] and "Research API keys" in lines[1][2]
    bad = setup.key_lines({"OPENALEX_API_KEY": "missing", "S2_API_KEY": "missing"}, "f is readable by group")
    assert bad[-1][0] is False and "Research API keys" in bad[-1][2]


def test_doctor_says_what_each_missing_secret_costs_for_all_four():
    lines = setup.key_lines({name: "missing" for name in lit.SECRET_NAMES}, "")
    assert [w.split()[0] for _, w, _ in lines] == list(lit.SECRET_NAMES) and all(ok is None for ok, _, _ in lines)
    by = {w.split()[0]: w for _, w, _ in lines}
    assert "Unpaywall" in by["UNPAYWALL_EMAIL"] and "CORE" in by["CORE_API_KEY"] and "pool" in by["S2_API_KEY"]
    assert setup.key_lines({"UNPAYWALL_EMAIL": "project config"}, "")[0] == (
        True,
        "UNPAYWALL_EMAIL found (project config)",
        "",
    )


def test_doctor_prints_key_origins_but_not_values(tmp_path, monkeypatch, capsys):
    p = tmp_path / "keys"
    p.write_text("export S2_API_KEY=fake-s2-000\n")
    p.chmod(0o600)
    monkeypatch.setenv("DEVKIT_SECRETS_FILE", str(p))
    monkeypatch.setenv("OPENALEX_API_KEY", "fake-oa-000")
    monkeypatch.delenv("S2_API_KEY", raising=False)
    for line in setup.key_lines(*lit.key_report(dict(os.environ))):
        print(line)
    out = capsys.readouterr().out
    assert "OPENALEX_API_KEY found (environment)" in out and "S2_API_KEY found (secrets file)" in out
    assert "fake-" not in out


FAKE_CLAUDE = """#!{python}
# A stub `claude` CLI: install records in $FAKE_CLAUDE_STATE, every call logged there with its working directory. A
# call starting with $FAKE_CLAUDE_FAIL fails, prints $FAKE_CLAUDE_FAIL_MSG and changes nothing. Removing a marketplace
# at user scope leaves the project installs (the projects' settings still declare it); removing it in every scope
# drops them all. A project-scope uninstall fails, as the real one does, where no install is recorded for the cwd. An
# install records `on_install`, at the cwd when that names no projectPath.
import json, os, sys
path = os.environ["FAKE_CLAUDE_STATE"]
with open(path) as f:
    state = json.load(f)
args = sys.argv[1:]
state["calls"].append(args)
state.setdefault("cwds", []).append(os.getcwd())
fail = os.environ.get("FAKE_CLAUDE_FAIL", "").split()
here = [r for r in state["installed"] if r.get("projectPath") == os.getcwd()]
if (fail and args[: len(fail)] == fail) or (args[:2] == ["plugin", "uninstall"] and not here):
    print(os.environ.get("FAKE_CLAUDE_FAIL_MSG", "is not installed in project scope"), file=sys.stderr)
    with open(path, "w") as f:
        json.dump(state, f)
    sys.exit(1)
if args[:3] == ["plugin", "list", "--json"]:
    print(json.dumps(state["installed"]))
elif args[:2] == ["plugin", "list"]:
    print("\\n".join(r["id"] for r in state["installed"]))
elif args[:3] == ["plugin", "marketplace", "remove"] and "--scope" not in args:
    state["installed"] = [r for r in state["installed"] if not r["id"].endswith("@" + args[3])]
elif args[:2] == ["plugin", "uninstall"]:
    state["installed"] = [r for r in state["installed"] if r.get("projectPath") != os.getcwd()]
elif args[:2] == ["plugin", "install"]:
    record = state["on_install"]
    if record.get("scope") == "project" and "projectPath" not in record:
        record = dict(record, projectPath=os.getcwd())
    if record not in state["installed"]:
        state["installed"].append(record)
with open(path, "w") as f:
    json.dump(state, f)
"""
RECORD = {"id": "harness-ops@agent-harness", "version": "0.1.1", "scope": "project"}


def _git(*args, cwd):
    subprocess.run(
        ["git", "-c", "user.email=a@b", "-c", "user.name=a", *args], cwd=cwd, check=True, capture_output=True
    )


@pytest.fixture
def stub_project(tmp_path, monkeypatch):
    """A project pinned to v0.1.1 of a local remote, whose doctor checks all pass but the plugin build's, with a stub
    `claude` on PATH (and `gh`, `uv`, `uvx` stubs that succeed, for setup's other steps). `install(tree)` sets the
    recorded install; a re-pin's `plugin install` records `pinned`."""
    project, pinned, remote = tmp_path / "proj", build(tmp_path, "pinned"), tmp_path / "remote"
    (project / ".venv").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    remote.mkdir()
    _git("init", "-q", cwd=remote)
    _git("commit", "-q", "--allow-empty", "-m", "release", cwd=remote)
    _git("tag", "v0.1.1", cwd=remote)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ok = "#!/bin/sh\nexit 0\n"
    for name, body in (("claude", FAKE_CLAUDE.format(python=sys.executable)), ("gh", ok), ("uv", ok), ("uvx", ok)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    state = tmp_path / "claude.json"
    mine = RECORD | {"projectPath": str(project)}

    def install(tree: Path, others: tuple[dict, ...] = ()) -> None:
        version = json.loads((tree / ".claude-plugin/plugin.json").read_text())["version"]
        records = [mine | {"installPath": str(tree), "version": version}, *others]
        state.write_text(
            json.dumps({"calls": [], "installed": records, "on_install": mine | {"installPath": str(pinned)}})
        )

    install(build(tmp_path, "head", agent="newer body"))  # main's head under the pinned version string
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_STATE", str(state))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "user"))  # user settings: never the owner's
    monkeypatch.setattr(setup, "root", lambda: project)
    monkeypatch.setattr(setup, "git", lambda *a, **k: str(project / ".git") if "--git-common-dir" in a else "true")
    monkeypatch.setattr(setup.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    monkeypatch.setattr(setup, "_trusted", lambda: True)
    monkeypatch.setattr(setup.lit, "key_report", lambda env, contact="": ({}, ""))
    monkeypatch.setattr(quota, "quota_reading", lambda: (10, 95))
    monkeypatch.setattr(setup, "remote_tags", lambda url: [])
    plugins = {"harness-ops@agent-harness": f"{remote}@v0.1.1"}
    monkeypatch.setattr(setup.config, "get", lambda: setup.config.Config(plugins=plugins))
    monkeypatch.setattr(setup, "pinned_plugin_root", lambda: pinned)
    head = tmp_path / "head"
    return SimpleNamespace(
        state=state, install=install, pinned=pinned, head=head, plugins=plugins, remote=remote, project=project
    )


def _changes(stub) -> list[list[str]]:
    """The claude calls that change something, in order."""
    reads = (["plugin", "list"], ["mcp", "list"])
    return [c for c in json.loads(stub.state.read_text())["calls"] if c[:2] not in reads]


def _installs(stub) -> list[dict]:
    return json.loads(stub.state.read_text())["installed"]


OTHER = RECORD | {"projectPath": "/elsewhere"}
USER = {"id": "harness-ops@agent-harness", "version": "0.1.1", "scope": "user"}


def test_doctor_fails_on_a_skewed_build_and_passes_on_the_pinned_one(stub_project, capsys):
    assert setup.doctor() == 1
    out = capsys.readouterr().out
    assert "FIX  installed plugin is the pinned release's build" in out and "content" in out and "dev setup" in out
    stub_project.install(stub_project.pinned)
    assert setup.doctor() == 0
    assert "all good" in capsys.readouterr().out


def test_doctor_warns_without_failing_when_pdftoppm_is_missing_and_names_the_install(stub_project, monkeypatch, capsys):
    """#700: `dev lit read --page` renders with poppler's pdftoppm; only research needs it, so it is a WARN."""
    stub_project.install(stub_project.pinned)
    monkeypatch.setattr(setup.shutil, "which", lambda tool: None if tool == "pdftoppm" else f"/usr/bin/{tool}")
    assert setup.doctor() == 0
    out = capsys.readouterr().out
    fix = setup.OPTIONAL_TOOLS["pdftoppm"]
    assert f"WARN pdftoppm not on PATH  ->  {fix}" in out
    assert {"apt", "poppler-utils", "brew", "poppler"} <= set(fix.split())  # the install per OS, named not run
    assert "FIX  pdftoppm" not in out and "all good" in out
    monkeypatch.setattr(setup.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    assert setup.doctor() == 0
    out = capsys.readouterr().out
    assert "ok   pdftoppm on PATH" in out and "WARN pdftoppm" not in out


DENY = '"permissions": ' + json.dumps({"deny": list(setup.SETTINGS_DENY)})


def test_doctor_fails_a_settings_or_mcp_file_that_repeats_a_key_or_does_not_parse(stub_project, capsys):
    """#816: `copier update` wrote a second top-level "hooks" into settings.json; JSON.parse keeps only the last. A
    conflict left in settings.local.json or .mcp.json is named too, and doctor still runs to its end."""
    stub_project.install(stub_project.pinned)
    claude = stub_project.project / ".claude"
    claude.mkdir()
    (claude / "settings.json").write_text(
        '{"hooks": {"PreToolUse": []},\n "model": "x",\n "hooks": {"SessionStart": []}, ' + DENY + "}"
    )
    (claude / "settings.local.json").write_text('{"env": {}}\n')
    (stub_project.project / ".mcp.json").write_text('{\n<<<<<<< before updating\n"mcpServers": {}\n}')
    assert setup.doctor() == 1
    out = capsys.readouterr().out
    assert "FIX  .claude/settings.json: duplicate key hooks" in out and "merge them into one" in out
    assert "FIX  .mcp.json: invalid JSON: Expecting property name" in out and "resolve the conflict" in out
    assert "ok   .claude/settings.local.json parses with no key given twice" in out
    assert out.rstrip().endswith("2 thing(s) to fix")
    (claude / "settings.json").write_text(
        '{"hooks": {"PreToolUse": [], "SessionStart": []}, "model": "x", ' + DENY + "}"
    )
    (claude / "settings.local.json").unlink()  # git-ignored, so usually absent: the files after it are still read
    (stub_project.project / ".mcp.json").write_text('{"mcpServers": {}, "mcpServers": {}}')
    assert setup.doctor() == 1
    out = capsys.readouterr().out
    assert "FIX  .mcp.json: duplicate key mcpServers" in out and "settings.local.json" not in out
    (stub_project.project / ".mcp.json").write_text('{"mcpServers": {}}')
    assert setup.doctor() == 0
    assert "ok   .claude/settings.json parses with no key given twice" in capsys.readouterr().out


def test_doctor_names_what_setup_would_add_to_the_settings_and_setup_adds_it(stub_project, capsys):
    """#816: settings.json is the project's after its first render; a later release's entries come from setup."""
    stub_project.install(stub_project.pinned)
    project = stub_project.project
    (project / ".claude/hooks").mkdir(parents=True)
    (project / setup.PLUGIN_CHECK).write_text("")
    source = {"source": "github", "repo": str(stub_project.remote), "ref": "v0.1.0"}
    own = {"PreToolUse": [{"matcher": "Bash", "hooks": []}]}
    (project / setup.SETTINGS).write_text(
        json.dumps(
            {
                "hooks": own,
                "permissions": {"deny": list(setup.SETTINGS_DENY)},
                "extraKnownMarketplaces": {"agent-harness": {"source": source}},
            }
        )
    )
    assert setup.doctor() == 1
    out = capsys.readouterr().out
    assert f"FIX  {setup.SETTINGS} lacks what this release needs (hooks.SessionStart: added the" in out
    assert "source.ref: v0.1.0 -> v0.1.1)  ->  uv run dev setup" in out
    assert len(setup.sync_settings(project, stub_project.plugins)) == 2
    assert setup.doctor() == 0
    data = json.loads((project / setup.SETTINGS).read_text())
    assert data["hooks"] == own | {"SessionStart": [setup.PLUGIN_CHECK_ENTRY]}


settings_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=4),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner, max_size=3),
    max_leaves=10,
)
SETTINGS_PIN = {"harness-ops@agent-harness": "owner/harness@v2"}


MALFORMED_HOOKS = [[], "x", 3, {"SessionStart": "bad"}, {"Stop": ["x"]}, {"Stop": [{"hooks": "x"}]}]
MALFORMED_PERMISSIONS = [[], "x", {"deny": "Bash(rm*)"}, {"deny": {"Bash(rm*)": True}}, {"deny": None}]
OWN_DENY = ["Bash(rm -rf*)", "Read(./.env)", 3, {"odd": "entry"}, "Read(./.env)"]  # foreign, repeated, not strings


@settings(deadline=None)  # one loaded gate run failed it; 3000 examples alone did not
@given(
    st.dictionaries(st.sampled_from(["hooks", "permissions", "env", "model", "x"]), settings_values, max_size=4),
    st.sampled_from([None, {}, {"PreToolUse": []}, {"SessionStart": [{"hooks": []}]}, *MALFORMED_HOOKS]),
    st.sampled_from([None, {}, {"allow": ["a"]}, {"deny": []}, {"deny": OWN_DENY, "ask": []}, *MALFORMED_PERMISSIONS]),
    st.sampled_from([None, "v1", "v2"]),
    st.booleans(),
    st.lists(st.sampled_from(setup.SETTINGS_DENY), unique=True),
)
def test_harness_settings_only_adds_the_hook_the_deny_rules_and_the_pinned_ref_or_refuses_a_malformed_shape(
    settings, hooks, permissions, ref, script, skip
):
    """#816, #829, #830: setup appends what it adds after the project's own entries; a hooks or permissions shape
    Claude Code does not read is refused, naming the place, with nothing changed."""
    data = json.loads(json.dumps(settings))
    for key, value in (("hooks", hooks), ("permissions", permissions)):
        if value is not None:
            data[key] = json.loads(json.dumps(value))
    if ref is not None:
        data["extraKnownMarketplaces"] = {"agent-harness": {"source": {"repo": "owner/harness", "ref": ref}}}
    before = json.loads(json.dumps(data))
    if hooks in MALFORMED_HOOKS or permissions in MALFORMED_PERMISSIONS:
        with pytest.raises(setup.MalformedSettings, match=r"hooks|permissions"):
            setup.harness_settings(data, SETTINGS_PIN, script, skip)
        assert data == before
        return
    try:
        changes = setup.harness_settings(data, SETTINGS_PIN, script, skip)
    except setup.MalformedSettings:  # a drawn `settings` value under "hooks" or "permissions"
        assert setup.settings_shape(before) and data == before
        return
    mine = ("hooks", "permissions", "extraKnownMarketplaces")
    assert {k: v for k, v in data.items() if k not in mine} == {k: v for k, v in before.items() if k not in mine}
    assert set(before) <= set(data) <= set(before) | {"hooks", "permissions"}
    old_hooks = before.get("hooks", {})
    starts = old_hooks.get("SessionStart", [])
    added = script and setup.PLUGIN_CHECK not in json.dumps(starts)
    if added:
        assert data["hooks"] == old_hooks | {"SessionStart": [*starts, setup.PLUGIN_CHECK_ENTRY]}
    else:
        assert data.get("hooks") == before.get("hooks")
    old_perms, perms = before.get("permissions", {}), data.get("permissions", {})  # absent: nothing to add
    old_deny, deny = old_perms.get("deny", []), perms.get("deny", [])
    assert {k: v for k, v in perms.items() if k != "deny"} == {k: v for k, v in old_perms.items() if k != "deny"}
    assert deny[: len(old_deny)] == old_deny  # the project's entries: none removed, none moved
    appended = deny[len(old_deny) :]
    assert appended == [rule for rule in setup.SETTINGS_DENY if rule not in old_deny and rule not in skip]
    if ref is not None:
        assert data["extraKnownMarketplaces"]["agent-harness"]["source"]["ref"] == "v2"
    assert changes[added : added + len(appended)] == [f"permissions.deny: added {rule}" for rule in appended]
    assert len(changes) == added + len(appended) + (ref == "v1")
    assert setup.harness_settings(data, SETTINGS_PIN, script, skip) == []


def test_the_deny_rules_setup_adds_are_the_templates_in_its_order():
    """One definition each, held equal: a rule the template gains reaches existing projects through setup (#829)."""
    text = (Path(__file__).resolve().parents[1] / "template/.claude/settings.json.jinja").read_text()
    rendered = jinja2.Template(text).render(harness_ref="v0.0.0")
    assert json.loads(rendered)["permissions"]["deny"] == list(setup.SETTINGS_DENY)


# The template's deny list before v0.1.3 added the research API keys file (`git show v0.1.2:template/...`).
API_KEYS = "Read(~/.config/api-keys.env)"
DENY_V0_1_2 = [rule for rule in setup.SETTINGS_DENY if rule != API_KEYS]


def test_a_pre_v0_1_3_project_gets_the_missing_deny_rule_after_its_own_and_doctor_flags_it_until_then(
    stub_project, capsys
):
    """#829: settings.json is the project's own (#824), so v0.1.3's Read(~/.config/api-keys.env) never reached a
    project rendered before it; setup appends it and every other missing rule, printing each, and keeps the project's
    own rules where they were."""
    stub_project.install(stub_project.pinned)
    project = stub_project.project
    own = [*DENY_V0_1_2[:2], "Bash(curl*)", *DENY_V0_1_2[2:]]  # one of its own, mid-list
    (project / ".claude").mkdir()
    (project / setup.SETTINGS).write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"], "deny": own}}))
    assert setup.doctor() == 1
    out = capsys.readouterr().out
    assert f"FIX  {setup.SETTINGS} lacks what this release needs (permissions.deny: added Read(~/" in out
    assert out.rstrip().endswith("1 thing(s) to fix")
    assert setup.sync_settings(project, stub_project.plugins) == [
        "permissions.deny: added Read(~/.config/api-keys.env)"
    ]
    assert f"ok   {setup.SETTINGS}: permissions.deny: added Read(~/.config/api-keys.env)" in capsys.readouterr().out
    data = json.loads((project / setup.SETTINGS).read_text())
    assert data == {"permissions": {"allow": ["Bash(ls)"], "deny": [*own, "Read(~/.config/api-keys.env)"]}}
    assert setup.doctor() == 0
    assert setup.sync_settings(project, stub_project.plugins) == []


def test_a_deny_rule_listed_in_settings_deny_skip_stays_deleted_and_an_unlisted_one_is_re_added(stub_project, capsys):
    """#829: a project that removed a template deny rule on purpose lists it in `[tool.devkit] settings_deny_skip`;
    setup never re-adds it and doctor is quiet about it. A deleted rule it does not list comes back."""
    stub_project.install(stub_project.pinned)
    project, kept_out, deleted = stub_project.project, "Bash(git push origin main*)", "Bash(git push --force*)"
    own = [rule for rule in setup.SETTINGS_DENY if rule not in (kept_out, deleted)]
    (project / ".claude").mkdir()
    (project / setup.SETTINGS).write_text(json.dumps({"permissions": {"deny": own}}))
    skipping = setup.config.Config(plugins=stub_project.plugins, settings_deny_skip=[kept_out])
    assert setup.doctor(skipping) == 1
    out = capsys.readouterr().out
    assert f"FIX  {setup.SETTINGS} lacks what this release needs (permissions.deny: added {deleted})" in out
    assert setup.setup(cfg=skipping) == 0  # setup's own settings step, then doctor: all good
    out = capsys.readouterr().out
    assert f"ok   {setup.SETTINGS}: permissions.deny: added {deleted}" in out and kept_out not in out
    assert json.loads((project / setup.SETTINGS).read_text()) == {"permissions": {"deny": [*own, deleted]}}
    assert setup.sync_settings(project, stub_project.plugins, skipping.settings_deny_skip) == []
    assert setup.doctor() == 1  # [tool.devkit] without it: the rule is missing, and doctor says so
    assert f"permissions.deny: added {kept_out})" in capsys.readouterr().out
    assert "WARN" not in out  # a listed template rule is no typo


def test_doctor_warns_on_a_settings_deny_skip_entry_that_is_no_template_rule(stub_project, capsys):
    """#833 review: a typo or a whitespace variant skips nothing, and setup re-adds the rule the owner meant to keep
    out; doctor says so without failing (setup's re-adding is the safe side)."""
    stub_project.install(stub_project.pinned)
    (stub_project.project / ".claude").mkdir()
    (stub_project.project / setup.SETTINGS).write_text(json.dumps({"permissions": {"deny": list(setup.SETTINGS_DENY)}}))
    typo = "Bash(git push origin main*) "
    cfg = setup.config.Config(plugins=stub_project.plugins, settings_deny_skip=[typo, setup.SETTINGS_DENY[0]])
    assert setup.doctor(cfg) == 0
    out = capsys.readouterr().out
    assert f"WARN [tool.devkit] settings_deny_skip {typo!r} is no template deny rule, so it skips nothing" in out
    assert out.count("WARN [tool.devkit] settings_deny_skip") == 1


def test_doctor_names_a_settings_file_that_does_not_parse_once_and_runs_to_its_end(stub_project, capsys):
    """#833 review: settings_changes raises on a file that does not parse; doctor leaves that to the parse line."""
    stub_project.install(stub_project.pinned)
    (stub_project.project / ".claude").mkdir()
    (stub_project.project / setup.SETTINGS).write_text('{"permissions": {"deny": [}')
    assert setup.doctor() == 1
    out = capsys.readouterr().out
    assert f"FIX  {setup.SETTINGS}: invalid JSON" in out and out.count(setup.SETTINGS) == 1
    assert out.rstrip().endswith("1 thing(s) to fix")


def _marketplace_ref(ref) -> bytes:
    source = {"source": "github", "repo": "owner/harness", "ref": ref}
    return json.dumps(
        {"permissions": {"deny": []}, "extraKnownMarketplaces": {"agent-harness": {"source": source}}}
    ).encode()


# Files a project could hold that once made setup, doctor or the gate raise instead of naming them (#833 review).
HOSTILE = {
    "latin-1": '{"n": "\xe9t\xe9"}'.encode("latin-1"),
    "nested-3000": ('{"x": ' + "[" * 3000 + "]" * 3000 + "}").encode(),
    "nested-100000": ("[" * 100_000 + "]" * 100_000).encode(),
    "nan": b'{"a": NaN}',
    "bom": b"\xef\xbb\xbf{}",
    "empty": b"",
    "ref-object": _marketplace_ref({"x": 1}),
    "ref-array": _marketplace_ref(["v1"]),
}
REF_ONLY = ("ref-object", "ref-array")  # well-formed JSON: wrong only where setup moves the ref


@pytest.mark.parametrize("name", HOSTILE)
@pytest.mark.parametrize("where", [setup.SETTINGS, ".claude/settings.local.json", ".mcp.json"])
def test_setup_doctor_and_the_gate_name_a_hostile_file_and_never_raise(stub_project, capsys, name, where):
    """Every path that reads the file: setup's settings step, doctor and the gate's settings check. Each names the
    file (or, for a ref, the place) and leaves it byte for byte."""
    stub_project.install(stub_project.pinned)
    project, plugins = stub_project.project, stub_project.plugins
    (project / ".claude").mkdir()
    (project / where).write_bytes(HOSTILE[name])
    assert setup.sync_settings(project, plugins) == []
    assert setup.doctor() == (where == setup.SETTINGS or name not in REF_ONLY)
    out = capsys.readouterr().out
    assert (project / where).read_bytes() == HOSTILE[name]
    if name in REF_ONLY:
        assert ("extraKnownMarketplaces.agent-harness.source.ref is an" in out) == (where == setup.SETTINGS)
    else:
        assert f"FIX  {where}" in out
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(checks, "root", lambda: project)
        mp.setattr(checks.config, "get", lambda: checks.config.Config())
        problems = checks.check_settings().problems
    assert any(p.startswith(where) for p in problems) == (
        where != ".claude/settings.local.json" and name not in REF_ONLY
    )


@pytest.mark.parametrize(
    ("settings", "named"),
    [
        ({"hooks": []}, "hooks is an array, not an object of events"),
        ({"hooks": {"SessionStart": "startup"}}, "hooks.SessionStart is a string, not an array of matcher groups"),
        ({"hooks": {"Stop": [{"hooks": "echo"}]}}, "hooks.Stop[0] is not a matcher group"),
        ({"permissions": ["Read(./.env)"]}, "permissions is an array, not an object"),
        ({"permissions": {"deny": "Bash(rm -rf*)"}}, "permissions.deny is a string, not an array"),
        (["not", "an", "object"], "the file is an array, not an object"),
    ],
)
def test_setup_refuses_a_malformed_settings_file_by_name_and_doctor_flags_it(stub_project, capsys, settings, named):
    """#830: a hooks or deny shape Claude Code does not read made setup say ok, or the gate raise AttributeError.
    Setup now leaves the file byte for byte and says where; doctor names the same place, without raising."""
    stub_project.install(stub_project.pinned)
    project = stub_project.project
    (project / ".claude/hooks").mkdir(parents=True)
    (project / setup.PLUGIN_CHECK).write_text("")
    (project / setup.SETTINGS).write_text(json.dumps(settings))
    before = (project / setup.SETTINGS).read_bytes()
    assert setup.sync_settings(project, stub_project.plugins) == []
    assert capsys.readouterr().out.startswith(f"FAIL {setup.SETTINGS}: {named}")
    assert (project / setup.SETTINGS).read_bytes() == before
    assert setup.doctor() == 1
    out = capsys.readouterr().out
    assert f"FIX  {setup.SETTINGS}: {named}" in out and "fix it by hand" in out
    assert out.rstrip().endswith("1 thing(s) to fix")


def test_doctor_reads_a_mcp_file_that_is_not_an_object_without_raising(stub_project, capsys):
    """Fixed in passing (#830's class): `.mcp.json` holding an array raised AttributeError in doctor."""
    stub_project.install(stub_project.pinned)
    for text in ("[]", '{"mcpServers": 3}'):
        (stub_project.project / ".mcp.json").write_text(text)
        assert setup.doctor() == 0
    assert "MCP server" not in capsys.readouterr().out


def test_doctor_fails_on_another_version_string(stub_project, tmp_path, capsys):
    stub_project.install(build(tmp_path, "old", version="0.1.0"))
    assert setup.doctor() == 1 and "installed 0.1.0, pinned v0.1.1" in capsys.readouterr().out


def test_doctor_plugin_installed_only_counts_this_projects_or_a_user_scope_install(stub_project, capsys):
    """#3: `claude plugin list` names every install on the machine; only this project's or a user-scope one loads."""
    elsewhere = OTHER | {"installPath": str(stub_project.pinned)}
    stub_project.state.write_text(json.dumps({"calls": [], "installed": [elsewhere], "on_install": elsewhere}))
    assert setup.doctor() == 1
    assert "FIX  Claude Code plugin harness-ops@agent-harness installed" in capsys.readouterr().out
    user = USER | {"installPath": str(stub_project.pinned)}
    stub_project.state.write_text(json.dumps({"calls": [], "installed": [elsewhere, user], "on_install": user}))
    assert setup.doctor() == 0
    assert "ok   Claude Code plugin harness-ops@agent-harness installed" in capsys.readouterr().out


def test_doctor_counts_an_install_recorded_for_any_live_worktree_of_this_repository(stub_project, monkeypatch, capsys):
    """#715: Claude Code loads a record naming any live checkout of the repository (#705, VERIFIED), so doctor run in
    one worktree counts a sibling worktree's install; a removed worktree's record (prunable) loads nowhere."""
    project = stub_project.project
    _git("commit", "-q", "--allow-empty", "-m", "init", cwd=project)
    here, sibling, gone = (stub_project.state.parent / name for name in ("wt-here", "wt-sibling", "wt-gone"))
    for i, tree in enumerate((here, sibling, gone)):
        _git("worktree", "add", "-q", str(tree), "-b", f"b{i}", cwd=project)
    shutil.rmtree(gone)
    (here / ".venv").mkdir()
    monkeypatch.setattr(setup, "root", lambda: here)
    monkeypatch.setattr(
        setup,
        "git",
        lambda *a, cwd=None, check=True: paths.git(*a, cwd=cwd or here, check=check) if a[0] != "config" else "true",
    )

    def doctor_with(path: Path) -> str:
        record = RECORD | {"projectPath": str(path), "installPath": str(stub_project.pinned)}
        stub_project.state.write_text(json.dumps({"calls": [], "installed": [record], "on_install": record}))
        setup.doctor()
        return capsys.readouterr().out

    for live in (sibling, project, here):
        assert "ok   Claude Code plugin harness-ops@agent-harness installed" in doctor_with(live), live
    assert "FIX  Claude Code plugin harness-ops@agent-harness installed" in doctor_with(gone)


def test_setup_repins_at_user_scope_keeping_other_projects_installs_then_doctor_passes(stub_project, capsys):
    stub_project.install(stub_project.head, others=(OTHER,))
    assert setup.setup() == 0
    assert _changes(stub_project)[-4:] == [
        ["plugin", "marketplace", "remove", "agent-harness", "--scope", "user"],
        ["plugin", "marketplace", "add", f"{stub_project.remote}@v0.1.1"],
        ["plugin", "uninstall", "harness-ops@agent-harness", "--scope", "project"],
        ["plugin", "install", "harness-ops@agent-harness", "--scope", "project"],
    ]
    assert OTHER in _installs(stub_project)
    out = capsys.readouterr().out
    assert "uninstalled from" not in out and "still not the pinned build" not in out and "all good" in out


def test_repin_all_removes_everywhere_and_names_every_install_it_removed(stub_project, capsys):
    stub_project.install(stub_project.head, others=(OTHER, USER))
    assert setup.setup(repin_all=True) == 0
    assert ["plugin", "marketplace", "remove", "agent-harness"] in _changes(stub_project)
    out = capsys.readouterr().out
    assert "uninstalled from /elsewhere, the user scope" in out and "all good" in out


def test_repin_changes_nothing_when_the_pinned_tag_is_unreachable(stub_project, monkeypatch, capsys):
    plugins = {"harness-ops@agent-harness": f"{stub_project.remote}@v9.9.9"}
    monkeypatch.setattr(setup.config, "get", lambda: SimpleNamespace(plugins=plugins))
    assert setup.repin_skewed()
    assert _changes(stub_project) == [] and _installs(stub_project)[0]["installPath"] == str(stub_project.head)
    assert "v9.9.9 not reachable" in capsys.readouterr().out


def test_repin_stops_at_a_failed_add_and_leaves_the_install(stub_project, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "plugin marketplace add")
    still = setup.repin_skewed()
    assert still and "stopped" in still[-1]
    assert [c[:3] for c in _changes(stub_project)] == [
        ["plugin", "marketplace", "remove"],
        ["plugin", "marketplace", "add"],
    ]
    assert _installs(stub_project)[0]["installPath"] == str(stub_project.head)
    assert "FAIL plugin marketplace add" in capsys.readouterr().out


def test_repin_skips_a_user_scope_remove_when_only_project_settings_declare_the_marketplace(
    stub_project, monkeypatch, capsys
):
    """#310 review: after a trust prompt registered the marketplace from the project's settings, the user-scope remove
    exits 1 "not declared in user settings"; `add` still re-points it, and other projects keep their installs."""
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "plugin marketplace remove agent-harness --scope user")
    monkeypatch.setenv("FAKE_CLAUDE_FAIL_MSG", 'Marketplace "agent-harness" is not declared in user settings')
    stub_project.install(stub_project.head, others=(OTHER,))
    assert setup.setup() == 0
    assert [c[:3] for c in _changes(stub_project)[-3:]] == [
        ["plugin", "marketplace", "add"],
        ["plugin", "uninstall", "harness-ops@agent-harness"],
        ["plugin", "install", "harness-ops@agent-harness"],
    ]
    assert OTHER in _installs(stub_project)
    out = capsys.readouterr().out
    assert "skip plugin marketplace remove" in out and "--repin-all" not in out and "all good" in out


def test_repin_from_a_worktree_runs_in_the_main_checkout_and_keeps_both_settings(stub_project, tmp_path, monkeypatch):
    """#310 review: Claude Code records the project install by the main checkout, so a project-scope uninstall from a
    worktree finds nothing; the re-pin runs its commands in the main checkout and guards both checkouts' settings."""
    worktree = tmp_path / "wt"
    (worktree / ".claude").mkdir(parents=True)
    for d in (worktree, stub_project.project):
        (d / ".claude").mkdir(exist_ok=True)
        (d / ".claude/settings.json").write_text('{"extraKnownMarketplaces": {"agent-harness": {}}}\n')
    monkeypatch.setattr(setup, "root", lambda: worktree)
    assert setup.repin_skewed() == []
    state = json.loads(stub_project.state.read_text())
    repin = [cwd for call, cwd in zip(state["calls"], state["cwds"], strict=True) if call[:2] != ["plugin", "list"]]
    assert repin and set(repin) == {str(stub_project.project)}
    for d in (worktree, stub_project.project):
        assert "extraKnownMarketplaces" in json.loads((d / ".claude/settings.json").read_text())


def test_setup_installs_for_this_project_when_only_another_project_holds_an_install(stub_project, capsys):
    """#705: installed_plugins.json held only another project's install, so Claude Code loaded none of the plugin's
    agents or hooks here; setup's install records this project's path and doctor then passes."""
    elsewhere = OTHER | {"installPath": str(stub_project.pinned)}
    at_cwd = RECORD | {"installPath": str(stub_project.pinned)}
    stub_project.state.write_text(json.dumps({"calls": [], "installed": [elsewhere], "on_install": at_cwd}))
    assert setup.setup() == 0
    assert {r.get("projectPath") for r in _installs(stub_project)} == {"/elsewhere", str(stub_project.project)}
    assert "ok   Claude Code plugin harness-ops@agent-harness installed" in capsys.readouterr().out


def test_setup_from_a_worktree_installs_for_the_main_checkout(stub_project, tmp_path, monkeypatch):
    """#705: an install from a worktree records the worktree, which loads nothing once the worktree is removed
    (VERIFIED on Claude Code 2.1.332), so the plugin steps run in the main checkout."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    at_cwd = RECORD | {"installPath": str(stub_project.pinned)}
    stub_project.state.write_text(json.dumps({"calls": [], "installed": [], "on_install": at_cwd}))
    monkeypatch.setattr(setup, "root", lambda: worktree)
    setup.setup()
    assert [r["projectPath"] for r in _installs(stub_project)] == [str(stub_project.project)]


def test_setup_names_the_failed_step_when_it_suggests_repin_all(stub_project, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "plugin install")
    monkeypatch.setenv("FAKE_CLAUDE_FAIL_MSG", "network error")
    assert setup.setup() == 1
    assert "`plugin install harness-ops@agent-harness --scope project` failed; last resort" in capsys.readouterr().out


CLASH = (
    'Cannot add marketplace "agent-harness": its source doesn\'t match its extraKnownMarketplaces entry in user or '
    "managed settings"
)


def _register(tmp_path: Path, source: dict) -> None:
    """User settings that register the agent-harness marketplace at `source`, as another project's setup leaves them."""
    (tmp_path / "user").mkdir(exist_ok=True)
    settings = {"extraKnownMarketplaces": {"agent-harness": {"source": source}}}
    (tmp_path / "user/settings.json").write_text(json.dumps(settings))


@pytest.mark.parametrize("pin", ["", "@v0.1.1"])
def test_setup_warns_naming_both_refs_when_another_project_registered_the_same_repo(
    stub_project, tmp_path, monkeypatch, capsys, pin
):
    """#327: another project's setup registered this repository at v0.1.10; `marketplace add` refuses this project's
    source (unpinned, as in agent-harness itself, or pinned elsewhere). That is a WARN naming both refs, never a FAIL."""
    plugins = {"harness-ops@agent-harness": f"{stub_project.remote}{pin}"}
    monkeypatch.setattr(setup.config, "get", lambda: SimpleNamespace(plugins=plugins))
    _register(tmp_path, {"source": "git", "url": f"{stub_project.remote}.git", "ref": "v0.1.10"})
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "plugin marketplace add")
    monkeypatch.setenv("FAKE_CLAUDE_FAIL_MSG", CLASH)
    stub_project.install(stub_project.pinned)
    setup.run_steps(setup.plugin_steps())
    out = capsys.readouterr().out
    assert "FAIL" not in out
    warn = next(line for line in out.splitlines() if line.startswith("WARN plugin marketplace"))
    assert "v0.1.10" in warn and f"pins {pin.removeprefix('@') or 'no ref'}" in warn
    assert f"ok   plugin {next(iter(plugins))}" in out


@pytest.mark.parametrize(
    "registered",
    [
        {"source": "github", "repo": "someone/else", "ref": "v0.1.10"},
        {"source": "directory", "path": "/somewhere/else"},
    ],
)
def test_setup_still_fails_when_another_repository_holds_the_marketplace_name(
    stub_project, tmp_path, monkeypatch, capsys, registered
):
    _register(tmp_path, registered)
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "plugin marketplace add")
    monkeypatch.setenv("FAKE_CLAUDE_FAIL_MSG", CLASH)
    setup.run_steps(setup.plugin_steps())
    out = capsys.readouterr().out
    assert f"FAIL plugin marketplace {stub_project.remote}@v0.1.1" in out and "WARN" not in out


def test_a_failed_add_with_no_registry_entry_or_another_error_still_fails(stub_project, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "plugin marketplace add")
    monkeypatch.setenv("FAKE_CLAUDE_FAIL_MSG", CLASH)
    setup.run_steps(setup.plugin_steps())  # no user settings at all
    _register(tmp_path, {"source": "git", "url": str(stub_project.remote), "ref": "v0.1.10"})
    monkeypatch.setenv("FAKE_CLAUDE_FAIL_MSG", "network error")
    setup.run_steps(setup.plugin_steps())
    out = capsys.readouterr().out
    assert out.count("FAIL plugin marketplace") == 2 and "WARN" not in out


def test_clash_warning_matches_github_shorthand_and_url_forms():
    registered = {"source": "github", "repo": "Marius-Juston/agent-harness", "ref": "v0.1.10"}
    assert "at v0.1.10" in str(setup.clash_warning("Marius-Juston/agent-harness", registered))
    assert setup.clash_warning(f"{SRC}.git@v0.1.9", registered)
    assert setup.clash_warning("Marius-Juston/agent-harness@v0.1.10", registered) is None  # same ref: not this clash
    assert setup.clash_warning("someone/agent-harness", registered) is None
    assert setup.clash_warning("Marius-Juston/agent-harness", {}) is None


def test_settings_that_are_not_an_object_are_restored_without_raising(tmp_path, capsys):
    f = tmp_path / "settings.json"
    f.write_text("[]\n")
    saved = {f: f.read_bytes()}
    f.write_text('{"enabledPlugins": {"x@y": true}}')
    setup._keep_settings(saved)
    assert f.read_text() == "[]\n" and "not a JSON object" in capsys.readouterr().out


def test_settings_restore_keeps_non_ascii_text(tmp_path):
    f = tmp_path / "settings.json"
    f.write_text('{\n  "note": "réglages ✓",\n  "extraKnownMarketplaces": {"m": {}}\n}\n', encoding="utf-8")
    saved = {f: f.read_bytes()}
    f.write_text('{"note": "réglages ✓"}', encoding="utf-8")
    setup._keep_settings(saved)
    text = f.read_text(encoding="utf-8")
    assert "réglages ✓" in text and text.endswith("}\n") and json.loads(text)["extraKnownMarketplaces"] == {"m": {}}


def test_setup_leaves_the_pinned_build_alone(stub_project):
    stub_project.install(stub_project.pinned)
    assert setup.setup() == 0
    assert not [c for c in _changes(stub_project) if "remove" in c]


def test_settings_are_restored_but_keep_the_enabled_plugins_an_install_added(tmp_path):
    f = tmp_path / "settings.json"
    declared = {"extraKnownMarketplaces": {"agent-harness": {"source": {"repo": "o/r", "ref": "v1"}}}, "x": 1}
    f.write_text(json.dumps(declared))
    saved = {f: f.read_bytes()}
    f.write_text(json.dumps({"x": 1, "enabledPlugins": {"harness-ops@agent-harness": True}}))
    setup._keep_settings(saved)
    assert json.loads(f.read_text()) == declared | {"enabledPlugins": {"harness-ops@agent-harness": True}}
    unchanged = f.read_bytes()
    setup._keep_settings({f: unchanged})
    assert f.read_bytes() == unchanged


def test_settings_with_reordered_keys_get_their_committed_bytes_back(tmp_path):
    f = tmp_path / "settings.json"
    f.write_text('{\n  "b": 1,\n  "a": 2\n}\n')
    saved = {f: f.read_bytes()}
    f.write_text('{"a": 2, "b": 1}')
    setup._keep_settings(saved)
    assert f.read_bytes() == saved[f]


GIT_REDIRECTS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")


def _isolation_problem(tmp_path: Path) -> str | None:
    """Why running the real `claude` here could touch something outside the test's directory, or None."""
    if set_ := [k for k in GIT_REDIRECTS if k in os.environ]:
        return f"{', '.join(set_)} set"
    places = {
        "HOME": os.environ.get("HOME", "/"),
        "CLAUDE_CONFIG_DIR": os.environ.get("CLAUDE_CONFIG_DIR", "/"),
        "root()": setup.root(),
        "main checkout": setup._main_checkout(),
    }
    outside = [f"{k}={v}" for k, v in places.items() if not Path(v).resolve().is_relative_to(tmp_path.resolve())]
    return f"outside {tmp_path}: {', '.join(outside)}" if outside else None


def _project(path: Path, settings: dict | None = None) -> Path:
    """A git project, its settings (when given) committed."""
    path.mkdir()
    _git("init", "-q", "-b", "main", cwd=path)
    if settings is not None:
        (path / ".claude").mkdir()
        (path / ".claude/settings.json").write_text(json.dumps(settings))
    _git("add", "-A", cwd=path)
    _git("commit", "-q", "--allow-empty", "-m", "init", cwd=path)
    return path


@pytest.fixture
def real_cli(tmp_path, monkeypatch):
    """The real `claude` CLI, offline, in a temporary HOME: the owner's ~/.claude and repositories are never touched.
    A git `insteadOf` serves github.com/fake/ (to git and to Claude Code) from a local marketplace repository whose
    tag v0.1.1 is the pinned release and whose main has moved on under the same version string. `claude(cwd, *args)`
    refuses to run unless `_isolation_problem` finds nothing."""
    for key in GIT_REDIRECTS:
        monkeypatch.delenv(key, raising=False)
    home, repo = tmp_path / "home", tmp_path / "src.git"
    for d in (home, repo / ".claude-plugin"):
        d.mkdir(parents=True)
    (home / ".gitconfig").write_text(f'[url "file://{tmp_path}/"]\n\tinsteadOf = https://github.com/fake/\n')
    for key, value in (("HOME", home), ("CLAUDE_CONFIG_DIR", home / ".claude"), ("CLAUDE_CODE_PLUGIN_PREFER_HTTPS", 1)):
        monkeypatch.setenv(key, str(value))
    catalog = {"name": "agent-harness", "owner": {"name": "x"}, "plugins": [{"name": "harness-ops", "source": "./p"}]}
    (repo / ".claude-plugin/marketplace.json").write_text(json.dumps(catalog))
    build(repo, "p", version="0.1.1", agent="tag body")
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("add", "-A", cwd=repo)
    _git("commit", "-qm", "release", cwd=repo)
    _git("tag", "v0.1.1", cwd=repo)
    tag = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    pinned = tmp_path / "pinned"
    shutil.copytree(repo / "p", pinned)
    (repo / "p/agents/builder.md").write_text("main body")
    _git("commit", "-qam", "unreleased", cwd=repo)
    plugins = {"harness-ops@agent-harness": "fake/src@v0.1.1"}
    monkeypatch.setattr(setup.config, "get", lambda: SimpleNamespace(plugins=plugins))
    monkeypatch.setattr(setup, "pinned_plugin_root", lambda: pinned)

    def claude(cwd: Path, *args: str) -> None:
        if problem := _isolation_problem(tmp_path):
            pytest.fail(f"refusing to run the real claude CLI: {problem}")
        assert subprocess.run(["claude", *args], cwd=cwd, capture_output=True, check=False).returncode == 0, args

    def shas() -> dict[str, str]:
        records = json.loads((home / ".claude/plugins/installed_plugins.json").read_text())["plugins"]
        return {r["projectPath"]: r["gitCommitSha"] for r in records["harness-ops@agent-harness"]}

    return SimpleNamespace(tag=tag, pinned=pinned, plugins=plugins, claude=claude, shas=shas)


def test_the_real_cli_guard_refuses_a_decoy_git_dir(real_cli, tmp_path, tmp_path_factory, monkeypatch):
    """A GIT_DIR left in the environment would point git, and so the re-pin's main checkout, at another repository."""
    a = _project(tmp_path / "a")
    monkeypatch.setattr(setup, "root", lambda: a)
    assert _isolation_problem(tmp_path) is None
    decoy = _project(tmp_path_factory.mktemp("decoy") / "repo")
    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    assert "GIT_DIR" in str(_isolation_problem(tmp_path))
    with pytest.raises(pytest.fail.Exception, match="refusing"):
        real_cli.claude(tmp_path, "--version")
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.setattr(setup, "root", lambda: decoy)
    assert "outside" in str(_isolation_problem(tmp_path))


INSTALL = ("plugin", "install", "harness-ops@agent-harness", "--scope", "project")


@pytest.mark.slow  # about 6 s; needs `claude` on PATH, as doctor does
def test_real_cli_repin_installs_the_tag_commit_and_keeps_other_projects_installs(real_cli, tmp_path, monkeypatch):
    """#296: projects A and B, whose committed settings declare the marketplace at the pinned ref as a rendered
    template does, install main's head under the tag's version string; setup's re-pin in A gives A the tag's commit,
    B keeps its install, and A's committed settings are left as they were."""
    source = {"source": "github", "repo": "fake/src", "ref": "v0.1.1"}
    settings = {"extraKnownMarketplaces": {"agent-harness": {"source": source}}}
    a, b = _project(tmp_path / "a", settings), _project(tmp_path / "b", settings)
    monkeypatch.setattr(setup, "root", lambda: a)
    real_cli.claude(a, "plugin", "marketplace", "add", "fake/src")
    real_cli.claude(a, *INSTALL)
    real_cli.claude(b, *INSTALL)
    _git("commit", "-qam", "enable the plugin", cwd=a)  # the install's enabledPlugins entry, committed
    assert setup.build_skew(real_cli.plugins, setup._installed(), setup._projects(), real_cli.pinned)

    assert setup.repin_skewed() == []
    shas = real_cli.shas()
    assert shas[str(a)] == real_cli.tag and str(b) in shas
    status = subprocess.run(["git", "status", "--porcelain", ".claude"], cwd=a, capture_output=True, text=True)
    assert status.stdout == ""


@pytest.mark.slow  # about 5 s
def test_real_cli_repin_from_a_worktree_with_the_marketplace_in_project_settings_only(
    real_cli, tmp_path, monkeypatch, capsys
):
    """#310 review: only the project's settings declare the marketplace, and setup runs in a worktree. The user-scope
    remove is skipped, the commands run in the main checkout, and the main checkout gets the tag's commit."""
    a = _project(tmp_path / "a")
    monkeypatch.setattr(setup, "root", lambda: a)
    real_cli.claude(a, "plugin", "marketplace", "add", "fake/src", "--scope", "project")
    real_cli.claude(a, *INSTALL)
    _git("add", "-A", cwd=a)
    _git("commit", "-qm", "declare and enable the plugin", cwd=a)
    worktree = tmp_path / "wt"
    _git("worktree", "add", "-q", str(worktree), "-b", "wt", cwd=a)
    monkeypatch.setattr(setup, "root", lambda: worktree)
    assert _isolation_problem(tmp_path) is None and setup._main_checkout().resolve() == a.resolve()

    assert setup.repin_skewed() == []
    assert real_cli.shas()[str(a)] == real_cli.tag
    assert "skip plugin marketplace remove" in capsys.readouterr().out
    for d in (a, worktree):
        status = subprocess.run(["git", "status", "--porcelain", ".claude"], cwd=d, capture_output=True, text=True)
        assert status.stdout == "", d


@pytest.mark.slow  # about 5 s
def test_real_cli_setup_in_an_unpinned_project_after_another_pinned_the_marketplace_prints_no_fail(
    real_cli, tmp_path, monkeypatch, capsys
):
    """#327: project B's setup registered the marketplace at v0.1.1 in user settings; the plugin steps of project A,
    which tracks the same repository unpinned (as agent-harness itself does), print a WARN naming both, never FAIL."""
    a, b = _project(tmp_path / "a"), _project(tmp_path / "b")
    monkeypatch.setattr(setup, "root", lambda: b)
    real_cli.claude(b, "plugin", "marketplace", "add", "fake/src@v0.1.1")
    monkeypatch.setattr(setup, "root", lambda: a)
    plugins = {"harness-ops@agent-harness": "fake/src"}
    monkeypatch.setattr(setup.config, "get", lambda: SimpleNamespace(plugins=plugins))
    assert _isolation_problem(tmp_path) is None
    setup.run_steps(setup.plugin_steps())
    out = capsys.readouterr().out
    assert "FAIL" not in out, out
    assert "v0.1.1" in out and "pins no ref" in out


@pytest.mark.slow  # about 4 s
def test_real_cli_setup_installs_where_only_another_project_did_and_the_session_hook_goes_quiet(
    real_cli, tmp_path, monkeypatch
):
    """#705: B holds the only install and A's committed settings enable the plugin, so a session in A loads none of
    it and the project settings' SessionStart hook says so. Setup's plugin steps, run from A's worktree, record A's
    main checkout; the hook is then silent in A and in the worktree."""
    settings = {"enabledPlugins": {"harness-ops@agent-harness": True}}
    a, b = _project(tmp_path / "a", settings), _project(tmp_path / "b", settings)
    monkeypatch.setattr(setup, "root", lambda: b)
    real_cli.claude(b, "plugin", "marketplace", "add", "fake/src@v0.1.1")
    real_cli.claude(b, *INSTALL)
    worktree = tmp_path / "wt"
    _git("worktree", "add", "-q", str(worktree), "-b", "wt", cwd=a)

    def hook(project: Path) -> str:
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
        done = subprocess.run([sys.executable, str(HOOK)], cwd=project, env=env, capture_output=True, text=True)
        return done.stdout

    assert "uv run dev setup" in hook(a) and "uv run dev setup" in hook(worktree)
    monkeypatch.setattr(setup, "root", lambda: worktree)
    assert _isolation_problem(tmp_path) is None
    setup.run_steps(setup.plugin_steps(), cwd=setup._main_checkout())
    assert set(real_cli.shas()) == {str(a), str(b)}
    assert hook(a) == "" and hook(worktree) == ""


def test_doctor_warns_when_the_shell_redirects_python():
    assert setup.host_leaks({"PATH": "/bin"}) == ""
    warning = setup.host_leaks({"PYTHONPATH": "/opt/ros/humble/lib/python3.10/site-packages"})
    assert warning.startswith("PYTHONPATH set") and "settings.local.json" in warning and "env -u PYTHONPATH" in warning
    only = setup.host_leaks({"PYTEST_ADDOPTS": "-x"})  # the fix names what is set, not always PYTHONPATH
    assert '{"env": {"PYTEST_ADDOPTS": ""}}' in only and "env -u PYTEST_ADDOPTS" in only and "PYTHONPATH" not in only


def test_doctor_prints_the_host_leak_warning(stub_project, monkeypatch, capsys):
    monkeypatch.setenv("PYTHONPATH", "/opt/ros/humble/lib/python3.10/site-packages")
    setup.doctor()
    assert "WARN PYTHONPATH set in this shell" in capsys.readouterr().out


LEAN = {"lean-lsp": {"command": "uvx", "args": ["lean-lsp-mcp"]}}
NEEDS_RG = {"lean-lsp": ["rg"]}


def test_mcp_prereqs_flag_a_missing_real_binary_of_a_configured_server():
    missing = setup.mcp_prereqs(LEAN, NEEDS_RG, lambda tool: None)
    assert [(ok, "rg" in what and "lean-lsp" in what) for ok, what, _ in missing] == [(False, True)]
    assert "install rg as a real binary" in missing[0][2] and "shell function" in missing[0][2]
    assert all(ok for ok, _, _ in setup.mcp_prereqs(LEAN, NEEDS_RG, lambda tool: f"/usr/bin/{tool}"))
    assert setup.mcp_prereqs(LEAN, {}, lambda tool: None) == []  # the default table checks nothing


def test_mcp_prereqs_match_by_package_under_any_name_and_ignore_unknown_servers():
    renamed = {"lean": {"command": "uvx", "args": ["--from", "lean-lsp-mcp==0.9", "lean-lsp-mcp"]}}
    assert [ok for ok, _, _ in setup.mcp_prereqs(renamed, NEEDS_RG, lambda tool: None)] == [False]
    other = {"playwright": {"command": "npx", "args": ["@playwright/mcp"]}, "odd": "not a dict"}
    assert setup.mcp_prereqs(other, NEEDS_RG, lambda tool: None) == []


def test_doctor_reports_a_missing_real_rg_when_lean_lsp_is_configured(stub_project, monkeypatch, capsys):
    project = stub_project.project
    (project / "pyproject.toml").write_text('[tool.devkit]\nmcp_prereqs = { "lean-lsp" = ["rg"] }\n')
    table = tomllib.loads((project / "pyproject.toml").read_text())["tool"]["devkit"]
    cfg = setup.config.parse(table | {"plugins": stub_project.plugins})
    monkeypatch.setattr(setup.config, "get", lambda: cfg)
    (project / ".mcp.json").write_text(json.dumps({"mcpServers": LEAN}))
    monkeypatch.setattr(setup.shutil, "which", lambda tool: None if tool == "rg" else f"/usr/bin/{tool}")
    assert setup.doctor() == 1
    assert "FIX  rg on PATH as a real binary (MCP server lean-lsp needs it)" in capsys.readouterr().out


def test_mcp_servers_merge_user_project_and_this_projects_local_scope(tmp_path, monkeypatch):
    project, home = tmp_path / "proj", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    monkeypatch.setattr(setup, "root", lambda: project)
    monkeypatch.setattr(setup.Path, "home", lambda: home)
    assert setup._mcp_servers() == {}
    (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"a": {"command": "x"}}}))
    local = {str(project): {"mcpServers": LEAN}, "/elsewhere": {"mcpServers": {"b": {}}}}
    user = {"u": {"command": "y"}, "a": {"command": "user's a"}}
    (home / ".claude.json").write_text(json.dumps({"mcpServers": user, "projects": local}))
    servers = setup._mcp_servers()
    assert set(servers) == {"a", "u", "lean-lsp"} and servers["a"] == {"command": "x"}  # project scope beats user
    (home / ".claude.json").write_text(json.dumps({"projects": []}))
    assert set(setup._mcp_servers()) == {"a"}
    (home / ".claude.json").write_text("not json")
    assert set(setup._mcp_servers()) == {"a"}


def test_setup_installs_the_hook_with_the_venvs_pinned_prek_never_uvx():
    """#687: `uvx prek install` wrote a hook pointing into uv's cache, and a prune broke every commit. The hook comes
    from the venv's prek, pinned at the version the template's `prek@` commands use; -f repairs a stale hook."""
    import re
    import tomllib
    from pathlib import Path

    assert setup.PREK_HOOK[1] == ["uv", "run", "--quiet", "prek", "install", "-f"]
    root = Path(__file__).resolve().parents[1]
    deps = tomllib.loads((root / "pyproject.toml").read_text())["project"]["dependencies"]
    pinned = {d.split("==")[1] for d in deps if d.startswith("prek==")}
    used = set(re.findall(r"prek@([\d.]+)", (root / "template/pyproject.toml.jinja").read_text()))
    assert pinned and used and pinned == used
