"""devkit's `gh` calls answered over GitHub's REST API, for when its GraphQL quota is used up (#572).

`gh issue`, `gh pr`, `gh repo view`, `gh label list`, `gh release create` and `gh api graphql` spend GraphQL points:
5,000 an hour per user, shared by every session on the account. REST has a budget of its own. `answer` takes the
argument shapes devkit passes to `board_gh.gh`, makes the REST calls that ask the same, and returns the text gh prints:
the same JSON names and shapes, of nested objects the parts REST has (no reactions, no display names).

REST is the fallback, not the first choice: it has no joins. The open issues with their comments and links are 7 GraphQL
requests, and one REST call per issue that has any (about 100 for 313 issues).

What it cannot answer raises Unanswerable, never a guess: an argument or a field it does not know, a link between issues
it never read, and whether a review thread is resolved. A PR without one inline comment has no thread, which REST can
tell; so only a PR with threads waits for the quota.
"""

import json
import re
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache, partial
from itertools import islice, pairwise
from typing import Any
from urllib.parse import quote, urlencode

WORKERS = 8  # calls at once when each row of a list needs its own (GitHub refuses past 100)
NEVER = "0001-01-01T00:00:00Z"  # what gh prints for a time GitHub does not have yet
NEXT_PAGE = re.compile(r'^link:.*<([^>]+)>; rel="next"', re.I | re.M)
SWITCHES = {"--squash", "--draft", "--verify-tag", "--latest"}  # flags without a value
MANY = {"--label", "--add-label", "--remove-label"}  # flags gh takes more than once, each a comma-separated list

type Api = Callable[..., str]  # one `gh api <args>` call: its output


class Unanswerable(Exception):
    """REST has no answer to this call. The message completes "REST cannot ..."."""


def uses_graphql(args: tuple[str, ...]) -> bool:
    """Whether `gh args` spends GraphQL points: from gh 2.102.1's own requests. `gh run`, `gh label create` and
    `gh api <path>` are REST already."""
    if args[0] == "api":
        return "graphql" in args
    return args[0] in {"issue", "pr", "repo"} or args[:2] in {("label", "list"), ("release", "create")}


def pages(api: Api, path: str, key: str = "") -> Iterator[dict]:
    """The rows of a REST list (under `key` when it is wrapped), page by page along GitHub's own `next` links."""
    while path:
        head, _, body = api("-i", path).partition("\n\n")
        got = json.loads(body)
        if key and got.get("incomplete_results"):
            raise Unanswerable("list every match: GitHub's search timed out")
        yield from got[key] if key else got
        path = m[1] if (m := NEXT_PAGE.search(head)) else ""


def _each(f: Callable[[dict], dict], rows: list[dict]) -> list[dict]:
    """`f` of each row, WORKERS at a time; the first failure drops the calls not yet made."""
    with ThreadPoolExecutor(WORKERS) as pool:
        try:
            return list(pool.map(f, rows))
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise


@dataclass(frozen=True)
class _Ask:
    """One gh call taken apart: the repository, the words before the flags, the flags' values and stdin."""

    api: Api
    repo: str
    words: list[str]
    flags: dict[str, str]
    input: str | None

    @property
    def number(self) -> str:
        if not (named := " ".join(self.words[2:])).isdigit():  # gh also takes a branch, a URL or nothing
            raise Unanswerable(f"look up {named or 'the current branch'}: only a number")
        return named

    @property
    def fields(self) -> str:
        if "--json" not in self.flags:
            raise Unanswerable("print this without --json")
        return self.flags["--json"]

    @property
    def limit(self) -> int:
        return int(self.flags.get("--limit", "30"))  # gh's own default

    @property
    def body(self) -> str:
        """The text of `--body-file -` or `--body`."""
        if (name := self.flags.get("--body-file") or self.flags.get("--notes-file")) not in (None, "-"):
            raise Unanswerable(f"read the text from {name}: pass it on stdin")
        return (self.input if name else self.flags.get("--body")) or ""

    def get(self, path: str) -> Any:
        return json.loads(self.api(f"repos/{self.repo}/{path}"))

    def pages(self, path: str, key: str = "") -> Iterator[dict]:
        return pages(self.api, f"repos/{self.repo}/{path}{'&' if '?' in path else '?'}per_page=100", key)

    def send(self, method: str, path: str, body: dict, *jq: str) -> str:
        """A write; its output is GitHub's JSON, or the one value `jq` picks (gh prints a new object's URL)."""
        pick = ("--jq", *jq) if jq else ()
        return self.api("-X", method, f"repos/{self.repo}/{path}", "--input", "-", *pick, input=json.dumps(body))


