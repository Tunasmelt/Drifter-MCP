"""Subprocess agent adapter (F-34), docs/SPEC.md §11's `agent.command` shape.

Spawns a real CLI agent as a subprocess, wires it to a replay-serving
proxy (`replay/replay_proxy.py`, F-11/last commit), and produces the
session JSONL `evaluate.baseline.run_baseline`'s `run_once` callable is
waiting for. Module: `cli/` — docs/FEATURES.md's `## Module: cli/ and
adapters` heading, cross-referenced against CLAUDE.md's module list (no
standalone `adapters/`), same correction already applied twice this gate
to `record/proxy.py` and `evaluate/baseline.py`.

Four scope decisions, stated explicitly rather than discovered mid-review:

1. Config-loading is OUT of scope here. `cli/config.py`'s loader only
   reads `servers:`/`record.dir` today; extending it to parse docs/SPEC.md
   §11's `agent:` block is a separate, later concern. This module takes
   an already-resolved argv and an already-substituted task prompt —
   whoever calls `run_agent_subprocess` is responsible for reading
   `agent.command` out of drifter.yaml and doing the `{task.prompt}`
   templating before calling in.

2. Transport is stdio-wired, not "a URL via env var." docs/FEATURES.md's own
   Technical note for F-34 describes injecting a proxy URL by
   environment variable and capturing the agent's stdout as a separate
   "final answer" string — but docs/SPEC.md's architecture diagram is
   explicit that v0 is stdio-only ("MCP (stdio in v0; +HTTP in v1)"),
   and no HTTP/URL-addressable transport exists anywhere in this
   codebase. Raised to the user as a genuine conflict between two locked
   planning documents rather than silently picked; resolved by explicit
   choice: wire the spawned agent's own stdin/stdout directly to an
   in-process `run_replay_proxy` instance, matching every other
   component built this gate, and drop the separate final-answer-string
   capture. Gate 2's baseline/mutation work needs tool-call PATHS (via
   the recorded session JSONL), not a distinct final-answer string —
   scoring an agent's actual textual answer against a task is later
   evaluation territory (F-2x), not F-34's job. A real HTTP transport
   would be new, unplanned v1-scope architecture, not an adapter detail.

3. No live server reachable, structurally: this module imports only
   `anyio` (for process spawning) and this project's own `replay_proxy`/
   `record.writer`/`record.proxy`/`cli.http_proxy` modules — never
   `mcp.client.stdio`, `mcp.client.streamable_http`, or anything else
   that could dial OUT to a real, network- or subprocess-spawned MCP
   *server*. `cli.http_proxy` (F-38, added for `mode: http` below) is a
   SERVER Drifter itself hosts for the spawned agent to connect back to
   — it never makes an outbound client connection of its own, so
   importing it doesn't weaken this guarantee; it's the same "resolve
   stage never reaches a live tool server" property, just served over a
   different transport than stdio. The spawned agent's only route to any
   tool response is either its own stdio (`mode: subprocess`) or the
   loopback-only URL this module hands it via environment variable
   (`mode: http`) — never a real server either way. Spawning the agent
   itself is F-34's whole purpose, not a violation of that guarantee —
   the guarantee is about not reaching a live *tool* server, not about
   not running the thing under test.

4. Process lifecycle: this project has been bitten twice by cooperative-
   shutdown hangs (`record/proxy.py`'s Prompt 6 fix, `cli/observe.py`'s
   Ctrl+C fix). The same risk is real here — if the agent subprocess
   never exits on its own (hangs, or never notices its stdin closed),
   `await process.wait()` can block the whole adapter forever, and there
   is no cooperative-cancellation path an unresponsive child would
   honor. Mitigated the same way as those two prior fixes: never trust a
   graceful exit unconditionally. `run_agent_subprocess` accepts an
   optional `timeout_s` bounding the whole run (`None` = no bound, the
   caller's choice, not this module's default); on timeout, or on any
   other unwind (exception, cancellation), the `finally` block always
   attempts `terminate()` then falls back to `kill()` if the process is
   still alive after a short grace period — the child is never left
   running after this function returns or raises, regardless of why it
   returns or raises.

   This is not a hypothetical: it reproduced while writing this
   adapter's own tests. `tests/fixtures/scripted_agent.py` originally
   read its own stdin via a plain blocking `sys.stdin.readline()` inside
   `anyio.to_thread.run_sync(...)`, whose default is
   `abandon_on_cancel=False` — cancelling the awaiting task does NOT
   abandon a thread already parked in that blocking read, so the
   script's own shutdown (`cancel_scope.cancel()` once its calls are
   done) could never actually complete: the thread stayed blocked until
   the *parent* closed its stdin, which this adapter only did after
   giving up on `process.wait()` timing out. Both adapter tests took
   ~30s each — exactly `timeout_s` — before the fixture was fixed to
   pass `abandon_on_cancel=True`; afterward, ~3s combined. This
   adapter's own pumps (`_pump_stdout_to_proxy`/`_pump_proxy_to_stdin`)
   don't have this problem — they read/write `anyio.open_process`'s
   native async process streams, never a thread-wrapped blocking call —
   but a *real* agent script built the same naive way `scripted_agent.py`
   originally was (a blocking stdin read in a thread, default
   cancellation settings) would hit the identical hang. Worth carrying
   forward if this adapter ever grows agent-side guidance or a reference
   implementation.
"""

