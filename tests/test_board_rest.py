"""devkit.board_rest answers every gh call devkit makes from REST answers alone, in the shape gh prints (#572).

`GitHub` serves answers in the shape recorded from api.github.com on 2026-12-23, trimmed to the keys read and a few
that are not. Every list comes in pages of two rows, so each contract below also follows the `next` links.
"""

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest

from devkit import autopilot, board_brief, board_issue, board_rest, stats, workflow
from devkit.board_rest import NEVER, Unanswerable, answer

SHA = "a" * 40
T1, T2, T3 = "2026-12-01T10:00:00Z", "2026-12-02T10:00:00Z", "2026-12-03T10:00:00Z"


def user(login: str, kind: str = "User") -> dict:
    return {"login": login, "node_id": f"U_{login}", "type": kind, "site_admin": False}


def issue(n: int, **more) -> dict:
    """An issue as `GET issues/N` and each row of `GET issues` give it."""
    row = {
        "id": 9000 + n,
        "node_id": f"I_{n}",
        "number": n,
        "title": f"issue {n}",
        "html_url": f"https://github.com/o/r/issues/{n}",
        "user": user("octo"),
        "labels": [
            {"id": 1, "node_id": "LA_1", "name": "P1", "color": "d93f0b", "default": False, "description": None}
        ],
        "state": "open",
        "state_reason": None,
        "comments": 0,
        "created_at": T1,
        "updated_at": T2,
        "sub_issues_summary": {"total": 0, "completed": 0, "percent_completed": 0},
        "issue_dependencies_summary": {"blocked_by": 0, "total_blocked_by": 0, "blocking": 0, "total_blocking": 0},
        "body": f"body {n}",
    }
    return row | more


def comment(n: int, cid: int, body: str = "hi", who: dict | None = None, page: str = "issues") -> dict:
    return {
        "id": cid,
        "node_id": f"IC_{cid}",
        "html_url": f"https://github.com/o/r/{page}/{n}#issuecomment-{cid}",
        "user": who or user("octo"),
        "created_at": T2,
        "updated_at": T2,
        "author_association": "OWNER",
        "body": body,
    }


def pull(n: int, **more) -> dict:
    repo = {"full_name": "o/r"}
    row = {
        "number": n,
        "title": f"pr {n}",
        "body": f"Closes #{n}",
        "html_url": f"https://github.com/o/r/pull/{n}",
        "user": user("octo"),
        "state": "open",
        "draft": False,
        "merged_at": None,
        "created_at": T1,
        "head": {"ref": f"{n}-x", "sha": SHA, "repo": repo},
        "base": {"ref": "main", "sha": "b" * 40, "repo": repo},
    }
    return row | more


def review(login: str, state: str, when: str | None, rid: int = 1, body: str = "") -> dict:
    return {
        "id": rid,
        "node_id": f"PRR_{rid}",
        "user": user(login),
        "body": body,
        "state": state,
        "author_association": "MEMBER",
        "html_url": f"https://github.com/o/r/pull/20#pullrequestreview-{rid}",
    } | ({"submitted_at": when} if when else {})


def check_run(name: str, status: str = "completed", conclusion: str | None = "success", suite: int = 1, **more) -> dict:
    done = status == "completed"
    row = {
        "id": 5,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "started_at": T1 if done else None,
        "completed_at": T2 if done else None,
        "details_url": f"https://github.com/o/r/actions/runs/1/job/{suite}",
        "check_suite": {"id": suite},
        "app": {"slug": "github-actions"},
    }
    return row | more


ISSUES = [
    issue(7, comments=3, parent_issue_url="https://api.github.com/repos/o/r/issues/3"),
    issue(6, pull_request={"merged_at": None}),
    issue(5, issue_dependencies_summary={"total_blocked_by": 1, "total_blocking": 1}, sub_issues_summary={"total": 1}),
    issue(4, body=None, labels=[]),
]
DONE = [issue(2, state="closed", state_reason="completed"), issue(1, state="closed", state_reason="not_planned")]
DONE.insert(1, issue(20, state="closed", pull_request={"merged_at": T3}))


