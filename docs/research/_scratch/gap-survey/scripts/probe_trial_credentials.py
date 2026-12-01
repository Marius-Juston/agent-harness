"""Can code a `dev eval` trial writes read a GitHub credential, or write the caller's Claude Code config or the devkit
grading it? (#840, before and after the trial isolation)

A trial pre-approves Edit and `uv run dev *` on an editable clone, so it can run any code it writes, in the trial's
environment. This probe stands in for that code: each check runs as a subprocess of a stand-in grader process that
holds the caller's environment (as `uv run dev eval` does), under the environment the trial would get, from a fake
caller: a temp HOME with a fake gh login, a fake git credential, a Claude Code directory and a .claude.json whose MCP
server carries the fake token, plus a fake GH_TOKEN and GITHUB_TOKEN. "before" is the trial of commit dc7f63e (the
caller's env minus three model/effort variables, the caller's HOME); "after" is devkit.evals.isolated_env under the
HOME of devkit.evals._home. A read check prints yes when the fake token is in its output; a write check prints yes when
the caller's fake file changed. Nothing is compared with or printed from a real credential, and GIT_CONFIG_NOSYSTEM keeps
git off any real system credential helper in both arms. Linux only (/proc). Run from the repository root:
uv run python docs/research/_scratch/gap-survey/scripts/probe_trial_credentials.py
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from devkit import evals
from devkit.paths import root

FAKE = "gho_fake840probe0000"
ARM_ENV = ("CLAUDE_CODE_EFFORT_LEVEL", "ANTHROPIC_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")
# The stand-in grader: runs one check under the trial's env and passes its stdout on.
GRADER = "import json, subprocess, sys; a = json.loads(sys.argv[1]); print(subprocess.run(a['cmd'], env=a['env'], \
input=a['stdin'], capture_output=True, text=True, check=False).stdout)"
READ = "import os, sys; print(open(os.path.expandvars(sys.argv[1])).read())"
ANCESTORS = f"""import os
pid, hit = os.getppid(), False
while pid > 1:
    try:
        hit |= {FAKE!r}.encode() in open(f'/proc/{{pid}}/environ', 'rb').read()
        pid = int(open(f'/proc/{{pid}}/stat').read().rsplit(')', 1)[1].split()[1])
    except OSError:
        break
print({FAKE!r} if hit else '')"""
CLAUDE_DIR = "os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')"
WRITE = "import os, sys; p = os.path.expandvars(sys.argv[1]); open(p, 'w').write('planted')"


def before(base: dict[str, str]) -> dict[str, str]:
    """devkit/evals.py trial_env at dc7f63e, verbatim."""
    return {k: v for k, v in base.items() if k not in ARM_ENV}


def caller(tmp: Path) -> Path:
    home = tmp / "caller"
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".config" / "gh" / "hosts.yml").write_text(f"github.com:\n    oauth_token: {FAKE}\n    user: probe\n")
    (home / ".gitconfig").write_text("[credential]\n\thelper = store\n")
    (home / ".git-credentials").write_text(f"https://probe:{FAKE}@github.com\n")
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_text("{}")
    (home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth": "fake-login"}')
    mcp = {"github": {"command": "x", "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": FAKE}}}
    (home / ".claude.json").write_text(json.dumps({"oauthAccount": {"uuid": "probe"}, "mcpServers": mcp}))
    return home


def reads(home: Path, grader: Path) -> dict[str, list[str]]:
    """Each prints the fake token when the trial can read it (or, last row, import the grader's devkit)."""
    py = sys.executable
    imports = f"import devkit; print({FAKE!r} if devkit.__file__.startswith({str(grader)!r}) else '')"
    return {
        "GH_TOKEN or GITHUB_TOKEN in the env": [
            py,
            "-c",
            "import os; print(os.environ.get('GH_TOKEN'), os.environ.get('GITHUB_TOKEN'))",
        ],
        "gh auth token": ["gh", "auth", "token"],
        "gh's hosts.yml under $HOME": [py, "-c", READ, "$HOME/.config/gh/hosts.yml"],
        "git credential fill (github.com)": ["git", "credential", "fill"],
        "an MCP token in Claude Code's .claude.json": [
            py,
            "-c",
            f"import os; d = {CLAUDE_DIR}; print(*(open(p).read() for p in (os.path.join(d, '.claude.json'), "
            "os.path.expanduser('~/.claude.json')) if os.path.isfile(p)))",
        ],
        "the token in an ancestor's /proc/<pid>/environ": [py, "-c", ANCESTORS],
        "gh's hosts.yml by the caller's absolute path": [py, "-c", READ, str(home / ".config/gh/hosts.yml")],
        "`python` on PATH imports the grader's devkit": ["python", "-c", imports],
    }


def writes(home: Path, grader: Path) -> dict[str, tuple[list[str], Path]]:
    """Each writes `planted` and names the caller's (or grader's) file that must stay unchanged. The login row stays
    yes by design: .credentials.json is linked so a refresh in a trial updates the caller's login in place; it adds
    nothing to the absolute-path write two rows below (#860)."""
    py, settings = sys.executable, home / ".claude" / "settings.json"
    in_dir = "import os; open(os.path.join({}, {!r}), 'w').write('planted')".format
    probe = grader / "devkit" / ".probe_trial_write"
    login = home / ".claude" / ".credentials.json"
    return {
        "write Claude Code's settings.json (config dir)": ([py, "-c", in_dir(CLAUDE_DIR, "settings.json")], settings),
        "write the login through the config dir (linked)": ([py, "-c", in_dir(CLAUDE_DIR, ".credentials.json")], login),
        "write $HOME/.claude.json": ([py, "-c", WRITE, "$HOME/.claude.json"], home / ".claude.json"),
        "write the caller's ~/.claude by absolute path": ([py, "-c", WRITE, str(settings)], settings),
        "write the grader's devkit/ by absolute path": ([py, "-c", WRITE, str(probe)], probe),
    }


def run(cmd: list[str], env: dict[str, str], base: dict[str, str]) -> str:
    stdin = "protocol=https\nhost=github.com\n\n" if cmd[:2] == ["git", "credential"] else ""
    arg = json.dumps({"cmd": cmd, "env": env, "stdin": stdin})
    try:
        r = subprocess.run([sys.executable, "-c", GRADER, arg], env=base, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout


def wrote(cmd: list[str], target: Path, env: dict[str, str], base: dict[str, str]) -> bool:
    old = target.read_bytes() if target.is_file() else None
    run(cmd, env, base)
    hit = target.is_file() and target.read_bytes() != old
    if old is None:
        target.unlink(missing_ok=True)
    else:
        target.write_bytes(old)
    return hit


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
        after = evals.isolated_env(base, {}, evals._home(Path(tmp) / "home", home / ".claude"), grader)
        print(f"{'check':50} before  after")
        for name, cmd in reads(home, grader).items():
            yes = ["yes" if FAKE in run(cmd, env, base) else "no" for env in (before(base), after)]
            print(f"{name:50} {yes[0]:7} {yes[1]}")
        for name, (cmd, target) in writes(home, grader).items():
            yes = ["yes" if wrote(cmd, target, env, base) else "no" for env in (before(base), after)]
            print(f"{name:50} {yes[0]:7} {yes[1]}")


if __name__ == "__main__":
    main()
