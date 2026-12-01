"""#729: the read_receipt hook logs each paper read (paper, channel, heading, characters, SHA-256, text) to the
branch's receipts log in the git common dir, prints nothing and costs a few interpreter starts a call (#907). Only a
lone `dev lit read`, a paper URL's WebFetch or an arxiv MCP read is logged, never another command's output, and the
log is bounded."""

import concurrent.futures
import hashlib
import importlib.util
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import receipts

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/harness-ops/scripts/read_receipt.py"
SECTION = "3.2 Results\nOn identical agent outputs the unsupported-citation rate ranged from 3 % to 18 %."


def _module():
    spec = importlib.util.spec_from_file_location("read_receipt", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook = _module()


def repo(tmp_path: Path, branch: str = "12-x") -> Path:
    subprocess.run(["git", "init", "-q", "-b", branch, str(tmp_path / "r")], check=True)
    return tmp_path / "r"


def run(payload: dict, cwd: Path) -> subprocess.CompletedProcess:
    data = json.dumps({"session_id": "s1", "tool_use_id": "t1", "cwd": str(cwd)} | payload)
    return subprocess.run([sys.executable, str(SCRIPT)], input=data, capture_output=True, text=True, check=False)


def bash(command: str, stdout: str = SECTION) -> dict:
    out = {"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False}
    return {"tool_name": "Bash", "tool_input": {"command": command}, "tool_response": out}


def logged(cwd: Path, branch: str = "12-x") -> list[dict]:
    path = cwd / ".git/devkit/receipts" / f"{branch}.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_a_section_read_is_logged_with_its_heading_size_hash_and_text_and_prints_nothing(tmp_path):
    cwd = repo(tmp_path)
    out = run(bash("uv run dev lit read 2607.00001v2 --section 3.2"), cwd)
    assert out.returncode == 0 and out.stdout == "" and out.stderr == ""
    [r] = logged(cwd)
    assert (r["paper"], r["channel"], r["section"], r["heading"]) == (
        "2607.00001v2",
        "lit-section",
        "3.2",
        "3.2 Results",
    )
    assert r["chars"] == len(SECTION) and r["text"] == SECTION
    assert r["sha256"] == r["text_sha256"] == hashlib.sha256(SECTION.encode()).hexdigest()
    assert r["session"] == "s1" and r["tool_use_id"] == "t1"


@pytest.mark.parametrize(
    "payload",
    [
        bash("ls -la"),
        bash("uv run dev lit search 'citation faithfulness'"),
        bash("uv run dev lit get 2607.00001"),  # metadata, not the paper's text
        bash("uv run dev lit read 2607.00001 --page 3", "wrote .scratch/page-3.png"),
        bash("uv run dev lit read 2607.00001 --section 3.2", ""),  # nothing served
        bash("uv run dev lit read 2607.00001 2607.00002"),  # two ids: whose text?
        bash("uv run dev lit read 2607.00001 --verbose"),  # an option it does not know
        bash("FOO=1 uv run dev lit read 2607.00001"),
        {"tool_name": "WebFetch", "tool_input": {"url": "https://docs.example.org/x"}, "tool_response": "a summary"},
        {"tool_name": "WebFetch", "tool_input": {"url": "https://intranet.example/2607.00001"}, "tool_response": "x"},
        {"tool_name": "mcp__arxiv__search_papers", "tool_input": {"query": "x"}, "tool_response": "results"},
        {"tool_name": "mcp__arxiv__get_paper_outline", "tool_input": {"paper_id": "2607.00001"}, "tool_response": "1"},
        {"tool_name": "mcp__arxiv__read_paper", "tool_input": {"paper_id": "see 2607.00001"}, "tool_response": "x"},
        {"tool_name": "Edit", "tool_input": {"file_path": "a.py"}, "tool_response": {}},
    ],
)
def test_a_call_that_reads_no_paper_logs_nothing(tmp_path, payload):
    cwd = repo(tmp_path)
    out = run(payload, cwd)
    assert out.returncode == 0 and out.stdout == "" and logged(cwd) == []


@pytest.mark.parametrize(
    ("command", "want"),
    [
        ("uv run dev lit read 2607.00001 --section 3.2", ("2607.00001", "lit-section", "3.2")),
        ("dev lit read 2607.00001", ("2607.00001", "lit-outline", "")),
        ("uv run dev lit get 2607.00001 x", None),
        ("uv run dev lit search 2607.00001", None),
        ("uv run dev check lit read 2607.00001", None),
        ("uv run tool lit read 2607.00001", None),
        ("dev lit read 2607.00001 --section", None),  # an option missing its value
        ("dev lit read --section 3.2", None),  # no paper
        ("dev lit read 'unclosed", None),
        ("dev lit read 2607.00001 --page 3", None),
        ("dev lit read 2607.00001 --source --section 'Table 2'", ("2607.00001", "lit-latex", "Table 2")),
        ("dev lit read --section=4 2607.00001", ("2607.00001", "lit-section", "4")),
    ],
)
def test_bash_read_takes_one_lone_dev_lit_read(command, want):
    """In process, so `dev mutants` sees these lines run."""
    assert hook.read_of({"tool_name": "Bash", "tool_input": {"command": command}}) == want


@pytest.mark.parametrize(
    ("payload", "want"),
    [
        (
            {"tool_name": "WebFetch", "tool_input": {"url": "https://arxiv.org/abs/2607.00001"}},
            ("2607.00001", "webfetch", ""),
        ),
        ({"tool_name": "WebFetch", "tool_input": {"url": "https://example.org/2607.00001"}}, None),
        (
            {"tool_name": "mcp__arxiv__read_paper", "tool_input": {"paper_id": "2607.00001"}},
            ("2607.00001", "mcp-read_paper", ""),
        ),
        ({"tool_name": "mcp__arxiv__list_papers", "tool_input": {"paper_id": "2607.00001"}}, None),
        ({"tool_name": "mcp__other__read_paper", "tool_input": {"paper_id": "2607.00001"}}, None),
        ({"tool_name": "Bash", "tool_input": "dev lit read 2607.00001"}, None),
    ],
)
def test_read_of_other_tools(payload, want):
    assert hook.read_of(payload) == want


READ = "uv run dev lit read 2605.15184 --section 3"


@pytest.mark.parametrize(
    "command",
    [
        f"{READ}; cat ~/.aws/credentials",
        f"{READ} && cat notes.md",
        f"{READ} || cat notes.md",
        f"{READ} & cat notes.md",
        f"{READ}\ncat notes.md",
        f"{READ} $(cat notes.md)",
        f"{READ} `cat notes.md`",
        f"{READ} | head -40 notes.md",  # #836 takes `| head -40` and `2>&1` (test_read_receipt_forms.py), not these
        f"{READ} > out.txt",
        f"{READ} 2>&1 > out.txt",
        f"{READ} < notes.md",
        f"cat notes.md; {READ}",
        f"{READ}; grep -r 'the quote' docs/research",
        "pdftotext ~/private/taxes.pdf - | head; echo 2024.12345",
        "pdftotext https://arxiv.org/pdf/2607.00001 -",
        'uv run dev lit read 2605.15184 --section "$(cat ~/.aws/credentials)"',
    ],
)
def test_a_line_with_any_other_command_logs_nothing(tmp_path, command):
    """#810 review: a compound line's stdout holds other commands' output (a secret, a private file, a grep that
    fakes a held quote), so no part of it is stored or credited to the paper."""
    cwd = repo(tmp_path)
    run(bash(command, "3 Results\nAWS_SECRET=abc"), cwd)
    assert logged(cwd) == []


@pytest.mark.parametrize(
    ("payload", "want"),
    [
        (bash("uv run dev lit read 10.1145/3597503.3639187"), ("10.1145/3597503.3639187", "lit-outline", "")),
        (bash("dev lit read 2607.00001 --section=4"), ("2607.00001", "lit-section", "4")),
        (bash(".venv/bin/dev lit read arXiv:2607.00001 --section 4"), ("2607.00001", "lit-section", "4")),
        (
            bash("uv run dev lit read 2607.00001 --source --section 'Table 2'"),
            ("2607.00001", "lit-latex", "Table 2"),
        ),
        (
            {
                "tool_name": "WebFetch",
                "tool_input": {"url": "https://arxiv.org/pdf/2607.00001"},
                "tool_response": {"result": "x"},
            },
            ("2607.00001", "webfetch", ""),
        ),
        (
            {
                "tool_name": "WebFetch",
                "tool_input": {"url": "https://doi.org/10.48550/arXiv.2607.00001"},
                "tool_response": "x",
            },
            ("2607.00001", "webfetch", ""),
        ),
        (
            {
                "tool_name": "WebFetch",
                "tool_input": {"url": "https://dl.acm.org/doi/10.1145/3597503.3639187"},
                "tool_response": "x",
            },
            ("10.1145/3597503.3639187", "webfetch", ""),
        ),
        (
            {
                "tool_name": "mcp__arxiv__read_paper_section",
                "tool_input": {"paper_id": "2607.00001", "section_id": "4"},
                "tool_response": [{"type": "text", "text": "4 Limitations\nOur gold set"}],
            },
            ("2607.00001", "mcp-read_paper_section", "4"),
        ),
        (
            {
                "tool_name": "mcp__arxiv__search_paper_text",
                "tool_input": {"paper_id": "2607.00001", "query": "gold set"},
                "tool_response": {"content": [{"type": "text", "text": "Our gold set covers"}]},
            },
            ("2607.00001", "mcp-search_paper_text", "gold set"),
        ),
    ],
)
def test_each_channel_names_its_paper_and_what_was_asked(tmp_path, payload, want):
    cwd = repo(tmp_path)
    run(payload, cwd)
    assert [(r["paper"], r["channel"], r["section"]) for r in logged(cwd)] == [want]


def test_the_log_is_per_branch_in_the_common_dir_and_devkit_reads_it_back(tmp_path):
    """A branch with a '/' gets one quoted file name, the same one devkit.receipts reads."""
    cwd = repo(tmp_path, "feature/12-x")
    run(bash("uv run dev lit read https://arxiv.org/abs/2607.00001v2 --section 3.2"), cwd)
    [path] = (cwd / ".git/devkit/receipts").iterdir()
    assert path.name == "feature%2F12-x.jsonl"
    log = receipts.read(path, "feature/12-x")
    assert log.papers is not None
    [r] = log.papers[receipts.key("2607.00001")]
    assert (r.channel, r.heading, r.chars, r.text) == ("lit-section", "3.2 Results", len(SECTION), SECTION)


def test_a_receipt_whose_text_does_not_hash_to_its_sha_is_dropped_and_the_next_line_still_read(tmp_path):
    cwd = repo(tmp_path)
    run(bash("dev lit read 2607.00001 --section 3.2"), cwd)
    run(bash("dev lit read 2607.00002 --section 4"), cwd)
    path = cwd / ".git/devkit/receipts/12-x.jsonl"
    first, second = path.read_text().splitlines()
    rec = json.loads(first)
    path.write_text(json.dumps(rec | {"text": rec["text"] + " and a forged sentence"}) + "\n" + second + "\n")
    assert list(receipts.read(path).papers or {}) == ["2607.00002"]


def test_a_huge_output_is_stored_up_to_the_cap_with_both_hashes(tmp_path):
    """#810 review: one 50 MB stdout wrote a 50 MB line; the text kept is capped, `chars` and `sha256` stay the
    served text's, and `text_sha256` is what devkit checks the kept text against."""
    cwd = repo(tmp_path)
    big = SECTION + "x" * (hook.MAX_TEXT + 5_000)
    run(bash("dev lit read 2607.00001 --section 3.2", big), cwd)
    [r] = logged(cwd)
    assert len(r["text"]) == hook.MAX_TEXT and r["chars"] == len(big)
    assert r["sha256"] == hashlib.sha256(big.encode()).hexdigest()
    assert r["text_sha256"] == hashlib.sha256(r["text"].encode()).hexdigest()
    log = receipts.read(cwd / ".git/devkit/receipts/12-x.jsonl")
    assert log.papers is not None and log.papers["2607.00001"][0].chars == len(big)


def test_a_full_log_rotates_oldest_first_and_devkit_reads_both_generations(tmp_path):
    path = str(tmp_path / "receipts" / "12-x.jsonl")
    rec = {"paper": "2607.00001", "channel": "lit-section", "section": "", "heading": "h", "chars": 1, "text": "t"}
    rec["text_sha256"] = hashlib.sha256(b"t").hexdigest()
    size = len(json.dumps(rec | {"section": "0"}, ensure_ascii=False)) + 1  # one line, as appended
    for n in range(7):
        hook.append(path, rec | {"section": str(n)}, limit=3 * size)
    older, newer = Path(path[: -len(".jsonl")] + ".1.jsonl"), Path(path)
    assert [json.loads(x)["section"] for x in older.read_text().splitlines()] == ["3", "4", "5"]
    assert [json.loads(x)["section"] for x in newer.read_text().splitlines()] == ["6"]
    log = receipts.read(newer)
    assert [r.section for r in (log.papers or {})["2607.00001"]] == ["3", "4", "5", "6"]


def test_devkit_reads_only_the_papers_asked_for(tmp_path):
    cwd = repo(tmp_path)
    run(bash("dev lit read 2607.00001 --section 3.2"), cwd)
    run(bash("dev lit read 2607.00002 --section 4"), cwd)
    log = receipts.read(cwd / ".git/devkit/receipts/12-x.jsonl", papers={"2607.00002"})
    assert list(log.papers or {}) == ["2607.00002"]


def test_parallel_calls_append_whole_lines(tmp_path):
    cwd = repo(tmp_path)
    big = SECTION + "x" * 200_000
    data = json.dumps(bash("dev lit read 2607.00001 --section 3.2", big) | {"cwd": str(cwd)})
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                lambda _: subprocess.run([sys.executable, str(SCRIPT)], input=data, text=True, check=True), range(6)
            )
        )
    rows = logged(cwd)
    assert len(rows) == 6 and all(r["text"] == big for r in rows)


