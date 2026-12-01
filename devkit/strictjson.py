"""JSON that refuses an object key given twice. RFC 8259 leaves a repeated name to the parser, and Claude Code's
JSON.parse keeps the last one, so a text merge that writes a second top-level "hooks" drops the first without a
word (#816). The gate's settings check and `dev doctor` read settings and MCP files through `loads`."""

import json
from typing import Any


class _Pairs(list):
    """An object as parsed, its (key, value) pairs in order: told apart from a JSON array by its type."""


def duplicate_keys(text: str) -> list[str]:
    """The path of each key some object in `text` repeats (`a[0].b`), once each, in document order."""
    found: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, _Pairs):
            seen: set[str] = set()
            for key, value in node:
                where = f"{path}.{key}" if path else key
                if key in seen and where not in found:
                    found.append(where)
                seen.add(key)
                walk(value, where)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")

    walk(json.loads(text, object_pairs_hook=_Pairs), "")
    return found


def loads(text: str) -> Any:
    """`json.loads`, raising ValueError when an object repeats a key (json.JSONDecodeError, its subclass, as ever)."""
    if repeated := duplicate_keys(text):
        raise ValueError(
            f"duplicate key {', '.join(repeated)}: JSON keeps only the last, dropping the other; merge them into one"
        )
    return json.loads(text)
