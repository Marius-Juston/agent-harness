"""In which order do waiting worker gates get the slot (#961)? Gates arrive one after another, each once the one before
it waits (or got the slot), while the slot is passed on all the time. Prints how many gates were overtaken by a later
one, with the ticket queue and without it (`--flock`: the plain flock on `<path>.wait` of devkit up to v0.1.27).
Usage: uv run python gate_queue_order.py [--flock]"""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

GATE = """import sys, time
from pathlib import Path
from devkit import gate
if "--flock" in sys.argv:
    gate._ahead = lambda ticket: iter(())
path = Path(sys.argv[1])
sys.stdin.readline()
with gate.gate_lock(path, on_wait=lambda: print("waits", flush=True)):
    print(time.monotonic(), flush=True)
    time.sleep(0.05)
"""


def overtaken(gates: int, *flag: str) -> int:
    path = Path(tempfile.mkdtemp()) / "gate.lock"
    cmd = [sys.executable, "-c", GATE, str(path), *flag]
    started = [subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(gates)]
    time.sleep(8)  # every interpreter is up
    first = []
    for p in started:
        p.stdin.write("\n")
        p.stdin.flush()
        first.append(p.stdout.readline())  # it waits, or it has the slot
        time.sleep(0.02)  # and is in the queue by now
    served = [float((line + p.communicate()[0]).split()[-1]) for line, p in zip(first, started, strict=True)]
    return sum(any(later < at for later in served[i + 1 :]) for i, at in enumerate(served))


for _ in range(8):
    print(f"{' '.join(sys.argv[1:]) or 'tickets'}: {overtaken(30, *sys.argv[1:])} of 30 gates overtaken", flush=True)
