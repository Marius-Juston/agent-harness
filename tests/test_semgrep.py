"""The gate's semgrep stage (#952): local_ci's semgrep step, run by `dev check` on the branch's changed files."""

import contextlib
import io
import json
import re
import subprocess
import tarfile
import tomllib
from pathlib import Path
from types import FunctionType, SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import config, gate, paths, semgrep
from devkit.paths import root

LOCAL_CI = tomllib.loads((root() / "pyproject.toml").read_text())["tool"]["devkit"]["local_ci"]
# the template is Jinja; its local_ci table is plain TOML
_TABLE = (root() / "template/pyproject.toml.jinja").read_text().split("[tool.devkit.local_ci]", 1)[1].split("\n[", 1)[0]
TEMPLATE_LOCAL_CI = tomllib.loads("[tool.devkit.local_ci]" + _TABLE)["tool"]["devkit"]["local_ci"]
STEP = semgrep.step_text(LOCAL_CI) or ""  # this repository has one (a test below checks it)
COMMIT = "a" * 40
BAD_SH = "#!/usr/bin/env bash\nx=$1\nrm -rf $x/foo\n"  # unquoted-variable-expansion-in-command
RULE = "bash.lang.correctness.unquoted-variable-expansion-in-command"


def _sh(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def _pyproject(step: str | None) -> str:
    """A pyproject whose local_ci check runs `step` (none: no semgrep step)."""
    argvs = [["env", "RUNNER_TEMP={tmpdir}", "bash", "-ec", step]] if step else [["true"]]
    lines = ",\n".join("    [" + ", ".join(json.dumps(a) for a in argv) + "]" for argv in argvs)
    return f'[project]\nname = "fixture"\nversion = "0"\n\n[tool.devkit.local_ci]\ncheck = [\n{lines},\n]\n'


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A git repo on main with this repository's semgrep step, a feature branch checked out, state under tmp."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "git", "init", "-q", "-b", "main")
    _sh(r, "git", "config", "user.email", "t@t")
    _sh(r, "git", "config", "user.name", "t")
    (r / "pyproject.toml").write_text(_pyproject(STEP))
    (r / "ok.sh").write_text('#!/usr/bin/env bash\necho "$1"\n')
    _sh(r, "git", "add", ".")
    _sh(r, "git", "commit", "-q", "-m", "init")
    _sh(r, "git", "checkout", "-q", "-b", "feature")
    monkeypatch.setattr(paths, "common_dir", lambda: tmp_path / "common")
    monkeypatch.setattr(
        semgrep.config, "get", lambda: config.parse(tomllib.loads((r / "pyproject.toml").read_text())["tool"]["devkit"])
    )
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return r


def _commit(repo: Path, files: dict[str, str]) -> str:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _sh(repo, "git", "add", ".")
    _sh(repo, "git", "commit", "-q", "-m", "change")
    return subprocess.run(
        ["git", "merge-base", "HEAD", "main"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


def _rules_tarball(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class FakeSemgrep:
    """subprocess.run for the scan: records each argv, answers with `results` as semgrep --json would."""

    def __init__(self, results=(), code=None, stdout=None):
        self.calls, self.results, self.code, self.stdout = [], list(results), code, stdout

    def __call__(self, argv, cwd):
        self.calls.append(argv)
        report = {"results": self.results, "paths": {"scanned": ["a.sh"]}, "errors": []}
        code = self.code if self.code is not None else (1 if self.results else 0)
        out = self.stdout if self.stdout is not None else json.dumps(report)
        return subprocess.CompletedProcess(argv, code, out, "semgrep: boom\n")


@pytest.fixture
def fake_rules(monkeypatch, tmp_path):
    rules = tmp_path / "rules" / semgrep.RULES_DIR
    rules.mkdir(parents=True)
    monkeypatch.setattr(semgrep.shutil, "which", lambda name: f"/bin/{name}" if name == "uvx" else None)
    return lambda spec: rules


# Reading the step.
@pytest.mark.parametrize("local_ci", [LOCAL_CI, TEMPLATE_LOCAL_CI], ids=["repo", "template"])
def test_the_repo_and_template_steps_parse_to_the_pinned_engine_and_rule_directories(local_ci):
    spec = semgrep.parse_step(semgrep.step_text(local_ci) or "")  # "" fails parse_step: no step
    assert spec.argv[:3] == ("uvx", "semgrep@1.186.0", "scan") and "--error" in spec.argv
    assert [spec.argv[i + 1] for i, a in enumerate(spec.argv) if a == "--config"] == [
        "$rules/bash",
        "$rules/yaml/github-actions",
        "$rules/dockerfile",
        "$rules/generic/ci",
    ]
    assert re.fullmatch(r"[0-9a-f]{40}", spec.commit) and spec.commit in spec.url


def test_no_semgrep_step_is_none():
    assert semgrep.step_text({"check": [["uv", "audit"]], "plugin": []}) is None
    assert semgrep.step_text({}) is None


URL = f"https://codeload.github.com/semgrep/semgrep-rules/tar.gz/{COMMIT}"


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "tarball"),
        ("uvx semgrep@1 scan .", "tarball"),
        (f"curl {URL}\n", "scan"),
        (f'curl {URL}\nsemgrep@1 scan --config "$rules/bash" .', "uvx"),
        (f'curl {URL}\nuvx semgrep@1 scan --config "$rules/bash" src', "target"),
        (f'curl {URL}\nuvx semgrep@1 scan --config "$HOME/bash" .', "variable"),
        (f'curl {URL}\nuvx semgrep@1 scan --config "$rules/bash .', "parse"),
        (f"curl {URL}\nuvx semgrep@1;rm scan .", "uvx"),
        (f"curl {URL.replace(COMMIT, 'main')}\nuvx semgrep@1 scan .", "tarball"),
    ],
)
def test_a_step_of_another_shape_is_refused_with_the_reason(text, why):
    with pytest.raises(ValueError, match=why):
        semgrep.parse_step(text)


def test_a_continued_scan_line_and_braced_rules_variable_parse():
    spec = semgrep.parse_step(f'curl {URL}\nuvx semgrep@1.2.3 scan --error \\\n  --config "${{rules}}/bash" . # all\n')
    assert spec.argv == ("uvx", "semgrep@1.2.3", "scan", "--error", "--config", "${rules}/bash")


# The command.
def test_scan_argv_puts_the_rules_dir_for_rules_and_anchors_each_include():
    spec = semgrep.parse_step(STEP)
    argv = semgrep.scan_argv(spec, Path("/r/semgrep-rules"), ["a b.sh", "x/br[1]*?.sh", "trail "])
    assert "/r/semgrep-rules/bash" in argv and not any("$" in a for a in argv)
    assert argv[-1] == "." and "--json" in argv
    includes = [argv[i + 1] for i, a in enumerate(argv) if a == "--include"]
    assert includes == ["/a b.sh", "/x/br\\[1\\]\\*\\?.sh", "/trail\\ "]
    assert "--include" not in semgrep.scan_argv(spec, Path("/r"), None)


@given(st.text(min_size=1, max_size=40))
def test_an_include_is_the_path_with_only_glob_syntax_escaped(path):
    pattern = semgrep.scan_argv(semgrep.Spec(URL, COMMIT, ("uvx", "semgrep@1", "scan")), Path("/r"), [path])[-2]
    assert pattern.startswith("/")
    assert re.sub(r"\\(.)", r"\1", pattern[1:], flags=re.S) == path  # unescaping gives the path back
    assert not re.search(r"(?<!\\)[*?\[\]]", re.sub(r"\\\\", "", pattern))  # no glob character left unescaped


# The report.
def test_rule_ids_lose_the_rules_directory_path_as_local_cis_do():
    assert semgrep.rule_id(f"home.u.repo..git.devkit.semgrep.{COMMIT}.semgrep-rules.{RULE}") == RULE
    assert semgrep.rule_id(f"tmp.x.semgrep-rules.{RULE}") == RULE
    assert semgrep.rule_id("custom.rule") == "custom.rule"


def test_findings_name_path_line_rule_and_a_short_message():
    long = "word " * 60
    report = {
        "results": [
            {"path": "a.sh", "start": {"line": 3}, "check_id": f"x.semgrep-rules.{RULE}", "extra": {"message": long}}
        ]
    }
    [line] = semgrep.findings(report)
    assert line.startswith(f"a.sh:3: {RULE}: word word") and line.endswith("...")
    assert len(line.split(f"{RULE}: ", 1)[1]) == 160
    assert semgrep.findings({}) == []


# The rules.
def test_rules_are_fetched_once_and_only_the_configured_top_directories_unpacked(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "common_dir", lambda: tmp_path / "common")
    top = f"semgrep-rules-{COMMIT}"
    body = _rules_tarball(
        {f"{top}/bash/r.yaml": "rules: []\n", f"{top}/python/p.yaml": "rules: []\n", f"{top}/LICENSE": "x"}
    )
    calls = []

    def fetch(url, **kw):
        calls.append(url)
        return 200, {}, body

    spec = semgrep.parse_step(STEP.replace(semgrep.parse_step(STEP).commit, COMMIT))
    rules = semgrep.rules_dir(spec, fetch)
    assert rules.name == semgrep.RULES_DIR and (rules / "bash/r.yaml").is_file()
    assert not (rules / "python").exists() and not (rules / "LICENSE").exists()
    assert semgrep.rules_dir(spec, fetch) == rules and len(calls) == 1


def test_rules_that_cannot_be_fetched_or_unpacked_raise_and_leave_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "common_dir", lambda: tmp_path / "common")
    spec = semgrep.Spec(URL, COMMIT, ("uvx", "semgrep@1", "scan", "--config", "$rules/bash"))
    with pytest.raises(RuntimeError, match="not fetched"):
        semgrep.rules_dir(spec, lambda url, **kw: (0, {}, b"offline"))
    with pytest.raises(RuntimeError, match=r"not fetched.*404"):
        semgrep.rules_dir(spec, lambda url, **kw: (404, {}, b""))
    with pytest.raises(RuntimeError, match="not unpacked"):
        semgrep.rules_dir(spec, lambda url, **kw: (200, {}, b"not a tarball"))
    escape = _rules_tarball({"top/bash/../../../evil": "x"})
    with pytest.raises(RuntimeError, match="not unpacked"):
        semgrep.rules_dir(spec, lambda url, **kw: (200, {}, escape))
    assert not (tmp_path / "evil").exists()
    left = (tmp_path / "common/devkit/semgrep" / COMMIT).rglob("*")
    assert [p for p in left if p.is_file() or p.name.startswith(("rules-", semgrep.RULES_DIR))] == []


