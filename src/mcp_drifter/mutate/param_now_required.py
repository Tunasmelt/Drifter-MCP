"""param_now_required mutation operator (F-62, v1.5 P4), docs/SPEC.md §3 principle 7.

Structural only: one property a tool lists as optional is appended to that tool's
`required` (a `required` list is created if the schema has none). Nothing else in the
manifest changes. It tests whether an agent starts supplying a parameter that became
mandatory.

Which property:
- `target=(tool, param)` names it (`drifter run --param TOOL.PARAM`), or
- by default the seed picks one from every (tool, optional property) pair, sorted.

What replay does with it (no live call is ever made):
- a call that omits the property violates the served schema and is answered -31003
  (invalid arguments), as the real server would;
- a call that supplies it carries an argument the corpus never recorded. The inverse,
  `{param: ""}` on the log entry, tells replay to drop that key and look the call up
  again: the recorded call is exactly this call without it, so it is an `inverse`
  match (`replay_store.DROP_ON_INVERSE`). Without that, every agent that adapted would
  have missed and been excluded as a replay gap.
"""

from __future__ import annotations

import jsonschema

from mcp_drifter.mutate.description_update import MutationLogEntry
from mcp_drifter.record.schema import ToolDescriptor

OPERATOR = "param_now_required"
REQUIRED_SUFFIX = " (required)"


class ParamNowRequiredError(ValueError):
    """A property that cannot be made required. `cli/run.py` reports it as a ConfigError (exit 4)."""


def _has_external_ref(node: object) -> bool:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and not ref.startswith("#"):
            return True
        return any(_has_external_ref(v) for v in node.values())
    if isinstance(node, list):
        return any(_has_external_ref(v) for v in node)
    return False


def _enforceable(schema: dict) -> bool:
    """Whether replay will actually enforce this schema (`replay_proxy._schema_violation` skips a schema with an external
    `$ref` or one that is itself invalid). Found by audit: making a property required in a schema replay does not
    enforce changes nothing, so the run would silently test nothing."""
    if not isinstance(schema.get("properties"), dict) or _has_external_ref(schema):
        return False
    try:  # also rejects a `required` that is not a list of names
        jsonschema.validators.validator_for(schema).check_schema(schema)
    except jsonschema.SchemaError:
        return False
    return True


def _optional_properties(tool: ToolDescriptor) -> list[str]:
    schema = tool.input_schema if isinstance(tool.input_schema, dict) else {}
    if not _enforceable(schema):
        return []
    required = schema.get("required", [])
    return sorted(p for p in schema["properties"] if p not in required)


def check_required_target(tools: list[ToolDescriptor], target: tuple[str, str]) -> ToolDescriptor:
    """Raises `ParamNowRequiredError` if `target` cannot be made required; returns its tool."""
    tool = next((t for t in tools if t.name == target[0]), None)
    if tool is None:
        raise ParamNowRequiredError(f"no tool named {target[0]!r} in the served manifest")
    schema = tool.input_schema if isinstance(tool.input_schema, dict) else {}
    properties = schema.get("properties")
    if not isinstance(properties, dict) or target[1] not in properties:
        raise ParamNowRequiredError(f"tool {tool.name!r} has no parameter {target[1]!r}")
    if not _enforceable(schema):
        raise ParamNowRequiredError(
            f"replay cannot enforce tool {tool.name!r}'s schema (an external $ref, an invalid schema, or a `required` "
            "that is not a list), so requiring a parameter there would change nothing"
        )
    if target[1] not in _optional_properties(tool):
        raise ParamNowRequiredError(f"{tool.name + '.' + target[1]!r} is already required")
    return tool


def make_param_required(
    tools: list[ToolDescriptor], seed: int, target: tuple[str, str] | None = None
) -> tuple[list[ToolDescriptor], list[MutationLogEntry]]:
    """Returns the manifest with one optional property made required, and the one log entry describing it."""
    if target is None:
        eligible = [(t.name, p) for t in sorted(tools, key=lambda t: t.name) for p in _optional_properties(t)]
        if not eligible:
            raise ParamNowRequiredError("no tool has an optional parameter to make required")
        target = eligible[seed % len(eligible)]
    tool = check_required_target(tools, target)
    tool_name, param = target
    schema = dict(tool.input_schema)
    raw_required = schema.get("required")
    required: list = raw_required if isinstance(raw_required, list) else []
    schema["required"] = [*required, param]
    entry = MutationLogEntry(
        tool_name=tool_name, operator=OPERATOR, before=param, after=param + REQUIRED_SUFFIX,
        inverse={param: ""}, seed=seed, injection_flagged=False,
    )
    return [t.model_copy(update={"input_schema": schema}) if t.name == tool_name else t for t in tools], [entry]
