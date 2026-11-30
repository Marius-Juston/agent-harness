"""Free stand-ins for GitHub secret scanning and dependency alerts (not free on private user-owned repositories):
gitleaks as a pre-commit hook and over the whole history in CI, `uv audit` (OSV) over uv.lock, a CycloneDX SBOM per
CI run, and ruff's S (bandit) rules. The fast tests pin the configuration; the live ones (network: prek fetches
gitleaks and a Go toolchain, uv audit asks OSV, Semgrep CE fetches its pinned rules) prove each check fails on a
fixture. Semgrep covers what ruff S does not: shell scripts, workflow `run:` blocks and Dockerfiles. The fake secret is generated at
run time from a fixed seed, so this repository never holds a literal one for gitleaks to flag."""

import http.client
import http.server
import os
import random
import re
import shutil
import socket
import string
import subprocess
import threading
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import citecheck, lit, merging, netsafe, workflow
from devkit.paths import root
from tests.test_gate import (  # noqa: F401 - actions, clock and fake_integrate are fixtures
    _job,
    _last_json,
    _merged,
    actions,
    clock,
    fake_integrate,
)
from tests.test_lit import public

ROOT = root()
REAL_POPEN = subprocess.Popen  # fake_integrate replaces Popen and run; the stand-in command still runs for real
PRECOMMIT = [ROOT / ".pre-commit-config.yaml", ROOT / "template/.pre-commit-config.yaml"]
WORKFLOWS = [ROOT / ".github/workflows/ci.yml", ROOT / "template/.github/workflows/gate.yml"]
GITLEAKS = "https://github.com/gitleaks/gitleaks"
SCRATCH = "docs/research/_scratch/**"


def gitleaks_repo(config: Path) -> dict:
    repos = yaml.safe_load(config.read_text())["repos"]
    return next(r for r in repos if r["repo"] == GITLEAKS)


def check_steps(workflow: Path) -> list[dict]:
    return yaml.safe_load(workflow.read_text())["jobs"]["check"]["steps"]


def security_steps(workflow: Path) -> list[dict]:
    """The security steps inside the check job (#57: one billed job): gitleaks through the SBOM upload."""
    steps = check_steps(workflow)
    start = next(i for i, s in enumerate(steps) if "gitleaks-history" in s.get("run", ""))
    end = next(i for i, s in enumerate(steps) if s.get("uses", "").startswith("actions/upload-artifact@"))
    return steps[start : end + 1]


def step_run(workflow: Path, needle: str) -> str:
    return next(s["run"] for s in security_steps(workflow) if needle in s.get("run", ""))


def fake_token() -> str:
    """A GitHub personal access token shape gitleaks' github-pat rule matches; random, so its entropy is high."""
    rng = random.Random(15)
    return "ghp_" + "".join(rng.choice(string.ascii_letters + string.digits) for _ in range(36))


@pytest.mark.parametrize("config", PRECOMMIT, ids=lambda p: str(p.relative_to(ROOT)))
def test_gitleaks_hooks_are_pinned_in_both_configs(config):
    repo = gitleaks_repo(config)
    assert repo["rev"].startswith("v8.")
    hooks = {h.get("alias", h["id"]): h for h in repo["hooks"]}
    assert set(hooks) == {"gitleaks", "gitleaks-history"}
    assert "stages" not in hooks["gitleaks"]  # runs on every commit
    history = hooks["gitleaks-history"]
    assert history["stages"] == ["manual"]
    assert history["entry"].split()[:2] == ["gitleaks", "git"] and "--staged" not in history["entry"]
    assert "--redact" in history["entry"]  # CI logs are readable by everyone with repo access


