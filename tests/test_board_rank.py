"""board next and board wave: rank startable items by what they open up, and pick Owns-disjoint waves.

Synthetic graphs only; no test calls GitHub.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import board, board_state, cli, paths

T0 = "2026-10-11T00:00:00Z"


def mk(n, prio="P2", status="ready", blockers=(), owns=(), kind="build"):
    body = "## DONE WHEN\n- [ ] x\n" + ("## Owns\n" + "\n".join(f"- `{o}`" for o in owns) + "\n" if owns else "")
    labels = [f"type:{kind}", prio, f"status:{status}"]
    return board.Issue(n, f"devkit: {n}", labels, body, "OPEN", T0, [], board.Links(list(blockers), None))


def order(issues, done=frozenset()):
    return [i.number for i in board.startable(issues, done=set(done))]


def test_diamond_counts_each_downstream_item_once():
    """1 blocks 2 and 3, both block 4: 1 opens up 3 items, not 4 (4 is reached twice)."""
    issues = [mk(1), mk(2, status="blocked", blockers=[1]), mk(3, status="blocked", blockers=[1])]
    issues += [mk(4, status="blocked", blockers=[2, 3]), mk(5)]
    ranks = board.ranks(issues)
    assert ranks[1].downstream == [2, 3, 4]
    assert ranks[5].downstream == []
    assert order(issues) == [1, 5]


def test_long_chain_beats_a_wide_shallow_fan_and_priority_is_inherited():
    chain = [mk(1)] + [mk(n, status="blocked", blockers=[n - 1]) for n in range(2, 501)]
    chain[-1] = mk(500, prio="P0", status="blocked", blockers=[499])  # the chain's end is critical
    fan = [mk(1000, prio="P1")] + [mk(n, status="blocked", blockers=[1000]) for n in range(1001, 1004)]
    issues = chain + fan
    ranks = board.ranks(issues)
    assert len(ranks[1].downstream) == 499
    assert ranks[1].priority == "P0" and ranks[1].inherited == 500
    assert order(issues) == [1, 1000]  # P0 (inherited) before P1


def test_more_downstream_wins_within_a_priority_then_the_lower_number():
    issues = [mk(1), mk(2), mk(3), mk(4, status="blocked", blockers=[2]), mk(5, status="blocked", blockers=[4])]
    assert order(issues) == [2, 1, 3]


def test_an_own_higher_priority_is_kept_over_an_inherited_lower_one():
    issues = [mk(1, prio="P0"), mk(2, prio="P3", status="blocked", blockers=[1])]
    assert board.ranks(issues)[1].priority == "P0" and board.ranks(issues)[1].inherited is None


def test_closed_blockers_and_cycles_do_not_hang_or_count():
    issues = [mk(1, blockers=[9]), mk(2, status="blocked", blockers=[3]), mk(3, status="blocked", blockers=[2])]
    assert order(issues, done={9}) == [1]
    assert board.ranks(issues)[2].downstream == [3]


def test_epics_are_never_startable_nor_counted():
    issues = [mk(1), mk(2, prio="P0", status="blocked", blockers=[1], kind="epic")]
    assert order(issues) == [1]
    r = board.ranks(issues)[1]
    assert r.downstream == [] and r.priority == "P0"  # an epic waiting on it still lends its priority


def test_reason_names_inheritance_and_what_it_opens():
    issues = [mk(1), mk(2, prio="P0", status="blocked", blockers=[1]), mk(3, status="blocked", blockers=[2])]
    why = board.reason(board.ranks(issues)[1])
    assert "P0 from #2" in why and "unblocks 2" in why and "#2" in why


def test_next_prints_a_reason_per_line(monkeypatch):
    issues = [mk(1), mk(2, status="blocked", blockers=[1]), mk(3)]
    monkeypatch.setattr(board_state, "fetch", lambda *a, **k: issues)
    monkeypatch.setattr(board_state, "closed_numbers", set)
    monkeypatch.setattr(board_state, "resolved", lambda issues, closed=None: set())
    lines = board.next_items(None, 5).splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("#1") and "unblocks 1" in lines[0]
    assert "unblocks 0" in lines[1]


def test_wave_picks_owns_disjoint_items_and_avoids_in_progress_owns():
    issues = [
        mk(1, owns=["devkit/board.py"]),
        mk(2, owns=["devkit/"]),  # overlaps #1 (a prefix of it)
        mk(3, owns=["docs/specs/*.md"]),  # overlaps #9, in progress
        mk(4, owns=["tests/test_x.py"]),
        mk(5),  # no Owns: overlaps nothing
        mk(9, status="in-progress", owns=["docs/specs/multi-agent.md"]),
    ]
    assert [i.number for i in board.wave(issues, 10, set())] == [1, 4, 5]
    assert [i.number for i in board.wave(issues, 2, set())] == [1, 4]


def test_owns_split_on_commas_inside_one_backtick():
    """Issues filed with `--owns a,b` hold one backticked entry."""
    i = board.Issue(1, "x: y", [], "## Owns\n- `devkit/board.py,tests/test_board.py`\n", "OPEN", T0)
    assert board.owns_of(i) == ["devkit/board.py", "tests/test_board.py"]


def test_wave_command(monkeypatch):
    issues = [mk(1, owns=["a"]), mk(2, owns=["a/b"]), mk(3, owns=["c"])]
    monkeypatch.setattr(board_state, "fetch", lambda *a, **k: issues)
    monkeypatch.setattr(board_state, "resolved", lambda issues, closed=None: set())
    out = board.wave_items(3)
    assert [ln.split()[0] for ln in out.splitlines()] == ["#1", "#3"]
    monkeypatch.setattr(board_state, "fetch", lambda *a, **k: [])
    assert "nothing startable" in board.wave_items(3)


@st.composite
def dags(draw):
    n = draw(st.integers(1, 12))
    issues = []
    for k in range(1, n + 1):
        blockers = draw(st.lists(st.integers(1, k - 1), unique=True, max_size=3)) if k > 1 else []
        prio = draw(st.sampled_from(board.PRIORITIES))
        issues.append(mk(k, prio, "blocked" if blockers else "ready", blockers))
    return issues


@given(dags())
def test_downstream_is_the_transitive_closure_and_priority_the_min_over_it(issues):
    by = {i.number: i for i in issues}
    for n, r in board.ranks(issues).items():
        reach, todo = set(), [n]
        while todo:
            x = todo.pop()
            for j in issues:
                if x in j.blockers and j.number not in reach:
                    reach.add(j.number)
                    todo.append(j.number)
        assert r.downstream == sorted(reach)
        assert r.priority == min([by[n].priority, *(by[j].priority for j in reach)])


@given(dags(), st.integers(1, 6))
def test_wave_without_owns_is_the_top_n_of_next(issues, n):
    ranked = [x.number for x in board.startable(issues, done=set())]
    assert [i.number for i in board.wave(issues, n, set())] == ranked[:n]


# --- #627: never two workers on overlapping Owns ------------------------------------------------------------------


def test_next_shows_an_overlapping_ready_item_as_waiting_on_it_after_the_free_ones(monkeypatch):
    issues = [
        mk(1, prio="P0", owns=["devkit/cli.py"]),  # the top rank, but #9 in progress owns all of devkit/
        mk(2, owns=["tests/test_x.py"]),
        mk(3, owns=["uv.lock", "docs/generated/agent-surface.md"]),  # lockfile and generated: overlap nothing
        mk(9, status="in-progress", owns=["devkit/", "uv.lock", "docs/generated/"]),
    ]
    monkeypatch.setattr(board_state, "fetch_with_closed", lambda *a, **k: (issues, set()))
    monkeypatch.setattr(board_state, "resolved", lambda issues, closed=None: set())
    lines = board.next_items(None, 5).splitlines()
    assert [ln.split()[0] for ln in lines] == ["#2", "#3", "#1"]
    assert "waits overlap #9" in lines[2] and "waits" not in lines[0] + lines[1]
    assert [ln.split()[0] for ln in board.next_items(None, 2).splitlines()] == ["#2", "#3"]


def test_wave_never_counts_lockfiles_or_generated_files_as_overlap():
    issues = [
        mk(1, owns=["uv.lock", "devkit/a.py"]),
        mk(2, owns=["uv.lock", "docs/generated/agent-surface.md", "docs/research/INDEX.md"]),
        mk(9, status="review", owns=["docs/generated/", "docs/research/INDEX.md", "sub/uv.lock"]),
    ]
    assert [i.number for i in board.wave(issues, 5, set())] == [1, 2]


def test_never_overlap_reads_the_generated_patterns_of_gitattributes(tmp_path):
    (tmp_path / ".gitattributes").write_text(
        "* text=auto eol=lf\n"
        "# docs/x.md linguist-generated\n"
        "docs/research/INDEX.md linguist-generated=true merge=devkit-generated\n"
        "*.pb.go\tlinguist-generated\n"
        "/gen/** merge=devkit-generated\n"
        "notes/*.md merge=union\n"
        "hand.md -linguist-generated\n"
        "gen.txt linguist-generated\n"
    )
    exempt = board_state.never_overlap(tmp_path)
    generated = ("docs/research/INDEX.md", "a/b/x.pb.go", "x.pb.go", "gen/y.py", "uv.lock", "web/package-lock.json")
    for path in (*generated, "gen.txt", "a/gen.txt"):  # a pattern without a slash matches at any depth
        assert not board.overlap([path], [path], exempt), path
    # one with a slash is anchored at the root
    for path in (
        "docs/x.md",
        "notes/a.md",
        "hand.md",
        "docs/research/note.md",
        "devkit/cli.py",
        "x/docs/research/INDEX.md",
    ):
        assert board.overlap([path], [path], exempt), path


owns_entries = st.lists(st.sampled_from(["devkit/", "devkit/*.py", "devkit/cli.py", "docs/**", "tests/a.py"]))


@given(owns_entries, owns_entries, st.lists(st.sampled_from(["uv.lock", "docs/generated/x.md", "web/yarn.lock"])))
def test_exempt_entries_never_change_whether_two_owns_lists_overlap(a, b, extra):
    exempt = [*board.LOCKFILES, "docs/generated", "docs/generated/**"]
    assert board.overlap(a + extra, b + extra, exempt) == board.overlap(a, b, exempt) == board.overlap(b, a, exempt)


def test_wave_takes_the_count_as_n_or_positional_like_next(monkeypatch, capsys):
    monkeypatch.setattr(board_state, "fetch", lambda *a, **k: [mk(k) for k in range(1, 9)])
    monkeypatch.setattr(board_state, "resolved", lambda issues, closed=None: set())
    counts = []
    for argv in (["3"], ["-n", "4"], [], ["2", "-n", "2"]):
        cli.run_board(cli.parse(["board", "wave", *argv]))
        counts.append(len(capsys.readouterr().out.splitlines()))
    assert counts == [3, 4, 5, 2]
    with pytest.raises(board.BoardError, match="two counts"):
        cli.run_board(cli.parse(["board", "wave", "2", "-n", "3"]))


def test_the_lead_skill_picks_parallel_work_with_board_wave():
    skill = (paths.root() / "plugins/harness-ops/skills/lead/SKILL.md").read_text()
    wave_section = skill.split("## 3. Pick the next wave")[1].split("\n## ")[0]
    assert "`dev board wave -n <k>`" in wave_section
