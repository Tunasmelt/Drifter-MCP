"""Integration tests for `drifter observe` (F-09).

The safety-critical property this module exists to check: live terminal
feedback must never leak onto stdout, which is the actual MCP wire
protocol channel to the agent. A successful ClientSession exchange is
already fairly strong implicit evidence of that (corrupted JSON-RPC
framing would surface as parse errors), but this test also captures the
raw wire-level stream directly and asserts zero parse-error entries,
rather than relying on that being merely implied by other assertions
passing.
"""

import io
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import pytest
import yaml
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_drifter.cli.config import ConfigError
from mcp_drifter.cli.observe import LiveStatus, handle_sigint, run_observe, select_server
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall, TrajectoryEnd

FIXTURE_SERVER = str(Path(__file__).parent.parent / "fixtures" / "fake_server.py")


@asynccontextmanager
async def _tap_reads(source):
    """Re-exposes `source` unchanged, while recording every parse-error
    entry (a stray non-JSON-RPC line on stdout would surface as one of
    these) seen in arrival order. Sits between the raw transport and
    ClientSession, which must still see every message normally —
    matching tests/record/test_proxy.py's tap of the same shape.
    """
    send, receive = anyio.create_memory_object_stream(0)
    parse_errors: list[Exception] = []

    async def _forward() -> None:
        try:
            async with source:
                async for message in source:
                    if isinstance(message, Exception):
                        parse_errors.append(message)
                    await send.send(message)
        finally:
            await send.aclose()

    async with anyio.create_task_group() as tg:
        tg.start_soon(_forward)
        try:
            yield receive, parse_errors
        finally:
            tg.cancel_scope.cancel()


def _drifter_yaml(tmp_path: Path, runs_dir: Path, servers: list[tuple[str, list[str]]]) -> Path:
    # Single-quoted YAML scalars, deliberately: sys.executable on Windows
    # contains backslashes, which double-quoted YAML strings would try to
    # interpret as escape sequences (\U... etc.) and fail to parse.
    # Single-quoted scalars don't process escapes at all (the only
    # special case is '' for a literal quote, irrelevant to paths here).
    lines = ["version: 1", "servers:"]
    for name, command in servers:
        command_yaml = ", ".join(f"'{part}'" for part in command)
        lines.append(f"  - name: {name}")
        lines.append(f"    command: [{command_yaml}]")
    lines.append("record:")
    lines.append(f"  dir: {runs_dir.as_posix()}")
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config_path


# --- select_server: pure unit tests, no subprocess needed -----------------


class _FakeServer:
    def __init__(self, name):
        self.name = name


class _FakeConfig:
    def __init__(self, names):
        self.servers = [_FakeServer(n) for n in names]


def test_select_server_infers_the_only_server():
    server = select_server(_FakeConfig(["crm"]), server_name=None)
    assert server.name == "crm"


def test_select_server_by_name_among_several():
    server = select_server(_FakeConfig(["crm", "billing"]), server_name="billing")
    assert server.name == "billing"


def test_select_server_requires_name_when_ambiguous():
    with pytest.raises(ConfigError, match="declares 2 servers"):
        select_server(_FakeConfig(["crm", "billing"]), server_name=None)


def test_select_server_unknown_name_raises_config_error():
    with pytest.raises(ConfigError, match="no server named 'nope'"):
        select_server(_FakeConfig(["crm"]), server_name="nope")


def test_handle_sigint_flushes_open_trajectory_and_exits(tmp_path):
    """Verifies handle_sigint's real behavior at the Python level —
    recorder.close() correctly flushes an IN-PROGRESS trajectory
    (TrajectoryEnd, not just SessionStart), status.finish() runs, and
    exit_fn is called with 0 — without depending on OS signal delivery,
    which this fix's own investigation found unreliable in a sandboxed
    shell environment (see handle_sigint's docstring for the full
    investigation). exit_fn is mocked so this test can't kill itself.
    """
    from mcp.shared.message import SessionMessage
    from mcp_types import JSONRPCRequest, JSONRPCResponse

    from mcp_drifter.record.proxy import Direction
    from mcp_drifter.record.writer import SessionRecorder

    runs_dir, raw_dir = tmp_path / "runs", tmp_path / "raw"
    recorder = SessionRecorder(session_dir=runs_dir, raw_dir=raw_dir, server_name="fake")

    # Drive a real tools/call request+response through the recorder
    # directly, opening a trajectory — simulating a session that's live
    # (not idle-empty) when Ctrl+C fires.
    request = JSONRPCRequest(jsonrpc="2.0", id=1, method="tools/call", params={"name": "add", "arguments": {"a": 1, "b": 2}})
    response = JSONRPCResponse(jsonrpc="2.0", id=1, result={"content": [], "structuredContent": {"result": 3}})
    recorder.observe(Direction.AGENT_TO_SERVER, SessionMessage(request))
    recorder.observe(Direction.SERVER_TO_AGENT, SessionMessage(response))

    status_stream = io.StringIO()
    status = LiveStatus(status_stream)
    exit_calls = []

    handle_sigint(recorder, status, status_stream, exit_fn=lambda code: exit_calls.append(code))

    assert exit_calls == [0]  # exit_fn called exactly once, with 0
    assert "stopping (Ctrl+C)" in status_stream.getvalue()

    jsonl_files = list(runs_dir.glob("*.jsonl"))
    assert len(jsonl_files) == 1
    records = list(read_session(jsonl_files[0]))

    call_records = [r for r in records if isinstance(r, ToolCall)]
    assert len(call_records) == 1

    # The in-progress trajectory must be flushed, not silently lost —
    # this is exactly what a hang (the bug this fix addresses) would
    # have prevented, since close_all() would never run.
    trajectory_ends = [r for r in records if isinstance(r, TrajectoryEnd)]
    assert len(trajectory_ends) == 1
    assert trajectory_ends[0].call_seqs == [call_records[0].seq]

    handle_sigint(recorder, status, status_stream, exit_fn=lambda code: exit_calls.append(code))  # rapid double Ctrl+C: must be a no-op, not raise or re-fire
    assert exit_calls == [0] and list(read_session(jsonl_files[0])) == records


