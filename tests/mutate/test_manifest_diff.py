"""F-65 `drifter diff OLD NEW`: which recorded workflows a manifest change breaks, offline."""

from __future__ import annotations

import json
from pathlib import Path

from mcp_drifter.mutate.manifest_diff import diff_manifests, load_manifest, manifest_changes
from mcp_drifter.record.schema import Environment, SessionStart, ToolCall, ToolDescriptor, ToolsList

SERVER = "fs"
READ_OLD = ToolDescriptor(
    name="read_file", description="Read a file.",
    input_schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False},
)
READ_NEW = ToolDescriptor(
    name="read_file", description="Read a file.",
    input_schema={"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"], "additionalProperties": False},
)
LIST = ToolDescriptor(name="list_dir", description="List.", input_schema={"type": "object", "properties": {"dir": {"type": "string"}}})


def _session(tmp_path: Path, sid: str, calls: list[tuple[str, dict]], server: str = SERVER) -> Path:
    records: list = [
        SessionStart(session_id=sid, seq=0, started_at="2026-01-01T00:00:00Z", environment=Environment(), raw_frame_offset=0),
        ToolsList(session_id=sid, seq=1, timestamp="2026-01-01T00:00:00Z", server=server, tools_raw=[READ_OLD, LIST], tools_served=[READ_OLD, LIST], raw_frame_offset=0),
    ]
    for seq, (tool, arguments) in enumerate(calls, start=2):
        records.append(ToolCall(
            session_id=sid, seq=seq, timestamp="2026-01-01T00:00:01Z", server=server, tool_name=tool, arguments=arguments,
            result_shape={"type": "object", "keys": ["content"]}, is_error=False, fault=False, raw_frame_offset=0,
        ))
    path = tmp_path / f"{sid}.jsonl"
    path.write_text("\n".join(r.model_dump_json() for r in records) + "\n", encoding="utf-8")
    return path


def test_a_renamed_required_parameter_is_reported_against_every_workflow_that_used_it(tmp_path):
    """The exit test (docs/PHASES.md v1.5 P6)."""
    a = _session(tmp_path, "a", [("list_dir", {"dir": "/"}), ("read_file", {"path": "/x"})])
    b = _session(tmp_path, "b", [("read_file", {"path": "/y"}), ("read_file", {"path": "/z"})])
    c = _session(tmp_path, "c", [("list_dir", {"dir": "/"})])

    result = diff_manifests([READ_OLD, LIST], [READ_NEW, LIST], [a, b, c], SERVER)

    assert [(w.session, [(b.seq, b.tool, b.reason) for b in w.breaks]) for w in result.workflows] == [
        (a, [(3, "read_file", "'file_path' is a required property")]),
        (b, [(2, "read_file", "'file_path' is a required property"), (3, "read_file", "'file_path' is a required property")]),
    ]
    assert (result.sessions, result.calls_checked, result.calls_broken) == (3, 5, 3)
    assert result.breaking


def test_manifest_changes_name_the_structural_differences():
    old = [READ_OLD, LIST, ToolDescriptor(name="gone", description="", input_schema={})]
    new = [
        READ_NEW,
        ToolDescriptor(name="list_dir", description="List.", input_schema={
            "type": "object", "properties": {"dir": {"type": "array"}, "depth": {"type": "integer"}}, "required": ["depth"],
        }),
        ToolDescriptor(name="added", description="", input_schema={}),
    ]

    assert manifest_changes(old, new) == [
        "tool removed: gone",
        "tool added: added",
        "list_dir: parameter added (required): depth",
        "list_dir: parameter type changed: dir (string -> array)",
        "read_file: parameter removed: path",
        "read_file: parameter added (required): file_path",
    ]


def test_a_removed_tool_breaks_its_calls_and_an_undeclared_parameter_is_at_risk(tmp_path):
    open_schema = ToolDescriptor(name="read_file", description="", input_schema={"type": "object", "properties": {"file_path": {"type": "string"}}})
    s = _session(tmp_path, "s", [("list_dir", {"dir": "/"}), ("read_file", {"path": "/x"})])

    result = diff_manifests([READ_OLD, LIST], [open_schema], [s], SERVER)

    (workflow,) = result.workflows
    assert [(b.tool, b.reason) for b in workflow.breaks] == [("list_dir", "tool 'list_dir' is not in the new manifest")]
    assert [(r.tool, r.reason) for r in workflow.at_risk] == [
        ("read_file", "sends 'path', which the new manifest does not declare (a server that ignores it changes behaviour)")
    ]


def test_calls_already_invalid_or_unenforceable_or_for_another_server_are_not_blamed_on_the_change(tmp_path):
    external = ToolDescriptor(name="read_file", description="", input_schema={"type": "object", "properties": {"x": {"$ref": "https://example.com/s.json"}}, "required": ["x"]})
    s = _session(tmp_path, "s", [("read_file", {"wrong": 1}), ("read_file", {"path": "/x"})])
    other = _session(tmp_path, "o", [("read_file", {"path": "/x"})], server="other")

    blocked = diff_manifests([READ_OLD], [external], [s, other], SERVER)
    assert (blocked.workflows, blocked.calls_checked, blocked.calls_already_invalid, blocked.calls_unchecked) == ([], 1, 1, 1)
    assert not blocked.breaking

    same = diff_manifests([READ_OLD], [READ_OLD], [s, other], SERVER)
    assert (same.workflows, same.calls_checked, same.calls_already_invalid, same.breaking) == ([], 1, 1, False)


def test_a_manifest_loads_from_a_tools_list_result_a_bare_list_or_a_session(tmp_path):
    wire = {"tools": [{"name": "read_file", "description": "Read.", "inputSchema": READ_NEW.input_schema}]}
    (tmp_path / "result.json").write_text(json.dumps(wire), encoding="utf-8")
    (tmp_path / "list.json").write_text(json.dumps(wire["tools"]), encoding="utf-8")
    session = _session(tmp_path, "s", [])

    for name in ("result.json", "list.json"):
        (tool,) = load_manifest(tmp_path / name, SERVER)
        assert (tool.name, tool.input_schema) == ("read_file", READ_NEW.input_schema)
    assert [t.name for t in load_manifest(session, SERVER)] == ["read_file", "list_dir"]
