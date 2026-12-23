"""board_gh.gh retries transient network errors (#538) without ever repeating a write that may have landed, and goes
over REST once GitHub's GraphQL quota is used up (#572; what REST answers is tests/test_board_rest.py's).

GitHub is faked at subprocess level (`FakeCli`), so the real gh() wrapper, its retry loops and its rechecks run.
"""

import inspect
import json
import math
import random
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import board, board_brief, board_gh, board_issue, board_rest, board_state, paths, workflow
from tests.test_board_rest import GitHub, comment, issue, review
from tests.test_gate import _last_json, fake_integrate

TLS = "Post https://api.github.com/graphql: net/http: TLS handshake timeout"
T0 = 1_800_000_000.0  # the injected clock: 2027-01-15T08:00:00Z
STAMP = "2027-01-15T08:00:05Z"
SPENT = "API rate limit already exceeded for user ID 1."  # as gh printed it on 2026-12-23


class FakeCli:
    """The `gh` CLI over a small GitHub: issues with comments, PRs and labels. `drop[i]` = (kind, stderr) fails the
    i-th call (0-based) as a dropped connection: kind "before" fails before GitHub acts, "after" once it has, "late"
    when GitHub acts only two calls later. `spent`: how many more GraphQL calls GitHub refuses for the quota, each before
    it acts (`acts_first`: after). `rest` answers the REST calls this fake does not."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.drop: dict[int, tuple[str, str]] = {}
        self.comments: dict[int, list[dict]] = {}
        self.issues: list[dict] = []  # created issues, newest last
        self.prs: list[dict] = []
        self.state: dict[int, str] = {}  # issue or PR number -> OPEN / CLOSED / MERGED
        self.labels: dict[int, set[str]] = {}
        self.next_id = 100
        self.slept: list[float] = []  # the backoff sleeps, when a test installs the fake (fake_gh)
        self.late: list[tuple[int, list[str], str | None]] = []  # (the call that finds it done, args, stdin)
        self.spent: float = 0
        self.acts_first = False
        self.points = 0  # what rate_limit reports as left
        self.rest: GitHub | None = None
        self.branches = {"7-x"}
        self.fork = False

    def run(self, argv, input=None, **_):
        assert argv[0] == "gh"
        args = list(argv[1:])
        i = len(self.calls)
        self.calls.append(args)
        for due in [x for x in self.late if x[0] <= i]:
            self.late.remove(due)
            self.answer(*due[1:])
        how, err = self.drop.get(i, ("", ""))
        if how == "late":
            self.late.append((i + 3, args, input))
        if how in ("before", "late"):
            return subprocess.CompletedProcess(argv, 1, "", err)
        if self.spent and board_rest.uses_graphql(tuple(args)):
            self.spent -= 1
            if self.acts_first:
                self.answer(args, input)
            return subprocess.CompletedProcess(argv, 1, "", f"GraphQL: {SPENT}\n")
        try:
            out = self.answer(args, input)
        except (KeyError, RuntimeError) as e:
            return subprocess.CompletedProcess(argv, 1, "", str(e))
        if how == "after":
            return subprocess.CompletedProcess(argv, 1, "", err)
        return subprocess.CompletedProcess(argv, 0, out, "")

    def answer(self, a: list[str], input: str | None) -> str:
        flag = lambda *names: next((a[i + 1] for i, x in enumerate(a) if x in names), None)  # noqa: E731
        body = input if flag("--body-file", "-F") == "-" else flag("--body", "-b")
        if a[:2] in (["issue", "comment"], ["pr", "comment"]):
            return self.comment(int(a[2]), body) + "\n"
        if a[:2] == ["issue", "create"]:
            self.next_id += 1
            url = f"https://github.com/o/r/issues/{self.next_id}"
            self.issues.append({"title": flag("--title"), "body": body, "html_url": url})
            return url + "\n"
        if a[:2] == ["pr", "create"]:
            self.next_id += 1
            url = f"https://github.com/o/r/pull/{self.next_id}"
            self.prs.append({"url": url, "createdAt": STAMP, "head": flag("--head")})
            return url + "\n"
        if a[:2] == ["pr", "list"]:
            return json.dumps([p for p in self.prs if p["head"] == flag("--head")])
        if a[:2] in (["issue", "close"], ["pr", "close"]):
            if (note := flag("--comment", "-c")) is not None:
                self.comment(int(a[2]), note)
            self.state[int(a[2])] = "CLOSED"
            return ""
        if a[:2] == ["pr", "merge"]:
            self.state[int(a[2])] = "MERGED"
            return ""
        if a[:2] in (["issue", "view"], ["pr", "view"]):
            n = int(a[2])
            d: dict[str, object] = {
                "number": n,
                "title": f"t{n}",
                "body": "",
                "state": self.state.get(n, "OPEN"),
                "updatedAt": STAMP,
            }
            d |= {"headRefName": f"{n}-x", "isCrossRepository": self.fork}
            d |= {
                "labels": [{"name": x} for x in sorted(self.labels.get(n, set()))],
                "comments": self.comments.get(n, []),
            }
            return json.dumps(d | {"blockedBy": None, "parent": None, "blocking": None, "subIssues": None})
        if a[:2] in (["issue", "edit"], ["pr", "edit"]):
            got = self.labels.setdefault(int(a[2]), set())
            for i, x in enumerate(a):
                if x == "--add-label":
                    got |= set(a[i + 1].split(","))
                if x == "--remove-label":
                    got -= set(a[i + 1].split(","))
            return ""
        if a[:2] == ["label", "list"]:
            return json.dumps([{"name": x} for x in board.LABELS])
        if a[0] == "api" and "/comments?" in a[1]:
            n = int(a[1].split("/issues/")[1].split("/")[0])
            return json.dumps([{"body": c["body"], "html_url": c["url"]} for c in self.comments.get(n, [])])
        if a[0] == "api" and "/issues?" in a[1]:
            return json.dumps(list(reversed(self.issues)))
        if a[:3] == ["api", "-X", "DELETE"] and "/git/refs/heads/" in a[3]:
            name = a[3].rpartition("/")[2]
            if name not in self.branches:
                raise RuntimeError("gh: Reference does not exist (HTTP 422)")
            self.branches.remove(name)
            return ""
        if a[:2] == ["api", "rate_limit"]:
            return json.dumps({"limit": 5000, "remaining": self.points, "reset": T0 + 1200, "used": 5000 - self.points})
        if a[0] == "api" and self.rest is not None:
            if a[1:4] == ["-X", "POST", "repos/o/r/issues/4/comments"]:
                return self.comment(4, json.loads(input or "")["body"]) + "\n"
            return self.rest(*a[1:], input=input)
        return ""

    def comment(self, n: int, body: str | None) -> str:
        self.next_id += 1
        url = f"https://github.com/o/r/issues/{n}#issuecomment-{self.next_id}"
        self.comments.setdefault(n, []).append({"body": body, "createdAt": STAMP, "url": url})
        return url

    def sent(self, *head: str) -> int:
        return sum(c[: len(head)] == list(head) for c in self.calls)


@pytest.fixture
def cli(monkeypatch, tmp_path):
    f = FakeCli()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))  # a quota used up on this machine is not the test's
    slept: list[float] = []
    monkeypatch.setattr(board.subprocess, "run", f.run)
    monkeypatch.setattr(paths, "root", lambda: Path("."))
    monkeypatch.setattr(board_gh, "repo", lambda: "o/r")
    monkeypatch.setattr(board_gh, "GH_SLEEP", slept.append)
    monkeypatch.setattr(board_gh, "GH_RNG", random.Random(7))
    monkeypatch.setattr(board_gh, "GH_CLOCK", lambda: T0)
    f.slept = slept
    return f


ERRORS = [
    TLS,
    "read tcp 10.0.0.2:5555->140.82.112.6:443: read: connection reset by peer",
    "Get https://api.github.com/repos/o/r: dial tcp 140.82.112.6:443: i/o timeout",
    "Post https://api.github.com/graphql: unexpected EOF",
    "HTTP 502: Bad Gateway (https://api.github.com/graphql)",
    "HTTP 503: Service Unavailable (https://api.github.com/repos/o/r/issues)",
    "HTTP 504: Gateway Timeout (https://api.github.com/graphql)",
]


@pytest.mark.parametrize("err", ERRORS)
def test_a_read_is_retried_after_a_transient_error_then_succeeds(cli, err, capsys):
    cli.drop = {0: ("before", err)}
    assert json.loads(board_gh.gh("issue", "view", "3", "-R", "o/r", "--json", "state"))["state"] == "OPEN"
    assert len(cli.calls) == 2 and len(cli.slept) == 1
    assert board.GH_NET_FLOOR <= cli.slept[0] <= board.GH_NET_FLOOR + board.GH_NET_BASE
    assert "network error" in capsys.readouterr().err


def test_transient_retries_are_bounded(cli):
    cli.drop = {i: ("before", TLS) for i in range(50)}
    with pytest.raises(board.BoardError, match="TLS handshake timeout"):
        board_gh.gh("pr", "list", "-R", "o/r")
    assert len(cli.calls) == board.GH_NET_TRIES
    assert len(cli.slept) == board.GH_NET_TRIES - 1


@pytest.mark.parametrize("err", ["HTTP 404: Not Found", "HTTP 500: Internal Server Error", "GraphQL: Bad credentials"])
def test_other_errors_are_not_retried(cli, err):
    cli.drop = {0: ("before", err)}
    with pytest.raises(board.BoardError):
        board_gh.gh("issue", "view", "3", "-R", "o/r")
    assert len(cli.calls) == 1 and cli.slept == []


def test_an_idempotent_write_is_retried_as_is(cli):
    cli.drop = {0: ("after", "HTTP 502: Bad Gateway")}
    board_gh.gh("issue", "edit", "4", "-R", "o/r", "--add-label", "x")
    assert cli.sent("issue", "edit") == 2 and cli.labels[4] == {"x"}


@pytest.mark.parametrize(
    "args",
    [
        ("api", "graphql", "-f", "query=mutation($a: ID!) { addBlockedBy(input: {}) { clientMutationId } }"),
        ("api", "-X", "POST", "repos/o/r/issues/1/labels", "-f", "labels[]=x"),
        ("issue", "comment", "4", "--body", "hi"),  # no -R: no recheck can find it
        ("issue", "transfer", "4", "o/other", "-R", "o/r"),  # a write no recheck knows
    ],
)
def test_a_write_without_a_recheck_is_not_retried_and_says_its_outcome_is_unknown(cli, args):
    cli.drop = {0: ("after", TLS)}
    with pytest.raises(board.BoardError, match="outcome is unknown"):
        board_gh.gh(*args)
    assert len(cli.calls) == 1


@pytest.mark.parametrize("how", ["before", "after", "late"])
def test_a_comment_is_posted_once_whether_or_not_the_dropped_try_landed(cli, how):
    cli.drop = {0: (how, "read: connection reset by peer")}
    url = board_gh.gh("issue", "comment", "4", "-R", "o/r", "--body-file", "-", input="hello\n")
    assert [c["body"] for c in cli.comments[4]] == ["hello\n"]
    assert url == cli.comments[4][0]["url"] + "\n"
    assert cli.sent("issue", "comment") == (2 if how == "before" else 1)


@pytest.mark.parametrize(
    "args",
    [
        ("issue", "create", "-R", "o/r", "--title", "T", "--body-file", "-"),
        ("pr", "create", "-R", "o/r", "--base", "main", "--head", "5-x", "--title", "t", "--body-file", "-"),
        ("pr", "merge", "7", "-R", "o/r", "--squash"),
    ],
)
def test_a_write_that_lands_late_is_not_sent_again(cli, args):
    """A 502 may come while GitHub still works on the call: it does not show at once, and must not be repeated."""
    cli.drop = {0: ("late", "HTTP 502: Bad Gateway")}
    board_gh.gh(*args, input="B")
    assert cli.sent(*args[:2]) == 1
    assert cli.slept[1:] == [2.0, 3.0][: len(cli.slept) - 1] and len(cli.slept) > 1  # after the retry's own wait


def test_a_write_counts_as_not_landed_only_ten_seconds_after_it_dropped(cli):
    cli.drop = {0: ("before", TLS)}
    board_gh.gh("issue", "comment", "4", "-R", "o/r", "--body", "x")
    assert sum(board_gh.GH_POLLS) == 10 and cli.slept[1:] == list(board_gh.GH_POLLS)
    assert [c[0] for c in cli.calls] == ["issue", "api", "api", "api", "api", "issue"]


def test_a_pr_comment_by_body_flag_is_posted_once(cli):
    cli.drop = {0: ("after", "unexpected EOF")}
    board_gh.gh("pr", "comment", "9", "-R", "o/r", "--body", "CI ran locally")
    assert len(cli.comments[9]) == 1 and cli.sent("pr", "comment") == 1


def test_an_identical_older_comment_is_not_taken_for_the_new_one(cli, monkeypatch):
    """The recheck asks only for comments since the call began: an old twin outside that window is not returned."""
    cli.comment(4, "Merged in PR #5.")
    real = cli.answer

    def windowed(a, input):
        if a[0] == "api" and "/comments?" in a[1]:
            assert f"since={board._iso(T0 - board.GH_SKEW)}" in a[1]
            return "[]"  # GitHub filters the old twin out by `since`
        return real(a, input)

    monkeypatch.setattr(cli, "answer", windowed)
    cli.drop = {0: ("before", TLS)}
    board_gh.gh("issue", "comment", "4", "-R", "o/r", "--body", "Merged in PR #5.")
    assert len(cli.comments[4]) == 2 and cli.sent("issue", "comment") == 2


@pytest.mark.parametrize("how", ["before", "after"])
def test_an_issue_is_created_once(cli, how):
    cli.drop = {0: (how, TLS)}
    url = board_gh.gh("issue", "create", "-R", "o/r", "--title", "T", "--body-file", "-", "--label", "P1", input="B")
    assert len(cli.issues) == 1 and url == cli.issues[0]["html_url"] + "\n"


def test_an_issue_with_the_same_title_but_another_body_is_not_taken_for_it(cli):
    cli.issues.append({"title": "T", "body": "older", "html_url": "https://github.com/o/r/issues/1"})
    cli.drop = {0: ("before", TLS)}
    url = board_gh.gh("issue", "create", "-R", "o/r", "--title", "T", "--body-file", "-", input="new")
    assert len(cli.issues) == 2 and url.endswith("/issues/101\n")


@pytest.mark.parametrize("how", ["before", "after"])
def test_a_pr_is_opened_once(cli, how):
    cli.drop = {0: (how, "HTTP 502: Bad Gateway")}
    args = ("pr", "create", "-R", "o/r", "--base", "main", "--head", "5-x", "--title", "t", "--body-file", "-")
    url = board_gh.gh(*args, input="Closes #5")
    assert len(cli.prs) == 1 and url == cli.prs[0]["url"] + "\n"


@pytest.mark.parametrize("how", ["before", "after"])
def test_a_merge_is_sent_again_only_when_the_pr_is_not_merged(cli, how):
    cli.drop = {0: (how, TLS)}
    board_gh.gh("pr", "merge", "7", "-R", "o/r", "--squash", "--match-head-commit", "abc")
    assert cli.state[7] == "MERGED"
    assert cli.sent("pr", "merge") == (1 if how == "after" else 2)


def test_a_close_whose_comment_landed_is_sent_again_without_the_comment(cli, monkeypatch):
    real = cli.answer

    def comment_then_drop(a, input):
        if a[:2] == ["issue", "close"] and "--comment" in a:
            cli.comment(int(a[2]), a[a.index("--comment") + 1])
            raise ConnectionError
        return real(a, input)

    def run(argv, input=None, **kw):
        try:
            return FakeCli.run(cli, argv, input=input, **kw)
        except ConnectionError:
            return subprocess.CompletedProcess(argv, 1, "", "read: connection reset by peer")

    monkeypatch.setattr(cli, "answer", comment_then_drop)
    monkeypatch.setattr(board.subprocess, "run", run)
    board_gh.gh("issue", "close", "6", "-R", "o/r", "--reason", "completed", "--comment", "Merged in PR #8.")
    assert [c["body"] for c in cli.comments[6]] == ["Merged in PR #8."] and cli.state[6] == "CLOSED"
    assert cli.calls[-1] == ["issue", "close", "6", "-R", "o/r", "--reason", "completed"]


def test_a_failed_recheck_stops_with_the_outcome_unknown(cli):
    cli.drop = {i: ("after" if i == 0 else "before", TLS) for i in range(50)}
    with pytest.raises(board.BoardError, match="outcome is unknown"):
        board_gh.gh("pr", "merge", "7", "-R", "o/r", "--squash")
    assert cli.sent("pr", "merge") == 1


def test_a_rate_limit_after_a_dropped_write_still_does_not_duplicate(cli):
    limited = ("before", "HTTP 403: You have exceeded a secondary rate limit.")
    cli.drop = {0: ("before", TLS), 2: limited, 6: limited}  # a look for it, and the comment sent again
    board_gh.gh("issue", "comment", "4", "-R", "o/r", "--body", "x")
    assert len(cli.comments[4]) == 1 and cli.sent("issue", "comment") == 3
    assert sum(s >= board_gh.GH_FLOOR for s in cli.slept) == 2


# ---- a command that writes twice is sent as one call per write ----

PR = ("pr", "create", "-R", "o/r", "--base", "main", "--head", "5-x", "--title", "t", "--body-file", "-")


@pytest.mark.parametrize(("at", "how"), [(None, ""), (0, "before"), (0, "after"), (1, "before"), (1, "after")])
def test_a_new_prs_labels_are_set_whichever_step_drops(cli, at, how):
    """gh opens the PR, then labels it: a connection dropped in between looked like a PR that needed nothing more."""
    cli.drop = {} if at is None else {at: (how, TLS)}
    url = board_gh.gh(*PR, "--label", "area:docs,area:tests", input="Closes #5")
    assert len(cli.prs) == 1 and url == cli.prs[0]["url"] + "\n"
    assert cli.labels == {int(url.strip().rpartition("/")[2]): {"area:docs", "area:tests"}}
    assert not any("--label" in c for c in cli.calls if c[:2] == ["pr", "create"])


def test_labels_that_cannot_be_set_are_said_and_the_pr_stands(cli, capsys):
    cli.drop = {1: ("before", "HTTP 403: Resource not accessible by personal access token")}
    url = board_gh.gh(*PR, "--label=area:docs", input="Closes #5")
    err = capsys.readouterr().err
    assert url.strip() + " is open, but its labels area:docs are not set" in err and "HTTP 403" in err


MERGE = ("pr", "merge", "7", "-R", "o/r", "--squash", "--match-head-commit", "abc", "--delete-branch")


@pytest.mark.parametrize("at", [None, 0, 1, 2])
@pytest.mark.parametrize("how", ["before", "after"])
def test_a_merged_prs_branch_is_deleted_whichever_step_drops(cli, at, how, capsys):
    cli.drop = {} if at is None else {at: (how, TLS)}
    board_gh.gh(*MERGE)
    assert cli.state == {7: "MERGED"} and cli.branches == set()
    assert cli.sent("pr", "merge") == (2 if (at, how) == (0, "before") else 1)
    assert "not deleted" not in capsys.readouterr().err


def test_a_branch_github_already_deleted_or_a_forks_is_no_failure(cli, capsys):
    cli.branches = {"other"}  # the repository deletes a merged branch by itself
    board_gh.gh(*MERGE)
    cli.branches, cli.fork = {"7-x"}, True
    board_gh.gh(*MERGE)
    assert cli.branches == {"7-x"} and capsys.readouterr().err == ""


def test_a_branch_that_cannot_be_deleted_is_said_and_the_merge_stands(cli, capsys):
    cli.drop = {2: ("before", "gh: Cannot delete this protected ref (HTTP 422)")}
    board_gh.gh(*MERGE)
    assert "GitHub took the merge of PR #7, but its branch is not deleted" in capsys.readouterr().err
    assert cli.state == {7: "MERGED"} and cli.sent("pr", "merge") == 1


def test_the_branch_of_a_pr_that_is_not_merged_yet_stays(cli, monkeypatch, capsys):
    """`--auto`, or a merge queue: deleting the branch now would close the PR."""
    real = cli.answer
    monkeypatch.setattr(cli, "answer", lambda a, i: "" if a[:2] == ["pr", "merge"] else real(a, i))
    board_gh.gh(*MERGE, "--auto")
    assert cli.branches == {"7-x"} and "not deleted (it is OPEN)" in capsys.readouterr().err


def test_the_steps_of_one_call_share_its_time(cli, monkeypatch):
    now, given = [T0], []

    def run(argv, input=None, timeout=None, **_):
        given.append(timeout)
        now[0] += 6
        return cli.run(argv, input=input)

    monkeypatch.setattr(board.subprocess, "run", run)
    monkeypatch.setattr(board_gh, "GH_CLOCK", lambda: now[0])
    with pytest.raises(board.BoardError, match="no answer in"):
        board_gh.gh("pr", "close", "6", "-R", "o/r", "--comment", "done", timeout=5)
    assert given == [5] and cli.sent("pr", "close") == 0
    board_gh.gh("pr", "close", "6", "-R", "o/r", "--comment", "done", timeout=20)
    assert given == [5, 20, 14]


def test_a_merge_github_refuses_leaves_the_branch(cli):
    cli.drop = {0: ("before", "GraphQL: Head branch was modified")}
    with pytest.raises(board.BoardError, match="was modified"):
        board_gh.gh(*MERGE)
    assert cli.branches == {"7-x"}


@pytest.mark.parametrize("flag", [("--comment", "done"), ("--comment=done",), ("-c", "done"), ("-cdone",)])
def test_a_closing_comment_is_its_own_call_in_every_spelling(cli, flag):
    board_gh.gh("pr", "close", "6", "-R", "o/r", *flag)
    assert cli.calls == [["pr", "comment", "6", "-R", "o/r", "--body-file", "-"], ["pr", "close", "6", "-R", "o/r"]]
    assert [c["body"] for c in cli.comments[6]] == ["done"]


# ---- the GraphQL quota ----

VIEW = ("issue", "view", "7", "-R", "o/r", "--json", "number,state")
COMMENT = ("issue", "comment", "4", "-R", "o/r", "--body", "x")


@pytest.fixture
def spent(cli):
    cli.spent, cli.rest = math.inf, GitHub()
    return cli


def quota_file() -> Path:
    return paths.user_state_dir() / board_gh.QUOTA_FILE


def test_a_refused_read_is_asked_again_before_rest(cli):
    """GitHub counted one user on two counters at once, one of them used up: the next try may meet the other."""
    cli.spent = 2
    assert json.loads(board_gh.gh(*VIEW))["state"] == "OPEN"
    assert cli.calls == [list(VIEW)] * 3 and cli.slept == [] and not quota_file().exists()


def test_a_read_refused_every_time_is_answered_over_rest(spent, capsys):
    assert json.loads(board_gh.gh(*VIEW)) == {"number": 7, "state": "OPEN"}
    assert [c[0] for c in spent.calls] == ["issue"] * board_gh.GH_QUOTA_TRIES + ["api", "api"]
    said = "gh issue view 7: GitHub's GraphQL quota is used up (it resets at 08:20 UTC); answered over REST\n"
    assert capsys.readouterr().err == said


def test_a_used_up_quota_is_remembered_for_every_process_until_its_reset(spent, monkeypatch, capsys):
    board_gh.gh(*VIEW)
    assert json.loads(quota_file().read_text()) == {"reset": T0 + 1200}
    spent.calls.clear()
    capsys.readouterr()
    board_gh.gh(*VIEW)
    assert [c[0] for c in spent.calls] == ["api"] and capsys.readouterr().err == ""  # no call that must fail
    monkeypatch.setattr(board_gh, "GH_CLOCK", lambda: T0 + 1200)
    spent.spent = 0
    board_gh.gh(*VIEW)
    assert spent.calls[-1] == list(VIEW)


def test_a_quota_github_reports_points_in_is_not_remembered(spent):
    spent.points = 2227
    board_gh.gh(*VIEW)
    assert not quota_file().exists()


@pytest.mark.parametrize("text", ["", "{", "[]", "{}", '{"reset": null}', '{"reset": 1}', '{"reset": 1e12}'])
def test_a_file_that_names_no_coming_reset_is_not_believed(cli, text):
    quota_file().write_text(text)
    board_gh.gh(*VIEW)
    assert cli.calls == [list(VIEW)]


def test_a_quota_that_cannot_be_remembered_is_no_failure(spent, monkeypatch):
    def readonly(*parts):
        raise PermissionError(13, "read-only home")

    monkeypatch.setattr(paths, "user_state_dir", readonly)
    assert json.loads(board_gh.gh(*VIEW))["number"] == 7


FEEDBACK = {"owner": "o", "name": "r", "n": 20}


def test_what_rest_cannot_answer_says_so_and_when_the_quota_resets(spent):
    spent.rest.lists["repos/o/r/pulls/20/comments"] = [{"id": 1}]
    with pytest.raises(board.BoardError) as e:
        board_gh.graphql(board_brief.FEEDBACK_QUERY, **FEEDBACK)
    assert "quota is used up (it resets at 08:20 UTC), and REST cannot tell which review threads of PR #20" in str(
        e.value
    )
    spent.spent = 1  # remembered, and yet the next try is answered: it is asked, and the file goes
    spent.rest.lists["repos/o/r/pulls/20/reviews"] = [review("octo", "PENDING", None)]
    monkey = json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": "real"}}}})
    spent.answer = lambda a, input, real=spent.answer: monkey if a[:2] == ["api", "graphql"] else real(a, input)
    got = board_gh.graphql(board_brief.FEEDBACK_QUERY, **FEEDBACK)
    assert got["repository"]["pullRequest"] == {"reviewThreads": "real"} and not quota_file().exists()


def test_a_reset_github_does_not_tell_is_said_too(spent, monkeypatch):
    real = spent.answer
    monkeypatch.setattr(spent, "answer", lambda a, i: "{}" if a[1] == "rate_limit" else real(a, i))
    with pytest.raises(board.BoardError, match=r"GitHub does not say until when.*REST cannot do `gh pr checks`"):
        board_gh.gh("pr", "checks", "7", "-R", "o/r")


def test_a_write_refused_for_the_quota_goes_over_rest_once(spent):
    url = board_gh.gh(*COMMENT)
    assert [c["body"] for c in spent.comments[4]] == ["x"] and url == spent.comments[4][0]["url"] + "\n"
    assert spent.sent("issue", "comment") == 1 and spent.sent("api", "-X", "POST") == 1
    board_gh.gh("issue", "comment", "4", "-R", "o/r", "--body", "y")  # remembered: nothing was tried, so no look
    assert spent.calls[-2][:4] == ["api", "-X", "POST", "repos/o/r/issues/4/comments"] or len(spent.comments[4]) == 2
    assert spent.sent("issue", "comment") == 1


def test_a_write_that_landed_before_the_refusal_is_not_sent_over_rest(spent):
    """The quota may run out between a command's own requests: refused does not prove that nothing was written."""
    spent.acts_first = True
    url = board_gh.gh(*COMMENT)
    assert len(spent.comments[4]) == 1 and url == spent.comments[4][0]["url"] + "\n"
    assert spent.sent("api", "-X") == 0


