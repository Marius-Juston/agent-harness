"""The harness-ops plugin and its marketplace: what Claude Code loads must exist, and the texts must use the names
Claude Code gives plugin components (code.claude.com/docs/en/plugins/components)."""

import json
import re
import shlex
import shutil
import subprocess
import sys

import pytest

from devkit import board, checks, frontmatter, setup
from devkit.paths import root

PLUGIN = root() / "plugins/harness-ops"
AGENTS = sorted(p.stem for p in (PLUGIN / "agents").glob("*.md"))


def test_the_marketplace_lists_the_plugin_under_its_manifest_name():
    market = json.loads((root() / ".claude-plugin/marketplace.json").read_text())
    manifest = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())
    entry = next(p for p in market["plugins"] if p["name"] == manifest["name"])
    assert (root() / entry["source"]).resolve() == PLUGIN.resolve()
    assert market["name"] == "agent-harness" and manifest["name"] == "harness-ops"


def test_the_plugin_has_the_seven_agents_and_three_skills():
    assert AGENTS == ["architect", "builder", "research-auditor", "researcher", "reviewer", "suite-auditor", "tester"]
    assert sorted(p.parent.name for p in (PLUGIN / "skills").glob("*/SKILL.md")) == ["harness", "lead", "research"]


@pytest.mark.parametrize("agent", ["builder", "tester", "researcher"])
def test_the_agents_that_run_commands_are_told_never_to_wrap_a_blocked_one(agent):
    """#392: a worker put a denied install in a committed script and ran it; the gate's install check backs this."""
    _, body = frontmatter.read(PLUGIN / f"agents/{agent}.md")
    assert re.search(r"Never wrap a denied or guarded command .* in a script, subprocess or alias: ask the lead", body)


def test_the_reviewer_blocks_an_install_allowlist_entry_the_owner_did_not_approve():
    _, body = frontmatter.read(PLUGIN / "agents/reviewer.md")
    rules = next(x for x in body.splitlines() if x.startswith("4. **Rules**"))
    assert "install-allowlist entry the owner did not approve (Blocking)" in rules


@pytest.mark.parametrize("agent", ["architect", "suite-auditor"])
def test_the_read_only_agents_get_read_tools_only(agent):
    """#113, #114: the consolidation review and the suite audit propose and never edit; Bash is held read-only by
    guard_bash.py (READ_ONLY_AGENTS)."""
    meta, _ = frontmatter.read(PLUGIN / f"agents/{agent}.md")
    assert meta is not None
    assert [t.strip() for t in str(meta["tools"]).split(",")] == ["Read", "Grep", "Glob", "Bash"]
    assert not {"disallowedTools", "permissionMode", "hooks"} & set(meta)


def test_every_hook_script_exists_and_is_executable():
    data = json.loads((PLUGIN / "hooks/hooks.json").read_text())
    commands = [h["command"] for groups in data["hooks"].values() for g in groups for h in g["hooks"]]
    assert len(commands) >= 7
    for cmd in commands:
        rel = re.search(r"\$\{CLAUDE_PLUGIN_ROOT\}\"?/(\S+)", cmd).group(1)
        target = PLUGIN / rel
        assert target.is_file() and target.stat().st_mode & 0o111, rel
    assert all((PLUGIN / "hooks" / m).is_file() for m in data["modules"])


# Hooks run as `#!/usr/bin/env python3`, the host's interpreter (#370): a sample payload per script, run under the
# oldest Python they promise.
MIN_PYTHON = tuple(
    int(x)
    for x in re.search(r"^MIN_PYTHON = \((\d+), (\d+)\)", (PLUGIN / "scripts/guard_bash.py").read_text(), re.M).groups()
)
HOOK_PAYLOADS = {
    "guard_bash.py": {"tool_name": "Bash", "tool_input": {"command": "ls"}},
    "uv_add_guard.py": {"tool_name": "Bash", "tool_input": {"command": "ls"}},
    "read_guard.py": {"tool_name": "Read", "tool_input": {"file_path": "a.py"}},
    # a path with a secret hint, so file_guard imports guard_bash under the minimum Python too
    "file_guard.py": {"tool_name": "Read", "tool_input": {"file_path": "/x/.config/uv/uv.toml"}},
    "edit_guard.py": {"tool_name": "Edit", "tool_input": {"file_path": "a.py", "old_string": "x", "new_string": "y"}},
    "lint_after_edit.py": {"tool_name": "Edit", "tool_input": {"file_path": "a.py"}},
    "completion_gate.py": {"hook_event_name": "SubagentStop", "agent_type": "harness-ops:builder"},
    "read_receipt.py": {
        "tool_name": "Bash",
        "tool_input": {"command": "uv run dev lit read 2607.00001 --section 3.2"},
        "tool_response": {"stdout": "3.2 Results\nwords", "stderr": ""},
    },
}