def test_a_config_of_the_whole_rules_directory_unpacks_every_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "common_dir", lambda: tmp_path / "common")
    body = _rules_tarball({"top/bash/r.yaml": "rules: []\n", "top/python/p.yaml": "rules: []\n"})
    for config_arg in ("$rules", "${rules}/"):
        spec = semgrep.Spec(URL, COMMIT, ("uvx", "semgrep@1", "scan", "--config", config_arg))
        rules = semgrep.rules_dir(spec, lambda url, **kw: (200, {}, body))
        assert (rules / "bash/r.yaml").is_file() and (rules / "python/p.yaml").is_file()


def test_two_steps_at_one_commit_each_get_every_directory_they_name(tmp_path, monkeypatch):
    """#953 review round 1: the unpacked rules were keyed by commit alone, so a step adding a --config at the same
    commit found the narrower copy, and semgrep exited 7 on the missing directory on every later run."""
    monkeypatch.setattr(paths, "common_dir", lambda: tmp_path / "common")
    body = _rules_tarball({"top/bash/r.yaml": "", "top/dockerfile/d.yaml": "", "top/python/p.yaml": ""})
    fetch = lambda url, **kw: (200, {}, body)  # noqa: E731

    def step(*configs):
        return semgrep.Spec(URL, COMMIT, ("uvx", "semgrep@1", "scan", *[x for c in configs for x in ("--config", c)]))

    narrow = semgrep.rules_dir(step("$rules/bash"), fetch)
    wide = semgrep.rules_dir(step("$rules/bash", "$rules/dockerfile/x"), fetch)
    assert (wide / "dockerfile/d.yaml").is_file() and (wide / "bash/r.yaml").is_file()
    assert not (narrow / "dockerfile").exists() and not (wide / "python").exists()
    assert semgrep.rules_dir(step("$rules/dockerfile/x", "$rules/bash"), fetch) == wide  # same set, any order
    assert (semgrep.rules_dir(step("$rules"), fetch) / "python/p.yaml").is_file()


