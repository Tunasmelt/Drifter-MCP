"""tool_rename mutation operator (F-61, v1.5 P4), docs/SPEC.md §3 principle 7.

Closed-set and structural: one tool's snake_case name becomes camelCase (`read_file` ->
`readFile`), by exactly the rule `parameter_rename` applies to properties. Its description
and schema, every other tool, and the served order are unchanged. It tests whether an
agent follows a tool to its new name.

Which tool:
- `target` names it (`drifter run --tool NAME`), or
- by default the seed picks one from the ELIGIBLE names in sorted order (eligible: the
  name has a snake_case boundary and its camelCase form does not collide with another
  served tool). Sorted for the same reason as the other operators: the recording's order
  is not a meaningful signal.

The inverse is `{new_name: old_name}` (`MutationLogEntry.inverse`), read by
`tool_aliases_from_log`. Two consumers:
- replay (F-12's inverse tier): a call to the new name is looked up again, exactly, under
  the old name the corpus was recorded with, so it is an `inverse` match;
- scoring: the mutated arm's tool path and task assertions are read in the original names,
  so an agent that follows the rename took the same path (otherwise every adapting agent
  would read as a regression). A call to the old name is answered "unknown tool"
  (-31004), which is not a step on the path.

`parameter_rename.inverse_map_from_log` ignores these entries: a tool rename is not a
parameter rename.
"""

from __future__ import annotations

from collections.abc import Sequence

from mcp_drifter.mutate.description_update import MutationLogEntry
from mcp_drifter.mutate.parameter_rename import _snake_to_camel
from mcp_drifter.record.schema import ToolDescriptor

OPERATOR = "tool_rename"


class ToolRenameError(ValueError):
    """A rename that cannot happen. `cli/run.py` reports it as a ConfigError (exit 4)."""


def _new_name(name: str, served: set[str]) -> str:
    new = _snake_to_camel(name)
    if new is None:
        reason = "has no snake_case boundary (an underscore before a lowercase letter or digit)" if "_" in name else "has no underscore"
        raise ToolRenameError(f"{name!r} {reason}, so there is nothing to rename")
    if new in served:
        raise ToolRenameError(f"renaming {name!r} to {new!r} would collide with the served tool {new!r}")
    return new


def rename_tool(
    tools: list[ToolDescriptor], seed: int, target: str | None = None
) -> tuple[list[ToolDescriptor], list[MutationLogEntry]]:
    """Returns the manifest with one tool renamed, and the one log entry describing it."""
    served = {t.name for t in tools}
    if target is None:
        eligible = []
        for name in sorted(served):
            try:
                eligible.append((name, _new_name(name, served)))
            except ToolRenameError:
                continue
        if not eligible:
            raise ToolRenameError("no tool name has a snake_case boundary to rename without a collision")
        old, new = eligible[seed % len(eligible)]
    else:
        if target not in served:
            raise ToolRenameError(f"no tool named {target!r} in the served manifest")
        old, new = target, _new_name(target, served)
    entry = MutationLogEntry(
        tool_name=old, operator=OPERATOR, before=old, after=new, inverse={new: old}, seed=seed, injection_flagged=False,
    )
    return [t.model_copy(update={"name": new}) if t.name == old else t for t in tools], [entry]


def tool_aliases_from_log(entries: Sequence[MutationLogEntry]) -> dict[str, str]:
    """`{new_name: old_name}` for every tool_rename in a mutation log (empty for any other operator)."""
    return {
        new: old for entry in entries if entry.operator == OPERATOR and entry.inverse for new, old in entry.inverse.items()
    }
