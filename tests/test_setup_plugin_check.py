"""#705: the project settings' SessionStart hook (.claude/hooks/plugin_check.py, rendered by the template) warns in one
line, naming `uv run dev setup`, when a plugin the settings enable has no install Claude Code loads in this project."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from devkit.paths import root

ROOT = root()
HOOK = ROOT / "template/.claude/hooks/plugin_check.py"
PLUGIN = "harness-ops@agent-harness"


def _load():
    spec = importlib.util.spec_from_file_location("plugin_check", HOOK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load()


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.email=a@b", "-c", "user.name=a", *args], cwd=cwd, check=True, capture_output=True
    )


def _project(path: Path, enabled: dict | None = None) -> Path:
    path.mkdir(parents=True)
    _git("init", "-q", "-b", "main", cwd=path)
    (path / ".claude").mkdir()
    (path / ".claude/settings.json").write_text(json.dumps({"enabledPlugins": enabled or {PLUGIN: True}}))
    _git("add", "-A", cwd=path)
    _git("commit", "-q", "-m", "init", cwd=path)
    return path


def _record(path: Path | None = None, scope: str = "project") -> dict:
    return {"scope": scope, "installPath": "/cache/harness-ops/0.1.1", "version": "0.1.1"} | (
        {"projectPath": str(path)} if path else {}
    )


def _run(project: Path, config: Path, records: dict | None) -> subprocess.CompletedProcess:
    if records is not None:
        (config / "plugins").mkdir(parents=True, exist_ok=True)
        (config / "plugins/installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": records}))
    env = {"PATH": os.environ["PATH"], "HOME": str(config.parent), "CLAUDE_PROJECT_DIR": str(project)}
    env["CLAUDE_CONFIG_DIR"] = str(config)
    return subprocess.run([sys.executable, str(HOOK)], env=env, cwd=project, capture_output=True, text=True)


def test_the_repository_runs_the_template_copy_of_the_hook():
    """One hook, two homes: this repository's settings run the same script a rendered project gets."""
    assert (ROOT / ".claude/hooks/plugin_check.py").read_bytes() == HOOK.read_bytes()
    for settings in (ROOT / ".claude/settings.json", ROOT / "template/.claude/settings.json.jinja"):
        hooks = json.loads(settings.read_text())["hooks"]["SessionStart"]
        commands = [h["command"] for entry in hooks for h in entry["hooks"]]
        assert 'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/plugin_check.py' in commands, settings
        assert all("startup" in entry["matcher"] for entry in hooks)


def test_only_another_projects_install_warns_in_one_line_naming_setup(tmp_path):
    """The case #705 observed: settings enable the plugin, installed_plugins.json holds another project's install."""
    project = _project(tmp_path / "proj")
    done = _run(project, tmp_path / "cfg", {PLUGIN: [_record(tmp_path / "other")]})
    assert done.returncode == 0 and done.stderr == ""
    assert len(done.stdout.strip().splitlines()) == 1
    out = json.loads(done.stdout)
    line = out["systemMessage"]
    assert PLUGIN in line and "uv run dev setup" in line and "\n" not in line
    assert out["hookSpecificOutput"] == {"hookEventName": "SessionStart", "additionalContext": line}


def test_a_plugin_enabled_only_in_local_settings_is_not_blamed_on_settings_json(tmp_path):
    """#714: the warning names the project's settings, not settings.json, since settings.local.json may enable it."""
    project = _project(tmp_path / "proj", {"astral@astral-sh": True})
    (project / ".claude/settings.local.json").write_text(json.dumps({"enabledPlugins": {PLUGIN: True}}))
    line = json.loads(_run(project, tmp_path / "cfg", {}).stdout)["systemMessage"]
    assert f"{PLUGIN} enabled in this project's settings but not installed" in line and "settings.json" not in line


def test_no_install_record_at_all_warns(tmp_path):
    project = _project(tmp_path / "proj")
    assert PLUGIN in _run(project, tmp_path / "cfg", None).stdout


def test_this_projects_or_a_user_scope_install_is_silent(tmp_path):
    project = _project(tmp_path / "proj")
    assert _run(project, tmp_path / "cfg", {PLUGIN: [_record(tmp_path / "other"), _record(project)]}).stdout == ""
    assert _run(project, tmp_path / "cfg2", {PLUGIN: [_record(scope="user")]}).stdout == ""


