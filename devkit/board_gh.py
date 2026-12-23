"""The board's `gh` calls: one entry point, `gh`, that retries rate limits and dropped connections, re-reads GitHub
before repeating a write whose outcome is unknown, and asks over REST (devkit.board_rest) once GitHub's GraphQL quota is
used up (devkit.board has the whole story)."""

import contextlib
import functools
import json
import random
import re
import subprocess
import sys
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import quote

from devkit import backoff, board_rest, paths


class BoardError(RuntimeError):
    pass


class _QuotaSpent(BoardError):
    """GitHub refused a GraphQL request because the hourly quota is used up: the request did nothing."""


# GitHub's secondary rate limits answer 403 or 429; its guidance is to wait at least a minute, then exponentially
# longer (docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api). gh prints no headers, so
# the wait is GH_FLOOR plus full jitter (devkit.backoff). A refused request did nothing, so a retry is safe.
SECONDARY_LIMIT = re.compile(r"secondary rate limit|abuse detection|HTTP 429", re.I)
GH_TRIES: int = 3  # read on every gh call: board_related lowers it for one advisory read
GH_FLOOR, GH_BASE, GH_CAP = 60.0, 30.0, 240.0  # seconds
GH_SLEEP = time.sleep
GH_RNG = random.Random()  # noqa: S311 - retry jitter, not a secret
GH_CLOCK = time.time

# A network failure between gh and GitHub (#538): the call is retried after a short full-jitter wait, GH_NET_TRIES
# tries in all, inside each rate-limit try. Unlike a refusal, a dropped connection may come after GitHub acted, so
# only reads and idempotent writes retry blind; a write that adds something (gh_kind "write") retries only through
# its recheck, which re-reads GitHub first: landed -> its output, not landed -> the call again. A write without a
# recheck fails as before, saying its outcome is unknown. A write may land after the answer was lost (a 502 while GitHub
# still works on it), so it counts as not landed only when it still does not show after GH_POLLS, 10 s in all.
# The worst case of one write, beside the time its own tries take: two rate-limit waits (90 + 120 s), three short waits
# in each of the three rate-limit tries (17 s each) and GH_RECHECK_S for all its rechecks together: 381 s. One that GitHub
# refuses for the quota after such waits may have the waits again over REST, on the same GH_RECHECK_S, and QUOTA_ASK_S in
# between: 672 s. A command that writes twice (_in_steps) is two such writes.
TRANSIENT = re.compile(r"TLS handshake timeout|connection reset by peer|i/o timeout|\bEOF\b|HTTP 50[234]\b", re.I)
GH_NET_TRIES = 4
GH_NET_FLOOR, GH_NET_BASE, GH_NET_CAP = 1.0, 2.0, 30.0  # seconds
GH_SKEW = 120.0  # seconds: a write that landed is looked for this far before the call began (clock skew)
GH_POLLS = (2.0, 3.0, 5.0)  # seconds between the looks for a write that may land late
GH_RECHECK_S = 120.0  # seconds one write may spend on all its rechecks, their own waits and retries included
GH_READS = {
    ("issue", "list"), ("issue", "view"), ("pr", "list"), ("pr", "view"), ("pr", "diff"), ("pr", "checks"),
    ("label", "list"), ("repo", "view"), ("run", "list"), ("run", "view"), ("run", "download"), ("auth", "status"),
}  # fmt: skip
GH_IDEMPOTENT = {("issue", "edit"), ("pr", "edit"), ("label", "edit"), ("pr", "ready")}  # set state, add nothing
RECHECKS: dict[tuple[str, ...], Callable] = {}  # (gh, sub) -> a _recheck for a module's own write (devkit.release)
GH_STATUS_API = re.compile(r"^repos/[^/]+/[^/]+/statuses/\w+$")  # a commit status: the latest per context counts

# GitHub's primary limit (#572): 5,000 GraphQL points an hour per user, for every session on the account together. A
# refused request did nothing and cost nothing, and the points need not be gone: on 2026-12-23 GitHub counted one user
# on two counters, one used up and one with 2,000 points left, and refused 5 of 14 and 19 of 24 calls in a row while
# `gh api rate_limit` reported the other. So a read asks GH_QUOTA_TRIES times before it goes over REST, and the quota is
# remembered as used up, for every process until its reset, only when GitHub reports no point left.
PRIMARY_LIMIT = re.compile(r"API rate limit (?:already )?exceeded", re.I)
GH_QUOTA_TRIES = 3
QUOTA_FILE = "github-graphql.json"  # in paths.user_state_dir(): the quota is the user's, not one repository's
QUOTA_WINDOW = 3600.0  # seconds: no reset is further away, so a later one in the file is not believed
QUOTA_ASK_S = 30.0  # seconds to ask when the quota resets; without an answer the call goes over REST all the same
_UNTIL: ContextVar[float | None] = ContextVar("gh_until", default=None)  # when a recheck's own gh calls must be done