def test_both_configs_pin_the_same_gitleaks():
    assert gitleaks_repo(PRECOMMIT[0]) == gitleaks_repo(PRECOMMIT[1])


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: str(p.relative_to(ROOT)))
def test_ci_security_steps(workflow):
    job = yaml.safe_load(workflow.read_text())["jobs"]["check"]
    assert "if" not in job  # the weekly schedule reaches the security steps
    checkout = job["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0  # the history scan needs every commit
    runs = " ".join(s.get("run", "") for s in security_steps(workflow))
    assert "-c .pre-commit-config.yaml --hook-stage manual gitleaks-history" in runs  # root config: one scan
    assert "uv audit --locked" in runs  # a stale lock fails rather than being audited as is
    assert "--format cyclonedx1.5" in runs and "--quiet" in runs  # the SBOM goes to the artifact, not the log
    semgrep = step_run(workflow, "semgrep")
    assert re.search(r"uvx semgrep@\d+\.\d+\.\d+ scan --error ", semgrep)  # pinned engine; a finding fails
    assert "--metrics=off" in semgrep
    # rules from one semgrep-rules commit: a registry ruleset (p/...) changes under an unchanged repository
    assert re.search(r"codeload\.github\.com/semgrep/semgrep-rules/tar\.gz/[0-9a-f]{40}\b", semgrep)
    assert not re.search(r"--config[ =][\"']?(p/|r/|auto\b)", semgrep)
    setup = next(s for s in job["steps"] if s.get("uses", "").startswith("astral-sh/setup-uv@"))
    assert setup["with"]["version"]  # preview features: pin uv
    assert "schedule" in yaml.safe_load(workflow.read_text())[True]  # weekly re-audit
    assert any(s.get("uses", "").startswith("actions/upload-artifact@") for s in job["steps"])
    # every check reports even when an earlier one fails, and on the weekly schedule
    assert all(s.get("if") == "${{ !cancelled() }}" for s in security_steps(workflow))


def test_the_two_security_step_lists_match():
    assert security_steps(WORKFLOWS[0]) == security_steps(WORKFLOWS[1])


@pytest.mark.parametrize("pyproject", [ROOT / "pyproject.toml", ROOT / "template/pyproject.toml.jinja"])
def test_ruff_bandit_rules_on(pyproject):
    # the template is Jinja; its [tool.ruff.lint] tables are plain TOML
    chunk = pyproject.read_text().split("[tool.ruff.lint]", 1)[1].split("\n[tool.pytest", 1)[0]
    lint = tomllib.loads("[tool.ruff.lint]" + chunk)["tool"]["ruff"]["lint"]
    assert "S" in lint["select"]
    ignores = lint["per-file-ignores"]
    assert "S101" in ignores.get("tests/**", ignores.get("**/tests/**", []))
    # never the whole family, except for throwaway research probe scripts
    whole = [path for path, rules in ignores.items() if "S" in rules]
    assert "S" not in lint.get("ignore", []) and set(whole) <= {SCRATCH}


def test_template_exempts_only_research_scratch():
    text = (ROOT / "template/pyproject.toml.jinja").read_text()
    assert f'"{SCRATCH}" = ["S"]' in text


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=repo, check=True)