def _pick(have: dict[str, Callable[[], Any]], wanted: str) -> dict:
    """The `--json` fields `wanted`, each computed only when asked for."""
    fields = wanted.split(",")
    if unknown := [f for f in fields if f not in have]:
        raise Unanswerable(f"answer the field {', '.join(unknown)}")
    return {f: have[f]() for f in fields}


def _login(user: dict | None) -> dict:
    """An author as GraphQL names it: a bot without REST's `[bot]`, a deleted account as `ghost`."""
    return {"login": (user or {}).get("login", "ghost").removesuffix("[bot]")}


def _comment(c: dict) -> dict:
    return {
        "id": c["node_id"],
        "author": _login(c["user"]),
        "authorAssociation": c["author_association"],
        "body": c["body"] or "",
        "createdAt": c["created_at"],
        "url": c["html_url"],
    }


def _label(x: dict) -> dict:
    return {"id": x["node_id"], "name": x["name"], "description": x["description"] or "", "color": x["color"]}


# ---- issues ----


def _parent(url: str | None) -> dict | None:
    """The parent issue from its API URL, which is all a row carries: its number and its page."""
    if not url:
        return None
    where, _, number = url.partition("/repos/")[2].rpartition("/issues/")
    return {"number": int(number), "url": f"https://github.com/{where}/issues/{number}"}


def _issue(ask: _Ask, listed: bool, d: dict) -> dict:
    """An issue as `gh issue ... --json` prints it. Its links cost a call each only where its own counts name some (a
    row without counts is asked), and so do the comments of a `listed` one."""
    n = d["number"]

    def links(path: str, counts: str, count: str) -> dict:
        found = list(ask.pages(f"issues/{n}/{path}")) if (d.get(counts) or {}).get(count, 1) else []
        nodes = [
            {"id": x["node_id"], "number": x["number"], "title": x["title"], "state": x["state"].upper()}
            | {"url": x["html_url"]}
            for x in found
        ]
        return {"nodes": nodes, "totalCount": len(nodes)}

    def author() -> dict:
        user = d["user"] or {}
        return _login(user) | {"id": user.get("node_id", ""), "is_bot": user.get("type") == "Bot"}

    deps = "issue_dependencies_summary"
    have = {
        "number": lambda: n,
        "title": lambda: d["title"],
        "body": lambda: d["body"] or "",
        "state": lambda: "MERGED" if (d.get("pull_request") or {}).get("merged_at") else d["state"].upper(),
        "stateReason": lambda: (d.get("state_reason") or "").upper(),
        "createdAt": lambda: d["created_at"],
        "updatedAt": lambda: d["updated_at"],
        "url": lambda: d["html_url"],
        "author": author,
        "labels": lambda: [_label(x) for x in d["labels"]],
        "comments": lambda: (
            [_comment(c) for c in ask.pages(f"issues/{n}/comments")] if d["comments"] or not listed else []
        ),
        "blockedBy": lambda: links("dependencies/blocked_by", deps, "total_blocked_by"),
        "blocking": lambda: links("dependencies/blocking", deps, "total_blocking"),
        "subIssues": lambda: links("sub_issues", "sub_issues_summary", "total"),
        "parent": lambda: _parent(d.get("parent_issue_url")),
    }
    return _pick(have, ask.fields)


def _issue_list(ask: _Ask) -> str:
    """`gh issue list`: REST lists a repository's PRs among its issues, so those are dropped before the limit cuts."""
    state, labels = ask.flags.get("--state", "open"), ask.flags.get("--label")
    if search := ask.flags.get("--search"):
        terms = [f"repo:{ask.repo}", "is:issue", *([f"state:{state}"] if state != "all" else [])]
        terms += [f'label:"{x}"' for x in (labels or "").split(",") if x]
        rows = pages(ask.api, "search/issues?" + urlencode({"q": " ".join([*terms, search]), "per_page": 100}), "items")
    else:
        rows = ask.pages("issues?" + urlencode({"state": state} | ({"labels": labels} if labels else {})))
    found = list(islice((d for d in rows if "pull_request" not in d), ask.limit))
    return json.dumps(_each(partial(_issue, ask, True), found))


