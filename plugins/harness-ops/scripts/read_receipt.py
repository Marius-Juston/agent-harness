#!/usr/bin/env python3
"""PostToolUse(Bash|WebFetch|mcp__arxiv__.*): log each paper read as a read receipt (#729).

A receipt is one JSON line in <git-common-dir>/devkit/receipts/<branch>.jsonl: the paper id as the call named it, the
channel, the section asked for, the heading served (the text's first line), the characters served and their SHA-256,
and the text itself up to MAX_TEXT characters (with its own SHA-256). The log is per branch, so the lead's and every
subagent's reads count for the note the branch cites them in. `dev cite-check` reads it (devkit.receipts): a quote on
a paper `dev lit` cannot fetch is checked against the text a read served, and a claim located at a section no read
served is a note. A receipt proves a fetch, not use.

Only a paper read is logged, and only its own output (#810 review): a Bash line that runs one `dev lit read`, with at
most a `cd <dir> &&` before it (the receipt goes to that checkout's branch), `2>&1` after it and one pipe into a filter
that only cuts its stdin (`head`, `tail`, `sed -n 'N,Mp'`, `grep` with one plain pattern), as shlex splits it (#836);
any other `;`, `&`, `|`, `$(`, backtick, redirection or newline refuses the line, so no other command's output, a
secret or a private file, is ever stored or credited to the paper. The stored text is what the agent received (a
`| head` serves part of a section, which cite-check's FLOOR weighs). Also WebFetch of an arXiv or DOI URL, and the
arxiv MCP's read, search and abstract tools. A file past MAX_LOG bytes is rotated to <branch>.1.jsonl (the older generation dropped), so a branch
keeps at most two. Prints nothing (no context tokens), never blocks, fails open. Stdlib only.
"""

import getopt
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.parse

MAX_TEXT = 1_000_000  # characters of served text stored per receipt; a whole paper is ~50-200 k
MAX_LOG = 16_000_000  # bytes a branch's log reaches before it rotates (two generations kept)
ARXIV_ID = re.compile(r"(?:arXiv:)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)", re.I)
DOI_ID = re.compile(r"(?:doi:)?(10\.\d{4,9}/[^\s\"'<>`]+)", re.I)
PAPER_URL = re.compile(
    r"https?://(?:(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/(?P<ax>[^?#]+?)(?:\.pdf)?/?"
    r"|(?:dx\.)?doi\.org/(?P<doi>10\.[^?#]+)|[^/]+/(?:[^?#]*/)?doi/(?:abs/|full/|pdf/|epdf/)?(?P<pub>10\.[^?#]+))"
    r"(?:[?#].*)?",
    re.I,
)
PUNCT = frozenset("();<>|&")  # shlex's punctuation_chars: a token of only these is a shell operator
QUOTED = re.compile(r"[;&|<>`\n\r]|\$\(")  # in a word (so quoted or escaped): refused, as bash may still run it
GLOB = re.compile(r"[*?\[{$~]")  # bash expands these in an unquoted word, maybe into file names: not plain
NUMBER = re.compile(r"[+-]?\d+")
GREP_FLAGS = "ignore-case line-number invert-match only-matching word-regexp line-regexp count extended-regexp"
GREP_LONGS = [*GREP_FLAGS.split(), "fixed-strings", "after-context=", "before-context=", "context=", "max-count="]
GREP_NUMERIC = {"-A", "-B", "-C", "-m", "--after-context", "--before-context", "--context", "--max-count"}
# The filters a read's output may be piped into: getopt letters, long options, and the options taking a number
FILTERS = {
    "head": ("n:c:", ["lines=", "bytes="], {"-n", "-c", "--lines", "--bytes"}),
    "tail": ("n:c:", ["lines=", "bytes="], {"-n", "-c", "--lines", "--bytes"}),
    "grep": ("iInvowxEFchsA:B:C:m:e:", GREP_LONGS, GREP_NUMERIC),
}
LIT_OPTIONS = {"--section": True, "--source": False, "--page": True}  # `dev lit read` options: takes a value?
# arxiv MCP tools that serve a paper's own text; outlines, searches over papers and watches serve none
MCP_READS = {
    "read_paper_section",
    "get_paper_latex_section",
    "read_paper",
    "get_paper_latex",
    "download_paper",
    "search_paper_text",
    "get_abstract",
}


