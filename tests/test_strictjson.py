"""A JSON object key given twice: RFC 8259 leaves it to the parser, and JSON.parse keeps the last (#816)."""

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import strictjson

values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3),
    max_leaves=12,
)


def test_a_second_top_level_hooks_key_is_named():
    text = '{"hooks": {"PreToolUse": []}, "model": "x", "hooks": {"SessionStart": []}}'
    assert strictjson.duplicate_keys(text) == ["hooks"]
    with pytest.raises(ValueError, match="duplicate key hooks"):
        strictjson.loads(text)


def test_a_nested_repeat_is_named_with_its_path_and_a_key_given_three_times_once():
    text = '{"a": [{"b": {"c": 1, "c": 2, "c": 3}}], "d": {"c": 1}}'
    assert strictjson.duplicate_keys(text) == ["a[0].b.c"]


def test_the_same_key_in_two_objects_is_no_repeat():
    assert strictjson.duplicate_keys('{"a": {"x": 1}, "b": {"x": 1}, "c": [{"x": 1}, {"x": 2}]}') == []


def test_invalid_json_raises_the_decoder_error():
    with pytest.raises(json.JSONDecodeError):
        strictjson.loads('{\n<<<<<<< before updating\n"a": 1\n}')


@settings(deadline=None)
@given(values)
def test_any_serialised_value_loads_back_unchanged(value):
    assert strictjson.loads(json.dumps(value)) == value


@settings(deadline=None)
@given(st.dictionaries(st.text(max_size=4), values, min_size=1, max_size=4), st.data())
def test_repeating_any_key_of_any_object_is_found(obj, data):
    key = data.draw(st.sampled_from(sorted(obj)))
    body = json.dumps(obj)[1:-1]
    text = "{" + body + ", " + json.dumps(key) + ": null}"
    assert strictjson.duplicate_keys(text) == [key]
    assert strictjson.duplicate_keys(json.dumps({"outer": [json.loads(text)]})) == []  # loads already kept one
    nested = '{"outer": [' + text + "]}"
    assert strictjson.duplicate_keys(nested) == [f"outer[0].{key}"]