def _without(args: tuple[str, ...], *names: str) -> tuple[list[str], tuple[str, ...]]:
    """(each value of the flags `names` in `args`, `args` without them): `-n v`, `-nv`, `--name v` or `--name=v`."""
    found, rest, left = [], [], list(args)
    while left:
        a = left.pop(0)
        name, eq, value = a.partition("=") if a.startswith("--") else (a[:2], a[2:], a[2:].removeprefix("="))
        if name not in names or not a.startswith("-"):
            rest.append(a)
        elif eq or left:
            found.append(value if eq else left.pop(0))
    return found, tuple(rest)


def _flag(args: tuple[str, ...], *names: str) -> str | None:
    """The first value of the flags `names` in `args`, else None."""
    return next(iter(_without(args, *names)[0]), None)


def _api_method(args: tuple[str, ...]) -> str:
    """The HTTP method of `gh api ...`: -X/--method, else POST when it sends fields (gh's own default), else GET."""
    sends = _without(args, "-f", "-F", "--field", "--raw-field", "--input")[0]
    return (_flag(args, "-X", "--method") or ("POST" if sends else "GET")).upper()


def _reads_graphql(args: tuple[str, ...]) -> bool:
    """Whether `gh api graphql ...` only reads: its query is in the arguments and holds no mutation. A query from a file
    or stdin is not known, so it counts as a write."""
    fields = [f.partition("=") for f in _without(args, "-f", "-F", "--field", "--raw-field")[0]]
    queries = [v for k, _, v in fields if k == "query"]
    unread = _flag(args, "--input") is not None or any(q.startswith("@") for q in queries)
    return bool(queries) and not unread and not any(re.search(r"\bmutation\b", q) for q in queries)


def gh_kind(args: tuple[str, ...]) -> str:
    """The call's kind: "read", "idempotent" (repeating it leaves GitHub as one call would) or "write" (a repeat
    may add a second issue, comment or merge attempt). Anything not known as the first two is a write."""
    head = tuple(args[:2])
    if head in GH_READS or args[:1] == ("search",):
        return "read"
    if args[:1] == ("api",):
        method, rest = _api_method(args), [a for a in args[1:] if not a.startswith("-")]
        if "graphql" in rest:  # always a POST, whatever it asks
            return "read" if _reads_graphql(args) else "write"
        if method in ("GET", "HEAD"):
            return "read"
        if method in ("PUT", "DELETE") or (method == "POST" and any(GH_STATUS_API.match(a) for a in rest)):
            return "idempotent"
        return "write"
    if head in GH_IDEMPOTENT or (head == ("label", "create") and "--force" in args):
        return "idempotent"
    if head in (("issue", "close"), ("pr", "close"), ("issue", "reopen"), ("pr", "reopen")):
        return "write" if _flag(args, "-c", "--comment") is not None else "idempotent"
    return "write"


def _same(a: str | None, b: str | None) -> bool:
    return (a or "").replace("\r\n", "\n").strip() == (b or "").replace("\r\n", "\n").strip()


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _landed_comment(where: str, number: str, body: str, since: float) -> str | None:
    """The URL of a comment on issue or PR `number` with `body`, posted since `since` (less GH_SKEW), else None."""
    url = f"repos/{where}/issues/{number}/comments?since={_iso(since - GH_SKEW)}&per_page=100"
    rows = json.loads(gh("api", url, "--jq", "[.[] | {body, html_url}]") or "[]")
    found = [r["html_url"] for r in rows if _same(r.get("body"), body)]
    return found[-1] + "\n" if found else None


