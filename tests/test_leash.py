"""A gate ends with its launcher or when HEAD moves (#961), and leaves no process and no lock behind."""

import contextlib
import fcntl
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from devkit import gate, leash, workflow
from devkit.paths import root

GONE_S = 10  # the issue's bound: launcher ended -> no process left, lock free
START_S = 150  # a cold start on a loaded machine: 15 s at a load of 500 on 256 cores


def _sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def project(tmp_path):
    """A project of its own, with its own gate lock, whose only slow test sleeps."""
    r = tmp_path / "project"
    (r / "tests").mkdir(parents=True)
    (r / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "0"\n')
    (r / "tests/test_slow.py").write_text(
        "import pathlib\nimport time\n\n\ndef test_slow():\n"
        "    pathlib.Path('.git/testing').touch()\n    time.sleep(300)\n"
    )
    for args in (
        ("init", "-q", "-b", "main"),
        ("config", "user.email", "t@t"),
        ("config", "user.name", "t"),
        ("add", "."),
        ("commit", "-q", "-m", "init"),
    ):
        _sh(r, "git", *args)
    return r


# `dev check` with one stage, a pytest run: the gate, its re-run, its lock and its processes are the real ones. The
# re-run interpreter is sent back to this file, so that it has the same stage.
GATE = """import sys

from devkit import cli, gate, leash

real = leash.run
gate.stages = lambda *a: [lambda: gate._run("tests", [sys.executable, "-m", "pytest", "-q", "tests"])]
leash.run = lambda cmd, **kw: real([sys.executable, __file__], **kw)
sys.argv = ["dev", "check", "--no-cache"]
cli.main()
"""


def _start(project, log, *launcher):
    """`dev check` under `launcher`, in a session of its own."""
    main = project.parent / "gate_main.py"
    main.write_text(GATE)
    with open(log, "w") as out:
        cmd = [*launcher, sys.executable, str(main)]
        return subprocess.Popen(cmd, cwd=project, stdout=out, stderr=out, start_new_session=True)


def _until(what, seconds, why):
    deadline = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < deadline, why()
        time.sleep(0.05)
    return got


def _below(p):
    """The pids of the session `p` leads (started with start_new_session), without its own."""
    out = subprocess.run(["pgrep", "-s", str(p.pid)], capture_output=True, text=True, check=False).stdout
    return [pid for pid in map(int, out.split()) if pid != p.pid]


def _alive(pids):
    return [pid for pid in pids if _runs(pid)]


def _runs(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _lock(project):
    return project / ".git/devkit/gate.lock"


def _tickets(project):
    line = project / ".git/devkit/gate.lock.queue"
    return [p for p in line.glob("[0-9]*") if not _free(p)] if line.exists() else []


def _free(path):
    with open(path, "a+") as f:
        return gate._try(f)


@pytest.fixture
def started(project, tmp_path, monkeypatch):
    """Start gates; whatever happens, nothing of them outlives the test. Run by a gate, the test must not hand on that
    gate's mark of a re-run interpreter."""
    monkeypatch.delenv(gate.CLEAN_FLAG, raising=False)
    gates = []

    def start(*launcher):
        log = tmp_path / f"gate-{len(gates)}.log"
        gates.append(_start(project, log, *launcher))
        return gates[-1], log

    yield start
    for g in gates:
        for pid in [*_below(g), g.pid]:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        g.wait(10)


@pytest.fixture
def busy(project):
    """The project's one gate slot, held by the test."""
    _lock(project).parent.mkdir(parents=True)
    with open(_lock(project), "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield f


UV = [shutil.which("uv") or "uv", "run", "--no-project"]


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_a_waiting_check_whose_uv_is_ended_leaves_no_process_and_no_place(project, busy, started, sig):
    uv, log = started(*UV)
    _until(lambda: _tickets(project) and "waiting" in log.read_text(), START_S, log.read_text)
    below = _below(uv)
    assert len(below) >= 2, log.read_text()  # `dev check` and the gate it re-runs
    uv.send_signal(sig)
    _until(lambda: not _alive(below) and not _tickets(project), GONE_S, lambda: f"left: {_alive(below)}")


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_a_running_check_whose_uv_is_ended_leaves_no_process_and_no_slot(project, started, sig):
    uv, log = started(*UV)
    _until((project / ".git/testing").exists, START_S, log.read_text)
    below = _below(uv)
    assert len(below) >= 3 and not _free(_lock(project))  # pytest too
    uv.send_signal(sig)
    _until(lambda: not _alive(below) and _free(_lock(project)), GONE_S, lambda: f"left: {_alive(below)}")


def test_the_gate_and_its_tests_end_with_the_dev_check_that_reran_it(project, started):
    """No uv: `dev check` itself is killed, and the gate under it is the only one left to notice."""
    outer, log = started()
    _until((project / ".git/testing").exists, START_S, log.read_text)
    below = _below(outer)
    assert len(below) >= 2  # the gate and its pytest
    outer.kill()
    _until(lambda: not _alive(below) and _free(_lock(project)), GONE_S, lambda: f"left: {_alive(below)}")
    assert "RESULT: stopped (the process that started it" in log.read_text()


WRITES = """import itertools, os, pathlib

def test_writes():
    for n in itertools.count():
        d = pathlib.Path("out", str(n % 50))
        d.mkdir(parents=True, exist_ok=True)
        (d / str(n % 1000)).write_text("x")
        if n == 200:
            pathlib.Path(os.environ["UP"]).write_text(str(os.getpid()))
"""


def test_a_cancelled_integrate_gate_is_gone_when_bounded_run_returns(project, tmp_path, monkeypatch):
    """#961 review: the gate has a group of its own, so a KILL to integrate's left it writing into the worktree that
    integrate removes next: "Directory not empty"."""
    (project / "tests/test_slow.py").write_text(WRITES)
    _sh(project, "git", "commit", "-qam", "writes")
    tree, up, main = tmp_path / "tree", tmp_path / "up", tmp_path / "gate_main.py"
    _sh(project, "git", "worktree", "add", "-q", "--detach", str(tree))
    main.write_text(GATE)
    monkeypatch.delenv(gate.CLEAN_FLAG, raising=False)
    monkeypatch.setenv("UP", str(up))
    cancel, codes = threading.Event(), []
    cmd = [*UV, sys.executable, str(main)]
    with open(tmp_path / "log", "w") as log:
        run = threading.Thread(
            target=lambda: codes.append(workflow.bounded_run(cmd, 280, cancel=cancel, cwd=tree, stdout=log, stderr=log))
        )
        run.start()
        try:
            _until(lambda: up.exists() and up.read_text(), START_S, (tmp_path / "log").read_text)
        finally:
            cancel.set()
            run.join(60)
        assert codes == [None] and not _runs(int(up.read_text()))
        removed = subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=project, check=False)
    assert removed.returncode == 0 and not tree.exists()


@pytest.mark.parametrize("state", ["waiting", "running"])
def test_a_check_stops_itself_when_head_moves(project, started, state):
    if state == "waiting":
        _lock(project).parent.mkdir(parents=True)
    with open(_lock(project), "a+") if state == "waiting" else open(os.devnull) as f:
        if state == "waiting":
            fcntl.flock(f, fcntl.LOCK_EX)
        check, log = started()
        if state == "waiting":
            _until(lambda: _tickets(project) and "waiting" in log.read_text(), START_S, log.read_text)
        else:
            _until((project / ".git/testing").exists, START_S, log.read_text)
        below = _below(check)
        old = _sh(project, "git", "rev-parse", "HEAD")
        _sh(project, "git", "commit", "-q", "--allow-empty", "-m", "next")
        new = _sh(project, "git", "rev-parse", "HEAD")
        assert check.wait(GONE_S + START_S) == leash.STOPPED
        assert f"RESULT: stopped (HEAD moved from {old[:10]} to {new[:10]} since it started" in log.read_text()
        assert not _alive(below) and not _tickets(project)
    assert _free(_lock(project)) and "passed" not in log.read_text()


def test_a_head_that_cannot_be_read_stops_nothing(project, tmp_path):
    moved = leash.head_moved(project)
    assert moved() is None
    _sh(project, "git", "branch", "-m", "renamed")  # the same commit
    assert moved() is None
    os.rename(project / ".git", tmp_path / "away")
    assert moved() is None
    shutil.move(project, tmp_path / "elsewhere")
    assert moved() is None  # no such directory
    assert leash.head_moved(tmp_path)() is None  # not a repository
    (tmp_path / "empty").mkdir()
    _sh(tmp_path / "empty", "git", "init", "-q")
    unborn = leash.head_moved(tmp_path / "empty")
    _sh(
        tmp_path / "empty",
        "git",
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "x",
    )
    assert unborn() is None
    assert moved(last=True) == unborn(last=True) == "HEAD could not be read, so no pass can be recorded"


ORPHAN = """import sys
from devkit import leash
ended = leash.launcher_ended()
print("ready", ended(), flush=True)
sys.stdin.readline()
print(bool(ended()), flush=True)
"""


@pytest.mark.parametrize(("name", "watched"), [("uv", True), ("sh", False), ("uvicorn", False)])
def test_only_uv_is_watched_as_the_launcher(tmp_path, name, watched):
    """A shell that started a detached check may end on purpose; uv never does before its command."""
    launcher, shell = tmp_path / name, shutil.which("bash")
    assert shell
    launcher.symlink_to(shell)  # a process is called by the name it was started with
    cmd = [str(launcher), "-c", '"$@" <&0 & wait', name, sys.executable, "-c", ORPHAN]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdin and p.stdout and p.stdout.readline() == "ready None\n"
    p.kill()
    p.wait()
    p.stdin.write("\n")
    p.stdin.close()
    assert p.stdout.readline() == f"{watched}\n"
    p.stdout.close()


def test_a_parent_that_ended_before_it_was_watched_is_noticed():
    assert leash.parent_ended(os.getppid())() is None
    assert "pid 999999999" in (leash.parent_ended(999999999)() or "")


def test_a_process_is_named_without_proc_too(tmp_path):
    """As on macOS: ps names it."""
    name = leash._name(os.getpid())
    assert name and leash._name(os.getpid(), tmp_path) == name
    assert leash._name(999999999) == leash._name(999999999, tmp_path) == ""


RUN = """import os, sys
from pathlib import Path
from devkit import leash
print("exit", leash.run([sys.executable, "-c", sys.argv[1]], cwd=Path("."), env={"PATH": os.getenv("PATH")}))
"""


def test_the_gates_exit_code_is_passed_on_and_a_killed_gate_failed():
    for code, seen in (("raise SystemExit(3)", 3), ("import os; os.abort()", leash.STOPPED)):
        done = subprocess.run([sys.executable, "-c", RUN, code], capture_output=True, text=True, check=False)
        assert done.stdout == f"exit {seen}\n", done.stderr


def test_what_a_killed_gate_started_ends_with_it():
    """The gate alone is killed (`kill -9 <pid>`): `dev check` ends what is left of its group."""
    code = "import os, subprocess; p = subprocess.Popen(['sleep', '300']); print(p.pid, flush=True); os.kill(os.getpid(), 9)"
    done = subprocess.run(
        [sys.executable, "-c", RUN, code], capture_output=True, text=True, check=False, timeout=START_S
    )
    left, said = done.stdout.splitlines()
    assert said == f"exit {leash.STOPPED}"
    _until(lambda: not _runs(int(left)), GONE_S, lambda: left)


def test_run_puts_the_signal_handlers_back_and_leaves_an_ignored_sighup(tmp_path):
    before = signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)
    seen = []
    ended = SimpleNamespace(
        asked=lambda: seen.append((signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)))
    )
    try:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)  # as under nohup
        with pytest.MonkeyPatch.context() as m:
            m.setattr(leash, "launcher_ended", lambda: ended.asked)
            assert leash.run([sys.executable, "-c", ""], cwd=tmp_path, env={}) == 0
        assert seen[0] == (leash._exit_on_signal, signal.SIG_IGN)
        assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)) == (before[0], signal.SIG_IGN)
    finally:
        signal.signal(signal.SIGHUP, before[1])