def _issue_view(ask: _Ask) -> str:
    return json.dumps(_issue(ask, False, ask.get(f"issues/{ask.number}")))


# ---- pull requests ----


def _rollup(ask: _Ask, sha: str, workflows: Callable[[], dict[int, str]]) -> list[dict]:
    """statusCheckRollup of a head: every check run, then the latest commit status of each context. A check run names
    its suite, the suite's workflow run its workflow, and only the workflow its name (a run may have its own)."""
    runs = list(ask.pages(f"commits/{sha}/check-runs?filter=all", "check_runs"))
    named: dict[int, str] = {}
    if any((r.get("app") or {}).get("slug") == "github-actions" for r in runs):
        found = ask.pages(f"actions/runs?head_sha={sha}", "workflow_runs")
        named = {r["check_suite_id"]: workflows().get(r["workflow_id"]) or r["name"] for r in found}
    checks = [
        {
            "__typename": "CheckRun",
            "name": r["name"],
            "workflowName": named.get((r.get("check_suite") or {}).get("id"), ""),
            "status": r["status"].upper(),
            "conclusion": (r["conclusion"] or "").upper(),
            "startedAt": r["started_at"] or NEVER,
            "completedAt": r["completed_at"] or NEVER,
            "detailsUrl": r["details_url"] or "",
        }
        for r in runs
    ]
    return checks + [
        {
            "__typename": "StatusContext",
            "context": s["context"],
            "state": s["state"].upper(),
            "startedAt": s["created_at"],
            "targetUrl": s["target_url"] or "",
        }
        for s in ask.pages(f"commits/{sha}/status", "statuses")
    ]


def _review(r: dict) -> dict:
    return {
        "author": _login(r["user"]),
        "authorAssociation": r["author_association"],
        "body": r["body"] or "",
        "state": r["state"],
        "submittedAt": r.get("submitted_at"),
        "url": r["html_url"],
    }


def _latest(reviews: Iterable[dict]) -> list[dict]:
    """Each reviewer's last review in `reviews` (oldest first, as GitHub lists them)."""
    return list({r["author"]["login"]: r for r in reviews}.values())


def _pr(ask: _Ask, workflows: Callable[[], dict[int, str]], d: dict) -> dict:
    """A pull request as `gh pr ... --json` prints it.

    reviewDecision: REST does not say whether the base branch still wants an approval, so it is only
    CHANGES_REQUESTED, while one reviewer's last approval or refusal is a refusal, or "". GitHub itself refuses a merge
    that lacks an approval."""
    n, head, base = d["number"], d["head"], d["base"]

    @cache
    def reviews() -> list[dict]:  # as GraphQL counts them: submitted, and not the author's own
        found = [_review(r) for r in ask.pages(f"pulls/{n}/reviews")]
        return [r for r in found if r["state"] != "PENDING" and r["author"] != _login(d["user"])]

    def decision() -> str:
        last = _latest(r for r in reviews() if r["state"] != "COMMENTED")
        return "CHANGES_REQUESTED" if any(r["state"] == "CHANGES_REQUESTED" for r in last) else ""

    have = {
        "number": lambda: n,
        "title": lambda: d["title"],
        "body": lambda: d["body"] or "",
        "url": lambda: d["html_url"],
        "state": lambda: "MERGED" if d["merged_at"] else d["state"].upper(),
        "isDraft": lambda: d["draft"],
        "createdAt": lambda: d["created_at"],
        "headRefName": lambda: head["ref"],
        "headRefOid": lambda: head["sha"],
        "baseRefName": lambda: base["ref"],
        # a deleted fork leaves no head repository
        "isCrossRepository": lambda: (head["repo"] or {}).get("full_name") != base["repo"]["full_name"],
        "files": lambda: [
            {"path": f["filename"], "additions": f["additions"], "deletions": f["deletions"]}
            | {"changeType": "DELETED" if f["status"] == "removed" else f["status"].upper()}
            for f in ask.pages(f"pulls/{n}/files")
        ],
        "statusCheckRollup": lambda: _rollup(ask, head["sha"], workflows),
        "latestReviews": lambda: _latest(reviews()),
        "reviewDecision": decision,
    }
    return _pick(have, ask.fields)


def _prs(ask: _Ask, rows: list[dict]) -> list[dict]:
    @cache
    def workflows() -> dict[int, str]:
        return {w["id"]: w["name"] for w in ask.pages("actions/workflows", "workflows")}

    return _each(partial(_pr, ask, workflows), rows)


