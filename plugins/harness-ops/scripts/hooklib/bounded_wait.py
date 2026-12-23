#!/usr/bin/env python3
"""`bounded_wait.py <seconds> <command> ...`: `timeout`, with a clock that stands while a gate of the command queues.

guard_bash puts it before a command that can wait forever and runs `dev check` (waits.py). With plain
`timeout`, a check that waited an hour for a gate slot was ended and began again at the back of the queue (#961).
The gate says what it does by locks in the folder CLOCK_ENV names (devkit/leash.py): the clock stands only while one
gate waits and none runs, so a gate that hangs is still ended. Like `timeout`, it leads a process group of its own,
passes signals on to it, and exits 124 when the time ran out. Stdlib only: hooks run on the host's python3."""

import contextlib
import fcntl
import os
import signal
import subprocess
import sys
import tempfile
import time

CLOCK_ENV = "DEVKIT_WAIT_CLOCK"  # devkit/leash.py reads it
TICK_S = 1.0
KILL_AFTER_S = 10.0  # from the TERM to the KILL of a command that ignores it


def held(folder: str, state: str) -> bool:
    """Whether a live gate holds `<folder>/<state>`; the kernel drops the lock of a dead one. Without the folder (a
    cleaned /tmp) nobody can say, so the clock runs."""
    try:
        with open(os.path.join(folder, state), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    return False


def signal_group(signum: int) -> None:
    signal.signal(signum, signal.SIG_IGN)  # this process is in the group too
    os.killpg(0, signum)


def run(bound: float, cmd: list[str]) -> int:
    with contextlib.suppress(PermissionError):  # already leads a session
        os.setpgid(0, 0)
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        if signal.getsignal(s) != signal.SIG_IGN:  # nohup's ignored SIGHUP stays ignored
            signal.signal(s, lambda signum, _frame: signal_group(signum))
    with tempfile.TemporaryDirectory(prefix="wait-clock-", ignore_cleanup_errors=True) as folder:
        proc = subprocess.Popen(cmd, env={**os.environ, CLOCK_ENV: folder})
        used, last = 0.0, time.monotonic()
        while used < bound:
            with contextlib.suppress(subprocess.TimeoutExpired):
                code = proc.wait(timeout=min(TICK_S, bound - used))
                return code if code >= 0 else 128 - code
            now = time.monotonic()
            if not held(folder, "waiting") or held(folder, "running"):
                used += now - last
            last = now
        signal_group(signal.SIGTERM)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=KILL_AFTER_S)
            return 124
    os.killpg(0, signal.SIGKILL)  # ends this process too, as `timeout -k` ends with 137
    return 137


if __name__ == "__main__":
    sys.exit(run(float(sys.argv[1]), sys.argv[2:]))