def lists() -> dict[str, list | tuple[str, list]]:
    """path -> the rows of a REST list, (key, rows) when the answer wraps them."""
    return {
        "repos/o/r/issues?state=open": ISSUES,
        "repos/o/r/issues?state=closed": DONE,
        "repos/o/r/issues?state=all&labels=type%3Abug": [*ISSUES, *DONE],
        "repos/o/r/issues/7/comments": [
            comment(7, 1),
            comment(7, 2, "beep", user("ci[bot]", "Bot")),
            comment(7, 3) | {"user": None},
        ],
        "repos/o/r/issues/4/comments": [],
        "repos/o/r/issues/5/dependencies/blocked_by": [issue(4, html_url="https://github.com/a/b/issues/4")],
        "repos/o/r/issues/5/dependencies/blocking": [issue(7)],
        "repos/o/r/issues/5/sub_issues": [issue(2, state="closed")],
        "repos/o/r/issues/5/comments": [],
        "repos/o/r/labels": [{"node_id": f"LA_{x}", "name": x, "color": "fff", "description": x} for x in "abc"],
        "repos/o/r/pulls?state=open": [
            pull(22, draft=True),
            pull(21, head=pull(21)["head"] | {"repo": None}),
            pull(20),
        ],
        "repos/o/r/pulls?state=open&base=main": [pull(20)],
        "repos/o/r/pulls?state=closed&base=main": [pull(19, state="closed"), pull(18, state="closed", merged_at=T3)],
        "repos/o/r/pulls?state=all": [pull(19, state="closed"), pull(18, state="closed", merged_at=T3), pull(17)],
        "repos/o/r/pulls/20/files": [
            {"filename": "a.py", "status": "modified", "additions": 1, "deletions": 2},
            {"filename": "b.py", "status": "removed", "additions": 0, "deletions": 9},
            {"filename": "c.py", "status": "added", "additions": 3, "deletions": 0},
        ],
        "repos/o/r/pulls/20/reviews": [
            review("ann", "CHANGES_REQUESTED", T1, 1, "fix it"),
            review("octo", "COMMENTED", T2, 2, "Verdict: merge, round 1, aaaaaaa"),
            review("ann", "COMMENTED", T3, 3),
        ],
        "repos/o/r/pulls/20/comments": [],
        "repos/o/r/issues/20/comments": [comment(20, 9, "ship it", page="pull")],
        f"repos/o/r/commits/{SHA}/check-runs?filter=all": (
            "check_runs",
            [
                check_run("check"),
                check_run("Analyze", "in_progress", None, 2),
                check_run("lint", suite=3, app={"slug": "other-app"}, details_url=None),
            ],
        ),
        f"repos/o/r/commits/{SHA}/status": (
            "statuses",
            [{"context": "local", "state": "success", "created_at": T3, "target_url": None}],
        ),
        f"repos/o/r/actions/runs?head_sha={SHA}": (
            "workflow_runs",
            [
                {"check_suite_id": 1, "workflow_id": 11, "name": "ci"},
                {"check_suite_id": 2, "workflow_id": 12, "name": "PR #20"},
                {"check_suite_id": 4, "workflow_id": 99, "name": "gone"},
            ],
        ),
        "repos/o/r/actions/workflows": ("workflows", [{"id": 11, "name": "ci"}, {"id": 12, "name": "CodeQL"}]),
    }


ONES = {
    **{f"repos/o/r/issues/{d['number']}": d for d in [*ISSUES, *DONE]},
    "repos/o/r/pulls/20": pull(20),
    f"repos/o/r/commits/{SHA}": {"commit": {"committer": {"date": T2}, "author": {"date": T1}}},
    "repos/o/r": {"visibility": "public", "private": False},
    "repos/o/r/git/ref/tags/v1.2.3": {"ref": "refs/tags/v1.2.3"},
}


class GitHub:
    """What `gh api` prints: `api(*args, input=...)`. A path nobody recorded fails the test."""

    def __init__(self) -> None:
        self.lists, self.ones = lists(), dict(ONES)
        self.reads: list[str] = []
        self.writes: list[tuple[str, str, Any]] = []  # (method, path, body)
        self.missing: set[str] = set()  # DELETE paths that are gone already

    def __call__(self, *args: str, input: str | None = None) -> str:
        if args[0] == "-X":
            return self.write(args, input)
        if args == ("user", "--jq", ".login"):
            return "octo\n"
        path = args[-1].removeprefix("https://api.github.com/")
        self.reads.append(path)
        if args[0] != "-i":
            return json.dumps(self.ones[path])
        path, _, page = path.partition("&page=")
        found = self.lists[re.sub(r"[?&]per_page=100$", "", path)]
        key, rows = found if isinstance(found, tuple) else ("", found)
        at = 2 * int(page or 0)
        part, more = rows[at : at + 2], len(rows) > at + 2
        head = "HTTP/2.0 200 OK\nX-Ratelimit-Remaining: 4000\n"
        if more:
            url = f"https://api.github.com/{path}"
            head += f'Link: <{url}&page=0>; rel="first", <{url}&page={at // 2 + 1}>; rel="next", <{url}&page=9>; rel="last"\n'
        return head + "\n" + json.dumps({"total_count": len(rows), key: part} if key else part)

    def write(self, args: tuple[str, ...], input: str | None) -> str:
        _, method, path, *rest = args
        if path in self.missing:
            raise RuntimeError("gh: Not Found (HTTP 404)")
        assert rest[:2] == ["--input", "-"] or method == "DELETE", args
        self.writes.append((method, path, json.loads(input) if input else None))
        return "https://github.com/o/r/new/1\n" if rest[2:] == ["--jq", ".html_url"] else "{}"


@pytest.fixture
def github() -> GitHub:
    return GitHub()


def comments_of_7() -> list[dict]:
    row = {"authorAssociation": "OWNER", "createdAt": T2}
    return [
        row | {"id": f"IC_{i}", "author": {"login": who}, "body": body}
        | {"url": f"https://github.com/o/r/issues/7#issuecomment-{i}"}
        for i, who, body in [(1, "octo", "hi"), (2, "ci", "beep"), (3, "ghost", "hi")]
    ]  # fmt: skip


def node(n: int, state: str = "OPEN", where: str = "o/r") -> dict:
    url = f"https://github.com/{where}/issues/{n}"
    return {"id": f"I_{n}", "number": n, "title": f"issue {n}", "state": state, "url": url}


