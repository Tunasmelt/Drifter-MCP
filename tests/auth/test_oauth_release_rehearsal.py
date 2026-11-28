"""Exercise the F-47 release gate through the installed Drifter CLI."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import anyio
import pytest
import yaml
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from canary_scan import assert_no_leaks, scan_text, scan_tree
from mcp_drifter.auth.identity import CANONICAL_CLIENT_METADATA_URL
from mcp_drifter.auth.storage import TokenStore
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import SessionStart, ToolCall
from oauth_server import PREREGISTERED_CLIENT_ID, FixtureConfig, FixtureTool, serve_oauth_fixture
from test_auth_cli import (
    CLI, _browse, _config_base, _env, _finish, _oauth_config, _read_authorization_url, _run, _start_login,
)
from test_observe_bearer_e2e import INITIALIZE, _observe_until_exit

AGENT = """
import os
import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

async def main():
    async with streamable_http_client(os.environ["DRIFTER_PROXY_URL"]) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            tool = next(tool for tool in tools.tools if tool.name == "get_item")
            parameter = next(iter(tool.input_schema["properties"]))
            result = await session.call_tool(tool.name, {parameter: "sample"})
            assert not result.is_error

anyio.run(main)
"""


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _cli_login(tmp_path, config):
    process = await _start_login(tmp_path, config)
    try:
        url, early = await _read_authorization_url(process)
        await _browse(url)
        code, stdout, stderr = await _finish(process)
        assert code == 0, (stdout, stderr)
        return parse_qs(urlparse(url).query)["client_id"][0], "\n".join([*early, stdout, stderr])
    finally:
        if process.returncode is None:
            process.kill()
        await process.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("registration", ["preregistered", "cimd", "dcr"])
async def test_installed_cli_oauth_canary_and_offline_replay(tmp_path, registration):
    fixture = FixtureConfig(registration=registration, tools=(FixtureTool("get_item", "read", "item_id"),))
    captured = {}
    async with serve_oauth_fixture(fixture) as handle:
        if registration == "cimd":
            document = Path(__file__).resolve().parents[2] / "website/public/oauth/client-metadata.json"
            handle.state.publish_client_document(
                CANONICAL_CLIENT_METADATA_URL, json.loads(document.read_text(encoding="utf-8"))
            )
        extra = f"      client_id: {PREREGISTERED_CLIENT_ID}\n" if registration == "preregistered" else ""
        config = _oauth_config(tmp_path, handle.mcp_url, extra)
        project = config.parent
        env = _env(tmp_path)
        client_id, captured["login"] = await _cli_login(tmp_path, config)
        if registration == "preregistered":
            assert client_id == PREREGISTERED_CLIENT_ID and handle.state.registrations == 0
        elif registration == "cimd":
            assert client_id == CANONICAL_CLIENT_METADATA_URL and handle.state.registrations == 0
        else:
            assert handle.state.registrations == 1

        store = TokenStore("remote-crm", handle.mcp_url, base_dir=_config_base(tmp_path), backend="file")
        tokens = await store.get_tokens()
        assert tokens is not None and tokens.refresh_token
        await store.set_tokens(tokens, issued_at=time.time() - 7200)

        stderr_path = project / "observe.stderr"
        params = StdioServerParameters(
            command=CLI[0], args=[*CLI[1:], "observe", "--config", str(config)], env=env, cwd=str(project),
        )
        with stderr_path.open("w", encoding="utf-8") as stderr, anyio.fail_after(60):
            async with stdio_client(params, errlog=stderr) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    reply = await session.call_tool("get_item", {"item_id": "sample"})
                    assert not reply.is_error
                    captured["agent"] = repr((listed, reply))

        assert handle.state.token_grants == ["authorization_code", "refresh_token"]
        refreshed = await store.get_tokens()
        assert refreshed is not None and refreshed.access_token != tokens.access_token
        assert refreshed.refresh_token and refreshed.refresh_token != tokens.refresh_token
        corpus, = (project / ".drifter/runs").glob("*.jsonl")
        records = list(read_session(corpus))
        start = next(record for record in records if isinstance(record, SessionStart))
        assert (start.environment.auth_type, start.environment.granted_scopes) == ("oauth", ["read"])
        assert [record.tool_name for record in records if isinstance(record, ToolCall)] == ["get_item"]

        for status in (401, 403):
            handle.state.force_status(status)
            code, stdout, stderr, elapsed = await _observe_until_exit(config, env, INITIALIZE)
            assert code == 4 and str(status) in stderr, stderr
            assert elapsed < 15
            captured[f"observe {status}"] = stdout + stderr
        # Neither rejection may start a second interactive login or exchange a token.
        assert handle.state.token_grants == ["authorization_code", "refresh_token"]
        secrets = handle.state.all_secrets()

    # The upstream listener has stopped, and replay has no stored credential.
    status = _run(tmp_path, "status", config=config)
    assert status.returncode == 0 and "logged in   : yes" in status.stdout
    captured["status"] = status.stdout + status.stderr
    logout = _run(tmp_path, "logout", "remote-crm", config=config)
    assert logout.returncode == 0 and await store.get_tokens() is None
    captured["logout"] = logout.stdout + logout.stderr

    agent = project / "agent.py"
    agent.write_text(AGENT, encoding="utf-8")
    settings = yaml.safe_load(config.read_text(encoding="utf-8"))
    settings["agent"] = {"mode": "http", "command": [CLI[0], str(agent)]}
    settings["tasks"] = [{"id": "oauth-e2e", "prompt": "Look up a fixture item", "assert": {"calls": ["get_item"], "no_errors": True}}]
    config.write_text(yaml.safe_dump(settings), encoding="utf-8")
    replay = subprocess.run(
        [*CLI, "run", "--config", str(config), "--fixture", str(corpus), "--server", "remote-crm",
         "--task-id", "oauth-e2e", "--operator", "parameter_rename", "--repeats", "1", "--no-adaptive", "--yes"],
        cwd=project, env=env, capture_output=True, text=True, timeout=60,
    )
    assert replay.returncode == 0, replay.stdout + replay.stderr
    captured["replay"] = replay.stdout + replay.stderr
    for arm, argument, tier in (("baseline", "item_id", "exact"), ("mutated", "itemId", "inverse")):
        replayed, = (project / ".drifter/runs/run/oauth-e2e").glob(f"*/{arm}/*.jsonl")
        calls = [record for record in read_session(replayed) if isinstance(record, ToolCall)]
        assert [(call.tool_name, call.arguments, call.match_tier, call.fault) for call in calls] == [
            ("get_item", {argument: "sample"}, tier, False),
        ]
    assert_no_leaks([
        *scan_tree(project, secrets),
        *(leak for label, value in captured.items() for leak in scan_text(label, value, secrets)),
    ])
