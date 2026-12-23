"""Pytest plugin of the gate's parallel runs (gate.pytest_cmd): the slowest tests start first, and idle workers steal.

xdist's default mode hands out chunks in the collected order, so a slow test late in it starts when the other workers
are about to run dry (docs/research/gate-speed.md, section 6). The gate's history holds what each test took:
the controller reads it once and sends it to every worker, because xdist refuses a run whose workers order the tests
differently, and another gate may replace the file at any moment. Only the order changes, never what is selected.
A project that sets --dist itself keeps its mode and its order.
"""

import heapq
import json
import math
import statistics
from collections import defaultdict
from collections.abc import Generator, Sequence
from pathlib import Path

import pytest

RUNS = 10  # newest recorded runs whose median counts: one run on a busy machine does not decide
SHARE = 50  # a test over 1/50 of one worker's even share is dealt out; below that, stealing evens the workers out
KEY = "devkit_durations"  # in xdist's workerinput
DURATIONS = pytest.StashKey[dict[str, float]]()


def durations(lines: Sequence[str]) -> dict[str, float]:
    """The median seconds of each test (its gate.junit_tests id) over history lines; an unreadable part counts not."""
    seen = defaultdict(list)
    for line in lines:
        try:
            tests = json.loads(line)["tests"].items()
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
        for name, result in tests:
            seconds = result[1] if isinstance(result, list) and len(result) == 2 else None
            if isinstance(seconds, int | float) and seconds is not True and 0 < seconds < math.inf:
                seen[name].append(seconds)
    return {name: statistics.median(took) for name, took in seen.items()}


def history_id(nodeid: str) -> str:
    """The id gate.junit_tests gives a node id: `tests/test_a.py::TestB::test_c[x]` -> `tests.test_a.TestB::test_c[x]`."""
    address, bracket, params = nodeid.partition("[")
    path, *names = address.split("::")
    where = path.removesuffix(".py").replace("/", ".")
    return "::".join([".".join([where, *names[:-1]]), *names[-1:]]) + bracket + params


def plan(took: Sequence[float], workers: int) -> list[int]:
    """The order of tests that take `took` seconds, for xdist's worksteal mode, which gives each worker one of
    `workers` equal blocks and later moves tests from the end of a block. Each slow test goes to the block with the
    least slow work so far, slowest first; the others fill the blocks up in their old order, so neighbours still share
    their module's fixtures."""
    total = len(took)
    sizes = [total * (w + 1) // workers - total * w // workers for w in range(workers)]
    slow = [i for i in range(total) if took[i] > sum(took) / workers / SHARE]
    blocks: list[list[int]] = [[] for _ in range(workers)]
    free = [(0.0, w) for w in range(workers) if sizes[w]]
    for i in sorted(slow, key=lambda i: -took[i]):
        load, w = heapq.heappop(free)
        blocks[w].append(i)
        if len(blocks[w]) < sizes[w]:
            heapq.heappush(free, (load + took[i], w))
    dealt = set(slow)
    rest = iter([i for i in range(total) if i not in dealt])
    return [
        i
        for block, size in zip(blocks, sizes, strict=True)
        for i in block + [next(rest) for _ in range(size - len(block))]
    ]


def recorded() -> dict[str, float]:
    """durations() of this machine's history, or nothing outside a repository or without a readable history."""
    from devkit import gate, paths

    try:
        text = Path(paths.state_dir(), gate.HISTORY_FILE).read_text(encoding="utf-8")
    except (OSError, RuntimeError, UnicodeDecodeError):
        return {}
    return durations(text.splitlines()[-RUNS:])


@pytest.hookimpl(wrapper=True)
def pytest_cmdline_main(config: pytest.Config) -> Generator[None, object, object]:
    """Before xdist's own hook turns "no mode chosen" into load."""
    option = config.option
    chosen = getattr(option, "dist", None) != "no" or option.distload or option.usepdb
    if getattr(option, "numprocesses", None) and not chosen:
        option.dist = "worksteal"
        config.stash[DURATIONS] = recorded()
    return (yield)


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node) -> None:
    """On the controller, for each worker it starts, a crashed one's replacement included."""
    if DURATIONS in node.config.stash:
        node.workerinput[KEY] = node.config.stash[DURATIONS]


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """In each worker, after -m, -k and the other plugins chose the tests."""
    sent = getattr(config, "workerinput", {})
    if known := sent.get(KEY):
        order = plan([known.get(history_id(item.nodeid), 0.0) for item in items], sent["workercount"])
        items[:] = [items[i] for i in order]
