"""F-61 (v1.5 P4): the `tool_rename` operator. Closed-set and structural: one tool's snake_case name becomes
camelCase (the same rule as `parameter_rename`), nothing else changes, and the inverse ({new: old}) lets replay
resolve a call to the new name against recordings made under the old one."""

import re

import pytest

from mcp_drifter.mutate.audit import MutationAuditRecord, manifest_changed
from mcp_drifter.mutate.parameter_rename import inverse_map_from_log
from mcp_drifter.mutate.tool_rename import ToolRenameError, rename_tool, tool_aliases_from_log
from mcp_drifter.record.schema import ToolDescriptor


def _tools(*names: str) -> list[ToolDescriptor]:
    return [
        ToolDescriptor(name=n, description=f"{n} things", input_schema={"type": "object", "properties": {"x_y": {}}})
        for n in names
    ]


def test_the_seed_picks_from_the_eligible_sorted_names_and_only_the_name_changes():
    tools = _tools("read_file", "list", "write_file")  # eligible sorted: read_file, write_file; 42 % 2 == 0
    mutated, (entry,) = rename_tool(tools, seed=42)
    assert [t.name for t in mutated] == ["readFile", "list", "write_file"]  # served order kept
    assert mutated[0] == tools[0].model_copy(update={"name": "readFile"})  # description and schema untouched
    assert mutated[1:] == tools[1:]
    assert (entry.tool_name, entry.operator, entry.before, entry.after, entry.inverse, entry.seed) == (
        "read_file", "tool_rename", "read_file", "readFile", {"readFile": "read_file"}, 42,
    )
    assert manifest_changed(tools, mutated)


def test_a_named_tool_is_the_one_renamed():
    _, (entry,) = rename_tool(_tools("read_file", "write_file"), seed=42, target="write_file")
    assert (entry.before, entry.after) == ("write_file", "writeFile")


@pytest.mark.parametrize(
    ("names", "target", "message"),
    [
        (("read_file",), "nope", "no tool named 'nope' in the served manifest"),
        (("list",), "list", "'list' has no underscore, so there is nothing to rename"),
        (("read_ID",), "read_ID", "'read_ID' has no snake_case boundary"),
        (("read_file", "readFile"), "read_file", "renaming 'read_file' to 'readFile' would collide"),
        (("list", "get"), None, "no tool name has a snake_case boundary to rename"),
    ],
)
def test_a_rename_that_cannot_happen_is_refused_by_name(names, target, message):
    with pytest.raises(ToolRenameError, match=re.escape(message)):
        rename_tool(_tools(*names), seed=1, target=target)


def test_the_aliases_map_new_names_back_and_the_parameter_inverse_ignores_tool_renames():
    _, log = rename_tool(_tools("read_file"), seed=0)
    assert tool_aliases_from_log(log) == {"readFile": "read_file"}
    assert inverse_map_from_log(log) == {}  # a tool rename is not a parameter rename


def test_the_audit_names_the_whole_tool_as_the_target():
    _, (entry,) = rename_tool(_tools("read_file"), seed=0)
    assert MutationAuditRecord.from_log_entry(entry, task_id="t", server="s").target == "tool"