NONE = {"nodes": [], "totalCount": 0}
LABEL = [{"id": "LA_1", "name": "P1", "description": "", "color": "d93f0b"}]
CHECKS = [
    {"__typename": "CheckRun", "name": "check", "workflowName": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}
    | {"startedAt": T1, "completedAt": T2, "detailsUrl": "https://github.com/o/r/actions/runs/1/job/1"},
    {"__typename": "CheckRun", "name": "Analyze", "workflowName": "CodeQL", "status": "IN_PROGRESS", "conclusion": ""}
    | {"startedAt": NEVER, "completedAt": NEVER, "detailsUrl": "https://github.com/o/r/actions/runs/1/job/2"},
    {"__typename": "CheckRun", "name": "lint", "workflowName": "", "status": "COMPLETED", "conclusion": "SUCCESS"}
    | {"startedAt": T1, "completedAt": T2, "detailsUrl": ""},
    {"__typename": "StatusContext", "context": "local", "state": "SUCCESS", "startedAt": T3, "targetUrl": ""},
]
ANN = {"author": {"login": "ann"}, "authorAssociation": "MEMBER", "body": "", "state": "COMMENTED", "submittedAt": T3}
ANN["url"] = "https://github.com/o/r/pull/20#pullrequestreview-3"
R = ("-R", "o/r")
BOARD = f"{board_issue.FIELDS},comments,{board_issue.ALL_LINK_FIELDS}"


def listed(n: int, **more) -> dict:
    row = {"number": n, "title": f"issue {n}", "labels": LABEL, "body": f"body {n}", "state": "OPEN", "updatedAt": T2}
    return row | {"comments": [], "blockedBy": NONE, "parent": None, "blocking": NONE, "subIssues": NONE} | more


# (the call devkit makes, what gh would print, the REST reads that answer it; each `+` is a further page)
READS = {
    "board fetch": (
        ("issue", "list", *R, "--state", "open", "--limit", "2000", "--json", BOARD),
        [
            listed(7, comments=comments_of_7(), parent={"number": 3, "url": "https://github.com/o/r/issues/3"}),
            listed(
                5,
                blockedBy={"nodes": [node(4, where="a/b")], "totalCount": 1},
                blocking={"nodes": [node(7)], "totalCount": 1},
                subIssues={"nodes": [node(2, "CLOSED")], "totalCount": 1},
            ),
            listed(4, body="", labels=[]),
        ],
        "issues?state=open + issues/7/comments + issues/5/dependencies/blocked_by issues/5/dependencies/blocking "
        "issues/5/sub_issues",
    ),
    "closed numbers": (
        ("issue", "list", *R, "--state", "closed", "--limit", "2000", "--json", "number,stateReason"),
        [{"number": 2, "stateReason": "COMPLETED"}, {"number": 1, "stateReason": "NOT_PLANNED"}],
        "issues?state=closed +",
    ),
    "a limit counts issues, not the PRs among them, and stops the paging": (
        ("issue", "list", *R, "--state", "open", "--limit", "1", "--json", "number"),
        [{"number": 7}],
        "issues?state=open",
    ),
    "issues by label": (
        ("issue", "list", *R, "--state", "all", "--label", "type:bug", "--limit", "1000", "--json", "number,createdAt"),
        [{"number": n, "createdAt": T1} for n in (7, 5, 4, 2, 1)],
        "issues?state=all&labels=type%3Abug + + +",
    ),
    "one issue": (
        ("issue", "view", "7", *R, "--json", BOARD),
        listed(7, comments=comments_of_7(), parent={"number": 3, "url": "https://github.com/o/r/issues/3"}),
        "issues/7 issues/7/comments +",
    ),
    "one issue always asks for its comments: a count may lag": (
        ("issue", "view", "4", *R, "--json", "body,author,comments"),
        {"body": "", "author": {"login": "octo", "id": "U_octo", "is_bot": False}, "comments": []},
        "issues/4 issues/4/comments",
    ),
    "a PR read as an issue": (("issue", "view", "20", *R, "--json", "state"), {"state": "MERGED"}, "issues/20"),
    "labels": (("label", "list", *R, "--limit", "500", "--json", "name"), [{"name": x} for x in "abc"], "labels +"),
    "files in flight": (
        ("pr", "list", *R, "--state", "open", "--base", "main", "--limit", "200", "--json", "number,headRefName,files"),
        [
            {
                "number": 20,
                "headRefName": "20-x",
                "files": [
                    {"path": "a.py", "additions": 1, "deletions": 2, "changeType": "MODIFIED"},
                    {"path": "b.py", "additions": 0, "deletions": 9, "changeType": "DELETED"},
                    {"path": "c.py", "additions": 3, "deletions": 0, "changeType": "ADDED"},
                ],
            }
        ],
        "pulls?state=open&base=main pulls/20/files +",
    ),
    "open PRs": (
        ("pr", "list", *R, "--state", "open", "--limit", "1000", "--json", "number,url,isCrossRepository,isDraft"),
        [
            {"number": n, "url": f"https://github.com/o/r/pull/{n}", "isCrossRepository": n == 21, "isDraft": n == 22}
            for n in (22, 21, 20)
        ],
        "pulls?state=open +",
    ),
    "PRs on a branch": (
        ("pr", "list", *R, "--head", "21-x", "--state", "open", "--json", "number,isCrossRepository"),
        [{"number": 21, "isCrossRepository": True}],
        "pulls?state=open +",
    ),
    "merged PRs": (
        ("pr", "list", *R, "--state", "merged", "--base", "main", "--limit", "200", "--json", "number,body"),
        [{"number": 18, "body": "Closes #18"}],
        "pulls?state=closed&base=main",
    ),
    "every PR": (
        ("pr", "list", *R, "--state", "all", "--limit", "1000", "--json", "number,state,headRefOid"),
        [{"number": n, "state": s, "headRefOid": SHA} for n, s in ((19, "CLOSED"), (18, "MERGED"), (17, "OPEN"))],
        "pulls?state=all +",
    ),
    "integrate's PR": (
        ("pr", "view", "20", *R, "--json", workflow.PR_FIELDS),
        {
            "headRefName": "20-x",
            "headRefOid": SHA,
            "baseRefName": "main",
            "isCrossRepository": False,
            "title": "pr 20",
            "body": "Closes #20",
            "state": "OPEN",
            "isDraft": False,
            "statusCheckRollup": CHECKS,
            "latestReviews": [ANN],  # her last review; the author's own is not listed
            "reviewDecision": "CHANGES_REQUESTED",  # a later comment does not lift her refusal
        },
        f"pulls/20 commits/{SHA}/check-runs?filter=all + actions/runs?head_sha={SHA} actions/workflows + "
        f"commits/{SHA}/status pulls/20/reviews +",
    ),
    "the head alone": (("pr", "view", "20", *R, "--json", "headRefOid"), {"headRefOid": SHA}, "pulls/20"),
    "autopilot's PRs": (
        ("pr", "list", *R, "--state", "open", "--base", "main", "--limit", "100", "--json", autopilot.LIST_FIELDS),
        [
            {"number": 20, "headRefName": "20-x", "headRefOid": SHA, "baseRefName": "main", "isCrossRepository": False}
            | {"isDraft": False, "statusCheckRollup": CHECKS, "latestReviews": [ANN]}
            | {"reviewDecision": "CHANGES_REQUESTED"}
        ],
        f"pulls?state=open&base=main commits/{SHA}/check-runs?filter=all + actions/runs?head_sha={SHA} "
        f"actions/workflows + commits/{SHA}/status pulls/20/reviews +",
    ),
    "the repository": (("repo", "view", "o/r", "--json", "visibility"), {"visibility": "PUBLIC"}, ""),
}