def _pr_list(ask: _Ask) -> str:
    """`gh pr list`. REST has no `merged` state, and its own `head` filter leaves out forks: both are picked here."""
    state, base, head = ask.flags.get("--state", "open"), ask.flags.get("--base"), ask.flags.get("--head")
    query = {"state": "closed" if state == "merged" else state} | ({"base": base} if base else {})
    rows = (
        d
        for d in ask.pages("pulls?" + urlencode(query))
        if (state != "merged" or d["merged_at"]) and head in (None, d["head"]["ref"])
    )
    return json.dumps(_prs(ask, list(islice(rows, ask.limit))))


def _pr_view(ask: _Ask) -> str:
    return json.dumps(_prs(ask, [ask.get(f"pulls/{ask.number}")])[0])


# ---- the other reads ----


def _label_list(ask: _Ask) -> str:
    rows = [_label(x) for x in islice(ask.pages("labels"), ask.limit)]
    return json.dumps([_pick({k: partial(x.get, k) for k in x}, ask.fields) for x in rows])


def _repo_view(ask: _Ask) -> str:
    d = json.loads(ask.api(f"repos/{ask.words[2]}"))
    return json.dumps(_pick({"visibility": d["visibility"].upper}, ask.fields))


# ---- writes: each is one REST write, which prints what gh prints ----


def _must_have(ask: _Ask, labels: list[str]) -> list[str]:
    """`labels`, which the repository has. gh refuses to set one it lacks; REST would create it, so ask first."""
    have = {x["name"].casefold() for x in ask.pages("labels")} if labels else set()
    if lacking := [x for x in labels if x.casefold() not in have]:
        raise Unanswerable(f"set labels this repository lacks: {', '.join(lacking)}")
    return labels


def _names(ask: _Ask, flag: str) -> list[str]:
    return [x for x in ask.flags.get(flag, "").split(",") if x]


def _post_comment(ask: _Ask) -> str:
    return ask.send("POST", f"issues/{ask.number}/comments", {"body": ask.body}, ".html_url")


def _issue_create(ask: _Ask) -> str:
    labels = _must_have(ask, _names(ask, "--label"))
    return ask.send("POST", "issues", {"title": ask.flags["--title"], "body": ask.body, "labels": labels}, ".html_url")


def _pr_create(ask: _Ask) -> str:
    named = {k: ask.flags[f"--{k}"] for k in ("title", "head", "base")}
    return ask.send("POST", "pulls", named | {"body": ask.body, "draft": "--draft" in ask.flags}, ".html_url")


def _edit(ask: _Ask) -> str:
    """`gh issue edit` and `gh pr edit`. The new labels go on before the old ones come off: an issue seen in between
    has two statuses, not none, which would read as ready."""
    n, pr = ask.number, ask.words[0] == "pr"
    add, remove = _must_have(ask, _names(ask, "--add-label")), _names(ask, "--remove-label")
    patch = {"body": ask.body} if "--body-file" in ask.flags else {}
    if base := ask.flags.get("--base"):
        patch["base"] = base
    if patch:
        ask.send("PATCH", f"{'pulls' if pr else 'issues'}/{n}", patch)
    if add:
        ask.send("POST", f"issues/{n}/labels", {"labels": add})
    if remove:
        gone = {x.casefold() for x in remove}
        for x in [x["name"] for x in ask.pages(f"issues/{n}/labels") if x["name"].casefold() in gone]:
            try:
                ask.api("-X", "DELETE", f"repos/{ask.repo}/issues/{n}/labels/{quote(x, safe='')}")
            except RuntimeError as e:
                if "HTTP 404" not in str(e):  # someone else took it off, or a dropped try did
                    raise
    if who := ask.flags.get("--add-assignee"):
        login = ask.api("user", "--jq", ".login").strip() if who == "@me" else who
        ask.send("POST", f"issues/{n}/assignees", {"assignees": [login]})
    return f"https://github.com/{ask.repo}/{'pull' if pr else 'issues'}/{n}\n"


def _close(ask: _Ask) -> str:
    if ask.words[0] == "pr":
        ask.send("PATCH", f"pulls/{ask.number}", {"state": "closed"})
    else:
        reason = ask.flags.get("--reason", "completed").replace(" ", "_")
        ask.send("PATCH", f"issues/{ask.number}", {"state": "closed", "state_reason": reason})
    return ""