@pytest.fixture
def leak_repo(tmp_path) -> Path:
    """A git repo with only this repository's gitleaks hooks, and a clean first commit."""
    repo = tmp_path / "fixture"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    cfg = {"repos": [gitleaks_repo(PRECOMMIT[0])]}
    (repo / ".pre-commit-config.yaml").write_text(yaml.safe_dump(cfg))
    (repo / "ok.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "clean")
    return repo


def _leak(repo: Path) -> None:
    """Commit a fake secret, then remove it: gone from the tree, still in history."""
    (repo / "leak.py").write_text(f'token = "{fake_token()}"\n')
    _git(repo, "add", "leak.py")
    _git(repo, "commit", "-q", "-m", "leak")  # no hooks installed in the fixture: the commit lands
    (repo / "leak.py").unlink()
    _git(repo, "commit", "-qam", "remove it")


@pytest.fixture(params=[False, True], ids=["clean", "leaked"])
def merged_tree(request, leak_repo) -> tuple[Path, bool]:
    """The tree integrate gates, with a fake secret in its history or not; built before the fakes replace git."""
    if request.param:
        _leak(leak_repo)
    return leak_repo, request.param


def _bash(cmd: str, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    full = {**os.environ, **(env or {})}
    return subprocess.run(
        ["bash", "-e", "-c", cmd], cwd=cwd, env=full, capture_output=True, text=True, timeout=600, check=False
    )


needs_uv = pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx not on PATH")


@pytest.mark.live
@needs_uv
def test_precommit_hook_fails_on_a_staged_fake_secret(leak_repo):
    prek = step_run(WORKFLOWS[0], "gitleaks-history").split(" run ")[0]  # the same pinned prek CI uses
    assert _bash(f"{prek} run gitleaks", leak_repo).returncode == 0  # nothing staged: clean
    (leak_repo / "leak.py").write_text(f'token = "{fake_token()}"\n')
    _git(leak_repo, "add", "leak.py")
    out = _bash(f"{prek} run gitleaks", leak_repo)
    assert out.returncode != 0 and "github-pat" in out.stdout + out.stderr
    assert fake_token() not in out.stdout + out.stderr  # redacted


@pytest.mark.live
@needs_uv
def test_ci_step_fails_on_a_committed_fake_secret(leak_repo):
    cmd = step_run(WORKFLOWS[0], "gitleaks-history")
    assert _bash(cmd, leak_repo).returncode == 0
    _leak(leak_repo)
    out = _bash(cmd, leak_repo)
    assert out.returncode != 0 and "github-pat" in out.stdout + out.stderr


@pytest.mark.live
@needs_uv
def test_local_ci_refuses_a_secret_in_history(merged_tree, fake_integrate, actions, capsys, monkeypatch):  # noqa: F811
    """#544: the `check` stand-in runs ci's gitleaks step, so a secret in history keeps a --local-ci merge off main.
    Git, gh and the gate are faked; the configured gitleaks command runs for real in the merged tree."""
    repo, leaked = merged_tree
    local = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["devkit"]["local_ci"]["check"]
    stand_in = [argv for argv in local if "gitleaks-history" in argv]
    assert len(stand_in) == 1
    actions["commands"]["check"] = stand_in
    fake_integrate["checks"] = [_job("check", 11)]  # Actions failed the job without running a step: billing-blocked
    fake_git, fake_run = merging.git, workflow.subprocess.run

    def git(*args, cwd=None, check=True):
        out = fake_git(*args, cwd=cwd, check=check)
        if args[:2] == ("worktree", "add"):
            shutil.copytree(repo, args[3], dirs_exist_ok=True)  # the merged tree is the fixture repo
        return out

    def run(cmd, check=False, **kw):
        if cmd not in stand_in:
            return fake_run(cmd, check=check, **kw)
        with REAL_POPEN(cmd, **kw) as proc:  # subprocess.run would reach fake_integrate's Popen
            return subprocess.CompletedProcess(cmd, proc.wait())

    monkeypatch.setattr(merging, "git", git)
    monkeypatch.setattr(workflow.subprocess, "run", run)
    code = workflow.integrate(7, harness_ok=True, dry_run=False, local_ci=True)
    out = capsys.readouterr().out
    if leaked:
        assert code == 1 and actions["statuses"] == [] and not _merged(fake_integrate["events"])
        assert _last_json(out)["outcome"] == "gate-failed" and "github-pat" in out
        assert fake_token() not in out  # redacted
    else:
        assert code == 0 and [s["context"] for s in actions["statuses"]] == ["check"], out
        assert _merged(fake_integrate["events"])


@pytest.mark.live
@needs_uv
def test_ci_audit_fails_on_a_pinned_vulnerable_dependency(tmp_path):
    cmd = step_run(WORKFLOWS[0], "uv audit")
    project = tmp_path / "vulnerable"
    project.mkdir()
    pin = 'dependencies = ["requests==2.19.0"]'  # CVE-2018-18074 and later advisories
    (project / "pyproject.toml").write_text(
        f'[project]\nname = "fixture"\nversion = "0"\nrequires-python = ">=3.13"\n{pin}\n[tool.uv]\npackage = false\n'
    )
    assert _bash("uv lock --quiet", project).returncode == 0
    out = _bash(cmd, project)
    assert out.returncode != 0 and "requests" in out.stdout + out.stderr


@pytest.mark.live
@needs_uv
def test_ci_semgrep_fails_on_a_fixture_finding(tmp_path):
    cmd = step_run(WORKFLOWS[0], "semgrep")
    project = tmp_path / "fixture"
    (project / ".github/workflows").mkdir(parents=True)
    (project / "ok.sh").write_text('#!/usr/bin/env bash\nset -euo pipefail\necho "$1"\n')
    env = {"RUNNER_TEMP": str(tmp_path / "runner")}
    out = _bash(cmd, project, env)
    assert out.returncode == 0, out.stdout + out.stderr
    (project / "split.sh").write_text('#!/usr/bin/env bash\nIFS=,\nfor f in $1; do echo "$f"; done\n')  # global IFS
    title = "${{ github.event.pull_request.title }}"  # attacker-controlled text spliced into a shell script
    (project / ".github/workflows/w.yml").write_text(
        f'on: pull_request\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo "{title}"\n'
    )
    out = _bash(cmd, project, env)
    assert out.returncode != 0
    report = "".join(out.stdout.split())  # the text report wraps long rule ids across lines
    assert "ifs-tampering" in report and "run-shell-injection" in report


# ruff S findings fixed in devkit: network fetchers take http(s) only, and XML from the network may carry no DTD
# (entity expansion attacks need one; Atom feeds never do).
@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.org/x", "data:text/plain,hi"])
def test_fetchers_refuse_non_http_schemes(url):
    status, _, body = citecheck._get(url)
    assert status == 0 and "scheme" in body
    status, _, body = lit.http_get(url, {})
    assert status == 0 and "scheme" in body


@pytest.mark.parametrize("handler", [netsafe.HttpOnlyRedirects, lit.KeepKeysOnHost])
@pytest.mark.parametrize("target", ["ftp://example.org/x", "file:///etc/passwd"])
def test_redirects_to_non_http_schemes_are_refused(handler, target):
    req = urllib.request.Request("https://example.org/a", headers={"User-Agent": "ua"})
    with pytest.raises(urllib.error.URLError, match="scheme"):
        handler(public).redirect_request(req, None, 302, "Found", {}, target)
    assert handler(public).redirect_request(req, None, 302, "Found", {}, "https://example.org/b") is not None


# Hosts, as a URL's authority names them, that a URL from a remote record or a page's meta tag must never reach (#746):
# loopback by address, by name, in the numeric forms getaddrinfo reads, percent-encoded (urllib decodes the host
# before it connects), fullwidth (IDNA folds it) and after userinfo; the private ranges; link-local and the cloud
# metadata service; site-local; unspecified; multicast; shared (CGNAT); IPv4 inside IPv6 (mapped, compatible, 6to4,
# NAT64). The first-request tests and the redirect tests all read this one table.
PRIVATE_HOSTS = ["127.0.0.1", "localhost", "LOCALHOST.", "api.localhost", "2130706433", "0x7f.0.0.1", "127.1",
                 "%31%32%37.0.0.1", "127.0.0.%31", "%6c%6f%63%61%6c%68%6f%73%74", "%6c%6fcalhost",
                 "%31%36%39.254.169.254", "ｌｏｃａｌｈｏｓｔ",
                 "１２７.0.0.1", "user:pw@127.0.0.1", "user@localhost", "10.0.0.1", "172.16.0.1",
                 "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "[::1]", "[::]", "[fe80::1]",  # noqa: S104 - a host refused, no bind
                 "[fe80::1%25eth0]", "[fc00::1]", "[fec0::1]", "[ff02::1]", "[::ffff:127.0.0.1]", "[::7f00:1]",
                 "[2002:7f00:1::]", "[64:ff9b::a9fe:a9fe]", "[64:ff9b::a00:1]"]  # fmt: skip
PUBLIC_HOSTS = ["8.8.8.8", "[2606:4700::1]", "[64:ff9b::808:808]", "[::ffff:8.8.8.8]", "example.org"]
REFUSED = r"refused host \(private address\)"


def unresolvable(host: str) -> list[str]:
    raise AssertionError(f"{host} needs no resolver")


@pytest.mark.parametrize("host", PRIVATE_HOSTS)
def test_a_private_host_is_refused_without_asking_a_resolver(host):
    for url in (f"http://{host}/x", f"https://{host}:8443/x?q=1"):
        assert netsafe.bad_host(url, unresolvable) == "refused host (private address)", url
        assert netsafe.refused(url, unresolvable) == "refused host (private address)", url


@pytest.mark.parametrize("host", PUBLIC_HOSTS)
def test_a_public_host_passes(host):
    assert netsafe.refused(f"https://{host}/x", public) is None


def test_a_name_is_refused_when_any_address_it_resolves_to_is_private_or_when_it_resolves_to_none():
    seen: list[str] = []

    def resolve(host: str) -> list[str]:
        seen.append(host)
        return {"meta.example.org": ["93.184.215.14", "169.254.169.254"], "pub.example.org": ["2606:4700::1"]}.get(
            host, []
        )

    assert netsafe.bad_host("https://meta.example.org/x", resolve) == "refused host (private address)"
    assert netsafe.bad_host("https://pub.example.org/x", resolve) is None
    # the check must not pass what it could not read (the encoded hosts once failed open this way, #746 round 1)
    assert netsafe.bad_host("https://gone.example.org/x", resolve) == "refused host (resolves to no address)"
    assert netsafe.bad_host("http://8.8.8.8/x", resolve) is None and seen == [
        f"{h}.example.org" for h in ("meta", "pub", "gone")
    ]
    assert netsafe.refused("ftp://127.0.0.1/x", resolve) == "refused URL scheme 'ftp': only http and https are fetched"
    # an IPv6 zone is no part of the address; an answer ipaddress cannot read is refused rather than guessed at
    assert netsafe.bad_host("https://zoned.example.org/x", lambda h: ["fe80::1%eth0"]) is not None
    assert netsafe.bad_host("https://odd.example.org/x", lambda h: ["not an address"]) is not None


@pytest.mark.parametrize(
    "url",
    [
        "http://[%3a%3a1]/x",
        "http://a b/x",
        "http://127.0.0.1:port/x",
        "no-scheme",
        "http:///x",
        "http://",
        "http:127.0.0.1/",
        "http:/x",
        "http:",
        "https:?x",
        "HTTP:/127.0.0.1/",
        "http:\\\\127.0.0.1/",
    ],
)
def test_a_url_urllib_cannot_read_is_refused(url):
    """A URL with no authority (no //) has Request.host None: refused as unreadable, never an AttributeError (#746
    round 2; main answered status 0 'no host given')."""
    assert netsafe.bad_host(url, unresolvable) == "refused host (unreadable)"
    why = netsafe.bad_scheme(url) or "refused host (unreadable)"  # no-scheme is refused for its scheme first
    assert netsafe.refused(url, unresolvable) == why and netsafe.http_get(url, ua="ua") == (0, {}, why)


SCHEME_FORMS = ["http:", "https:", "HTTP:", "http:/", "http:\\\\", "http://", "https://user@"]
TAILS = ["", "x", "127.0.0.1/", "[::1", "a b", "%", ":", "@", "[", "]:80", "%zz", "127.0.0.1:99999/", "\x00"]


def test_no_scheme_and_tail_combination_raises():
    for url in (head + tail for head in SCHEME_FORMS for tail in TAILS):
        assert netsafe.refused(url, public) in (None, *REASONS), url


REASONS = ("refused host (unreadable)", "refused host (private address)", "refused host (resolves to no address)")


@settings(max_examples=500, deadline=None)
@given(head=st.sampled_from(["", *SCHEME_FORMS]), tail=st.text())
def test_bad_host_never_raises_on_any_text(head, tail):
    """The fail-closed path must not crash on what a remote record or a mistyped note may hold: any text, after
    any scheme form, is a reason or None, never an exception."""
    for resolve in (public, lambda host: []):
        assert netsafe.bad_host(head + tail, resolve) in (None, *REASONS)
        why = netsafe.refused(head + tail, resolve)
        assert why is None or why in REASONS or why.startswith("refused URL scheme")


def test_a_name_no_resolver_knows_resolves_to_nothing():
    assert netsafe.addresses("") == [] and netsafe.addresses("a" * 300) == []  # a label over 63 bytes is no name


@pytest.mark.parametrize("fetch", [netsafe.http_get, netsafe.http_get_bytes])
@pytest.mark.parametrize("url", ["http://127.0.0.1:9/x", "http://localhost/x", "http://169.254.169.254/latest"])
def test_http_get_refuses_a_private_host_before_any_request(monkeypatch, fetch, url):
    monkeypatch.setattr(netsafe.OPENER, "open", lambda req, timeout: pytest.fail(f"opened {req.full_url}"))
    status, _, body = fetch(url, ua="ua")
    assert status == 0 and "refused host (private address)" in str(body)
    status, _, body = lit.http_get(url, {})
    assert status == 0 and body == "refused host (private address)"


@pytest.mark.parametrize("handler", [netsafe.HttpOnlyRedirects, lit.KeepKeysOnHost])
@pytest.mark.parametrize("host", [*PRIVATE_HOSTS, "intranet.example.org"])
def test_a_redirect_to_a_private_host_is_refused(handler, host):
    def resolve(name: str) -> list[str]:
        assert name == "intranet.example.org", f"{name} needs no resolver"
        return ["10.1.2.3"]

    req = urllib.request.Request("https://example.org/a", headers={"User-Agent": "ua"})
    with pytest.raises(urllib.error.URLError, match=f"redirect {REFUSED}"):
        handler(resolve).redirect_request(req, None, 302, "Found", {}, f"http://{host}/x")


@pytest.fixture(scope="module")
def loopback_server():
    """A server on 127.0.0.1 that records each path it is asked for and answers 302 to the Location named in the
    query (`/start?to=<url>`), else 200: (port, the paths asked)."""
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            to = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("to")
            self.send_response(302 if to else 200)
            if to:
                self.send_header("Location", urllib.parse.quote(to[0], safe=":/?=@[]%"))  # UTF-8, as a server sends it
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port, hits
    server.shutdown()


@pytest.mark.parametrize("host", PRIVATE_HOSTS)
def test_a_live_request_to_a_private_host_is_refused_and_never_reaches_it(loopback_server, host):
    """Over the real opener, nothing patched: every loopback form (port and all) is refused before a socket opens, so
    the server, which they would all reach, is never asked."""
    port, hits = loopback_server
    hits.clear()
    for fetch in (lambda u: netsafe.http_get(u, ua="ua"), lambda u: lit.http_get_bytes(u, {}, timeout=5)):
        status, _, body = fetch(f"http://{host}:{port}/direct")
        assert status == 0 and "refused host (private address)" in str(body)
    assert hits == []


@pytest.mark.parametrize("handler", [netsafe.HttpOnlyRedirects, lit.KeepKeysOnHost])
@pytest.mark.parametrize("host", PRIVATE_HOSTS)
def test_a_live_redirect_to_a_private_host_is_refused(loopback_server, handler, host):
    """Over a real socket: the test's server (opened directly, past http_get's own check) answers 302 to the private
    host on its own port; the redirect handler refuses it and the private target is never asked."""
    port, hits = loopback_server
    hits.clear()
    start = f"/start?to={urllib.parse.quote(f'http://{host}:{port}/private', safe='')}"
    with pytest.raises(urllib.error.URLError, match=f"redirect {REFUSED}"):
        urllib.request.build_opener(handler).open(f"http://127.0.0.1:{port}{start}", timeout=5)
    assert hits == [start]


@pytest.mark.parametrize("handler", [netsafe.HttpOnlyRedirects, lit.KeepKeysOnHost])
@pytest.mark.parametrize("location", ["http://[/x", "//[::1/x", "https://[::1/x", "http://[fe80::1%zz/x"])
def test_a_live_redirect_to_an_unreadable_location_is_refused_not_a_crash(loopback_server, handler, location):
    """urllib parses a Location before redirect_request sees it: a broken bracket raised ValueError out of the opener
    (and so out of http_get and full_text): such a Location is refused as unreadable (#746 round 2). One with no //
    (http:/x) is relative to the page that answered, which urljoin reads, so it is checked as that URL."""
    port, hits = loopback_server
    hits.clear()
    start = f"/start?to={urllib.parse.quote(location, safe='')}"
    with pytest.raises(urllib.error.URLError, match=r"redirect refused host \(unreadable\)"):
        urllib.request.build_opener(handler).open(f"http://127.0.0.1:{port}{start}", timeout=5)
    assert hits == [start]


# an assignment or a setattr of the opt-in: production code may only define it
OPT_IN = re.compile(r"""PRIVATE_HOSTS_OK\s*(:[^=]*)?=[^=]|["']PRIVATE_HOSTS_OK["']""")


def test_production_code_never_opts_in_to_private_hosts():
    """netsafe.PRIVATE_HOSTS_OK is the tests' opt-in for their own 127.0.0.1 servers (#746): devkit/ only defines it
    (False), and the probe catches both ways a test sets it."""
    sets = [
        f"{p.relative_to(ROOT)}: {line.strip()}"
        for p in sorted((ROOT / "devkit").rglob("*.py"))
        for line in p.read_text().splitlines()
        if OPT_IN.search(line)
    ]
    assert sets == ["devkit/netsafe.py: PRIVATE_HOSTS_OK: bool = False"]
    assert OPT_IN.search('monkeypatch.setattr(netsafe, "PRIVATE_HOSTS_OK", True)')
    assert OPT_IN.search("netsafe.PRIVATE_HOSTS_OK = True") and not OPT_IN.search("if PRIVATE_HOSTS_OK == x:")


def public_dns(host, port, *args, **kwargs):
    """getaddrinfo that puts every name at one public address: a test whose opener is faked does no DNS (#746)."""
    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.215.14", port or 0))]


def test_citecheck_fetches_through_the_guarded_opener(monkeypatch):
    seen = []

    def refuse(req, timeout):
        seen.append(req.full_url)
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    monkeypatch.setattr(netsafe.OPENER, "open", refuse)
    assert citecheck._get("https://example.org/x")[0] == 0 and seen == ["https://example.org/x"]
    assert any(isinstance(h, netsafe.HttpOnlyRedirects) for h in netsafe.OPENER.handlers)


def test_a_body_cut_short_is_a_network_failure_not_a_crash(monkeypatch):
    """A chunked body the server stops sending raises http.client.IncompleteRead, which is no OSError: it crashed
    `dev cite-check` (found on #56)."""

    class Cut:
        status, headers = 200, {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, cap):
            raise http.client.IncompleteRead(b"partial", 12)

    monkeypatch.setattr(socket, "getaddrinfo", public_dns)
    monkeypatch.setattr(netsafe.OPENER, "open", lambda req, timeout: Cut())
    status, _, body = netsafe.http_get("https://example.org/x", ua="ua")
    assert status == 0 and "IncompleteRead" in body


BOMB = '<?xml version="1.0"?><!DOCTYPE f [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><feed>&b;</feed>'


@pytest.mark.parametrize("body", [BOMB, BOMB.lower(), "<!doctype feed SYSTEM 'http://example.org/x.dtd'><feed/>"])
def test_xml_with_a_dtd_is_refused(body):
    with pytest.raises(ET.ParseError):
        netsafe.parse_xml(body)
    with pytest.raises(ET.ParseError):
        lit.parse_arxiv(body)


def test_plain_xml_still_parses():
    assert netsafe.parse_xml('<feed xmlns="http://www.w3.org/2005/Atom"/>').tag.endswith("feed")
