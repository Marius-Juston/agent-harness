"""The gate's Semgrep stage (#952): the semgrep step of [tool.devkit] local_ci, run by `dev check` on what the branch
changed, so a finding fails the worker's gate instead of integrate's `--local-ci` run after review.

- The step is read, never restated: its rules commit, engine pin, `--config` directories and flags are the stage's.
  A project whose local_ci has no semgrep step runs none here either (local-ci would skip it too).
- Targets: the files changed since the merge base, passed as anchored `--include` globs on a scan of `.`, so
  .semgrepignore and semgrep's default ignores (tests/, ...) apply as in local-ci's whole-tree scan. Explicit file
  targets would bypass those ignores. With no merge base, or when the step or .semgrepignore changed, the whole tree.
- The rules tarball is fetched once per commit into the machine's state dir, under a directory named `semgrep-rules`
  as local-ci's is, so a rule id reads the same in both after the path prefix. Never committed (its licence allows
  internal use only: docs/research/free-security-scanning.md section 2.1).
- A pass is cached by the scanned files' contents and the step, so an unchanged tree costs no semgrep run.
- Under GitHub Actions the stage is skipped with a warning: the CI job runs the step itself over the whole tree.
"""

import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from devkit import config, netsafe
from devkit.paths import git, root, state_dir
from devkit.ran import Ran

NAME = "semgrep (local_ci's step)"
RULES_URL = re.compile(r"https://codeload\.github\.com/semgrep/semgrep-rules/tar\.gz/([0-9a-f]{40})\b")
RULES_DIR = "semgrep-rules"  # local-ci's "$RUNNER_TEMP/semgrep-rules": rule ids carry this name before the rule's own
RULES_VAR = re.compile(r"^\$(?:rules\b|\{rules\})")
GLOB_SPECIAL = re.compile(r"([\\*?\[\]])|( )$")  # gitignore-style glob syntax, and a trailing space
MAX_INCLUDES = 400  # more changed files than this: scan the whole tree rather than build a huge command line
TARBALL_CAP = 64_000_000
TIMEOUT_S = 900
UA = "devkit-gate (semgrep rules fetch)"


@dataclass(frozen=True)
class Spec:
    """A local_ci semgrep step: the rules tarball's URL and commit, and its scan command with `$rules` unexpanded."""

    url: str
    commit: str
    argv: tuple[str, ...]  # "uvx", "semgrep@<v>", "scan", ...; the trailing "." target removed


def step_text(local_ci: dict[str, list[list[str]]]) -> str | None:
    """The first local_ci argument that runs `semgrep ... scan`, or None (no semgrep step)."""
    for argvs in local_ci.values():
        for argv in argvs:
            for arg in argv:
                if re.search(r"\bsemgrep@\S+\s+scan\b", arg) or re.search(r"\bsemgrep\s+scan\b", arg):
                    return arg
    return None


def parse_step(text: str) -> Spec:
    """The step's Spec; ValueError naming what is missing when it is not the template's shape (a rules URL pinned to
    a commit, then `uvx semgrep@<version> scan ... .` on one logical line)."""
    url = RULES_URL.search(text)
    if not url:
        raise ValueError("no semgrep-rules tarball pinned to a 40-hex commit")
    joined = re.sub(r"\\\n", " ", text)
    line = next((ln for ln in joined.splitlines() if re.search(r"\bsemgrep@\S+\s+scan\b", ln)), None)
    if line is None:
        raise ValueError("no `uvx semgrep@<version> scan` command")
    try:
        argv = shlex.split(line, comments=True)
    except ValueError as exc:
        raise ValueError(f"the scan command does not parse: {exc}") from None
    if argv[:1] != ["uvx"] or not re.fullmatch(r"semgrep@[\w.+-]+", argv[1] if len(argv) > 1 else ""):
        raise ValueError("the scan command must start `uvx semgrep@<version>`")
    if argv[-1] != ".":
        raise ValueError("the scan command must end with the target `.` (the whole tree)")
    if bad := [a for a in argv if "$" in a and not RULES_VAR.match(a)]:
        raise ValueError(f"the scan command uses a variable other than $rules: {bad[0]}")
    return Spec(url.group(0), url.group(1), tuple(argv[:-1]))


