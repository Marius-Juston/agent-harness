"""Branches: worktree listing and removal, and local branch pruning (`dev worktree remove|prune`, integrate's cleanup).

A squash merge never makes a branch 'merged' for `git branch -d`; `drop_branch` deletes a local branch only when its
tip is contained in a merged PR head this clone has, and no worktree holds it.
"""

import contextlib
import json
import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

from devkit import board
from devkit.paths import default_branch, git


def worktrees() -> list[dict]:
    rows = []
    for block in git("worktree", "list", "--porcelain").split("\n\n"):
        path = re.search(r"^worktree (.+)$", block, re.M)
        branch = re.search(r"^branch refs/heads/(.+)$", block, re.M)
        if not path:
            continue
        p = Path(path.group(1))
        b = branch.group(1) if branch else "(detached)"
        ahead = git("rev-list", "--count", f"main..{b}", check=False) if branch and b != "main" else "0"
        dirty = len(git("-C", str(p), "status", "--porcelain", check=False).splitlines()) if p.exists() else 0
        last = git("-C", str(p), "log", "-1", "--format=%cr", check=False) if p.exists() else "?"
        rows.append({"path": str(p), "branch": b, "ahead": int(ahead or 0), "dirty": dirty, "last": last})
    return rows


SHA = re.compile(r"[0-9a-f]{40}")


# Where a worktree stopped mid-rebase or mid-bisect keeps the branch it will return to: `worktree list` shows such a
# worktree as detached, yet `rebase --continue` / `bisect reset` fail once that branch is gone.
IN_USE = ("rebase-merge/head-name", "rebase-apply/head-name", "BISECT_START")


def submodules(wt: Path) -> list[str] | None:
    """Paths (relative to `wt`) of the submodules checked out in worktree `wt`, not nested ones; None on a git error."""
    found = subprocess.run(
        ["git", "-C", str(wt), "submodule", "foreach", "--quiet", 'printf "%s\\0" "$sm_path"'],
        capture_output=True,
        text=True,
        check=False,
    )
    return None if found.returncode else [p for p in found.stdout.split("\0") if p]


def losses(wt: Path, heads: Sequence[str] = ()) -> list[str]:
    """What deleting worktree `wt` would lose, one line each: a tracked change, an untracked file .gitignore does not
    cover (`git status` without --ignored, so .venv, .scratch and caches never count), and a commit of its HEAD that
    no remote-tracking branch nor any of `heads` contains; the same, prefixed, for each checked-out submodule, whose
    commits live only in this worktree's git dir. A git error counts as a loss (fail closed)."""

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(wt), *args], capture_output=True, text=True, check=False)

    status = run("status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=none")
    if status.returncode:
        return [f"git status failed: {status.stderr.strip()}"]
    lost, entries = [], iter(status.stdout.split("\0"))
    for entry in entries:
        if entry:
            lost.append(f"{'untracked' if entry[:2] == '??' else 'changed'} file {entry[3:]}")
            if entry[0] in "RC":  # -z gives a rename's or copy's source as the next entry
                next(entries, None)
    log = run("log", "--format=%h %s", "HEAD", "--not", "--remotes", *(h for h in heads if SHA.fullmatch(h)))
    if log.returncode:
        return [*lost, f"git log failed: {log.stderr.strip()}"]
    lost += [f"unpushed commit {line}" for line in log.stdout.splitlines()]
    if (subs := submodules(wt)) is None:
        return [*lost, "git submodule foreach failed"]
    return lost + [f"submodule {sub}: {line}" for sub in subs for line in losses(wt / sub)]


def processes_in(target: Path, procs: Path = Path("/proc")) -> list[str]:
    """One line per other process of this user whose cwd is `target` or under it (an agent still working there),
    read from `procs`; none where it is absent (no /proc on macOS or Windows)."""
    found: list[str] = []
    for proc in procs.iterdir() if procs.is_dir() else ():
        if not proc.name.isdigit() or proc.name == str(os.getpid()):
            continue
        with contextlib.suppress(OSError):  # another user's process, or one that just exited
            cwd = Path(os.readlink(proc / "cwd"))
            if cwd == target or target in cwd.parents:
                found.append(f"process {proc.name} ({(proc / 'comm').read_text().strip()}) works in {cwd}")
    return found


def nested_repositories(target: Path, skip: set[Path]) -> list[str]:
    """One line per `.git` (a clone, or a worktree's .git file) below `target`'s top level outside `skip`: a gitignored
    folder can hold one, and deleting the folder would take its unsaved work along."""
    found = []
    for top, dirs, files in os.walk(target):
        here = Path(top)
        if here != target and here not in skip and (".git" in dirs or ".git" in files):
            found.append(f"a git repository or worktree lies inside it: {here}")
        dirs[:] = [d for d in dirs if d != ".git"]
    return found


