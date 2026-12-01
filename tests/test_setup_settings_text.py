"""`dev setup` writes what it adds to .claude/settings.json into the file's own text (devkit/jsontext.py): only the new
entries are inserted, and the project's indentation, compact arrays and \\u escapes stay as they were (#833 review:
a json.dumps rewrite reflowed every project the deny rules reach)."""

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import jsontext, setup

PIN = {"harness-ops@agent-harness": "owner/harness@v2"}
scalars = st.none() | st.booleans() | st.integers(-1000, 1000) | st.text(max_size=5)
values = st.recursive(
    scalars,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3),
    max_leaves=12,
)
LAYOUTS = [
    {"indent": None},
    {"indent": None, "separators": (",", ":")},
    {"indent": 2},
    {"indent": 4},
    {"indent": "\t"},
]


def _grown(draw, value, replaced: list[bool]):
    """`value` with keys and items appended at random depths and, now and then, a scalar replaced."""
    if isinstance(value, dict):
        out = {k: _grown(draw, v, replaced) for k, v in value.items()}
        for key in draw(st.lists(st.text(max_size=4), max_size=2)):
            out.setdefault(key, draw(values))
        return out
    if isinstance(value, list):
        return [_grown(draw, v, replaced) for v in value] + draw(st.lists(values, max_size=2))
    if draw(st.integers(0, 9)) == 0:
        replaced.append(True)
        return draw(scalars)
    return value


def _subsequence(short: str, long: str) -> bool:
    it = iter(long)
    return all(c in it for c in short)


@settings(deadline=None, max_examples=300)
@given(st.dictionaries(st.text(max_size=4), values, max_size=4), st.sampled_from(LAYOUTS), st.booleans(), st.data())
def test_an_addition_is_inserted_into_the_text_and_every_other_byte_is_kept(old, layout, ascii_, data):
    text = json.dumps(old, ensure_ascii=ascii_, **layout) + data.draw(st.sampled_from(["", "\n"]))
    replaced: list[bool] = []
    new = _grown(data.draw, json.loads(text), replaced)
    out = jsontext.edited(text, new)
    assert json.dumps(json.loads(out)) == json.dumps(new)  # the change, keys in order
    if not replaced:
        assert _subsequence(text, out)  # nothing of the file removed or rewritten, only insertions
    if "\n" not in text:
        assert "\n" not in out
    if text.isascii() and "\\u" in text:
        assert out.isascii()
    assert jsontext.edited(out, new) == out


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ({"a": 1, "b": 2}, {"b": 2, "a": 1}),
        ({"a": 1}, {}),
        ({"a": [1, 2]}, {"a": [1]}),
        ({"a": [1]}, {"a": 1}),
        ({"a": {}}, {"a": []}),
        ({"a": []}, {"a": {}}),
    ],
    ids=["reordered", "removed", "item-removed", "array-to-scalar", "object-to-array", "array-to-object"],
)
def test_a_change_other_than_an_addition_or_a_scalar_is_refused(old, new):
    with pytest.raises(jsontext.Unsupported):
        jsontext.edited(json.dumps(old), new)


def test_nesting_deeper_than_python_reads_is_a_value_error_not_a_recursion_error():
    """#833 review: json.loads reads 3000 nested arrays; the span parser recurses in Python and did not."""
    text = "[" * 3000 + "]" * 3000
    with pytest.raises(ValueError, match="nested deeper than Python's recursion limit"):
        jsontext.edited(text, [*json.loads(text), 1])


def test_an_edit_that_does_not_parse_back_to_the_change_is_refused_and_setup_writes_nothing(
    tmp_path, monkeypatch, capsys
):
    """The last guard in jsontext.edited: no input reaches it today, so an inserter that loses the change stands in."""
    monkeypatch.setattr(jsontext, "_edits", lambda *args: [])
    with pytest.raises(ValueError, match="does not parse back to the change"):
        jsontext.edited("{}", {"a": 1})
    (tmp_path / ".claude").mkdir()
    (tmp_path / setup.SETTINGS).write_text("{}")
    assert setup.sync_settings(tmp_path, PIN) == []
    assert (tmp_path / setup.SETTINGS).read_text() == "{}"
    out = capsys.readouterr().out
    assert out == f"FAIL {setup.SETTINGS}: the edited text does not parse back to the change: nothing added\n"


