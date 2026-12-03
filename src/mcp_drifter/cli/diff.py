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
from pydantic import ValidationError

from mcp_drifter.cli.config import ConfigError, ServerConfig, load_config, load_project_calibration
from mcp_drifter.cli.observe import select_server
from mcp_drifter.auth.errors import UpstreamAuthRejected
from mcp_drifter.cli.upstream import connect_upstream
from mcp_drifter.mutate.manifest_diff import (
    DiffResult,
    ManifestError,
    corpus_calls,
    diff_manifests,
    load_manifest,
)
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


def _leaf(exc: BaseException) -> BaseException:
    """The first real error inside the SDK's (possibly nested) exception groups: the message a user can act on."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


async def _list_tools(server: ServerConfig, phase: list[str]) -> list[ToolDescriptor]:
    """The handshake, then `tools/list` until there is no `nextCursor`. A repeated cursor stops at once (found by
    audit: a server repeating it got thousands of requests until the timeout). The SDK checks each result against the
    negotiated MCP schema before returning it; a result it rejects (a tool with no `inputSchema`) is reported as such,
    since any SDK-based agent rejects it too. The file loader is more lenient (it reads a missing schema as `{}`)
    because a hand-edited manifest is not a protocol message."""
    tools: list[ToolDescriptor] = []
    seen: set[str] = set()
    async with connect_upstream(server) as (read, write):
        async with ClientSession(read, write) as session:
            phase[0] = "initialize"
            await session.initialize()
            cursor: str | None = None
            page = 1
            while True:
                phase[0] = "tools/list" if page == 1 else f"tools/list (page {page})"
                params = types.PaginatedRequestParams(cursor=cursor) if cursor else None
                result = await session.list_tools(params=params)
                tools += [
                    ToolDescriptor(name=t.name, description=t.description or "", input_schema=t.input_schema or {})
                    for t in result.tools
                ]
                next_cursor = result.next_cursor
                if not next_cursor:
                    return tools
                if next_cursor in seen:
                    raise ManifestError(
                        f"server {server.name!r} repeated tools/list cursor {next_cursor!r}; its pagination never ends"
                    )
                seen.add(next_cursor)
                cursor = next_cursor
                page += 1


def fetch_live_manifest(server: ServerConfig, timeout_seconds: float) -> list[ToolDescriptor]:
    """NEW from the live server: the handshake, then `tools/list` (every page), nothing else. One budget covers the
    whole fetch (start, handshake, every page). Running out cancels the session, which tears the server down (the
    transport's own shutdown), so a hung server cannot hang the command. Errors arrive wrapped in the SDK's task
    groups; the innermost one is what is reported (found by audit: it printed `ExceptionGroup: unhandled errors`)."""
    phase = ["connect"]

    async def bounded() -> list[ToolDescriptor] | None:
        with anyio.move_on_after(timeout_seconds):
            return await _list_tools(server, phase)
        return None

    try:
        tools = anyio.run(bounded)
    except BaseException as exc:  # noqa: BLE001 -- unwrapped below; KeyboardInterrupt/SystemExit pass through
        leaf = _leaf(exc)
        if isinstance(leaf, (KeyboardInterrupt, SystemExit)):
            raise leaf from None
        if isinstance(leaf, (ConfigError, ManifestError, UpstreamAuthRejected)):
            raise ConfigError(str(leaf)) from None
        if isinstance(leaf, ValidationError) and leaf.errors():
            first = leaf.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            raise ConfigError(
                f"server {server.name!r} answered {phase[0]} with a result the MCP schema rejects "
                f"({where}: {first['msg']}); an MCP client rejects it too"
            ) from None
        raise ConfigError(
            f"could not fetch tools/list from server {server.name!r}: {type(leaf).__name__}: {leaf}"
        ) from None
    if tools is None:
        if phase[0] == "connect":
            raise ConfigError(f"could not connect to server {server.name!r} within {timeout_seconds:g}s")
        raise ConfigError(f"server {server.name!r} did not answer {phase[0]} within {timeout_seconds:g}s")
    return tools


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
            corpus = corpus_calls(sessions, server)  # before connecting: nothing to check costs no connection
            config = load_config(live_config, merge_tasks=False)
            target = select_server(config, server)
            timeout = load_project_calibration(live_config).doctor.connectivity_timeout_seconds
            new_tools = fetch_live_manifest(target, timeout)
            new_label: Path | str = f"live tools/list of {server!r}"
        else:
            new_tools = load_manifest(new, server)
            new_label = new
            corpus = None
        result = diff_manifests(old_tools, new_tools, sessions, server, corpus=corpus)
    except (ManifestError, CorpusError) as exc:
        raise ConfigError(str(exc)) from None
    (output_stream or sys.stdout).write(render_diff(result, old, new_label, server))
    return 1 if result.breaking else 0