def removal_refusals(path: str | Path, heads: Sequence[str] = ()) -> tuple[str, list[str]]:
    """(the worktree at `path` as `git worktree list` names it, why it must not be removed); no reasons means it is
    safe to delete. Never the main worktree, the caller's cwd or a worktree under it, a locked one, or one mid-rebase
    or mid-bisect; otherwise refused for each other process working in it, each worktree or repository nested in it,
    and each of its `losses`. Symlinks in `path` and in git's paths are resolved."""
    target, here = Path(path).resolve(), Path.cwd().resolve()
    blocks = [b for b in git("worktree", "list", "--porcelain").split("\n\n") if b.startswith("worktree ")]
    paths = [Path(b.splitlines()[0].removeprefix("worktree ")).resolve() for b in blocks]
    for i, block in enumerate(blocks):
        listed = block.splitlines()[0].removeprefix("worktree ")
        if paths[i] != target:
            continue
        if i == 0:
            return listed, ["it is the main worktree"]
        if here == target or target in here.parents:
            return listed, ["it is your current directory: cd out of it first"]
        if re.search(r"^locked", block, re.M):
            return listed, ["it is locked (`git worktree unlock` it if its owner is done)"]
        gitdir = Path(git("-C", listed, "rev-parse", "--absolute-git-dir", check=False) or "/nonexistent")
        if any((gitdir / name).exists() for name in IN_USE):
            return listed, ["it is mid-rebase or mid-bisect"]
        inner = [p for p in paths if target in p.parents]
        why = processes_in(target) + [f"worktree {p} lies inside it" for p in inner]
        subs = {target / s for s in submodules(target) or ()}  # their losses are checked below
        why += nested_repositories(target, set(inner) | subs)
        return listed, why + losses(Path(listed), heads)
    return str(target), ["not a worktree of this repository (`git worktree list`)"]


def delete_worktree(listed: str, heads: Sequence[str] = ()) -> str | None:
    """Delete a worktree `removal_refusals` cleared; None, or git's error. Plain `git worktree remove` first: it
    re-checks for changes itself. Only if it still refuses, the worktree has no submodule (`--force` would delete
    their git dirs, the only copy of their local commits), and `losses` again finds nothing (a git that counts ignored
    files) does `--force` run, so it deletes gitignored files alone."""
    try:
        git("worktree", "remove", listed)
        return None
    except RuntimeError as exc:
        if submodules(Path(listed)) != []:
            return f"{exc}; it has submodules, so it is never forced"
        if lost := losses(Path(listed), heads):
            return f"{exc}; it now has " + "; ".join(lost)
    try:
        git("worktree", "remove", "--force", listed)
        return None
    except RuntimeError as exc:
        return str(exc)


def remove_worktree(path: str, dry_run: bool = False) -> tuple[bool, list[str]]:
    """`dev worktree remove <path>`: delete a worktree whose leftovers are all gitignored (.venv, .scratch, caches),
    so no one needs `git worktree remove --force`; its branch stays. (removed, lines): a refusal names each file or
    commit that would be lost. Commits a merged PR's head contains count as saved (the check `prune` uses), so a
    squash-merged branch whose remote branch GitHub deleted is removable; GitHub is asked only when a commit is
    otherwise unpushed, and an unreadable answer keeps the refusal."""
    listed, why = removal_refusals(path)
    heads: list[str] = []
    if any(w.startswith("unpushed commit ") for w in why):
        try:
            heads = merged_prs()[1]
        except (board.BoardError, OSError, ValueError) as exc:
            why.append(f"(cannot read merged PR heads from GitHub: {exc})")
        else:
            listed, why = removal_refusals(path, heads)
    if why:
        return False, [f"kept worktree {listed}:", *(f"  {w}" for w in why)]
    if dry_run:
        return True, [f"would remove worktree {listed}"]
    if error := delete_worktree(listed, heads):
        return False, [f"kept worktree {listed}: {error}"]
    return True, [f"removed worktree {listed} (its branch is kept)"]


def checked_out() -> dict[str, str]:
    """Branch -> path of the worktree (the main checkout included) that has it checked out, or is rebasing or
    bisecting it (`IN_USE`)."""
    rows = {}
    for block in git("worktree", "list", "--porcelain").split("\n\n"):
        path, branch = re.search(r"^worktree (.+)$", block, re.M), re.search(r"^branch refs/heads/(.+)$", block, re.M)
        if not path:
            continue
        if branch:
            rows[branch.group(1)] = path.group(1)
        gitdir = git("-C", path.group(1), "rev-parse", "--absolute-git-dir", check=False)
        for name in IN_USE if gitdir else ():
            with contextlib.suppress(OSError):
                held = (Path(gitdir) / name).read_text().strip().removeprefix("refs/heads/")
                if held:
                    rows.setdefault(held, path.group(1))
    return rows


