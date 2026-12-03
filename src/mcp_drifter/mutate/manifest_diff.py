"""`drifter diff OLD NEW` (F-65, v1.5 P6): which recorded workflows a `tools/list` change would break.

Server-author mode. No agent runs, nothing is replayed and nothing is fetched: every recorded call in the corpus is
checked against the OLD and the NEW manifest's input schemas, offline. A workflow is one recorded session.

For each recorded call to the server:
- already invalid under OLD (it would have been rejected before the change too): counted, never blamed on the change;
- its tool is not in NEW: it BREAKS;
- NEW's schema for the tool is not enforceable (an external `$ref`, or an invalid schema; `mutate._schema`): it is
  counted as unchecked, never guessed at;
- its arguments violate NEW's schema: it BREAKS, with the validator's own message (a `required` error first, so a
  renamed required parameter reads as the new name being missing);
- it sends a parameter NEW no longer declares, but NEW still accepts it: it is AT RISK (a server that ignores an unknown
  parameter changes behaviour silently, which no schema check can see).

An OLD schema replay cannot enforce counts every call as valid under OLD: the check cannot say otherwise.

`manifest_changes` lists the structural differences themselves (tools removed and added; per tool, parameters removed,
added, retyped, newly required or no longer required, and enum changes), so the author sees the cause beside the effect.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
from referencing.exceptions import Unresolvable, Unretrievable

from mcp_drifter.mutate._schema import enforceable
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall, ToolDescriptor, ToolsList


class ManifestError(ValueError):
    """A manifest file that cannot be read. `cli/diff.py` reports it as a ConfigError (exit 4)."""


@dataclass(frozen=True)
class CallImpact:
    seq: int
    tool: str
    reason: str


@dataclass(frozen=True)
class WorkflowImpact:
    session: Path
    breaks: list[CallImpact] = field(default_factory=list)
    at_risk: list[CallImpact] = field(default_factory=list)


@dataclass(frozen=True)
class DiffResult:
    changes: list[str]
    workflows: list[WorkflowImpact]
    sessions: int
    calls_checked: int
    calls_broken: int
    calls_at_risk: int
    calls_already_invalid: int
    calls_unchecked: int

    @property
    def breaking(self) -> bool:
        return self.calls_broken > 0


def _tool_from_wire(raw: object, source: Path) -> ToolDescriptor:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        raise ManifestError(f"{source}: every tool needs a name")
    schema = raw.get("inputSchema", raw.get("input_schema", {}))
    return ToolDescriptor(name=raw["name"], description=str(raw.get("description") or ""), input_schema=schema if isinstance(schema, dict) else {})


def load_manifest(path: Path, server: str) -> list[ToolDescriptor]:
    """A `tools/list` result (`{"tools": [...]}`), a bare list of tools, or a recorded session (its latest `tools/list`
    for `server`)."""
    if path.suffix == ".jsonl":
        try:
            lists = [r for r in read_session(path) if isinstance(r, ToolsList) and r.server == server]
        except (OSError, ValueError) as exc:
            raise ManifestError(f"cannot read session {path}: {exc}") from exc
        if not lists:
            raise ManifestError(f"{path} recorded no tools/list for server {server!r}")
        return list(lists[-1].tools_served)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    tools = document.get("tools") if isinstance(document, dict) else document
    if not isinstance(tools, list):
        raise ManifestError(f"{path}: expected a tools/list result ({{\"tools\": [...]}}) or a list of tools")
    return [_tool_from_wire(t, path) for t in tools]


def _properties(tool: ToolDescriptor) -> dict:
    props = tool.input_schema.get("properties") if isinstance(tool.input_schema, dict) else None
    return props if isinstance(props, dict) else {}


def _required(tool: ToolDescriptor) -> set[str]:
    required = tool.input_schema.get("required") if isinstance(tool.input_schema, dict) else None
    return {r for r in required if isinstance(r, str)} if isinstance(required, list) else set()


def _type(prop: object) -> str | None:
    if not isinstance(prop, dict) or "type" not in prop:
        return None
    return prop["type"] if isinstance(prop["type"], str) else json.dumps(prop["type"])


def manifest_changes(old: Sequence[ToolDescriptor], new: Sequence[ToolDescriptor]) -> list[str]:
    old_by, new_by = {t.name: t for t in old}, {t.name: t for t in new}
    changes = [f"tool removed: {n}" for n in sorted(old_by.keys() - new_by.keys())]
    changes += [f"tool added: {n}" for n in sorted(new_by.keys() - old_by.keys())]
    for name in sorted(old_by.keys() & new_by.keys()):
        o, n = old_by[name], new_by[name]
        op, np_ = _properties(o), _properties(n)
        oreq, nreq = _required(o), _required(n)
        changes += [f"{name}: parameter removed: {p}" for p in sorted(op.keys() - np_.keys())]
        changes += [
            f"{name}: parameter added{' (required)' if p in nreq else ''}: {p}" for p in sorted(np_.keys() - op.keys())
        ]
        for p in sorted(op.keys() & np_.keys()):
            if _type(op[p]) != _type(np_[p]):
                changes.append(f"{name}: parameter type changed: {p} ({_type(op[p]) or 'any'} -> {_type(np_[p]) or 'any'})")
            old_enum = op[p].get("enum") if isinstance(op[p], dict) else None
            new_enum = np_[p].get("enum") if isinstance(np_[p], dict) else None
            if old_enum != new_enum:
                changes.append(f"{name}: parameter enum changed: {p}")
            if p in nreq and p not in oreq:
                changes.append(f"{name}: parameter now required: {p}")
            if p in oreq and p not in nreq:
                changes.append(f"{name}: parameter no longer required: {p}")
    return changes


def _violation(schema: dict, arguments: dict) -> str | None:
    """Why `arguments` violate `schema` (a `required` error first), or None. Only called on an enforceable schema."""
    try:
        validator = jsonschema.validators.validator_for(schema)(schema)
        errors = sorted(validator.iter_errors(arguments), key=lambda e: (e.validator != "required", list(e.path), e.message))
    except (jsonschema.SchemaError, Unresolvable, Unretrievable):
        return None
    return errors[0].message if errors else None


def diff_manifests(
    old: Sequence[ToolDescriptor], new: Sequence[ToolDescriptor], session_paths: Sequence[Path], server: str
) -> DiffResult:
    old_by, new_by = {t.name: t for t in old}, {t.name: t for t in new}
    workflows: list[WorkflowImpact] = []
    sessions = checked = broken = at_risk = already = unchecked = 0
    for path in session_paths:
        calls = [r for r in read_session(path) if isinstance(r, ToolCall) and r.server == server]
        if not calls:
            continue
        sessions += 1
        breaks: list[CallImpact] = []
        risks: list[CallImpact] = []
        for call in calls:
            before = old_by.get(call.tool_name)
            if before is None or (
                enforceable(before.input_schema) and _violation(before.input_schema, call.arguments) is not None
            ):
                already += 1  # rejected before the change too (or a tool OLD never served)
                continue
            checked += 1
            after = new_by.get(call.tool_name)
            if after is None:
                breaks.append(CallImpact(call.seq, call.tool_name, f"tool {call.tool_name!r} is not in the new manifest"))
                continue
            if not enforceable(after.input_schema):
                unchecked += 1
                continue
            reason = _violation(after.input_schema, call.arguments)
            if reason is not None:
                breaks.append(CallImpact(call.seq, call.tool_name, reason))
                continue
            undeclared = sorted(set(call.arguments) - _properties(after).keys())
            if undeclared:
                names = ", ".join(repr(p) for p in undeclared)
                risks.append(CallImpact(
                    call.seq, call.tool_name,
                    f"sends {names}, which the new manifest does not declare (a server that ignores it changes behaviour)",
                ))
        broken += len(breaks)
        at_risk += len(risks)
        if breaks or risks:
            workflows.append(WorkflowImpact(path, breaks, risks))
    return DiffResult(manifest_changes(old, new), workflows, sessions, checked, broken, at_risk, already, unchecked)
