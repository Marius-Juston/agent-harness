"""Every claim cite-check parses in the research notes, under devkit/citecheck.py at a git revision and in the working
tree, and what differs (#725): a parser change shows each claim it gains, loses or reads differently.

A claim is (note, line, url) with its kind, quote and locator; paper claims and page claims (#703) are listed apart.
The notes are the working tree's for both sides, so only the parser differs.

Usage: uv run python scripts/citecheck_claims_diff.py [REV] [NOTE ...]
  REV defaults to the merge base with main; NOTE defaults to docs/research/*.md.
"""

import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

from devkit import citecheck

Row = dict[tuple[str, str, int, str, int], tuple[str, str, str]]


def load(rev: str):
    """devkit/citecheck.py as it was at `rev`, imported as a module of its own."""
    src = subprocess.run(["git", "show", f"{rev}:devkit/citecheck.py"], check=True, capture_output=True, text=True)
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(src.stdout)
    spec = importlib.util.spec_from_file_location("citecheck_at_rev", f.name)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot import devkit/citecheck.py at {rev}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    Path(f.name).unlink()
    return module


def dump(cc, notes: list[Path]) -> Row:
    """(paper or page, note, line, url, n) -> (kind, quote, locator) for every claim; n tells apart claims on one
    line citing one url."""
    out: Row = {}
    for p in notes:
        text = p.read_text(encoding="utf-8")
        for pages in (False, True):
            for c in cc.claims(p, text, pages=pages):
                key = ("page" if pages else "paper", p.name, c.line, c.url)
                n = sum(k[:4] == key for k in out)
                out[(*key, n)] = (c.kind() or "plain", c.quote, c.locator)
    return out


def main(argv: list[str]) -> int:
    rev = argv[0] if argv else ""
    if not rev:
        base = subprocess.run(["git", "merge-base", "HEAD", "main"], check=True, capture_output=True, text=True)
        rev = base.stdout.strip()
    notes = [Path(a) for a in argv[1:]] or sorted(
        p for p in Path("docs/research").glob("*.md") if p.name not in ("INDEX.md", "README.md")
    )
    old, new = dump(load(rev), notes), dump(citecheck, notes)
    for what in ("paper", "page"):
        n_old = sum(k[0] == what for k in old)
        n_new = sum(k[0] == what for k in new)
        print(f"{what} claims: {n_old} at {rev[:12]}, {n_new} in the working tree")
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if a == b:
            continue
        where = f"{key[0]} {key[1]}:{key[2]} {key[3]}" + (f" #{key[4] + 1}" if key[4] else "")
        if a is None or b is None:
            kind, quote, loc = a or b or ("", "", "")
            print(f"{'-' if b is None else '+'} {where}: {kind}, quote {quote[:60]!r}, locator {loc!r}")
            continue
        fields = [
            f"{name} {x[:60]!r} -> {y[:60]!r}"
            for name, x, y in zip(("kind", "quote", "locator"), a, b, strict=True)
            if x != y
        ]
        print(f"~ {where}: {'; '.join(fields)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
