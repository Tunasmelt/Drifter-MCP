"""F-64: content-aware replay reads each recorded `tools/call` response from the session's `.frames` file."""

from __future__ import annotations

import json
from pathlib import Path

import mcp_types as types
from mcp.shared.message import SessionMessage

from mcp_drifter.record.proxy import Direction
from mcp_drifter.record.schema import ToolCall
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.writer import SessionRecorder
from mcp_drifter.replay.authored_responses import AuthoredResponses
from mcp_drifter.replay.recorded_payloads import frames_path_for, load_recorded_payloads, with_recorded_payloads
from mcp_drifter.replay.replay_store import replay_key

SERVER = "filesystem"


def _call(recorder: SessionRecorder, req_id: int, name: str, arguments: dict, result: dict | None, error: bool = False) -> None:
    recorder.observe(
        Direction.AGENT_TO_SERVER,
        SessionMessage(types.JSONRPCRequest(jsonrpc="2.0", id=req_id, method="tools/call", params={"name": name, "arguments": arguments})),
    )
    if error:
        reply = types.JSONRPCError(jsonrpc="2.0", id=req_id, error=types.ErrorData(code=-32602, message="bad"))
    else:
        reply = types.JSONRPCResponse(jsonrpc="2.0", id=req_id, result=result)
    recorder.observe(Direction.SERVER_TO_AGENT, SessionMessage(reply))


def _record(tmp_path: Path, calls: list[tuple]) -> Path:
    recorder = SessionRecorder(session_dir=tmp_path / "runs", raw_dir=tmp_path / "raw", server_name=SERVER, session_id="s1")
    for req_id, call in enumerate(calls, start=1):
        _call(recorder, req_id, *call)
    recorder.close()
    return recorder.jsonl_path


def _text(result: types.CallToolResult) -> list[str]:
    return [block.text for block in result.content if isinstance(block, types.TextContent)]


LISTING = {"content": [{"type": "text", "text": "/project/data/readings.csv"}], "isError": False}
FILE = {"content": [{"type": "text", "text": "sensor,value\na,10\nb,20\n"}], "isError": False}


def test_each_recorded_response_is_served_by_its_exact_request(tmp_path):
    session = _record(tmp_path, [
        ("list_directory", {"path": "/project"}, LISTING),
        ("read_text_file", {"path": "/project/data/readings.csv"}, FILE),
    ])

    payloads = load_recorded_payloads([session], SERVER)

    assert sorted(payloads.by_key) == sorted([
        replay_key(SERVER, "list_directory", {"path": "/project"}),
        replay_key(SERVER, "read_text_file", {"path": "/project/data/readings.csv"}),
    ])
    assert _text(payloads.by_key[replay_key(SERVER, "list_directory", {"path": "/project"})]) == ["/project/data/readings.csv"]
    assert _text(payloads.by_key[replay_key(SERVER, "read_text_file", {"path": "/project/data/readings.csv"})]) == [
        "sensor,value\na,10\nb,20\n"
    ]
    assert (payloads.calls, payloads.served, payloads.missing_frames, payloads.unusable) == (2, 2, 0, 0)
    assert payloads.frames_paths == (tmp_path / "raw" / "s1.frames",)


def test_frames_are_found_in_observe_layout_and_beside_the_session(tmp_path):
    session = _record(tmp_path, [("list_directory", {"path": "/project"}, LISTING)])
    assert frames_path_for(session, "s1") == tmp_path / "raw" / "s1.frames"

    beside = tmp_path / "copy"
    beside.mkdir()
    (beside / "s1.jsonl").write_bytes(session.read_bytes())
    (beside / "s1.frames").write_bytes((tmp_path / "raw" / "s1.frames").read_bytes())
    assert frames_path_for(beside / "s1.jsonl", "s1") == beside / "s1.frames"
    assert load_recorded_payloads([beside / "s1.jsonl"], SERVER).served == 1


def test_a_session_without_frames_serves_nothing_and_says_so(tmp_path):
    session = _record(tmp_path, [("list_directory", {"path": "/project"}, LISTING)])
    (tmp_path / "raw" / "s1.frames").unlink()

    payloads = load_recorded_payloads([session], SERVER)

    assert payloads.by_key == {}
    assert (payloads.calls, payloads.served, payloads.missing_frames, payloads.unusable) == (1, 0, 1, 0)
    assert payloads.frames_paths == ()