from __future__ import annotations

import functools
import os
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import anyio
import mcp_types as types
from anyio.abc import Process
from anyio.streams.text import TextReceiveStream
from mcp.shared.message import SessionMessage

from mcp_drifter.cli.agent_adapters import PROXY_URL_TOKEN
from mcp_drifter.cli.http_proxy import serve_replay_over_http
from mcp_drifter.record.calibration import Calibration
from mcp_drifter.record.schema import ToolDescriptor
from mcp_drifter.record.writer import SessionRecorder
from mcp_drifter.replay.corpus_facts import CorpusFacts
from mcp_drifter.replay.authored_responses import AuthoredResponses
from mcp_drifter.replay.replay_proxy import run_replay_proxy
from mcp_drifter.replay.replay_store import ReplayStore

DEFAULT_TERMINATE_GRACE_S = 5.0


def make_run_once(
    command: Sequence[str],
    replay_store: ReplayStore,
    server_name: str,
    tools_served: list[ToolDescriptor],
    session_dir: Path,
    raw_dir: Path,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    timeout_s: float | None = None,
    synthetic_tool_names: frozenset[str] = frozenset(),
    agent_mode: str = "subprocess",
    env_var: str = "DRIFTER_PROXY_URL",
    inverse_map: dict[str, dict[str, str]] | None = None,
    corpus_facts: CorpusFacts | None = None,
    authored_responses: AuthoredResponses | None = None,
    budget_exceeded: Callable[[], bool] | None = None,
    budget_record: Callable[[], None] | None = None,
    calibration: Calibration | None = None,
    adapter_url_arg: int | None = None,
    inverse_tool_map: dict[str, str] | None = None,
    close_stdin: bool = False,
):
    """Binds `run_agent_subprocess`'s (or, for `agent_mode="http"`,
    `run_agent_subprocess_http`'s — F-38) fixed parameters once and
    returns a zero-arg, synchronous callable matching
    `evaluate.baseline.run_baseline`'s `run_once: Callable[[], Path]`
    contract exactly — each call spawns a fresh agent subprocess and
    returns its session JSONL path. `agent_mode`/`env_var` mirror
    `cli.config.AgentConfig`'s own fields; this function still takes
    already-resolved values, not a config object (see point 1 below).

    `inverse_map` (F-12) passes straight through to `run_replay_proxy`/
    `serve_replay_over_http`, mirroring exactly how `synthetic_tool_names`
    is threaded — see those functions' own docstrings for what it does.
    `None` (the default) reproduces pre-F-12 behavior exactly: exact-then-
    semantic resolution only.

    Module placement: docs/FEATURES.md names neither this function nor a
    dedicated composition step. F-34 (this module) is the adapter in
    isolation; F-21 (`evaluate/baseline.py`) is deliberately
    aggregation-only with `run_once` injected (see that module's own
    docstring — building a real `run_once` was explicitly deferred
    there). Nothing in docs/FEATURES.md's F-21–F-37 range names "wire the two
    together" as its own feature. Given no named home, this lives here
    rather than in `evaluate/baseline.py`, for a structural reason, not
    just convenience: this project's module dependency chain (CLAUDE.md)
    is `record/` → `replay/` → `mutate/` → `evaluate/` → `mine/` →
    `policy/` → `cli/` — `cli/` is downstream of `evaluate/`, so this
    module may import `evaluate.baseline`'s contract shape without
    creating an import; `evaluate/baseline.py` importing `cli/` to build
    a real `run_once` would run the dependency arrow backwards. Config-
    loading is still out of scope here, same as `run_agent_subprocess`
    itself (see this module's top docstring, point 1): every parameter
    below is already-resolved, not read from `drifter.yaml`.

    Distinct sessions per call: each invocation constructs a fresh
    `SessionRecorder` inside `run_agent_subprocess` with no `session_id`
    given, so `record/writer.py` assigns a fresh `uuid.uuid4().hex` per
    call — genuinely distinct files, not derived from anything that
    could repeat across calls in the same `session_dir` (confirmed by
    reading `SessionRecorder.__init__`, not assumed). Combined with the
    `recorder.jsonl_path`-based return fix above (no directory-scan/
    mtime-sort race), repeated calls against the same `session_dir`
    cannot collide or silently return an already-seen file.

    Failure handling: NOT implemented here, and not implemented in
    `run_baseline` either. If a call to the returned `run_once` raises
    (e.g. `run_agent_subprocess`'s "produced no session JSONL" error, or
    an `anyio`/OS-level failure spawning the process), that exception
    propagates straight out of `run_baseline`'s `for` loop uncaught —
    the whole baseline run aborts, discarding every valid repeat already
    collected, not just excluding the one failed repeat the way a null
    `tool_manifest_hash` is excluded. `run_baseline`'s existing
    exclusion path only covers "a session was recorded but its
    fingerprint was unusable" — it has no equivalent for "no session was
    produced at all." This is a real, current gap, deliberately not
    patched here per this prompt's own scope (composition only, no new
    exclusion logic in `baseline.py`) — surfaced so it's a known,
    tracked gap rather than an implicit assumption the next Gate 2 piece
    trips over.
    """

    if agent_mode not in ("subprocess", "http"):
        raise ValueError(f"unknown agent_mode {agent_mode!r} — must be 'subprocess' or 'http'")

    def run_once() -> Path:
        if agent_mode == "http":
            return anyio.run(
                functools.partial(run_agent_subprocess_http, inverse_tool_map=inverse_tool_map, close_stdin=close_stdin),
                command,
                replay_store,
                server_name,
                tools_served,
                session_dir,
                raw_dir,
                env,
                cwd,
                timeout_s,
                synthetic_tool_names,
                env_var,
                inverse_map,
                corpus_facts,
                authored_responses,
                budget_exceeded,
                budget_record,
                calibration,
                adapter_url_arg,
            )
        return anyio.run(
            functools.partial(run_agent_subprocess, inverse_tool_map=inverse_tool_map),
            command,
            replay_store,
            server_name,
            tools_served,
            session_dir,
            raw_dir,
            env,
            cwd,
            timeout_s,
            synthetic_tool_names,
            inverse_map,
            corpus_facts,
            authored_responses,
            budget_exceeded,
            budget_record,
            calibration,
        )

    return run_once