def _recheck(args: tuple[str, ...], input: str | None) -> Callable[[float], str | tuple[str, ...]] | None:
    """For a write, the re-read that settles a call whose connection dropped: `recheck(since)` returns the call's
    output when it landed, else the args to send again. None when no re-read can tell (such a call is not retried)."""
    head, where = tuple(args[:2]), _flag(args, "-R", "--repo")
    body = input if _flag(args, "-F", "--body-file") == "-" else _flag(args, "-b", "--body")
    if where is None:
        return None
    if head in (("issue", "comment"), ("pr", "comment")) and body is not None and len(args) > 2:
        return lambda since: _landed_comment(where, args[2], body, since) or args
    if head == ("issue", "create") and (title := _flag(args, "-t", "--title")) is not None and body is not None:

        def issue_created(since: float) -> str | tuple[str, ...]:
            url = (
                f"repos/{where}/issues?state=all&sort=created&direction=desc&per_page=30&since={_iso(since - GH_SKEW)}"
            )
            jq = "[.[] | select(.pull_request == null) | {title, body, html_url}]"
            rows = json.loads(gh("api", url, "--jq", jq) or "[]")
            found = [r["html_url"] for r in rows if r.get("title") == title and _same(r.get("body"), body)]
            return found[0] + "\n" if found else args

        return issue_created
    if head == ("pr", "create") and (branch := _flag(args, "-H", "--head")) is not None:

        def pr_created(since: float) -> str | tuple[str, ...]:
            rows = json.loads(
                gh("pr", "list", "-R", where, "--head", branch, "--state", "all", "--json", "url,createdAt")
            )
            found = [r["url"] for r in rows if (r.get("createdAt") or "") >= _iso(since - GH_SKEW)]
            return found[0] + "\n" if found else args

        return pr_created
    if head in (("issue", "close"), ("pr", "close"), ("pr", "merge")) and len(args) > 2:

        def settled(since: float) -> str | tuple[str, ...]:
            state = json.loads(gh(args[0], "view", args[2], "-R", where, "--json", "state"))["state"].upper()
            return "" if state == "MERGED" or (state == "CLOSED" and head != ("pr", "merge")) else args

        return settled
    return None


@dataclass
class _Call:
    """One call of `gh`, whichever way it goes to GitHub: what its retries need to know."""

    args: tuple[str, ...]  # as devkit wrote it, also when REST sends something else for it
    kind: str  # gh_kind(args)
    recheck: Callable[[float], str | tuple[str, ...]] | None
    since: float
    until: float | None  # no try and no wait goes past this
    recheck_s: float = GH_RECHECK_S  # what is left of its budget

    def __str__(self) -> str:
        return f"gh {' '.join(self.args[:3])}"

    def left(self) -> float | None:
        """Seconds until `until`; None without one."""
        return None if self.until is None else max(0.0, self.until - GH_CLOCK())

    def late(self) -> str:
        return f"{self}: no answer in {(self.until or 0) - self.since:g} s"

    def nap(self, seconds: float) -> None:
        GH_SLEEP(seconds if (left := self.left()) is None else min(seconds, left))


def _settle(call: _Call, polls: tuple[float, ...]) -> str | None:
    """What the write `call` printed, when GitHub shows that it landed; None when it does not, looked for once and again
    after each of `polls`, or when no re-read can tell. A look that fails leaves the outcome unknown, which raises."""
    if call.recheck is None:
        return None
    end = GH_CLOCK() + call.recheck_s
    looks = replace(call, until=end if call.until is None else min(end, call.until))
    token = _UNTIL.set(looks.until)
    try:
        for wait in (0.0, *polls):
            if wait:
                looks.nap(wait)
            if isinstance(seen := call.recheck(call.since), str):
                return seen
    except (BoardError, ValueError, KeyError, TypeError) as e:
        raise BoardError(
            f"{call}: re-reading GitHub to see whether it landed failed ({e}); "
            "the outcome is unknown: check GitHub before rerunning"
        ) from e
    finally:
        _UNTIL.reset(token)
        call.recheck_s = max(0.0, end - GH_CLOCK())
    return None


