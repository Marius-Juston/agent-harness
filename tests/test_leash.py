"""A gate ends with its launcher or when HEAD moves (#961), and leaves no process and no lock behind."""

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

import psutil
import pytest

from devkit import gate, leash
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
GATE = """import subprocess
import sys

from devkit import cli, gate

real = subprocess.run
gate.stages = lambda *a: [lambda: gate._run("tests", [sys.executable, "-m", "pytest", "-q", "tests"])]
gate.subprocess.run = lambda cmd, **kw: real([sys.executable, __file__] if cmd[1:2] == ["-c"] else cmd, **kw)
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


def _alive(processes):
    return [p for p in processes if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]


def _lock(project):
    return project / ".git/devkit/gate.lock"


def _tickets(project):
    line = project / ".git/devkit/gate.lock.queue"
    return [p for p in line.glob("[0-9]*") if not _free(p)] if line.exists() else []


def _free(path):
    with open(path, "a+") as f:
        return gate._try(f)


@pytest.fixture
def started(project, tmp_path):
    """Start gates; whatever happens, nothing of them outlives the test."""
    gates = []

    def start(*launcher):
        log = tmp_path / f"gate-{len(gates)}.log"
        gates.append(_start(project, log, *launcher))
        return gates[-1], log

    yield start
    for g in gates:
        for p in [p for p in psutil.process_iter() if _session(p) == g.pid]:
            p.kill()
        g.wait(10)


def _session(p):
    try:
        return os.getsid(p.pid)
    except OSError:
        return None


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
    below = psutil.Process(uv.pid).children(recursive=True)
    assert len(below) >= 2  # `dev check` and the gate it re-runs
    uv.send_signal(sig)
    _until(lambda: not _alive(below) and not _tickets(project), GONE_S, lambda: f"left: {_alive(below)}")


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_a_running_check_whose_uv_is_ended_leaves_no_process_and_no_slot(project, started, sig):
    uv, log = started(*UV)
    _until((project / ".git/testing").exists, START_S, log.read_text)
    below = psutil.Process(uv.pid).children(recursive=True)
    assert len(below) >= 3 and not _free(_lock(project))  # pytest too
    uv.send_signal(sig)
    _until(lambda: not _alive(below) and _free(_lock(project)), GONE_S, lambda: f"left: {_alive(below)}")


def test_the_gate_ends_with_the_dev_check_that_reran_it(project, busy, started):
    """No uv: `dev check` itself is killed, and the gate under it is the only one left to notice."""
    outer, log = started()
    _until(lambda: _tickets(project) and "waiting" in log.read_text(), START_S, log.read_text)
    below = psutil.Process(outer.pid).children(recursive=True)
    assert below
    outer.kill()
    _until(lambda: not _alive(below) and not _tickets(project), GONE_S, lambda: f"left: {_alive(below)}")
    assert "RESULT: stopped (the process that started it" in log.read_text()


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
        below = psutil.Process(check.pid).children(recursive=True)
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


def test_only_uv_is_watched_as_the_launcher(monkeypatch):
    """A shell that started a detached check may end on purpose; uv never does before its command."""
    for name, watched in (("uv", True), ("bash", False), ("systemd", False), ("uvicorn", False)):
        monkeypatch.setattr(leash.psutil.Process, "name", lambda self, name=name: name)
        monkeypatch.setattr(leash.os, "getppid", lambda: os.getpid())
        ended = leash.launcher_ended()
        assert ended() is None
        monkeypatch.setattr(leash.os, "getppid", lambda: 1)
        assert bool(ended()) is watched, name


def test_a_parent_that_ended_before_the_leash_began_is_noticed():
    assert leash.parent_ended(os.getppid())() is None
    assert "pid 999999999" in (leash.parent_ended(999999999)() or "")


@pytest.mark.parametrize("listed", [True, False])
def test_below_finds_children_of_children_with_and_without_linuxs_lists(monkeypatch, listed):
    """Without the lists (macOS) psutil finds the same processes."""
    p = subprocess.Popen(["bash", "-c", "bash -c 'sleep 300 & echo up; wait' & wait"], stdout=subprocess.PIPE)
    try:
        assert p.stdout and p.stdout.readline() == b"up\n"
        if not listed:
            monkeypatch.setattr(leash.Path, "glob", lambda self, pattern: iter(()))
        found = leash.below(psutil.Process(p.pid))
        _until(lambda: sorted(q.name() for q in found) == ["bash", "sleep"], GONE_S, lambda: str(found))
        assert found == set(psutil.Process(p.pid).children(recursive=True))
    finally:
        monkeypatch.undo()
        for q in [*leash.below(psutil.Process(p.pid)), p]:
            q.kill()
        p.communicate()


def test_the_leash_puts_the_signal_handlers_back_and_leaves_only_an_ignored_sighup():
    before = signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)
    try:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)  # as under nohup
        with leash.leash(lambda: None):
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
            assert signal.getsignal(signal.SIGTERM) != before[0]
        assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN and signal.getsignal(signal.SIGTERM) == before[0]
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # the leash itself stops the block with a TERM
        with leash.leash(lambda: None):
            assert signal.getsignal(signal.SIGTERM) != signal.SIG_IGN
    finally:
        signal.signal(signal.SIGTERM, before[0])
        signal.signal(signal.SIGHUP, before[1])


def test_a_leash_outside_the_main_thread_runs_the_block_without_one(monkeypatch):
    monkeypatch.setattr(leash, "POLL_S", 0.01)
    done = []

    def block():
        with leash.leash(lambda: "stop"):
            time.sleep(0.1)
            done.append(True)

    t = threading.Thread(target=block)
    t.start()
    t.join(10)
    assert done == [True]


STUBBORN = """import subprocess, sys, time
from devkit import leash
leash.POLL_S, leash.GRACE_S = 0.1, 0.5
subprocess.Popen(["sleep", "300"])
print("ready", flush=True)
with leash.leash(lambda: "enough"):
    while True:
        try:
            time.sleep(300)
        except SystemExit:
            pass