@pytest.mark.parametrize("ref", [{"x": 1}, ["v1"], 2, None])
def test_setup_refuses_a_pinned_marketplace_ref_that_is_not_a_string_and_never_raises(tmp_path, capsys, ref):
    """#833 review, round 2: setup moved an object ref to the pin, jsontext refused the type change, and `dev setup`
    died with a traceback. Claude Code reads a string there; setup now names the place and writes nothing."""
    source = {"repo": "owner/harness", "ref": ref}
    text = json.dumps({"permissions": {"deny": []}, "extraKnownMarketplaces": {"agent-harness": {"source": source}}})
    (tmp_path / ".claude").mkdir()
    (tmp_path / setup.SETTINGS).write_text(text)
    assert setup.sync_settings(tmp_path, PIN) == []
    assert (tmp_path / setup.SETTINGS).read_text() == text
    what = {dict: "an object", list: "an array", int: "a number", type(None): "null"}[type(ref)]
    named = f"extraKnownMarketplaces.agent-harness.source.ref is {what}, not a string: nothing added"
    assert capsys.readouterr().out == f"FAIL {setup.SETTINGS}: {named}\n"


def test_a_scalar_python_holds_equal_but_json_writes_differently_is_still_replaced():
    """Found by the property above: False == 0 in Python, so a `!=` diff skipped the change."""
    assert jsontext.edited('{"a": [false, 1.5]}', {"a": [0, 1.5]}) == '{"a": [0, 1.5]}'


@pytest.mark.parametrize(
    ("text", "new", "out"),
    [
        # an empty array closing the file's last line, with no newline after it: inline, as its line goes on
        ('{\n  "a": 1,\n  "b": []}', {"a": 1, "b": ["x"]}, '{\n  "a": 1,\n  "b": ["x"]}'),
        # a wrapped array whose last item shares its line: the new item follows on that line
        ('{\n  "d": ["a",\n    "b", "c"]\n}', {"d": ["a", "b", "c", "e"]}, '{\n  "d": ["a",\n    "b", "c", "e"]\n}'),
        # an object on one line in a multi-line file gains an object member on that line
        (
            '{\n  "hooks": {"Stop": []}\n}',
            {"hooks": {"Stop": [], "SessionStart": [{"m": 1}]}},
            '{\n  "hooks": {"Stop": [], "SessionStart": [{"m": 1}]}\n}',
        ),
        # mixed separators: the spaced ones win
        ('{"a":[1,2], "b": []}', {"a": [1, 2], "b": [3, 4]}, '{"a":[1,2], "b": [3, 4]}'),
        # a new key takes the separators of the member it follows
        ('{"a": 1, "b":2}', {"a": 1, "b": 2, "c": 3}, '{"a": 1, "b":2, "c":3}'),
        # non-ASCII written as the file writes it: raw beside a raw character, escaped only in an all-escaped file
        (
            '{"e": "é", "f": "\\u00e9", "g": []}',
            {"e": "é", "f": "é", "g": ["ü"]},
            '{"e": "é", "f": "\\u00e9", "g": ["ü"]}',
        ),
        ('{"g": []}', {"g": ["ü"]}, '{"g": ["ü"]}'),
        ('{"f": "\\u00e9", "g": []}', {"f": "é", "g": ["ü"]}, '{"f": "\\u00e9", "g": ["\\u00fc"]}'),
    ],
    ids=[
        "empty-last-line",
        "wrapped-array",
        "inline-object",
        "mixed-separators",
        "last-members-colon",
        "raw",
        "plain-ascii",
        "escaped",
    ],
)
def test_an_insertion_follows_the_layout_around_it(text, new, out):
    assert jsontext.edited(text, new) == out


def test_setup_keeps_a_compact_file_compact_and_its_escapes(tmp_path, capsys):
    """The reviewer's probe: a compact array and a \\u escape survive; only the deny rules are inserted."""
    (tmp_path / ".claude").mkdir()
    text = '{"a":[1,2],"n":"\\u00e9t\\u00e9","permissions":{"deny":[]}}'
    (tmp_path / setup.SETTINGS).write_text(text)
    assert len(setup.sync_settings(tmp_path, PIN)) == len(setup.SETTINGS_DENY)
    rules = ",".join(json.dumps(rule) for rule in setup.SETTINGS_DENY)
    assert (tmp_path / setup.SETTINGS).read_text() == text.replace('"deny":[]', f'"deny":[{rules}]')
    assert "ok   .claude/settings.json: permissions.deny: added" in capsys.readouterr().out


