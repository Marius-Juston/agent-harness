"""Write a change to a JSON file into its own text: what a container gained is inserted after its last member and a
changed scalar is replaced, so every other byte (indentation, compact arrays, `\\u` escapes, key order) stays as the
file had it. `dev setup` adds a release's settings entries this way, keeping a project's own layout (#829)."""

import json
import re
from dataclasses import dataclass, field
from typing import Any

WS = " \t\n\r"  # JSON whitespace (RFC 8259)
LEAF = json.JSONDecoder()  # raw_decode: one value and where it ends
LINE_INDENT = re.compile(r"\n([ \t]+)\S")
STRING = re.compile(r'"(?:\\.|[^"\\])*"')


@dataclass
class Node:
    """A value's span in the text; a container's members as (key, or None in an array; where the member starts;
    its value)."""

    start: int
    end: int
    members: list[tuple[str | None, int, "Node"]] = field(default_factory=list)


class Unsupported(ValueError):
    """A change that is neither an addition nor a scalar replacement (a key removed or moved, an array item removed)."""


def _skip(text: str, i: int) -> int:
    """The offset of the first character at or after `i` that is not JSON whitespace."""
    while i < len(text) and text[i] in WS:
        i += 1
    return i


def parse(text: str, i: int = 0) -> Node:
    """The value starting at `i` (after whitespace) with the spans of everything in it. Expects valid JSON."""
    i = _skip(text, i)
    if text[i] not in "{[":  # a string, number, true, false or null
        return Node(i, LEAF.raw_decode(text, i)[1])
    close, node = "}" if text[i] == "{" else "]", Node(i, -1)
    i = _skip(text, i + 1)
    while text[i] != close:
        key, at = None, i
        if close == "}":
            key, i = LEAF.raw_decode(text, i)
            i = _skip(text, _skip(text, i) + 1)  # past the ':'
        sub = parse(text, i)
        node.members.append((key, at, sub))
        i = _skip(text, sub.end)
        i = _skip(text, i + 1) if text[i] == "," else i
    node.end = i + 1
    return node


def _indent(text: str, pos: int) -> str:
    """The whitespace the line holding `pos` starts with."""
    start = text.rfind("\n", 0, pos) + 1
    return text[start : _skip(text, start)].lstrip("\r\n")


@dataclass
class Style:
    unit: str  # one indent level; "" for a file on one line
    ascii: bool  # non-ASCII text written as \\u escapes
    newline: str = "\n"
    comma: str = ", "  # between items on one line
    colon: str = ": "  # between a key and its value on one line

    def dump(self, value: Any, indent: str | None) -> str:
        """`value` as this file writes it: on one line when `indent` is None, else one item per line, its later
        lines starting at `indent`."""
        if indent is None or not self.unit:
            return json.dumps(value, ensure_ascii=self.ascii, separators=(self.comma, self.colon))
        return json.dumps(value, ensure_ascii=self.ascii, indent=self.unit).replace("\n", self.newline + indent)


def style(text: str) -> Style:
    """The file's indent unit (a tab, or its smallest run of spaces; "" on one line), whether it escapes non-ASCII
    text, and the separators it writes on one line (`,` and `:` with a space or without)."""
    indents = LINE_INDENT.findall(text)
    unit = ("\t" if any("\t" in i for i in indents) else " " * min(map(len, indents))) if indents else ""
    bare = STRING.sub('""', text)  # separators outside strings only
    comma = "," if re.search(r",\S", bare) and not re.search(r", ", bare) else ", "
    colon = ":" if re.search(r":\S", bare) and not re.search(r": ", bare) else ": "
    newline = "\r\n" if "\r\n" in text else "\n"
    return Style(unit, text.isascii() and "\\u" in text, newline, comma, colon)


def _line_end(text: str, pos: int) -> str:
    """What follows `pos` on its line."""
    end = text.find("\n", pos)
    return text[pos : len(text) if end < 0 else end].strip()


