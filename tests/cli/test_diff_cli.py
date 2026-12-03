"""F-65 `drifter diff OLD NEW --fixture ... --server ...`: offline, exit 1 when a recorded workflow breaks."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path

import pytest

from mcp_drifter.cli.app import main
from mcp_drifter.record.schema import Environment, SessionStart, ToolCall, ToolDescriptor, ToolsList

SERVER = "fs"
OLD_SCHEMA = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False}
NEW_SCHEMA = {"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"], "additionalProperties": False}


def _manifest(tmp_path: Path, name: str, schema: dict) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps({"tools": [{"name": "read_file", "description": "Read.", "inputSchema": schema}]}), encoding="utf-8")
    return path


def _corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "runs"
    corpus.mkdir()
    tool = ToolDescriptor(name="read_file", description="Read.", input_schema=OLD_SCHEMA)
    for sid, paths in (("a", ["/x"]), ("b", [])):  # b recorded no call: not a workflow of this server
        records: list = [
            SessionStart(session_id=sid, seq=0, started_at="2026-01-01T00:00:00Z", environment=Environment(), raw_frame_offset=0),
            ToolsList(session_id=sid, seq=1, timestamp="2026-01-01T00:00:00Z", server=SERVER, tools_raw=[tool], tools_served=[tool], raw_frame_offset=0),
        ]
        records += [
            ToolCall(session_id=sid, seq=2 + i, timestamp="2026-01-01T00:00:01Z", server=SERVER, tool_name="read_file",
                     arguments={"path": p}, result_shape={"type": "object"}, is_error=False, fault=False, raw_frame_offset=0)
            for i, p in enumerate(paths)
        ]
        (corpus / f"{sid}.jsonl").write_text("\n".join(r.model_dump_json() for r in records) + "\n", encoding="utf-8")
    return corpus


def _main(monkeypatch, argv: list[str]) -> int:
    monkeypatch.setattr(sys, "argv", ["drifter", *argv])
    with pytest.raises(SystemExit) as exc:
        main()
    return int(exc.value.code or 0)


@pytest.fixture
def offline(monkeypatch):
    """No network at all: any connection attempt fails the test."""
    def refuse(*args, **kwargs):
        raise AssertionError("drifter diff opened a network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_a_breaking_change_exits_1_and_names_the_workflow_offline(tmp_path, monkeypatch, capsys, offline):
    corpus = _corpus(tmp_path)
    code = _main(monkeypatch, ["diff", str(_manifest(tmp_path, "old.json", OLD_SCHEMA)), str(_manifest(tmp_path, "new.json", NEW_SCHEMA)),
                               "--fixture", str(corpus), "--server", SERVER])

    out = capsys.readouterr().out
    assert code == 1
    assert "read_file: parameter removed: path\n" in out
    assert "read_file: parameter added (required): file_path\n" in out
    assert "WORKFLOWS  1 of 1 recorded workflow(s) break (1 of 1 call(s) checked); 0 at risk\n" in out
    assert f"  {corpus / 'a.jsonl'}\n    BREAKS   #2 read_file: 'file_path' is a required property\n" in out


def test_an_unchanged_manifest_exits_0(tmp_path, monkeypatch, capsys, offline):
    corpus = _corpus(tmp_path)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    code = _main(monkeypatch, ["diff", str(old), str(old), "--fixture", str(corpus), "--server", SERVER])

    out = capsys.readouterr().out
    assert code == 0
    assert "CHANGES    none\n" in out
    assert "WORKFLOWS  0 of 1 recorded workflow(s) break (0 of 1 call(s) checked); 0 at risk\n" in out


def test_an_unreadable_manifest_or_empty_corpus_exits_4(tmp_path, monkeypatch, capsys):
    corpus = _corpus(tmp_path)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")

    assert _main(monkeypatch, ["diff", str(old), str(tmp_path / "bad.json"), "--fixture", str(corpus), "--server", SERVER]) == 4
    assert "drifter diff: cannot read manifest" in capsys.readouterr().err
    assert _main(monkeypatch, ["diff", str(old), str(old), "--fixture", str(tmp_path / "missing"), "--server", SERVER]) == 4
