"""`dev worktree remove <path>` (#876): remove a worktree whose only leftovers are gitignored, else name each file or
commit that would be lost; `dev worktree prune` removes a merged branch's worktree under the same check."""

import subprocess
from pathlib import Path

import pytest

from devkit import board, board_gh, branches, cli
from tests.test_hooks import GUARD
from tests.test_merge_hygiene import commit, out, sh
from tests.test_workflow import _local, _pr
from tests.test_workflow import branches as repo_prs  # noqa: F401 - a fixture

IGNORED = {".venv/lib/x.py": "x\n", ".scratch/notes.txt": "n\n", ".hypothesis/db/1": "h\n", "pkg/__pycache__/a.pyc": ""}


@pytest.fixture
def repo(repo_prs, tmp_path, monkeypatch):  # noqa: F811 - the fixture imported above
    """The `branches` repository with a .gitignore and a bare `origin`; returns (repo, prs). Every repository a test
    makes (a submodule's upstream, a nested clone) gets a git identity from the environment, not the runner's config;
    the global and system config are hidden, as on a CI runner without an identity."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@t")
    r, prs = repo_prs
    commit(r, {".gitignore": ".venv/\n.cache/\n.scratch/\n.hypothesis/\n__pycache__/\n"}, "ignore")
    sh(tmp_path, "git", "init", "-q", "--bare", str(tmp_path / "origin.git"))
    sh(r, "git", "remote", "add", "origin", str(tmp_path / "origin.git"))
    sh(r, "git", "push", "-q", "origin", "main")
    return r, prs


def _worktree(repo: Path, tmp_path: Path, name: str, push: bool = True) -> Path:
    """A worktree on a new branch `name` with one commit, pushed to origin unless `push` is False."""
    wt = tmp_path / name
    sh(repo, "git", "worktree", "add", "-q", "-b", name, str(wt), "main")
    commit(wt, {f"{name}.txt": "work\n"}, f"{name} work")
    if push:
        sh(wt, "git", "push", "-q", "origin", name)
    return wt


def _litter(wt: Path) -> None:
    for name, text in IGNORED.items():
        (wt / name).parent.mkdir(parents=True, exist_ok=True)
        (wt / name).write_text(text)


def test_removes_a_worktree_whose_leftovers_are_all_gitignored(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "1-done")
    _litter(wt)
    assert branches.remove_worktree(str(wt), dry_run=True) == (True, [f"would remove worktree {wt}"])
    assert wt.exists()
    removed, lines = branches.remove_worktree(str(wt))
    assert removed and lines == [f"removed worktree {wt} (its branch is kept)"]
    assert not wt.exists() and _local(r, "1-done")
    assert str(wt) not in out(r, "git", "worktree", "list")


def test_refuses_and_names_each_tracked_change_and_untracked_file(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "2-dirty")
    _litter(wt)
    (wt / "2-dirty.txt").write_text("edited\n")
    (wt / "notes dir").mkdir()
    (wt / "notes dir" / "unsaved -> draft.md").write_text("unsaved\n")
    (wt / "a.txt").rename(wt / "b.txt")
    sh(wt, "git", "add", "a.txt", "b.txt")
    removed, lines = branches.remove_worktree(str(wt))
    assert not removed and lines[0] == f"kept worktree {wt}:"
    assert sorted(lines[1:]) == [
        "  changed file 2-dirty.txt",
        "  changed file b.txt",
        "  untracked file notes dir/unsaved -> draft.md",
    ]
    assert (wt / "notes dir" / "unsaved -> draft.md").read_text() == "unsaved\n" and (wt / ".venv/lib/x.py").exists()


def test_refuses_and_names_each_unpushed_commit(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "3-ahead")
    first = commit(wt, {"c1": "1\n"}, "first unpushed")
    second = commit(wt, {"c2": "2\n"}, "second unpushed")
    removed, lines = branches.remove_worktree(str(wt))
    assert not removed
    assert lines[1:] == [
        f"  unpushed commit {second[:7]} second unpushed",
        f"  unpushed commit {first[:7]} first unpushed",
    ]
    sh(wt, "git", "push", "-q", "origin", "3-ahead")
    assert branches.remove_worktree(str(wt))[0] and not wt.exists()


def test_a_never_pushed_branch_and_a_detached_head_count_as_unpushed(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "4-local", push=False)
    assert "4-local work" in "\n".join(branches.remove_worktree(str(wt))[1])
    sh(wt, "git", "checkout", "-q", "--detach")
    assert "4-local work" in "\n".join(branches.remove_worktree(str(wt))[1]) and wt.exists()


def test_a_symlinked_path_names_the_worktree_it_points_at(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "5-link")
    _litter(wt)
    (tmp_path / "link").symlink_to(wt)
    (tmp_path / "main-link").symlink_to(r)
    assert branches.remove_worktree(str(tmp_path / "main-link")) == (
        False,
        [f"kept worktree {r}:", "  it is the main worktree"],
    )
    removed, lines = branches.remove_worktree(str(tmp_path / "link"))
    assert removed and lines == [f"removed worktree {wt} (its branch is kept)"] and not wt.exists()


def test_never_the_main_worktree_the_callers_cwd_or_a_stranger(repo, tmp_path, monkeypatch):
    r, _ = repo
    wt = _worktree(r, tmp_path, "6-here")
    assert branches.remove_worktree(str(r))[1] == [f"kept worktree {r}:", "  it is the main worktree"]
    (wt / "sub").mkdir()
    monkeypatch.chdir(wt / "sub")
    assert branches.remove_worktree(str(wt))[1][1] == "  it is your current directory: cd out of it first"
    monkeypatch.chdir(r)
    stranger = tmp_path / "stranger"
    stranger.mkdir()
    assert branches.remove_worktree(str(stranger))[1][1].startswith("  not a worktree of this repository")
    assert branches.remove_worktree("../stranger")[1][0] == f"kept worktree {stranger}:"  # resolved, not as typed
    assert wt.exists() and stranger.exists()


def _submodule_worktree(repo: Path, tmp_path: Path) -> tuple[Path, Path]:
    """A pushed worktree with submodule `sub` checked out; returns (worktree, its submodule checkout)."""
    upstream = tmp_path / "sub-origin"
    sh(tmp_path, "git", "init", "-q", "-b", "main", str(upstream))
    commit(upstream, {"s.txt": "s\n"}, "sub init")
    allow = ("git", "-c", "protocol.file.allow=always")
    sh(repo, *allow, "submodule", "-q", "add", str(upstream), "sub")
    sh(repo, "git", "commit", "-q", "-m", "add sub")
    sh(repo, "git", "push", "-q", "origin", "main")
    wt = _worktree(repo, tmp_path, "14-sub")
    sh(wt, *allow, "submodule", "-q", "update", "--init")
    return wt, wt / "sub"


def test_a_submodules_unpushed_commit_or_edit_is_a_loss_and_a_submodule_is_never_forced(repo, tmp_path):
    """Round 1: `--force` deleted the worktree's modules/<sub> git dir, the only copy of a submodule commit pushed
    nowhere, though the superproject's bump was pushed."""
    r, _ = repo
    wt, sub = _submodule_worktree(r, tmp_path)
    local = commit(sub, {"n.txt": "new\n"}, "sub unpushed")
    sh(wt, "git", "commit", "-q", "-am", "bump sub")
    sh(wt, "git", "push", "-q", "origin", "14-sub")
    (sub / "draft.md").write_text("unsaved\n")
    removed, lines = branches.remove_worktree(str(wt))
    assert not removed
    assert lines[1:] == [
        "  changed file sub",
        "  submodule sub: untracked file draft.md",
        f"  submodule sub: unpushed commit {local[:7]} sub unpushed",
    ]
    (sub / "draft.md").unlink()
    sh(sub, "git", "push", "-q", "origin", "HEAD:refs/heads/saved")
    sh(sub, "git", "fetch", "-q", "origin")
    removed, lines = branches.remove_worktree(str(wt))  # nothing to lose, yet plain remove refuses a submodule
    assert not removed and lines[0].endswith("it has submodules, so it is never forced") and sub.exists()


