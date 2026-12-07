"""#940: a merged `feat` PR that changes non-test code files a `type:test` item for harness-ops:tester, through single
integrate and a train alike (`integrate.tester_item`). GitHub is faked: `board_state.new` or `gh issue create`."""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import board_gh, board_state, config, integrate, train, workflow
from tests.test_merge_hygiene import commit, note, sh
from tests.test_train import open_pr, world  # noqa: F401 - `world` is a fixture

INFO = {"title": "feat(board): a thing (#12)", "body": "Closes #12", "headRefName": "12-thing"}
TOUCHED = ["devkit/thing.py", "tests/test_thing.py", "docs/x.md"]


@pytest.fixture
def filed(monkeypatch) -> list[dict]:
    """`board_state.new` recorded, answering as `gh issue create` does."""
    calls: list[dict] = []

    def new(title, kind, priority, context, done, owns, blocked_by, refs, parent, related_issues=True):
        calls.append(dict(title=title, kind=kind, priority=priority, context=context, done=done, owns=owns,
                          blocked_by=blocked_by, refs=refs, parent=parent, related_issues=related_issues))  # fmt: skip
        return f"https://github.com/o/r/issues/{900 + len(calls)} (ready)"

    monkeypatch.setattr(board_state, "new", new)
    monkeypatch.setattr(config, "get", lambda: config.Config())
    return calls


def test_a_feat_merge_files_a_tester_item_owning_only_its_test_files(filed):
    line = integrate.tester_item(7, INFO, TOUCHED)
    assert line == "tester item: https://github.com/o/r/issues/901 (ready)"
    [c] = filed
    assert (c["title"], c["kind"], c["owns"]) == ("tester: #7", "test", ["tests/test_thing.py"])
    assert c["refs"] == ["#7 #12"] and c["done"] and c["blocked_by"] == [] and c["related_issues"] is False
    assert "harness-ops:tester" in c["context"]


def test_a_feat_that_touched_no_test_file_files_an_item_owning_nothing(filed):
    # with #627's overlap rule, owning the feature's code files would hold them away from builders while it is open
    assert integrate.tester_item(7, INFO, ["devkit/thing.py", "docs/x.md"])
    assert filed[0]["owns"] == [] and filed[0]["refs"] == ["#7 #12"]


def test_the_branch_issue_is_referenced_when_the_body_closes_none(filed):
    integrate.tester_item(7, {**INFO, "body": "Refs #3"}, TOUCHED)
    assert filed[0]["refs"] == ["#7 #12"]


@pytest.mark.parametrize("title", ["feat: x", "feat(a-b): x", "feat!: x", "feat(x)!: x"])
def test_every_conventional_feat_title_counts(filed, title):
    assert integrate.tester_item(7, {**INFO, "title": title}, TOUCHED)


@pytest.mark.parametrize("title", ["fix: x", "chore(release): v1", "featx: y", "refactor: feat: z", "", None])
def test_a_title_that_is_not_feat_files_nothing(filed, title):
    assert integrate.tester_item(7, {**INFO, "title": title}, TOUCHED) == ""
    assert filed == []


@pytest.mark.parametrize(
    "touched",
    [[], ["tests/test_a.py", "tests/fixtures/x.py"], ["docs/a.md", "README.md"], ["uv.lock", "tests/conftest.py"]],
)
def test_a_feat_that_changes_no_non_test_code_files_nothing(filed, touched):
    assert integrate.tester_item(7, INFO, touched) == ""
    assert filed == []


def test_the_key_off_files_nothing(filed, monkeypatch):
    monkeypatch.setattr(config, "get", lambda: config.Config(tester_after_feat=False))
    assert integrate.tester_item(7, INFO, TOUCHED) == ""
    assert filed == []


@pytest.mark.parametrize(
    "exc",
    [
        board_gh.BoardError("gh down"),
        RuntimeError("gh down"),
        OSError("gh down"),
        # regression: `gh label list` answering "" made `json.loads` raise inside board.new, which stopped integrate
        # after the merge (tests/test_required_review.py found it)
        json.JSONDecodeError("gh down", "", 0),
    ],
)
def test_a_board_failure_is_said_and_never_raised(filed, monkeypatch, exc):
    def refuse(*a, **k):
        raise exc

    monkeypatch.setattr(board_state, "new", refuse)
    line = integrate.tester_item(7, INFO, TOUCHED)
    assert "not filed" in line and "gh down" in line and "tester: #7" in line


@given(st.integers(min_value=1, max_value=10**6))
def test_the_title_reads_back_as_its_pr(pr):
    m = integrate.TESTER_RE.match(integrate.TESTER_TITLE.format(pr=pr))
    assert m and int(m[1]) == pr


# --- end to end: a fake gh over the train's fixture repository ------------------------------------------------------