WATCHED = """import os, sys, time
from devkit import leash
leash.POLL_S = 0.1
if len(sys.argv) > 1:  # fill the pipe that nobody reads
    os.set_blocking(1, False)
    try:
        while os.write(1, b"x" * 4096):
            pass
    except BlockingIOError:
        os.set_blocking(1, True)
with leash.watched(999999999, lambda: None):
    time.sleep(300)
"""


@pytest.mark.parametrize("full", [[], ["full"]])
def test_a_gate_whose_launcher_ended_before_it_looked_ends_even_with_a_full_pipe(full):
    cmd = [sys.executable, "-c", WATCHED, *full]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, process_group=0)
    try:
        assert p.wait(START_S) == -signal.SIGKILL
        out = p.stdout.read() if p.stdout else ""
        assert full or out == "RESULT: stopped (the process that started it (pid 999999999) has ended)\n"
    finally:
        p.kill()
        p.wait()
        if p.stdout:
            p.stdout.close()


# --- the bound around an agent's waiting command (harness-ops, scripts/hooklib/bounded_wait.py) ------------------

BOUNDED = str(root() / "plugins/harness-ops/scripts/hooklib/bounded_wait.py")


def test_a_gate_says_when_it_waits_and_when_it_runs(project, busy, started, tmp_path, monkeypatch):
    assert leash.CLOCK_ENV == "DEVKIT_WAIT_CLOCK"  # as bounded_wait.py, which cannot import devkit, sets it
    clock = tmp_path / "clock"
    clock.mkdir()
    monkeypatch.setenv(leash.CLOCK_ENV, str(clock))
    _, log = started()
    _until(lambda: "waiting" in log.read_text(), START_S, log.read_text)
    assert not _free(clock / "waiting") and _free(clock / "running")
    busy.close()
    _until((project / ".git/testing").exists, START_S, log.read_text)
    assert _free(clock / "waiting") and not _free(clock / "running")


