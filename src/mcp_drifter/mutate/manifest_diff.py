"""`drifter diff OLD NEW` (F-65, v1.5 P6): which recorded workflows a `tools/list` change would break.

Server-author mode. No agent runs, nothing is replayed and nothing is fetched: every recorded call in the corpus is
checked against the OLD and the NEW manifest's input schemas, offline. A workflow is one recorded session.

For each recorded call to the server the real server answered (a replayed or synthesized result, a protocol fault and
an unanswered call are counted as not observed and skipped):
- its tool is not in OLD: counted apart (OLD is partial, or the wrong manifest);
- already invalid under OLD (it would have been rejected before the change too): counted, never blamed on the change;
- its tool is not in NEW: it BREAKS;
- NEW's schema for the tool is not enforceable (an external `$ref`, or an invalid schema; `mutate._schema`): it is
  counted as unchecked, never guessed at;
- its arguments violate NEW's schema: it BREAKS, with the validator's own message (a `required` error first, so a
  renamed required parameter reads as the new name being missing);
- an error about a redacted value (`record/redact.py`'s marker) is ignored: the real value is unknown;
- it sends a parameter NEW neither declares nor matches by `patternProperties`, let through only because
  `additionalProperties` is open: it is AT RISK (a server that ignores an unknown
  parameter changes behaviour silently, which no schema check can see).

An OLD schema replay cannot enforce counts every call as valid under OLD: the check cannot say otherwise. A corpus with
no recorded call to the server, or an unreadable session, is an error (exit 4), never a clean pass.

`manifest_changes` lists the structural differences themselves (tools removed and added; per tool, parameters removed,
added, retyped, newly required or no longer required, and enum changes), so the author sees the cause beside the effect.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
from referencing.exceptions import Unresolvable, Unretrievable

from mcp_drifter.mutate._schema import enforceable
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.redact import is_redaction_marker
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
    calls_not_in_old: int = 0
    calls_not_observed: int = 0

    @property
    def breaking(self) -> bool:
        return self.calls_broken > 0


def tool_from_wire(raw: object, source: Path) -> ToolDescriptor:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        raise ManifestError(f"{source}: every tool needs a name")
    schema = raw.get("inputSchema", raw.get("input_schema", {}))
    return ToolDescriptor(name=raw["name"], description=str(raw.get("description") or ""), input_schema=schema if isinstance(schema, dict) else {})


def _session_tools(path: Path, server: str) -> list[ToolDescriptor]:
    try:
        lists = [r for r in read_session(path) if isinstance(r, ToolsList) and r.server == server]
    except (OSError, ValueError) as exc:
        raise ManifestError(f"cannot read session {path}: {exc}") from exc
    if not lists:
        raise ManifestError(f"{path} recorded no tools/list for server {server!r}")
    # What the server declared, not what the agent was served: a mutated run's session serves the mutated manifest.
    return list(lists[-1].tools_raw)


def load_manifest(path: Path, server: str) -> list[ToolDescriptor]:
    """A `tools/list` result (`{"tools": [...]}`), a bare list of tools, or a recorded session (the latest `tools/list`
    it recorded for `server`, as the server declared it). Told apart by content, not by the file's suffix."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    try:
        document = json.loads(text)
    except ValueError:
        document = None
    if isinstance(document, list) or (isinstance(document, dict) and "tools" in document):
        tools = document.get("tools") if isinstance(document, dict) else document
        if not isinstance(tools, list):
            raise ManifestError(f"{path}: \"tools\" must be a list")
        return [tool_from_wire(t, path) for t in tools]
    if document is None:  # a session has one JSON record per line; anything else is not readable as either
        try:
            json.loads(text.lstrip().splitlines()[0] if text.strip() else "")
        except ValueError as exc:
            raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    if isinstance(document, dict) and "record_type" not in document:
        raise ManifestError(f"{path}: expected a tools/list result ({{\"tools\": [...]}}), a list of tools, or a session")
    return _session_tools(path, server)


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
    """Why `arguments` violate `schema` (a `required` error first), or None. Only called on an enforceable schema.

    An error about a redaction marker is ignored: the recorder replaced that value (`record/redact.py`), so whether
    the real value met a pattern or a length is unknown, and judging the marker would invent breaks (found by audit:
    a pattern on `api_key` broke every recorded call, and one already there hid a real break in the same call)."""
    try:
        validator = jsonschema.validators.validator_for(schema)(schema)
        errors = sorted(
            (e for e in validator.iter_errors(arguments) if not is_redaction_marker(e.instance)),
            key=lambda e: (e.validator != "required", [str(p) for p in e.path], e.message),
        )
    except (jsonschema.SchemaError, Unresolvable, Unretrievable):
        return None
    return errors[0].message if errors else None