def test_a_worktree_or_repository_nested_in_an_ignored_folder_is_never_deleted(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "15-outer")
    inner = wt / ".scratch" / "inner"
    sh(r, "git", "worktree", "add", "-q", "-b", "15-inner", str(inner), "main")
    (inner / "draft.md").write_text("precious\n")
    clones = [wt / ".venv" / "clone", wt / ".cache" / "clone"]  # .cache sorts before .git: the walk must enter it
    for clone in clones:
        sh(tmp_path, "git", "init", "-q", str(clone))
    removed, lines = branches.remove_worktree(str(wt))
    assert not removed and f"  worktree {inner} lies inside it" in lines
    for clone in clones:
        assert f"  a git repository or worktree lies inside it: {clone}" in lines
    assert sum(str(inner) in line for line in lines) == 1  # named once, as a worktree
    assert (inner / "draft.md").exists()


def test_no_proc_means_no_process_refusal(tmp_path):
    assert branches.processes_in(tmp_path, procs=tmp_path / "no-proc") == []


def test_never_a_worktree_another_process_works_in(repo, tmp_path):
    """Linux only (CI and the gate run there): reads the sleeping process's cwd from /proc."""
    r, _ = repo
    wt = _worktree(r, tmp_path, "16-busy")
    (wt / "deep").mkdir()
    agent = subprocess.Popen(["sleep", "60"], cwd=wt / "deep")
    try:
        assert f"  process {agent.pid} (sleep) works in {wt / 'deep'}" in branches.remove_worktree(str(wt))[1]
    finally:
        agent.kill()
        agent.wait()
    assert branches.remove_worktree(str(wt))[0] and not wt.exists()


