"""#729: the read_receipt hook logs each paper read (paper, channel, heading, characters, SHA-256, text) to the
branch's receipts log in the git common dir, prints nothing and stays under 50 ms a call."""

import hashlib
import importlib.util
import json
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
    out = run(bash("uv run dev lit read 2607.00001v2 --section 3.2 | head -80"), cwd)
    assert out.returncode == 0 and out.stdout == "" and out.stderr == ""
    [r] = logged(cwd)
    assert (r["paper"], r["channel"], r["section"], r["heading"]) == (
        "2607.00001v2",
        "lit-section",
        "3.2",
        "3.2 Results",
    )
    assert r["chars"] == len(SECTION) and r["text"] == SECTION
    assert r["sha256"] == hashlib.sha256(SECTION.encode()).hexdigest()
    assert r["session"] == "s1" and r["tool_use_id"] == "t1"


@pytest.mark.parametrize(
    "payload",
    [
        bash("ls -la"),
        bash("uv run dev lit search 'citation faithfulness'"),
        bash("uv run dev lit read 2607.00001 --page 3", "wrote .scratch/page-3.png"),
        bash("uv run dev lit read 2607.00001 --section 3.2", ""),  # nothing served
        {"tool_name": "WebFetch", "tool_input": {"url": "https://docs.example.org/x"}, "tool_response": "a summary"},
        {"tool_name": "mcp__arxiv__search_papers", "tool_input": {"query": "x"}, "tool_response": "results"},
        {"tool_name": "Edit", "tool_input": {"file_path": "a.py"}, "tool_response": {}},
    ],
)
def test_a_call_that_reads_no_paper_logs_nothing(tmp_path, payload):
    cwd = repo(tmp_path)
    out = run(payload, cwd)
    assert out.returncode == 0 and out.stdout == "" and logged(cwd) == []


@pytest.mark.parametrize(
    ("payload", "want"),
    [
        (
            bash("uv run dev lit read 10.1145/3597503.3639187"),
            [("10.1145/3597503.3639187", "lit-outline", "")],
        ),
        (
            bash("uv run dev lit read 2607.00001 --source --section 'Table 2'"),
            [("2607.00001", "lit-latex", "Table 2")],
        ),
        (
            bash("uv run dev lit get 2607.00001 10.1109/WCRE.2007.21 --snippet 0"),
            [("2607.00001", "lit-get", ""), ("10.1109/WCRE.2007.21", "lit-get", "")],
        ),
        (
            bash("curl -sL https://arxiv.org/pdf/2607.00001v1 -o p.pdf && pdftotext p.pdf -"),
            [("2607.00001v1", "pdftotext", "")],
        ),
        (
            {
                "tool_name": "WebFetch",
                "tool_input": {"url": "https://arxiv.org/pdf/2607.00001"},
                "tool_response": {"result": "x"},
            },
            [("2607.00001", "webfetch", "")],
        ),
        (
            {
                "tool_name": "WebFetch",
                "tool_input": {"url": "https://doi.org/10.48550/arXiv.2607.00001"},
                "tool_response": "x",
            },
            [("2607.00001", "webfetch", "")],
        ),
        (
            {
                "tool_name": "mcp__arxiv__read_paper_section",
                "tool_input": {"paper_id": "2607.00001", "section_id": "4"},
                "tool_response": [{"type": "text", "text": "4 Limitations\nOur gold set"}],
            },
            [("2607.00001", "mcp-read_paper_section", "4")],
        ),
        (
            {
                "tool_name": "mcp__arxiv__search_paper_text",
                "tool_input": {"paper_id": "2607.00001", "query": "gold set"},
                "tool_response": {"content": [{"type": "text", "text": "Our gold set covers"}]},
            },
            [("2607.00001", "mcp-search_paper_text", "gold set")],
        ),
    ],
)
def test_each_channel_names_its_paper_and_what_was_asked(tmp_path, payload, want):
    cwd = repo(tmp_path)
    run(payload, cwd)
    assert [(r["paper"], r["channel"], r["section"]) for r in logged(cwd)] == want


def test_reads_sharing_one_output_claim_no_heading(tmp_path):
    """Two section reads in one call print into one stdout: which heading is whose cannot be told."""
    cwd = repo(tmp_path)
    run(bash("dev lit read 2607.00001 --section 3.2\ndev lit read 2607.00002 --section 4"), cwd)
    assert [(r["paper"], r["heading"]) for r in logged(cwd)] == [("2607.00001", ""), ("2607.00002", "")]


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


def test_a_receipt_whose_text_does_not_hash_to_its_sha_is_dropped(tmp_path):
    cwd = repo(tmp_path)
    run(bash("dev lit read 2607.00001 --section 3.2"), cwd)
    path = cwd / ".git/devkit/receipts/12-x.jsonl"
    rec = json.loads(path.read_text())
    path.write_text(json.dumps(rec | {"text": rec["text"] + " and a forged sentence"}) + "\n")
    assert receipts.read(path).papers == {}


def test_parallel_calls_append_whole_lines(tmp_path):
    cwd = repo(tmp_path)
    big = SECTION + "x" * 200_000
    data = json.dumps(bash("dev lit read 2607.00001 --section 3.2", big) | {"cwd": str(cwd)})
    procs = [subprocess.Popen([sys.executable, str(SCRIPT)], stdin=subprocess.PIPE) for _ in range(6)]
    for p in procs:
        p.communicate(data.encode())
    rows = logged(cwd)
    assert len(rows) == 6 and all(r["text"] == big for r in rows)


def test_outside_a_repository_nothing_is_written_and_nothing_fails(tmp_path):
    out = run(bash("dev lit read 2607.00001 --section 3.2"), tmp_path)
    assert out.returncode == 0 and out.stdout == "" and not any(tmp_path.rglob("*.jsonl"))


def _timed(payload: dict, cwd: Path, n: int = 9) -> float:
    data = json.dumps(payload | {"cwd": str(cwd)})
    took = []
    for _ in range(n):
        t = time.perf_counter()
        subprocess.run(["python3", str(SCRIPT)], input=data, capture_output=True, text=True, check=True)
        took.append(time.perf_counter() - t)
    return statistics.median(took)


def test_the_hook_adds_at_most_50_ms_a_call(tmp_path):
    """Run as the hook runs (the host's python3, a fresh process): the median of 9 calls, a paper read (parse, git,
    hash, append) and a plain command (parse, nothing to log)."""
    cwd = repo(tmp_path)
    assert _timed(bash("dev lit read 2607.00001 --section 3.2", SECTION * 50), cwd) < 0.050
    assert _timed(bash("ls -la"), cwd) < 0.050


@given(st.text(max_size=300))
@settings(max_examples=200, deadline=None)
def test_any_command_parses_without_raising(command):
    for pid, channel, _ in hook.bash_reads(command):
        assert pid and channel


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
    ],
)
def test_paper_ids_as_written(text, want):
    assert hook.paper_id(text) == want


def test_devkit_keys_every_spelling_of_one_paper_alike():
    assert len({receipts.key(i) for i in ("2607.00001", "2607.00001v3", "10.48550/arXiv.2607.00001")}) == 1
    assert receipts.key("10.1145/ABC.1") == receipts.key("10.1145/abc.1")
