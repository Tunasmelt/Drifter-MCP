"""`drifter observe` exits 4, promptly, when a `url` upstream cannot be reached while the agent holds stdin open.

Recorded as pre-existing and not fixed by F-41 (tests/auth/test_observe_rejection.py's docstring): a connection
error in a request's POST escapes the SDK transport's task group, and unwinding then waits on the agent-side stdin
read, which cancellation cannot interrupt. The agent got no answer and `observe` never exited. Same root cause, same
fix as a rejected credential: the HTTP client reports the failure where it happens, and observe flushes and exits.

Timed, in a real process (the CLAUDE.md shutdown-hang rule): an in-process hang would hang the test run.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]  # nothing listens here once the socket is closed


def test_observe_exits_4_promptly_when_the_url_upstream_refuses_connections(tmp_path):
    config = tmp_path / "drifter.yaml"
    config.write_text(
        f"version: 1\nservers:\n  - name: dead\n    url: http://127.0.0.1:{_closed_port()}/mcp\n", encoding="utf-8"
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "mcp_drifter.cli", "observe", "--config", str(config), "--server", "dead"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    initialize = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "agent", "version": "1"}},
    }
    started = time.monotonic()
    try:
        process.stdin.write((json.dumps(initialize) + "\n").encode())
        process.stdin.flush()  # and the agent keeps stdin open, as a real agent does
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            raise AssertionError("observe was still running 20 s after the upstream refused the connection") from None
        elapsed = time.monotonic() - started
        stderr = process.stderr.read().decode()
    finally:
        if process.poll() is None:
            process.kill()
        process.stdin.close()
        process.wait(timeout=10)

    assert process.returncode == 4, stderr
    assert "could not connect to" in stderr and "ConnectError" in stderr, stderr
    assert elapsed < 15, f"took {elapsed:.1f}s"
    sessions = list((tmp_path / ".drifter" / "runs").glob("*.jsonl"))
    assert len(sessions) == 1, "the recording must be flushed before exiting"


# --- the report is narrow on purpose: only an agent request that can never be answered ---------------------------

import httpx2  # noqa: E402
import pytest  # noqa: E402

from mcp_drifter.cli.upstream import UpstreamUnreachable, _ReportingClient  # noqa: E402

URL = "http://127.0.0.1:9/mcp"


def _client(error: Exception, reports: list) -> _ReportingClient:
    def fail(request):
        raise error

    return _ReportingClient(on_unreachable=reports.append, server_url=URL, transport=httpx2.MockTransport(fail))


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
@pytest.mark.parametrize(
    "method, url, error, reported",
    [
        ("POST", URL, httpx2.ConnectError("refused"), True),
        ("POST", URL, httpx2.ConnectTimeout("slow"), True),
        ("GET", URL, httpx2.ConnectError("refused"), False),  # the SDK's SSE listen stream: the SDK's business
        ("POST", "https://auth.example.com/token", httpx2.ConnectError("refused"), False),  # not the MCP endpoint
        ("POST", URL, httpx2.ReadTimeout("idle"), False),  # connected and then slow: not unreachable
    ],
)
async def test_only_a_post_to_the_endpoint_that_cannot_connect_is_reported(anyio_backend, method, url, error, reported):
    reports: list = []
    async with _client(error, reports) as client:
        with pytest.raises(type(error)):  # always re-raised: the report never swallows the error
            await client.request(method, url)
    assert [type(r) for r in reports] == ([UpstreamUnreachable] if reported else [])
    if reported:
        assert str(reports[0]).startswith("could not connect to http://127.0.0.1:9/mcp (")