def open_prs_on(branch: str) -> list[int] | None:
    """Open same-repository PRs whose head is `branch`; None when GitHub cannot say (callers keep the branch)."""
    try:
        found = board.gh(
            "pr", "list", "-R", board.repo(), "--head", branch, "--state", "open", "--json", "number,isCrossRepository"
        )
        return [p["number"] for p in json.loads(found or "[]") if not p.get("isCrossRepository")]
    except (board.BoardError, OSError, ValueError):
        return None


def drop_branch(branch: str, heads: list[str], dry_run: bool = False, worktree: bool = False) -> str:
    """Delete the local `branch` when its tip is contained in `heads` (a merged PR's head, or an ancestor of it) and
    no worktree has it checked out; one line saying what happened and why. A squash merge never makes a branch
    'merged' for `git branch -d`, so agents would need `-D` (which guard_bash refuses) without this (#340). The ref is
    deleted only if it still points at the tip checked (`update-ref -d <ref> <old>`), so a concurrent push keeps it.
    With `worktree`, a worktree holding the branch is first removed when `removal_refusals` allows it (#876)."""
    tip = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False)
    if not tip:
        return f"no local branch {branch}"
    if (path := checked_out().get(branch)) and not worktree:
        return f"kept branch {branch}: checked out in {path}"
    if not (heads := [h for h in heads if SHA.fullmatch(h)]):
        return f"kept branch {branch}: no merged head in this clone to compare it with"
    # commits of the tip that no head reaches; a head this clone lacks is a git error: "" (fail closed)
    ahead = git("rev-list", "--count", tip, *(f"^{h}" for h in heads), check=False)
    if not ahead:
        return f"kept branch {branch}: this clone lacks the merged head, so nothing proves {tip[:10]} is in it"
    if ahead != "0":
        return f"kept branch {branch}: its tip {tip[:10]} has {ahead} commit(s) the merged head does not"
    gone = ""
    if path:
        listed, why = removal_refusals(path, heads)
        if why:
            return f"kept branch {branch}: its worktree {listed} is kept, " + "; ".join(why)
        gone = f"removed worktree {listed} and "
        if not dry_run and (error := delete_worktree(listed, heads)):
            return f"kept branch {branch}: {error}"
    if dry_run:
        return f"would {gone.replace('removed', 'remove')}delete branch {branch} (at {tip[:10]})"
    try:
        git("update-ref", "-d", f"refs/heads/{branch}", tip)
    except RuntimeError as exc:
        return f"kept branch {branch}: {exc}"
    git("config", "--remove-section", f"branch.{branch}", check=False)
    return f"{gone}deleted branch {branch} (was {tip[:10]})"


PRUNE_LIMIT = 1000  # PRs read per prune: plenty for one repository's local branches


def merged_prs(complete: bool = False) -> tuple[list[dict], list[str]]:
    """(this repository's PRs, the newest PRUNE_LIMIT; the head SHAs of its merged ones this clone has). `complete`
    raises when the limit may have cut the list off (prune must see every open PR; a partial list of heads is still
    sound evidence that a commit is saved)."""
    fields, limit = "number,state,headRefName,headRefOid,isCrossRepository", str(PRUNE_LIMIT)
    prs = json.loads(board.gh("pr", "list", "-R", board.repo(), "--state", "all", "--limit", limit, "--json", fields))
    if complete and len(prs) >= PRUNE_LIMIT:  # an older open PR on a local branch could be past the limit
        raise board.BoardError(
            f"worktree prune read {PRUNE_LIMIT} PRs (PRUNE_LIMIT), so an older open PR may be missing; nothing deleted"
        )
    prs = [p for p in prs if not p.get("isCrossRepository")]
    merged = [p["headRefOid"] for p in prs if p["state"] == "MERGED" and SHA.fullmatch(p["headRefOid"] or "")]
    check = subprocess.run(
        ["git", "cat-file", "--batch-check"], input="\n".join(merged), capture_output=True, text=True, check=False
    )
    return prs, [line.split()[0] for line in check.stdout.splitlines() if not line.endswith(" missing")]


def prune_branches(dry_run: bool = False) -> list[str]:
    """`dev worktree prune`: local branches whose PR is merged, or closed (superseded) with no open PR on the branch.
    Each is deleted when `drop_branch` finds its tip contained in the merged PR heads this clone has (its own, or for
    a superseded one another's); otherwise kept with the reason. One line per such branch."""
    prs, heads = merged_prs(complete=True)
    local = git("for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads/").splitlines()
    lines = []
    for branch in local:
        if branch == default_branch():
            continue
        own = [p for p in prs if p["headRefName"] == branch]
        if not own or any(p["state"] == "OPEN" for p in own):
            continue
        which = ", ".join(f"#{p['number']} {p['state'].lower()}" for p in own)
        lines.append(f"{drop_branch(branch, heads, dry_run, worktree=True)} (PR {which})")
    return lines
