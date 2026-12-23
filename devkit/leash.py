"""Ends a gate that nobody waits for any more (#961), so it gives back its gate slot or its place in the queue.

`uv run dev check` is three processes: uv, `dev check`, and the gate it re-runs under a fresh bytecode prefix. A signal
ends only the one it reaches: uv passes a TERM on to its child, a KILL not even that. The rest would live on under
another parent and keep the gate lock for the whole run. So each of the two Python processes runs under a leash: a
thread asks again and again whether its reason to run has ended, and then the process ends with everything below it.
Processes are frozen before they are killed, so none starts another meanwhile. The caller's process group is never
signalled: it can hold commands that are not ours."""

import contextlib
import fcntl
import itertools
import os
import signal
import threading
from collections.abc import Callable, Generator
from pathlib import Path
from typing import IO

import psutil

from devkit.paths import git

POLL_S = 1.0  # how often a leash asks; the slot must be free well within 10 s of the launcher's end
SELDOM = 5  # polls between two questions that start a process (git), with dozens of gates waiting
GRACE_S = 5.0  # how long the main thread may take to unwind before the leash ends the process itself
STOPPED = 1  # the exit code of a check that stopped itself

CLOCK_ENV = "DEVKIT_WAIT_CLOCK"  # set by the plugin's bounded_wait.py: the folder of its clock

Ended = Callable[[], str | None]  # why the process has no reason to run any more, or None


def parent_ended(parent: int | None = None) -> Ended:
    """Whether this process has lost `parent` (default: its parent now): an orphan gets another one."""
    first = os.getppid() if parent is None else parent
    return lambda: None if os.getppid() == first else f"the process that started it (pid {first}) has ended"


def launcher_ended() -> Ended:
    """parent_ended when uv started this process. Any other parent is not watched: a shell may end on purpose and
    leave a detached check running, but uv always waits for its command."""
    with contextlib.suppress(psutil.Error):
        if psutil.Process(os.getppid()).name() in ("uv", "uv.exe"):
            return parent_ended()
    return lambda: None


def head_moved(repo: Path) -> Ended:
    """Whether HEAD of `repo` is another commit than now. An unreadable HEAD (a busy machine, no commit yet) says
    nothing."""

    def head() -> str:
        try:
            return git("rev-parse", "--verify", "--quiet", "HEAD", cwd=repo, check=False)
        except OSError:
            return ""

    first = head()

    def ended() -> str | None:
        now = head()
        if not first or not now or now == first:
            return None
        return f"HEAD moved from {first[:10]} to {now[:10]} since it started, so its result gates nothing"

    return ended


def below(p: psutil.Process) -> set[psutil.Process]:
    """Every process below `p`. Linux lists a process's children; elsewhere psutil reads every process there is, which
    took 0.5 to 3 s on a machine with 4,200 of them."""
    lists = list(Path(f"/proc/{p.pid}/task").glob("*/children"))
    if not lists:
        with contextlib.suppress(psutil.Error):
            return set(p.children(recursive=True))
        return set()
    found: set[psutil.Process] = set()
    for f in lists:
        with contextlib.suppress(OSError):  # it ended meanwhile
            for pid in f.read_text().split():
                with contextlib.suppress(psutil.Error):
                    found.add(psutil.Process(int(pid)))
    return found.union(*(below(child) for child in found))


def kill_below() -> None:
    """Kill every process below this one, each frozen before the next look so that none starts another."""
    me, frozen = psutil.Process(), set()
    while new := below(me) - frozen:
        for p in new:
            with contextlib.suppress(psutil.Error):
                p.suspend()
        frozen |= new
    for p in frozen:
        with contextlib.suppress(psutil.Error):
            p.kill()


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


def _say(reason: str) -> None:
    with contextlib.suppress(OSError, ValueError):  # the reader may have ended with the launcher
        print(f"RESULT: stopped ({reason})", flush=True)


@contextlib.contextmanager
def leash(ended: Ended, seldom: Ended = lambda: None) -> Generator[None]:
    """Run the block until it is done or `ended`, or `seldom` (asked every SELDOM polls), gives a reason to stop. Then,
    and on SIGTERM and SIGHUP, kill every process below this one and leave the block with SystemExit, so its locks and
    temporary files go. In the main thread only, where Python can handle signals; elsewhere the block runs without a
    leash."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
    done, stopping = threading.Event(), threading.Event()

    def stop(signum: int, _frame: object) -> None:
        for s in old:
            signal.signal(s, signal.SIG_IGN)  # a second signal must not cut the unwinding short
        kill_below()
        raise SystemExit(STOPPED if stopping.is_set() else 128 + signum)

    def watch() -> None:
        polls = itertools.count(1)
        while not done.wait(POLL_S):
            if reason := ended() or (seldom() if next(polls) % SELDOM == 0 else None):
                break
        else:
            return
        said = threading.Thread(target=_say, args=(reason,), daemon=True)
        said.start()
        said.join(1)  # a full pipe that nobody reads must not keep the check alive
        if done.is_set():
            return
        stopping.set()
        os.kill(os.getpid(), signal.SIGTERM)  # interrupts what the main thread waits for: a lock, a stage
        if not done.wait(GRACE_S):
            try:
                kill_below()
            finally:
                os._exit(STOPPED)

    for s, handler in old.items():
        if handler != signal.SIG_IGN or s == signal.SIGTERM:  # nohup's ignored SIGHUP stays ignored
            signal.signal(s, stop)
    watcher = threading.Thread(target=watch, name="leash", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        try:
            done.set()
            watcher.join()  # its SIGTERM must not arrive after the handlers below are gone
        finally:
            for s, handler in old.items():
                signal.signal(s, handler)