async def _pump_stdout_to_proxy(process: Process, read_stream_writer) -> None:
    """Parses newline-delimited JSON-RPC from the agent's stdout and
    feeds it to `run_replay_proxy`'s read_stream — the same line-framing
    approach `mcp.server.stdio.stdio_server()` uses for our own process's
    fd 0, pointed at a *child* process's stdout instead, with this module
    in the server role and the spawned agent as the client.
    """
    assert process.stdout is not None
    async with read_stream_writer:
        buffer = ""
        async for chunk in TextReceiveStream(process.stdout, encoding="utf-8", errors="replace"):
            buffer += chunk
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                if not line.strip():
                    continue
                try:
                    message = types.jsonrpc_message_adapter.validate_json(line, by_name=False)
                except Exception as exc:
                    await read_stream_writer.send(exc)
                    continue
                await read_stream_writer.send(SessionMessage(message))


async def _pump_proxy_to_stdin(process: Process, write_stream_reader) -> None:
    """The reverse direction: serializes `run_replay_proxy`'s outgoing
    messages and writes them as lines to the agent's stdin."""
    assert process.stdin is not None
    async with write_stream_reader:
        async for session_message in write_stream_reader:
            json_line = session_message.message.model_dump_json(by_alias=True, exclude_unset=True)
            try:
                await process.stdin.send((json_line + "\n").encode("utf-8"))
            except (anyio.BrokenResourceError, anyio.ClosedResourceError):
                # The agent closed/never opened its stdin for reading —
                # nothing left to deliver to; let the pump end quietly
                # rather than crash the whole run over a dead peer.
                return