# --- integration: real subprocess, real recording, stdout safety ----------


@pytest.mark.anyio
async def test_observe_records_a_session_and_keeps_status_off_stdout(tmp_path):
    runs_dir = tmp_path / "runs"
    config_path = _drifter_yaml(tmp_path, runs_dir, [("fake", [sys.executable, FIXTURE_SERVER])])
    stderr_path = tmp_path / "stderr.log"

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_drifter.cli", "observe", "--config", str(config_path), "--server", "fake"],
    )

    with stderr_path.open("w", encoding="utf-8") as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with _tap_reads(read) as (tapped_read, parse_errors):
                async with ClientSession(tapped_read, write) as session:
                    await session.initialize()
                    await session.call_tool("add", {"a": 1, "b": 2})
                    await session.call_tool("echo", {"payload": {"x": 1}})

    # A stray status line landing on stdout would surface here as a
    # parse-error entry — not just as a failed call above.
    assert parse_errors == []

    # Recording actually happened.
    jsonl_files = list(runs_dir.glob("*.jsonl"))
    assert len(jsonl_files) == 1
    records = list(read_session(jsonl_files[0]))
    call_records = [r for r in records if isinstance(r, ToolCall)]
    assert {c.tool_name for c in call_records} == {"add", "echo"}

    # Live feedback landed on stderr, with the counts F-09 asks for.
    stderr_text = stderr_path.read_text(encoding="utf-8")
    assert "trajectories:" in stderr_text
    assert "calls: 2" in stderr_text  # final state: both calls counted
    assert "errors: 0" in stderr_text


@pytest.mark.anyio
async def test_observe_env_override_keeps_the_real_dot_drifter_untouched(tmp_path):
    """DRIFTER_RUNS_DIR/DRIFTER_RAW_DIR must take precedence over
    drifter.yaml's record.dir, exactly like record/__main__.py already
    does — found missing during Gate 0 item 5's dogfood-pairing
    verification, where a smoke test's session data landed in the repo's
    real .drifter/ instead of a scratch directory because run_observe()
    had no override at all.

    drifter.yaml here deliberately does NOT set record.dir, so it falls
    back to the real ".drifter/runs" default relative to cwd (repo root,
    since the subprocess isn't given an explicit cwd) — the exact
    scenario that leaked before. The real .drifter/runs and .drifter/raw
    are snapshotted before and compared after, rather than assumed empty
    or nonexistent: by the time this test runs, real trial data may
    already be sitting there, and this test must neither be confused by
    it nor, especially, ever delete or overwrite it.
    """
    repo_root = Path(__file__).resolve().parents[2]
    real_runs_dir = repo_root / ".drifter" / "runs"
    real_raw_dir = repo_root / ".drifter" / "raw"

    def _snapshot(path: Path) -> set[str]:
        return {p.name for p in path.iterdir()} if path.exists() else set()

    before_runs, before_raw = _snapshot(real_runs_dir), _snapshot(real_raw_dir)

    config_lines = [
        "version: 1",
        "servers:",
        "  - name: fake",
        f"    command: ['{sys.executable}', '{FIXTURE_SERVER}']",
        # No `record:` block at all — must fall back to the real
        # ".drifter/runs" default, which the env vars below must override.
    ]
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text("\n".join(config_lines) + "\n", encoding="utf-8")

    scratch_runs, scratch_raw = tmp_path / "scratch_runs", tmp_path / "scratch_raw"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_drifter.cli", "observe", "--config", str(config_path), "--server", "fake"],
        env={"DRIFTER_RUNS_DIR": str(scratch_runs), "DRIFTER_RAW_DIR": str(scratch_raw)},
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await session.call_tool("add", {"a": 1, "b": 2})

    # Positive check: the override actually worked.
    assert len(list(scratch_runs.glob("*.jsonl"))) == 1
    assert len(list(scratch_raw.glob("*.frames"))) == 1

    # Negative check: the real path is exactly as it was before — no
    # new files, and nothing pre-existing (e.g. real trial data)
    # disturbed.
    assert _snapshot(real_runs_dir) == before_runs
    assert _snapshot(real_raw_dir) == before_raw