def _undeclared(tool: ToolDescriptor, arguments: dict) -> list[str]:
    """Argument names NEW neither declares nor explicitly accepts: not a property, not matched by `patternProperties`,
    and only let through because `additionalProperties` is left open (absent or true)."""
    schema = tool.input_schema
    additional = schema.get("additionalProperties", True)
    if additional is not True:
        return []  # false rejects them (a break, found above); a schema declares them
    raw_patterns = schema.get("patternProperties")
    patterns: dict = raw_patterns if isinstance(raw_patterns, dict) else {}
    declared = _properties(tool)
    return sorted(k for k in arguments if k not in declared and not any(re.search(p, k) for p in patterns))


def corpus_calls(session_paths: Sequence[Path], server: str) -> list[tuple[Path, list[ToolCall]]]:
    """Each session that recorded a call to `server` (a workflow), with those calls. Raises `ManifestError` for an
    unreadable session, or a corpus with no recorded call to `server` (found by audit: a mistyped `--server` reported
    nothing and exited 0, a clean pass). `drifter diff --live` calls it before connecting, so a corpus with nothing to
    check never costs a live connection."""
    corpus: list[tuple[Path, list[ToolCall]]] = []
    for path in session_paths:
        try:
            calls = [r for r in read_session(path) if isinstance(r, ToolCall) and r.server == server]
        except (OSError, ValueError) as exc:
            raise ManifestError(f"cannot read session {path}: {exc}") from exc
        if calls:
            corpus.append((path, calls))
    if not corpus:
        raise ManifestError(f"no recorded call to server {server!r} in the corpus (check --server)")
    return corpus


def diff_manifests(
    old: Sequence[ToolDescriptor],
    new: Sequence[ToolDescriptor],
    session_paths: Sequence[Path],
    server: str,
    *,
    corpus: list[tuple[Path, list[ToolCall]]] | None = None,
) -> DiffResult:
    """Raises `ManifestError` as `corpus_calls` does. `corpus`: `corpus_calls`' result when the caller already read
    it (`drifter diff --live` reads it before connecting), so it is not read twice."""
    old_by, new_by = {t.name: t for t in old}, {t.name: t for t in new}
    workflows: list[WorkflowImpact] = []
    checked = broken = at_risk = already = unchecked = not_in_old = not_observed = 0
    if corpus is None:
        corpus = corpus_calls(session_paths, server)
    for path, calls in corpus:
        breaks: list[CallImpact] = []
        risks: list[CallImpact] = []
        for call in calls:
            # Only what the real server answered: a replayed or synthesized result, and a protocol fault or an
            # unanswered call, say nothing about whether the server accepted these arguments (found by audit; the
            # replay store applies the same filter).
            if call.result_provenance != "real" or call.fault or call.unanswered:
                not_observed += 1
                continue
            before = old_by.get(call.tool_name)
            if before is None:
                not_in_old += 1  # OLD is partial or the wrong manifest: counted apart, never "already invalid"
                continue
            if enforceable(before.input_schema) and _violation(before.input_schema, call.arguments) is not None:
                already += 1  # rejected before the change too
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
            undeclared = _undeclared(after, call.arguments)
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
    return DiffResult(
        manifest_changes(old, new), workflows, len(corpus), checked, broken, at_risk, already, unchecked, not_in_old,
        not_observed,
    )
