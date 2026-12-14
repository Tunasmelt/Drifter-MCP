"""`drifter observe` (F-09): the CLI entrypoint that turns on recording.

Wires record/proxy.py (F-01) and record/writer.py (F-02/F-03/F-05/F-06/
F-07/F-08) together with cli/config.py's drifter.yaml (`servers:` block)
into a long-running passthrough session, with live terminal feedback —
trajectory count, call count, error count — instead of a silent process.

Feedback goes to stderr, never stdout. stdout is the actual MCP wire
protocol channel to the agent: `stdio_server()` diverts the real OS-level
stdout away from it specifically to guard against exactly this kind of
accidental corruption (its own docstring: "so handlers and children read
EOF and their stray output misses the wire"), but this module writes to
stderr explicitly rather than relying on that as the only safeguard —
see tests/cli/test_observe.py for the test that verifies stdout stays
clean end-to-end, not just that this file happens to write() correctly.

Recording paths default to drifter.yaml's `record.dir` (docs/SPEC.md §11),
overridable via DRIFTER_RUNS_DIR / DRIFTER_RAW_DIR — the same env vars
record/__main__.py already supports, same precedence (env wins over
config when set). Gap closed here rather than left for Prompt 8/9: both
want to run drifter observe against controlled directories, not
whatever's in drifter.yaml, and this was found missing (a smoke test's
session data landed in the real .drifter/ instead of a scratch dir)
during Gate 0 item 5's dogfood-pairing verification.
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path
from typing import TextIO

import anyio
import httpx2

from mcp_drifter.auth.errors import UpstreamAuthRejected
from mcp_drifter.cli.config import (
    ConfigError,
    DrifterConfig,
    ServerConfig,
    ignored_env_warnings,
    load_config,
    load_project_calibration,
    server_target,
)
from mcp_drifter.cli.upstream import UpstreamGrant, UpstreamUnreachable, upstream_http_client
from mcp_drifter.cli.stats import anchor_relative_to_config, resolve_runs_dir
from mcp_drifter.record.proxy import Direction, run_passthrough_proxy
from mcp_drifter.record.writer import SessionRecorder


def select_server(config: DrifterConfig, server_name: str | None) -> ServerConfig:
    """Picks which drifter.yaml server to proxy for this invocation.

    Drifter stands in for one server at a time over stdio (docs/SPEC.md's
    architecture — it's invoked as *the* server command in a client's
    config slot), so drifter.yaml's `servers:` list is a catalog, not a
    fan-out target. --server disambiguates when there's more than one.
    """
    if server_name is not None:
        for server in config.servers:
            if server.name == server_name:
                return server
        names = [s.name for s in config.servers]
        raise ConfigError(f"no server named {server_name!r} in drifter.yaml (have: {names})")
    if len(config.servers) == 1:
        return config.servers[0]
    names = [s.name for s in config.servers]
    raise ConfigError(f"drifter.yaml declares {len(config.servers)} servers; pass --server NAME to choose one (have: {names})")


class LiveStatus:
    """Renders one self-overwriting status line to a stream (stderr)."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._last_len = 0

    def update(self, recorder: SessionRecorder) -> None:
        text = (
            f"drifter observe — trajectories: {recorder.trajectory_count}  "
            f"calls: {recorder.call_count}  errors: {recorder.error_count}"
        )
        pad = max(0, self._last_len - len(text))
        self._stream.write("\r" + text + " " * pad)
        self._stream.flush()
        self._last_len = len(text)

    def finish(self) -> None:
        self._stream.write("\n")
        self._stream.flush()


def handle_sigint(
    recorder: SessionRecorder,
    status: LiveStatus,
    status_stream: TextIO,
    exit_fn=os._exit,
) -> None:
    """Flush the recording and exit without waiting on blocked agent stdin.

    For a connected stdio upstream, the proxy closes the SDK transport
    before it calls this function. HTTP keeps its immediate-exit path.
    """
    if recorder.closed:
        return
    status_stream.write("\ndrifter observe — stopping (Ctrl+C)\n")
    status_stream.flush()
    recorder.close()
    status.finish()
    exit_fn(0)