def test_a_refused_write_whose_look_fails_is_not_sent_over_rest(spent):
    spent.drop = {2: ("before", "HTTP 401: Bad credentials")}  # 0: the comment, 1: rate_limit, 2: the look
    with pytest.raises(board.BoardError, match="outcome is unknown"):
        board_gh.gh(*COMMENT)
    assert spent.comments == {} and spent.sent("api", "-X") == 0


@pytest.mark.parametrize("how", ["before", "after", "late"])
def test_a_rest_write_that_drops_is_looked_for_too(spent, how):
    quota_file().write_text(json.dumps({"reset": T0 + 60}))
    spent.drop = {0: (how, "HTTP 502: Bad Gateway")}
    url = board_gh.gh(*COMMENT)
    assert len(spent.comments[4]) == 1 and url == spent.comments[4][0]["url"] + "\n"
    assert spent.sent("api", "-X", "POST") == (2 if how == "before" else 1)


def test_a_rest_quota_used_up_as_well_is_githubs_own_error(spent):
    out = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"
    spent.drop = {i: ("before", out) for i in range(board_gh.GH_QUOTA_TRIES, 20)}
    with pytest.raises(board.BoardError, match=re.escape(out)):
        board_gh.gh(*VIEW)
    assert len(spent.calls) == board_gh.GH_QUOTA_TRIES + 2 and spent.slept == []


