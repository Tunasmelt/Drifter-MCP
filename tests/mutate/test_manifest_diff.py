"""F-65 `drifter diff OLD NEW`: which recorded workflows a manifest change breaks, offline."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mcp_drifter.mutate.manifest_diff import ManifestError, diff_manifests, load_manifest, manifest_changes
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


# --- audit fixes -------------------------------------------------------------------------------


def _call(sid: str, seq: int, tool: str, arguments: dict, **extra) -> ToolCall:
    return ToolCall(session_id=sid, seq=seq, timestamp="2026-01-01T00:00:01Z", server=SERVER, tool_name=tool,
                    arguments=arguments, result_shape={"type": "object"}, is_error=False, fault=False, raw_frame_offset=0, **extra)


def _write(tmp_path: Path, sid: str, calls: list[ToolCall]) -> Path:
    start = SessionStart(session_id=sid, seq=0, started_at="2026-01-01T00:00:00Z", environment=Environment(), raw_frame_offset=0)
    path = tmp_path / f"{sid}.jsonl"
    path.write_text("\n".join(r.model_dump_json() for r in [start, *calls]) + "\n", encoding="utf-8")
    return path


def test_a_server_with_no_recorded_call_in_the_corpus_is_an_error_not_a_clean_pass(tmp_path):
    s = _session(tmp_path, "s", [("read_file", {"path": "/x"})])
    with pytest.raises(ManifestError, match="no recorded call to server 'fs-typo'"):
        diff_manifests([READ_OLD], [READ_NEW], [s], "fs-typo")


def test_an_unreadable_session_is_an_error(tmp_path):
    good = _session(tmp_path, "s", [("read_file", {"path": "/x"})])
    bad = tmp_path / "bad.jsonl"
    bad.write_text("garbage{\n", encoding="utf-8")
    with pytest.raises(ManifestError, match=re.escape(f"cannot read session {bad}")):
        diff_manifests([READ_OLD], [READ_NEW], [good, bad], SERVER)


def test_a_redacted_argument_neither_breaks_a_call_nor_hides_a_real_break(tmp_path):
    keyed = lambda props, req: ToolDescriptor(name="search", description="", input_schema={  # noqa: E731
        "type": "object", "properties": props, "required": req})
    old = keyed({"q": {"type": "string"}, "api_key": {"type": "string", "pattern": "^sk-"}}, ["q"])
    tightened = keyed({"q": {"type": "string"}, "api_key": {"type": "string", "pattern": "^sk-", "minLength": 40}}, ["q"])
    renamed = keyed({"query": {"type": "string"}, "api_key": {"type": "string", "pattern": "^sk-"}}, ["query"])
    s = _write(tmp_path, "s", [_call("s", 1, "search", {"q": "x", "api_key": "[REDACTED:35671a796147]"})])

    assert diff_manifests([old], [tightened], [s], SERVER).workflows == []
    result = diff_manifests([old], [renamed], [s], SERVER)
    assert [(b.tool, b.reason) for w in result.workflows for b in w.breaks] == [("search", "'query' is a required property")]
    assert (result.calls_checked, result.calls_already_invalid) == (1, 0)


def test_calls_to_a_tool_old_does_not_serve_are_counted_apart(tmp_path):
    s = _session(tmp_path, "s", [("read_file", {"path": "/x"}), ("list_dir", {"dir": "/"})])

    result = diff_manifests([LIST], [LIST], [s], SERVER)

    assert (result.calls_checked, result.calls_already_invalid, result.calls_not_in_old) == (1, 0, 1)


def test_only_observed_answered_calls_are_judged(tmp_path):
    s = _write(tmp_path, "s", [
        _call("s", 1, "read_file", {"path": "/a"}, result_provenance="synthetic"),
        _call("s", 2, "read_file", {"path": "/b"}, result_provenance="synthetic_miss"),
        ToolCall(session_id="s", seq=3, timestamp="t", server=SERVER, tool_name="read_file", arguments={"path": "/c"},
                 result_shape=None, is_error=None, fault=True, raw_frame_offset=0),
        _call("s", 4, "read_file", {"path": "/d"}),
    ])

    result = diff_manifests([READ_OLD], [READ_NEW], [s], SERVER)

    assert [b.seq for w in result.workflows for b in w.breaks] == [4]
    assert (result.calls_checked, result.calls_not_observed) == (1, 3)


def test_a_parameter_new_accepts_by_pattern_or_schema_is_not_at_risk(tmp_path):
    s = _write(tmp_path, "s", [_call("s", 1, "t", {"x-a": "1", "other": 2})])
    old = ToolDescriptor(name="t", description="", input_schema={"type": "object", "properties": {"x-a": {}, "other": {}}})
    by_pattern = ToolDescriptor(name="t", description="", input_schema={
        "type": "object", "properties": {}, "patternProperties": {"^x-": {}}, "additionalProperties": {"type": "integer"}})
    open_ = ToolDescriptor(name="t", description="", input_schema={"type": "object", "properties": {"z": {}}})

    assert diff_manifests([old], [by_pattern], [s], SERVER).workflows == []
    (workflow,) = diff_manifests([old], [open_], [s], SERVER).workflows
    assert [r.reason.split(", which")[0] for r in workflow.at_risk] == ["sends 'other', 'x-a'"]


def test_a_session_manifest_is_what_the_server_declared_and_format_is_sniffed_not_guessed(tmp_path):
    mutated = ToolDescriptor(name="readFile", description="", input_schema={})
    lst = ToolsList(session_id="m", seq=1, timestamp="t", server=SERVER, tools_raw=[READ_OLD], tools_served=[mutated], raw_frame_offset=0)
    start = SessionStart(session_id="m", seq=0, started_at="2026-01-01T00:00:00Z", environment=Environment(), raw_frame_offset=0)
    (tmp_path / "m.jsonl").write_text(start.model_dump_json() + "\n" + lst.model_dump_json() + "\n", encoding="utf-8")
    assert [t.name for t in load_manifest(tmp_path / "m.jsonl", SERVER)] == ["read_file"]

    (tmp_path / "tools.jsonl").write_text(json.dumps({"tools": [{"name": "a", "inputSchema": {}}]}), encoding="utf-8")
    assert [t.name for t in load_manifest(tmp_path / "tools.jsonl", SERVER)] == ["a"]
    (tmp_path / "session.json").write_bytes((tmp_path / "m.jsonl").read_bytes())
    assert [t.name for t in load_manifest(tmp_path / "session.json", SERVER)] == ["read_file"]
