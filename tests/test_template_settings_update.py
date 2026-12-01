"""`copier update` and a project's .claude/settings.json (#816).

Copier merged the file as text. A project that had added "hooks" where the template had none got a second top-level
"hooks" from v0.1.21 (JSON.parse keeps the last, dropping one side), and reordering the template's keys to force a
conflict instead brought back keys a project had deleted. So the file is the project's after its first render
(`_skip_if_exists`), and `uv run dev setup` adds what a later release needs there, through the parsed JSON."""

import json
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml
from copier import run_copy, run_update

from devkit import setup, strictjson
from tests.test_template import ROOT, _previous_release, version

SETTINGS = ".claude/settings.json"
DATA = {"project_name": "demo-project", "description": "A demo."}
OWN = [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo own"}]}]


def _plugins(project: Path) -> dict[str, str]:
    return tomllib.loads((project / "pyproject.toml").read_text())["tool"]["devkit"]["plugins"]


def _last_release_without_hooks() -> str:
    tags = subprocess.run(
        ["git", "tag", "--list", "v*", "--sort=-v:refname", "--no-contains", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    show = ["git", "show"]
    texts = {
        t: subprocess.run([*show, f"{t}:template/{SETTINGS}.jinja"], cwd=ROOT, capture_output=True, text=True)
        for t in tags
    }
    return next(t for t in tags if texts[t].returncode == 0 and "hooks" not in json.loads(texts[t].stdout))


def test_a_fresh_render_already_holds_what_setup_adds(tmp_path, capsys):
    dest = tmp_path / "fresh"
    run_copy(str(ROOT), dest, data=DATA, defaults=True, vcs_ref="HEAD", unsafe=False, quiet=True)
    before = (dest / SETTINGS).read_bytes()
    assert setup.sync_settings(dest, _plugins(dest)) == []
    assert (dest / SETTINGS).read_bytes() == before
    assert capsys.readouterr().out == f"ok   {SETTINGS} holds what this release needs\n"
    # setup's entry is the template's own: one definition each, held equal here
    assert json.loads(before)["hooks"]["SessionStart"] == [setup.PLUGIN_CHECK_ENTRY]


def test_the_settings_are_project_owned_after_the_first_render():
    assert SETTINGS in yaml.safe_load((ROOT / "copier.yml").read_text())["_skip_if_exists"]


@pytest.mark.parametrize("old_ref", [_last_release_without_hooks, _previous_release], ids=["no-hooks", "previous"])
def test_update_then_setup_keeps_deleted_keys_deleted_and_merges_the_hook_into_the_projects_own(tmp_path, old_ref):
    """The project deleted `enableAllProjectMcpServers` (auto-approval of every .mcp.json server) and `$schema`, and
    added its own PreToolUse hook. The update leaves the file byte for byte; setup then adds the plugin_check entry to
    the one "hooks" object and moves the marketplace ref to the pin, and changes nothing else."""
    dest, release = tmp_path / "proj", old_ref()
    run_copy(str(ROOT), dest, data=DATA, defaults=True, vcs_ref=release, unsafe=False, quiet=True)
    settings = dest / SETTINGS
    mine = json.loads(settings.read_text())
    del mine["enableAllProjectMcpServers"], mine["$schema"]
    mine.setdefault("hooks", {})["PreToolUse"] = OWN  # where Claude Code's /hooks puts a new key: last
    settings.write_text(json.dumps(mine, indent=2) + "\n")
    text = settings.read_text()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dest, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dest, check=True)
    subprocess.run([*git, "commit", "-q", "-m", f"{release}, own settings"], cwd=dest, check=True)
    run_update(dest, data=DATA, defaults=True, overwrite=True, vcs_ref="HEAD", unsafe=False, quiet=True)
    assert settings.read_text() == text
    assert (dest / setup.PLUGIN_CHECK).is_file()

    changes = setup.sync_settings(dest, _plugins(dest))
    after = strictjson.loads(settings.read_text())  # one "hooks": a second would raise
    assert "enableAllProjectMcpServers" not in after and "$schema" not in after
    assert after["hooks"]["PreToolUse"] == OWN
    assert setup.PLUGIN_CHECK_ENTRY in after["hooks"]["SessionStart"]
    assert after["extraKnownMarketplaces"]["agent-harness"]["source"]["ref"] == f"v{version()}"
    untouched = {"hooks", "extraKnownMarketplaces"}
    assert {k: v for k, v in after.items() if k not in untouched} == {
        k: v for k, v in mine.items() if k not in untouched
    }
    had_ref = mine["extraKnownMarketplaces"]["agent-harness"]["source"]["ref"]
    expected = (
        [f"hooks.SessionStart: added the {setup.PLUGIN_CHECK} entry"] if "SessionStart" not in mine["hooks"] else []
    )
    if had_ref != f"v{version()}":
        expected.append(f"extraKnownMarketplaces.agent-harness.source.ref: {had_ref} -> v{version()}")
    assert changes == expected
    assert after["hooks"]["SessionStart"][: len(mine["hooks"].get("SessionStart", []))] == mine["hooks"].get(
        "SessionStart", []
    )
    assert setup.sync_settings(dest, _plugins(dest)) == []  # nothing left to add


def test_copier_says_after_an_update_to_run_setup_then_doctor():
    message = yaml.safe_load((ROOT / "copier.yml").read_text())["_message_after_update"]
    assert "uv run dev setup" in message and SETTINGS in message and "uv run dev doctor" in message
