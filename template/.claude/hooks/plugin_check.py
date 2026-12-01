#!/usr/bin/env python3
"""SessionStart hook of the project settings, not of a plugin (#705): one line when a plugin this project's settings
enable has no install Claude Code loads here. A marketplace plugin loads only in a project that holds an install record
for it, or from a user-scope install; one installed for another project leaves the session without the plugin's agents,
skills and hooks, and the plugin's own SessionStart brief cannot say so. `uv run dev setup` installs it. Reads
installed_plugins.json only, prints nothing when every enabled plugin is installed, and never fails the session.
Runs on the host's python3 (3.10+), like the plugin's hooks."""

import contextlib
import json
import os
import subprocess
from pathlib import Path

FIX = "uv run dev setup, then /reload-plugins"


def _object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def enabled(project: Path) -> list[str]:
    """The plugins the project's settings enable, settings.local.json overriding settings.json."""
    on: dict = {}
    for name in ("settings.json", "settings.local.json"):
        plugins = _object(project / ".claude" / name).get("enabledPlugins")
        if isinstance(plugins, dict):
            on.update(plugins)
    return sorted(k for k, v in on.items() if v is True)


def checkouts(project: Path) -> set[str]:
    """The paths an install record may name to load here: the project and every checkout of its repository (the main
    one and each worktree; a record naming a worktree loads in the main checkout until that worktree is removed)."""
    out = {str(project), str(project.resolve())}
    try:
        listing = subprocess.run(
            ["git", "-C", str(project), "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        listing = ""
    return out | {line.removeprefix("worktree ") for line in listing.splitlines() if line.startswith("worktree ")}


def missing(installed: dict, on: list[str], here: set[str]) -> list[str]:
    """The plugins of `on` with neither a user-scope install in `installed` nor one recorded for a path of `here`.
    Pure: main() reads the settings (enabled) and the worktree list (checkouts)."""
    records = installed.get("plugins")
    records = records if isinstance(records, dict) else {}

    def loads(record: object) -> bool:
        if not isinstance(record, dict):
            return False
        return record.get("scope") == "user" or (isinstance(path := record.get("projectPath"), str) and path in here)

    def installed_here(plugin: str) -> bool:
        listed = records.get(plugin)
        return isinstance(listed, list) and any(map(loads, listed))

    return [p for p in on if not installed_here(p)]


def main() -> None:
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if not (on := enabled(project)):
        return  # nothing to check: no worktree listing
    if not (absent := missing(_object(config / "plugins" / "installed_plugins.json"), on, checkouts(project))):
        return
    line = (
        f"{', '.join(absent)} enabled in this project's settings but not installed for this project, so this session "
        f"runs without its agents, skills and hooks  ->  {FIX}"
    )
    context = {"hookEventName": "SessionStart", "additionalContext": line}
    print(json.dumps({"systemMessage": line, "hookSpecificOutput": context}))


if __name__ == "__main__":
    with contextlib.suppress(Exception):  # a broken check must never break the session
        main()