"""


def test_a_main_thread_that_does_not_unwind_is_ended_all_the_same():
    done = subprocess.run([sys.executable, "-c", STUBBORN], capture_output=True, text=True, timeout=START_S)
    assert done.returncode == leash.STOPPED and "RESULT: stopped (enough)" in done.stdout


def test_a_pipe_nobody_reads_does_not_keep_the_check_alive():
    code = (
        "import os, time\nfrom devkit import leash\nleash.POLL_S = 0.1\nos.set_blocking(1, False)\n"
        "try:\n    while os.write(1, b'x' * 4096): pass\nexcept BlockingIOError: os.set_blocking(1, True)\n"
        "with leash.leash(lambda: 'enough'):\n    time.sleep(300)\n"
    )
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    try:
        assert p.wait(START_S) != 0
    finally:
        p.kill()
        p.communicate()


# --- the bound around an agent's waiting command (harness-ops, scripts/hooklib/bounded_wait.py) ------------------

BOUNDED = str(root() / "plugins/harness-ops/scripts/hooklib/bounded_wait.py")


def test_a_gate_says_when_it_waits_and_when_it_runs(project, busy, started, tmp_path, monkeypatch):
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
    p = subprocess.Popen([BOUNDED, "60", "bash", "-c", "sleep 300 & echo up; wait"], stdout=subprocess.PIPE, text=True)
    assert p.stdout and p.stdout.readline() == "up\n"
    below = psutil.Process(p.pid).children(recursive=True)
    p.terminate()
    assert p.wait(GONE_S) == 128 + signal.SIGTERM
    p.communicate()
    _until(lambda: not _alive(below), GONE_S, lambda: f"left: {_alive(below)}")


def test_a_command_that_ignores_the_end_of_its_time_is_killed():
    code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(300)"
    done = subprocess.run([BOUNDED, "2", sys.executable, "-c", code], check=False, timeout=60, start_new_session=True)
    assert done.returncode == -signal.SIGKILL


@pytest.mark.slow
def test_a_check_queues_for_longer_than_its_bound_and_is_ended_once_it_ran_for_it(project, busy, started):
    check, log = started(BOUNDED, "45")
    _until(lambda: "waiting" in log.read_text(), START_S, log.read_text)
    time.sleep(50)
    assert check.poll() is None and _tickets(project)
    busy.close()
    _until((project / ".git/testing").exists, START_S, log.read_text)
    assert check.wait(90) == 124
    _until(lambda: _free(_lock(project)), GONE_S, log.read_text)
