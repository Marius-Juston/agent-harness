import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import strategies as st

from devkit import config, paths

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "plugins/harness-ops/scripts"


def pytest_collection_modifyitems(items):
    """Build Hypothesis's Unicode tables (the utf-8 codec's and the category map) before any test draws. A fresh
    clone, as integrate gates, has no .hypothesis/ cache of them, so a process's first text() draw spent 0.5-0.8 s
    building them, and HealthCheck.too_slow counted that against whichever test drew first (#753). Hypothesis's own
    plugin collects its local constants here for the same reason (HypothesisWorks/hypothesis#4627); before the
    session starts it would warn of slow code in a conftest."""
    st.text().validate()


@pytest.fixture(autouse=True)
def _fresh_location_caches():
    """root(), common_dir() and config.get() are cached per process: a test that chdirs into a temporary repository
    (or runs integrate in one) must not leave its answers to the next test on the same worker."""
    caches = (paths.root, paths.common_dir, config.get)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


@pytest.fixture(scope="session")
def _gh_stub(tmp_path_factory) -> tuple[Path, Path]:
    """(directory holding a `gh` that only notes its arguments and fails, the file it notes them in)."""
    where = tmp_path_factory.mktemp("no-github")
    calls, stub = where / "calls", where / "bin/gh"
    stub.parent.mkdir()
    stub.write_text(f"#!/bin/sh\necho \"gh $*\" >> '{calls}'\necho 'gh: tests do not reach GitHub' >&2\nexit 1\n")
    stub.chmod(0o755)
    return stub.parent, calls


@pytest.fixture(autouse=True)
def _no_github(request, monkeypatch, _gh_stub):
    """A test that runs the machine's `gh` fails, even when the code under test swallows the error. Nine tests of the
    default gate read the live board, some with `gh issue list --limit 2000`: every gate spent the account's GraphQL
    quota, and once it was used up every gate failed on correct code. Patch `board_gh.gh` (or put a fake `gh` first
    on PATH). `live` tests and those that take `real_gh` are left alone."""
    if request.node.get_closest_marker("live"):
        yield
        return
    stub, calls = _gh_stub
    calls.unlink(missing_ok=True)
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
    yield
    if calls.exists():
        pytest.fail(f"this test ran the machine's gh: {calls.read_text().strip()}", pytrace=False)


@pytest.fixture
def real_gh(monkeypatch, _no_github, _gh_stub) -> None:
    """The machine's own `gh`, for a test that runs it without the network."""
    path = os.environ["PATH"].split(os.pathsep)
    monkeypatch.setenv("PATH", os.pathsep.join(p for p in path if p != str(_gh_stub[0])))


@pytest.fixture
def hook():
    """Run a hook script with a JSON payload: (exit code, stdout, stderr)."""

    def run(name: str, payload: dict | str, env: dict | None = None):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        cmd = [sys.executable, str(HOOKS / name)] if name.endswith(".py") else ["bash", str(HOOKS / name)]
        out = subprocess.run(cmd, input=data, capture_output=True, text=True, env=env, timeout=30, check=False)
        return out.returncode, out.stdout, out.stderr

    return run


@pytest.fixture
def ros_like_site(tmp_path) -> Path:
    """A PYTHONPATH entry like a sourced ROS (#372): a pytest entry-point plugin whose import fails."""
    site = tmp_path / "ros-site"
    info = site / "broken_plugin-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: broken-plugin\nVersion: 1.0\n")
    (info / "entry_points.txt").write_text("[pytest11]\nbroken = broken_plugin\n")
    (site / "broken_plugin.py").write_text("import lark_that_is_not_installed\n")
    return site