async def run_agent_subprocess(
    command: Sequence[str],
    replay_store: ReplayStore,
    server_name: str,
    tools_served: list[ToolDescriptor],
    session_dir: Path,
    raw_dir: Path,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    timeout_s: float | None = None,
    synthetic_tool_names: frozenset[str] = frozenset(),
    inverse_map: dict[str, dict[str, str]] | None = None,
    corpus_facts: CorpusFacts | None = None,
    authored_responses: AuthoredResponses | None = None,
    budget_exceeded: Callable[[], bool] | None = None,
    budget_record: Callable[[], None] | None = None,
    calibration: Calibration | None = None,
    inverse_tool_map: dict[str, str] | None = None,
) -> Path:
    """Spawns `command` (an already-resolved argv — templating and
    config-loading are the caller's job, see module docstring point 1),
    wires its stdin/stdout to a fresh `run_replay_proxy` instance serving
    `replay_store`, records everything the agent actually did via
    `SessionRecorder`, and returns the path to the resulting session
    JSONL.

    `synthetic_tool_names` passes straight through to `run_replay_proxy`
    (F-17's tool_addition support, F-14-scoped) — added when `drifter
    run` (F-35) needed a real, subprocess-driven path for a call to a
    tool_addition-injected tool to resolve as synthetic rather than an
    ordinary MISS; this parameter was missing entirely until then (found
    by checking, not assumed present, during F-35's own STOP-AND-CHECK).

    Matches `evaluate.baseline.run_baseline`'s `run_once` contract when
    partially applied down to a zero-arg callable.
    """
    recorder = SessionRecorder(
        session_dir=session_dir, raw_dir=raw_dir, server_name=server_name, calibration=calibration
    )

    read_stream_writer, read_stream = anyio.create_memory_object_stream(0)
    write_stream, write_stream_reader = anyio.create_memory_object_stream(0)

    process = await anyio.open_process(list(command), env=env, cwd=cwd)
    # docs/PHASES.md R1: assume interrupted until proven otherwise, so a
    # cancellation that unwinds from anywhere below is recorded as such.
    run_outcome, exit_code = "interrupted", None
    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_pump_stdout_to_proxy, process, read_stream_writer)
            tg.start_soon(_pump_proxy_to_stdin, process, write_stream_reader)
            tg.start_soon(
                functools.partial(run_replay_proxy, inverse_tool_map=inverse_tool_map),
                read_stream,
                write_stream,
                replay_store,
                server_name,
                tools_served,
                recorder.observe,
                synthetic_tool_names,
                inverse_map,
                False,
                corpus_facts,
                authored_responses,
                budget_exceeded,
                budget_record,
            )

            with anyio.move_on_after(timeout_s) as wait_scope:
                await process.wait()
            run_outcome, exit_code = _outcome_of(wait_scope, process)
            # Either the agent exited on its own, or timeout_s elapsed.
            # Either way, stop the pumps/proxy — closing these streams
            # unwinds run_replay_proxy's server.run() loop cleanly (it
            # sees end-of-stream, not a raw cancellation mid-handler).
            tg.cancel_scope.cancel()
    finally:
        # Shielded: under an outer cancellation (an interrupt), an unshielded
        # await here would raise at once and leave the child running and the
        # session without its SessionEnd (R1; the shutdown-hang pattern
        # CLAUDE.md names). Stopping the process is bounded by its own grace
        # periods.
        with anyio.CancelScope(shield=True):
            await _ensure_process_stopped(process)
        # stdio mode cannot capture a final answer (stdout is the wire), so a
        # zero-call session's attempt is unknown, not "no attempt".
        attempted = True if (recorder.call_count or recorder.pending_call_count) else None
        recorder.close(run_outcome=run_outcome, exit_code=exit_code, task_attempted=attempted)

    # recorder.jsonl_path is deterministic -- computed from session_id at
    # SessionRecorder construction (record/writer.py), not re-derived by
    # scanning session_dir. An earlier version of this function picked
    # "most recently modified *.jsonl in session_dir" instead, which is
    # NOT race-free when the same session_dir is reused across repeated
    # calls (evaluate.baseline.run_baseline's repeats loop does exactly
    # this): it depends on filesystem mtime resolution actually
    # distinguishing back-to-back writes, rather than being correct by
    # construction. Fixed before that composition existed, not after a
    # collision was observed -- see cli/subprocess_adapter.py's
    # make_run_once for the caller this matters for.
    if not recorder.jsonl_path.exists():
        raise RuntimeError(f"agent subprocess produced no session JSONL at {recorder.jsonl_path}")
    return recorder.jsonl_path