def _insert(text: str, node: Node, items: list[tuple[str | None, Any]], st: Style) -> tuple[int, int, str]:
    """The edit (start, end, replacement) that adds `items` (key or None, value) after `node`'s last member, in the
    layout its members already have: one per line at their indent, or on one line after the same separator. An
    empty container that ends its line in a multi-line file gets one member per line."""

    def parts(colon: str, indent: str | None) -> list[str]:
        keys = [json.dumps(k, ensure_ascii=st.ascii) + colon if k is not None else "" for k, _ in items]
        return [key + st.dump(v, indent) for key, (_, v) in zip(keys, items, strict=True)]

    if not node.members:
        outer = _indent(text, node.start)
        if st.unit and _line_end(text, node.end) in ("", ","):
            inner = outer + st.unit
            nl = st.newline
            return node.start + 1, node.end - 1, nl + inner + ("," + nl + inner).join(parts(": ", inner)) + nl + outer
        return node.start + 1, node.end - 1, st.comma.join(parts(st.colon, None))
    key, last_at, last = node.members[-1]  # the new members follow the last one, in its layout
    colon = text[LEAF.raw_decode(text, last_at)[1] : last.start] if key is not None else st.colon
    end = last.end
    if "\n" in text[node.start : node.end] and not text[text.rfind("\n", 0, last_at) + 1 : last_at].strip():
        indent = _indent(text, last_at)
        return end, end, "," + st.newline + indent + ("," + st.newline + indent).join(parts(colon, indent))
    gap = text[node.members[-2][2].end : last_at] if len(node.members) > 1 else st.comma  # before the last member
    sep = gap.split(",", 1)[1]
    return end, end, "," + sep + ("," + sep).join(parts(colon, None))


def _differ(a: Any, b: Any) -> bool:
    """As JSON: Python holds False == 0 and 1 == 1.0, which JSON writes differently."""
    return json.dumps(a) != json.dumps(b)


def _edits(old: Any, new: Any, node: Node, text: str, st: Style) -> list[tuple[int, int, str]]:
    if isinstance(old, dict) and isinstance(new, dict):
        if list(new)[: len(old)] != list(old) or len(node.members) != len(old):
            raise Unsupported("a key removed, moved or given twice")
        out = [
            edit
            for key, _, sub in node.members
            if _differ(old[key], new[key])
            for edit in _edits(old[key], new[key], sub, text, st)
        ]
        if added := [(k, new[k]) for k in list(new)[len(old) :]]:
            out.append(_insert(text, node, added, st))
        return out
    if isinstance(old, list) and isinstance(new, list):
        if len(new) < len(old) or len(node.members) != len(old):
            raise Unsupported("an array item removed")
        pairs = zip(old, new, node.members, strict=False)  # new may be longer: its tail is inserted below
        out = [edit for o, n, (_, _, sub) in pairs if _differ(o, n) for edit in _edits(o, n, sub, text, st)]
        return out + ([_insert(text, node, [(None, v) for v in extra], st)] if (extra := new[len(old) :]) else [])
    if isinstance(old, dict | list) or isinstance(new, dict | list):
        raise Unsupported("a value changed type")
    return [(node.start, node.end, json.dumps(new, ensure_ascii=st.ascii))]


def edited(text: str, new: Any) -> str:
    """`text` with `new` written into it: `new` is the parsed text with keys and array items only appended and
    scalars only changed. Raises Unsupported for any other change, and ValueError when the text is nested deeper than
    Python's recursion limit or the result would not parse back to `new` with its keys in the same order."""
    try:
        out = text
        for start, end, insert in sorted(_edits(json.loads(text), new, parse(text), text, style(text)), reverse=True):
            out = out[:start] + insert + out[end:]
        same = json.dumps(json.loads(out)) == json.dumps(new)
    except RecursionError:
        raise ValueError("nested deeper than Python's recursion limit reads") from None
    if not same:
        raise ValueError("the edited text does not parse back to the change")
    return out