def test_run_observe_raises_actionable_config_error_for_a_bad_server_command(tmp_path):
    """Found empirically, not assumed: `drifter observe` against a bad
    server command previously crashed with a raw ~40-line Python
    traceback (FileNotFoundError from deep inside anyio/asyncio/
    subprocess), while `drifter doctor` already handles the identical
    failure actionably. Confirmed as a real inconsistency before fixing
    it -- `run_observe` now wraps the same OSError `_check_server` in
    cli/doctor.py already catches, into the same `ConfigError` every
    other subcommand's config/connectivity failure already surfaces as
    (cli/app.py's existing `except ConfigError` handling picks this up
    for free, no dispatch change needed)."""
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\nservers:\n  - name: bad\n    command: ['this-executable-does-not-exist-anywhere-xyz']\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="this-executable-does-not-exist-anywhere-xyz"):
        run_observe(config_path=config_path, server_name="bad", status_stream=io.StringIO())


def test_run_observe_raises_actionable_config_error_for_an_unreachable_url(tmp_path):
    """F-39's own version of the bug directly above: a `url`-configured
    server that can't be reached must surface the same kind of actionable
    ConfigError, not a raw ExceptionGroup traceback. Confirmed empirically
    before writing the fix this locks in, not assumed: `streamable_http_
    client` doesn't fail synchronously at connect, only once a real
    request is attempted, and the underlying `httpx2.ConnectError` arrives
    wrapped in an ExceptionGroup (PEP 654) -- `run_observe`'s `except*`
    clause has to actually unwrap it, or this raises the wrong thing
    entirely (an unhandled ExceptionGroup, not a ConfigError).
    """
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        # Port 1 is a real, always-unassigned low port -- a genuine,
        # fast-failing connection refusal, not a slow DNS timeout that
        # would make this test flaky/slow.
        "version: 1\nservers:\n  - name: bad\n    url: http://127.0.0.1:1/mcp\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="127.0.0.1:1"):
        run_observe(config_path=config_path, server_name="bad", status_stream=io.StringIO())


@pytest.fixture
def anyio_backend():
    return "asyncio"

def test_sigint_stops_stdio_server_that_ignores_eof(tmp_path):
    heartbeat = tmp_path / "heartbeat"
    stop = tmp_path / "stop"
    closed = tmp_path / "transport-closed"
    # This stand-in deliberately ignores stdin and can exit on its own during
    # test cleanup, including when observe leaves it alive.
    child = """
from pathlib import Path
import sys, time
heartbeat, stop = map(Path, sys.argv[1:])
deadline = time.monotonic() + 20
while not stop.exists() and time.monotonic() < deadline:
    with heartbeat.open("ab") as stream:
        stream.write(b".")
    time.sleep(0.05)
"""
    config = tmp_path / "drifter.yaml"
    config.write_text(yaml.safe_dump({
        "version": 1,
        "servers": [{"name": "stubborn", "command": [sys.executable, "-c", child, str(heartbeat), str(stop)]}],
    }), encoding="utf-8")
    driver = """
from contextlib import asynccontextmanager
from pathlib import Path
import signal, sys
import anyio
from mcp_drifter.cli import observe
from mcp_drifter.record import proxy

config, heartbeat, closed = map(Path, sys.argv[1:])
run = anyio.run
stdio_client = proxy.stdio_client

@asynccontextmanager
async def track_upstream(server):
    async with stdio_client(server) as streams:
        yield streams
    closed.touch()

proxy.stdio_client = track_upstream

def run_with_interrupt(func, *args):
    async def send_sigint():
        with anyio.fail_after(8):
            while not heartbeat.exists() or heartbeat.stat().st_size < 3:
                await anyio.sleep(0.05)
        signal.raise_signal(signal.SIGINT)

    async def wrapper():
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(send_sigint)
            await func(*args)

    run(wrapper)

observe.anyio.run = run_with_interrupt
observe.run_observe(config)
"""
    with (tmp_path / "observe.stderr").open("wb") as stderr:
        with subprocess.Popen([sys.executable, "-c", driver, str(config), str(heartbeat), str(closed)],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=stderr) as observe:
            try:
                assert observe.wait(timeout=12) == 0
                assert closed.exists(), "observe exited before the SDK shut down the upstream"
                size = heartbeat.stat().st_size
                assert size >= 3
                time.sleep(0.5)
                assert heartbeat.stat().st_size == size, "upstream still running after Ctrl+C"
            finally:
                stop.touch()
                if observe.poll() is None:
                    observe.kill()

    (recording,) = (tmp_path / ".drifter" / "runs").glob("*.jsonl")
    assert [record.record_type for record in read_session(recording)] == ["session_start", "session_end"]


