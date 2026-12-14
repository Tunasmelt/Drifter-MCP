"""Proxy passthrough over stdio (F-01) or Streamable HTTP (F-39).

Drifter is invoked as the MCP server command in the client's config. It
connects to the real server and forwards every JSON-RPC frame
bidirectionally, unmodified, between the agent (our own stdin/stdout) and
the real server — either a locally spawned child process (stdio) or a
network-reachable endpoint (Streamable HTTP), per docs/SPEC.md §5.1/§11's
`servers[].command` vs `servers[].url`.

Framing on both sides comes from the official MCP SDK's own transports
(`mcp.client.stdio.stdio_client` / `mcp.client.streamable_http.
streamable_http_client` on the real-server side, `mcp.server.stdio.
stdio_server` on the agent-facing side) rather than hand-rolled JSON-RPC
parsing, per docs/FEATURES.md F-01/F-39.

F-39's own scoping, confirmed against the installed SDK before relying on
it (docs/SPEC.md §5.1): `streamable_http_client(url)` is a drop-in-shaped
replacement for `stdio_client(params)` — both are async context managers
yielding the identical `(read_stream, write_stream)` pair. `_pump`'s
forwarding logic needs zero changes; only `connect_to_server` (below)
picks which transport to open, based on which the caller passed.

`on_message` (optional) is a pure observer hook for record/writer.py to tap
into: it never alters what's forwarded, and its default (None) reproduces
Prompt 2's exact passthrough-only behavior.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import AsyncIterable, Callable
from contextlib import AbstractAsyncContextManager
from enum import Enum

import anyio
import httpx2
from anyio import CancelScope
from anyio.abc import ObjectSendStream
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.stdio import stdio_server
from mcp.shared.message import SessionMessage

logger = logging.getLogger(__name__)


class Direction(Enum):
    """Which side of the proxy a message is travelling toward."""

    AGENT_TO_SERVER = "agent_to_server"
    SERVER_TO_AGENT = "server_to_agent"


MessageObserver = Callable[[Direction, "SessionMessage | Exception"], None]

# What identifies the real server to connect to: local stdio (spawn a
# child process) or a network-reachable Streamable HTTP endpoint (a bare
# URL string) — docs/SPEC.md §11's `servers[].command` vs `servers[].url`,
# mutually exclusive on the same config entry (cli/config.py's own
# validator enforces that at load time, before this module ever sees it).
ServerTarget = StdioServerParameters | str


def connect_to_server(server: ServerTarget, http_client: httpx2.AsyncClient | None = None) -> AbstractAsyncContextManager:
    """Picks the transport by the target's own type — a `str` is always a
    URL (Streamable HTTP), never mistaken for anything else, since
    `StdioServerParameters` is never itself a string. No sniffing of URL
    shape needed.

    Public (not `_`-prefixed): `cli/doctor.py`'s connectivity check needs
    the identical transport-selection logic `run_passthrough_proxy` uses
    below, not a second, separately-maintained copy of the same branch.

    `http_client` (URL targets only) is a ready-made client, carrying
    credentials, built by the caller (`cli/upstream.py`). It is a parameter
    rather than something this module builds so that `record/` -- which
    `replay/` imports -- never has to import the auth package (docs/SPEC.md
    §5.2). `None` keeps the SDK's own default client, i.e. exactly the
    unauthenticated behavior that existed before F-41. The caller owns the
    client and closes it.
    """
    if isinstance(server, str):
        return streamable_http_client(server, http_client=http_client)
    return stdio_client(server)


async def run_passthrough_proxy(
    server: ServerTarget,
    on_message: MessageObserver | None = None,
    http_client: httpx2.AsyncClient | None = None,
    *,
    on_interrupt: Callable[[], None] | None = None,
    on_stop: Callable[[], None] | None = None,
) -> None:
    """Connects to `server` (spawned locally over stdio, or a Streamable
    HTTP URL) and pipes frames to/from our own stdio, unmodified.

    Runs until either side closes its connection, then tears the other
    side down too — closing the connection and, for stdio, terminating
    the child process if it hasn't already exited, via the chosen
    transport's own shutdown sequence.

    With `on_interrupt` and a stdio server, SIGINT and SIGTERM stop the proxy; `on_stop` is then
    called as soon as forwarding stops, for either reason, before the server is shut down.
    """
    if on_interrupt is not None and isinstance(server, StdioServerParameters):
        await _forward_stdio_until_interrupt(server, on_message, on_interrupt, on_stop)
        return
    async with connect_to_server(server, http_client) as (server_read, server_write):
        await _forward_stdio(server_read, server_write, on_message)


async def _forward_stdio(server_read, server_write, on_message: MessageObserver | None) -> None:
    async with stdio_server() as (agent_read, agent_write):
        async with anyio.create_task_group() as tg:
            tg.start_soon(_pump, agent_read, server_write, tg.cancel_scope, Direction.AGENT_TO_SERVER, on_message)
            tg.start_soon(_pump, server_read, agent_write, tg.cancel_scope, Direction.SERVER_TO_AGENT, on_message)


async def _forward_stdio_until_interrupt(
    server: StdioServerParameters,
    on_message: MessageObserver | None,
    on_interrupt: Callable[[], None],
    on_stop: Callable[[], None] | None = None,
) -> None:
    """On Ctrl+C or SIGTERM, close the SDK transport before waiting for agent stdin.

    `on_stop` runs on the event loop the moment forwarding stops (a signal, or either side
    closing), BEFORE the SDK shuts the server down. That shutdown waits for the server to exit
    and can take seconds, and an agent that escalates does not wait: Claude Code sends SIGINT,
    then SIGTERM 100 ms later (Gate 4 second-user run, docs/CHANGELOG.md). Whatever must
    survive that, the recording above all, belongs in `on_stop`, not after the shutdown.
    """
    loop = asyncio.get_running_loop()
    stopped = anyio.Event()
    interrupted = False

    def request_interrupt(signum, frame) -> None:
        nonlocal interrupted
        interrupted = True
        loop.call_soon_threadsafe(stopped.set)

    async def forward(server_read, server_write) -> None:
        try:
            await _forward_stdio(server_read, server_write, on_message)
        except Exception:
            if not interrupted:
                raise
        finally:
            stopped.set()

    previous = {signum: signal.signal(signum, request_interrupt) for signum in (signal.SIGINT, signal.SIGTERM)}
    try:
        async with anyio.create_task_group() as forwarding:
            try:
                async with connect_to_server(server) as (server_read, server_write):
                    if not interrupted:
                        forwarding.start_soon(forward, server_read, server_write)
                    await stopped.wait()
                    if on_stop is not None:
                        on_stop()
            finally:
                if interrupted:
                    # The agent can keep stdin open indefinitely. The CLI flushes
                    # and exits here, before joining that forwarding task.
                    on_interrupt()
                    forwarding.cancel_scope.cancel()
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


async def _pump(
    source: AsyncIterable[SessionMessage | Exception],
    sink: ObjectSendStream[SessionMessage],
    cancel_scope: CancelScope,
    direction: Direction,
    on_message: MessageObserver | None,
) -> None:
    """Forwards every message from source to sink until source closes.

    A parse error on the source is fatal to the pump (raised, not
    forwarded) since there is no message to pass unmodified. Either way,
    the whole proxy tears down together — one side's connection ending
    isn't a state a passthrough proxy should try to survive.

    Closing `sink` in `finally` is load-bearing, not tidiness: `sink` is
    the other pump's `source`'s *sibling* stream — e.g. `agent_write` here
    is what `stdio_server()`'s own internal `stdout_writer()` task reads
    from via its paired receiver. Nothing else closes it: `stdio_server()`
    hands it to the caller and expects the caller to close it, and unlike
    `stdio_client()` (which defensively closes its own write_stream during
    its shutdown regardless of what the caller did), it has no fallback of
    its own. Without this, that task blocks forever waiting for a message
    or a close that never comes, so `stdio_server()`'s context manager
    never exits, `run_passthrough_proxy` never returns, and the process
    survives only until an external timeout kills it — silently losing
    anything a caller (record/writer.py's close()) would have flushed on
    a clean return.

    `sink.aclose()` is wrapped in its own try/except: if the `try` block
    above is already propagating an exception (a parse error, or a send
    failure) and `sink.aclose()` then *also* raised, Python's `finally`
    semantics would let the aclose() failure silently replace the
    original as what actually propagates out of this function — the real
    cause would only survive as `__context__`, invisible to a plain
    `except SomeType:` upstream. For the concrete stream types this pump
    is actually called with (`MemoryObjectSendStream` via `stdio_client`,
    `ContextSendStream` via `stdio_server`), `aclose()` is a pure,
    idempotent state update with no I/O and cannot currently raise — this
    is a safety net against that ceasing to be true (e.g. a future
    transport swap), not a fix for an observed failure.
    """
    try:
        async with source:
            async for message in source:
                if on_message is not None:
                    on_message(direction, message)
                if isinstance(message, Exception):
                    raise message
                await sink.send(message)
    finally:
        cancel_scope.cancel()
        try:
            await sink.aclose()
        except Exception:
            logger.exception("sink.aclose() failed while tearing down a proxy pump (%s)", direction)
