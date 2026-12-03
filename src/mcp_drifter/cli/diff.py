"""`drifter diff OLD NEW` (F-65, v1.5 P6): the CLI over `mutate/manifest_diff.py`.

Server-author mode: no agent, no API cost, no network. OLD and NEW are files (a `tools/list` result, a list of tools,
or a recorded session); `--fixture` is the recorded corpus, as for `drifter run`. Exit `0` when no recorded workflow
breaks, `1` when one does (the same "needs attention" code `fixture check` uses), `4` on an unreadable input, `2` on a
usage error.

`--live` (F-66, v1.5 P6): NEW is the `tools/list` of drifter.yaml's server named by `--server`, the version about to
ship. After the MCP handshake (`initialize`, `notifications/initialized`) the only requests are `tools/list`, one per
page; no tool is ever called. The corpus is read first, so a corpus with nothing to check never connects. The fetch is
bounded by `doctor.connectivity_timeout_seconds` (calibration.yaml, a guess like the rest), and the server is torn
down when it runs out.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

import anyio
from mcp import ClientSession, types

from mcp_drifter.cli.config import ConfigError, ServerConfig, load_config, load_project_calibration
from mcp_drifter.cli.observe import select_server
from mcp_drifter.cli.upstream import connect_upstream
from mcp_drifter.mutate.manifest_diff import DiffResult, ManifestError, corpus_calls, diff_manifests, load_manifest
from mcp_drifter.record.schema import ToolDescriptor
from mcp_drifter.replay.corpus import CorpusError, resolve_session_paths


def render_diff(result: DiffResult, old: Path, new: Path | str, server: str) -> str:
    lines = [f"DRIFTER DIFF  {old} -> {new}  (server {server!r})", ""]
    if result.changes:
        lines.append("CHANGES")
        lines += [f"  {change}" for change in result.changes]
    else:
        lines.append("CHANGES    none")
    lines.append("")
    broken_workflows = sum(1 for w in result.workflows if w.breaks)
    lines.append(
        f"WORKFLOWS  {broken_workflows} of {result.sessions} recorded workflow(s) break "
        f"({result.calls_broken} of {result.calls_checked} call(s) checked); {result.calls_at_risk} at risk"
    )
    for workflow in result.workflows:
        lines.append(f"  {workflow.session}")
        lines += [f"    BREAKS   #{c.seq} {c.tool}: {c.reason}" for c in workflow.breaks]
        lines += [f"    AT RISK  #{c.seq} {c.tool}: {c.reason}" for c in workflow.at_risk]
    skipped = []
    if result.calls_not_in_old:
        skipped.append(f"{result.calls_not_in_old} call(s) to a tool OLD does not serve (is OLD the right manifest?)")
    if result.calls_not_observed:
        skipped.append(f"{result.calls_not_observed} call(s) not answered by the real server (replayed, faulted or unanswered)")
    if result.calls_already_invalid:
        skipped.append(f"{result.calls_already_invalid} call(s) already invalid under OLD")
    if result.calls_unchecked:
        skipped.append(f"{result.calls_unchecked} call(s) whose new schema cannot be enforced (external $ref or invalid)")
    if skipped:
        lines += ["", f"NOT BLAMED {'; '.join(skipped)}"]
    return "\n".join(lines) + "\n"


async def _list_tools(server: ServerConfig) -> list[ToolDescriptor]:
    tools: list[ToolDescriptor] = []
    async with connect_upstream(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            cursor: str | None = None
            while True:
                page = await session.list_tools(params=types.PaginatedRequestParams(cursor=cursor) if cursor else None)
                tools += [
                    ToolDescriptor(name=t.name, description=t.description or "", input_schema=t.input_schema or {})
                    for t in page.tools
                ]
                cursor = page.next_cursor
                if not cursor:
                    return tools


def fetch_live_manifest(server: ServerConfig, timeout_seconds: float) -> list[ToolDescriptor]:
    """NEW from the live server: the handshake, then `tools/list` (every page), nothing else. A timeout cancels the
    session, which tears the server down (the transport's own shutdown), so a hung server cannot hang the command."""

    async def bounded() -> list[ToolDescriptor]:
        with anyio.fail_after(timeout_seconds):
            return await _list_tools(server)

    try:
        return anyio.run(bounded)
    except TimeoutError:
        raise ConfigError(f"server {server.name!r} did not answer tools/list within {timeout_seconds:g}s") from None
    except ConfigError:
        raise
    except Exception as exc:  # a server that cannot start, a refused connection, a protocol error
        raise ConfigError(f"could not fetch tools/list from server {server.name!r}: {type(exc).__name__}: {exc}") from None


def run_diff(
    old: Path,
    new: Path | None,
    fixture: Sequence[Path],
    server: str,
    output_stream: TextIO | None = None,
    *,
    live_config: Path | None = None,
) -> int:
    """`new` None and `live_config` set: NEW is fetched live from that config's server named `server` (F-66)."""
    try:
        old_tools = load_manifest(old, server)
        sessions = resolve_session_paths(list(fixture))
        if new is None:
            if live_config is None:
                raise ConfigError("NEW is required unless --live")
            corpus_calls(sessions, server)  # before connecting: nothing to check costs no connection
            config = load_config(live_config, merge_tasks=False)
            target = select_server(config, server)
            timeout = load_project_calibration(live_config).doctor.connectivity_timeout_seconds
            new_tools = fetch_live_manifest(target, timeout)
            new_label: Path | str = f"live tools/list of {server!r}"
        else:
            new_tools = load_manifest(new, server)
            new_label = new
        result = diff_manifests(old_tools, new_tools, sessions, server)
    except (ManifestError, CorpusError) as exc:
        raise ConfigError(str(exc)) from None
    (output_stream or sys.stdout).write(render_diff(result, old, new_label, server))
    return 1 if result.breaking else 0
