"""type_or_enum_change mutation operator (F-63, v1.5 P4), docs/SPEC.md §3 principle 7.

A closed set of structural transforms on one property's schema, no free text:

- `enum_drop_last`: a property's `enum` loses its last value (needs at least two). A call
  that still sends the dropped value is answered -31003; the others hit exactly. No inverse.
- `number_to_integer`: a `number` property becomes `integer`. An integral value still hits
  exactly; a fractional one is answered -31003. No inverse (a fraction cannot be recovered).
- `string_to_array`: a `string` property becomes an array of strings (the "path becomes
  paths" kind of drift). A call that still sends a bare string is answered -31003. A call that
  sends a one-element array is unwrapped to the recorded string and looked up again
  (`replay_store.UNWRAP_ON_INVERSE`), an `inverse` match.

Which property: `target=(tool, param)` names it (`drifter run --param TOOL.PARAM`), and the
first transform in the order above that applies is used; by default the seed picks from every
eligible (tool, property, transform) triple, sorted. A schema replay does not enforce is never
eligible (`mutate._schema.enforceable`). Every other part of the manifest is unchanged.

Behavior cannot see an agent that keeps the old type or value (its rejected call is still a
step on its path): SPEC §15 limitation 29, and the report labels Behavior experimental.
"""

from __future__ import annotations

from mcp_drifter.mutate._schema import enforceable
from mcp_drifter.mutate.description_update import MutationLogEntry
from mcp_drifter.record.schema import ToolDescriptor
from mcp_drifter.replay.replay_store import UNWRAP_ON_INVERSE

OPERATOR = "type_or_enum_change"
TRANSFORMS = ("enum_drop_last", "number_to_integer", "string_to_array")


class TypeOrEnumChangeError(ValueError):
    """A property no transform applies to. `cli/run.py` reports it as a ConfigError (exit 4)."""


def _applies(transform: str, prop: object) -> bool:
    if not isinstance(prop, dict):
        return False
    if transform == "enum_drop_last":
        return isinstance(prop.get("enum"), list) and len(prop["enum"]) >= 2
    if transform == "number_to_integer":
        return prop.get("type") == "number"
    return prop.get("type") == "string"  # string_to_array


def _transformed(transform: str, prop: dict) -> dict:
    if transform == "enum_drop_last":
        return {**prop, "enum": prop["enum"][:-1]}
    if transform == "number_to_integer":
        return {**prop, "type": "integer"}
    changed = {k: v for k, v in prop.items() if k not in ("enum", "default")}  # a string's enum/default no longer fit
    return {**changed, "type": "array", "items": {"type": "string"}}


def _properties(tool: ToolDescriptor) -> dict:
    schema = tool.input_schema if isinstance(tool.input_schema, dict) else {}
    return schema["properties"] if enforceable(schema) else {}


def first_transform(tools: list[ToolDescriptor], target: tuple[str, str]) -> str:
    """The transform `target` would get, or `TypeOrEnumChangeError` naming why there is none."""
    tool = next((t for t in tools if t.name == target[0]), None)
    if tool is None:
        raise TypeOrEnumChangeError(f"no tool named {target[0]!r} in the served manifest")
    schema = tool.input_schema if isinstance(tool.input_schema, dict) else {}
    if not isinstance(schema.get("properties"), dict) or target[1] not in schema["properties"]:
        raise TypeOrEnumChangeError(f"tool {tool.name!r} has no parameter {target[1]!r}")
    prop = _properties(tool).get(target[1])
    transform = next((t for t in TRANSFORMS if _applies(t, prop)), None)
    if transform is None:
        raise TypeOrEnumChangeError(
            f"no transform in the closed set applies to {tool.name + '.' + target[1]!r} "
            f"({', '.join(TRANSFORMS)}; a schema replay does not enforce is never changed)"
        )
    return transform


def change_type_or_enum(
    tools: list[ToolDescriptor], seed: int, target: tuple[str, str] | None = None
) -> tuple[list[ToolDescriptor], list[MutationLogEntry]]:
    """Returns the manifest with one property's type or enum changed, and the one log entry describing it."""
    if target is None:
        eligible = [
            (t.name, p, transform)
            for t in sorted(tools, key=lambda t: t.name)
            for p, prop in sorted(_properties(t).items())
            for transform in TRANSFORMS
            if _applies(transform, prop)
        ]
        if not eligible:
            raise TypeOrEnumChangeError("no parameter in the served manifest has a transform in the closed set")
        tool_name, param, transform = eligible[seed % len(eligible)]
    else:
        transform = first_transform(tools, target)
        tool_name, param = target
    tool = next(t for t in tools if t.name == tool_name)
    schema = dict(tool.input_schema)
    schema["properties"] = {**schema["properties"], param: _transformed(transform, schema["properties"][param])}
    entry = MutationLogEntry(
        tool_name=tool_name, operator=OPERATOR, before=param, after=f"{param}: {transform}",
        inverse={param: UNWRAP_ON_INVERSE} if transform == "string_to_array" else None,
        seed=seed, injection_flagged=False,
    )
    return [t.model_copy(update={"input_schema": schema}) if t.name == tool_name else t for t in tools], [entry]