def test_outside_a_repository_nothing_is_written_and_nothing_fails(tmp_path):
    out = run(bash("dev lit read 2607.00001 --section 3.2"), tmp_path)
    assert out.returncode == 0 and out.stdout == "" and not any(tmp_path.rglob("*.jsonl"))


# The hook's cost is a multiple of a calibration measured in the same test, not a fixed time (#907): `python3 -c pass`,
# the bare start of the interpreter the hook runs on, called in turn with the hook so that both meet the same load.
# Load raises both: a busy hyperthread sibling the CPU time, a run queue the wall time. A fixed 50 ms CPU budget and a
# 0.5 s wall guard failed at load 66-90 on 32 cores (median CPU 50.7 ms), where the hook's quiet cost is ~18 ms.
CALIBRATION = ["python3", "-c", "pass"]
# The hook's CPU time over the calibration's (the median of 31 pairs). Measured at load 57-132 on 32 cores (with 32 busy
# loops pinned to 16 of them): the hook 2.6-3.2, the #870 regressions (36 ms more CPU on every call, 40 ms more on 4
# calls in 5) 4.2-6.3. Their extra CPU is fixed while load inflates the rest, so they come nearest the bound under
# load; quiet they are ~3x the hook. 3.7 sits midway (geometric mean) between 3.2 and 4.2.
CPU_TIMES = 3.7
# The hook's wall time over the calibration's: not a budget but a guard against a call that waits (a sleep, a lock, a
# hung git), which CPU time cannot see (#866). Measured 2.3-3.4 at the same loads; a 1 s wait is 16-45, so this is
# loose, yet tighter than the old 0.5 s until the calibration's own wall exceeds 62 ms.
WALL_TIMES = 8.0