def test_a_frame_that_does_not_match_its_record_is_not_served(tmp_path):
    session = _record(tmp_path, [("list_directory", {"path": "/project"}, LISTING)])
    frames = tmp_path / "raw" / "s1.frames"
    # Only the response line changes, so its offset still holds, but its content no longer has the recorded shape.
    lines = frames.read_bytes().splitlines(keepends=True)
    call = next(r for r in read_session(session) if isinstance(r, ToolCall))
    offset = 0
    for index, line in enumerate(lines):
        if offset == call.raw_frame_offset:
            message = json.loads(line)
            message["result"] = {"content": [], "isError": False}
            lines[index] = json.dumps(message, separators=(",", ":")).encode() + b"\n"
        offset += len(line)
    frames.write_bytes(b"".join(lines))

    payloads = load_recorded_payloads([session], SERVER)

    assert payloads.by_key == {}
    assert (payloads.calls, payloads.served, payloads.missing_frames, payloads.unusable) == (1, 0, 0, 1)


def test_faults_and_other_servers_are_never_served(tmp_path):
    session = _record(tmp_path, [
        ("list_directory", {"path": "/bad"}, None, True),
        ("list_directory", {"path": "/project"}, LISTING),
    ])

    assert load_recorded_payloads([session], "other").by_key == {}
    payloads = load_recorded_payloads([session], SERVER)
    assert list(payloads.by_key) == [replay_key(SERVER, "list_directory", {"path": "/project"})]
    assert (payloads.calls, payloads.served) == (1, 1)


def test_a_payload_recorded_before_the_redaction_fix_is_redacted_again_when_loaded(tmp_path):
    session = _record(tmp_path, [("list_directory", {"path": "/project"}, LISTING)])
    frames = tmp_path / "raw" / "s1.frames"
    # A 1.0.0 recording: the frame kept a value 1.0.1's key-name rule redacts. Replaced in place with a same-shape body.
    leaked = {"content": [{"type": "text", "text": "ok"}], "isError": False, "structuredContent": {"api_key": "plain-value"}}
    call = next(r for r in read_session(session) if isinstance(r, ToolCall))
    raw = frames.read_bytes()
    head, rest = raw[: call.raw_frame_offset], raw[call.raw_frame_offset :]
    line, tail = rest.split(b"\n", 1)
    message = json.loads(line)
    message["result"] = leaked
    frames.write_bytes(head + json.dumps(message, separators=(",", ":")).encode() + b"\n" + tail)
    # The record's shape must still match for the frame to be used.
    jsonl = session.read_text(encoding="utf-8").splitlines()
    for index, text in enumerate(jsonl):
        record = json.loads(text)
        if record.get("record_type") == "tool_call":
            record["result_shape"] = {"type": "object", "keys": ["content", "isError", "structuredContent"], "array_lengths": {"content": 1}}
            jsonl[index] = json.dumps(record)
    session.write_text("\n".join(jsonl) + "\n", encoding="utf-8")

    payloads = load_recorded_payloads([session], SERVER)

    served = payloads.by_key[replay_key(SERVER, "list_directory", {"path": "/project"})]
    assert "plain-value" not in served.model_dump_json()
    assert served.structured_content is not None and served.structured_content["api_key"] != "plain-value"


def test_authored_responses_win_over_recorded_payloads_and_keep_their_provenance(tmp_path):
    session = _record(tmp_path, [
        ("list_directory", {"path": "/project"}, LISTING),
        ("read_text_file", {"path": "/project/data/readings.csv"}, FILE),
    ])
    payloads = load_recorded_payloads([session], SERVER)
    authored_result = types.CallToolResult(content=[types.TextContent(type="text", text="authored")], is_error=False)
    authored = AuthoredResponses(server=SERVER, by_key={replay_key(SERVER, "list_directory", {"path": "/project"}): authored_result})

    merged = with_recorded_payloads(authored, payloads, SERVER)

    listing, listing_authored = merged.lookup_source("list_directory", {"path": "/project"})
    reading, reading_authored = merged.lookup_source("read_text_file", {"path": "/project/data/readings.csv"})
    assert listing is not None and _text(listing) == ["authored"] and listing_authored is True
    assert reading is not None and _text(reading) == ["sensor,value\na,10\nb,20\n"] and reading_authored is False
    assert merged.lookup_source("read_text_file", {"path": "/elsewhere"}) == (None, False)

    only_recorded = with_recorded_payloads(None, payloads, SERVER)
    result, is_authored = only_recorded.lookup_source("list_directory", {"path": "/project"})
    assert result is not None and _text(result) == ["/project/data/readings.csv"] and is_authored is False