# What is scanned.
def test_targets_are_the_changed_files_with_odd_names_kept(project):
    names = {"a b.sh": BAD_SH, "ünï.sh": BAD_SH, "semi;rm $x.sh": BAD_SH, "d/new.yml": "a: 1\n"}
    base = _commit(project, names)
    (project / "ok.sh").unlink()  # deleted: nothing to scan
    assert semgrep.targets(STEP, base, project) == sorted(names)


def test_the_whole_tree_is_scanned_without_a_base_or_when_the_step_or_semgrepignore_changed(project):
    base = _commit(project, {"a.sh": BAD_SH})
    assert semgrep.targets(STEP, None, project) is None
    assert semgrep.targets(STEP.replace("--error", "--error --verbose"), base, project) is None
    _commit(project, {".semgrepignore": "x/\n"})
    assert semgrep.targets(STEP, base, project) is None
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, capture_output=True, text=True).stdout.strip()
    (project / "b.sh").write_text(BAD_SH)  # from a base that has .semgrepignore
    _sh(project, "git", "add", "b.sh")
    _sh(project, "git", "rm", "-q", ".semgrepignore")
    _sh(project, "git", "commit", "-qm", "drop")
    assert semgrep.targets(STEP, base, project) is None  # deleted counts too


def test_the_whole_tree_is_scanned_for_a_base_git_cannot_diff_or_too_many_changed_files(project, monkeypatch):
    base = _commit(project, {"a.sh": BAD_SH, "b.sh": BAD_SH})
    monkeypatch.setattr(semgrep, "_base_step", lambda base, cwd: STEP)
    assert semgrep.targets(STEP, "0" * 40, project) is None
    assert semgrep.targets(STEP, base, project) == ["a.sh", "b.sh"]
    monkeypatch.setattr(semgrep, "MAX_INCLUDES", 1)
    assert semgrep.targets(STEP, base, project) is None


