"""F-63 (v1.5 P4): the `type_or_enum_change` operator. A closed set of structural transforms on one property, no free
text (principle 7); each has an exact before/after test here (FEATURES F-63's done-criterion)."""

import re

import pytest

from mcp_drifter.mutate.audit import MutationAuditRecord, manifest_changed
from mcp_drifter.mutate.parameter_rename import inverse_map_from_log
from mcp_drifter.mutate.type_or_enum_change import TRANSFORMS, TypeOrEnumChangeError, change_type_or_enum
from mcp_drifter.record.schema import ToolDescriptor
from mcp_drifter.replay.replay_store import UNWRAP_ON_INVERSE


def _tool(name: str, properties: dict, required: list[str] | None = None) -> ToolDescriptor:
    schema: dict = {"type": "object", "properties": properties}
    if required is not None:
        schema["required"] = required
    return ToolDescriptor(name=name, description="d", input_schema=schema)


def test_the_closed_set_is_exactly_three_transforms():
    assert TRANSFORMS == ("enum_drop_last", "number_to_integer", "string_to_array")


def test_enum_drop_last_removes_only_the_last_value():
    tools = [_tool("ls", {"sortBy": {"type": "string", "enum": ["name", "size"], "default": "name"}})]
    mutated, (entry,) = change_type_or_enum(tools, seed=0, target=("ls", "sortBy"))
    assert mutated[0].input_schema["properties"]["sortBy"] == {"type": "string", "enum": ["name"], "default": "name"}
    assert (entry.tool_name, entry.before, entry.after, entry.inverse) == ("ls", "sortBy", "sortBy: enum_drop_last", None)


def test_number_to_integer_changes_only_the_type():
    tools = [_tool("read", {"head": {"type": "number", "description": "first N lines"}})]
    mutated, (entry,) = change_type_or_enum(tools, seed=0, target=("read", "head"))
    assert mutated[0].input_schema["properties"]["head"] == {"type": "integer", "description": "first N lines"}
    assert (entry.after, entry.inverse) == ("head: number_to_integer", None)


def test_string_to_array_wraps_the_type_and_unwraps_on_the_inverse():
    # a string's `default` would no longer fit an array, so it goes; everything else about the property stays
    tools = [_tool("ls", {"path": {"type": "string", "description": "dir", "default": "."}}, required=["path"])]
    mutated, (entry,) = change_type_or_enum(tools, seed=0, target=("ls", "path"))
    assert mutated[0].input_schema == {
        "type": "object",
        "properties": {"path": {"type": "array", "items": {"type": "string"}, "description": "dir"}},
        "required": ["path"],
    }
    assert (entry.after, entry.inverse) == ("path: string_to_array", {"path": UNWRAP_ON_INVERSE})
    assert inverse_map_from_log([entry]) == {"ls": {"path": UNWRAP_ON_INVERSE}}


def test_the_first_applicable_transform_in_the_closed_order_is_used_for_a_named_property():
    tools = [_tool("t", {"mode": {"type": "string", "enum": ["a", "b"]}})]  # both enum_drop_last and string_to_array apply
    _, (entry,) = change_type_or_enum(tools, seed=0, target=("t", "mode"))
    assert entry.after == "mode: enum_drop_last"


def test_the_seed_picks_from_the_sorted_eligible_triples_and_nothing_else_changes():
    tools = [
        _tool("b", {"x": {"type": "number"}}),
        _tool("a", {"y": {"type": "boolean"}, "z": {"type": "string"}}),
    ]
    # eligible, sorted: (a, z, string_to_array), (b, x, number_to_integer); 1 % 2 == 1
    mutated, (entry,) = change_type_or_enum(tools, seed=1)
    assert (entry.tool_name, entry.after) == ("b", "x: number_to_integer")
    assert mutated[1] == tools[1]
    assert manifest_changed(tools, mutated)