def scan_argv(spec: Spec, rules: Path, includes: list[str] | None) -> list[str]:
    """The command to run: the step's, `$rules` as `rules`, JSON out, and each include as an anchored glob."""
    out = [RULES_VAR.sub(lambda _: str(rules), a) for a in spec.argv]
    out.append("--json")
    for path in includes or []:
        out += ["--include", "/" + GLOB_SPECIAL.sub(lambda m: "\\" + (m.group(1) or m.group(2)), path)]
    return [*out, "."]


def rule_id(check_id: str) -> str:
    """A finding's rule id without the rules directory's path (`bash.lang.correctness.<rule>`), as local-ci's report
    ends."""
    marker = f".{RULES_DIR}."
    return check_id.rsplit(marker, 1)[1] if marker in check_id else check_id


def findings(report: dict) -> list[str]:
    """`path:line: rule id: message` per result of a `semgrep --json` report."""
    out = []
    for r in report.get("results", []):
        message = " ".join(str(r.get("extra", {}).get("message", "")).split())
        if len(message) > 160:
            message = message[:157] + "..."
        out.append(
            f"{r.get('path')}:{r.get('start', {}).get('line', '?')}: {rule_id(str(r.get('check_id')))}: {message}"
        )
    return out


def rules_dir(spec: Spec, fetch=netsafe.http_get_bytes) -> Path:
    """The step's rules, unpacked once per commit and set of top directories its configs name (only those) into the
    state dir: a step that names another directory at the same commit gets a copy of its own. RuntimeError when they
    cannot be fetched."""
    configs = [PurePosixPath(RULES_VAR.sub("", a).lstrip("/")).parts for a in spec.argv if RULES_VAR.match(a)]
    tops = None if () in configs else {parts[0] for parts in configs}  # `$rules` itself: every directory
    dirs = hashlib.sha256(json.dumps(sorted(tops) if tops is not None else None).encode()).hexdigest()[:16]
    final = state_dir("semgrep", spec.commit, dirs) / RULES_DIR
    if final.is_dir():
        return final
    status, _, body = fetch(spec.url, ua=UA, timeout=120, cap=TARBALL_CAP)
    if status != 200:
        raise RuntimeError(f"semgrep rules not fetched from {spec.url}: {body.decode(errors='replace') or status}")
    tmp = Path(tempfile.mkdtemp(prefix="rules-", dir=final.parent))
    try:
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            members = []
            for m in tar.getmembers():
                parts = PurePosixPath(m.name).parts[1:]  # --strip-components=1
                if parts and (tops is None or parts[0] in tops):
                    m.name = str(PurePosixPath(*parts))
                    members.append(m)
            tar.extractall(tmp, members=members, filter="data")
        tmp.rename(final)
    except (tarfile.TarError, OSError) as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        if not final.is_dir():  # a parallel gate's rename won the race: use its copy
            raise RuntimeError(f"semgrep rules from {spec.url} not unpacked: {exc}") from None
    return final


def changed(base: str, cwd: Path) -> list[str] | None:
    """Paths changed since `base`, deleted ones too (NUL-separated, so any file name survives); None when git cannot
    diff against it."""
    try:
        out = git("diff", "--name-only", "--no-renames", "-z", base, cwd=cwd)
    except RuntimeError:
        return None
    return sorted(p for p in out.split("\0") if p)


def _base_step(base: str, cwd: Path) -> str | None:
    try:
        data = tomllib.loads(git("show", f"{base}:pyproject.toml", cwd=cwd, check=False))
    except tomllib.TOMLDecodeError:
        return None
    return step_text(data.get("tool", {}).get("devkit", {}).get("local_ci", {}))