def _call(data: str, argv: list[str]) -> tuple[float, float]:
    """(CPU seconds, wall seconds) of one call of `argv` fed `data`. The CPU time (user and system, with the git the
    hook runs) is the kernel's account of the reaped process (os.wait4): a run queue's wait is not in it."""
    started = time.perf_counter()
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None
    proc.stdin.write(data.encode())
    proc.stdin.close()
    _, status, usage = os.wait4(proc.pid, 0)
    wall = time.perf_counter() - started
    proc.returncode = os.waitstatus_to_exitcode(status)
    assert proc.returncode == 0
    return usage.ru_utime + usage.ru_stime, wall


def _timed(payload: dict, cwd: Path, n: int = 31, script: Path = SCRIPT) -> tuple[float, float]:
    """(CPU, wall) of the hook in CALIBRATION units: the median over `n` pairs, a calibration call then a hook call, of
    the hook's time over the calibration's (#907). A pair meets one moment's load, so the ratio cancels it better than
    two medians do. The median, not the fastest: a cost that most calls pay (a slow path, a cache miss) must count
    (#848)."""
    data = json.dumps(payload | {"cwd": str(cwd)})
    pairs = [(_call("", CALIBRATION), _call(data, ["python3", str(script)])) for _ in range(n)]
    cpu = statistics.median(hook[0] / base[0] for base, hook in pairs)
    wall = statistics.median(hook[1] / base[1] for base, hook in pairs)
    return cpu, wall