def _merge(ask: _Ask) -> str:
    if "--squash" not in ask.flags:
        raise Unanswerable("merge except by --squash")
    named = {"--subject": "commit_title", "--body": "commit_message", "--match-head-commit": "sha"}
    how = {to: ask.flags[name] for name, to in named.items() if name in ask.flags}
    ask.send("PUT", f"pulls/{ask.number}/merge", {"merge_method": "squash"} | how)
    return ""


def _release(ask: _Ask) -> str:
    tag = ask.words[2]
    if "--verify-tag" in ask.flags:
        ask.get(f"git/ref/tags/{quote(tag)}")  # GitHub would create a missing tag: a 404 stops here
    new = {"tag_name": tag, "name": ask.flags.get("--title", tag), "body": ask.body}
    return ask.send("POST", "releases", new | ({"make_latest": "true"} if "--latest" in ask.flags else {}), ".html_url")


# ---- GraphQL: the queries devkit sends, known by what they select ----

NODES: dict[str, tuple[str, int]] = {}  # an issue's node id, all a mutation names, -> its repository and number

# The names each query may use. One more field, or another page size, is a question this module does not answer yet.
SELECTS = {
    "issue": "query owner String name number Int repository issue id state stateReason blockedBy first 100 nodes url",
    "addBlockedBy": "mutation issue ID blocker addBlockedBy input issueId blockingIssueId number",
    "addSubIssue": "mutation parent ID sub replace Boolean addSubIssue input issueId subIssueId replaceParent issue number",
    "pullRequest": "query owner String name n Int repository pullRequest number author login headRefOid commits last 1 nodes "
    "commit committedDate comments 50 body createdAt url reviews state submittedAt reviewThreads first 100 pageInfo "
    "hasNextPage isResolved path line",
}


def _query(args: tuple[str, ...]) -> tuple[str, dict[str, str]]:
    """(which of SELECTS the call sends, its variables)."""
    fields = [b for a, b in pairwise(args) if a in ("-f", "-F")]
    if len(args) != 2 + 2 * len(fields):  # --paginate, --jq: the statistics' own queries
        raise Unanswerable("answer this GraphQL query")
    values = {k: v for k, _, v in (f.partition("=") for f in fields)}
    words = set(re.findall(r"\w+", values.pop("query", "")))
    kind = next((k for k, known in SELECTS.items() if k in words and words <= set(known.split())), "")
    if not kind:
        raise Unanswerable("answer this GraphQL query")
    return kind, values


def learn(args: tuple[str, ...], out: str) -> str:
    """`out`, gh's own answer to `args`, after noting which issue a node id in it names: a mutation sent later, when
    the quota is gone, knows its issues by node id only."""
    if args[:2] == ("api", "graphql"):
        try:
            kind, values = _query(args)
            if kind == "issue" and (d := json.loads(out)["data"]["repository"]["issue"]):
                NODES[d["id"]] = f"{values['owner']}/{values['name']}", int(values["number"])
        except (Unanswerable, ValueError, KeyError, TypeError):
            pass  # another query, or an answer its caller will refuse
    return out


def _linked(node: str) -> tuple[str, int]:
    if node not in NODES:
        raise Unanswerable("link an issue it did not read")
    return NODES[node]


def _graphql(args: tuple[str, ...], api: Api) -> str:
    kind, v = _query(args)
    if kind == "issue":
        repo, n = f"{v['owner']}/{v['name']}", int(v["number"])
        d = json.loads(api(f"repos/{repo}/issues/{n}"))
        if "pull_request" in d:  # GraphQL finds no issue under a PR's number
            return json.dumps({"data": {"repository": {"issue": None}}})
        NODES[d["node_id"]] = repo, n
        blockers = pages(api, f"repos/{repo}/issues/{n}/dependencies/blocked_by?per_page=100")
        issue = {
            "id": d["node_id"],
            "state": d["state"].upper(),
            "stateReason": (d.get("state_reason") or "").upper() or None,
            "blockedBy": {"nodes": [{"url": b["html_url"]} for b in blockers]},
        }
        return json.dumps({"data": {"repository": {"issue": issue}}})
    if kind == "pullRequest":
        pr = _feedback(_Ask(api, f"{v['owner']}/{v['name']}", [], {}, None), int(v["n"]))
        return json.dumps({"data": {"repository": {"pullRequest": pr}}})
    # a link: REST names the issue it is filed under by number, and the other one by its database id
    under, other = (v["issue"], v["blocker"]) if kind == "addBlockedBy" else (v["parent"], v["sub"])
    (repo, n), (its_repo, its_number) = _linked(under), _linked(other)
    its_id = json.loads(api(f"repos/{its_repo}/issues/{its_number}"))["id"]
    ask = _Ask(api, repo, [], {}, None)
    if kind == "addBlockedBy":
        ask.send("POST", f"issues/{n}/dependencies/blocked_by", {"issue_id": its_id})
    else:
        ask.send("POST", f"issues/{n}/sub_issues", {"sub_issue_id": its_id, "replace_parent": v["replace"] == "true"})
    return json.dumps({"data": {kind: {"issue": {"number": n}}}})