def test_a_git_error_is_a_loss(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "17-broken")
    (wt / ".git").write_text(f"gitdir: {tmp_path / 'missing'}\n")
    removed, lines = branches.remove_worktree(str(wt))
    assert not removed and lines[1].startswith("  git status failed: ") and wt.exists()


def test_never_a_locked_worktree_or_one_mid_rebase(repo, tmp_path):
    r, _ = repo
    wt = _worktree(r, tmp_path, "7-busy")
    sh(r, "git", "worktree", "lock", str(wt))
    assert "locked" in branches.remove_worktree(str(wt))[1][1]
    sh(r, "git", "worktree", "unlock", str(wt))
    gitdir = Path(out(wt, "git", "rev-parse", "--absolute-git-dir"))
    (gitdir / "BISECT_START").write_text("7-busy\n")
    assert branches.remove_worktree(str(wt))[1][1] == "  it is mid-rebase or mid-bisect" and wt.exists()


def test_dev_worktree_remove_exits_1_when_it_refuses(repo, tmp_path, capsys):
    r, _ = repo
    wt = _worktree(r, tmp_path, "8-cli")
    (wt / "draft.md").write_text("unsaved\n")
    assert cli.run(cli.parse(["worktree", "remove", str(wt)])) == 1
    assert "untracked file draft.md" in capsys.readouterr().out and wt.exists()
    (wt / "draft.md").unlink()
    assert cli.run(cli.parse(["worktree", "remove", str(wt)])) == 0 and not wt.exists()