def short(reads: list[str]) -> str:
    """The paths without what every one carries; a further page is `+`."""
    out = [re.sub(r"[?&]per_page=100", "", p.removeprefix("repos/o/r").removeprefix("/")) for p in reads]
    return " ".join("+" if "&page=" in p else p for p in out)


@pytest.mark.parametrize("name", READS)
def test_a_read_gives_what_gh_prints(github, name):
    args, printed, reads = READS[name]
    assert json.loads(answer(args, None, github)) == printed
    assert short(github.reads) == reads


def test_a_row_without_counts_is_asked_for_its_links(github):
    """An answer without GitHub's summaries says nothing about links: assuming none would unblock a waiting item."""
    bare = {k: v for k, v in issue(5).items() if not k.endswith("_summary")}
    github.lists["repos/o/r/issues?state=open"] = [bare]
    got = json.loads(answer(("issue", "list", *R, "--json", "blockedBy"), None, github))
    assert [x["number"] for x in got[0]["blockedBy"]["nodes"]] == [4]


def test_more_comments_than_one_page_are_all_there(github):
    github.lists["repos/o/r/issues/7/comments"] = [comment(7, i) for i in range(1, 122)]
    got = json.loads(answer(("issue", "view", "7", *R, "--json", "comments"), None, github))
    assert [c["url"].rpartition("-")[2] for c in got["comments"]] == [str(i) for i in range(1, 122)]


def test_a_search_asks_for_the_same_issues_and_refuses_a_partial_answer(github):
    args = ("issue", "list", *R, "--state", "open", "--search", 'in:title "suite-audit:"', "--json", "number,title")
    q = "search/issues?q=repo%3Ao%2Fr+is%3Aissue+state%3Aopen+in%3Atitle+%22suite-audit%3A%22"
    github.lists[q] = ("items", [issue(9)])
    assert json.loads(answer((*args, "--limit", "100"), None, github)) == [{"number": 9, "title": "issue 9"}]
    every = ("issue", "list", *R, "--state", "all", "--label", "type:test", "--search", "x", "--json", "number")
    github.lists["search/issues?q=repo%3Ao%2Fr+is%3Aissue+label%3A%22type%3Atest%22+x"] = ("items", [issue(8)])
    assert json.loads(answer(every, None, github)) == [{"number": 8}]

    def partial(*a, input=None):
        return github(*a).replace('{"total_count"', '{"incomplete_results": true, "total_count"')

    with pytest.raises(Unanswerable, match="timed out"):
        answer(args, None, partial)