def exit_after_upstream_stopped(
    recorder: SessionRecorder,
    status: LiveStatus,
    status_stream: TextIO,
    exit_fn=os._exit,
) -> None:
    """The stdio proxy's `on_interrupt`: the upstream server has been shut down; flush if that
    has not happened yet, and exit.

    Exits even when the recording is already flushed, unlike `handle_sigint`: the proxy flushes
    through `on_stop` before it shuts the server down, and returning here would leave the
    process waiting on the agent's stdin -- the hang `handle_sigint` exists to avoid.
    """
    if not recorder.closed:
        status_stream.write("\ndrifter observe — stopping\n")
        status_stream.flush()
        recorder.close()
        status.finish()
    exit_fn(0)


async def _proxy_through_upstream(
    server: ServerConfig, target, on_message, on_rejected, grant, on_interrupt, on_unreachable=None, on_stop=None
) -> None:
    """`run_passthrough_proxy` with the credentials `server.auth` calls for (F-41). A config
    problem (variable unset, auth type not yet supported) raises here, before the proxy reads
    a byte of the agent's stdin, so it exits 4 immediately instead of hanging."""
    async with upstream_http_client(server, on_rejected, grant=grant, on_unreachable=on_unreachable) as http_client:
        await run_passthrough_proxy(target, on_message, http_client, on_interrupt=on_interrupt, on_stop=on_stop)


def exit_on_upstream_rejection(
    recorder: SessionRecorder,
    status: LiveStatus,
    status_stream: TextIO,
    error: UpstreamAuthRejected | UpstreamUnreachable,
    exit_fn=os._exit,
) -> None:
    """The upstream refused our credentials (401/403), or refused the connection: say why, flush the recording,
    exit 4.

    A plain function for the same reason as `handle_sigint`, and for the same root cause: the
    exception the response hook raises cancels the proxy's task group, but `stdio_server()`'s
    stdin read is parked in a worker thread that cancellation cannot interrupt, so with the
    agent connected and idle the process would hang instead of ever reaching the `except*` in
    `run_observe` (found by F-41's first end-to-end run; a dead upstream hangs identically and
    predates this change). `recorder.close()` is synchronous file I/O with no dependency on
    the task tree unwinding.

    Idempotent, like `handle_sigint`: several in-flight requests can each be refused.
    """
    if recorder.closed:
        return
    status_stream.write(f"\ndrifter observe: {error}\n")
    status_stream.flush()
    recorder.close()
    status.finish()
    exit_fn(4)  # docs/SPEC.md §12: exit code 4 = config/connectivity error


