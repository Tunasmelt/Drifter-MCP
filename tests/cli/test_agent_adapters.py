"""F-57 (v1.5 P3): built-in agent adapters. `agent: claude-code` runs Claude Code against the replay proxy with no
hand-written wrapper.

The flag test below is the pinned contract FEATURES F-57 asks for: every flag was checked against Claude Code's
CLI reference (https://code.claude.com/docs/en/cli-reference) and permission-rule docs
(https://code.claude.com/docs/en/permissions) on 2026-12-02, not written from memory. If Claude Code renames or
drops one, re-check the docs and update the adapter and this test together.
"""

import json

import pytest

from mcp_drifter.cli.agent_adapters import PROXY_URL_TOKEN, AdapterError, adapter_command, adapter_workspace_files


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


# Gemini CLI: checked 2026-12-14 against https://geminicli.com/docs/cli/cli-reference (flags),
# .../docs/reference/configuration (settings files, `${VAR}` in settings, tools.exclude, skills.enabled),
# .../docs/tools/mcp-server (mcpServers.<name>.httpUrl, trust), .../docs/reference/tools (built-in tool names) and
# .../docs/cli/trusted-folders (--skip-trust). Gemini takes an MCP server only from a settings file, so the adapter
# writes the project settings file into the agent's own temp working directory; the URL reaches it through the
# environment variable http mode already sets.
GEMINI_BUILT_IN_TOOLS = [
    "run_shell_command",
    "glob", "grep_search", "search_file_content", "list_directory", "read_file", "read_many_files", "replace",
    "write_file",
    "ask_user", "write_todos",
    "tracker_create_task", "tracker_update_task", "tracker_get_task", "tracker_list_tasks", "tracker_add_dependency",
    "tracker_visualize", "update_topic",
    "list_mcp_resources", "read_mcp_resource",
    "activate_skill", "get_internal_docs",
    "enter_plan_mode", "exit_plan_mode",
    "complete_task",
    "google_web_search", "web_fetch",
]


def test_gemini_command_is_pinned_flag_for_flag():
    assert adapter_command("gemini", server_name="orders", executable=None) == [
        "gemini",
        "-p", "{task.prompt}",  # --prompt: "Forces non-interactive mode"
        "--skip-trust",  # trust the temp workspace for this session, so its settings file is read
        "--extensions", "none",  # "Use the special term `gemini -e none` to disable all extensions"
        "--allowed-mcp-server-names", "orders",  # the user's own MCP servers stay unconnected
    ]


def test_gemini_workspace_settings_are_pinned():
    files = adapter_workspace_files("gemini", server_name="orders", env_var="DRIFTER_PROXY_URL")
    assert list(files) == [".gemini/settings.json"]
    assert json.loads(files[".gemini/settings.json"]) == {
        # httpUrl: streamable HTTP; trust: "bypasses all tool call confirmations for this server"
        "mcpServers": {"orders": {"httpUrl": "${DRIFTER_PROXY_URL}", "trust": True}},
        # every built-in tool the tools reference lists, so the server under test is the agent's only way to act
        "tools": {"exclude": GEMINI_BUILT_IN_TOOLS},
        "skills": {"enabled": False},
    }


def test_only_gemini_writes_workspace_files():
    assert adapter_workspace_files("claude-code", server_name="orders", env_var="DRIFTER_PROXY_URL") == {}
    assert adapter_workspace_files("codex", server_name="orders", env_var="DRIFTER_PROXY_URL") == {}


def test_gemini_settings_follow_a_custom_env_var():
    files = adapter_workspace_files("gemini", server_name="orders", env_var="MY_URL")
    assert json.loads(files[".gemini/settings.json"])["mcpServers"]["orders"]["httpUrl"] == "${MY_URL}"


@pytest.mark.parametrize("name", ["my server", "a,b", "", "x/y", "q\"t"])
def test_a_server_name_gemini_cannot_address_is_a_config_error(name):
    with pytest.raises(AdapterError, match="agent: gemini cannot address server"):
        adapter_command("gemini", server_name=name, executable=None)