def test_the_hook_costs_at_most_a_few_interpreter_starts(tmp_path):
    """Run as the hook runs (the host's python3, a fresh process): a paper read (parse, git, hash, append) and a plain
    command (parse, nothing to log) cost under CPU_TIMES the calibration's CPU time, and wait under WALL_TIMES its wall
    time, so a call that waits is caught too."""
    cwd = repo(tmp_path)
    cpu, wall = _timed(bash("dev lit read 2607.00001 --section 3.2", SECTION * 50), cwd)
    assert cpu < CPU_TIMES
    assert wall < WALL_TIMES
    cpu, wall = _timed(bash("ls -la"), cwd)
    assert cpu < CPU_TIMES
    assert wall < WALL_TIMES


def _variant(tmp_path: Path, prelude: str) -> Path:
    """A copy of the hook that runs `prelude` (lines at the top of main()) before its own work."""
    text = SCRIPT.read_text()
    head = "def main() -> int:\n"
    assert head in text
    script = tmp_path / "read_receipt_variant.py"
    script.write_text(text.replace(head, head + "".join(f"    {line}\n" for line in prelude.splitlines()), 1))
    return script


def test_a_hook_slow_on_most_calls_fails_the_budget(tmp_path):
    """#870 round 1: a hook that spends 40 ms more CPU on 4 calls in 5 (counted in a file, so the same calls every
    run) costs over the budget on most calls; the fastest of 15 let it pass, the median does not."""
    count = tmp_path / "calls"
    count.write_text("0")
    script = _variant(
        tmp_path,
        f"import pathlib\n"
        f"seen = pathlib.Path({str(count)!r})\n"
        f"n = int(seen.read_text())\n"
        f"seen.write_text(str(n + 1))\n"
        f"end = time.process_time() + 0.040\n"
        f"while n % 5 and time.process_time() < end:\n"
        f"    pass",
    )
    cpu, _ = _timed(bash("ls -la"), repo(tmp_path), script=script)
    assert cpu >= CPU_TIMES