@pytest.fixture
def issues(world, monkeypatch):  # noqa: F811 - the imported fixture
    """`world` with `gh issue create` answered and recorded (title, labels, body)."""
    fake, made = board_gh.gh, []

    def gh(*args, **kw):
        if args[:2] == ("issue", "create"):
            made.append({"title": args[args.index("--title") + 1], "labels": args[args.index("--label") + 1],
                         "body": kw.get("input", "")})  # fmt: skip
            return f"https://github.com/o/r/issues/{500 + len(made)}\n"
        return fake(*args, **kw)

    monkeypatch.setattr(board_gh, "gh", gh)
    monkeypatch.setattr(config, "get", lambda: config.Config())
    return made


def test_integrate_files_the_tester_item_after_merging_a_feat(world, issues, capsys):  # noqa: F811
    open_pr(world, 1, {**note(world["clone"], "n1"), "pkg/mod.py": "x = 1\n", "tests/test_mod.py": "y = 2\n"})
    assert workflow.integrate(1, harness_ok=True, dry_run=False) == 0
    [item] = issues
    assert item["title"] == "tester: #1" and "type:test" in item["labels"].split(",")
    owns = item["body"].split("## Owns", 1)[1]
    assert "`tests/test_mod.py`" in owns and "pkg/mod.py" not in owns
    assert "#1 #101" in item["body"]
    assert "tester item: https://github.com/o/r/issues/501" in capsys.readouterr().out


def test_integrate_of_a_fix_files_no_tester_item(world, issues):  # noqa: F811
    open_pr(world, 1, {**note(world["clone"], "n1"), "pkg/mod.py": "x = 1\n"}, title="fix(x): pr 1 (#101)")
    assert workflow.integrate(1, harness_ok=True, dry_run=False) == 0
    assert issues == []


def test_a_dry_run_files_nothing(world, issues):  # noqa: F811
    open_pr(world, 1, {**note(world["clone"], "n1"), "pkg/mod.py": "x = 1\n"})
    assert workflow.integrate(1, harness_ok=True, dry_run=True) == 0
    assert issues == []


def test_a_train_files_one_tester_item_per_feat_member_that_changes_code(world, issues, capsys):  # noqa: F811
    open_pr(world, 1, {**note(world["clone"], "n1"), "pkg/a.py": "a = 1\n"})
    open_pr(world, 2, note(world["clone"], "n2"))  # a feat with no code: nothing to test
    open_pr(world, 3, {**note(world["clone"], "n3"), "pkg/c.py": "c = 1\n"}, title="fix(x): pr 3 (#103)")
    assert train.train([1, 2, 3], harness_ok=True, dry_run=False) == 0
    assert [i["title"] for i in issues] == ["tester: #1"]
    assert "pkg/a.py" not in issues[0]["body"] and "pkg/c.py" not in issues[0]["body"]  # owns no code file


def test_a_train_member_kept_open_still_gets_its_tester_item(world, issues, capsys, monkeypatch):  # noqa: F811
    open_pr(world, 1, {**note(world["clone"], "n1"), "pkg/a.py": "a = 1\n"})
    open_pr(world, 2, {**note(world["clone"], "n2"), "pkg/b.py": "b = 1\n"})
    clone, real, moved = world["clone"], board_gh.gh, []

    def gh(*args, **kw):  # PR 2's worker pushes after the gate: its commit is on main, the PR stays open
        if args[:3] == ("pr", "view", "2") and args[-1] == "headRefOid" and not moved:
            sh(clone, "git", "checkout", "-q", "102-pr2")
            moved.append(commit(clone, {"late.txt": "x\n"}, "late"))
            sh(clone, "git", "push", "-q", "origin", "102-pr2")
            sh(clone, "git", "checkout", "-q", "-f", "main")
        return real(*args, **kw)

    monkeypatch.setattr(board_gh, "gh", gh)
    assert train.train([1, 2], harness_ok=True, dry_run=False) == 0
    assert moved and "PR #2 landed but" in capsys.readouterr().out
    assert [i["title"] for i in issues] == ["tester: #1", "tester: #2"]


def test_a_failed_filing_leaves_the_merge_standing(world, monkeypatch, capsys):  # noqa: F811
    fake = board_gh.gh

    def gh(*args, **kw):
        if args[:2] == ("issue", "create"):
            raise board_gh.BoardError("rate limited")
        return fake(*args, **kw)

    monkeypatch.setattr(board_gh, "gh", gh)
    open_pr(world, 1, {**note(world["clone"], "n1"), "pkg/mod.py": "x = 1\n"})
    assert workflow.integrate(1, harness_ok=True, dry_run=False) == 0
    text = capsys.readouterr().out
    assert "tester item for PR #1 not filed" in text and "RESULT: merged PR #1" in text
    assert json.loads(text.strip().splitlines()[-1].removeprefix("RESULT-JSON: "))["outcome"] == "merged"
