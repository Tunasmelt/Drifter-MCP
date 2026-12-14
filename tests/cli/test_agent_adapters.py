"""F-57 (v1.5 P3): built-in agent adapters. `agent: claude-code` runs Claude Code against the replay proxy with no
hand-written wrapper.

The flag test below is the pinned contract FEATURES F-57 asks for: every flag was checked against Claude Code's
CLI reference (https://code.claude.com/docs/en/cli-reference) and permission-rule docs
(https://code.claude.com/docs/en/permissions) on 2026-12-02, not written from memory. If Claude Code renames or
drops one, re-check the docs and update the adapter and this test together.
"""

import json

import pytest

from mcp_drifter.cli.agent_adapters import PROXY_URL_TOKEN, AdapterError, adapter_command


def test_claude_code_command_is_pinned_flag_for_flag():
    command = adapter_command("claude-code", server_name="orders", executable=None)
    assert command == [
        "claude",
        "-p", "{task.prompt}",  # --print: "Print response without interactive mode"
        # --mcp-config: "Load MCP servers from JSON files or strings"; an http entry needs `type` and `url`
        "--mcp-config", '{"mcpServers": {"orders": {"type": "http", "url": "{proxy.url}"}}}',
        # --strict-mcp-config: skip the user's own .mcp.json / ~/.claude.json / plugin servers
        "--strict-mcp-config",
        # --tools "": "Use \"\" to disable all" built-in tools, so the agent can only reach the server under test
        "--tools", "",
        # --allowedTools: allow rules; `mcp__<server>__*` "matches every tool from the <server> server"
        "--allowedTools", "mcp__orders__*",
        # --no-session-persistence: print mode; test sessions are not saved into the user's resumable history
        "--no-session-persistence",
    ]
    assert PROXY_URL_TOKEN == "{proxy.url}"
    assert json.loads(command[4]) == {"mcpServers": {"orders": {"type": "http", "url": "{proxy.url}"}}}


def test_an_executable_override_replaces_only_the_program():
    command = adapter_command("claude-code", server_name="orders", executable=["npx", "@anthropic-ai/claude-code"])
    assert command[:3] == ["npx", "@anthropic-ai/claude-code", "-p"]
    assert command[2:] == adapter_command("claude-code", server_name="orders", executable=None)[1:]


@pytest.mark.parametrize("name", ["my server", "a.b", "", "x/y"])
def test_a_server_name_claude_code_cannot_address_is_a_config_error(name):
    """Allow rules glob only after a literal `mcp__<server>__` prefix: a name outside letters, digits, `_` and `-`
    would make the allow rule match nothing, so every call would be denied and the run would look like a regression."""
    with pytest.raises(AdapterError, match="claude-code"):
        adapter_command("claude-code", server_name=name, executable=None)


# --- agent: codex (F-57's remainder). Every flag checked on 2026-12-14 against the Codex docs, not from memory: ------
# https://learn.chatgpt.com/docs/developer-commands?surface=cli (`codex exec`), .../docs/config-file/config-reference
# (the `-c` keys), .../docs/extend/mcp and .../docs/agent-approvals-security (approval).


def test_codex_command_is_pinned_flag_for_flag():
    command = adapter_command("codex", server_name="orders", executable=None)
    assert command == [
        "codex", "exec",  # "Run Codex non-interactively"
        "--ignore-user-config",  # "Do not load $CODEX_HOME/config.toml. Authentication still uses CODEX_HOME."
        "--ephemeral",  # "Run without persisting session rollout files to disk"
        "--skip-git-repo-check",  # "Allow running outside a Git repository": the agent starts in a fresh temp dir
        "--sandbox", "read-only",  # model-generated commands may not write
        "-c", 'approval_policy="never"',  # "use ... never for non-interactive runs"
        "-c", "features.shell_tool=false",  # "Enable command execution tools": off, the server is the only way to act
        "-c", "features.view_image=false",  # the built-in image viewer, off
        "-c", "features.multi_agent=false",  # spawn_agent and friends, off
        "-c", 'web_search="disabled"',  # '"disabled" to remove the tool'
        "-c", 'mcp_servers.orders.url="{proxy.url}"',  # "Endpoint for an MCP streamable HTTP server"
        "-c", 'mcp_servers.orders.default_tools_approval_mode="approve"',  # this server's tools run without a prompt
        "{task.prompt}",  # PROMPT, positional
    ]


def test_the_codex_proxy_url_is_in_exactly_one_argument():
    """http mode fills `{proxy.url}` into the first argument that holds it, and only that one."""
    command = adapter_command("codex", server_name="orders", executable=None)
    assert [arg for arg in command if PROXY_URL_TOKEN in arg] == ['mcp_servers.orders.url="{proxy.url}"']


def test_a_codex_executable_override_replaces_only_the_program():
    command = adapter_command("codex", server_name="orders", executable=["npx", "@openai/codex"])
    assert command[:3] == ["npx", "@openai/codex", "exec"]
    assert command[2:] == adapter_command("codex", server_name="orders", executable=None)[1:]


@pytest.mark.parametrize("name", ["my server", "a.b", "", "x/y", 'q"t'])
def test_a_server_name_codex_cannot_address_is_a_config_error(name):
    """The name becomes a bare TOML key in `mcp_servers.<name>.url`: a dot would nest it, a space or quote break it."""
    with pytest.raises(AdapterError, match="agent: codex cannot address server"):
        adapter_command("codex", server_name=name, executable=None)
