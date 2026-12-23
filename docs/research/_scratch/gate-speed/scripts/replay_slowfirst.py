"""Replay recorded gate runs as sleeps of a tenth of the real time on 16 xdist workers, with and without devkit.slowfirst.

uv run python docs/research/_scratch/gate-speed/scripts/replay_slowfirst.py <test-history.jsonl> <node ids> <run> ...
<node ids>: the suite's `pytest --collect-only --verbosity=-1` output, for the file order; <run>: a line of the history.
Prints, in real seconds, the even share per worker and, for both modes, when the first and the last worker finish.
"""

import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from devkit import gate, slowfirst

WORKERS, SCALE = 16, 10
TIMELINE = """
import json, os, pathlib
def pytest_runtest_logreport(report):
    if worker := os.environ.get("PYTEST_XDIST_WORKER"):
        with (pathlib.Path(__file__).parent / f"{worker}.times").open("a") as f:
            f.write(json.dumps([report.start, report.stop]) + "\\n")
"""

rows = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
ids = [slowfirst.history_id(x) for x in Path(sys.argv[2]).read_text().splitlines() if "::" in x]
for run in map(int, sys.argv[3:]):
    now = rows[run]["tests"]
    known = [k for k in ids if k in now]
    print(f"run {run}: {len(known)} tests, even share {sum(now[k][1] for k in known) / WORKERS:.0f} s")
    for mode in ("load", "slowfirst"):
        with tempfile.TemporaryDirectory(prefix="replay-") as tmp:
            top = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (top / "conftest.py").write_text(TIMELINE)
            (top / "took.json").write_text(json.dumps([now[k][1] / SCALE for k in known]))
            (top / "pytest.ini").write_text("[pytest]\nmarkers =\n    slow: x\n    live: x\n")
            modules, name = defaultdict(list), {}
            for i, k in enumerate(known):
                module = "test_" + re.sub(r"\W", "_", k.split("::")[0])
                modules[module].append(i)
                name[k] = f"{module}::test_r[{i}]"
            for module, indices in modules.items():
                (top / f"{module}.py").write_text(
                    "import json, pathlib, time\nimport pytest\n"
                    "TOOK = json.loads((pathlib.Path(__file__).parent / 'took.json').read_text())\n"
                    f"@pytest.mark.parametrize('i', {indices})\ndef test_r(i):\n    time.sleep(TOOK[i])\n"
                )
            before = [{name[k]: v for k, v in r["tests"].items() if k in name} for r in rows[max(0, run - 10) : run]]
            state = top / ".git/devkit"
            state.mkdir()
            (state / gate.HISTORY_FILE).write_text("".join(json.dumps({"tests": t}) + "\n" for t in before))
            # pytest-randomly shuffles the modules first, as in the gate; both modes get the same shuffle
            cmd = [*gate.pytest_cmd(["."], n=WORKERS), "-q", f"--randomly-seed={run}"]
            if mode == "load":
                cmd += ["--dist", "load"]
            out = subprocess.run(cmd, cwd=top, capture_output=True, text=True, check=False)
            times = [[json.loads(x) for x in f.read_text().splitlines()] for f in top.glob("*.times")]
            start = min(t[0][0] for t in times)
            ends = [(t[-1][1] - start) * SCALE for t in times]
            passed = re.findall(r"\d+ passed", out.stdout)
            print(f"  {mode:9} first worker done {min(ends):5.0f} s, last {max(ends):5.0f} s, {passed}", flush=True)
