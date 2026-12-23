"""The gate: `uv run dev check` is the one verification entry point (CI runs the same command).

- One gate per machine at a time (a lock in the shared git dir), so parallel agents queue instead of thrashing memory;
  integrate's gate goes ahead of the queued worker gates.
- A pass is cached by tree_key: re-gating an unchanged clean tree is free; a dirty tree is never cached. The pass
  also records the test selection (collected while the stages run), so a conftest that narrows collection by branch
  cannot lend its pass to another.
- No stage reads the board (`dev board lint` does), and the one gh read a stage makes is bounded by gh_timeout_s.
  recorded_pass is the one test of a recorded pass, for this cache and for `dev pr` alike.
- The first line names the worktree, interpreter and devkit the gate runs; a devkit from elsewhere is a warning.
- Each stage prints one line with its wall time; a failing stage prints at most FAIL_LINES of its output and saves the rest in a log of
  its own: worktrees share the state dir, so nothing a run writes there is named by stage and time alone. A failing
  test stage's lines start with the end of each failed test's traceback (#753), since its output ends in summaries.
- A pytest run that passed nothing fails (nothing collected, everything skipped or deselected): it is not a pass.
- The [tests] floors of ratchets.toml hold the run to a passed-test count and a line coverage; diff coverage is
  printed, never gated (docs/research/test-floors-and-coverage.md).
- The [types] max_diagnostics of ratchets.toml caps ty's diagnostics count and only goes down; without it the ty
  stage only reports the count.
- Each gate's test run appends per-test outcome and duration to a bounded history in the machine's state dir (CI
  uploads it as the test-history artifact), so an audit can find flaky and slow tests across runs; the gate adds its
  stages' seconds to that record and prints the 10 slowest tests after the test stage (#521).
- A gate ends when its launcher has ended or HEAD has moved since it started (devkit/leash.py, #961).
- At most gate_slots gates run at once: this machine's `dev gate-slots` override, else [tool.devkit] (#523).
"""

import argparse
import contextlib
import fcntl
import functools
import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Generator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO
from xml.etree import ElementTree

import devkit
from devkit import arch, checks, config, docs, leash, rules, semgrep, weaken
from devkit.paths import git, root, state_dir
from devkit.ran import Ran

FAIL_LINES = 40


def free_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1048576
    except OSError:
        pass
    return 8.0


def running_gates() -> int:
    """Gates holding a slot of this machine's gate lock now (a gate counts itself), at least 1."""
    return max(1, len(holders(state_dir() / "gate.lock")))