def _send(call: _Call, argv: tuple[str, ...], input: str | None) -> str:
    """The output of `gh argv`, sent for `call` and retried as the module says; a write that landed although its
    connection dropped gives what its recheck found instead."""
    dropped = ""  # the last try's connection error: GitHub may have acted on that try

    def once() -> subprocess.CompletedProcess:
        nonlocal dropped
        if dropped and (landed := _settle(call, GH_POLLS)) is not None:
            dropped = ""
            return subprocess.CompletedProcess(["gh", *argv], 0, landed, "")
        if (left := call.left()) == 0:
            raise BoardError(call.late())
        try:
            out = subprocess.run(
                ["gh", *argv],
                cwd=paths.root(),
                capture_output=True,
                text=True,
                input=input,
                check=False,
                timeout=left,
            )
        except subprocess.TimeoutExpired as e:
            unsure = "; the outcome is unknown: check GitHub before rerunning" if call.kind == "write" else ""
            raise BoardError(call.late() + unsure) from e
        lost = out.returncode != 0 and TRANSIENT.search(out.stderr)
        dropped = out.stderr.strip().splitlines()[-1][:200] if lost else ""
        return out

    def time_for(wait: float) -> bool:
        return (left := call.left()) is None or left > wait

    def net_hint(out: subprocess.CompletedProcess) -> float | None:
        again = dropped and (call.kind != "write" or call.recheck is not None)
        return 0.0 if again and time_for(GH_NET_FLOOR) else None

    def net() -> subprocess.CompletedProcess:
        return backoff.retry(
            once,
            net_hint,
            tries=GH_NET_TRIES,
            sleep=call.nap,
            rng=GH_RNG,
            base=GH_NET_BASE,
            cap=GH_NET_CAP,
            floor=GH_NET_FLOOR,
            on_wait=lambda w: print(f"{call}: network error ({dropped}); retrying in {w:.1f}s", file=sys.stderr),
        )

    def hint(out: subprocess.CompletedProcess) -> float | None:
        refused = out.returncode != 0 and SECONDARY_LIMIT.search(out.stderr + out.stdout)
        return 0.0 if refused and time_for(GH_FLOOR) else None

    out = backoff.retry(
        net,
        hint,
        tries=GH_TRIES,
        sleep=call.nap,
        rng=GH_RNG,
        base=GH_BASE,
        cap=GH_CAP,
        floor=GH_FLOOR,
        on_wait=lambda w: print(f"{call}: GitHub secondary rate limit; retrying in {w:.0f}s", file=sys.stderr),
    )
    if out.returncode == 0:
        return out.stdout
    why = out.stderr.strip() or out.stdout.strip()
    if board_rest.uses_graphql(argv) and PRIMARY_LIMIT.search(why):
        raise _QuotaSpent(f"{call}: {why}")
    if dropped and call.kind == "write":
        why += "; the connection dropped, so the outcome is unknown: check GitHub before rerunning"
    raise BoardError(f"{call}: {why}")


def _rest(call: _Call, *path: str, input: str | None = None) -> str:
    """One `gh api` call that REST needs to answer `call`: a read retries as itself, a write as the call it stands for,
    so its recheck looks for what devkit asked."""
    argv = ("api", *path)
    if gh_kind(argv) == "read":
        call = replace(call, args=argv, kind="read", recheck=None)
    return _send(call, argv, input)


def _quota_reset() -> float | None:
    """When the GraphQL quota that a process found used up resets (epoch seconds); None when none did, or it is over."""
    try:
        reset = float(json.loads((paths.user_state_dir() / QUOTA_FILE).read_text())["reset"])
    except (OSError, ValueError, KeyError, TypeError):  # none, unreadable, or half written by another process
        return None
    return reset if 0 < reset - GH_CLOCK() <= QUOTA_WINDOW + GH_SKEW else None


def _note_quota(call: _Call) -> float | None:
    """When GitHub says the GraphQL quota resets (None: it does not say). Remembered while it reports no point left."""
    soon = GH_CLOCK() + QUOTA_ASK_S
    ask = replace(call, until=soon if call.until is None else min(soon, call.until))
    try:  # this read costs no point of any quota
        told = json.loads(_rest(ask, "rate_limit", "--jq", ".resources.graphql"))
        left, reset = told["remaining"], float(told["reset"])
    except (BoardError, ValueError, KeyError, TypeError):
        return None
    if left == 0:
        with contextlib.suppress(OSError):  # a read-only home: each process finds out for itself
            (paths.user_state_dir() / QUOTA_FILE).write_text(json.dumps({"reset": reset}))
    return reset


def _follow_up(done: str, what: str, step: Callable[[], object]) -> None:
    """The second write of a call whose first one stands. Its failure is printed, not raised: a caller that saw an error
    would repeat the first."""
    try:
        step()
    except (BoardError, ValueError, KeyError, TypeError) as e:
        print(f"{done}, but {what} ({e})", file=sys.stderr)