def test_the_links_of_issues_read_before_the_quota_ran_out_are_still_made(cli, monkeypatch):
    monkeypatch.setattr(board_rest, "NODES", {})
    cli.rest = GitHub()
    cli.rest.lists["repos/o/r/issues/4/dependencies/blocked_by"] = []
    for n in (5, 4):  # answered by GraphQL: what the fake prints is what REST would
        out = board_rest.answer(("api", "graphql", "-f", f"query={board_issue.ISSUE_QUERY}", "-f", "owner=o", "-f",
                                 "name=r", "-F", f"number={n}"), None, cli.rest)  # fmt: skip
        board_rest.NODES.clear()
        monkeypatch.setattr(cli, "answer", lambda a, i, out=out: out)
        assert board_issue.remote(n)["id"] == f"I_{n}"
        ids = dict(board_rest.NODES)
        monkeypatch.setattr(board_rest, "NODES", ids)
    board_rest.NODES["I_5"] = "o/r", 5
    monkeypatch.setattr(cli, "answer", FakeCli.answer.__get__(cli))
    cli.spent = math.inf
    board_gh.graphql(board_issue.ADD_BLOCKED_BY, issue="I_5", blocker="I_4")
    assert cli.rest.writes == [("POST", "repos/o/r/issues/5/dependencies/blocked_by", {"issue_id": 9004})]