def test_observe_refuses_an_unset_env_reference_before_recording_anything(tmp_path, monkeypatch):
    """F-58: a server's `${VAR}` env is resolved before the recorder exists, so a missing variable leaves no session
    behind and names the variable, never a value."""
    from mcp_drifter.cli.config import ConfigError
    from mcp_drifter.cli.observe import run_observe

    monkeypatch.delenv("DRIFTER_TEST_UNSET_KEY", raising=False)
    monkeypatch.delenv("DRIFTER_RUNS_DIR", raising=False)
    monkeypatch.delenv("DRIFTER_RAW_DIR", raising=False)
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\nservers:\n  - name: s\n    command: [python, server.py]\n"
        "    env: {API_KEY: '${DRIFTER_TEST_UNSET_KEY}'}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match=r"needs \$DRIFTER_TEST_UNSET_KEY \(for API_KEY\)"):
        run_observe(config_path=config_path, status_stream=io.StringIO())
    assert not (tmp_path / ".drifter").exists()


# Claude Code ends a stdio MCP server with SIGINT, then SIGTERM 100 ms later (measured in the Gate 4 second-user
# run with a signal-logging wrapper around `drifter observe`). This upstream takes a second to exit after EOF,
# as an `npx`/`uvx`-launched server can, so the SIGTERM always lands while observe is still stopping it.
_SLOW_EXIT_SERVER = r"""
import json, sys, time
def reply(id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": id, "result": result}) + "\n"); sys.stdout.flush()
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        reply(msg["id"], {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}},
                          "serverInfo": {"name": "slow-exit", "version": "1"}})
    elif msg.get("method") == "tools/list":
        reply(msg["id"], {"tools": [{"name": "get_total", "inputSchema": {"type": "object"}}]})
    elif msg.get("method") == "tools/call":
        reply(msg["id"], {"content": [{"type": "text", "text": "1240"}], "isError": False})
time.sleep(1.0)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal delivery to a child process")
def test_observe_flushes_the_session_when_the_agent_sends_sigint_then_sigterm(tmp_path):
    """Gate 4 second-user run: every session `claude -p` recorded held only `session_start`,
    `tools_list` and `tool_call` records, with no `trajectory_end` and no `session_end`, so
    `drifter tasks mine` found no trajectories at all. Claude Code's SIGTERM arrived while
    observe was still stopping the upstream server, before the recording was flushed, and
    observe had no SIGTERM handler.

    Timed, per CLAUDE.md's shutdown-path rule: observe must exit promptly, not only flush.
    """
    import json
    import os
    import signal

    config = tmp_path / "drifter.yaml"
    config.write_text(yaml.safe_dump({
        "version": 1,
        "servers": [{"name": "slow", "command": [sys.executable, "-c", _SLOW_EXIT_SERVER]}],
    }), encoding="utf-8")
    frames = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "agent", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_total", "arguments": {}}},
    ]
    with subprocess.Popen(
        [sys.executable, "-m", "mcp_drifter.cli", "observe", "--config", str(config), "--server", "slow"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=tmp_path,
    ) as observe:
        try:
            for frame in frames:
                observe.stdin.write((json.dumps(frame) + "\n").encode())
                observe.stdin.flush()
                if "id" in frame:
                    assert json.loads(observe.stdout.readline())["id"] == frame["id"]
            # The agent's stdin stays open, as it does when Claude Code signals its servers.
            started = time.monotonic()
            os.kill(observe.pid, signal.SIGINT)
            time.sleep(0.1)
            os.kill(observe.pid, signal.SIGTERM)
            exit_code = observe.wait(timeout=10)
            elapsed = time.monotonic() - started
        finally:
            if observe.poll() is None:
                observe.kill()

    assert exit_code == 0
    assert elapsed < 5.0, f"observe took {elapsed:.1f}s to stop"
    (recording,) = (tmp_path / ".drifter" / "runs").glob("*.jsonl")
    records = list(read_session(recording))
    assert [record.record_type for record in records] == [
        "session_start", "tools_list", "tool_call", "trajectory_end", "session_end"
    ]
    call = next(r for r in records if isinstance(r, ToolCall))
    assert next(r for r in records if isinstance(r, TrajectoryEnd)).call_seqs == [call.seq]