def paper_id(text: str) -> str:
    """The paper `text` names as a whole (an arXiv id, a DOI, or an arXiv, doi.org or publisher /doi/ URL), as
    written; '' when it is anything else."""
    text = urllib.parse.unquote(text.strip())
    if m := PAPER_URL.fullmatch(text):
        text = m.group("ax") or m.group("doi") or m.group("pub")
    if m := re.fullmatch(r"10\.48550/arxiv\.(\S+)", text, re.I):
        text = m.group(1)
    if m := ARXIV_ID.fullmatch(text) or DOI_ID.fullmatch(text):
        return m.group(1).rstrip(".")
    return ""


def served(resp: object) -> str:
    """The text a tool returned: Bash's stdout, WebFetch's result, an MCP tool's text blocks, or a plain string."""
    if isinstance(resp, str):
        return resp
    if isinstance(resp, list):
        return "\n".join(t for x in resp if (t := served(x)))
    if isinstance(resp, dict):
        for key in ("stdout", "result", "text", "content"):
            if key in resp:
                return served(resp[key])
    return ""


def plain_filter(words: list[str]) -> bool:
    """Whether `words` is a filter that only cuts its stdin: `head` or `tail` with -n/-c N, `sed -n 'N[,M]p'`, or
    `grep` with known options and one plain pattern; no file operand, so its output is the read's output only."""
    if words[:2] == ["sed", "-n"]:
        return len(words) == 3 and bool(re.fullmatch(r"\d+(?:,\d+)?p", words[2]))
    if not words or words[0] not in FILTERS:
        return False
    letters, longs, numeric = FILTERS[words[0]]
    short = words[0] != "grep"  # `head -60` is `head -n 60`
    args = [x for a in words[1:] for x in (["-n", a[1:]] if short and re.fullmatch(r"-\d+", a) else [a])]
    try:
        opts, operands = getopt.gnu_getopt(args, letters, longs)
    except getopt.GetoptError:
        return False
    if any(name in numeric and not NUMBER.fullmatch(value) for name, value in opts):
        return False
    patterns = [v for name, v in opts if name == "-e"]
    if words[0] == "grep" and not patterns:
        patterns, operands = operands[:1], operands[1:]
    return not operands and bool(patterns or words[0] != "grep") and not any(GLOB.search(p) for p in patterns)


def pipeline(command: str) -> tuple[str, list[str]] | None:
    """(the directory a leading `cd <dir> &&` names or '', the words of the one command run) when the line is that
    command with at most: one `cd <dir> &&` before it, `2>&1` after it, then one `| <filter>` (plain_filter); else
    None. Read with shlex as bash splits it (no comments); any other operator, or one quoted inside a word, refuses
    the line whole: its stdout may hold another command's output."""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace, lex.whitespace_split, lex.commenters = " \t", True, ""
        words = list(lex)
    except ValueError:
        return None
    if any(QUOTED.search(w) for w in words if not set(w) <= PUNCT):
        return None
    where, cut = "", []
    if words[:1] == ["cd"]:
        if len(words) < 3 or words[2] != "&&" or words[1].startswith("-"):
            return None
        where, words = words[1], words[3:]
    if "|" in words:
        at = words.index("|")
        words, cut = words[:at], words[at + 1 :]
    if words[-3:] == ["2", ">&", "1"]:
        words = words[:-3]
    if any(set(w) <= PUNCT for w in [where, *words, *cut] if w):
        return None  # an operator left over: a second `&&` or `|`, a redirection or a subshell
    return (where, words) if not cut or plain_filter(cut) else None


def bash_read(command: str) -> tuple[str, str, str] | None:
    """(paper id, channel, section asked) when the line runs one `dev lit read <id>` (`uv run dev ...`, `dev ...` or a
    path to dev) with only --section, --source or --page (a page render serves an image path: not logged), in the
    shape `pipeline` takes; else None."""
    if not (parsed := pipeline(command)):
        return None
    words = parsed[1]
    words = words[2:] if words[:2] == ["uv", "run"] else words
    if len(words) < 4 or os.path.basename(words[0]) != "dev" or words[1:3] != ["lit", "read"]:
        return None
    pid, opts, args = "", {}, words[3:]
    while args:
        a, args = args[0], args[1:]
        name, eq, value = a.partition("=")
        if name in LIT_OPTIONS:
            if LIT_OPTIONS[name] and not eq:
                if not args:
                    return None
                value, args = args[0], args[1:]
            opts[name] = value
        elif a.startswith("-") or pid or not (pid := paper_id(a)):
            return None  # an unknown option, a second id or a word that is no paper
    if not pid or "--page" in opts:
        return None
    section = opts.get("--section", "")
    return pid, "lit-latex" if "--source" in opts else "lit-section" if section else "lit-outline", section