def test_setup_inserts_one_rule_per_line_at_the_files_indent_and_keeps_crlf_and_the_rest(tmp_path):
    """A pre-v0.1.3 project with four-space indent, Windows line ends and a hook group on one line."""
    lines = [
        "{",
        '    "hooks": {"Stop": [{"hooks": []}]},',
        '    "permissions": {',
        '        "deny": [',
        '            "Read(./.env)", "Read(./.env.*)",',
        '            "Bash(git push origin main*)"',
        "        ]",
        "    }",
        "}",
        "",
    ]
    (tmp_path / ".claude").mkdir()
    (tmp_path / setup.SETTINGS).write_bytes("\r\n".join(lines).encode())
    skip = [rule for rule in setup.SETTINGS_DENY if "api-keys" not in rule and "--force" not in rule]
    assert setup.sync_settings(tmp_path, PIN, skip) == [
        "permissions.deny: added Read(~/.config/api-keys.env)",
        "permissions.deny: added Bash(git push --force*)",
    ]
    lines[6:6] = ['            "Read(~/.config/api-keys.env)",', '            "Bash(git push --force*)"']
    lines[5] += ","
    assert (tmp_path / setup.SETTINGS).read_bytes().decode() == "\r\n".join(lines)


def test_setup_adds_the_hook_entry_as_its_own_block_after_the_projects_hooks(tmp_path):
    """In a file Claude Code wrote (two-space JSON), the inserted entry reads as if Claude Code had written it."""
    (tmp_path / ".claude/hooks").mkdir(parents=True)
    (tmp_path / setup.PLUGIN_CHECK).write_text("")
    own = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": []}]}, "permissions": {"deny": [*setup.SETTINGS_DENY]}}
    (tmp_path / setup.SETTINGS).write_text(json.dumps(own, indent=2) + "\n")
    assert setup.sync_settings(tmp_path, PIN) == [f"hooks.SessionStart: added the {setup.PLUGIN_CHECK} entry"]
    own["hooks"]["SessionStart"] = [setup.PLUGIN_CHECK_ENTRY]
    assert (tmp_path / setup.SETTINGS).read_text() == json.dumps(own, indent=2) + "\n"


pinned_source = st.fixed_dictionaries({"repo": st.just("owner/harness"), "ref": values})
markets = st.dictionaries(
    st.sampled_from(["agent-harness", "other"]), values | st.fixed_dictionaries({"source": values | pinned_source})
)


@settings(deadline=None, max_examples=300)
@given(
    st.fixed_dictionaries(
        {},
        optional={
            "hooks": values | st.dictionaries(st.sampled_from(["SessionStart", "Stop"]), values, max_size=2),
            "permissions": values | st.fixed_dictionaries({}, optional={"deny": values, "allow": values}),
            "extraKnownMarketplaces": values | markets,
            "x": values,
        },
    ),
    st.sampled_from(LAYOUTS),
    st.booleans(),
)
def test_setup_never_raises_on_any_settings_and_a_file_it_writes_needs_nothing_more(
    tmp_path_factory, data, layout, script
):
    """#833 review: setup either names the file (nothing written) or writes it; a written file then holds every
    template deny rule and needs no further change."""
    base = tmp_path_factory.mktemp("p")
    (base / ".claude/hooks").mkdir(parents=True)
    if script:
        (base / setup.PLUGIN_CHECK).write_text("")
    text = json.dumps(data, **layout)
    (base / setup.SETTINGS).write_text(text)
    if not setup.sync_settings(base, PIN):
        assert (base / setup.SETTINGS).read_text() == text
        return
    assert setup.settings_changes(base, PIN)[1] == []
    deny = json.loads((base / setup.SETTINGS).read_text())["permissions"]["deny"]  # entries may be unhashable
    assert all(rule in deny for rule in setup.SETTINGS_DENY)