def _feedback(ask: _Ask, n: int) -> dict:
    """A PR's conversation (board_brief.FEEDBACK_QUERY). REST lists inline review comments but not whether their
    thread is resolved, so only a PR without any is answered: it has no thread, unless the reader's own unsent review
    holds one."""
    d = ask.get(f"pulls/{n}")
    reviews = [_review(r) for r in ask.pages(f"pulls/{n}/reviews")]
    if any(True for _ in ask.pages(f"pulls/{n}/comments")) or any(r["state"] == "PENDING" for r in reviews):
        raise Unanswerable(f"tell which review threads of PR #{n} are resolved")
    said = [_comment(c) for c in ask.pages(f"issues/{n}/comments")]
    when = ask.get(f"commits/{d['head']['sha']}")["commit"]["committer"]["date"]
    return {
        "author": _login(d["user"]),
        "headRefOid": d["head"]["sha"],
        "commits": {"nodes": [{"commit": {"committedDate": when}}]},
        "comments": {"nodes": [{k: c[k] for k in ("author", "body", "createdAt", "url")} for c in said[-50:]]},
        "reviews": {
            "nodes": [{k: r[k] for k in ("author", "body", "state", "submittedAt", "url")} for r in reviews[-50:]]
        },
        "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []},
    }


# Each command devkit sends and the flags it sends with it; `-R` goes with every one but `repo view`.
SHAPES: dict[tuple[str, str], tuple[Callable[[_Ask], str], str]] = {
    ("issue", "list"): (_issue_list, "--state --label --search --limit --json"),
    ("issue", "view"): (_issue_view, "--json"),
    ("issue", "create"): (_issue_create, "--title --body --body-file --label"),
    ("issue", "edit"): (_edit, "--body-file --add-label --remove-label --add-assignee"),
    ("issue", "comment"): (_post_comment, "--body --body-file"),
    ("issue", "close"): (_close, "--reason"),
    ("pr", "list"): (_pr_list, "--state --base --head --limit --json"),
    ("pr", "view"): (_pr_view, "--json"),
    ("pr", "create"): (_pr_create, "--title --body --body-file --base --head --draft"),
    ("pr", "edit"): (_edit, "--body-file --base --add-label --remove-label"),
    ("pr", "comment"): (_post_comment, "--body --body-file"),
    ("pr", "close"): (_close, ""),
    ("pr", "merge"): (_merge, "--squash --subject --body --match-head-commit"),
    ("label", "list"): (_label_list, "--limit --json"),
    ("repo", "view"): (_repo_view, "--json"),
    ("release", "create"): (_release, "--title --notes-file --verify-tag --latest"),
}


def answer(args: tuple[str, ...], input: str | None, api: Api) -> str:
    """What `gh args` prints, by REST: `api(*args, input=...)` makes one `gh api` call. Unanswerable is raised before
    anything is written."""
    if args[:2] == ("api", "graphql"):
        return _graphql(args, api)
    if (shape := SHAPES.get(tuple(args[:2]))) is None:
        raise Unanswerable(f"do `gh {' '.join(args[:2])}`")
    does, known = shape
    words, flags, rest = [], {}, list(args)
    while rest:
        a = rest.pop(0)
        if not a.startswith("-"):
            words.append(a)
        elif a not in {"-R", *known.split()} or (a in flags and a not in MANY):
            raise Unanswerable(f"do `gh {' '.join(args[:2])}` with {a} here")  # one left out would be a wrong answer
        else:
            value = "" if a in SWITCHES else rest.pop(0)
            flags[a] = f"{flags[a]},{value}" if a in flags else value
    if "-R" not in flags and args[0] != "repo":
        raise Unanswerable("tell the repository without -R")
    return does(_Ask(api, flags.get("-R", ""), words, flags, input))