def test_a_worktree_and_its_main_checkout_share_an_install(tmp_path):
    """VERIFIED on Claude Code 2.1.332 (#705): a record naming the main checkout loads in its worktrees, and one naming
    an existing worktree loads in the main checkout."""
    project = _project(tmp_path / "proj")
    worktree = tmp_path / "wt"
    _git("worktree", "add", "-q", str(worktree), "-b", "wt", cwd=project)
    assert _run(worktree, tmp_path / "cfg", {PLUGIN: [_record(project)]}).stdout == ""
    assert _run(project, tmp_path / "cfg2", {PLUGIN: [_record(worktree)]}).stdout == ""
    assert PLUGIN in _run(project, tmp_path / "cfg3", {PLUGIN: [_record(tmp_path / "other")]}).stdout


def test_a_disabled_plugin_never_warns_and_local_settings_override(tmp_path):
    project = _project(tmp_path / "proj", {PLUGIN: False, "astral@astral-sh": True})
    (project / ".claude/settings.local.json").write_text(json.dumps({"enabledPlugins": {"astral@astral-sh": False}}))
    assert _run(project, tmp_path / "cfg", {}).stdout == ""


def test_broken_files_never_fail_the_session(tmp_path):
    project = _project(tmp_path / "proj")
    (tmp_path / "cfg/plugins").mkdir(parents=True)
    (tmp_path / "cfg/plugins/installed_plugins.json").write_text("{not json")
    assert PLUGIN in _run(project, tmp_path / "cfg", None).stdout  # unreadable: nothing installed
    (project / ".claude/settings.json").write_text("[]")
    done = _run(project, tmp_path / "cfg", None)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=3),
    max_leaves=12,
)
RECORD = (
    st.fixed_dictionaries(
        {},
        optional={
            "scope": st.sampled_from(["user", "project", "local"]) | JSON,
            "projectPath": st.sampled_from(["/p", "/wt"]) | JSON,
        },
    )
    | JSON
)
RECORDS = st.dictionaries(st.sampled_from([PLUGIN, "x@y"]), st.lists(RECORD, max_size=3) | JSON, max_size=2)
PROPERTY = "test_missing_never_raises_and_names_exactly_the_enabled_plugins_without_a_loading_record"


@example(installed={"plugins": {PLUGIN: [{"projectPath": [1]}]}}, here={"/p"})  # these two once raised
@example(installed={"plugins": {PLUGIN: True}}, here={"/p"})
@given(
    installed=st.dictionaries(st.sampled_from(["plugins", "version"]), RECORDS | JSON, max_size=2),
    here=st.sets(st.sampled_from(["/p", "/wt"])),
)
def test_missing_never_raises_and_names_exactly_the_enabled_plugins_without_a_loading_record(installed, here):
    """missing() is pure (#753): the enabled plugins and the checkouts are arguments, so neither this machine's
    settings nor its live worktree list is an input of the property."""
    found = check.missing(installed, [PLUGIN, "x@y"], here)
    records = installed.get("plugins") if isinstance(installed.get("plugins"), dict) else {}
    for plugin in (PLUGIN, "x@y"):
        listed = records.get(plugin) if isinstance(records.get(plugin), list) else []
        loads = any(
            isinstance(r, dict)
            and (r.get("scope") == "user" or (isinstance(p := r.get("projectPath"), str) and p in here))
            for r in listed
        )
        assert (plugin in found) is not loads


def test_the_property_passes_in_a_fresh_clone_whose_hypothesis_cache_is_cold(tmp_path):
    """#753: integrate gates a fresh clone, which has no .hypothesis/. Hypothesis then builds its Unicode tables (the
    utf-8 codec's and the category map, 0.5-0.8 s) inside a process's first text() draw, and HealthCheck.too_slow
    counted that against the property above (1 s for its first draws): it failed when it was the first test on its
    xdist worker to draw text. This run starts cold, and a plugin makes the first build of the codec table take 1.5 s
    (a loaded machine under coverage) so the outcome does not hang on this machine's speed: tests/conftest.py must
    build the tables before any test draws."""
    cold = tmp_path / "cold"
    (tmp_path / "slow_tables.py").write_text(
        "import functools\nimport time\n\nfrom hypothesis.internal import charmap\n\nbuild = charmap.intervals_from_codec"
        "\n\n\n@functools.cache\ndef slow(codec):\n    time.sleep(1.5)\n    return build(codec)\n\n\n"
        "charmap.intervals_from_codec = slow\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COV_CORE", "PYTEST_XDIST", "HYPOTHESIS"))}
    env |= {"HYPOTHESIS_STORAGE_DIRECTORY": str(cold), "PYTHONPATH": str(tmp_path)}
    node = f"{Path(__file__).relative_to(ROOT)}::{PROPERTY}"
    cmd = [sys.executable, "-m", "pytest", node, "-p", "slow_tables", "-p", "no:xdist"]
    done = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180, check=False)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    assert (cold / "unicode_data").is_dir()  # it started without the tables and built them