def _record_session(tmp_path: Path, session_id: str, started_at: str, calls: list[tuple]) -> Path:
    recorder = SessionRecorder(session_dir=tmp_path / "runs", raw_dir=tmp_path / "raw", server_name=SERVER, session_id=session_id)
    recorder._started_at = started_at  # the recording time ReplayStore orders sessions by
    for req_id, call in enumerate(calls, start=1):
        _call(recorder, req_id, *call)
    recorder.close()
    return recorder.jsonl_path


def _one(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def test_a_repeated_request_serves_the_latest_recording_as_the_replay_store_does(tmp_path):
    """Audit: the first recording (in session-id order) was served, while the store's hit is the latest one."""
    within = _record_session(tmp_path, "b-within", "2026-01-01T00:00:00Z", [
        ("read", {"p": "x"}, _one("stale", True)),
        ("read", {"p": "x"}, _one("fresh")),
    ])
    payloads = load_recorded_payloads([within], SERVER)
    served = payloads.by_key[replay_key(SERVER, "read", {"p": "x"})]
    assert (_text(served), served.is_error) == (["fresh"], False)

    # Across sessions, recording time decides, not the session file name.
    later = _record_session(tmp_path, "a-later", "2026-02-01T00:00:00Z", [("read", {"p": "y"}, _one("later"))])
    earlier = _record_session(tmp_path, "z-earlier", "2026-01-15T00:00:00Z", [("read", {"p": "y"}, _one("earlier"))])
    for order in ([later, earlier], [earlier, later]):
        assert _text(load_recorded_payloads(order, SERVER).by_key[replay_key(SERVER, "read", {"p": "y"})]) == ["later"]


def test_frames_from_another_session_are_not_served(tmp_path):
    """Audit: a same-shaped response from another session's frames passed the shape check."""
    ours = _record_session(tmp_path, "ours", "2026-01-01T00:00:00Z", [("get", {"k": "aaa"}, _one("ALPHA"))])
    _record_session(tmp_path, "theirs", "2026-01-01T00:00:00Z", [("get", {"k": "bbb"}, _one("BETA-from-another-session"))])
    (tmp_path / "raw" / "ours.frames").write_bytes((tmp_path / "raw" / "theirs.frames").read_bytes())

    payloads = load_recorded_payloads([ours], SERVER)

    assert payloads.by_key == {}
    assert (payloads.calls, payloads.served, payloads.unusable) == (1, 0, 1)


def test_binary_content_is_not_served(tmp_path):
    """Audit: redaction rewrites long runs inside base64 data, so an image would reach the agent corrupted."""
    image = {"content": [{"type": "image", "data": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk", "mimeType": "image/png"}], "isError": False}
    session = _record(tmp_path, [("shot", {}, image), ("list_directory", {"path": "/project"}, LISTING)])

    payloads = load_recorded_payloads([session], SERVER)

    assert list(payloads.by_key) == [replay_key(SERVER, "list_directory", {"path": "/project"})]
    assert (payloads.calls, payloads.served, payloads.binary, payloads.unusable) == (2, 1, 1, 0)


def test_an_authored_fixture_wins_even_when_only_its_inverse_key_matches(tmp_path):
    """Audit: under param_now_required the recorded payload matched on the raw key before the authored one on the
    inverse key, so the recorded payload was served."""
    session = _record(tmp_path, [("t", {"a": 1, "opt": "v"}, _one("recorded"))])
    payloads = load_recorded_payloads([session], SERVER)
    authored = AuthoredResponses(server=SERVER, by_key={
        replay_key(SERVER, "t", {"a": 1}): types.CallToolResult(content=[types.TextContent(type="text", text="authored")], is_error=False)
    })

    merged = with_recorded_payloads(authored, payloads, SERVER)

    result, is_authored = merged.lookup_source("t", {"a": 1, "opt": "v"}, {"opt": ""})
    assert result is not None and (_text(result), is_authored) == (["authored"], True)
    result, is_authored = merged.lookup_source("t", {"a": 1, "opt": "v"})
    assert result is not None and (_text(result), is_authored) == (["recorded"], False)