def workers(slots: int | None = None, cores: int | None = None, gb: float | None = None) -> int:
    """pytest-xdist workers: half the cores shared among `slots` gates (#461), by default the gates running now
    (#683: dividing by every configured slot left a lone gate 2 workers on a 16-core machine with 3 slots); a gate
    that starts later takes cores//2//k as the k-th running. Started one after another they sum within the cores up
    to 3 slots; above that, on 16-32 cores with up to 8 slots, up to 1.35x until the earlier gates end (accepted).
    At most one per 2 GB free (already net of the gates running now, so not divided); at least 1, at most 16."""
    slots = running_gates() if slots is None else slots
    cores = (os.cpu_count() or 2) if cores is None else cores
    gb = free_gb() if gb is None else gb
    return max(1, min(cores // 2 // slots, int(gb // 2), 16))


# pytest's final line, e.g. "== 3 passed, 1 skipped in 0.52s ==" or "3 passed in 65.1s (0:01:05)" under -q.
SUMMARY = re.compile(r"^=*\s*(?:\d+ \w+|no tests ran).* in [\d.]+s(?: \([^)]*\))?\s*=*$")


def passed_count(stdout: str, junit: Path) -> int:
    """Tests that passed, by both pytest's final summary line and the JUnit report; the smaller wins, and anything
    unreadable counts 0 (which fails). Text elsewhere in the output (a header saying "7 passed") never counts."""
    summary = [line for line in stdout.splitlines() if SUMMARY.match(line.strip())]
    by_line = re.search(r"(\d+) passed", summary[-1]) if summary else None
    try:
        cases = ElementTree.parse(junit).getroot().iter("testcase")  # noqa: S314 - the gate's own pytest wrote it
        by_junit = sum(1 for c in cases if not any(x.tag in ("skipped", "failure", "error") for x in c))
    except (OSError, ElementTree.ParseError):
        by_junit = 0
    return min(int(by_line.group(1)) if by_line else 0, by_junit)


HISTORY_FILE = "test-history.jsonl"  # in state_dir(): machine-local, shared by worktrees, never committed
HISTORY_RUNS = 50  # runs kept: a test failing 1 run in 20 shows up within 50 runs with ~92% chance (1 - 0.95**50)
HISTORY_CLOCK = time.time
OUTCOMES = (("error", "error"), ("failure", "failed"), ("skipped", "skipped"))  # JUnit tag inside a testcase -> outcome


def junit_tests(junit: Path) -> dict[str, list] | None:
    """Per test id of a JUnit report, [outcome, seconds]; None when the report is unreadable."""
    try:
        cases = list(ElementTree.parse(junit).getroot().iter("testcase"))  # noqa: S314 - the gate's own pytest wrote it
    except (OSError, ElementTree.ParseError):
        return None
    tests = {}
    for case in cases:
        tags = {x.tag for x in case}
        outcome = next((o for tag, o in OUTCOMES if tag in tags), "passed")
        try:
            seconds = round(float(case.get("time", 0)), 3)
        except ValueError:
            seconds = 0.0
        tests[f"{case.get('classname', '')}::{case.get('name', '')}".lstrip(":")] = [outcome, seconds]
    return tests


TRACEBACK_LINES = 20  # of one failed test's traceback, at most its last this many: the exception and where it rose


def failed_tracebacks(junit: Path, budget: int) -> list[str]:
    """The end of each failed or errored test's traceback in a JUnit report, in at most `budget` lines (shared among
    the failures). A failing stage keeps only its output's last lines, which pytest fills with the warnings summary
    and the coverage report: integrate's log of a flaky failure held neither the exception nor its test (#753)."""
    try:
        cases = ElementTree.parse(junit).getroot().iter("testcase")  # noqa: S314 - the gate's own pytest wrote it
        bad = [(c, x) for c in cases for x in c if x.tag in ("failure", "error")]
    except (OSError, ElementTree.ParseError):
        return []
    each = max(3, min(TRACEBACK_LINES, budget // max(len(bad), 1) - 1))
    out: list[str] = []
    for case, x in bad:
        lines = (x.text or x.get("message") or "").rstrip().splitlines()[-each:]
        block = [f"{case.get('classname', '')}::{case.get('name', '')} ({x.tag}), its traceback's end:".lstrip(":")]
        if len(out) + len(block) + len(lines) > budget:
            break
        out += block + [f"  {line}" for line in lines]
    return out


def record_history(junit: Path, history: Path, at: int, keep: int = HISTORY_RUNS) -> None:
    """Append one run (`at`, and per test id its outcome and seconds) from a JUnit report to a JSON-lines history,
    keeping the last `keep` runs. An unreadable report records nothing: the history is evidence, never a gate."""
    if (tests := junit_tests(junit)) is not None:
        append_run(history, {"at": at, "tests": tests}, keep)


def append_run(history: Path, run: dict, keep: int = HISTORY_RUNS) -> None:
    """Append `run` ({"at", "tests"} and, from the gate, "stages": seconds per stage) to the history, keeping the last
    `keep` runs."""
    history.parent.mkdir(parents=True, exist_ok=True)
    # Every worktree's gate shares this file: read, trim and replace it under a lock, or two gates finishing at once
    # lose a run or mix theirs (#463).
    with open(history.with_name(history.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        lines = history.read_text().splitlines() if history.exists() else []
        lines = [*lines, json.dumps(run, separators=(",", ":"))][-keep:]
        write_atomic(history, "\n".join(lines) + "\n")


SLOWEST = 10  # tests the gate lists after its test stage
STAGE_CLOCK = time.monotonic  # times each stage (injectable for tests)


def stage_line(ran: Ran, seconds: float) -> str:
    """The stage's line with its wall time as a column after the state: `ok      1.5s ruff lint: ...`."""
    line = ran.line()
    return f"{line[:5]}{seconds:6.1f}s {line[5:]}"


def slowest(tests: dict[str, list], n: int = SLOWEST) -> list[str]:
    """A header and the `n` slowest tests, slowest first (at most n + 1 lines; none for no tests). The header is not
    indented, so a failed stage's problem block (fixloop.failing_lines) ends before it."""
    if not tests:
        return []
    top = sorted(tests.items(), key=lambda kv: -kv[1][1])[:n]
    return [f"slowest {len(top)} of {len(tests)} tests:", *(f"  {s:7.2f}s {name}" for name, (_, s) in top)]


@dataclass
class PytestRan(Ran):
    """A pytest stage's result, with per test id [outcome, seconds] from its JUnit report (None: unreadable)."""

    tests: dict[str, list] | None = None


def write_atomic(path: Path, text: str) -> None:
    """Replace `path` with `text` through a temporary file of a unique name beside it: a reader sees the old or the
    new content, never a part, and two writers never share the temporary file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def save_log(name: str, text: str) -> Path:
    """A failing stage's full output, in a file no other run shares (O_EXCL, pid and a random suffix): two gates
    failing in the same second each point at their own log (#463)."""
    prefix = f"{name}-{int(time.time())}-{os.getpid()}-"
    fd, path = tempfile.mkstemp(dir=state_dir("logs"), prefix=prefix, suffix=".log")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    return Path(path)


def _run(
    name: str,
    cmd: list[str],
    allow_empty: bool = False,
    cwd: Path | None = None,
    checked: int | None = None,
    env: dict[str, str] | None = None,
    history: Path | None = None,
) -> Ran:
    ran = PytestRan(name, allow_empty=allow_empty) if "pytest" in cmd else Ran(name, allow_empty=allow_empty)
    tracebacks: list[str] = []
    with tempfile.TemporaryDirectory(prefix="gate-junit-") as tmp:
        junit = Path(tmp) / "junit.xml"
        full = [*cmd, f"--junitxml={junit}"] if "pytest" in cmd else cmd
        out = subprocess.run(full, cwd=cwd or root(), capture_output=True, text=True, check=False, env=env)
        # count what ran; an unreadable summary counts 0, which fails (never a silent pass)
        if isinstance(ran, PytestRan):
            ran.checked = passed_count(out.stdout, junit)
            ran.tests = junit_tests(junit)
            if history is not None and ran.tests is not None:
                append_run(history, {"at": int(HISTORY_CLOCK()), "tests": ran.tests})
            if out.returncode != 0:
                tracebacks = failed_tracebacks(junit, FAIL_LINES - 11)
        else:
            ran.checked = len(checks.tracked("*.py")) if checked is None else checked
    text = (out.stdout + out.stderr).strip()
    if out.returncode == 5 and "pytest" in cmd:
        ran.problems.append("pytest collected no tests (exit 5): a gate that ran nothing does not pass")
    elif out.returncode == 0 and "pytest" in cmd and not ran.checked:
        ran.problems.append(f"pytest exited 0 with 0 passed (all skipped or deselected?): {text.splitlines()[-1:]}")
    elif out.returncode != 0:
        log = save_log(name.split()[0], text)
        lines = text.splitlines()
        if len(lines) <= FAIL_LINES:
            ran.problems += lines
        else:  # the failed tests' tracebacks, the output's end and the full log's path: FAIL_LINES lines, all printed
            ran.problems += [*tracebacks, *lines[-(FAIL_LINES - 1 - len(tracebacks)) :], f"(full output: {log})"]
    return ran


TEST_FLOOR_SLACK = 0.95  # suggested min_tests: this share of the passed count (one dropped test file still fails)
TEST_FLOOR_STALE = 0.90  # suggest it once the floor is below this share (the gap keeps the notice from nagging)
COVERAGE_SLACK = 2  # suggest raising min_coverage once the measured line % is this many points above it


def floor_problems(passed: int, percent: float | None, floors: dict) -> tuple[list[str], list[str]]:
    """(problems, notes) of the [tests] floors: below a floor fails; a floor the suite has outgrown gets a notice."""
    where = config.get().ratchets
    problems: list[str] = []
    notes: list[str] = []
    if (floor := floors.get("min_tests")) is not None:
        if passed < floor:
            problems.append(
                f"{passed} tests passed, below the floor min_tests = {floor} ({where}): did a test file drop out?"
            )
        elif floor < passed * TEST_FLOOR_STALE:
            notes.append(f"raise min_tests to {int(passed * TEST_FLOOR_SLACK)} ({passed} passed)")
    if (floor := floors.get("min_coverage")) is not None:
        if percent is None:
            problems.append(f"no coverage data, but {where} sets min_coverage = {floor}")
        elif percent < floor:
            problems.append(f"line coverage {percent:.1f}% is below the floor min_coverage = {floor} ({where})")
        elif percent >= floor + COVERAGE_SLACK:
            notes.append(f"raise min_coverage to {int(percent)} ({percent:.1f}% measured)")
    return problems, notes


def _ranges(lines: list[int]) -> str:
    """[3, 4, 5, 9] -> "3-5,9"."""
    spans: list[list[int]] = []
    for n in sorted(lines):
        if spans and n == spans[-1][1] + 1:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)


def diff_coverage(xml: Path, base: str, cwd: Path | None = None, shown: int = 10) -> list[str]:
    """Report-only diff coverage (diff-cover): the share of this change's executable lines that a test ran, and
    where the uncovered ones are. Never a problem: a hard per-change gate buys tests written for the number."""
    binary = tool("diff-cover")
    if binary is None:
        return ["diff coverage: diff-cover not found (run `uv sync`)"]
    report = xml.parent / "diff-cover.json"
    cmd = [binary, str(xml), f"--compare-branch={base}", "--include-untracked", "-q", f"--format=json:{report}"]
    out = subprocess.run(cmd, cwd=cwd or root(), capture_output=True, text=True, check=False)
    try:
        data = json.loads(report.read_text())
    except (OSError, ValueError):
        return [f"diff coverage: not measured {(out.stderr or out.stdout).strip().splitlines()[-1:]}"]
    if not data.get("total_num_lines"):
        return ["diff coverage (report-only): no changed executable lines"]
    uncovered = [f"{f}:{_ranges(s['violation_lines'])}" for f, s in data["src_stats"].items() if s["violation_lines"]]
    line = f"diff coverage (report-only): {data['total_percent_covered']}% of {data['total_num_lines']} changed lines"
    more = f" (+{len(uncovered) - shown} files)" if len(uncovered) > shown else ""
    return [line + (f"; uncovered: {' '.join(uncovered[:shown])}{more}" if uncovered else "")]


def tests_stage(
    cmd: list[str], floors: dict, base: str | None, cwd: Path | None = None, history: Path | None = None
) -> Ran:
    """The test run, held to the [tests] floors of ratchets.toml. A min_coverage floor turns on coverage (pytest-cov,
    data and reports in a temporary directory) and the report-only diff coverage against `base`. With `history`, the
    run's per-test outcomes and durations are appended to it (record_history)."""
    with tempfile.TemporaryDirectory(prefix="gate-cov-") as tmp:
        report, xml = Path(tmp) / "coverage.json", Path(tmp) / "coverage.xml"
        percent = None
        if "min_coverage" in floors:
            cov = ["--cov", "--cov-report=", f"--cov-report=json:{report}", f"--cov-report=xml:{xml}"]
            env = os.environ | {"COVERAGE_FILE": str(Path(tmp) / ".coverage")}
            ran = _run("tests", [*cmd, *cov], cwd=cwd, env=env, history=history)
            with contextlib.suppress(OSError, ValueError, KeyError):
                percent = json.loads(report.read_text())["totals"]["percent_covered"]
        else:
            ran = _run("tests", cmd, cwd=cwd, history=history)
        if ran.problems:  # the run itself failed: its output says why, a floor message would only add noise
            return ran
        problems, ran.notes = floor_problems(ran.checked, percent, floors)
        ran.problems += problems
        if percent is not None:
            ran.notes.insert(0, f"line coverage: {percent:.1f}% (floor {floors['min_coverage']})")
            if base and xml.exists():
                ran.notes += diff_coverage(xml, base, cwd)
    return ran


def tool(name: str) -> str | None:
    """A tool's binary: the project venv's (next to this interpreter, so `uv sync` pins it), else $UV for uv, else PATH."""
    venv = Path(sys.executable).parent / name
    if venv.is_file() and os.access(venv, os.X_OK):
        return str(venv)
    return (os.environ.get("UV") if name == "uv" else None) or shutil.which(name)


def _tool_stage(name: str, binary: str, args: list[str], cwd: Path | None, checked: int) -> Ran:
    """Run a tool stage. A tool that is not installed is skipped with a notice locally, but fails in CI, where
    `uv sync --locked` must have installed it (a skipped check never passes silently where it counts)."""
    path = tool(binary)
    if path is None:
        ran = Ran(name, allow_empty=True)
        notice = f"{binary} not found (run `uv sync`); {name} skipped"
        (ran.problems if os.environ.get("CI") else ran.warnings).append(notice)
        return ran
    return _run(name, [path, *args], cwd=cwd, checked=checked)


def _workflow_files(cwd: Path | None) -> list[str]:
    base = cwd or root()
    return sorted(str(p.relative_to(base)) for p in (base / ".github/workflows").glob("*.y*ml"))


def lock_check(cwd: Path | None = None) -> Ran:
    """uv.lock matches pyproject.toml. Offline: a current lock needs no network, and a stale one fails either way."""
    return _tool_stage("uv lock --check", "uv", ["lock", "--check", "--offline"], cwd, checked=1)


def actionlint(cwd: Path | None = None) -> Ran:
    """Workflow syntax, expressions and job graph. shellcheck and pyflakes integrations are off so the result does not
    depend on what else the machine has installed (CI runners ship shellcheck, laptops may not)."""
    files = _workflow_files(cwd)
    return _tool_stage("actionlint", "actionlint", ["-shellcheck=", "-pyflakes=", *files], cwd, checked=len(files))


def zizmor(cwd: Path | None = None) -> Ran:
    """Workflow security audits (unpinned actions, credential persistence, excessive permissions, injection).
    Offline, so the result is deterministic and needs no token."""
    files = _workflow_files(cwd)
    args = ["--offline", "--no-progress", "--format", "plain", *files]
    return _tool_stage("zizmor", "zizmor", args, cwd, checked=len(files))


TYPE_KEY = "types.max_diagnostics"  # the [[raise]] key that loosens the ty budget
TYPE_SHOWN = 10  # diagnostics listed when the count is over the budget
# Rules whose result depends on which packages (extras, optional tools) the environment has installed: kept out of the
# budgeted count, so the count is the same in every venv of one tree, and only reported.
TYPE_ENV_RULES = frozenset({"import-not-found", "missing-module-member", "possibly-missing-submodule"})


def type_budget(text: str) -> int | None:
    """[types] max_diagnostics of a ratchets.toml: the most ty diagnostics the gate allows, or None (no ratchet).
    ValueError if bad."""
    types = tomllib.loads(text).get("types", {})
    for key in types:
        if key != "max_diagnostics":
            raise ValueError(f"[types] {key}: unknown key; known: ['max_diagnostics']")
    budget = types.get("max_diagnostics")
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, int) or budget < 0):
        raise ValueError(f"[types] max_diagnostics = {budget!r}: expected an integer from 0")
    return budget


def type_problems(count: int, budget: int) -> tuple[list[str], list[str]]:
    """(problems, notes) of the ty budget: above it fails; below it, a notice to lower it (the ratchet only tightens)."""
    where = config.get().ratchets
    if count > budget:
        return [f"{count} ty diagnostics, above the budget max_diagnostics = {budget} ({where}): fix the new ones"], []
    if count < budget:
        return [], [f"lower max_diagnostics to {count} ({count} ty diagnostics, budget {budget})"]
    return [], []


def type_raises(cur: str, old: str) -> list[str]:
    """The ty budget only tightens: one above main's, or removed, needs a [[raise]] new since main on TYPE_KEY whose
    `to` covers it. The ratchets stage checks that every new [[raise]] is approved by the repository owner."""
    before = type_budget(old) if old else None
    if before is None:
        return []
    value = type_budget(cur)
    if value is not None and value <= before:
        return []
    known = {(r.get("key"), r.get("to")) for r in tomllib.loads(old).get("raise", [])}
    tos = [
        r.get("to")
        for r in tomllib.loads(cur).get("raise", [])
        if r.get("key") == TYPE_KEY and (r.get("key"), r.get("to")) not in known and isinstance(r.get("to"), int)
    ]
    if value is None:
        return [] if tos else [f"ratchets.toml: {TYPE_KEY} removed (was {before}) without an owner-approved [[raise]]"]
    if not tos:
        return [f"ratchets.toml: {TYPE_KEY} raised {before} -> {value} without an owner-approved [[raise]]"]
    if value > max(tos):
        return [f"ratchets.toml: {TYPE_KEY} raised to {value}, above its [[raise]] to = {max(tos)}"]
    return []


def type_check(base: str | None, cwd: Path | None = None) -> Ran:
    """ty's diagnostics held to [types] max_diagnostics of ratchets.toml, a ceiling that only goes down (type_raises
    against main). Without one the stage only reports the count (and is off when ty is not installed), so a project
    turns the ratchet on by setting the budget to that count. ty reads its own [tool.ty] config for what to check."""
    ran = Ran("ty (type diagnostics)", allow_empty=True)
    where = config.get().ratchets
    try:
        text = ((cwd or root()) / where).read_text()
    except OSError:
        text = ""
    try:
        budget = type_budget(text)
    except ValueError as e:  # TOMLDecodeError is a ValueError
        ran.problems.append(f"{where}: {e}")
        return ran
    if base:  # a main without a readable ratchets.toml has no budget to compare with
        with contextlib.suppress(RuntimeError, ValueError):
            ran.problems += type_raises(text, git("show", f"{base}:{where}"))
    binary = tool("ty")
    if binary is None:
        if budget is None:
            ran.notes.append("off: ty not installed and no [types] max_diagnostics")
        else:
            notice = "ty not found (run `uv sync`); ty skipped"
            (ran.problems if os.environ.get("CI") else ran.warnings).append(notice)
        return ran
    # --exit-zero: diagnostics are counted, not judged by ty's exit code; a bad config or a crash still exits 2/101
    cmd = [binary, "check", "--output-format", "gitlab", "--exit-zero", "--no-progress", "--python", sys.prefix]
    out = subprocess.run(cmd, cwd=cwd or root(), capture_output=True, text=True, check=False)
    try:
        found = json.loads(out.stdout)
    except ValueError:
        found = None
    if out.returncode != 0 or not isinstance(found, list):
        ran.problems += (out.stdout + out.stderr).strip().splitlines()[-FAIL_LINES:] or [f"ty exited {out.returncode}"]
        return ran
    ran.checked = len(checks.tracked("*.py")) if cwd is None else len(list(cwd.rglob("*.py")))
    env = [d for d in found if d.get("check_name") in TYPE_ENV_RULES]
    found = [d for d in found if d.get("check_name") not in TYPE_ENV_RULES]
    if env:
        ran.notes.append(
            f"{len(env)} more depend on installed packages ({', '.join(sorted(TYPE_ENV_RULES))}): not counted"
        )
    if budget is None:
        ran.notes.insert(
            0,
            f"{len(found)} ty diagnostics (report-only: set [types] max_diagnostics = {len(found)} in {where} "
            "to ratchet them)",
        )
        return ran
    problems, notes = type_problems(len(found), budget)
    ran.notes[:0] = notes
    if problems:  # the change's own files first: that is where the new diagnostics most likely are
        changed = set(git("diff", "--name-only", base).splitlines()) if base else set()
        found.sort(key=lambda d: d["location"]["path"] not in changed)
        shown = [
            f"{d['location']['path']}:{d['location']['positions']['begin']['line']}: {d['description']}" for d in found
        ]
        problems += shown[:TYPE_SHOWN] + (
            [f"(+{len(shown) - TYPE_SHOWN} more: `ty check`)"] if len(shown) > TYPE_SHOWN else []
        )
    ran.problems += problems
    return ran


def pytest_cmd(paths: list[str], slow: bool = False, n: int | None = None) -> list[str]:
    n = workers() if n is None else n
    cmd = [sys.executable, "-m", "pytest", *paths]
    if n > 1:
        cmd += ["-n", str(n)]
    if not slow:
        cmd += ["-m", "not slow and not live"]
    if timeout := config.get().test_timeout_s:  # a hung test fails with pytest-timeout's message, not a hung gate
        cmd.append(f"--timeout={timeout}")
    return cmd


def affected_tests(base: str | None) -> list[str]:
    """Test files to run for the change: changed tests, and tests importing a changed module (by name)."""
    changed = set(git("diff", "--name-only", base or "HEAD", check=False).splitlines())
    changed |= set(git("ls-files", "--others", "--exclude-standard").splitlines())
    tests = {c for c in changed if c.startswith("tests/") and c.endswith(".py") and (root() / c).exists()}
    for c in changed:
        if c.endswith(".py") and not c.startswith("tests/"):
            module = c[:-3].replace("/", ".")
            hits = git(
                "grep",
                "-l",
                "-E",
                rf"(import|from) {module.replace('.', r'\.')}\b|from {module.rsplit('.', 1)[0]} import .*\b{module.rsplit('.', 1)[-1]}\b",
                "--",
                "tests",
                check=False,
            )
            tests |= set(hits.splitlines())
    if any(c in {"pyproject.toml", "uv.lock"} or c.startswith("tests/conftest") for c in changed):
        return ["tests"]
    return sorted(tests)


# Files outside the tree that Python can import. __pycache__ is left out: check() re-runs itself under a fresh per-run
# PYTHONPYCACHEPREFIX, so neither the gate nor its tests read any __pycache__ in the tree.
IMPORTABLE = ("*.py", "*.pyc", "*.pyo", "*.pth", "*.so")


def tree_key(base: str | None, repo: Path | None = None) -> str | None:
    """What a cached pass depends on: the committed tree, the ratchet base, the Python version and every ignored
    importable file outside .venv (by content). None when the worktree is dirty, untracked files included."""
    if git("status", "--porcelain", "--untracked-files=all", cwd=repo):
        return None
    top = Path(git("rev-parse", "--show-toplevel", cwd=repo))
    ignored = git(
        "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", *IMPORTABLE, ":(exclude).venv", cwd=repo
    )
    extra = sorted(
        (f, hashlib.sha256((top / f).read_bytes()).hexdigest())
        for f in ignored.split("\0")
        if f and "__pycache__" not in PurePosixPath(f).parts and (top / f).is_file()
    )
    parts = [git("rev-parse", "HEAD^{tree}", cwd=repo), base, sys.version, extra]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:40]


def selection(full: bool, cwd: Path | None = None) -> str | None:
    """A fingerprint of the test ids the gate's test stage selects here, by `pytest --collect-only` (about a second on
    this repository's ~2400 tests). The tree key misses a conftest that narrows collection by branch or environment:
    the same tree selects other tests on a feature branch than on main, so a pass records this and a cached pass is
    reused only while it matches (#462). None when collection fails. `--verbosity=-1` comes last, so it overrides
    any -q or -v in the project's addopts and pytest lists one node id per line."""
    out = subprocess.run(collect_cmd(full), cwd=cwd or root(), capture_output=True, text=True, check=False)
    return fingerprint(out.returncode, out.stdout)


def collect_cmd(full: bool) -> list[str]:
    return [*pytest_cmd(["tests"], slow=full, n=1), "--collect-only", "--verbosity=-1"]


def fingerprint(code: int, stdout: str) -> str | None:
    """selection's value from its collection's exit code and output."""
    if code != 0:
        return None
    ids = sorted(itertools.takewhile(bool, (line.strip() for line in stdout.splitlines())))
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()[:40]


@contextlib.contextmanager
def selection_meanwhile(full: bool) -> Generator[Callable[[], str | None]]:
    """selection(full), collected while the gate's stages run instead of after them (2.6-9.8 s of wall per passing
    gate, #542). Yields a function that waits for the fingerprint; leaving the block without it kills the collection
    (a failed gate records nothing). Its output goes to a file, so a full pipe never stalls it."""
    with (
        tempfile.TemporaryFile("w+") as out,
        subprocess.Popen(collect_cmd(full), cwd=root(), stdout=out, stderr=subprocess.DEVNULL, text=True) as proc,
    ):

        def result() -> str | None:
            code = proc.wait()
            out.seek(0)
            return fingerprint(code, out.read())

        try:
            yield result
        finally:
            if proc.poll() is None:
                proc.kill()


def cached_pass(record: Path, full: bool, cwd: Path | None = None) -> dict | None:
    """The pass `record` holds, when it may stand for a run here: it exists and selected the tests this checkout
    selects now. A record without a selection (written before #462) is never reused."""
    try:
        saved = json.loads(record.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict) or not saved.get("tests"):
        return None
    now = selection(full, cwd)
    if now != saved["tests"]:
        print(
            f"gate: the pass recorded for this tree selected other tests ({saved.get('root')}); not reusing it",
            flush=True,
        )
        return None
    return saved


def pass_record(base: str | None, full: bool, cwd: Path | None = None) -> Path | None:
    """Where a pass of this checkout (tree_key) is recorded, or None for a dirty tree, which is never recorded."""
    key = tree_key(base, cwd)
    return state_dir("gate") / f"{key}{'-full' if full else ''}.json" if key else None


def recorded_pass(base: str | None, full: bool = False, cwd: Path | None = None) -> dict | None:
    """The recorded pass that stands for a gate of this checkout now: at its pass_record and accepted by cached_pass.
    The gate's cache and `dev pr` (workflow._gate_passed) both ask this, so they cannot disagree (#469)."""
    record = pass_record(base, full, cwd)
    return cached_pass(record, full, cwd) if record and record.exists() else None


def save_pass(record: Path, took: float, tests: str | None) -> None:
    """Record a pass for cached_pass; without a test selection (collection failed afterwards) nothing is recorded."""
    if tests:
        data = {"when": time.strftime("%Y-%m-%d %H:%M"), "seconds": round(took), "root": str(root()), "tests": tests}
        write_atomic(record, json.dumps(data))


def identity(worktree: Path | None = None, code: Path | None = None, python: Path | None = None) -> list[str]:
    """The gate's first line: the worktree it checks (root()) and the interpreter and devkit it runs, and a warning
    for each of the two that lies in ANOTHER worktree of this repository: that gate runs a sibling's code or venv and
    reports its results as this one's (#463). Anywhere else (a venv outside the project, an editable harness checkout)
    is a setup, not a mix-up, and is only named."""
    top = (worktree or root()).resolve()
    code = (code or Path(devkit.__file__).parent).resolve()
    python = python or Path(sys.executable)
    python = python.parent.resolve() / python.name  # the link itself is not resolved: it points out of the venv
    lines = [f"gate: {top} (python {python}, devkit {code})"]
    listed = git("worktree", "list", "--porcelain", cwd=top, check=False).splitlines()
    trees = [Path(line.removeprefix("worktree ")).resolve() for line in listed if line.startswith("worktree ")]
    for what, path in (("devkit", code), ("python", python)):
        # the deepest worktree holding the path: a worktree may sit inside the main checkout
        owner = max((t for t in trees if path.is_relative_to(t)), key=lambda t: len(t.parts), default=None)
        if owner and owner != top:
            lines.append(f"gate: WARNING: {what} comes from {owner}, another worktree of this repository, not {top}")
    return lines


PRIORITY_ENV = "DEVKIT_GATE_PRIORITY"  # set by integrate: its gate takes the lock ahead of worker gates (#385)
HELD_ENV = "DEVKIT_GATE_HELD"  # a file the gate creates once it holds the lock: integrate's deadline starts there


def lock_role(env: Mapping[str, str]) -> dict:
    """gate_lock's `priority` and `held`, as integrate's environment sets them for the gate it runs."""
    return {"priority": bool(env.get(PRIORITY_ENV)), "held": Path(env[HELD_ENV]) if env.get(HELD_ENV) else None}


def take_lock_role(env: MutableMapping[str, str]) -> dict:
    """lock_role, removing both variables from `env`: the gate's stages (pytest, a nested `dev check` in a test) must
    neither inherit integrate's priority nor touch its held file."""
    role = lock_role(env)
    env.pop(PRIORITY_ENV, None)
    env.pop(HELD_ENV, None)
    return role


PASSING_S = 2.0  # how long a queued gate waits for one that passes through to a free slot before it says so
SLOT_POLL_S = 0.2  # with several slots, how often a waiting gate tries them all again


SLOTS_FILE = "gate_slots"  # in state_dir(): the owner's machine-local override (`dev gate-slots`), never committed
SLOTS_SOURCES = {
    "local": "local: `uv run dev gate-slots --clear` drops it",
    "pyproject": "pyproject: [tool.devkit] gate_slots",
}


def slots_setting() -> tuple[int, str]:
    """(gate slots, "local" | "pyproject"): this machine's override from `dev gate-slots` when it is valid (#523), else
    `[tool.devkit] gate_slots` (#461). A corrupt or unreadable override falls back with a warning, never an error."""
    return config.local_override(state_dir() / SLOTS_FILE, config.parse_slots, "gate_slots")


def gate_slots() -> int:
    """How many gates may run at once on this machine (slots_setting)."""
    return slots_setting()[0]


def set_gate_slots(n: int | None) -> Path:
    """Owner only (the Bash and Edit guards deny agents): write this machine's override, or drop it when n is None."""
    f = state_dir() / SLOTS_FILE
    if n is None:
        f.unlink(missing_ok=True)
    else:
        write_atomic(f, f"{config.parse_slots(str(n))}\n")
    return f


def lower_priority(level: int) -> None:
    """Raise this process's nice level to `level`, never lowering it (that needs root)."""
    if (now := os.nice(0)) < level:
        os.nice(level - now)


def background() -> Callable[[], None]:
    """The `preexec_fn` of pytest runs outside the gate (#543): the forked process drops to `[tool.devkit]
    background_nice`, so a gate at nice 0 keeps most of a busy machine's CPU. The level is read here, before the fork."""
    return functools.partial(lower_priority, config.get().background_nice)


def slot_paths(path: Path, slots: int) -> list[Path]:
    """The slots' lock files: `path` itself, then `<path>.1` ... `<path>.<slots-1>`."""
    return [path, *(path.with_name(f"{path.name}.{i}") for i in range(1, slots))]


def _on_disk(path: Path) -> list[Path]:
    """The slot lock files of `path` that exist, whatever gate_slots made them, in slot order."""
    found = [p for p in path.parent.glob(f"{path.name}.*") if p.name.removeprefix(path.name + ".").isdigit()]
    return ([path] if path.exists() else []) + sorted(found, key=lambda p: int(p.name.rsplit(".", 1)[1]))


def effective_slots(path: Path, slots: int | None = None) -> int:
    """`slots` (default gate_slots()), or more when slot files on disk say a gate elsewhere runs with more (a worktree
    whose pyproject still has the old gate_slots, or a caller that names none): a gate must not wait while a slot it
    does not know is free. Lowering gate_slots therefore takes effect once the extra `<path>.<n>` files are deleted
    with no gate running."""
    slots = gate_slots() if slots is None else slots
    numbered = [int(p.name.rsplit(".", 1)[1]) for p in _on_disk(path) if p != path]
    return max(slots, max(numbered, default=0) + 1)


def holders(path: Path) -> list[str]:
    """The pid and root of each gate holding a slot of `path` now, in slot order (any slot count, so a changed
    gate_slots still shows a gate started under the old one)."""
    found = []
    for slot in _on_disk(path):
        with open(slot, "a+") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                f.seek(0)
                found.append(f.read().strip())
    return found


@contextlib.contextmanager
def gate_lock(
    path: Path,
    on_wait: Callable[[], None] = lambda: None,
    priority: bool = False,
    held: Path | None = None,
    slots: int = 1,
) -> Generator[None]:
    """At most `slots` gates per machine (effective_slots: more when slot files on disk show more), one per lock file
    of slot_paths (#461). Opened with "a+" (never truncating) so a waiting gate does not erase a holder's pid.
    Worker gates are served first come, first served (_ticket, #961): only the first in the queue tries the slots, and
    waits for one (blocking on the one lock file, else trying all every SLOT_POLL_S). It holds `<path>.wait` too, the
    unordered queue of devkit up to v0.1.27, so a worktree still on that competes with one gate, not with all.
    flock grants a lock in no fixed order, so a priority gate
    (integrate's) skips that queue and holds a shared lock on `<path>.priority` while it waits, and a worker gate that
    gets a slot meanwhile hands it back and waits until no priority gate does (#385): integrate takes the next free
    slot. By design, worker gates starve while integrate gates arrive back to back: a merge outranks a check.
    Once a slot is held, `held` is created: integrate's deadline counts from there, not the wait."""
    with contextlib.ExitStack() as stack:
        locks = [stack.enter_context(open(p, "a+")) for p in slot_paths(path, effective_slots(path, slots))]
        queue = stack.enter_context(open(path.with_name(path.name + ".priority"), "a+"))
        turn = None if priority else stack.enter_context(open(path.with_name(path.name + ".wait"), "a+"))
        said = False

        def say() -> None:
            nonlocal said
            if not said:
                on_wait()
                said = True

        if priority:
            fcntl.flock(queue, fcntl.LOCK_SH)
        if turn:
            waiting = stack.enter_context(contextlib.ExitStack())
            ticket = waiting.enter_context(_ticket(path))
            for taken in itertools.chain(_ahead(ticket), [turn]):
                # with a slot free, the gates ahead may only be passing through to it
                if not _try(taken) and not (_any_free(locks) and _soon(taken)):
                    say()
                    fcntl.flock(taken, fcntl.LOCK_EX)
        while True:
            lock = next((f for f in locks if _try(f)), None)
            if lock is None:
                say()
                lock = _wait_slot(locks)
            if priority or _no_priority_waiter(queue):
                break
            fcntl.flock(lock, fcntl.LOCK_UN)
            say()
            fcntl.flock(queue, fcntl.LOCK_EX)  # granted once no priority gate waits
            fcntl.flock(queue, fcntl.LOCK_UN)
        if turn:
            waiting.close()  # the next queued worker gate's turn
        fcntl.flock(turn or queue, fcntl.LOCK_UN)  # an older devkit's turn; or no longer a priority waiter
        lock.seek(0)
        lock.truncate()
        lock.write(f"{os.getpid()} {root()}\n")
        lock.flush()
        if held:
            held.touch()
        yield


@contextlib.contextmanager
def _ticket(path: Path) -> Generator[Path]:
    """A place in the queue of `path`: the next number, as a file in `<path>.queue/` that this gate keeps locked. The
    kernel drops the lock however the gate ends, so a dead gate holds nobody up. Numbers are given and locked under
    one lock, so whoever has a higher number finds this one taken."""
    line = path.with_name(path.name + ".queue")
    line.mkdir(exist_ok=True)
    with contextlib.ExitStack() as mine:
        with open(line / "next", "a+") as giving:
            fcntl.flock(giving, fcntl.LOCK_EX)
            ticket = line / str(max(_numbers(line), default=0) + 1)
            fcntl.flock(mine.enter_context(open(ticket, "a+")), fcntl.LOCK_EX)
        mine.callback(ticket.unlink, missing_ok=True)  # runs before the file closes: gone, then unlocked
        yield ticket


def _numbers(line: Path) -> list[int]:
    return [int(p.name) for p in line.iterdir() if p.name.isascii() and p.name.isdecimal()]


def _ahead(ticket: Path) -> Generator[IO[str]]:
    """Each ticket before `ticket`, nearest first, to be locked by the caller: granted once its gate has a slot or is
    dead. Asked again after each, since a gate that ends in the middle of the queue still has others before it."""
    while before := [n for n in _numbers(ticket.parent) if n < int(ticket.name)]:
        nearest = ticket.with_name(str(max(before)))
        with contextlib.suppress(FileNotFoundError), open(nearest, "r+") as f:
            yield f
            nearest.unlink(missing_ok=True)  # a killed gate leaves its file


def _try(f: IO[str]) -> bool:
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _soon(f: IO[str]) -> bool:
    """_try for PASSING_S: a longer wait is one to tell about."""
    end = time.monotonic() + PASSING_S
    while not (got := _try(f)) and time.monotonic() < end:
        time.sleep(0.05)
    return got


def _any_free(locks: Sequence[IO[str]]) -> bool:
    for f in locks:
        if _try(f):
            fcntl.flock(f, fcntl.LOCK_UN)
            return True
    return False


def _wait_slot(locks: Sequence[IO[str]]) -> IO[str]:
    """Block until a slot is held: on the lock itself when there is one, else by trying them all every SLOT_POLL_S
    (flock cannot wait on several files at once)."""
    if len(locks) == 1:
        fcntl.flock(locks[0], fcntl.LOCK_EX)
        return locks[0]
    while True:
        time.sleep(SLOT_POLL_S)
        if lock := next((f for f in locks if _try(f)), None):
            return lock


def _no_priority_waiter(queue: IO[str]) -> bool:
    try:
        fcntl.flock(queue, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    fcntl.flock(queue, fcntl.LOCK_UN)
    return True


def stages(
    full: bool,
    commands: dict[str, set[str]],
    base: str | None,
    help_rows: Sequence[tuple[str, str]] = (),
    parser: Callable[[], argparse.ArgumentParser] | None = None,
    issue: str | None = None,
) -> list[Callable[[], Ran]]:
    """The gate's stages in order. `parser` builds a fresh `dev` parser (cli passes `cli.build`) for the dev-command
    check; it is passed in so this module never imports cli. `issue` is integrate's weaken.ISSUE_ENV."""
    return [
        checks.check_surface,
        checks.check_settings,
        checks.check_links,
        lambda: checks.check_dev_commands(commands, _need(parser)()),
        checks.check_research_notes,
        checks.check_decisions,
        lambda: rules.check_rules(base),
        lambda: checks.check_ratchets(base),
        arch.check_arch,
        lambda: weaken.check_weakening(base, issue),
        lambda: checks.check_installs(base),
        lambda: checks.check_clones(base),
        lambda: checks.check_generated(docs.render(help_rows)),
        lambda: _run("ruff lint", ["ruff", "check", "--quiet", "--output-format", "concise", "."]),
        lambda: _run("ruff format", ["ruff", "format", "--check", "--quiet", "--output-format", "concise", "."]),
        lambda: type_check(base),
        lock_check,
        actionlint,
        zizmor,
        lambda: semgrep.check_semgrep(base),
        lambda: tests_stage(pytest_cmd(["tests"], slow=full), _floors(), base),  # check records the history
    ]


def _need(parser: Callable[[], argparse.ArgumentParser] | None) -> Callable[[], argparse.ArgumentParser]:
    if parser is None:
        raise ValueError("the dev-command stage needs a parser factory: pass parser=cli.build")
    return parser


def _floors() -> dict:
    """The [tests] floors, or none when ratchets.toml is missing or bad (the ratchets stage reports a bad one)."""
    try:
        return checks.test_floors((root() / config.get().ratchets).read_text())
    except (OSError, ValueError):
        return {}


CLEAN_FLAG = "DEVKIT_GATE_PYCACHE"
LAUNCHER_ENV = "DEVKIT_GATE_LAUNCHER"  # the pid of the `dev check` that re-ran the gate in a group of its own (#961)
# Variables that point Python or pytest away from the project's .venv. A sourced ROS sets PYTHONPATH to its own
# site-packages, which come before the venv's, so pytest loads their entry-point plugins and fails before a test runs.
# PYTHONOPTIMIZE strips the asserts of the code under test, PYTHONWARNINGS changes the warning filters (#376).
# CI sets none of them. What a project needs belongs in pytest's `pythonpath` and `filterwarnings` options, which are
# versioned.
HOST_LEAKS = ("PYTHONPATH", "PYTHONHOME", "PYTHONOPTIMIZE", "PYTHONWARNINGS", "PYTEST_PLUGINS", "PYTEST_ADDOPTS")


def hermetic_env(env: Mapping[str, str]) -> tuple[dict[str, str], list[str]]:
    """(env without HOST_LEAKS, the ones that were set to something): what the gate and `dev test` run under."""
    return {k: v for k, v in env.items() if k not in HOST_LEAKS}, [k for k in HOST_LEAKS if env.get(k)]


def rerun_env(env: Mapping[str, str], prefix: str) -> tuple[dict[str, str], list[str]]:
    """The re-run gate's environment: hermetic_env, and bytecode only under the fresh per-run `prefix`."""
    clean, dropped = hermetic_env(env)
    return clean | {"PYTHONPYCACHEPREFIX": prefix, CLEAN_FLAG: prefix}, dropped


def _say_dropped(dropped: list[str]) -> None:
    if dropped:
        print(
            f"gate: ignoring {', '.join(dropped)} from the shell (set by ROS or similar); tests use only .venv, as in "
            "CI. Import paths the tests need go in pytest's `pythonpath` option",
            flush=True,
        )


def clean_bytecode() -> bool:
    """True when this process imports bytecode only from its own fresh per-run prefix (set up by check)."""
    return bool(sys.pycache_prefix) and os.environ.get(CLEAN_FLAG) == sys.pycache_prefix


def check(
    commands: dict[str, set[str]],
    help_rows: Sequence[tuple[str, str]] = (),
    full: bool = False,
    use_cache: bool = True,
    parser: Callable[[], argparse.ArgumentParser] | None = None,
) -> int:
    if not clean_bytecode():
        # This process has already imported devkit, possibly from a planted __pycache__. Re-run the gate in a fresh
        # interpreter whose bytecode (and every test subprocess's) lives in a new empty dir, never in the tree.
        # The same re-run leaves out what the shell set to redirect Python (HOST_LEAKS).
        with tempfile.TemporaryDirectory(prefix="gate-pycache-") as prefix:
            env, dropped = rerun_env(os.environ, prefix)
            _say_dropped(dropped)
            env[LAUNCHER_ENV] = str(os.getpid())
            cmd = [sys.executable, "-c", "from devkit.cli import main; main()", *sys.argv[1:]]
            return leash.run(cmd, cwd=root(), env=env)
    launcher = os.environ.pop(LAUNCHER_ENV, "")
    moved = leash.head_moved(root())
    with leash.watched(int(launcher), moved) if launcher else contextlib.nullcontext():
        return _check(commands, help_rows, full, use_cache, parser, moved)


def _check(
    commands: dict[str, set[str]],
    help_rows: Sequence[tuple[str, str]],
    full: bool,
    use_cache: bool,
    parser: Callable[[], argparse.ArgumentParser] | None,
    moved: leash.Ended,
) -> int:
    """The gate itself, in the re-run interpreter and under its leash. `moved` says whether HEAD has moved since it
    started: asked once more at the end, since the pass is recorded for the tree HEAD names then."""
    role = take_lock_role(os.environ)  # the re-run above kept them, the stages below must not see them
    issue = os.environ.pop(weaken.ISSUE_ENV, None)  # likewise: a test's nested check must not inherit integrate's
    clock = os.environ.pop(leash.CLOCK_ENV, None)  # likewise
    for line in identity():
        print(line, flush=True)
    base = checks.merge_base()
    before = pass_record(base, full)
    if use_cache and (saved := recorded_pass(base, full)):
        print(f"RESULT: passed (cached for key {before.stem[:10] if before else '?'}, {saved['when']})")
        return 0

    def waiting() -> None:
        doing("waiting")
        print("gate: every gate slot on this machine is busy; waiting for one ...", flush=True)

    with (
        leash.clock(clock) as doing,
        gate_lock(state_dir() / "gate.lock", on_wait=waiting, slots=gate_slots(), **role),
        selection_meanwhile(full) as selected,
    ):
        doing("running")
        start = time.time()
        failed = 0
        seconds: dict[str, float] = {}
        results = None  # the test stage's per-test [outcome, seconds]
        for stage in stages(full, commands, base, help_rows, parser, issue):
            began = STAGE_CLOCK()
            ran = stage()
            took = STAGE_CLOCK() - began
            seconds[ran.name] = round(seconds.get(ran.name, 0) + took, 1)
            print(stage_line(ran, took), flush=True)
            for p in ran.problems[:FAIL_LINES]:
                print(f"     {p}")
            for w in ran.warnings[:10]:
                print(f"     warning: {w}")
            for n in ran.notes:
                print(f"     {n}")
            if isinstance(ran, PytestRan) and ran.tests is not None:
                results = ran.tests
                for line in slowest(results):
                    print(line)
            failed += not ran.ok
        took = time.time() - start
        if results is not None:  # the stage timings beside the tests' in one record of the machine's history
            append_run(state_dir() / HISTORY_FILE, {"at": int(HISTORY_CLOCK()), "tests": results, "stages": seconds})
        tests = None if failed else selected()
    if failed:
        print(f"RESULT: failed ({failed} stage(s), {took:.0f} s)")
        return 1
    # The run may have written ignored importable files (a build dir's generated modules), which changes tree_key:
    # the pass is recorded for the tree it started from and the one it left, so `dev pr` and the next gate, which
    # compute the key afterwards, find it (#485). A run that dirtied the tree records only the key it started from.
    records = dict.fromkeys(r for r in (before, pass_record(base, full)) if r)
    if why := moved(last=True):  # asked after the records' HEAD was read: a commit in between stops the gate too
        print(f"RESULT: stopped ({why})")
        return leash.STOPPED
    for record in records:
        save_pass(record, took, tests)
    print(f"RESULT: passed ({took:.0f} s)")
    return 0


def test(paths: list[str], affected: bool, slow: bool, n: int | None) -> int:
    if affected:
        paths = affected_tests(checks.merge_base())
        if not paths:
            print("no affected tests for this change (nothing to run); the gate still runs everything")
            return 0
        print(f"affected: {' '.join(paths)}")
    cmd = pytest_cmd(paths or ["tests"], slow=slow, n=n)
    env, dropped = hermetic_env(os.environ)
    _say_dropped(dropped)
    code = subprocess.run(cmd, cwd=root(), env=env, check=False, preexec_fn=background()).returncode
    if code == 5:
        print("pytest collected no tests (exit 5): check the paths/markers", file=sys.stderr)
        return 1
    return code
