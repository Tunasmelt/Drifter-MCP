"""`drifter diff OLD NEW` (F-65, v1.5 P6): the CLI over `mutate/manifest_diff.py`.

Server-author mode: no agent, no API cost, no network. OLD and NEW are files (a `tools/list` result, a list of tools,
or a recorded session); `--fixture` is the recorded corpus, as for `drifter run`. Exit `0` when no recorded workflow
breaks, `1` when one does (the same "needs attention" code `fixture check` uses), `4` on an unreadable input, `2` on a
usage error.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from mcp_drifter.cli.config import ConfigError
from mcp_drifter.mutate.manifest_diff import DiffResult, ManifestError, diff_manifests, load_manifest
from mcp_drifter.replay.corpus import CorpusError, resolve_session_paths


def render_diff(result: DiffResult, old: Path, new: Path, server: str) -> str:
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


def run_diff(old: Path, new: Path, fixture: Sequence[Path], server: str, output_stream: TextIO | None = None) -> int:
    try:
        old_tools = load_manifest(old, server)
        new_tools = load_manifest(new, server)
        sessions = resolve_session_paths(list(fixture))
        result = diff_manifests(old_tools, new_tools, sessions, server)
    except (ManifestError, CorpusError) as exc:
        raise ConfigError(str(exc)) from None
    (output_stream or sys.stdout).write(render_diff(result, old, new, server))
    return 1 if result.breaking else 0
