"""The default gate never reaches GitHub: tests/conftest.py puts a `gh` first on PATH that fails the test calling it."""

from pathlib import Path

pytest_plugins = ["pytester"]

CASES = """
import shutil
import subprocess

import pytest

GH = ["gh", "issue", "list", "--limit", "2000"]


def test_swallows_the_error():
    subprocess.run(GH, check=False)


def test_clean():
    pass


def test_own_fake(monkeypatch, tmp_path):
    fake = tmp_path / "gh"
    fake.write_text("#!/bin/sh\\necho mine\\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    assert subprocess.run(GH, capture_output=True, text=True, check=True).stdout == "mine\\n"


def test_takes_the_real_one(real_gh):
    assert "no-github" not in (shutil.which("gh") or "")


@pytest.mark.live
def test_live():
    assert "no-github" not in (shutil.which("gh") or "")
"""


def test_a_test_that_runs_the_machines_gh_fails_even_when_the_code_swallows_the_error(pytester, monkeypatch):
    """Nine tests read the live board, and seven of them passed anyway: the code turned the failed read into a
    warning. Only the test that leaks fails, and the message names its call."""
    outer = Path(__file__).with_name("conftest.py")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")  # without this session's own stub
    pytester.makeconftest(outer.read_text(encoding="utf-8"))
    pytester.makeini("[pytest]\nmarkers =\n    live: needs network\n")
    pytester.makepyfile(CASES)
    out = pytester.runpytest_inprocess("-p", "no:randomly", "-p", "no:cacheprovider")
    out.assert_outcomes(passed=5, errors=1)
    out.stdout.fnmatch_lines(["*this test ran the machine's gh: gh issue list --limit 2000*"])
    out.stdout.fnmatch_lines(["ERROR *test_swallows_the_error*"])
