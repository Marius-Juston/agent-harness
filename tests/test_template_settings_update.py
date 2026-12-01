"""`copier update` and a project's own top-level keys in .claude/settings.json (#816).

Copier merges a file as text: it applies the project's diff to the new render, and where a hunk misses it runs
`git merge-file` against a render of the new release in an empty directory. A project that added "hooks" where the
template had none, far from where the template adds its own, got both: JSON.parse keeps the last, so one side's hooks
were dropped. So the template moves its top-level keys until no seam between two keys of such a release (the line
pair where a project inserts a key) is a line pair of the new layout: a project's insertion then always touches a
template change, and git stops with a conflict instead of writing a second key."""

import json
import re
import subprocess
from itertools import pairwise
from pathlib import Path

import yaml
from copier import run_copy, run_update

from devkit import strictjson
from tests.test_template import ROOT

SETTINGS = ".claude/settings.json"
TOP_KEY = re.compile(r'^  "')


def _git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def _releases() -> dict[str, str]:
    """Each release tag's settings template, oldest first (CI checks out with fetch-depth 0)."""
    tags = _git("tag", "--list", "v*", "--sort=v:refname", "--no-contains", "HEAD").split()
    assert tags, "no earlier release tag"
    return {tag: _git("show", f"{tag}:template/{SETTINGS}.jinja") for tag in tags}


def _lacking(head: str) -> dict[str, str]:
    """The releases whose settings lack a top-level key the template has now: there a project may have added it."""
    keys = set(json.loads(head))
    return {tag: text for tag, text in _releases().items() if keys - set(json.loads(text))}


def seams(text: str) -> list[int]:
    """The line indexes a project inserts a top-level key before: each top-level key and the closing brace."""
    lines = text.splitlines()
    return [i for i, line in enumerate(lines) if TOP_KEY.match(line)] + [len(lines) - 1]


def test_no_seam_of_a_release_lacking_a_key_is_a_line_pair_of_the_layout_now():
    head = (ROOT / f"template/{SETTINGS}.jinja").read_text()
    lines = head.splitlines()
    pairs = set(pairwise(lines))
    older = _lacking(head)
    assert "v0.1.20" in older  # the last release without "hooks"
    for tag, text in older.items():
        old = text.splitlines()
        kept = [(old[i - 1], old[i]) for i in seams(text) if (old[i - 1], old[i]) in pairs]
        assert not kept, f"{tag}: a key a project inserts at {kept} merges cleanly, beside the template's own"


OWN = [
    '  "hooks": {',
    '    "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo own"}]}]',
    "  }",
]


def _insert(text: str, at: int) -> str:
    lines, block = text.splitlines(), list(OWN)
    if at == len(lines) - 1:  # after the last key
        lines[at - 1] += ","
    else:
        block[-1] += ","
    return "\n".join([*lines[:at], *block, *lines[at:]]) + "\n"


def test_copier_update_stops_with_a_conflict_or_merges_a_project_that_added_its_own_hooks(tmp_path):
    """A project rendered from the last release without "hooks" adds its own at each top-level seam. Updating to HEAD
    either leaves settings.json unmerged in git with conflict markers, or merges both events into one "hooks"; never
    a second "hooks" key. An edit inside a block the template keeps in place still merges cleanly."""
    head = (ROOT / f"template/{SETTINGS}.jinja").read_text()
    release = list(_lacking(head))[-1]
    data = {"project_name": "demo-project", "description": "A demo."}
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    cases = [f"seam {i}" for i in seams(_git("show", f"{release}:template/{SETTINGS}.jinja"))] + ["allow rule"]
    outcomes = {}
    for case in cases:
        dest = tmp_path / case.replace(" ", "-")
        run_copy(str(ROOT), dest, data=data, defaults=True, vcs_ref=release, unsafe=False, quiet=True)
        settings = dest / SETTINGS
        old = settings.read_text()
        if case == "allow rule":
            mine = old.replace('      "Bash(nproc)",\n', '      "Bash(nproc)",\n      "Bash(make own)",\n')
        else:
            mine = _insert(old, int(case.split()[1]))
        assert mine != old and json.loads(mine)
        settings.write_text(mine)
        _git("init", "-q", "-b", "main", cwd=dest)
        _git("add", "-A", cwd=dest)
        subprocess.run([*git, "commit", "-q", "-m", f"{release}, own settings"], cwd=dest, check=True)
        run_update(dest, data=data, defaults=True, overwrite=True, vcs_ref="HEAD", unsafe=False, quiet=True)
        text = settings.read_text()
        if "<<<<<<< before updating" in text:
            assert SETTINGS in _git("diff", "--name-only", "--diff-filter=U", cwd=dest).split(), case
            outcomes[case] = "conflict"
            continue
        merged = strictjson.loads(text)  # raises on a second "hooks"
        assert "SessionStart" in merged["hooks"], case
        if case == "allow rule":
            assert "Bash(make own)" in merged["permissions"]["allow"]
        else:
            assert "PreToolUse" in merged["hooks"], case
        outcomes[case] = "merged"
    assert outcomes["allow rule"] == "merged"
    assert len(outcomes) == len(cases) > 8, outcomes


def test_copier_says_after_an_update_how_to_resolve_a_json_conflict_and_to_run_doctor():
    message = yaml.safe_load((ROOT / "copier.yml").read_text())["_message_after_update"]
    assert "git status" in message and "same key twice" in message and "uv run dev doctor" in message
