"""F-64 exit test (docs/PHASES.md v1.5 P5): a content-dependent task stays on the recorded path with
`--replay-recorded-payloads` and not without it; no payload is served without the flag (the kill criterion)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import mcp_types as types
from mcp.shared.message import SessionMessage

from mcp_drifter.cli.run import run_mutation_comparison
from mcp_drifter.evaluate.assertions import TaskAssertions
from mcp_drifter.record.proxy import Direction
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall
from mcp_drifter.record.writer import SessionRecorder

AGENT = Path(__file__).parent.parent / "fixtures" / "content_dependent_agent.py"
SERVER = "filesystem"
CSV = "sensor,value\na,10\nb,20\n"
TOOLS = [
    {"name": "list_directory", "description": "Returns the complete listing of a directory. Only works within allowed directories.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "read_text_file", "description": "Read the complete contents of a file as text. Returns an error if the file is missing.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
]


def _observed_corpus(tmp_path: Path) -> Path:
    """What `drifter observe` writes: a session JSONL in `<root>/runs` and its raw mirror in `<root>/raw`."""
    root = tmp_path / "observed"
    if (root / "runs" / "source.jsonl").exists():  # recorded once per test; a second recording would append
        return root / "runs" / "source.jsonl"
    recorder = SessionRecorder(session_dir=root / "runs", raw_dir=root / "raw", server_name=SERVER, session_id="source")
    exchanges = [
        ("tools/list", {}, {"tools": TOOLS}),
        ("tools/call", {"name": "list_directory", "arguments": {"path": "/project"}},
         {"content": [{"type": "text", "text": "/project/data/readings.csv"}], "isError": False}),
        ("tools/call", {"name": "read_text_file", "arguments": {"path": "/project/data/readings.csv"}},
         {"content": [{"type": "text", "text": CSV}], "isError": False}),
    ]
    for req_id, (method, params, result) in enumerate(exchanges, start=1):
        recorder.observe(Direction.AGENT_TO_SERVER, SessionMessage(types.JSONRPCRequest(jsonrpc="2.0", id=req_id, method=method, params=params)))
        recorder.observe(Direction.SERVER_TO_AGENT, SessionMessage(types.JSONRPCResponse(jsonrpc="2.0", id=req_id, result=result)))
    recorder.close()
    return recorder.jsonl_path


def _run(tmp_path: Path, name: str, **flags):
    return run_mutation_comparison(
        task_id="content",
        prompt="Count the data rows",
        fixture=_observed_corpus(tmp_path),
        server_name=SERVER,
        agent_command=[sys.executable, str(AGENT)],
        agent_mode="http",
        operator="description_update",
        session_dir=tmp_path / name / "runs",
        raw_dir=tmp_path / name / "raw",
        repeats=1,
        adaptive=False,
        assertions=TaskAssertions(
            calls=("list_directory", "read_text_file"),
            calls_before=(("list_directory", "read_text_file"),),
            answer_matches=r"\b2\b data rows",
        ),
        **flags,
    )


def _served_texts(raw_dir: Path) -> list[str]:
    """Every text block the replay server sent the agent, read from the run arms' own raw mirrors."""
    texts = []
    for frames in sorted(raw_dir.rglob("*.frames")):
        for line in frames.read_text(encoding="utf-8").splitlines():
            message = json.loads(line)
            for block in (message.get("result") or {}).get("content") or []:
                if block.get("type") == "text":
                    texts.append(block["text"])
    return texts


def test_with_the_flag_a_content_dependent_task_stays_on_the_recorded_path(tmp_path):
    result = _run(tmp_path, "with", replay_recorded_payloads=True)

    assert (result.baseline.valid_runs, result.mutated.valid_runs) == (1, 1)
    assert (result.baseline.baseline_fidelity, result.mutated.baseline_fidelity) == (1.0, 1.0)
    assert (result.baseline_task.verdict, result.mutated_task.verdict) == ("PASS", "PASS")
    assert sorted(_served_texts(tmp_path / "with" / "raw")) == sorted(["/project/data/readings.csv", CSV] * 2)
    # A served recorded payload is an ordinary real HIT, never marked as an authored fixture.
    calls = [r for p in (tmp_path / "with" / "runs").glob("*/*.jsonl") for r in read_session(p) if isinstance(r, ToolCall)]
    assert len(calls) == 4 and {(c.result_provenance, c.match_tier) for c in calls} == {("real", "exact")}


def test_without_the_flag_no_payload_is_served_and_the_task_leaves_the_path(tmp_path):
    result = _run(tmp_path, "without")

    assert _served_texts(tmp_path / "without" / "raw") == ["", ""]
    assert (result.baseline_task.verdict, result.mutated_task.verdict) != ("PASS", "PASS")
    calls = [r for p in (tmp_path / "without" / "runs").glob("*/*.jsonl") for r in read_session(p) if isinstance(r, ToolCall)]
    assert sorted(c.tool_name for c in calls) == ["list_directory", "list_directory", "read_text_file", "read_text_file"]
    assert [c.fault for c in calls if c.tool_name == "read_text_file"] == [True, True]


def test_experiment_settings_name_the_frames_served_only_when_the_flag_was_on(tmp_path):
    import hashlib

    _run(tmp_path, "with", replay_recorded_payloads=True)
    _run(tmp_path, "without")

    frames = tmp_path / "observed" / "raw" / "source.frames"
    with_settings = json.loads((tmp_path / "with" / "runs" / "experiment.json").read_text(encoding="utf-8"))
    assert with_settings["recorded_payloads"] == [{"path": str(frames), "sha256": hashlib.sha256(frames.read_bytes()).hexdigest()}]
    without_settings = json.loads((tmp_path / "without" / "runs" / "experiment.json").read_text(encoding="utf-8"))
    assert "recorded_payloads" not in without_settings