@pytest.fixture(scope="module")
def min_python() -> str:
    """The oldest supported interpreter, from uv (downloaded once). No skip when uv cannot get it: a skipped check
    would pass silently."""
    want = ".".join(map(str, MIN_PYTHON))
    find = ["uv", "python", "find", "--no-project", want]
    out = subprocess.run(find, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        subprocess.run(["uv", "python", "install", want], capture_output=True, check=False, timeout=300)
        out = subprocess.run(find, capture_output=True, text=True, check=False)
    assert out.returncode == 0, f"no Python {want} for the hook tests: run `uv python install {want}` ({out.stderr})"
    return out.stdout.strip()


def _repo(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    (tmp_path / "a.py").write_text("x = 1\n")
    return tmp_path


def _under(python: str, script: str, payload: dict, cwd) -> subprocess.CompletedProcess:
    data = json.dumps(payload | {"cwd": str(cwd)})
    cmd = [python, str(PLUGIN / "scripts" / script)]
    return subprocess.run(cmd, input=data, cwd=cwd, capture_output=True, text=True, timeout=60, check=False)


def test_every_python_hook_has_a_sample_payload():
    assert {p.name for p in (PLUGIN / "scripts").glob("*.py")} == set(HOOK_PAYLOADS)


def test_the_bound_on_a_waiting_command_runs_under_the_minimum_python(min_python):
    runner = str(PLUGIN / "scripts/hooklib/bounded_wait.py")
    done = subprocess.run(
        [min_python, runner, "60", "bash", "-c", "exit 7"], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 7, done.stderr


def test_the_stated_minimum_python_agrees_with_dev_doctor():
    assert MIN_PYTHON == setup.HOOK_PYTHON


@pytest.mark.parametrize("script", sorted(HOOK_PAYLOADS))
def test_every_python_hook_runs_under_the_minimum_python(script, min_python, tmp_path):
    out = _under(min_python, script, HOOK_PAYLOADS[script], _repo(tmp_path))
    assert out.returncode == 0, out.stderr


@pytest.mark.parametrize(("status", "code"), [("NOT FOUND", 2), ("OK", 0)])
def test_uv_add_guard_still_runs_the_gates_under_the_minimum_python(status, code, min_python, tmp_path):
    repo = _repo(tmp_path)
    dev = repo / ".venv/bin/dev"
    dev.parent.mkdir(parents=True)
    gates = {"G1": "FAIL (not on PyPI)"} if status != "OK" else {}
    dev.write_text(f"#!/bin/sh\necho '{json.dumps({'candidates': [{'status': status, 'gates': gates}]})}'\n")
    dev.chmod(0o755)
    command = " ".join(["uv", "add", "no-such-pkg-zq"])
    (repo / "pyproject.toml").write_text('[project]\nname = "app"\n')
    out = _under(min_python, "uv_add_guard.py", {"tool_name": "Bash", "tool_input": {"command": command}}, repo)
    assert out.returncode == code, out.stderr
    if code == 0:  # no tomllib and no venv python to read pyproject with: the hook says the names went to PyPI
        assert "no tomllib" in out.stdout


def test_uv_add_guard_under_the_minimum_python_reads_pyproject_with_the_venvs_python(min_python, tmp_path):
    """No tomllib before 3.11: the project venv's Python reads pyproject, so a workspace member is not sent to PyPI
    as an unknown name (and refused)."""
    repo = _repo(tmp_path)
    (repo / "pyproject.toml").write_text('[project]\nname = "app"\n[tool.uv.sources]\nmylib = { workspace = true }\n')
    venv = repo / ".venv/bin"
    venv.mkdir(parents=True)
    (venv / "python").symlink_to(sys.executable)
    (venv / "dev").write_text('#!/bin/sh\necho \'{"candidates": [{"status": "NOT FOUND", "gates": {}}]}\'\n')
    (venv / "dev").chmod(0o755)
    command = " ".join(["uv", "add", "mylib"])
    out = _under(min_python, "uv_add_guard.py", {"tool_name": "Bash", "tool_input": {"command": command}}, repo)
    assert out.returncode == 0, out.stderr
    assert "no tomllib" not in out.stdout


@pytest.mark.parametrize(("version", "ok"), [("3.10", True), ("3.13", True), ("3.9", False), ("", False), ("x", False)])
def test_doctor_judges_the_host_python3_against_the_hook_minimum(version, ok):
    assert setup.hook_python(version)[0] is ok


@pytest.mark.parametrize(
    "path", sorted((PLUGIN / "skills").glob("*/SKILL.md")) + sorted((PLUGIN / "agents").glob("*.md"))
)
def test_texts_name_plugin_agents_with_their_namespace(path):
    """A plugin agent is `harness-ops:<name>`; a bare `builder` in a spawn instruction would not resolve."""
    _, body = frontmatter.read(path)
    bare = [m for m in re.findall(r"`([a-z-]+)`", body) if m in AGENTS]
    bare += re.findall(r"subagent_type: (?!harness-ops:)([a-z-]+)", body)
    assert not bare, f"{path.name}: write harness-ops:{bare[0]}"


def test_plugin_agents_use_no_field_claude_code_ignores_in_a_plugin(monkeypatch):
    for p in (PLUGIN / "agents").glob("*.md"):
        meta, _ = frontmatter.read(p)
        assert not set(meta) & checks.PLUGIN_AGENT_IGNORED, p.name


def test_the_gate_flags_an_ignored_plugin_agent_field(monkeypatch, tmp_path):
    from devkit import config

    (tmp_path / "plug/.claude-plugin").mkdir(parents=True)
    (tmp_path / "plug/.claude-plugin/plugin.json").write_text('{"name": "plug"}')
    (tmp_path / "plug/agents").mkdir()
    (tmp_path / "plug/agents/a.md").write_text("---\nname: a\ndescription: d\npermissionMode: plan\n---\nbody\n")
    monkeypatch.setattr(checks, "root", lambda: tmp_path)
    monkeypatch.setattr(config, "get", lambda: config.Config(surface=["plug"]))
    ran = checks.check_surface()
    assert ran.checked == 1 and any("ignored in a plugin agent" in p for p in ran.problems)


@pytest.mark.skipif(shutil.which("claude") is None, reason="Claude Code is not installed")
@pytest.mark.parametrize("target", [".", "plugins/harness-ops"])
def test_claude_plugin_validate_passes(target):
    out = subprocess.run(
        ["claude", "plugin", "validate", "--strict", target], cwd=root(), capture_output=True, text=True, check=False
    )
    assert out.returncode == 0 and "Validation passed" in out.stdout, out.stdout + out.stderr


def test_every_plugin_agent_bounds_its_turns():
    for p in (PLUGIN / "agents").glob("*.md"):
        meta, _ = frontmatter.read(p)
        assert isinstance(meta.get("maxTurns"), int) and meta["maxTurns"] > 0, p.name


# #259: every agent pins its effort, so one /effort in the lead no longer moves every worker. Values from
# harness-efficiency.md §3, judged for one model on one date: a model change means re-measuring them (#82).
EFFORT = {
    "architect": "high",
    "builder": "medium",
    "research-auditor": "high",
    "researcher": "high",
    "reviewer": "medium",
    "suite-auditor": "medium",
    "tester": "high",
}
EFFORT_JUDGED = re.compile(r"^effort: (\S+) +# judged for Opus 5\.5 on 2026-10-19 \(harness-efficiency\.md §3\)$", re.M)


def test_every_plugin_agent_sets_its_effort_and_the_model_it_was_judged_for():
    texts = {p.stem: p.read_text(encoding="utf-8") for p in (PLUGIN / "agents").glob("*.md")}
    assert {n: frontmatter.split(t)[0].get("effort") for n, t in texts.items()} == EFFORT
    assert {n: EFFORT_JUDGED.findall(t) for n, t in texts.items()} == {n: [e] for n, e in EFFORT.items()}
    assert set(EFFORT.values()) <= set(checks.EFFORTS)


@pytest.mark.parametrize("agent", ["architect", "builder", "suite-auditor", "tester"])
def test_agents_that_read_or_change_the_tree_run_in_a_worktree(agent):
    """#153: the read-only reviews read the default branch, not the lead's checkout mid-integration."""
    meta, _ = frontmatter.read(PLUGIN / f"agents/{agent}.md")
    assert meta.get("isolation") == "worktree"


def test_the_research_skill_takes_its_question_as_arguments():
    meta, body = frontmatter.read(PLUGIN / "skills/research/SKILL.md")
    assert meta.get("argument-hint") and "$ARGUMENTS" in body


def test_the_lead_skill_documents_cross_repo_dispatch():
    """#170: the pattern tested in test_hooks.py (cross_repo) is the one the lead is told to use."""
    _, body = frontmatter.read(PLUGIN / "skills/lead/SKILL.md")
    assert "Another repository's issue" in body and "prefix every command with cd <abs path> &&" in body


def test_the_lead_skill_dispatch_escalates_effort_in_order():
    """#259: the escalation ladder lives in section 4 (Dispatch), in the order high, xhigh, fable."""
    _, body = frontmatter.read(PLUGIN / "skills/lead/SKILL.md")
    dispatch = body.split("## 4. Dispatch", 1)[1].split("\n## ", 1)[0]
    rungs = [dispatch.find(s) for s in ("`high`", "`xhigh`", "`model: fable`")]
    assert -1 not in rungs and rungs == sorted(rungs), rungs
    # a resume keeps the old effort, so escalation is a respawn; the log covers the first dispatch too
    assert "gate failure" in dispatch and "respawn one level up" in dispatch
    assert "Log every dispatch: `board beat" in dispatch


def test_the_lead_skill_resumes_from_dev_status_resume():
    """#388: section 5 (Resume) points the lead to the per-worktree respawn prompts."""
    _, body = frontmatter.read(PLUGIN / "skills/lead/SKILL.md")
    resume = body.split("## 5. Resume", 1)[1].split("\n## ", 1)[0]
    assert "`uv run dev status --resume`" in resume and "SendMessage its prompt" in resume


def test_the_lead_skill_preloads_dev_status_without_aborting():
    _, body = frontmatter.read(PLUGIN / "skills/lead/SKILL.md")
    cmds = checks.INJECTION.findall(body)
    assert any("dev status" in c for c in cmds)
    assert all(c.rstrip().endswith("|| true") for c in cmds)


# #347: the review agents' findings live in their PR review, so their hand-back is a pointer to it.
HAND_BACK_LINES = {"reviewer": "5", "research-auditor": "5"}


@pytest.mark.parametrize("agent", AGENTS)
def test_every_agent_body_states_the_one_hand_back_contract(agent):
    """#263: one limit, stated in each agent body because the plugin travels without HARNESS.md, and one order with
    what needs the lead first (docs/research/harness-efficiency.md change 8)."""
    _, body = frontmatter.read(PLUGIN / "agents" / f"{agent}.md")
    assert re.findall(r"at most (\d+) lines", body) == [HAND_BACK_LINES.get(agent, "25")]
    heads = [body.find(f"**{h}**") for h in ("Blocked on me", "Changed", "Found")]
    assert -1 not in heads and heads == sorted(heads), heads


def test_the_harness_skill_watches_each_agents_own_hand_back_limit():
    text = (PLUGIN / "skills/harness/SKILL.md").read_text()
    assert "hand-backs over the agent's own line limit" in text
    assert not re.search(r"hand-backs over \d+", text)


def test_the_builder_sends_the_pr_body_as_a_heredoc_with_nothing_piped_after_it():
    """#261: a pipe after `dev pr` (`2>&1 | tail`) is refused by worktree isolation 105 of 106 times."""
    _, body = frontmatter.read(PLUGIN / "agents/builder.md")
    finish = body.split("## Finish", 1)[1]
    assert "--summary - <<'EOF'" in finish and "nothing piped after" in finish
    assert "`| tail` makes worktree isolation refuse the call" in finish


TAGS = ("Blocking", "Nit", "Pre-existing", "Follow-up")


@pytest.mark.parametrize("agent", ["reviewer", "research-auditor"])
def test_review_agents_tag_every_finding_and_only_blocking_sends_back(agent):
    """#260: report every finding, tagged, because a "report only high severity" prompt makes the model report less;
    only Blocking returns the PR, so nits stop costing fix resumes and confirmation rounds (harness-efficiency.md §4,
    change 5)."""
    _, body = frontmatter.read(PLUGIN / "agents" / f"{agent}.md")
    assert all(f"**{t}**" in body for t in TAGS)
    assert "Report every finding" in body and "only report" not in body.lower()
    assert "Only **Blocking** findings send" in body and "At most 3 **Nit**" in body
    assert "no confirmation round" in body
    # a re-review starts from what changed; the builder's map says which push fixed what
    assert "since the last reviewed SHA" in body and "fix-to-finding map" in body
    assert "not the whole PR" not in body
    # round 3 blocked by any finding, new or old: question the approach instead of another fix list
    assert "From round 3, any Blocking finding" in body and "**reconsider the approach**" in body


def test_the_reviewer_re_review_follows_the_changed_symbols_and_widens_on_risky_fixes():
    """#260 review: a diff-only re-review misses fixes whose effect is outside the diff (config, constants, prompts,
    data, a deleted check) and round-1 code a later round re-thinks."""
    _, body = frontmatter.read(PLUGIN / "agents/reviewer.md")
    line = body.split("since the last reviewed SHA", 1)[1].split("\n", 1)[0]
    assert "`uv run dev code refs`" in line
    assert "Widen to the whole PR" in line
    assert all(w in line for w in ("config", "constants", "prompts", "data", "deletes a check", "round-1 code"))


def test_each_blocking_finding_leaves_a_probe_the_builder_commits_and_every_fix_push_reruns():
    """#257: of 51 later review rounds that did not pass, 22 were bugs the previous fix introduced and 13 more
    instances of a class already flagged (harness-efficiency.md change 2; r2-review-convergence.md F2, F5). A class
    name and a runnable probe per Blocking finding, committed as a test and rerun before each fix push, targets both."""
    _, reviewer = frontmatter.read(PLUGIN / "agents/reviewer.md")
    blocking = reviewer.split("- **Blocking**", 1)[1].split("\n", 1)[0]
    assert "bug class" in blocking and "runnable probe" in blocking
    assert all(w in blocking for w in ("table", "generator", "command", "every instance"))
    assert "A re-review reruns the earlier rounds' probes." in reviewer
    _, builder = frontmatter.read(PLUGIN / "agents/builder.md")
    method = builder.split("## Method", 1)[1].split("\n## ", 1)[0]
    line = next(x for x in method.splitlines() if "probe" in x)
    assert "commit its probe as a test" in line and "every instance of its class" in line
    assert "rerun every earlier round's probe before pushing the fix" in line


def test_the_auditor_re_audit_rechecks_the_recommendation_on_changed_claims():
    _, body = frontmatter.read(PLUGIN / "agents/research-auditor.md")
    line = body.split("since the last reviewed SHA", 1)[1].split("\n", 1)[0]
    assert "re-checks the Recommendation" in line


def test_the_lead_skill_carries_the_review_verdict_contract():
    """#260: the lead acts on the tags, skips confirmation rounds after nit-only fixes (security re-reviews any code
    change), and escalates after round 3 instead of merging an open blocker."""
    _, body = frontmatter.read(PLUGIN / "skills/lead/SKILL.md")
    loop = body.split("## 2. Close the loop first", 1)[1].split("\n## ", 1)[0]
    assert all(t in loop for t in TAGS)
    # a project reviewer (a security reviewer) may not tag: its findings must not slip through as non-blocking
    assert "Only Blocking or untagged findings return the PR" in loop and "at most 3 Nits" in loop
    assert "resume the worker for fixes" in loop and "fix-to-finding map" in loop
    # #347 review B2: board feedback hides a review older than the last commit, so the re-reviewer gets its URL
    assert "passing round number, last reviewed SHA and earlier review URLs" in loop
    assert "no confirmation round" in loop
    assert "a project's security reviewer, if any, re-reviews any code change" in loop
    assert "file the rest as issues" in loop
    assert "reconsider the approach" in loop and "never merge with an open Blocking finding" in loop


def _review_command(agent: str) -> str:
    """The review command an agent body gives, with its placeholders filled as a real round would."""
    _, body = frontmatter.read(PLUGIN / "agents" / f"{agent}.md")
    [block] = re.findall(r"```bash\n(gh pr review .*?)```", body, re.S)
    return block.replace("<pr>", "50").replace("<N>", "2").replace("<sha>", "0123abc")


@pytest.mark.parametrize("agent", ["reviewer", "research-auditor"])
def test_review_agents_post_one_comment_review_headed_by_the_verdict_board_feedback_parses(agent, hook, tmp_path):
    """#347: one COMMENT review per pass (no inline threads: integrate refuses unresolved ones, and any agent on the
    owner's account could resolve them), headed by the verdict line `board feedback` shows whole, and a 5-line
    hand-back carrying its URL (issue-pr-automation.md §3.1)."""
    _, body = frontmatter.read(PLUGIN / "agents" / f"{agent}.md")
    cmd = _review_command(agent)
    first, *rest = cmd.splitlines()
    assert first.startswith("gh pr review 50 --comment --body-file - <<'VERDICT_END'") and rest[-1] == "VERDICT_END"
    assert rest[0] == "Verdict: merge|send back|reconsider, round 2, 0123abc"
    assert "no inline threads" in body.lower() and "review URL" in body
    # a quoted heredoc keeps findings data: a backtick in `--body "..."` would run as a command
    # and a finding line reading EOF (review nit 3 on #354) does not end the body early
    findings = (
        "- **Blocking** a.py:1: the worker ran `git push --force origin main` and `cat .env`; $(touch pwned)\nEOF"
    )
    for verdict in ("merge", "send back", "reconsider"):
        line = f"Verdict: {verdict}, round 2, 0123abc"
        assert board.VERDICT.fullmatch(line)
        real = cmd.replace(rest[0], line).replace("\nVERDICT_END", f"\n{findings}\nVERDICT_END")
        code, _, err = hook("guard_bash.py", {"tool_input": {"command": real}, "agent_type": f"harness-ops:{agent}"})
        assert code == 0, err
        # what gh reads on stdin, with gh stubbed to print it: the whole body, and nothing in it ran
        out = subprocess.run(["bash", "-c", f"gh() {{ cat; }}\n{real}"], cwd=tmp_path, capture_output=True, text=True)
        assert out.returncode == 0 and out.stdout == "\n".join([line, *rest[1:-1], findings]) + "\n"
        assert not (tmp_path / "pwned").exists()


def test_the_research_audit_loop_reads_the_auditors_posted_verdict():
    """#347 review B2: the research skill audits before a PR exists, so the auditor posts on the issue and the
    researcher is sent that comment's URL; the old accept/return words are gone."""
    _, skill = frontmatter.read(PLUGIN / "skills/research/SKILL.md")
    audit = skill.split("## 3. Audit", 1)[1].split("\n## ", 1)[0]
    assert 'On "send back"' in audit and "comment URL" in audit and "gh issue view <n> --comments" in audit
    assert '"return"' not in audit and "accept after" not in audit
    _, auditor = frontmatter.read(PLUGIN / "agents/research-auditor.md")
    assert "its PR if one is open" in auditor and "`gh issue comment <issue> --body-file -`" in auditor


def test_the_lead_relays_a_short_pointer_to_the_review_and_posts_no_review_text():
    """#347: 155 lead comments copied a reviewer's verdict onto 164 PRs and 193 findings messages averaged 1,052
    characters (issue-pr-automation.md §3.1); the author reads the review itself through `board feedback`/`brief`."""
    _, body = frontmatter.read(PLUGIN / "skills/lead/SKILL.md")
    loop = body.split("## 2. Close the loop first", 1)[1].split("\n## ", 1)[0]
    assert "pointer of at most 200 characters" in loop and "post no review text yourself" in loop
    [pointer] = re.findall(r"`(PR #<pr> round <N>: .*?)`", loop)
    url = "https://github.com/Marius-Juston/agent-harness/pull/1234#pullrequestreview-3456789012"
    filled = pointer.replace("<pr>", "1234").replace("<N>", "3").replace("<review URL>", url)
    assert "<" not in filled and len(filled) <= 200, (len(filled), filled)
    assert "board feedback" in filled


# #256: a tool schema is re-read on every call whether the agent uses it or not (harness-efficiency.md, change 1).
# In 410 worker runs Artifact was called 4 times, Skill 3 and Agent never. The builder keeps Skill because HARNESS.md
# sends harness-file work through the harness skill.
WITHHELD = {
    "builder": {"Agent", "Artifact"},
    "researcher": {"Agent", "Artifact", "Skill"},
    "tester": {"Agent", "Artifact", "Skill"},
}


@pytest.mark.parametrize("agent", sorted(WITHHELD))
def test_the_workers_withhold_the_tools_they_never_call(agent):
    meta, _ = frontmatter.read(PLUGIN / f"agents/{agent}.md")
    assert "tools" not in meta  # an allowlist would also drop the MCP tools researchers use; trim the pool instead
    assert {t.strip() for t in str(meta["disallowedTools"]).split(",")} == WITHHELD[agent]


def test_the_research_skill_defaults_to_depth_with_an_owner_override():
    """#84: researchers were 50 % of spend and round runs cost about $3-4 each (harness-efficiency.md §2), so the
    default is 3 researchers x 2 rounds; 'wide' is the owner's override and enumeration questions may fan out to 8."""
    _, skill = frontmatter.read(PLUGIN / "skills/research/SKILL.md")
    skill = " ".join(skill.split())
    assert "3 researchers and 2 rounds" in skill
    assert "'wide'" in skill and "5 researchers and 3 rounds" in skill and "enumeration question" in skill
    assert re.search(r"enumeration question[^.]*up to 8", skill)
    stop = skill.split("**Stop or loop.**", 1)[1].split(" ## ", 1)[0]
    assert "only if the last round's N > 0, and only once" in stop and "4 rounds" not in stop
    assert "round limit is reached" in stop and "the contrarian is one of them" in skill
    assert "(in the question or the issue)" in skill and "keeps the default rounds" in skill


def test_the_gaps_file_counts_what_changed_and_what_is_new():
    _, skill = frontmatter.read(PLUGIN / "skills/research/SKILL.md")
    gap = skill.split("**Gap pass.**", 1)[1].split("\n4. ", 1)[0]
    assert "`findings that changed the recommendation: N, new primary sources: M`" in gap
    assert "`single-source`" in gap


def test_the_gap_pass_snowballs_the_accepted_papers_in_one_call():
    """#618: `dev lit snowball` (#591) ranks candidates from all accepted papers at once; refs and cited-by stay for
    one paper's own links."""
    _, skill = frontmatter.read(PLUGIN / "skills/research/SKILL.md")
    gap = " ".join(skill.split("**Gap pass.**", 1)[1].split("\n4. ", 1)[0].split())
    assert "`uv run dev lit snowball <accepted ids>`" in gap
    assert "`uv run dev lit refs <id>`" in gap and "`uv run dev lit cited-by <id>`" in gap


def test_the_research_audit_runs_a_second_cycle_only_after_send_back():
    """#84: verifier strictness alone moved unsupported-citation rates from about 3 % to 18 % on identical outputs,
    so a second audit mostly re-rolls the verifier; it runs only when the first one sent the note back."""
    _, skill = frontmatter.read(PLUGIN / "skills/research/SKILL.md")
    audit = skill.split("## 3. Audit", 1)[1].split("\n## ", 1)[0]
    assert "re-reads the flagged sources" in audit and "one second audit" in audit and "2 cycles" not in audit


def test_the_researcher_quotes_and_locates_each_recommendation_driving_claim():
    """#84: a recommendation-driving claim carries a verbatim quote with its locator and two independent sources,
    or the `single-source` tag (DRNOISE)."""
    _, body = frontmatter.read(PLUGIN / "agents/researcher.md")
    rule = next(x for x in body.splitlines() if "recommendation-driving claim" in x)
    assert "verbatim quote" in rule and "locator" in rule
    assert "two independent sources" in rule and "`single-source`" in rule


def test_the_auditor_checks_quote_locator_and_sources_and_re_reads_the_cited_section():
    """#413: each recommendation-driving claim needs a verbatim quote, a locator and two independent sources or a
    `single-source` tag. #512: the auditor re-reads the cited section of the paper, never only its abstract."""
    _, body = frontmatter.read(PLUGIN / "agents/research-auditor.md")
    sample = body.split("\n2. ", 1)[1].split("\n3. ", 1)[0]
    check = next(x for x in sample.splitlines() if "verbatim quote" in x)
    assert "a locator" in check and "two independent sources" in check and "`single-source`" in check
    read = next(x for x in sample.splitlines() if "re-read" in x)
    assert "never only the abstract" in read and "outline first" in read and "dev lit read <id> --section" in read
    assert "never curl or WebFetch" in read
    assert "quote problem is a finding" in body


def test_the_researcher_reads_the_outline_then_the_cited_section_and_tags_abstract_only():
    """#512: owner, 2026-11-19: agents must read papers, not abstracts, token-cheaply: outline, then one section."""
    _, body = frontmatter.read(PLUGIN / "agents/researcher.md")
    read = next(x for x in body.splitlines() if "**Read papers, not abstracts.**" in x)
    assert "get_paper_outline" in read and "uv run dev lit read <id>" in read and "read_paper_section" in read
    rule = next(x for x in body.splitlines() if "recommendation-driving claim" in x)
    assert "any SOURCED claim on a paper" in rule and "§3.2" in rule and "`abstract-only`" in rule
    assert "The abstract backs no number, method or limitation" in rule


def test_the_research_skill_says_what_reconsider_means_within_two_audits():
    """#413: the auditor's round-3 'reconsider' cannot fire under the skill's two-audit maximum, so the second audit
    is told it is the last round, and the skill says what the researcher and the lead then do."""
    _, skill = frontmatter.read(PLUGIN / "skills/research/SKILL.md")
    audit = " ".join(skill.split("## 3. Audit", 1)[1].split("\n## ", 1)[0].split())
    assert "told it is the last round, so its Blocking findings mean 'reconsider'" in audit
    assert "On 'reconsider', the researcher drops failed claims or relabels them BELIEVED" in audit
    assert "the lead asks the owner before integrating a changed Recommendation" in audit


# #727: a numeric claim is written from quotes of the values it depends on. Li et al. 2026's +14.8 recall came from a
# prompt naming the specific outcomes to extract, over a baseline that already was a generic field list
# (reading-due-diligence.md §3.4), so the targets come from the claim, never from a fixed list of kinds. They are open
# questions: a verifier agrees with yes/no questions whether right or wrong (§3.3, Dhuliawala et al. 2024).
# 'Avoid inaccuracy' prompts raised overgeneralisation (§3.5), so neither text asks for accuracy.
BASELINE_KINDS = ("design", "population", "limitation", "interval", "effect size", "study type")


@pytest.mark.parametrize(
    ("rel", "derived"),
    [
        ("agents/researcher.md", "derive from the claim you mean to write the values it depends on"),
        ("skills/research/SKILL.md", "the researcher derives each numeric claim's own questions"),
    ],
)
def test_a_numeric_claim_reads_for_its_own_open_questions_and_is_written_from_their_quotes(rel, derived):
    _, body = frontmatter.read(PLUGIN / rel)
    text = " ".join(body.split())
    at = text.find("as open questions")
    start = text.rfind(". ", 0, at) if at >= 0 else 0
    end = text.find(" the claim", text.find("then write", max(at, 0)))
    rule = text[start : end + len(" the claim")] if at >= 0 and end >= 0 else ""
    assert derived in rule and re.search(r"(not a|no) fixed field list", rule)
    question = re.search(r"\"([^\"]+\?)\"|: ([^\"]+\?)", rule)  # one worked example, asked as an open question
    assert question and not re.match(
        r"(is|are|does|do|did|was|were|has|have|can) ", next(filter(None, question.groups()))
    )
    assert sum(kind in rule for kind in BASELINE_KINDS) <= 1, "a fixed list of field kinds is the baseline"
    assert re.search(r"[Qq]uotes? each answer, then writes? the claim", rule)  # the quote first, then the claim
    assert "yes/no" not in body and "accura" not in body.lower()


def _invocations(text: str) -> list[list[str]]:
    """Each backticked `uv run dev ...` invocation that names a placeholder (`<n>`, `<slug>`): a command an agent copies
    and fills in, not a bare command name. Placeholders get a sample value; the shell part (`<<'EOF'`, a pipe) is cut."""
    out = []
    for cmd in re.findall(r"`uv run dev ([^`]+)`", text):
        if "<" not in cmd.split(" <<")[0] or "..." in cmd.replace('"..."', "") or "|" in cmd.split(" ", 2)[1]:
            continue
        cmd = re.split(r" <<| \| | 2>", cmd)[0]
        cmd = re.sub(r"<(n|pr)>", "1", cmd)
        out.append(shlex.split(re.sub(r"<[^>]+>", "x", cmd)))
    return out


def test_every_dev_invocation_in_the_plugin_texts_parses(capsys):
    """#727 review: a trim cut `research new <slug> --title "..." --issue <n>` to a form argparse rejects (--title is
    required). Every filled-in invocation an agent can copy must parse with devkit's own parser."""
    from devkit import cli

    parser, bad = cli.build(), []
    for f in sorted(PLUGIN.rglob("*.md")):
        for args in _invocations(f.read_text()):
            try:
                parser.parse_args(args)
            except SystemExit as e:
                if e.code:
                    bad.append(f"{f.relative_to(PLUGIN)}: {' '.join(args)}")
    assert not bad, bad


def test_the_invocation_probe_sees_a_missing_required_flag():
    args = _invocations("`uv run dev research new <slug>` and `uv run dev pr <n> --summary - <<'EOF'`")
    assert args == [["research", "new", "x"], ["pr", "1", "--summary", "-"]]


def test_the_architect_starts_from_dev_arch_before_any_deep_analysis():
    """#660: `dev arch` (#527) measures contracts, the largest cycle, hotspots and the ceiling; step 1 works from it."""
    _, body = frontmatter.read(PLUGIN / "agents/architect.md")
    step1 = " ".join(body.split("1. **Measure.**", 1)[1].split("\n2. ", 1)[0].split())
    assert "`uv run dev arch`" in step1
    assert all(w in step1 for w in ("contracts", "largest import cycle", "hotspots", "ceiling"))
    assert "before any deep analysis" in step1


def test_the_builder_splits_a_module_near_the_arch_ceiling_in_its_own_issue():
    """#660: #612, #623 and #640 each met the 1,000-LOC ceiling only when the gate refused."""
    _, body = frontmatter.read(PLUGIN / "agents/builder.md")
    text = " ".join(body.split())
    assert "`uv run dev arch` LOC ceiling" in text
    assert "split it in its own issue" in text and "never raise the ceiling or its pin without the owner" in text


@pytest.mark.parametrize("agent", ["reviewer", "research-auditor"])
def test_review_templates_end_with_the_reviewed_by_line_required_reviews_matches(agent):
    """#660: integrate (#391) ignores a verdict review that does not name its agent; one merge was refused so."""
    lines = _review_command(agent).splitlines()
    assert lines[-2] == f"Reviewed by harness-ops:{agent}."


def test_the_lead_skill_names_required_reviews_and_the_verdict_format():
    _, body = frontmatter.read(PLUGIN / "skills/lead/SKILL.md")
    loop = " ".join(body.split("## 2. Close the loop first", 1)[1].split("\n## ", 1)[0].split())
    assert "`required_reviews`" in loop
    assert "`Verdict: merge, round <N>, <sha>`" in loop and "`Reviewed by <agent>.`" in loop


def test_the_harness_skill_measures_a_research_skill_change_with_the_research_eval():
    """#660: `dev eval research` (#590, #619) is the known-answer measurement of research-skill changes."""
    _, body = frontmatter.read(PLUGIN / "skills/harness/SKILL.md")
    evals = " ".join(body.split("## Evals", 1)[1].split("\n## ", 1)[0].split())
    assert "**Research skill**" in evals and "`uv run dev eval research --label <name>`" in evals
    assert "`--compare A B`" in evals