async def _capture_stdout_as_text(process: Process, chunks: list[str]) -> None:
    """Under `mode: http` the agent's stdout is no longer occupied by the
    wire protocol (that's now the HTTP connection) — captured as plain
    text instead of parsed as JSON-RPC, restoring the "final answer"
    string this module's own docstring (point 2) noted as dropped when
    `mode: subprocess` was the only mode. Written to a sidecar file next
    to the session JSONL (below), not threaded through `run_once`'s
    return value: no consumer for it exists yet (F-24/F-30 territory, not
    this feature's job — see docs/FEATURES.md's F-38 entry), and adding an
    unused return-value shape now would be exactly the kind of
    speculative surface CLAUDE.md's simplicity principle warns against.
    """
    assert process.stdout is not None
    async for chunk in TextReceiveStream(process.stdout, encoding="utf-8", errors="replace"):
        chunks.append(chunk)


async def run_agent_subprocess_http(
    command: Sequence[str],
    replay_store: ReplayStore,
    server_name: str,
    tools_served: list[ToolDescriptor],
    session_dir: Path,
    raw_dir: Path,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
    timeout_s: float | None = None,
    synthetic_tool_names: frozenset[str] = frozenset(),
    env_var: str = "DRIFTER_PROXY_URL",
    inverse_map: dict[str, dict[str, str]] | None = None,
    corpus_facts: CorpusFacts | None = None,
    authored_responses: AuthoredResponses | None = None,
    budget_exceeded: Callable[[], bool] | None = None,
    budget_record: Callable[[], None] | None = None,
    calibration: Calibration | None = None,
    adapter_url_arg: int | None = None,
    inverse_tool_map: dict[str, str] | None = None,
    close_stdin: bool = False,
) -> Path:
    """The `mode: http` sibling of `run_agent_subprocess` (F-38, docs/SPEC.md
    §5.1): instead of wiring the spawned agent's own stdin/stdout to an
    in-process replay proxy, serves the proxy over real, loopback-bound
    Streamable HTTP (`cli.http_proxy.serve_replay_over_http`) and injects
    its URL into the agent's environment under `env_var`. The agent is
    still spawned by Drifter, same as `mode: subprocess` — this widens
    HOW it reaches the proxy, not who launches it (docs/FEATURES.md's
    F-38 entry, and its own Kill criterion in docs/PHASES.md, are explicit
    that "point at an already-running service" is a different, out-of-
    scope capability).

    Same process-lifecycle discipline as `run_agent_subprocess` (module
    docstring point 4): `_ensure_process_stopped` always runs from a
    `finally`, so the agent is never left running. The HTTP server's own
    shutdown (`serve_replay_over_http`'s context manager) is likewise
    never forcibly cancelled — see that module's own docstring for the
    real, empirically-found reason (a raw `WinError 995` from cancelling
    mid-`accept()` on Windows) `should_exit` plus a graceful task-group
    exit is used instead of `cancel_scope.cancel()`.
    """
    recorder = SessionRecorder(
        session_dir=session_dir, raw_dir=raw_dir, server_name=server_name, calibration=calibration
    )
    stdout_chunks: list[str] = []

    async with serve_replay_over_http(
        replay_store, server_name, tools_served, recorder.observe, synthetic_tool_names, inverse_map,
        corpus_facts, authored_responses, budget_exceeded=budget_exceeded, budget_record=budget_record,
        inverse_tool_map=inverse_tool_map,
    ) as url:
        # Found empirically, not assumed: passing env=None straight
        # through to anyio.open_process (as run_agent_subprocess's own
        # stdio mode does) inherits the real parent environment --
        # standard subprocess.Popen semantics. Building a NEW dict here
        # (even one that starts from `env or {}`) instead REPLACES the
        # child's environment entirely, silently dropping PATH/SYSTEMROOT/
        # everything else a real interpreter and its networking stack
        # need — confirmed as the actual cause of a real agent failing
        # to connect at all (zero recorded calls, not a clean miss) before
        # this fix. `os.environ` is the real inherited base; `env` and
        # `env_var` are overlaid on top of it, never a replacement for it.
        process_env = {**os.environ, **(env or {}), env_var: url}
        # F-57: a built-in adapter may take the URL as an argument (`adapter_url_arg`, the index of e.g. its
        # `--mcp-config` value), filled in here, the only point where the URL exists before the agent starts. Only
        # that one token: never a user's own `command`, never the task prompt's text. A built-in adapter's stdin is
        # closed (`close_stdin`), not an open pipe: `claude -p` and `gemini -p` read a piped stdin into the prompt
        # and wait for its end, which stalled every run until the timeout.
        argv = list(command)
        if adapter_url_arg is not None:
            argv[adapter_url_arg] = argv[adapter_url_arg].replace(PROXY_URL_TOKEN, url)
        # PIPE is anyio's own default, unchanged for every other http-mode agent.
        stdin = subprocess.DEVNULL if close_stdin else subprocess.PIPE
        process = await anyio.open_process(argv, env=process_env, cwd=cwd, stdin=stdin)
        run_outcome, exit_code = "interrupted", None
        try:
            async with anyio.create_task_group() as tg:
                tg.start_soon(_capture_stdout_as_text, process, stdout_chunks)
                with anyio.move_on_after(timeout_s) as wait_scope:
                    await process.wait()
                run_outcome, exit_code = _outcome_of(wait_scope, process)
                tg.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                await _ensure_process_stopped(process)
            # R1: a task attempt is a tool call or a final answer. A completed
            # run with neither is a connectivity probe, not a zero-tool task.
            answered = bool("".join(stdout_chunks).strip())
            if recorder.call_count or recorder.pending_call_count or answered:
                attempted: bool | None = True
            else:
                attempted = False if run_outcome == "completed" else None
            recorder.close(run_outcome=run_outcome, exit_code=exit_code, task_attempted=attempted)

    if not recorder.jsonl_path.exists():
        raise RuntimeError(f"agent subprocess produced no session JSONL at {recorder.jsonl_path}")

    final_answer = "".join(stdout_chunks)
    if final_answer:
        recorder.jsonl_path.with_suffix(".stdout.txt").write_text(final_answer, encoding="utf-8")

    return recorder.jsonl_path