def test_a_clock_whose_folder_is_gone_or_unset_does_not_disturb_the_gate(tmp_path):
    for folder in (None, "", str(tmp_path / "gone")):
        with leash.clock(folder) as doing:
            doing("waiting")
            doing("running")
    assert list(tmp_path.iterdir()) == []


# Holds each named lock of the clock's folder for the given seconds, one step after another ("a+b": both at once).
HOLD = """import fcntl, os, sys, time
for step in sys.argv[1:]:
    names, seconds = step.split(":")
    files = [open(os.path.join(os.getenv("DEVKIT_WAIT_CLOCK"), n), "a") for n in names.split("+") if n]
    for f in files:
        fcntl.flock(f, fcntl.LOCK_SH)
    time.sleep(float(seconds))
    for f in files:
        f.close()
print("done", flush=True)
"""


@pytest.mark.parametrize(
    ("steps", "code"),
    [
        (["waiting:7"], 0),  # longer in the queue than the bound, then done
        (["waiting:5", "running:60"], 124),  # what runs is still bounded
        (["waiting+running:60"], 124),  # one gate queues behind one that hangs
        ([":60"], 124),  # no gate at all
        ([":0"], 0),
    ],
)
def test_the_time_in_the_queue_does_not_count_against_the_bound_and_the_run_does(steps, code):
    done = subprocess.run(
        [BOUNDED, "4", sys.executable, "-c", HOLD, *steps], capture_output=True, text=True, timeout=50, check=False
    )
    assert done.returncode == code, done.stderr
    assert ("done" in done.stdout) == (code == 0)