@pytest.mark.parametrize(
    ("reviews", "latest", "decision"),
    [
        ([], [], ""),
        ([review("ann", "APPROVED", T1)], ["APPROVED"], ""),
        ([review("ann", "CHANGES_REQUESTED", T1), review("ann", "APPROVED", T2)], ["APPROVED"], ""),
        ([review("ann", "CHANGES_REQUESTED", T1), review("ann", "DISMISSED", T2)], ["DISMISSED"], ""),
        ([review("ann", "APPROVED", T1), review("bob", "CHANGES_REQUESTED", T2)], ["APPROVED", "CHANGES_REQUESTED"],
         "CHANGES_REQUESTED"),
        ([review("octo", "COMMENTED", T1)], [], ""),  # the author's own
        ([review("ann", "PENDING", None)], [], ""),  # not sent yet
    ],
)  # fmt: skip
def test_a_review_decision_is_a_standing_refusal_or_nothing(github, reviews, latest, decision):
    github.lists["repos/o/r/pulls/20/reviews"] = reviews
    got = json.loads(answer(("pr", "view", "20", *R, "--json", "latestReviews,reviewDecision"), None, github))
    assert [r["state"] for r in got["latestReviews"]] == latest and got["reviewDecision"] == decision


def test_a_head_without_checks_costs_no_workflow_reads(github):
    github.lists[f"repos/o/r/commits/{SHA}/check-runs?filter=all"] = ("check_runs", [])
    github.lists[f"repos/o/r/commits/{SHA}/status"] = ("statuses", [])
    got = json.loads(answer(("pr", "view", "20", *R, "--json", "statusCheckRollup"), None, github))
    assert got == {"statusCheckRollup": []} and "actions" not in short(github.reads)


def test_a_failed_read_stops_a_list(github):
    del github.lists["repos/o/r/issues/7/comments"]
    with pytest.raises(KeyError):
        answer(("issue", "list", *R, "--json", "number,comments"), None, github)


# ---- writes: the one REST write each makes, and what gh prints ----

