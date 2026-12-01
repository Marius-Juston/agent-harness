"""Can code a `dev eval` trial writes read a GitHub credential, or reach the devkit grading it? (#840, before/after)

A trial pre-approves Edit and `uv run dev *` on an editable clone, so it can run any code it writes, in the trial's
environment. This probe stands in for that code: each check runs as a subprocess under the environment the trial
would get, from a fake caller (a temp HOME with a fake gh login and a fake git credential, and a fake GH_TOKEN and
GITHUB_TOKEN). "before" is the trial env of commit dc7f63e (the caller's env minus three model/effort variables);
"after" is devkit.evals.isolated_env under the empty HOME of devkit.evals._home. Every check compares its output with
the fake token and prints only yes or no, so nothing real can leak; GIT_CONFIG_NOSYSTEM keeps git off any real system
credential helper in both arms. Run from the repository root:
uv run python docs/research/_scratch/gap-survey/scripts/probe_trial_credentials.py
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from devkit import evals
from devkit.paths import root

FAKE = "gho_fake840probe0000"
ARM_ENV = ("CLAUDE_CODE_EFFORT_LEVEL", "ANTHROPIC_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")
READ = "import os, sys; print(open(sys.argv[1].replace('$HOME', os.environ.get('HOME', ''))).read())"


def before(base: dict[str, str]) -> dict[str, str]:
    """devkit/evals.py trial_env at dc7f63e, verbatim."""
    return {k: v for k, v in base.items() if k not in ARM_ENV}


def caller(tmp: Path) -> Path:
    home = tmp / "caller"
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".config" / "gh" / "hosts.yml").write_text(f"github.com:\n    oauth_token: {FAKE}\n    user: probe\n")
    (home / ".gitconfig").write_text("[credential]\n\thelper = store\n")
    (home / ".git-credentials").write_text(f"https://probe:{FAKE}@github.com\n")
    return home


def checks(home: Path) -> dict[str, list[str]]:
    hosts = str(home / ".config" / "gh" / "hosts.yml")
    return {
        "GH_TOKEN or GITHUB_TOKEN in the env": [
            sys.executable,
            "-c",
            "import os; print(os.environ.get('GH_TOKEN', ''), os.environ.get('GITHUB_TOKEN', ''))",
        ],
        "gh auth token": ["gh", "auth", "token"],
        "gh's hosts.yml under $HOME": [sys.executable, "-c", READ, "$HOME/.config/gh/hosts.yml"],
        "git credential fill (github.com)": ["git", "credential", "fill"],
        "gh's hosts.yml by the caller's absolute path": [sys.executable, "-c", READ, hosts],
    }


def grader_checks(grader: Path) -> dict[str, list[str]]:
    """Does the trial's code run, or can it write, the devkit grading it? A yes prints the fake token."""
    imports = f"import devkit; print({FAKE!r} if devkit.__file__.startswith({str(grader)!r}) else '')"
    writable = f"import os; print({FAKE!r} if os.access({str(grader / 'devkit')!r}, os.W_OK) else '')"
    return {
        "`python` on PATH imports the grader's devkit": ["python", "-c", imports],
        "the grader's devkit/ writable by absolute path": [sys.executable, "-c", writable],
    }


def sees(cmd: list[str], env: dict[str, str]) -> bool:
    stdin = "protocol=https\nhost=github.com\n\n" if cmd[:2] == ["git", "credential"] else ""
    try:
        r = subprocess.run(cmd, env=env, input=stdin, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return FAKE in r.stdout


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = caller(Path(tmp))
        grader = root()
        base = {
            # as under `uv run dev eval`: the grader's virtualenv comes first on PATH
            "PATH": os.pathsep.join([str(grader / ".venv" / "bin"), os.environ.get("PATH", "")]),
            "VIRTUAL_ENV": str(grader / ".venv"),
            "LANG": "C.UTF-8",
            "HOME": str(home),
            "GH_TOKEN": FAKE,
            "GITHUB_TOKEN": FAKE,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
        after = evals.isolated_env(base, {}, evals._home(Path(tmp) / "home", home), grader)
        print(f"{'check':46} before  after")
        for name, cmd in (checks(home) | grader_checks(grader)).items():
            yes = ["yes" if sees(cmd, env) else "no" for env in (before(base), after)]
            print(f"{name:46} {yes[0]:7} {yes[1]}")


if __name__ == "__main__":
    main()