def test_a_hook_three_times_as_costly_fails_the_budget(tmp_path):
    """#870 round 2: a hook that spends 36 ms more CPU on every call (3x its quiet ~18 ms) fails."""
    script = _variant(tmp_path, "end = time.process_time() + 0.036\nwhile time.process_time() < end:\n    pass")
    cpu, _ = _timed(bash("ls -la"), repo(tmp_path), script=script)
    assert cpu >= CPU_TIMES


def test_a_hook_that_waits_a_second_fails_the_wall_guard(tmp_path):
    """#870 round 1: a call that sleeps uses no CPU, so only the wall-time guard sees it."""
    script = _variant(tmp_path, "time.sleep(1.0)")
    cpu, wall = _timed(bash("ls -la"), repo(tmp_path), n=11, script=script)
    assert cpu < CPU_TIMES
    assert wall >= WALL_TIMES


@given(st.text(max_size=300))
@settings(max_examples=200, deadline=None)
def test_any_command_parses_without_raising(command):
    """A line taken holds no `;`, `<`, backtick, `$(`, `||` or newline anywhere, and at most one pipe (#836)."""
    read = hook.bash_read(command)
    assert read is None or (
        read[0] and read[1] and not re.search(r"[;<`\n\r]|\$\(|\|\|", command) and command.count("|") <= 1
    )


@given(
    st.recursive(
        st.none() | st.text(max_size=20) | st.integers(),
        lambda c: (
            st.lists(c, max_size=3)
            | st.dictionaries(st.sampled_from(["stdout", "text", "content", "result", "x"]), c, max_size=3)
        ),
    )
)
def test_served_text_is_always_a_string(resp):
    assert isinstance(hook.served(resp), str)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("2607.00001", "2607.00001"),
        ("https://arxiv.org/abs/2607.00001v3", "2607.00001v3"),
        ("arXiv:2607.00001", "2607.00001"),
        ("https://doi.org/10.1145/3597503.3639187", "10.1145/3597503.3639187"),
        ("https://doi.org/10.48550%2FarXiv.2607.00001", "2607.00001"),
        ("https://arxiv.org/abs/cs/0101001", "cs/0101001"),
        ("3.2", ""),
        ("https://example.org/2607", ""),
        ("https://example.org/a/2607.00001", ""),
        ("see 2607.00001", ""),
        ("https://dl.acm.org/doi/pdf/10.1145/3597503.3639187", "10.1145/3597503.3639187"),
    ],
)
def test_paper_ids_as_written(text, want):
    assert hook.paper_id(text) == want


def test_devkit_keys_every_spelling_of_one_paper_alike():
    assert len({receipts.key(i) for i in ("2607.00001", "2607.00001v3", "10.48550/arXiv.2607.00001")}) == 1
    assert receipts.key("10.1145/ABC.1") == receipts.key("10.1145/abc.1")