NEW = "https://github.com/o/r/new/1\n"
WRITES = {
    "a comment": (
        ("issue", "comment", "7", *R, "--body-file", "-"),
        "text\n",
        [("POST", "repos/o/r/issues/7/comments", {"body": "text\n"})],
        NEW,
    ),
    "a comment on a PR": (
        ("pr", "comment", "20", *R, "--body", "CI ran"),
        None,
        [("POST", "repos/o/r/issues/20/comments", {"body": "CI ran"})],
        NEW,
    ),
    "an issue": (
        ("issue", "create", *R, "--title", "T", "--body-file", "-", "--label", "a,B"),
        "body",
        [("POST", "repos/o/r/issues", {"title": "T", "body": "body", "labels": ["a", "B"]})],
        NEW,
    ),
    "an issue without labels": (
        ("issue", "create", *R, "--title", "T", "--body-file", "-"),
        "body",
        [("POST", "repos/o/r/issues", {"title": "T", "body": "body", "labels": []})],
        NEW,
    ),
    "a body": (
        ("issue", "edit", "7", *R, "--body-file", "-"),
        "new",
        [("PATCH", "repos/o/r/issues/7", {"body": "new"})],
        "https://github.com/o/r/issues/7\n",
    ),
    "an assignee": (
        ("issue", "edit", "7", *R, "--add-assignee", "@me"),
        None,
        [("POST", "repos/o/r/issues/7/assignees", {"assignees": ["octo"]})],
        "https://github.com/o/r/issues/7\n",
    ),
    "an assignee by name": (
        ("issue", "edit", "7", *R, "--add-assignee", "ann"),
        None,
        [("POST", "repos/o/r/issues/7/assignees", {"assignees": ["ann"]})],
        "https://github.com/o/r/issues/7\n",
    ),
    "a closed issue": (
        ("issue", "close", "7", *R, "--reason", "not planned"),
        None,
        [("PATCH", "repos/o/r/issues/7", {"state": "closed", "state_reason": "not_planned"})],
        "",
    ),
    "a closed issue, done": (
        ("issue", "close", "7", *R),
        None,
        [("PATCH", "repos/o/r/issues/7", {"state": "closed", "state_reason": "completed"})],
        "",
    ),
    "a closed PR": (("pr", "close", "20", *R), None, [("PATCH", "repos/o/r/pulls/20", {"state": "closed"})], ""),
    "a PR": (
        ("pr", "create", *R, "--base", "main", "--head", "7-x", "--title", "t", "--body-file", "-", "--draft"),
        "Closes #7",
        [
            ("POST", "repos/o/r/pulls", {"title": "t", "head": "7-x", "base": "main", "body": "Closes #7"}
             | {"draft": True})
        ],
        NEW,
    ),
    "a PR's base": (
        ("pr", "edit", "20", *R, "--base", "main"),
        None,
        [("PATCH", "repos/o/r/pulls/20", {"base": "main"})],
        "https://github.com/o/r/pull/20\n",
    ),
    "a PR's labels": (
        ("pr", "edit", "20", *R, "--add-label", "a,b"),
        None,
        [("POST", "repos/o/r/issues/20/labels", {"labels": ["a", "b"]})],
        "https://github.com/o/r/pull/20\n",
    ),
    "a merge": (
        ("pr", "merge", "20", *R, "--squash", "--subject", "s (#20)", "--body", "b", "--match-head-commit", SHA),
        None,
        [
            ("PUT", "repos/o/r/pulls/20/merge", {"merge_method": "squash", "commit_title": "s (#20)"}
             | {"commit_message": "b", "sha": SHA})
        ],
        "",
    ),
    "a release": (
        ("release", "create", "v1.2.3", *R, "--verify-tag", "--title", "v1.2.3", "--notes-file", "-", "--latest"),
        "notes",
        [
            ("POST", "repos/o/r/releases", {"tag_name": "v1.2.3", "name": "v1.2.3", "body": "notes"}
             | {"make_latest": "true"})
        ],
        NEW,
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", WRITES)
def test_a_write_is_one_rest_write(github, name):
    args, input, writes, printed = WRITES[name]
    assert answer(args, input, github) == printed
    assert github.writes == writes


def test_a_status_change_adds_the_new_label_first_and_drops_only_what_is_there(github):
    github.lists["repos/o/r/issues/7/labels"] = [{"name": x} for x in ("status:Ready", "P1", "a b/c")]
    github.lists["repos/o/r/labels"] += [{"name": "Status:review", "node_id": "", "color": "", "description": ""}]
    args = ("issue", "edit", "7", *R, "--add-label", "status:review", "--remove-label", "status:ready")
    args += ("--remove-label", "a b/c,stale")  # gh takes the flag again and again, as board_state.set_status sends it
    assert answer(args, None, github) == "https://github.com/o/r/issues/7\n"
    at = "repos/o/r/issues/7/labels"
    assert github.writes == [
        ("POST", at, {"labels": ["status:review"]}),
        ("DELETE", f"{at}/status%3AReady", None),
        ("DELETE", f"{at}/a%20b%2Fc", None),
    ]


def test_a_label_another_process_took_off_is_off_and_other_errors_are_not_hidden(github):
    at = "repos/o/r/issues/7/labels"
    github.lists[at] = [{"name": "x"}, {"name": "y"}]
    github.missing = {f"{at}/x"}
    answer(("issue", "edit", "7", *R, "--remove-label", "x,y"), None, github)
    assert github.writes == [("DELETE", f"{at}/y", None)]

    def forbidden(*a, input=None):
        if "DELETE" in a:
            raise RuntimeError("gh: Must have admin rights (HTTP 403)")
        return github(*a, input=input)

    with pytest.raises(RuntimeError, match="403"):
        answer(("issue", "edit", "7", *R, "--remove-label", "x"), None, forbidden)


@pytest.mark.parametrize(
    "args",
    [
        ("issue", "create", *R, "--title", "T", "--body-file", "-", "--label", "a,typo"),
        ("issue", "edit", "7", *R, "--body-file", "-", "--add-label", "typo"),
    ],
)
def test_a_label_the_repository_lacks_is_refused_before_any_write(github, args):
    """gh refuses it; REST would create the label."""
    with pytest.raises(Unanswerable, match="lacks: typo"):
        answer(args, "x", github)
    assert github.writes == []


def test_a_release_of_a_missing_tag_is_refused_before_any_write(github):
    del github.ones["repos/o/r/git/ref/tags/v1.2.3"]
    with pytest.raises(KeyError):
        answer(("release", "create", "v1.2.3", *R, "--verify-tag", "--notes-file", "-"), "n", github)
    assert github.writes == []


# ---- what it does not answer ----


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (("pr", "checks", "20", *R), "pr checks"),
        (("issue", "transfer", "7", "a/b", *R), "issue transfer"),
        (("issue", "list", *R, "--author", "ann", "--json", "number"), "with --author"),  # never a wider list
        (("issue", "list", *R, "--state=open", "--json", "number"), "with --state=open"),
        (("issue", "list", *R, "--state", "open", "--state", "all", "--json", "number"), "with --state"),
        (("pr", "view", "20", *R, "--json", "headRefOid,mergeStateStatus"), "the field mergeStateStatus"),
        (("pr", "view", *R, "--json", "number"), "the current branch"),
        (("pr", "view", "7-x", *R, "--json", "number"), "look up 7-x"),
        (("issue", "view", "7", *R), "without --json"),
        (("issue", "view", "7", "--json", "number"), "without -R"),
        (("issue", "comment", "7", *R, "--body-file", "notes.md"), "from notes.md"),
        (("pr", "merge", "20", *R, "--rebase"), "with --rebase"),
        (("pr", "merge", "20", *R), "except by --squash"),
    ],
)
def test_a_call_it_does_not_know_is_refused_not_guessed(github, args, why):
    with pytest.raises(Unanswerable, match=re.escape(why)):
        answer(args, None, github)
    assert github.writes == []


# ---- GraphQL queries ----


def query(text: str, **variables: str | int) -> tuple[str, ...]:
    """The arguments board_gh.graphql builds."""
    args = ["api", "graphql", "-f", f"query={text}"]
    for k, v in variables.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    return tuple(args)