def _outcome_of(wait_scope: anyio.CancelScope, process: Process) -> tuple[str, int | None]:
    """docs/PHASES.md R1: how a run ended, from the wait that bounded it."""
    if wait_scope.cancelled_caught:
        return "timeout", None
    code = process.returncode
    return ("completed" if code == 0 else "crashed"), code


async def _ensure_process_stopped(process: Process) -> None:
    """Never trust a cooperative exit (module docstring point 4): close
    stdin first (a real EOF a well-behaved agent notices on its own,
    gentler than a signal), then terminate, then kill if it's still
    alive after each grace period. Always runs from a `finally`, so the
    child is never abandoned regardless of how `run_agent_subprocess`
    unwound."""
    if process.returncode is not None:
        await process.aclose()
        return

    if process.stdin is not None:
        with anyio.move_on_after(DEFAULT_TERMINATE_GRACE_S):
            try:
                await process.stdin.aclose()
                await process.wait()
            except (anyio.BrokenResourceError, anyio.ClosedResourceError):
                pass

    if process.returncode is None:
        process.terminate()
        with anyio.move_on_after(DEFAULT_TERMINATE_GRACE_S):
            await process.wait()
    if process.returncode is None:
        process.kill()
        with anyio.move_on_after(DEFAULT_TERMINATE_GRACE_S):
            await process.wait()
    await process.aclose()