def targets(text: str, base: str | None, cwd: Path) -> list[str] | None:
    """The changed files to scan, or None for the whole tree."""
    if base is None or _base_step(base, cwd) != text:
        return None
    files = changed(base, cwd)
    if files is None or ".semgrepignore" in files or len(files) > MAX_INCLUDES:
        return None
    return [p for p in files if (cwd / p).is_file()]


def cache_key(spec: Spec, files: list[str] | None, cwd: Path) -> str:
    """Hash of the step and of every file the scan reads (all tracked files for a whole-tree scan)."""
    listed = files if files is not None else git("ls-files", "-z", cwd=cwd).split("\0")
    h = hashlib.sha256(json.dumps([spec.url, spec.argv, files is None]).encode())
    for rel in sorted({*filter(None, listed), ".semgrepignore"}):
        path = cwd / rel
        h.update(rel.encode() + b"\0" + (path.read_bytes() if path.is_file() else b"-") + b"\0")
    return h.hexdigest()


def run_scan(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT_S, check=False)


def check_semgrep(
    base: str | None,
    cwd: Path | None = None,
    rules: Callable[[Spec], Path] = rules_dir,
    scan: Callable[[list[str], Path], subprocess.CompletedProcess] = run_scan,
) -> Ran:
    """The stage; `rules` and `scan` are the rules fetch and the semgrep run (tests pass fakes)."""
    ran = Ran(NAME, allow_empty=True)
    cwd = cwd or root()
    text = step_text(config.get().local_ci)
    if text is None:
        ran.notes.append("local_ci has no semgrep step: nothing to run")
        return ran
    if os.environ.get("GITHUB_ACTIONS"):
        ran.warnings.append("not run under GitHub Actions: the CI job's own semgrep step scans the whole tree")
        return ran
    try:
        spec = parse_step(text)
    except ValueError as exc:
        ran.problems.append(f"local_ci's semgrep step cannot be read ({exc}): fix the step, or remove it from both")
        return ran
    files = targets(text, base, cwd)
    if files == []:
        ran.notes.append("no changed file to scan since the merge base")
        return ran
    key = cache_key(spec, files, cwd)
    record = state_dir("semgrep", "passes") / key
    scope = "the whole tree" if files is None else f"{len(files)} changed file(s)"
    if record.exists():
        ran.checked = int(record.read_text() or 0)
        ran.notes.append(f"cached pass for {scope}")
        return ran
    try:
        rules_path = rules(spec)
    except RuntimeError as exc:
        ran.problems.append(f"{exc}: `dev integrate --local-ci` would fail the same way")
        return ran
    argv = scan_argv(spec, rules_path, files)
    if (uvx := shutil.which("uvx")) is None:
        ran.problems.append("uvx not found: local_ci's semgrep step needs it too (install uv)")
        return ran
    try:
        out = scan([uvx, *argv[1:]], cwd)
    except subprocess.TimeoutExpired:
        ran.problems.append(f"semgrep did not finish in {TIMEOUT_S} s")
        return ran
    try:
        report = json.loads(out.stdout)
    except json.JSONDecodeError:
        report = None
    if out.returncode not in (0, 1) or not isinstance(report, dict):
        tail = (out.stderr or out.stdout).strip().splitlines()[-5:]
        ran.problems.append(f"semgrep exited {out.returncode}: " + " | ".join(tail))
        return ran
    ran.checked = len(report.get("paths", {}).get("scanned", []))
    ran.notes.append(f"scanned {scope}")
    if found := findings(report):
        ran.problems += found
        ran.problems.append(
            "integrate's --local-ci runs these same rules: fix each, or add `# nosemgrep: <rule-id>` with the reason"
        )
    elif out.returncode == 0:
        record.write_text(str(ran.checked))
    else:
        ran.problems.append("semgrep exited 1 with no finding: " + " | ".join(out.stderr.strip().splitlines()[-5:]))
    return ran
