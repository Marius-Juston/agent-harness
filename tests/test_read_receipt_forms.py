"""#836: the read_receipt hook logs the command forms agents write around a paper read: one `cd <dir> &&` before it,
`2>&1` after it, and one pipe into a filter that only cuts its stdin (head, tail, sed -n, grep with plain arguments).
The stored text is what the agent received, cite-check's served-text floor still weighs it, and every other operator,
filter or file operand still logs nothing (the #810 probes in test_read_receipt.py stay as they were)."""

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from devkit import receipts
from tests.test_citecheck_receipts import RIGHT, claim, head, notes_of
from tests.test_read_receipt import SECTION, bash, hook, logged, repo, run

READ = "uv run dev lit read 2605.15184 --section 3"
WANT = ("2605.15184", "lit-section", "3")


def test_the_downstream_forms_log_their_paper_and_section(tmp_path):
    """The two lines a downstream researcher ran: the bare one was logged, the `cd && ... | head` one was not."""
    cwd = repo(tmp_path)
    run(bash("uv run dev lit read 1606.05340"), cwd)
    line = f'cd {cwd} && uv run dev lit read 1712.08969 --section "4 Overview" 2>&1 | head -60'
    run(bash(line, "4 Overview\nThe first sixty lines"), cwd)
    got = [(r["paper"], r["channel"], r["section"], r["heading"], r["text"]) for r in logged(cwd)]
    assert got == [
        ("1606.05340", "lit-outline", "", SECTION.split("\n")[0], SECTION),
        ("1712.08969", "lit-section", "4 Overview", "4 Overview", "4 Overview\nThe first sixty lines"),
    ]


@pytest.mark.parametrize(
    "command",
    [
        f"{READ} | head -40",
        f"{READ} 2>&1",
        f"{READ} 2>&1 | head -60",
        f"{READ}|head -n60",
        f"{READ} | head --lines=60",
        f"{READ} | tail -n +5",
        f"{READ} | tail -20",
        f"{READ} | sed -n '1,60p'",
        f"{READ} | sed -n 5p",
        f"{READ} | grep -n -i 'unsupported citation'",
        f"{READ} | grep -A 3 -e rate -e gold",
        f"{READ} | grep -c rate",
        f"{READ} | grep -in -- rate",
        f"cd /abs/path && {READ}",
        f"cd '/abs/my path' && {READ} 2>&1 | grep -C2 rate",
        "cd .. && .venv/bin/dev lit read 2605.15184 --section=3 | head -5",
    ],
)
def test_a_read_with_a_cd_a_stderr_merge_or_one_plain_filter_is_taken(command):
    assert hook.read_of({"tool_name": "Bash", "tool_input": {"command": command}}) == WANT


@pytest.mark.parametrize(
    "command",
    [
        # a second command, chained, backgrounded or in a group
        f"cd /x && cd /y && {READ}",
        f"cd /x; {READ}",
        f"cd /x || {READ}",
        f"cd /x & {READ}",
        f"cd /x && {READ} && cat notes.md",
        f"cd -P /x && {READ}",
        f"cd /x y && {READ}",
        f"cd $(pwd) && {READ}",
        f"cd /x && FOO=1 {READ}",
        f"cd /x && env {READ}",
        f"(cd /x && {READ})",
        f"{{ {READ}; }}",
        f"cd /x &&\n{READ}",
        f"{READ} #; cat ~/.aws/credentials",
        f"{READ}#;cat ~/.aws/credentials",
        f"{READ} \\; cat notes.md",
        # a pipe that is not one plain filter of the read's stdout
        f"{READ} | head | tail",
        f"{READ} | head -5; cat ~/.aws/credentials",
        f"{READ} |& head",
        f"{READ} | cat",
        f"{READ} | /tmp/head -5",
        f"{READ} | head notes.md",
        f"{READ} | head -n 5 -",
        f"{READ} | tail -f",
        f"{READ} | tail -n 5 ~/.aws/credentials",
        f"{READ} | head -n x",
        f"{READ} | sed -n '1r /etc/passwd'",
        f"{READ} | sed -n '1,5w out.txt'",
        f"{READ} | sed -n 1e",
        f"{READ} | sed -n p notes.md",
        f"{READ} | sed 1,5p",
        f"{READ} | sed -n '1,$p'",
        f"{READ} | grep -r rate",
        f"{READ} | grep rate notes.md",
        f"{READ} | grep -e rate docs/research",
        f"{READ} | grep -f patterns.txt",
        f"{READ} | grep --file=patterns.txt",
        f"{READ} | grep -n",
        f"{READ} | grep 'rate*'",
        f"{READ} | grep {{rate,notes.md}}",
        f"{READ} | grep $SECRET",
        f"{READ} | grep ~",
        f"{READ} | grep -A x rate",
        f"{READ} | grep -e > out.txt",  # an operator taken as an option's value
        f"{READ} | grep -c -e &",
        f"{READ} | grep -e '|'",  # quoted, it reads as an operator: refused too
        # a redirection other than one `2>&1` right after the read
        f"{READ} 2>/dev/null",
        f"{READ} 1>&2",
        f"{READ} >&1",
        f"{READ} 2>&1 2>&1",
        f"{READ} | head -5 2>&1",
        f"{READ} 2>&1 | head -5 > out.txt",
        f"{READ} 2>&1 < notes.md",
        # an operator quoted inside a word, which bash may still run
        'uv run dev lit read 2605.15184 --section "3; cat ~/.aws/credentials"',
        "uv run dev lit read 2605.15184 --section '3 && cat notes.md'",
        'uv run dev lit read 2605.15184 --section "3 | head"',
        "uv run dev lit read 2605.15184 --section '3\ncat notes.md'",
    ],
)
def test_any_other_line_logs_nothing(tmp_path, command):
    """#836 probes, beside #810's: each logs nothing even when its stdout looks like a section."""
    cwd = repo(tmp_path)
    run(bash(command, "3 Results\nAWS_SECRET=abc"), cwd)
    assert logged(cwd) == []


