#!/usr/bin/env python3
"""PostToolUse(Bash|WebFetch|mcp__arxiv__.*): log each paper read as a read receipt (#729).

A receipt is one JSON line in <git-common-dir>/devkit/receipts/<branch>.jsonl: the paper id as the call named it, the
channel, the section asked for, the heading served (the text's first line), the characters served, their SHA-256 and
the text itself. The log is per branch, so the lead's and every subagent's reads count for the note the branch cites
them in. `dev cite-check` reads it (devkit.receipts): a quote on a paper `dev lit` cannot fetch is checked against the
text a read served, and a claim located at a section no read served is a note. A receipt proves a fetch, not use.

Prints nothing (no context tokens), never blocks, and skips any call that names no paper. Stdlib only.
"""

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.parse

ARXIV = re.compile(r"(?<![\w.])(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)(?![\w.])")
DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>()\[\]`,;|]+)")
OPERATORS = {"|", "||", "&", "&&", ";", ";;", "(", ")", "|&"}
VALUED = {"--section", "--page", "--snippet"}  # `dev lit read|get` options whose value is the next word
# arxiv MCP tools that serve a paper's text, by what they serve; the others (searches, watches) name no paper read
MCP_READS = {
    "read_paper_section",
    "get_paper_latex_section",
    "read_paper",
    "get_paper_latex",
    "download_paper",
    "search_paper_text",
    "get_abstract",
    "get_paper_outline",
    "list_paper_latex_sections",
}


def paper_id(text: str) -> str:
    """The first arXiv id or DOI in `text` (an id, a URL, a command), as written; '' when it names none."""
    text = urllib.parse.unquote(text)
    m = re.search(r"10\.48550/arxiv\.(\d{4}\.\d{4,5}(?:v\d+)?)", text, re.I)
    if m:
        return m.group(1)
    d, a = DOI.search(text), ARXIV.search(text)
    hit = min((x for x in (d, a) if x), key=lambda x: x.start(), default=None)
    return hit.group(1).rstrip(".").removesuffix(".pdf") if hit else ""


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


def _commands(command: str) -> list[list[str]]:
    """The simple commands of a shell line, split at its operators; [] when it does not parse."""
    try:
        line = command.replace("\\\n", " ").replace("\n", " ; ")  # a newline ends a command, as ';' does
        lex = shlex.shlex(line, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        words = list(lex)
    except ValueError:
        return []
    out: list[list[str]] = [[]]
    for w in words:
        if w in OPERATORS:
            out.append([])
        else:
            out[-1].append(w)
    return [c for c in out if c]


def _option(args: list[str], name: str) -> str | None:
    for k, a in enumerate(args):
        if a == name:
            return args[k + 1] if k + 1 < len(args) else ""
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def bash_reads(command: str) -> list[tuple[str, str, str]]:
    """(paper id, channel, section asked) for each paper read in a Bash command: `dev lit read` (a section, the
    outline, or the LaTeX with --source; a --page render serves an image, not text), `dev lit get`, and pdftotext
    when the line names a paper."""
    reads = []
    for words in _commands(command):
        at = next(
            (k for k in range(len(words) - 2) if os.path.basename(words[k]) == "dev" and words[k + 1] == "lit"), None
        )
        if at is not None and words[at + 2] in ("read", "get"):
            args = words[at + 3 :]
            valued = {k + 1 for k, a in enumerate(args) if a in VALUED}
            ids = [p for k, a in enumerate(args) if k not in valued and a[:1] != "-" and (p := paper_id(a))]
            if words[at + 2] == "get":
                reads += [(i, "lit-get", "") for i in ids]
            elif ids and _option(args, "--page") is None:
                section = _option(args, "--section") or ""
                src = "--source" in args
                channel = "lit-latex" if src else "lit-section" if section else "lit-outline"
                reads.append((ids[0], channel, section))
        elif words[0] == "pdftotext" and (pid := paper_id(command)):
            reads.append((pid, "pdftotext", ""))
    return reads


def reads_of(data: dict) -> list[tuple[str, str, str]]:
    """(paper id, channel, section asked) for each paper read the call made."""
    name, inp = data.get("tool_name") or "", data.get("tool_input") or {}
    if name == "Bash":
        return bash_reads(str(inp.get("command", "")))
    if name == "WebFetch":
        pid = paper_id(str(inp.get("url", "")))
        return [(pid, "webfetch", "")] if pid else []
    tool = name.removeprefix("mcp__arxiv__")
    if tool != name and tool in MCP_READS:
        pid = paper_id(str(inp.get("paper_id") or inp.get("id") or ""))
        section = str(inp.get("section_id") or inp.get("section") or inp.get("query") or "")
        return [(pid, f"mcp-{tool}", section)] if pid else []
    return []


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


def append(path: str, records: list[dict]) -> None:
    """Append the records as one write under a lock: parallel subagents share the log."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    blob = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records).encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        try:
            import fcntl  # POSIX only

            fcntl.flock(fd, fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        os.write(fd, blob)
    finally:
        os.close(fd)


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 0
    if not isinstance(data, dict) or not (reads := reads_of(data)):
        return 0
    text = served(data.get("tool_response"))
    if not text.strip() or not (path := log_path(str(data.get("cwd") or os.getcwd()))):
        return 0
    heading = text.lstrip().split("\n", 1)[0].strip()[:200] if len(reads) == 1 else ""  # several reads share stdout
    base = {
        "t": round(time.time(), 3),
        "session": data.get("session_id", ""),
        "agent": data.get("agent_type", ""),
        "tool_use_id": data.get("tool_use_id", ""),
        "heading": heading,
        "chars": len(text),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "text": text,
    }
    append(path, [{"paper": pid, "channel": ch, "section": sec, **base} for pid, ch, sec in reads])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # a receipt is a note: a failed log never fails the tool call
        sys.exit(0)
