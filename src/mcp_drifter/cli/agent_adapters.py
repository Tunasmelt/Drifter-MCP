"""F-57 (v1.5 P3): built-in agent adapters, so `agent: claude-code` runs a real agent with no wrapper script.

An adapter is only an argv: the agent CLI's own documented flags, pointed at the replay proxy. It runs under the
existing http mode (F-38), which serves the proxy on loopback and substitutes `{proxy.url}` into the argv before
spawning, so no extra process, temp file or shutdown path exists here. Every flag is checked against the agent CLI's
current documentation when it is added, never written from memory, and pinned flag for flag in
tests/cli/test_agent_adapters.py with the documentation it was checked against.

This module imports nothing from the rest of drifter: `cli/config.py` imports it to validate `agent:`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

PROXY_URL_TOKEN = "{proxy.url}"
BUILT_IN_ADAPTERS = ("claude-code", "codex")
# The `agent.executable` example shown when an adapter's program is not on PATH.
INSTALL_HINTS = {"claude-code": "[npx, '@anthropic-ai/claude-code']", "codex": "[npx, '@openai/codex']"}

# Claude Code's allow rules glob only after a literal `mcp__<server>__` prefix
# (https://code.claude.com/docs/en/permissions), so the server name has to be one it can address.
_CLAUDE_CODE_SERVER_NAME = re.compile(r"[A-Za-z0-9_-]+")
# Codex reads `-c key=value` with a dotted TOML key path (https://learn.chatgpt.com/codex/cli/reference), so the
# server name has to be a bare TOML key: no dot, quote or space that would split or break the path.
_CODEX_SERVER_NAME = re.compile(r"[A-Za-z0-9_-]+")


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


def adapter_command(adapter: str, server_name: str, executable: Sequence[str] | None) -> list[str]:
    """The argv template for a built-in adapter: `{task.prompt}` and `{proxy.url}` are filled in per run."""
    if adapter == "claude-code":
        return _claude_code(server_name, executable)
    if adapter == "codex":
        return _codex(server_name, executable)
    raise AdapterError(f"{adapter!r} is not a built-in agent adapter; built in: {', '.join(BUILT_IN_ADAPTERS)}")