class Board(GitHub):
    """A GitHub whose issue 12 keeps the comments and labels it is given."""

    def __init__(self) -> None:
        super().__init__()
        self.lists["repos/o/r/labels"] = [
            {"node_id": "", "name": x, "color": "", "description": ""} for x in board.LABELS
        ]
        self.said = self.lists["repos/o/r/issues/12/comments"] = []
        self.on = self.lists["repos/o/r/issues/12/labels"] = [{"name": "status:ready"}, {"name": "P1"}]
        self.ones["repos/o/r/issues/12"] = issue(12)

    def write(self, args, input):
        out = super().write(args, input)
        method, path, body = self.writes[-1]
        if path.endswith("/12/comments"):
            self.said.append(comment(12, 100 + len(self.said), body["body"]))
            return self.said[-1]["html_url"] + "\n"
        if method == "POST" and path.endswith("/labels"):
            self.on += [{"name": x} for x in body["labels"]]
        if method == "DELETE":
            self.on[:] = [x for x in self.on if x["name"].replace(":", "%3A") != path.rpartition("/")[2]]
        return out


def test_an_item_is_claimed_with_the_quota_used_up(cli, monkeypatch):
    """The point of #572: orient, claim, dev pr and integrate failed for the rest of an hour, several times a day."""
    cli.spent, cli.rest = math.inf, Board()
    monkeypatch.setattr(board.time, "sleep", lambda s: None)
    board.repo_labels.cache_clear()
    try:
        assert board.claim(12, "builder", "12-x").startswith("#12 claimed by builder")
    finally:
        board.repo_labels.cache_clear()
    assert [x["name"] for x in cli.rest.on] == ["P1", "status:in-progress"]
    assert len(cli.rest.said) == 1 and cli.rest.writes[-1][2] == {"assignees": ["octo"]}
    assert cli.sent("issue") == board_gh.GH_QUOTA_TRIES  # the first read alone asked GraphQL