@pytest.mark.parametrize(
    ("properties", "target", "message"),
    [
        ({"x": {"type": "string"}}, ("nope", "x"), "no tool named 'nope' in the served manifest"),
        ({"x": {"type": "string"}}, ("t", "missing"), "tool 't' has no parameter 'missing'"),
        ({"x": {"type": "boolean"}}, ("t", "x"), "no transform in the closed set applies to 't.x'"),
        ({"x": {"type": "integer", "enum": [1]}}, ("t", "x"), "no transform in the closed set applies to 't.x'"),
    ],
)
def test_a_property_no_transform_applies_to_is_refused_by_name(properties, target, message):
    tools = [_tool("t", properties)]
    with pytest.raises(TypeOrEnumChangeError, match=re.escape(message)):
        change_type_or_enum(tools, seed=0, target=target)


def test_a_manifest_nothing_applies_to_is_refused():
    with pytest.raises(TypeOrEnumChangeError, match=re.escape("no parameter in the served manifest has a transform")):
        change_type_or_enum([_tool("t", {"x": {"type": "boolean"}})], seed=0)


def test_the_audit_names_the_parameter():
    _, (entry,) = change_type_or_enum([_tool("t", {"x": {"type": "number"}})], seed=0)
    assert MutationAuditRecord.from_log_entry(entry, task_id="t", server="s").target == "parameter:x"


# --- fixed after the fresh-eyes audit -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "prop",
    [
        {"type": "string", "const": "x"},
        {"type": "string", "oneOf": [{"const": "a"}, {"const": "b"}]},
        {"type": "string", "anyOf": [{"minLength": 1}]},
        {"type": "string", "not": {"const": ""}},
    ],
)
def test_a_string_with_a_combinator_or_const_is_not_turned_into_an_array(prop):
    """Found by audit: the const/combinator stayed on the array, so no call could satisfy it, adapting ones included."""
    with pytest.raises(TypeOrEnumChangeError, match=re.escape("no transform in the closed set applies to 't.x'")):
        change_type_or_enum([_tool("t", {"x": prop})], seed=0, target=("t", "x"))


def test_string_to_array_moves_the_string_constraints_into_items():
    """Found by audit: left on the array, JSON Schema ignores them, so an invalid element missed instead of -31003."""
    prop = {"type": "string", "pattern": "^a", "minLength": 3, "maxLength": 9, "format": "uri", "description": "d"}
    mutated, _ = change_type_or_enum([_tool("t", {"x": prop})], seed=0, target=("t", "x"))
    assert mutated[0].input_schema["properties"]["x"] == {
        "type": "array",
        "items": {"type": "string", "pattern": "^a", "minLength": 3, "maxLength": 9, "format": "uri"},
        "description": "d",
    }


@pytest.mark.parametrize(
    ("transform", "prop"),
    [
        ("enum_drop_last", {"type": "string", "enum": ["a", "b"], "default": "b"}),  # would drop the default
        ("number_to_integer", {"type": "number", "default": 0.5}),  # would leave a fractional default
        ("number_to_integer", {"type": "number", "enum": [1.5, 2]}),  # ... or fractional enum values
    ],
)
def test_a_transform_that_would_contradict_the_schema_does_not_apply(transform, prop):
    from mcp_drifter.mutate.type_or_enum_change import _applies

    assert _applies(transform, prop) is False


@pytest.mark.parametrize(
    ("prop", "recorded", "bites"),
    [
        ({"type": "string", "enum": ["name", "size"]}, ["name"], False),  # the dropped value was never sent
        ({"type": "string", "enum": ["name", "size"]}, ["name", "size"], True),
        ({"type": "number"}, [1, 2.0], False),  # integral values still validate as integer
        ({"type": "number"}, [1, 2.5], True),
        ({"type": "string"}, ["/tmp"], True),  # every bare string is now the wrong type
        ({"type": "string"}, [], False),  # never sent
    ],
)
def test_whether_a_change_bites_is_whether_some_recorded_value_is_now_rejected(prop, recorded, bites):
    """Found by audit: the no-op warning asked only whether the parameter was ever sent."""
    from mcp_drifter.mutate.type_or_enum_change import change_bites

    mutated, _ = change_type_or_enum([_tool("t", {"x": prop})], seed=0, target=("t", "x"))
    assert change_bites(mutated[0].input_schema["properties"]["x"], recorded) is bites