def run_observe(
    config_path: Path | None = None,
    server_name: str | None = None,
    status_stream: TextIO = sys.stderr,
) -> None:
    config = load_config(config_path, merge_tasks=False)
    server = select_server(config, server_name)
    # F-58: resolved first, so a server `env` reference that is not set fails before anything is recorded.
    target = server_target(server)
    for line in ignored_env_warnings(server):
        status_stream.write(f"drifter: warning: {line}\n")

    # DRIFTER_RUNS_DIR / DRIFTER_RAW_DIR take precedence over drifter.yaml
    # when set — same env vars, same precedence, as record/__main__.py.
    # docs/PHASES.md R5: both anchor a relative result to drifter.yaml's own
    # directory, not the process's cwd — see cli/stats.py's
    # anchor_relative_to_config for why, and cli/stats.py's resolve_runs_dir
    # for the single source of truth this now shares rather than
    # re-deriving the same env-var-precedence logic independently.
    runs_dir = resolve_runs_dir(config, config_path)
    # Sibling directory under .drifter/ (docs/SPEC.md architecture diagram) by
    # default, computed from the (possibly overridden, already-anchored)
    # runs_dir; itself still overridable independently via DRIFTER_RAW_DIR.
    raw_dir = anchor_relative_to_config(
        Path(os.environ.get("DRIFTER_RAW_DIR", str(runs_dir.parent / "raw"))), config_path
    )

    # F-46: the recording says which auth type it was made with and which scopes the server granted.
    grant = UpstreamGrant(server)
    recorder = SessionRecorder(
        session_dir=runs_dir,
        raw_dir=raw_dir,
        server_name=server.name,
        calibration=load_project_calibration(config_path),
        auth_type=grant.auth_type,
        granted_scopes=grant.granted_scopes,
    )
    status = LiveStatus(status_stream)

    def on_message(direction: Direction, message) -> None:
        if recorder.closed:  # a frame still in flight after `on_stop` flushed the recording
            return
        recorder.observe(direction, message)
        status.update(recorder)

    def on_rejected(error: UpstreamAuthRejected) -> None:
        exit_on_upstream_rejection(recorder, status, status_stream, error)

    def on_unreachable(error: UpstreamUnreachable) -> None:
        # Same exit as a rejected credential, for the same reason: unwinding would wait on the agent's stdin.
        exit_on_upstream_rejection(recorder, status, status_stream, error)

    description = server.url if server.url is not None else " ".join(server.command)

    def on_interrupt() -> None:
        handle_sigint(recorder, status, status_stream)

    def on_upstream_stopped() -> None:
        exit_after_upstream_stopped(recorder, status, status_stream)

    def on_stop() -> None:
        # Gate 4 second-user run: flush before the upstream server is shut down, since an agent
        # that escalates to SIGTERM/SIGKILL does not wait for that (record/proxy.py).
        recorder.close()

    # SIGTERM too: it is how an agent ends a server it launched (Claude Code: SIGINT, then SIGTERM 100 ms later).
    previous_handlers = {
        signum: signal.signal(signum, lambda signum, frame: on_interrupt()) for signum in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        status_stream.write(f"drifter observe — proxying {server.name!r} ({description})\n")
        status_stream.flush()
        try:
            anyio.run(
                _proxy_through_upstream, server, target, on_message, on_rejected, grant, on_upstream_stopped,
                on_unreachable, on_stop,
            )
        except* UpstreamAuthRejected as eg:
            # F-41/F-44: the SDK reports a 401/403 as an opaque "Server returned an error
            # response"; the response hook in cli/upstream.py kept the status and the
            # challenge. This is the fallback for when the proxy unwinds on its own (the agent
            # closed stdin); with the agent still connected, `exit_on_upstream_rejection`
            # (called from the hook) is what ends the process, since unwinding would hang.
            raise ConfigError(str(eg.exceptions[0])) from None
        except* (OSError, httpx2.TransportError) as eg:
            # Found empirically, not assumed: a bad server command
            # previously crashed here with a raw ~40-line Python
            # traceback from deep inside anyio/asyncio/subprocess
            # (stdio_client's own OSError-on-spawn-failure contract),
            # while cli/doctor.py's _check_server already handles the
            # IDENTICAL failure actionably. Wrapped the same way every
            # other subcommand's config/connectivity failure already is
            # (cli/app.py's existing `except ConfigError` picks this up
            # for free, exit code 4 per docs/SPEC.md §12).
            #
            # F-39 (docs/SPEC.md §5.1): a `url`-configured server's
            # connectivity failure doesn't surface as a plain OSError the
            # way a stdio spawn failure does -- confirmed empirically
            # before writing this, not assumed: `streamable_http_client`
            # doesn't fail synchronously at connect, only once a real
            # request is attempted (inside `run_passthrough_proxy`'s task
            # group), and the underlying `httpx2.ConnectError` arrives
            # wrapped in an `ExceptionGroup` (PEP 654), not bare -- hence
            # `except*`, not a plain `except`, and both failure shapes
            # (bare OSError, grouped httpx2.TransportError) are handled by
            # the same clause since `except*` matches either.
            first = eg.exceptions[0]
            action = "start command" if isinstance(first, OSError) else "connect to"
            raise ConfigError(f"could not {action} {description!r}: {first}") from eg
    finally:
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
        # Only reached on normal completion (agent disconnected) — the
        # Ctrl+C path above terminates the process directly and never
        # gets here, so there's no double-close risk despite both paths
        # calling recorder.close().
        recorder.close()
        status.finish()