def selected(text: str) -> dict:
    """The field names a query selects, nested, `nodes` and all."""
    words = re.findall(r"[A-Za-z_]+|[{}]", re.sub(r"\([^()]*\)", "", text.partition("{")[2]))
    tree: dict = {}
    stack, last = [tree], ""
    for w in words:
        if w == "{":
            stack.append(stack[-1][last])
        elif w == "}":
            stack.pop()
            if not stack:
                break
        else:
            stack[-1][w], last = {}, w
    return tree


def names(x: Any) -> dict:
    """The keys of an answer, nested; a list by its rows' keys together."""
    if isinstance(x, dict):
        return {k: names(v) for k, v in x.items()}
    out = {}
    for row in x if isinstance(x, list) else []:
        out |= names(row)
    return out


def test_an_issue_query_is_answered_field_by_field(github):
    args = query(board_issue.ISSUE_QUERY, owner="o", name="r", number=5)
    got = json.loads(answer(args, None, github))
    row = {"id": "I_5", "state": "OPEN", "stateReason": None}
    row["blockedBy"] = {"nodes": [{"url": "https://github.com/a/b/issues/4"}]}
    assert got == {"data": {"repository": {"issue": row}}}
    assert names(got["data"]) == selected(board_issue.ISSUE_QUERY)
    github.lists["repos/o/r/issues/1/dependencies/blocked_by"] = []
    done = json.loads(answer(query(board_issue.ISSUE_QUERY, owner="o", name="r", number=1), None, github))
    assert done["data"]["repository"]["issue"] | {"blockedBy": 0} == {
        "id": "I_1", "state": "CLOSED", "stateReason": "NOT_PLANNED", "blockedBy": 0,
    }  # fmt: skip
    a_pr = answer(query(board_issue.ISSUE_QUERY, owner="o", name="r", number=20), None, github)
    assert json.loads(a_pr) == {"data": {"repository": {"issue": None}}}


FEEDBACK = ("api", "graphql", "-f", "owner=o", "-f", "name=r", "-F", "n=20", "-f",
            f"query={board_brief.FEEDBACK_QUERY}")  # fmt: skip


def test_the_feedback_of_a_pr_without_inline_comments_is_complete(github):
    github.lists["repos/o/r/issues/20/comments"] = [comment(20, i) for i in range(60)]
    pr = json.loads(answer(FEEDBACK, None, github))["data"]["repository"]["pullRequest"]
    assert [c["url"].rpartition("-")[2] for c in pr["comments"]["nodes"]] == [str(i) for i in range(10, 60)]
    assert pr["commits"] == {"nodes": [{"commit": {"committedDate": T2}}]}  # the committer's date, not the author's
    assert [(r["author"]["login"], r["state"], r["body"]) for r in pr["reviews"]["nodes"]] == [
        ("ann", "CHANGES_REQUESTED", "fix it"), ("octo", "COMMENTED", "Verdict: merge, round 1, aaaaaaa"),
        ("ann", "COMMENTED", "")]  # fmt: skip
    want = selected(board_brief.FEEDBACK_QUERY)["repository"]["pullRequest"]
    assert pr["reviewThreads"] == {"pageInfo": {"hasNextPage": False}, "nodes": []}
    assert names(pr) | {"reviewThreads": 0} == want | {"reviewThreads": 0}


@pytest.mark.parametrize("sign", ["an inline comment", "an unsent review"])
def test_whether_a_review_thread_is_resolved_is_refused_not_guessed(github, sign):
    if sign == "an inline comment":
        github.lists["repos/o/r/pulls/20/comments"] = [{"id": 1, "path": "a.py", "body": "why?"}]
    else:
        github.lists["repos/o/r/pulls/20/reviews"] = [review("octo", "PENDING", None)]
    with pytest.raises(Unanswerable, match="which review threads of PR #20 are resolved"):
        answer(FEEDBACK, None, github)


def linked(monkeypatch) -> None:
    monkeypatch.setattr(board_rest, "NODES", {})


@pytest.mark.parametrize("by", ["REST", "GraphQL"])
def test_a_link_names_the_issues_an_earlier_read_found_by_either_way(github, monkeypatch, by):
    linked(monkeypatch)
    for n in (5, 4):
        args = query(board_issue.ISSUE_QUERY, owner="o", name="r", number=n)
        github.lists.setdefault(f"repos/o/r/issues/{n}/dependencies/blocked_by", [])
        out = answer(args, None, github)
        if by == "GraphQL":
            board_rest.NODES.clear()
            assert board_rest.learn(args, out) == out
        kept = dict(board_rest.NODES)
        monkeypatch.setattr(board_rest, "NODES", kept)
        assert kept[f"I_{n}"] == ("o/r", n)
    board_rest.NODES.update({"I_5": ("o/r", 5), "I_4": ("o/r", 4)})
    got = answer(query(board_issue.ADD_BLOCKED_BY, issue="I_5", blocker="I_4"), None, github)
    assert json.loads(got) == {"data": {"addBlockedBy": {"issue": {"number": 5}}}}
    for replace, sent in (("true", True), ("false", False)):
        args = query(board_issue.ADD_SUB_ISSUE, parent="I_5", sub="I_4", replace=replace)
        assert json.loads(answer(args, None, github)) == {"data": {"addSubIssue": {"issue": {"number": 5}}}}
        assert github.writes.pop() == (
            "POST", "repos/o/r/issues/5/sub_issues", {"sub_issue_id": 9004, "replace_parent": sent}
        )  # fmt: skip
    assert github.writes == [("POST", "repos/o/r/issues/5/dependencies/blocked_by", {"issue_id": 9004})]


