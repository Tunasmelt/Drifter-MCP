"""F-60 (v1.5 P4): the `tool_removal` operator. Closed-set and structural: exactly one tool leaves the served
manifest; nothing else changes; there is no inverse (a removed tool has no new name to map back from)."""

import re

import pytest

from mcp_drifter.mutate.audit import MutationAuditRecord, manifest_changed
from mcp_drifter.mutate.tool_removal import ToolRemovalError, remove_tool
from mcp_drifter.record.schema import ToolDescriptor


def _tools(*names: str) -> list[ToolDescriptor]:
    return [ToolDescriptor(name=n, description=f"{n} things", input_schema={"type": "object"}) for n in names]


def test_the_seed_picks_one_tool_from_the_sorted_names_and_nothing_else_changes():
    tools = _tools("read", "list", "write")  # sorted: list, read, write; 42 % 3 == 0 -> "list"
    mutated, (entry,) = remove_tool(tools, seed=42)
    assert [t.name for t in mutated] == ["read", "write"]  # served order kept
    assert mutated == [tools[0], tools[2]]
    assert (entry.tool_name, entry.operator, entry.before, entry.after, entry.inverse, entry.seed) == (
        "list", "tool_removal", "list", "(removed)", None, 42,
    )
    assert manifest_changed(tools, mutated)


def test_a_different_seed_picks_by_the_same_rule():
    _, (entry,) = remove_tool(_tools("read", "list", "write"), seed=43)  # 43 % 3 == 1 -> "read"
    assert entry.tool_name == "read"


def test_a_named_tool_is_the_one_removed():
    mutated, (entry,) = remove_tool(_tools("read", "list", "write"), seed=42, target="write")
    assert [t.name for t in mutated] == ["read", "list"]
    assert entry.tool_name == "write"


@pytest.mark.parametrize(
    ("tools", "target", "message"),
    [
        (_tools("read"), "nope", "no tool named 'nope' in the served manifest"),
        ([], None, "the served manifest has no tools, so there is nothing to remove"),
    ],
)
def test_a_removal_that_cannot_happen_is_refused_by_name(tools, target, message):
    with pytest.raises(ToolRemovalError, match=re.escape(message)):
        remove_tool(tools, seed=1, target=target)


def test_the_audit_names_the_whole_tool_as_the_target():
    _, (entry,) = remove_tool(_tools("read"), seed=0)
    assert MutationAuditRecord.from_log_entry(entry, task_id="t", server="s").target == "tool"