def _in_steps(args: tuple[str, ...], input: str | None, timeout: float | None) -> str | None:
    """A gh command that writes twice, sent as one call per write; None for any other. gh gives such a command one
    outcome, so a connection that dropped in between lost the labels or left the branch, and nobody was told (#572)."""
    if args[:2] not in {("issue", "close"), ("pr", "close"), ("pr", "create"), ("pr", "merge")}:
        return None
    end = None if timeout is None else GH_CLOCK() + timeout

    def ask(*step: str, input: str | None = None) -> str:  # all steps together get the caller's `timeout`
        return gh(*step, input=input, timeout=None if end is None else max(0.0, end - GH_CLOCK()))

    where = _flag(args, "-R", "--repo")
    at = ("-R", where) if where else ()
    number = "" if len(args) < 3 or args[2].startswith("-") else args[2]
    if args[1] == "close" and number:
        notes, rest = _without(args, "-c", "--comment")
        if notes:
            ask(args[0], "comment", number, *at, "--body-file", "-", input=notes[0])
            return ask(*rest)
    if args[1] == "create":
        labels, rest = _without(args, "-l", "--label")
        if labels:
            url = ask(*rest, input=input)
            new = url.strip().rpartition("/")[2]
            _follow_up(
                f"{url.strip()} is open",
                f"its labels {','.join(labels)} are not set",
                lambda: ask("pr", "edit", new, *at, "--add-label", ",".join(labels)),
            )
            return url
    rest = tuple(a for a in args if a not in ("-d", "--delete-branch"))
    if args[1] == "merge" and number and rest != args:

        def delete() -> None:
            pr = json.loads(ask("pr", "view", number, *at, "--json", "headRefName,isCrossRepository,state"))
            if pr["isCrossRepository"]:  # gh leaves a fork's branch alone too
                return
            if pr["state"] != "MERGED":  # --auto, or a merge queue: without its branch the PR would close
                raise BoardError(f"it is {pr['state']}")
            try:
                ask("api", "-X", "DELETE", f"repos/{where or repo()}/git/refs/heads/{quote(pr['headRefName'])}")
            except BoardError as e:
                if "Reference does not exist" not in str(e):  # GitHub deleted it on the merge, or a dropped try did
                    raise

        out = ask(*rest, input=input)
        _follow_up(f"GitHub took the merge of PR #{number}", "its branch is not deleted", delete)
        return out
    return None


def gh(*args: str, input: str | None = None, timeout: float | None = None) -> str:
    """`gh args`, retried as the module says, and answered over REST when the GraphQL quota is used up. With `timeout`,
    a call that has not answered in that many seconds is killed and raises BoardError at once, with no retry: a caller
    that bounds its wait (a gate stage, #542) gets the bound it asked for."""
    if (out := _in_steps(args, input, timeout)) is not None:
        return out
    kind, now = gh_kind(args), GH_CLOCK()
    recheck = RECHECKS.get(tuple(args[:2]), _recheck)(args, input) if kind == "write" else None
    ends = [_UNTIL.get(), None if timeout is None else now + timeout]
    call = _Call(args, kind, recheck, now, min((t for t in ends if t is not None), default=None))
    if not board_rest.uses_graphql(args):
        return _send(call, args, input)

    def graphql() -> str | None:
        """gh's own answer, None when GitHub refused it for the quota. A write is tried once: see below."""
        for _ in range(1 if kind == "write" else GH_QUOTA_TRIES):
            with contextlib.suppress(_QuotaSpent):
                return board_rest.learn(args, _send(call, args, input))
        return None

    reset = _quota_reset()
    remembered = reset is not None
    if not remembered:
        if (out := graphql()) is not None:
            return out
        reset = _note_quota(call)
        if (out := _settle(call, ())) is not None:  # refused after it wrote: never write twice
            return out
    at = f"it resets at {datetime.fromtimestamp(reset, UTC):%H:%M} UTC" if reset else "GitHub does not say until when"
    spent = f"{call}: GitHub's GraphQL quota is used up ({at})"
    try:
        out = board_rest.answer(args, input, functools.partial(_rest, call))
    except board_rest.Unanswerable as e:
        if remembered and (out := graphql()) is not None:  # the points came back early, or another account asks
            with contextlib.suppress(OSError):
                (paths.user_state_dir() / QUOTA_FILE).unlink(missing_ok=True)
            return out
        raise BoardError(f"{spent}, and REST cannot {e}") from e
    if not remembered:
        print(f"{spent}; answered over REST", file=sys.stderr)
    return out


def repo() -> str:
    url = paths.git("remote", "get-url", "origin", check=False)
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    if not m:
        raise BoardError("no GitHub origin remote: run `uv run dev setup` (or `gh repo create`) first")
    return m.group(1)


def graphql(query: str, **variables: str | int | bool) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        typed = isinstance(v, int)  # -F sends ints and booleans typed, -f sends a string
        args += ["-F" if typed else "-f", f"{k}={str(v).lower() if isinstance(v, bool) else v}"]
    return json.loads(gh(*args))["data"]


def gh_json(*args: str, fields: str, links: str) -> object:
    """`gh ... --json fields,links`; without the link fields when this gh does not know them (or `links` is "")."""
    try:
        return json.loads(gh(*args, "--json", f"{fields},{links}" if links else fields))
    except BoardError as e:
        if "Unknown JSON field" not in str(e):
            raise
        return json.loads(gh(*args, "--json", fields))