@pytest.mark.parametrize("pyproject", [None, "not = [toml", "[project]\nname = 'x'\n"])
def test_a_base_without_a_readable_step_scans_the_whole_tree(project, pyproject):
    if pyproject is None:
        _sh(project, "git", "rm", "-q", "pyproject.toml")
    else:
        (project / "pyproject.toml").write_text(pyproject)
    _sh(project, "git", "commit", "-qam", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, capture_output=True, text=True).stdout.strip()
    assert semgrep.targets(STEP, base, project) is None


def test_the_whole_tree_key_covers_every_tracked_file_and_differs_from_a_changed_files_key(project):
    spec = semgrep.parse_step(STEP)
    whole = semgrep.cache_key(spec, None, project)
    assert whole != semgrep.cache_key(spec, ["ok.sh", "pyproject.toml"], project)
    (project / "ok.sh").write_text(BAD_SH)  # tracked, not in any changed list
    assert semgrep.cache_key(spec, None, project) != whole


# The stage.
def test_no_semgrep_step_runs_nothing_and_passes(project, monkeypatch):
    monkeypatch.setattr(semgrep.config, "get", lambda: SimpleNamespace(local_ci={"check": [["true"]]}))
    ran = semgrep.check_semgrep(None, project)
    assert ran.ok and "no semgrep step" in ran.notes[0]


def test_under_ci_the_stage_leaves_the_scan_to_cis_own_step(project, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    ran = semgrep.check_semgrep(None, project)
    assert ran.ok and "GitHub Actions" in ran.warnings[0] and "1 warning(s)" in ran.line()
    monkeypatch.delenv("GITHUB_ACTIONS")
    monkeypatch.setenv("CI", "1")  # a CI variable in a local shell does not skip the scan

    def offline(spec):
        raise RuntimeError("semgrep rules not fetched")

    ran = semgrep.check_semgrep(None, project, rules=offline)  # reached the fetch: the scan was not skipped
    assert not ran.ok and "--local-ci` would fail" in ran.problems[0] and not ran.warnings


def test_an_unreadable_step_fails_the_stage(project, monkeypatch):
    monkeypatch.setattr(
        semgrep.config, "get", lambda: SimpleNamespace(local_ci={"check": [["bash", "-c", "semgrep scan src"]]})
    )
    ran = semgrep.check_semgrep(None, project)
    assert not ran.ok and "cannot be read" in ran.problems[0]


def test_a_finding_fails_the_stage_with_its_rule_id_and_a_pass_is_cached(project, fake_rules, monkeypatch):
    base = _commit(project, {"bad.sh": BAD_SH})
    hit = {"path": "bad.sh", "start": {"line": 3}, "check_id": f"p.semgrep-rules.{RULE}", "extra": {"message": "m"}}
    fake = FakeSemgrep([hit])
    ran = semgrep.check_semgrep(base, project, rules=fake_rules, scan=fake)
    assert not ran.ok and ran.problems[0] == f"bad.sh:3: {RULE}: m" and "nosemgrep" in ran.problems[-1]
    assert fake.calls[0][0] == "/bin/uvx" and "/bad.sh" in fake.calls[0]
    fake.results = []
    assert semgrep.check_semgrep(base, project, rules=fake_rules, scan=fake).ok
    cached = semgrep.check_semgrep(base, project, rules=fake_rules, scan=fake)
    assert cached.notes == ["cached pass for 1 changed file(s)"] and cached.checked == 1  # the scan's count
    assert len(fake.calls) == 2  # the third run reused the pass
    (project / "bad.sh").write_text(BAD_SH + "# edited\n")  # new contents: scanned again
    semgrep.check_semgrep(base, project, rules=fake_rules, scan=fake)
    assert len(fake.calls) == 3


def test_an_unchanged_branch_scans_nothing(project, fake_rules, monkeypatch):
    fake = FakeSemgrep()
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, capture_output=True, text=True).stdout.strip()
    ran = semgrep.check_semgrep(base, project, rules=fake_rules, scan=fake)
    assert ran.ok and fake.calls == [] and "no changed file" in ran.notes[0]


