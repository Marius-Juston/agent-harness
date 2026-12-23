"""devkit/slowfirst.py: the gate's parallel runs start the slowest tests first and never change which tests run."""

import json
import subprocess
import sys

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import gate, slowfirst

SECONDS = st.floats(min_value=0, max_value=1e4, allow_nan=False)


@given(st.lists(SECONDS, max_size=200), st.integers(1, 20))
def test_the_plan_only_reorders_and_starts_each_block_with_a_slowest_test(took, workers):
    order = slowfirst.plan(took, workers)
    assert sorted(order) == list(range(len(took)))
    if len(took) >= workers and len(set(took)) == len(took):
        # xdist's worksteal gives worker w the tests from len * w // workers on (its _send_tests loop)
        slowest = sorted(range(len(took)), key=lambda i: -took[i])[:workers]
        slow = {i for i in slowest if took[i] > sum(took) / workers / slowfirst.SHARE}
        assert slow <= {order[len(took) * w // workers] for w in range(workers)}


def test_the_plan_deals_slow_tests_to_the_least_loaded_block_and_keeps_the_others_in_order():
    took = [0, 0, 0, 30, 0, 20, 0, 40, 0, 10]
    assert slowfirst.plan(took, 2) == [7, 9, 0, 1, 2, 3, 5, 4, 6, 8]
    assert slowfirst.plan([0] * 5, 2) == [0, 1, 2, 3, 4]
    assert slowfirst.plan([], 3) == []


def test_a_block_full_of_slow_tests_takes_no_more():
    assert slowfirst.plan([9, 1, 1, 1], 2) == [0, 3, 1, 2]


@pytest.mark.parametrize(
    "nodeid, name",
    [
        ("tests/test_a.py::test_b", "tests.test_a::test_b"),
        ("tests/x/test_a.py::TestB::TestC::test_d[1-é]", "tests.x.test_a.TestB.TestC::test_d[1-é]"),
        ("tests/test_a.py::test_b[a/b.py::c[0]]", "tests.test_a::test_b[a/b.py::c[0]]"),
        ("README.md", "README.md"),
        ("", ""),
    ],
)
def test_history_id(nodeid, name):
    assert slowfirst.history_id(nodeid) == name


def test_durations_are_medians_and_skip_what_is_malformed():
    def line(**tests):
        return json.dumps({"at": 1, "tests": tests})

    bad = ["", "{", "[]", "null", "3", '{"at":1}', '{"tests":[1]}', '{"tests":null}', "[" * 100_000]
    odd = line(a=["passed"], b="passed", c=None, d=["passed", "1"], e=["passed", True], f=["passed", -1.0])
    huge = '{"tests":{"g":["passed",NaN],"h":["passed",Infinity],"i":["passed",0]}}'
    good = [line(x=["passed", 1.0], y=["failed", 7]), line(x=["passed", 9.0]), line(x=["passed", 2.0])]
    assert slowfirst.durations([*bad, odd, huge, *good]) == {"x": 2.0, "y": 7}


SUITE = """
import os, pathlib, time
import pytest

@pytest.mark.parametrize("i", range(40))
def test_one(i):
    out = pathlib.Path(__file__).parent / "ran" / os.environ["PYTEST_XDIST_WORKER"]
    out.parent.mkdir(exist_ok=True)
    with out.open("a") as f:
        f.write(f"{i}\\n")
    time.sleep(0.05)
    assert i != 7

@pytest.mark.slow
def test_left_out():
    pass
"""


def run(folder, *args, history=None, ini="", shuffle="no:randomly"):
    """The gate's own command on a 40-test project of 4 workers: (its output, per worker the tests in run order)."""
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    (folder / "pytest.ini").write_text(f"[pytest]\nmarkers =\n    slow: x\n    live: x\n{ini}")
    (folder / "test_s.py").write_text(SUITE)
    if history is not None:
        state = folder / ".git/devkit"
        state.mkdir()
        (state / gate.HISTORY_FILE).write_bytes(history)
    cmd = [*gate.pytest_cmd(["test_s.py"], n=4), "-p", shuffle, "-v", *args]
    done = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, check=False)
    ran = [[int(x) for x in f.read_text().split()] for f in sorted((folder / "ran").iterdir())]
    assert sorted(i for w in ran for i in w) == list(range(40)), done.stdout + done.stderr
    assert "1 failed, 39 passed" in done.stdout  # the failing test still fails, the slow-marked one stays out
    return done.stdout, ran


def recorded(**seconds):
    tests = {f"test_s::test_one[{k[1:]}]": ["passed", v] for k, v in seconds.items()}
    return json.dumps({"at": 1, "tests": tests}).encode() + b"\n"


@pytest.mark.parametrize("shuffle", ["no:randomly", "no:cacheprovider"])
def test_a_real_run_starts_the_slowest_recorded_tests_first_one_per_worker(tmp_path, shuffle):
    history = recorded(t39=90.0, t38=80.0, t37=70.0, t20=60.0, t5=0.01)
    out, ran = run(tmp_path, history=history, shuffle=shuffle)
    assert ("--randomly-seed" in out) == (shuffle != "no:randomly")
    assert "WorkStealingScheduling" in out
    assert {w[0] for w in ran} == {39, 38, 37, 20}


@pytest.mark.parametrize("history", [None, b"", b"{\n\xff\xfe", b'{"tests":3}\n'])
def test_without_a_usable_history_the_tests_keep_their_order(tmp_path, history):
    out, ran = run(tmp_path, history=history)
    assert "WorkStealingScheduling" in out
    assert {w[0] for w in ran} == {0, 10, 20, 30}


@pytest.mark.parametrize("args, ini", [(["--dist", "loadfile"], ""), ([], "addopts = --dist=loadfile\n"), (["-d"], "")])
def test_a_project_that_chose_its_mode_keeps_it_and_its_order(tmp_path, args, ini):
    out, ran = run(tmp_path, *args, history=recorded(t39=90.0), ini=ini)
    assert "WorkStealingScheduling" not in out
    assert 39 not in {w[0] for w in ran}


def test_the_history_outside_a_repository_is_empty(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert slowfirst.recorded() == {}


def test_one_worker_runs_without_the_plugin(tmp_path):
    cmd = gate.pytest_cmd(["tests"], n=1)
    assert "devkit.slowfirst" not in cmd and "-n" not in cmd
    assert cmd[0] == sys.executable
