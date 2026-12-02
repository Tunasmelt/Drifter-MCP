"""Tests for the parameter_rename mutation operator (F-40), docs/SPEC.md
§7/§10 — the third Level 0/1 operator, built alongside F-12 (inverse-
mutation key resolution) specifically to give it a real inverse to
resolve against.
"""

import re

import pytest

from mcp_drifter.record.schema import ToolDescriptor
from mcp_drifter.mutate.parameter_rename import (
    ParameterRenameError,
    camel_to_snake,
    inverse_map_from_log,
    rename_tool_parameters,
)


def _tool(name: str, properties: dict, required: list[str] | None = None) -> ToolDescriptor:
    schema = {"type": "object", "properties": properties}
    if required is not None:
        schema["required"] = required
    return ToolDescriptor(name=name, description="d", input_schema=schema)


# --- the core rename transformation ------------------------------------


def test_a_snake_case_property_is_renamed_to_camel_case():
    tool = _tool("get_customer", {"customer_id": {"type": "string"}})
    mutated, log = rename_tool_parameters([tool], seed=1)

    assert mutated[0].input_schema["properties"] == {"customerId": {"type": "string"}}
    assert log[0].before == "customer_id"
    assert log[0].after == "customerId"


def test_required_list_is_updated_in_lockstep_with_the_rename():
    tool = _tool("get_customer", {"customer_id": {"type": "string"}}, required=["customer_id"])
    mutated, _log = rename_tool_parameters([tool], seed=1)

    assert mutated[0].input_schema["required"] == ["customerId"]


def test_tool_name_and_description_and_other_properties_are_never_touched():
    tool = _tool(
        "get_customer",
        {"customer_id": {"type": "string"}, "verbose": {"type": "boolean"}},
    )
    mutated, _log = rename_tool_parameters([tool], seed=1)

    assert mutated[0].name == "get_customer"
    assert mutated[0].description == "d"
    # alphabetically "customer_id" < "verbose" -- only the first eligible one renamed
    assert mutated[0].input_schema["properties"]["verbose"] == {"type": "boolean"}


def test_only_one_property_is_renamed_even_when_several_are_eligible():
    tool = _tool("multi", {"a_b": {"type": "string"}, "c_d": {"type": "string"}})
    mutated, log = rename_tool_parameters([tool], seed=1)

    props = mutated[0].input_schema["properties"]
    assert "aB" in props and "a_b" not in props
    assert "c_d" in props  # untouched -- alphabetically second, not chosen
    assert log[0].before == "a_b"


def test_a_tool_with_no_properties_is_left_untouched():
    tool = _tool("get_status", {})
    mutated, log = rename_tool_parameters([tool], seed=1)

    assert mutated[0] == tool
    assert log[0].before is None
    assert log[0].after == "(no eligible parameter)"
    assert log[0].inverse is None


def test_a_tool_whose_only_property_is_already_single_word_is_left_untouched():
    tool = _tool("search", {"query": {"type": "string"}})
    mutated, log = rename_tool_parameters([tool], seed=1)

    assert mutated[0].input_schema["properties"] == {"query": {"type": "string"}}
    assert log[0].inverse is None


def test_a_camel_case_collision_with_an_existing_sibling_property_is_skipped():
    """"a_b" would naively rename to "aB", but "aB" already exists as a
    sibling property -- renaming would silently merge two distinct
    parameters into one. Must skip to the next eligible candidate, not
    produce a colliding schema."""
    tool = _tool("collide", {"a_b": {"type": "string"}, "aB": {"type": "integer"}, "c_d": {"type": "string"}})
    mutated, log = rename_tool_parameters([tool], seed=1)

    props = mutated[0].input_schema["properties"]
    assert props["aB"] == {"type": "integer"}  # untouched, not overwritten
    assert "c_d" not in props
    assert "cD" in props
    assert log[0].before == "c_d"


def test_rename_is_deterministic_given_the_same_input_independent_of_seed():
    """Unlike description_update/tool_addition, seed selects nothing here
    -- there's only one deterministic candidate once eligibility is
    decided. Confirmed directly rather than just asserted in the
    docstring."""
    tool = _tool("get_customer", {"customer_id": {"type": "string"}})
    mutated_a, _ = rename_tool_parameters([tool], seed=1)
    mutated_b, _ = rename_tool_parameters([tool], seed=999)

    assert mutated_a[0].input_schema == mutated_b[0].input_schema


# --- the inverse mapping, F-12's actual consumer ------------------------