@pytest.mark.parametrize(
    ("fake", "why"),
    [
        (FakeSemgrep(code=2), "exited 2: semgrep: boom"),
        (FakeSemgrep(stdout="not json"), "exited 0"),
        (FakeSemgrep(code=1), "exited 1 with no finding"),
    ],
)
def test_a_semgrep_error_fails_the_stage_and_is_not_cached(project, fake_rules, monkeypatch, fake, why):
    base = _commit(project, {"a.sh": BAD_SH})
    for _ in range(2):
        ran = semgrep.check_semgrep(base, project, rules=fake_rules, scan=fake)
        assert not ran.ok and why in ran.problems[0]
    assert len(fake.calls) == 2


def test_rules_or_uvx_missing_fail_the_stage_as_local_ci_would(project, monkeypatch, fake_rules):
    base = _commit(project, {"a.sh": BAD_SH})
    monkeypatch.setattr(semgrep.shutil, "which", lambda name: None)
    assert "uvx not found" in semgrep.check_semgrep(base, project, rules=fake_rules).problems[0]

    def offline(spec):
        raise RuntimeError("semgrep rules not fetched")

    assert "--local-ci` would fail" in semgrep.check_semgrep(base, project, rules=offline).problems[0]


def test_a_scan_that_times_out_fails_the_stage(project, fake_rules, monkeypatch):
    base = _commit(project, {"a.sh": BAD_SH})

    def slow(argv, cwd):
        raise subprocess.TimeoutExpired(argv, semgrep.TIMEOUT_S)

    assert "did not finish" in semgrep.check_semgrep(base, project, rules=fake_rules, scan=slow).problems[0]


def test_the_gate_runs_the_semgrep_stage():
    assert any(
        isinstance(s, FunctionType) and "check_semgrep" in s.__code__.co_names for s in gate.stages(False, {}, None)
    )


# End to end, with the network and the pinned engine (#952's DONE WHEN): the gate fails on a committed .sh with an
# unquoted expansion, naming the rule id the local_ci step reports for the same tree.
@pytest.mark.live
def test_dev_check_fails_on_an_unquoted_expansion_with_the_rule_id_local_ci_reports(
    project, monkeypatch, capsys, tmp_path
):
    base = _commit(project, {"tools/run.sh": BAD_SH})
    monkeypatch.chdir(project)
    paths.root.cache_clear()
    monkeypatch.setattr(gate, "clean_bytecode", lambda: True)
    monkeypatch.setattr(gate, "gate_lock", lambda *a, **k: contextlib.nullcontext())
    real = gate.stages(False, {}, base)
    monkeypatch.setattr(
        gate, "stages", lambda *a: [s for s in real if isinstance(s, FunctionType) and "semgrep" in s.__code__.co_names]
    )
    try:
        assert gate.check({}, use_cache=False) == 1
    finally:
        paths.root.cache_clear()
    out = capsys.readouterr().out
    assert f"tools/run.sh:3: {RULE}:" in out and "RESULT: failed" in out
    local = subprocess.run(
        ["bash", "-ec", STEP],
        cwd=project,
        env={**__import__("os").environ, "RUNNER_TEMP": str(tmp_path / "runner")},
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    assert local.returncode != 0
    assert f"{semgrep.RULES_DIR}.{RULE}" in "".join(local.stdout.split())  # the text report wraps long ids