# ---- how long a call may take, whatever happens ----


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.now += seconds


HAPPENS = st.sampled_from(["ok", "drop", "after", "late", "throttle", "spent", "spent after", "hang"])


class Weather:
    """GitHub under one comment: each call meets the next of `turns`, then all goes well."""

    def __init__(self, turns: list[str], clock: Clock) -> None:
        self.turns, self.clock = list(turns), clock
        self.posted: list[float] = []  # when each comment showed, or will

    def run(self, argv, input=None, timeout=None, **_):
        turn = self.turns.pop(0) if self.turns else "ok"
        if turn.startswith("spent") and argv[1] == "api":  # GraphQL's quota is nothing to a REST call
            turn = "ok"
        done = lambda code, out="", err="": subprocess.CompletedProcess(argv, code, out, err)  # noqa: E731
        if turn == "hang" and timeout is not None:
            self.clock.now += timeout
            raise subprocess.TimeoutExpired(argv, timeout)
        write = argv[1:3] == ["issue", "comment"] or argv[1:4] == ["api", "-X", "POST"]
        if write and turn in ("ok", "after", "spent after", "late"):
            self.posted.append(self.clock.now + (9.9 if turn == "late" else 0))
        if turn == "throttle":
            return done(1, err="HTTP 403: You have exceeded a secondary rate limit.")
        if turn.startswith("spent"):
            return done(1, err=f"GraphQL: {SPENT}")
        if turn in ("drop", "after", "late", "hang"):
            return done(1, err=TLS)
        if write:
            return done(0, "https://github.com/o/r/issues/4#issuecomment-1\n")
        if argv[2] == "rate_limit":
            return done(0, json.dumps({"remaining": 0, "reset": self.clock.now + 1200}))
        rows = [{"body": "x", "html_url": "u"}] * sum(at <= self.clock.now for at in self.posted)
        return done(0, json.dumps(rows))