def test_a_bounded_command_keeps_its_exit_code_and_a_signal_ends_all_of_it():
    assert subprocess.run([BOUNDED, "30", "bash", "-c", "exit 7"], check=False).returncode == 7
    p = subprocess.Popen(
        [BOUNDED, "60", "bash", "-c", "sleep 300 & echo up; wait"],
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    assert p.stdout and p.stdout.readline() == "up\n"
    below = _below(p)
    p.terminate()
    assert p.wait(GONE_S) == 128 + signal.SIGTERM
    p.communicate()
    _until(lambda: not _alive(below), GONE_S, lambda: f"left: {_alive(below)}")


def test_the_bound_holds_when_its_folder_is_removed():
    """A cleaned /tmp: nobody can say that a gate waits, so the clock runs, and the command does not go on unbounded."""
    cmd = [BOUNDED, "3", "bash", "-c", 'rm -r "$DEVKIT_WAIT_CLOCK"; exec sleep 300']
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    assert (done.returncode, done.stderr) == (124, "")


def test_a_command_that_ignores_the_end_of_its_time_is_killed():
    code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(300)"
    done = subprocess.run([BOUNDED, "2", sys.executable, "-c", code], check=False, timeout=60, start_new_session=True)
    assert done.returncode == -signal.SIGKILL, done
