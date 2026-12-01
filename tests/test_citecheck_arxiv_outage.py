"""An unreachable arXiv API (#929): under CI it is a note naming each id it left unchecked, while an id with a record
in the cite cache is still checked against that record; outside CI it stays a problem."""

import json
import time

import pytest

from devkit import citecheck

VERIFIED, UNVERIFIED = "2607.00001", "2607.00002"
TITLE = "Evaluating Citation Faithfulness in Research Notes"
NOTE = (
    "# Research: x\n\n"
    f"See [{TITLE}](https://arxiv.org/abs/{VERIFIED}v1) and [Another Paper About Something Else Entirely]"
    f"(https://arxiv.org/abs/{UNVERIFIED}v1).\n"
)
ANSWERS = {
    "403": lambda url, timeout=20: (403, {}, ""),
    "timeout": lambda url, timeout=20: (0, {}, "The read operation timed out"),
    "empty feed": lambda url, timeout=20: (200, {}, ""),
}


def check(tmp_path, monkeypatch, answer, ci: bool, cached: dict | None = None):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "SLEEP", lambda s: None)
    monkeypatch.setattr(citecheck, "_get", answer)
    if ci:
        monkeypatch.setenv("CI", "true")
    else:
        monkeypatch.delenv("CI", raising=False)
    if cached is not None:
        (tmp_path / "cite-cache.json").write_text(json.dumps(cached))
    path = tmp_path / "n.md"
    path.write_text(NOTE)
    _, problems, notes = citecheck.check_notes([path], texts=lambda ident: (None, "HTTP 404"))
    return problems, notes


def stale(title: str | None) -> dict:
    """A cite-cache record older than CACHE_DAYS, so the run asks the API again."""
    return {"t": time.time() - (citecheck.CACHE_DAYS + 1) * 86400, "title": title, "version": 1}


@pytest.mark.parametrize("answer", ANSWERS)
def test_under_ci_an_outage_is_a_note_naming_each_unchecked_id(tmp_path, monkeypatch, answer):
    problems, notes = check(tmp_path, monkeypatch, ANSWERS[answer], ci=True, cached={f"arxiv:{VERIFIED}": stale(TITLE)})
    assert problems == []
    [outage] = [n for n in notes if "arXiv API unreachable" in n]
    assert outage.endswith(f"1 of 2 ids checked against the cite cache; unchecked: {UNVERIFIED}")


@pytest.mark.parametrize("answer", ANSWERS)
def test_outside_ci_an_outage_is_a_problem(tmp_path, monkeypatch, answer):
    problems, notes = check(tmp_path, monkeypatch, ANSWERS[answer], ci=False)
    assert [p for p in problems if "arXiv API unreachable" in p and f"unchecked: {VERIFIED}, {UNVERIFIED}" in p]
    assert not any("arXiv API unreachable" in n for n in notes)


def test_a_cached_record_is_still_checked_during_an_outage(tmp_path, monkeypatch):
    cached = {
        f"arxiv:{VERIFIED}": stale("A Different Paper Altogether On Other Things"),
        f"arxiv:{UNVERIFIED}": stale(None),
    }
    problems, notes = check(tmp_path, monkeypatch, ANSWERS["403"], ci=True, cached=cached)
    assert any(f"{VERIFIED}v1" in p and "does not match arXiv title" in p for p in problems)
    assert any(f"arXiv id {UNVERIFIED} does not exist" in p for p in problems)
    [outage] = [n for n in notes if "arXiv API unreachable" in n]
    assert outage.endswith("2 of 2 ids checked against the cite cache")


def test_a_verified_id_passes_and_names_no_id_unchecked(tmp_path, monkeypatch):
    cached = {f"arxiv:{VERIFIED}": stale(TITLE), f"arxiv:{UNVERIFIED}": stale("Another Paper About Something Else")}
    problems, notes = check(tmp_path, monkeypatch, ANSWERS["timeout"], ci=True, cached=cached)
    assert problems == []
    assert not any("unchecked" in n for n in notes)
    assert any("arXiv API unreachable" in n for n in notes)


@pytest.mark.parametrize("value", ["false", "FALSE", "0", "no", "", " "])
def test_a_falsy_ci_value_keeps_an_outage_a_problem(tmp_path, monkeypatch, value):
    """CI=false is not CI: only a truthy value turns the leniency on (#873)."""
    monkeypatch.setenv("CI", value)
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "SLEEP", lambda s: None)
    monkeypatch.setattr(citecheck, "_get", ANSWERS["403"])
    path = tmp_path / "n.md"
    path.write_text(NOTE)
    _, problems, notes = citecheck.check_notes([path], texts=lambda ident: (None, "HTTP 404"))
    assert any("arXiv API unreachable" in p for p in problems)
    assert not any("arXiv API unreachable" in n for n in notes)


@pytest.mark.parametrize("value", ["true", "True", "1", "yes", "YES"])
def test_a_truthy_ci_value_makes_an_outage_a_note(tmp_path, monkeypatch, value):
    monkeypatch.setenv("CI", value)
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "SLEEP", lambda s: None)
    monkeypatch.setattr(citecheck, "_get", ANSWERS["403"])
    path = tmp_path / "n.md"
    path.write_text(NOTE)
    _, problems, notes = citecheck.check_notes([path], texts=lambda ident: (None, "HTTP 404"))
    assert not any("arXiv API unreachable" in p for p in problems)
    assert any("arXiv API unreachable" in n for n in notes)