WAITS = 90 + 120 + 3 * (3 + 5 + 9)  # GH_FLOOR + GH_BASE * 2**n twice; three times GH_NET_FLOOR + GH_NET_BASE * 2**n


@settings(deadline=None)  # each example has its own state directory: slow on a loaded machine
@given(st.lists(HAPPENS, max_size=40), st.booleans())
def test_a_write_lands_at_most_once_and_its_waits_are_bounded(tmp_path_factory, turns, remembered):
    """Whatever GitHub does: never a second comment, an answer only when one landed, and an end within the time the
    module states."""
    clock, rng = Clock(), random.Random()
    rng.uniform = lambda a, b: b  # the longest wait each jitter allows
    sky = Weather(turns, clock)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("state")))
        mp.setattr(board.subprocess, "run", sky.run)
        mp.setattr(paths, "root", lambda: Path("."))
        for name, value in {"GH_SLEEP": clock.sleep, "GH_RNG": rng, "GH_CLOCK": lambda: clock.now}.items():
            mp.setattr(board_gh, name, value)
        if remembered:
            quota_file().write_text(json.dumps({"reset": T0 + 1200}))
        try:
            board_gh.gh(*COMMENT)
            assert len(sky.posted) == 1
        except board.BoardError:
            assert len(sky.posted) <= 1
    assert WAITS + board_gh.GH_RECHECK_S == 381
    assert 381 + WAITS + board_gh.QUOTA_ASK_S == 672  # over both transports, on one budget of rechecks
    assert clock.now - T0 <= (381 if remembered or not any("spent" in t for t in turns) else 672)


