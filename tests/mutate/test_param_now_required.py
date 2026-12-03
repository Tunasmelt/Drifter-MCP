"""F-62 (v1.5 P4): the `param_now_required` operator. Structural only: one optional property is added to its tool's
`required`, and nothing else in the manifest changes. Its inverse is "the recorded call lacked it": `{param: ""}`,
which replay reads as "drop this key and look again"."""

import re

import pytest

from mcp_drifter.mutate.audit import MutationAuditRecord, manifest_changed
from mcp_drifter.mutate.param_now_required import ParamNowRequiredError, make_param_required
from mcp_drifter.mutate.parameter_rename import inverse_map_from_log
from mcp_drifter.record.schema import ToolDescriptor


def _tool(name: str, properties: list[str], required: list[str] | None) -> ToolDescriptor:
    schema: dict = {"type": "object", "properties": {p: {"type": "integer"} for p in properties}}
    if required is not None:
        schema["required"] = required
    return ToolDescriptor(name=name, description="d", input_schema=schema)


def test_the_seed_picks_one_optional_property_and_only_required_changes():
    tools = [_tool("read", ["path", "head", "tail"], ["path"]), _tool("list", ["path"], ["path"])]
    # eligible, sorted: (read, head), (read, tail); 43 % 2 == 1 -> (read, tail)
    mutated, (entry,) = make_param_required(tools, seed=43)
    assert mutated[0].input_schema == {
        "type": "object",
        "properties": {"path": {"type": "integer"}, "head": {"type": "integer"}, "tail": {"type": "integer"}},
        "required": ["path", "tail"],
    }
    assert mutated[0].model_copy(update={"input_schema": tools[0].input_schema}) == tools[0]
    assert mutated[1] == tools[1]
    assert (entry.tool_name, entry.operator, entry.before, entry.after, entry.inverse, entry.seed) == (
        "read", "param_now_required", "tail", "tail (required)", {"tail": ""}, 43,
    )
    assert manifest_changed(tools, mutated)


def test_a_schema_with_no_required_list_gets_one():
    mutated, _ = make_param_required([_tool("t", ["a"], None)], seed=0)
    assert mutated[0].input_schema["required"] == ["a"]


def test_a_named_property_is_the_one_made_required():
    _, (entry,) = make_param_required([_tool("read", ["path", "head", "tail"], ["path"])], seed=0, target=("read", "head"))
    assert (entry.tool_name, entry.before) == ("read", "head")


@pytest.mark.parametrize(
    ("target", "message"),
    [
        (("nope", "head"), "no tool named 'nope' in the served manifest"),
        (("read", "missing"), "tool 'read' has no parameter 'missing'"),
        (("read", "path"), "'read.path' is already required"),
    ],
)
def test_a_property_that_cannot_be_made_required_is_refused_by_name(target, message):
    with pytest.raises(ParamNowRequiredError, match=re.escape(message)):
        make_param_required([_tool("read", ["path", "head"], ["path"])], seed=0, target=target)


def test_a_manifest_with_no_optional_property_is_refused():
    with pytest.raises(ParamNowRequiredError, match=re.escape("no tool has an optional parameter to make required")):
        make_param_required([_tool("read", ["path"], ["path"])], seed=0)


def test_the_inverse_reaches_replay_as_a_drop_and_the_audit_names_the_parameter():
    _, log = make_param_required([_tool("read", ["path", "head"], ["path"])], seed=0)
    assert inverse_map_from_log(log) == {"read": {"head": ""}}
    assert MutationAuditRecord.from_log_entry(log[0], task_id="t", server="s").target == "parameter:head"


@pytest.mark.parametrize(
    ("schema", "why"),
    [
        ({"type": "object", "properties": {"a": {"$ref": "https://example.com/s.json"}}}, "external $ref"),
        ({"type": "object", "properties": {"a": {"type": "nope"}}}, "invalid schema"),
        ({"type": "object", "properties": {"a": {}}, "required": "a"}, "required is not a list"),
    ],
)
def test_a_tool_whose_schema_replay_cannot_enforce_is_not_eligible_and_is_refused_by_name(schema, why):
    """Found by audit: replay skips enforcing such a schema, so an omitting call would hit, never -31003: the
    mutation would silently test nothing."""
    tool = ToolDescriptor(name="t", description="d", input_schema=schema)
    with pytest.raises(ParamNowRequiredError, match=re.escape("no tool has an optional parameter to make required")):
        make_param_required([tool], seed=0)
    with pytest.raises(ParamNowRequiredError, match=re.escape("replay cannot enforce tool 't''s schema")):
        make_param_required([tool], seed=0, target=("t", "a"))
