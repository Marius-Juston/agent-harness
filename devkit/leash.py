"""Ends a gate that nobody waits for any more (#961), so it gives back its gate slot or its place in the queue.

`uv run dev check` is three processes: uv, `dev check`, and the gate it re-runs under a fresh bytecode prefix. A signal
ends only the one it reaches: uv passes a TERM on to its command, a KILL not even that. The rest would live on under
another parent and keep the gate lock for the whole run. So `dev check` starts the gate in a process group of its own
(run), which takes one call to kill with all it started, and does so when it is ended or uv has. The gate asks the same
of `dev check`, and whether HEAD has moved (watched). Neither signals the caller's group: it can hold other commands."""

import contextlib
import fcntl
import itertools
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import IO

from devkit.paths import git

POLL_S = 1.0  # how often each asks; the slot must be free well within 10 s of the launcher's end
SELDOM = 5  # polls between two looks at HEAD, each a git process, with dozens of gates waiting
KILL_AFTER_S = 5.0  # from the TERM to the KILL in end_group
GONE_S = 3.0  # how long `run` waits for the killed group to be gone
STOPPED = 1  # the exit code of a check that stopped itself
CLOCK_ENV = "DEVKIT_WAIT_CLOCK"  # set by the plugin's bounded_wait.py: the folder of its clock

Ended = Callable[..., str | None]  # why the process has no reason to run any more, or None


def parent_ended(parent: int | None = None) -> Ended:
    """Whether this process has lost `parent` (default: its parent now): an orphan gets another one."""
    first = os.getppid() if parent is None else parent
    return lambda: None if os.getppid() == first else f"the process that started it (pid {first}) has ended"


def launcher_ended() -> Ended:
    """parent_ended when uv started this process. Any other parent is not watched: a shell may end on purpose and
    leave a detached check running, but uv always waits for its command."""
    ended = parent_ended()
    return ended if _name(os.getppid()) == "uv" else lambda: None


def _name(pid: int, procfs: Path = Path("/proc")) -> str:
    """What the process `pid` is called, or nothing when nobody can say."""
    with contextlib.suppress(OSError):
        return (procfs / str(pid) / "comm").read_text().strip()
    with contextlib.suppress(OSError):  # no /proc: macOS, whose ps prints a path
        out = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True, check=False)
        return Path(out.stdout.strip()).name
    return ""


def head_moved(repo: Path) -> Ended:
    """Whether HEAD of `repo` is another commit than now. An unreadable HEAD (a busy machine, no commit yet) says
    nothing, but with `last`, before a pass is recorded, it counts as moved."""

    def head() -> str:
        try:
            return git("rev-parse", "--verify", "--quiet", "HEAD", cwd=repo, check=False)
        except OSError:
            return ""

    first = head()

    def ended(last: bool = False) -> str | None:
        now = head()
        if not first or not now:
            return "HEAD could not be read, so no pass can be recorded" if last else None
        if now == first:
            return None
        return f"HEAD moved from {first[:10]} to {now[:10]} since it started, so its result gates nothing"

    return ended


def run(cmd: list[str], cwd: Path, env: dict[str, str]) -> int:
    """Run the gate `cmd` in a process group of its own and return its exit code. The group is killed when the gate
    was, when uv has ended, and when this process is interrupted or gets SIGTERM or SIGHUP (handled in the main thread
    only, where Python can)."""
    ended = launcher_ended()
    main = threading.current_thread() is threading.main_thread()
    old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)} if main else {}
    for s, handler in old.items():
        if handler != signal.SIG_IGN:  # nohup's ignored SIGHUP stays ignored
            signal.signal(s, _exit_on_signal)
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, process_group=0)
        code = -1
        try:
            while not (why := ended()):
                with contextlib.suppress(subprocess.TimeoutExpired):
                    code = proc.wait(timeout=POLL_S)
                    break
            if why:
                _say(why)
        finally:
            if code < 0:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                    for _ in range(int(GONE_S / 0.05)):  # its pytest workers, until init has reaped the last
                        os.killpg(proc.pid, 0)
                        time.sleep(0.05)
                proc.wait()
    finally:
        for s, handler in old.items():
            signal.signal(s, handler)
    return code if code >= 0 else STOPPED


def end_group(proc: subprocess.Popen) -> None:
    """End the process group that `proc`, a `uv run dev check`, leads, and wait for it. TERM first: a KILL never
    reaches the gate, which has a group of its own, but at a TERM `dev check` kills that one before it ends (run). So
    the gate no longer writes into the worktree that integrate removes next."""
    try:
        with contextlib.suppress(ProcessLookupError, subprocess.TimeoutExpired):
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=KILL_AFTER_S)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def _exit_on_signal(signum: int, _frame: object) -> None:
    raise SystemExit(128 + signum)  # the shell's exit status for a process ended by that signal


@contextlib.contextmanager
def watched(launcher: int, moved: Ended) -> Generator[None]:
    """Run the gate, started by `run` of the process `launcher`, until it is done, `launcher` has ended or HEAD has
    `moved`. Then kill its process group, this process included: the kernel drops its locks."""
    ended, done = parent_ended(launcher), threading.Event()

    def watch() -> None:
        polls = itertools.count(1)
        while not done.wait(POLL_S):
            if (why := ended() or (moved() if next(polls) % SELDOM == 0 else None)) and not done.is_set():
                _say(why)
                os.killpg(0, signal.SIGKILL)

    threading.Thread(target=watch, name="leash", daemon=True).start()
    try:
        yield
    finally:
        done.set()


@contextlib.contextmanager
def clock(folder: str | None) -> Generator[Callable[[str], None]]:
    """Tell the bound around an agent's command (the plugin's bounded_wait.py) what the gate does: yields a function to
    call with "waiting" or "running", which holds a shared lock on that file of `folder` until the next call or the
    end. Waiting for a slot then does not use up the bound, and running does. Without a folder it does nothing."""
    held: list[IO[str]] = []

    def now(state: str) -> None:
        if folder:
            with contextlib.suppress(OSError):  # the folder went with its command
                held.append(open(Path(folder) / state, "a"))  # noqa: SIM115 (closed by the next call or below)
                fcntl.flock(held[-1], fcntl.LOCK_SH)
        for f in held[:-1]:
            f.close()
        del held[:-1]

    try:
        yield now
    finally:
        for f in held:
            f.close()


def _say(why: str) -> None:
    """Print why the check stops, for at most a second: a full pipe that nobody reads must not keep it alive."""

    def say() -> None:
        with contextlib.suppress(OSError, ValueError):  # the reader may have ended with the launcher
            print(f"RESULT: stopped ({why})", flush=True)

    said = threading.Thread(target=say, daemon=True)
    said.start()
    said.join(1)