def test_a_write_stops_when_its_rechecks_used_up_their_time(cli, monkeypatch):
    clock = Clock()
    sky = Weather(["drop", "ok", "hang"], clock)
    monkeypatch.setattr(board.subprocess, "run", sky.run)
    monkeypatch.setattr(board_gh, "GH_CLOCK", lambda: clock.now)
    monkeypatch.setattr(board_gh, "GH_SLEEP", clock.sleep)
    with pytest.raises(board.BoardError, match=r"no answer in .* s.*outcome is unknown"):
        board_gh.gh(*COMMENT)
    assert board_gh.GH_RECHECK_S <= clock.now - T0 <= board_gh.GH_RECHECK_S + 3 and sky.posted == []


@pytest.mark.parametrize(
    "turns", [["hang"], ["spent"] * 3 + ["ok", "hang"], ["throttle"], ["spent"] * 3 + ["ok", "throttle"]]
)
def test_a_bounded_call_ends_in_its_time_whichever_way_it_goes(cli, monkeypatch, turns):
    clock = Clock()
    monkeypatch.setattr(board.subprocess, "run", Weather(turns, clock).run)
    monkeypatch.setattr(board_gh, "GH_CLOCK", lambda: clock.now)
    monkeypatch.setattr(board_gh, "GH_SLEEP", clock.sleep)
    with pytest.raises(board.BoardError, match=r"no answer in 20 s|secondary"):
        board_gh.gh("issue", "view", "4", "-R", "o/r", "--json", "body", timeout=20)
    assert clock.now - T0 <= 20


# ---- the classification every call site relies on ----

KINDS = [
    (("issue", "list", "-R", "o/r", "--json", "number"), "read"),
    (("pr", "view", "7", "-R", "o/r", "--json", "headRefOid"), "read"),
    (("run", "download", "1", "-R", "o/r", "-n", "x", "-D", "dir"), "read"),
    (("api", "repos/o/r/compare/a...b", "--jq", ".commits[].sha"), "read"),
    (("api", "--paginate", "repos/o/r/pulls/3/files", "--jq", ".[].filename"), "read"),
    (("api", "graphql", "-f", "owner=o", "-F", "n=3", "-f", "query=query($n: Int!) { x }"), "read"),
    (("api", "graphql", "-f", "query=\n  mutation($a: ID!) { addSubIssue }"), "write"),
    (("api", "graphql", "--raw-field=query=mutation{x}"), "write"),
    (("api", "graphql", "-fquery=mutation{x}"), "write"),
    (("api", "graphql", "-f", "query=query A { x } mutation B { y }", "-f", "operationName=B"), "write"),
    (("api", "graphql", "-f", "query=# first\nfragment F on I { id }\nmutation { y }"), "write"),
    (("api", "graphql", "-F", "query=@q.graphql"), "write"),  # not read here, so not known to be one
    (("api", "graphql", "--input", "-"), "write"),
    (("api", "graphql", "-f", "query={ x }", "--input=body.json"), "write"),
    (("api", "graphql"), "write"),
    (("api", "graphql", "--raw-field", "query={ mutations { x } }"), "read"),
    (("api", "-XPOST", "repos/o/r/issues"), "write"),
    (("api", "repos/o/r/issues", "-ftitle=x"), "write"),
    (("api", "--method=PATCH", "repos/o/r/issues/1"), "write"),
    (("api", "-X", "POST", "repos/o/r/statuses/abc123", "-f", "state=success"), "idempotent"),
    (("api", "repos/o/r/issues/1/labels", "-f", "labels[]=x"), "write"),  # fields make gh POST
    (("api", "-X", "DELETE", "repos/o/r/git/refs/heads/x"), "idempotent"),
    (("issue", "edit", "3", "-R", "o/r", "--body-file", "-"), "idempotent"),
    (("pr", "edit", "3", "-R", "o/r", "--base", "main"), "idempotent"),
    (("label", "create", "x", "-R", "o/r", "--color", "fff", "--force"), "idempotent"),
    (("label", "create", "x", "-R", "o/r"), "write"),
    (("issue", "close", "3", "-R", "o/r", "--reason", "not planned"), "idempotent"),
    (("issue", "close", "3", "-R", "o/r", "--comment", "x"), "write"),
    (("pr", "close", "3", "-R", "o/r", "--comment=x"), "write"),
    (("issue", "create", "-R", "o/r"), "write"),
    (("issue", "comment", "3", "-R", "o/r"), "write"),
    (("pr", "merge", "3", "-R", "o/r"), "write"),
    (("pr", "create", "-R", "o/r"), "write"),
]