def test_a_link_to_an_issue_nobody_read_is_refused(github, monkeypatch):
    linked(monkeypatch)
    with pytest.raises(Unanswerable, match="did not read"):
        answer(query(board_issue.ADD_BLOCKED_BY, issue="I_5", blocker="I_4"), None, github)
    assert github.writes == []


@pytest.mark.parametrize(
    "args",
    [
        query(stats.MERGED_QUERY, owner="o", name="r"),
        ("api", "graphql", "--paginate", "-f", f"query={stats.FINDINGS_QUERY}", "-F", "owner=o", "-F", "name=r"),
        query(board_issue.ISSUE_QUERY.replace("stateReason", "stateReason title"), owner="o", name="r", number=5),
        query(board_brief.FEEDBACK_QUERY.replace("last: 50", "last: 80"), owner="o", name="r", n=20),
        (*query(board_issue.ISSUE_QUERY, owner="o", name="r", number=5), "--jq", ".data"),
        ("api", "graphql", "--input", "-"),
        ("api", "graphql"),
    ],
)
def test_a_query_with_anything_more_is_refused(github, args):
    """One more field, another page size: the answer would lack it, and nobody would see that."""
    with pytest.raises(Unanswerable, match="GraphQL query"):
        answer(args, None, github)
    assert github.reads == []


@pytest.mark.parametrize(
    "out", ["", "[]", '{"data": {"repository": null}}', '{"data": {"repository": {"issue": null}}}']
)
def test_an_answer_without_an_issue_teaches_nothing(monkeypatch, out):
    linked(monkeypatch)
    args = query(board_issue.ISSUE_QUERY, owner="o", name="r", number=5)
    assert board_rest.learn(args, out) == out and board_rest.learn(("issue", "list"), out) == out
    assert board_rest.NODES == {}


# ---- every call site ----

DEVKIT = Path(board_rest.__file__).parent
STEPS = {("issue", "close"): {"--comment"}, ("pr", "close"): {"--comment"}, ("pr", "create"): {"--label"}}
STEPS[("pr", "merge")] = {"--delete-branch"}  # board_gh sends these as a call of their own
VERBS = [
    "list",
    "view",
    "create",
    "edit",
    "comment",
    "close",
    "reopen",
    "merge",
    "ready",
    "checks",
    "diff",
    "status",
    "delete",
    "transfer",
]


def call_sites() -> list[tuple[str, tuple[str, str], set[str], str | None]]:
    """(place, command, literal flags, literal --json fields) of each argument list in devkit that starts with a gh
    command: a call's arguments, or the list or tuple later passed to one."""
    out = []
    for path in sorted(DEVKIT.glob("*.py")):
        for tree in ast.walk(ast.parse(path.read_text())):
            if not isinstance(tree, ast.Call | ast.List | ast.Tuple):
                continue
            items = tree.args if isinstance(tree, ast.Call) else tree.elts
            words = [x.value if isinstance(x, ast.Constant) and isinstance(x.value, str) else None for x in items]
            if len(words) > 2 and words[0] in {"issue", "pr", "label", "repo", "release"} and words[1] in VERBS:
                flags = {w for w in words if w and re.fullmatch(r"-R|--[a-z-]+", w)}
                fields = words[words.index("--json") + 1] if "--json" in words else None
                out.append((f"{path.name}:{tree.lineno}", (words[0], words[1]), flags, fields))
    return out


def test_every_gh_call_in_devkit_has_a_rest_answer(github):
    """A new call, flag or field must get its answer here too, or it fails only once the quota is used up."""
    sites = [s for s in call_sites() if board_rest.uses_graphql(s[1])]
    assert len({s[1] for s in sites}) >= 14 and len(sites) >= 40
    for place, command, flags, fields in sites:
        assert command in board_rest.SHAPES, f"{place}: gh {' '.join(command)}"
        known = {"-R", *board_rest.SHAPES[command][1].split()} | STEPS.get(command, set())
        assert flags <= known, f"{place}: {flags - known}"
        if fields and command[1] in {"list", "view"}:
            target = () if command[1] == "list" else ("o/r",) if command[0] == "repo" else ("20",)
            at = () if command[0] == "repo" else (*R, "--base", "main") if command == ("pr", "list") else R
            json.loads(answer((*command, *target, *at, "--json", fields), None, github))


@pytest.mark.parametrize(
    ("args", "graphql"),
    [
        (("issue", "list"), True),
        (("pr", "merge", "3"), True),
        (("repo", "view", "o/r"), True),
        (("label", "list"), True),
        (("label", "create", "x"), False),
        (("release", "create", "v1"), True),
        (("release", "view", "v1"), False),
        (("run", "list"), False),
        (("api", "graphql", "-f", "query=x"), True),
        (("api", "repos/o/r/issues/1"), False),
    ],
)
def test_which_commands_spend_graphql_points(args, graphql):
    assert board_rest.uses_graphql(args) is graphql
