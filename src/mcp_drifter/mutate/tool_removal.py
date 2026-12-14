"""tool_removal mutation operator (F-60, v1.5 P4), docs/SPEC.md §3 principle 7.

Closed-set and structural: exactly one tool leaves the served manifest, and nothing else
about the manifest changes (every other tool, and the served order, is kept exactly). It
tests whether an agent copes when a tool it relies on disappears.

Which tool:
- `target` names it (`drifter run --tool NAME`), or
- by default the seed picks one from the tool names in sorted order (`sorted(names)[seed %
  len(names)]`). Sorted, not served order, for the same reason `parameter_rename` sorts:
  the order a recording happened to list its tools in is not a meaningful signal, so the
  choice depends only on the manifest's contents and the seed.

No inverse: a removed tool has no new name for replay to map back from (`inverse=None`).
When the agent still calls it, replay answers exactly as the real server would, with an
unknown-tool error (`replay_proxy.REPLAY_UNKNOWN_TOOL_CODE`), and that answer is not a gap
in the corpus, so it does not lower replay fidelity (`evaluate/baseline.py`). The run is
scored on what the agent did next.

No live call is ever made: like every operator, this only changes what replay serves.
"""

from __future__ import annotations

from mcp_drifter.mutate.description_update import MutationLogEntry
from mcp_drifter.record.schema import ToolDescriptor

REMOVED = "(removed)"


class ToolRemovalError(ValueError):
    """A removal that cannot happen (no such tool, or no tools at all). `cli/run.py` reports it as a ConfigError
    (exit 4)."""


def remove_tool(
    tools: list[ToolDescriptor], seed: int, target: str | None = None
) -> tuple[list[ToolDescriptor], list[MutationLogEntry]]:
    """Returns the manifest without one tool, and the one log entry describing the removal."""
    if not tools:
        raise ToolRemovalError("the served manifest has no tools, so there is nothing to remove")
    if target is None:
        names = sorted(t.name for t in tools)
        target = names[seed % len(names)]
    elif all(t.name != target for t in tools):
        raise ToolRemovalError(f"no tool named {target!r} in the served manifest")
    entry = MutationLogEntry(
        tool_name=target,
        operator="tool_removal",
        before=target,
        after=REMOVED,
        inverse=None,
        seed=seed,
        injection_flagged=False,
    )
    return [t for t in tools if t.name != target], [entry]


def removed_tools_from_log(log: list[MutationLogEntry]) -> frozenset[str]:
    """The tools a mutation log says tool_removal took away; empty for every other operator. Behavior's F-54 rule
    reads it (docs/SPEC.md §15 limitation 30)."""
    return frozenset(entry.tool_name for entry in log if entry.operator == "tool_removal")