@pytest.mark.parametrize(("args", "kind"), KINDS)
def test_each_call_shape_has_its_kind(args, kind):
    assert board.gh_kind(args) == kind


@pytest.mark.parametrize(
    ("url", "name"),
    [
        (f"{at}{path}", name)
        for at in ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
        for path, name in [
            ("o/x", "o/x"), ("o/x.git", "o/x"), ("o/x.y", "o/x.y"), ("o/x.y.git", "o/x.y"), ("o/.github", "o/.github"),
            ("o/x.git.y", "o/x.git.y"),
        ]
    ],
)  # fmt: skip
def test_a_repository_name_may_hold_dots(monkeypatch, url, name):
    monkeypatch.setattr(paths, "git", lambda *a, **k: url)
    assert board_gh.repo() == name


@pytest.mark.parametrize("url", ["", "https://gitlab.com/o/x.git", "https://github.com/o", "git@github.com:o/x/y.git"])
def test_a_remote_that_is_no_github_repository_is_refused(monkeypatch, url):
    monkeypatch.setattr(paths, "git", lambda *a, **k: url)
    with pytest.raises(board.BoardError, match="no GitHub origin remote"):
        board_gh.repo()


KNOWN = {*board.GH_READS, *board.GH_IDEMPOTENT}


@given(st.lists(st.text(alphabet="abcdefghijklmnopqrstuvwxyz-", min_size=1, max_size=8), min_size=1, max_size=6))
def test_an_unknown_command_counts_as_a_write(args):
    """Fail safe: only commands known to read, or to set state, may be repeated blind."""
    head = tuple(args[:2])
    if head in KNOWN or args[0] in ("api", "search", "label", "issue", "pr"):
        return
    assert board.gh_kind(tuple(args)) == "write"


# ---- end to end: one injected TLS timeout ----


def test_board_claim_survives_a_tls_timeout_on_a_read_and_on_its_claim_comment(cli, monkeypatch):
    monkeypatch.setattr(board_state, "get", board_state.get)  # the real one, through the fake CLI
    monkeypatch.setattr(board.time, "sleep", lambda s: None)
    board.repo_labels.cache_clear()
    cli.drop = {0: ("before", TLS), 2: ("after", TLS)}  # the first issue read; the claim comment (it landed)
    try:
        assert board.claim(12, "builder", "12-x").startswith("#12 claimed by builder")
    finally:
        board.repo_labels.cache_clear()
    claims = [c for c in cli.comments[12] if "devkit:claim" in c["body"]]
    assert len(claims) == 1 and cli.sent("issue", "comment") == 1
    assert "status:in-progress" in cli.labels[12]


class KeepGh:
    """A monkeypatch that applies every patch but the one replacing `board_gh.gh`, which it keeps as `world_gh`: the
    fake_integrate world then answers gh at subprocess level, under the real gh() and its retries."""

    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.mp = mp
        self.world_gh: Callable[..., str] = lambda *a, **k: ""  # replaced by the world's board_gh.gh

    def setattr(self, target, name, value, *a, **k):
        if (target, name) == (board_gh, "gh"):
            self.world_gh = value
            return
        self.mp.setattr(target, name, value, *a, **k)


def test_integrate_survives_a_tls_timeout_on_a_read_and_on_its_merge(monkeypatch, tmp_path, capsys):
    keep = KeepGh(monkeypatch)
    inspect.unwrap(fake_integrate)(keep, tmp_path)  # the fixture's world, with the real board_gh.gh left in place
    world_gh, other_run = keep.world_gh, workflow.subprocess.run
    merged = {"done": False, "merges": 0, "views": 0}

    def run(cmd, input=None, **kw):
        if cmd[0] != "gh":
            return other_run(cmd, input=input, **kw)
        args = tuple(cmd[1:])
        if args[:2] == ("pr", "view") and args[-1] == "state":
            return subprocess.CompletedProcess(
                cmd, 0, json.dumps({"state": "MERGED" if merged["done"] else "OPEN"}), ""
            )
        if args[:2] == ("pr", "view"):
            merged["views"] += 1
            if merged["views"] == 1:
                return subprocess.CompletedProcess(cmd, 1, "", TLS)  # the first PR read never reached GitHub
        out = world_gh(*args, input=input)
        if args[:2] == ("pr", "merge"):
            merged["merges"] += 1
            merged["done"] = True
            return subprocess.CompletedProcess(cmd, 1, "", TLS)  # merged, but the answer was lost
        return subprocess.CompletedProcess(cmd, 0, out, "")

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(paths, "root", lambda: Path("."))
    monkeypatch.setattr(board_gh, "GH_SLEEP", lambda s: None)
    monkeypatch.setattr(workflow.subprocess, "run", run)
    assert workflow.integrate(7, harness_ok=True, dry_run=False) == 0
    assert merged["merges"] == 1 and merged["views"] > 1
    assert _last_json(capsys.readouterr().out)["outcome"] == "merged"
