"""F-57 (v1.5 P3): built-in agent adapters, so `agent: claude-code` runs a real agent with no wrapper script.

An adapter is an argv: the agent CLI's own documented flags, pointed at the replay proxy. It runs under the
existing http mode (F-38), which serves the proxy on loopback and substitutes `{proxy.url}` into the argv before
spawning, so no extra process or shutdown path exists here. An agent that takes an MCP server only from a settings
file (gemini) also gets that file, written once into its own temp working directory; it reads the URL from the
environment variable http mode sets, so nothing is written per run. Every flag is checked against the agent CLI's
current documentation when it is added, never written from memory, and pinned flag for flag in
tests/cli/test_agent_adapters.py with the documentation it was checked against.

This module imports nothing from the rest of drifter: `cli/config.py` imports it to validate `agent:`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

PROXY_URL_TOKEN = "{proxy.url}"
BUILT_IN_ADAPTERS = ("claude-code", "codex", "gemini")
# The `agent.executable` example shown when an adapter's program is not on PATH.
INSTALL_HINTS = {
    "claude-code": "[npx, '@anthropic-ai/claude-code']",
    "codex": "[npx, '@openai/codex']",
    "gemini": "[npx, '@google/gemini-cli']",
}

# Claude Code's allow rules glob only after a literal `mcp__<server>__` prefix
# (https://code.claude.com/docs/en/permissions), so the server name has to be one it can address.
_CLAUDE_CODE_SERVER_NAME = re.compile(r"[A-Za-z0-9_-]+")
# Codex reads `-c key=value` with a dotted TOML key path (https://learn.chatgpt.com/codex/cli/reference), so the
# server name has to be a bare TOML key: no dot, quote or space that would split or break the path.
_CODEX_SERVER_NAME = re.compile(r"[A-Za-z0-9_-]+")
# Gemini CLI's --allowed-mcp-server-names is comma-separated and its tool names are `mcp_<server>_<tool>`
# (https://geminicli.com/docs/cli/cli-reference, .../docs/tools/mcp-server), so the same plain set.
_GEMINI_SERVER_NAME = re.compile(r"[A-Za-z0-9_-]+")
# Every built-in tool https://geminicli.com/docs/reference/tools lists (checked 2026-12-14), including the legacy
# alias `search_file_content` and the MCP-resource tools (Drifter replays tools, not resources). A built-in added
# after that date is not excluded until this list is re-checked: SPEC §15 limitation 32.
_GEMINI_BUILT_IN_TOOLS = (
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
)


class AdapterError(ValueError):
    """A configuration the adapter cannot run. `cli/run.py` reports it as a ConfigError (exit 4)."""


def _claude_code(server_name: str, executable: Sequence[str] | None) -> list[str]:
    if not _CLAUDE_CODE_SERVER_NAME.fullmatch(server_name):
        raise AdapterError(
            f"agent: claude-code cannot address server {server_name!r}: Claude Code's tool permissions need a server "
            "name of letters, digits, `_` and `-` only. Rename the server in drifter.yaml (and re-record), or use "
            "`agent.command` with your own wrapper."
        )
    mcp_config = json.dumps({"mcpServers": {server_name: {"type": "http", "url": PROXY_URL_TOKEN}}})
    # Checked 2026-12-02 against https://code.claude.com/docs/en/cli-reference: -p (print, non-interactive);
    # --mcp-config (JSON files or strings); --strict-mcp-config (ignore the user's own MCP servers); --tools ""
    # (disable all built-in tools, so the server under test is the agent's only way to act); --allowedTools with
    # `mcp__<server>__*` (every tool of that server runs without a prompt); --no-session-persistence (print mode:
    # test sessions stay out of the user's resumable history).
    return [
        *(executable or ["claude"]),
        "-p", "{task.prompt}",
        "--mcp-config", mcp_config,
        "--strict-mcp-config",
        "--tools", "",
        "--allowedTools", f"mcp__{server_name}__*",
        "--no-session-persistence",
    ]


def _codex(server_name: str, executable: Sequence[str] | None) -> list[str]:
    if not _CODEX_SERVER_NAME.fullmatch(server_name):
        raise AdapterError(
            f"agent: codex cannot address server {server_name!r}: Codex config overrides need a server name of "
            "letters, digits, `_` and `-` only. Rename the server in drifter.yaml (and re-record), or use "
            "`agent.command` with your own wrapper."
        )
    server = f"mcp_servers.{server_name}"
    # Checked 2026-12-14 against https://learn.chatgpt.com/codex/cli/reference (`codex exec`), .../config-reference,
    # .../mcp and .../security: `exec` (non-interactive); --ignore-user-config (skip $CODEX_HOME/config.toml, so the
    # user's own MCP servers and settings stay out; authentication still uses CODEX_HOME); --ephemeral (no session
    # files written); --skip-git-repo-check (the agent runs in an empty temp dir, not a repo); --sandbox read-only
    # (no file writes; there is no switch that removes the patch tool itself); `-c` values parse as TOML:
    # approval_policy "never" (no prompt can block a run), features.shell_tool / view_image / multi_agent false and
    # web_search "disabled" (so the server under test is the agent's only way to act), and the server itself as
    # mcp_servers.<id>.url with default_tools_approval_mode "approve" (its tools run without a prompt).
    # Codex still asks before a tool that advertises a destructive annotation, and under approval "never" that ask
    # is rejected: SPEC §15 limitation 31.
    return [
        *(executable or ["codex"]),
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--skip-git-repo-check",
        "--sandbox", "read-only",
        "-c", 'approval_policy="never"',
        "-c", "features.shell_tool=false",
        "-c", "features.view_image=false",
        "-c", "features.multi_agent=false",
        "-c", 'web_search="disabled"',
        "-c", f'{server}.url="{PROXY_URL_TOKEN}"',
        "-c", f'{server}.default_tools_approval_mode="approve"',
        "{task.prompt}",
    ]


def _gemini(server_name: str, executable: Sequence[str] | None) -> list[str]:
    if not _GEMINI_SERVER_NAME.fullmatch(server_name):
        raise AdapterError(
            f"agent: gemini cannot address server {server_name!r}: Gemini CLI needs a server name of letters, "
            "digits, `_` and `-` only. Rename the server in drifter.yaml (and re-record), or use `agent.command` "
            "with your own wrapper."
        )
    # Checked 2026-12-14 against https://geminicli.com/docs/cli/cli-reference and .../docs/cli/trusted-folders:
    # -p (--prompt: "Forces non-interactive mode"); --skip-trust (trust the workspace for this session, so the
    # project settings below are read even with folder trust on); --extensions none (no extensions); and
    # --allowed-mcp-server-names (only the server under test connects, not the user's own). Gemini takes an MCP
    # server only from a settings file: see `_gemini_settings`.
    return [
        *(executable or ["gemini"]),
        "-p", "{task.prompt}",
        "--skip-trust",
        "--extensions", "none",
        "--allowed-mcp-server-names", server_name,
    ]


def _gemini_settings(server_name: str, env_var: str) -> str:
    # Checked 2026-12-14 against https://geminicli.com/docs/reference/configuration and .../docs/tools/mcp-server:
    # the project settings file `.gemini/settings.json` overrides user settings; its strings expand `${VAR}` from
    # the environment, so the URL http mode puts under `env_var` reaches it with no file per run; `httpUrl` is a
    # streamable-HTTP server and `trust` "bypasses all tool call confirmations for this server"; `tools.exclude`
    # removes built-in tools from discovery; `skills.enabled` false turns off Agent Skills.
    return json.dumps({
        "mcpServers": {server_name: {"httpUrl": f"${{{env_var}}}", "trust": True}},
        "tools": {"exclude": list(_GEMINI_BUILT_IN_TOOLS)},
        "skills": {"enabled": False},
    }, indent=2)


def adapter_workspace_files(adapter: str, server_name: str, env_var: str) -> dict[str, str]:
    """Files a built-in adapter needs in the agent's own temp working directory, by relative path."""
    if adapter == "gemini":
        return {".gemini/settings.json": _gemini_settings(server_name, env_var)}
    return {}


def adapter_command(adapter: str, server_name: str, executable: Sequence[str] | None) -> list[str]:
    """The argv template for a built-in adapter: `{task.prompt}` and `{proxy.url}` are filled in per run."""
    if adapter == "claude-code":
        return _claude_code(server_name, executable)
    if adapter == "codex":
        return _codex(server_name, executable)
    if adapter == "gemini":
        return _gemini(server_name, executable)
    raise AdapterError(f"{adapter!r} is not a built-in agent adapter; built in: {', '.join(BUILT_IN_ADAPTERS)}")
