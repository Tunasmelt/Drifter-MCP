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
BUILT_IN_ADAPTERS = ("claude-code",)

# Claude Code's allow rules glob only after a literal `mcp__<server>__` prefix
# (https://code.claude.com/docs/en/permissions), so the server name has to be one it can address.
_CLAUDE_CODE_SERVER_NAME = re.compile(r"[A-Za-z0-9_-]+")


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


def adapter_command(adapter: str, server_name: str, executable: Sequence[str] | None) -> list[str]:
    """The argv template for a built-in adapter: `{task.prompt}` and `{proxy.url}` are filled in per run."""
    if adapter == "claude-code":
        return _claude_code(server_name, executable)
    raise AdapterError(f"{adapter!r} is not a built-in agent adapter; built in: {', '.join(BUILT_IN_ADAPTERS)}")