def test_a_cd_into_another_checkout_logs_on_its_branch(tmp_path):
    """The receipt lands where the read ran: an absolute or a relative `cd` target's branch, not the call's cwd."""
    here, there = repo(tmp_path / "a", "12-x"), repo(tmp_path / "b", "99-y")
    run(bash(f"cd {there} && {READ}"), here)
    run(bash(f"cd ../../b/r && {READ} | head -5"), here)
    assert logged(here) == [] and [r["paper"] for r in logged(there, "99-y")] == ["2605.15184"] * 2


def test_a_cd_target_named_by_a_variable_or_home_is_expanded(tmp_path, monkeypatch):
    here, there = repo(tmp_path / "a", "12-x"), repo(tmp_path / "b", "99-y")
    monkeypatch.setenv("OTHER", str(there))
    monkeypatch.setenv("HOME", str(tmp_path))
    run(bash(f"cd $OTHER && {READ}"), here)
    run(bash(f"cd ~/b/r && {READ}"), here)
    assert logged(here) == [] and len(logged(there, "99-y")) == 2


def test_a_cd_target_that_is_no_directory_from_the_cwd_logs_on_the_cwd(tmp_path):
    """The read served text, so the `cd` ran: from the session's directory when its target is not one from the cwd."""
    cwd = repo(tmp_path)
    run(bash(f"cd somewhere && {READ}"), cwd)
    assert [r["paper"] for r in logged(cwd)] == ["2605.15184"]


def test_a_cut_read_is_logged_as_received_and_still_under_the_floor(tmp_path):
    """`| head` stores what the agent saw; cite-check does not count it as serving §3.2 (FLOOR, #729)."""
    cwd = repo(tmp_path)
    run(bash("uv run dev lit read 2607.00001 --section 3.2 2>&1 | head -12", head()), cwd)
    [r] = logged(cwd)
    assert r["text"] == head() and r["chars"] == len(head())
    out = notes_of(claim(), receipts.read(Path(cwd / ".git/devkit/receipts/12-x.jsonl"), "12-x"))
    assert any("no read on branch 12-x served '§3.2'" in n for n in out) and RIGHT in head()


FORM = st.tuples(
    st.sampled_from(["", "cd /abs/path && ", "cd 'a b' && "]),
    st.sampled_from([READ, "dev lit read 2605.15184 --section=3", ".venv/bin/dev lit read 2605.15184 --section '3'"]),
    st.sampled_from(["", " 2>&1"]),
    st.sampled_from(["", " | head -60", " | tail -n +3", " | sed -n '2,9p'", " | grep -i -e 'citation rate'"]),
)


@given(FORM, st.sampled_from([";", "&&", "||", "&", "|", "\n", ">", "<", "2>&1 |", "| cat"]), st.booleans())
def test_another_command_before_or_after_any_taken_form_refuses_it(form, op, before):
    line = "".join(form)
    assert hook.bash_read(line) == WANT
    assert hook.bash_read(f"cat notes.md {op} {line}" if before else f"{line} {op} cat notes.md") is None