def test_prune_removes_the_clean_worktree_of_a_merged_branch_and_keeps_a_dirty_one(repo, tmp_path):
    """`dev worktree prune` used to keep every branch a worktree holds; now it removes the worktree first when the
    same check as `dev worktree remove` allows it, and otherwise keeps both, naming what would be lost."""
    r, prs = repo
    clean, dirty = _worktree(r, tmp_path, "9-clean"), _worktree(r, tmp_path, "10-dirty")
    _litter(clean)
    (dirty / "draft.md").write_text("unsaved\n")
    prs += [_pr(9, "9-clean", "MERGED", _local(r, "9-clean")), _pr(10, "10-dirty", "MERGED", _local(r, "10-dirty"))]
    said = "\n".join(branches.prune_branches(dry_run=True))
    assert f"would remove worktree {clean} and delete branch 9-clean" in said and clean.exists()
    said = "\n".join(branches.prune_branches())
    assert f"removed worktree {clean} and deleted branch 9-clean" in said
    assert not clean.exists() and not _local(r, "9-clean")
    assert f"kept branch 10-dirty: its worktree {dirty} is kept, untracked file draft.md" in said
    assert (dirty / "draft.md").exists() and _local(r, "10-dirty")


def test_guard_bash_points_the_force_refusal_at_dev_worktree_remove():
    assert GUARD.Checker("/nonexistent").text("git worktree remove --force ../x") == GUARD.WORKTREE
    assert "uv run dev worktree remove <path>" in GUARD.WORKTREE and "uv run dev worktree remove" in GUARD.RM
    assert GUARD.Checker("/nonexistent").text("uv run dev worktree remove ../x") is None


@pytest.mark.parametrize("appears", [False, True])
def test_force_runs_only_when_plain_remove_refuses_and_nothing_is_lost(repo, tmp_path, monkeypatch, appears):
    """A git whose plain `worktree remove` refuses ignored files (or a clean submodule) gets `--force` only after a
    fresh `losses` check; a file written since the first check keeps the worktree."""
    r, _ = repo
    wt = _worktree(r, tmp_path, "11-race")
    _litter(wt)
    real, calls = branches.git, []

    def git(*args, **kw):
        calls.append(args)
        if args[:2] == ("worktree", "remove") and "--force" not in args:
            if appears:
                (wt / "late.md").write_text("unsaved\n")
            raise RuntimeError("git worktree remove failed: contains modified or untracked files")
        return real(*args, **kw)

    monkeypatch.setattr(branches, "git", git)
    removed, lines = branches.remove_worktree(str(wt))
    forced = ("worktree", "remove", "--force", str(wt)) in calls
    assert removed is not appears and forced is not appears and wt.exists() is appears
    if appears:
        assert "untracked file late.md" in lines[0] and (wt / "late.md").exists()


def test_a_squash_merged_branch_whose_remote_branch_is_gone_is_saved_by_its_merged_pr_head(repo, tmp_path):
    """The common case right after integrate: GitHub deleted the PR's branch, so no remote-tracking ref has its commits,
    but a merged PR's head contains them (the check prune uses). An open or unmerged PR does not count."""
    r, prs = repo
    wt = _worktree(r, tmp_path, "12-squashed", push=False)
    tip = _local(r, "12-squashed")
    prs.append(_pr(12, "12-squashed", "OPEN", tip))
    removed, lines = branches.remove_worktree(str(wt))
    assert not removed and "12-squashed work" in "\n".join(lines)
    prs[-1] = _pr(12, "12-squashed", "MERGED", tip)
    removed, lines = branches.remove_worktree(str(wt))
    assert removed and not wt.exists() and _local(r, "12-squashed") == tip


def test_unreadable_merged_pr_heads_keep_the_refusal(repo, tmp_path, monkeypatch):
    r, _ = repo
    wt = _worktree(r, tmp_path, "13-offline", push=False)

    def offline(*a, **k):
        raise board.BoardError("gh: network down")

    monkeypatch.setattr(board_gh, "gh", offline)
    removed, lines = branches.remove_worktree(str(wt))
    assert not removed and wt.exists() and "13-offline work" in "\n".join(lines)
    assert lines[-1] == "  (cannot read merged PR heads from GitHub: gh: network down)"