def test_inverse_is_the_new_to_old_mapping_for_a_renamed_property():
    tool = _tool("get_customer", {"customer_id": {"type": "string"}})
    _mutated, log = rename_tool_parameters([tool], seed=1)

    assert log[0].inverse == {"customerId": "customer_id"}


def test_inverse_map_from_log_extracts_per_tool_mappings():
    tools = [
        _tool("get_customer", {"customer_id": {"type": "string"}}),
        _tool("search", {"query": {"type": "string"}}),  # nothing eligible
    ]
    _mutated, log = rename_tool_parameters(tools, seed=1)

    assert inverse_map_from_log(log) == {"get_customer": {"customerId": "customer_id"}}


def test_inverse_map_from_log_is_generic_across_operators_with_no_inverse():
    """description_update/tool_addition's own MutationLogEntry.inverse is
    always None -- inverse_map_from_log must not choke on or misreport
    those, since cli/run.py calls it unconditionally regardless of which
    operator produced the log."""
    from mcp_drifter.mutate.description_update import MutationLogEntry

    log = [
        MutationLogEntry(
            tool_name="t", operator="description_update", before="a", after="b",
            inverse=None, seed=1, injection_flagged=False,
        )
    ]
    assert inverse_map_from_log(log) == {}


def test_camel_to_snake_round_trips_the_simple_case():
    assert camel_to_snake("customerId") == "customer_id"


# --- F-59 (v1.5 P4): `--param TOOL.PARAM` names the property to rename ------------------------------------------------


def test_a_named_property_is_the_one_renamed_and_only_its_tool_is_logged():
    tools = [
        _tool("get_order", {"order_id": {"type": "string"}, "audit_note": {"type": "string"}}, required=["order_id"]),
        _tool("find_order", {"customer_name": {"type": "string"}}),
    ]
    mutated, log = rename_tool_parameters(tools, seed=42, target=("get_order", "order_id"))
    assert mutated[0].input_schema == {
        "type": "object",
        "properties": {"audit_note": {"type": "string"}, "orderId": {"type": "string"}},
        "required": ["orderId"],
    }
    assert mutated[1] == tools[1]  # the other tool is untouched, not given the default rename
    assert [(e.tool_name, e.before, e.after, e.inverse) for e in log] == [
        ("get_order", "order_id", "orderId", {"orderId": "order_id"})
    ]


@pytest.mark.parametrize(
    ("target", "message"),
    [
        (("nope", "order_id"), "no tool named 'nope' in the served manifest"),
        (("get_order", "missing"), "tool 'get_order' has no parameter 'missing'"),
        (("get_order", "note"), "'get_order.note' has no underscore, so there is nothing to rename"),
        (("get_order", "order_ref"), "renaming 'get_order.order_ref' to 'orderRef' would collide"),
    ],
)
def test_a_named_property_that_cannot_be_renamed_is_refused_by_name(target, message):
    tools = [_tool("get_order", {"order_id": {}, "note": {}, "order_ref": {}, "orderRef": {}})]
    with pytest.raises(ParameterRenameError, match=re.escape(message)):
        rename_tool_parameters(tools, seed=42, target=target)


def test_without_a_named_property_the_output_is_exactly_the_default():
    tools = [_tool("a", {"x_y": {}, "b_c": {}}), _tool("b", {"plain": {}})]
    assert rename_tool_parameters(tools, seed=7, target=None) == rename_tool_parameters(tools, seed=7)
    _, log = rename_tool_parameters(tools, seed=7)
    assert [(e.tool_name, e.before, e.after) for e in log] == [("a", "b_c", "bC"), ("b", None, "(no eligible parameter)")]


@pytest.mark.parametrize("param", ["order_ID", "order_"])
def test_an_underscore_without_a_snake_case_boundary_is_refused_with_the_true_reason(param):
    """Found by audit: these have an underscore, so "has no underscore" was a false reason."""
    with pytest.raises(ParameterRenameError, match=re.escape(f"'t.{param}' has no snake_case boundary")):
        rename_tool_parameters([_tool("t", {param: {}})], seed=1, target=("t", param))


def test_a_targeted_rename_orders_properties_exactly_as_the_default_does():
    """Found by audit: the served schema's key order must not depend on whether --param chose the property."""
    tools = [_tool("t", {"a_b": {}, "z": {}})]
    targeted, _ = rename_tool_parameters(tools, seed=1, target=("t", "a_b"))
    default, _ = rename_tool_parameters(tools, seed=1)
    assert list(targeted[0].input_schema["properties"]) == list(default[0].input_schema["properties"]) == ["z", "aB"]