def read_of(data: dict) -> tuple[str, str, str] | None:
    """(paper id, channel, section asked) of the paper read the call made, else None."""
    name, inp = data.get("tool_name") or "", data.get("tool_input")
    if not isinstance(inp, dict):
        return None
    if name == "Bash":
        return bash_read(str(inp.get("command", "")))
    if name == "WebFetch":
        url = str(inp.get("url", ""))
        pid = paper_id(url) if PAPER_URL.fullmatch(urllib.parse.unquote(url.strip())) else ""
        return (pid, "webfetch", "") if pid else None
    tool = name.removeprefix("mcp__arxiv__")
    if tool != name and tool in MCP_READS and (pid := paper_id(str(inp.get("paper_id") or ""))):
        return pid, f"mcp-{tool}", str(inp.get("section_id") or inp.get("query") or "")
    return None


def workdir(data: dict) -> str:
    """Where the read ran: the directory a Bash line's `cd <dir> &&` names (relative to the call's cwd, `~` and `$VAR` expanded)
    when it is one, so the receipt lands on that checkout's branch; else the call's cwd."""
    cwd = str(data.get("cwd") or os.getcwd())
    inp = data.get("tool_input")
    command = str(inp.get("command", "")) if data.get("tool_name") == "Bash" and isinstance(inp, dict) else ""
    if (parsed := pipeline(command)) and parsed[0]:
        # the read served text, so the `cd` ran; a target that is no directory from `cwd` was taken from the shell's
        # own directory, which `cwd` may already be
        target = os.path.join(cwd, os.path.expanduser(os.path.expandvars(parsed[0])))
        return target if os.path.isdir(target) else cwd
    return cwd


def log_path(cwd: str) -> str | None:
    """<git-common-dir>/devkit/receipts/<branch, quoted>.jsonl for the repository at `cwd` (a detached HEAD is the
    branch 'HEAD'); None outside one. The branch is read off the worktree's HEAD file: one git call, unborn too."""
    try:
        out = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir", "--git-dir"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        common, gitdir = out.stdout.split("\n")[:2]
        with open(os.path.join(gitdir, "HEAD"), encoding="utf-8") as f:
            head = f.read().strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if out.returncode != 0 or not common:
        return None
    branch = head.removeprefix("ref: refs/heads/") if head.startswith("ref: refs/heads/") else "HEAD"
    return os.path.join(common, "devkit", "receipts", urllib.parse.quote(branch, safe="") + ".jsonl")


def append(path: str, record: dict, limit: int = MAX_LOG) -> None:
    """Append the record as one write under a lock (parallel subagents share the log). A file that this write would
    take past `limit` bytes becomes <branch>.1.jsonl first, replacing the older generation."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    blob = (json.dumps(record, ensure_ascii=False) + "\n").encode()
    for _ in range(3):
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            try:
                import fcntl  # POSIX only

                fcntl.flock(fd, fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass
            if os.fstat(fd).st_ino != os.stat(path).st_ino:
                continue  # another call rotated the file while this one waited: open the new one
            if os.fstat(fd).st_size and os.fstat(fd).st_size + len(blob) > limit:
                os.replace(path, path.removesuffix(".jsonl") + ".1.jsonl")
                continue
            os.write(fd, blob)
            return
        finally:
            os.close(fd)


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 0
    if not isinstance(data, dict) or not (read := read_of(data)):
        return 0
    text = served(data.get("tool_response"))
    if not text.strip() or not (path := log_path(workdir(data))):
        return 0
    kept = text[:MAX_TEXT]
    pid, channel, section = read
    append(
        path,
        {
            "paper": pid,
            "channel": channel,
            "section": section,
            "t": round(time.time(), 3),
            "session": data.get("session_id", ""),
            "agent": data.get("agent_type", ""),
            "tool_use_id": data.get("tool_use_id", ""),
            "heading": text.lstrip().split("\n", 1)[0].strip()[:200],
            "chars": len(text),
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "text": kept,
            "text_sha256": hashlib.sha256(kept.encode()).hexdigest(),
        },
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # a receipt is a note: a failed log never fails the tool call
        sys.exit(0)
