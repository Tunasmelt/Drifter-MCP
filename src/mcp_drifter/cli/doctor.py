"""`drifter doctor` (F-37): config parsing + server connectivity (Gate 1),
`agent.mode: http` loopback-binding check (F-38), and tool risk
classification (F-26, this round). Missing-task-assertion checks are still
later-gate scope per docs/PHASES.md — `tasks/` (F-33's full spec) doesn't
exist yet.

F-26's own "Done when" bar: `drifter doctor` surfaces every ambiguous
("unknown") classification for one-time user confirmation. Literal
"before any live-mode run is possible" blocking isn't wired here — no
live-mode invocation path exists yet in this codebase at all (F-31/F-32
are still unbuilt) — so this is surfaced as a visible report, not (yet) a
hard gate; a real, narrower-than-spec scope decision, not silently
dropped. `doctor` connects a SECOND time per server (after the existing
connectivity check already succeeded) specifically to call `tools/list`
and classify the result — a real, accepted cost (a `drifter doctor` run
is infrequent, not a hot path) rather than reworking `_check_server`'s
existing, already-tested connect-and-`initialize`-only contract.

The point (CLAUDE.md, F-37's "Done when"): every common misconfiguration
gets a specific, actionable message instead of a raw stack trace. `drifter
observe` already wraps config errors this way (cli/app.py); this extends
the same idea to "the server is misconfigured but the config itself
parses" — a bad command, a command that isn't an MCP server at all, or one
that's simply slow to start.

`agent.mode: http` (F-38, docs/SPEC.md §5.1) check, added here rather than
left undiagnosable: confirms a loopback ephemeral port can actually be
bound (catching a real environment problem — a restrictive sandbox,
firewall, or exhausted local port range — before a real `drifter run`
wastes an agent invocation discovering it the hard way) and warns, without
failing, if `agent.env_var`'s name is already set in the CURRENT
environment — not fatal (`cli.subprocess_adapter.run_agent_subprocess_http`
overlays its own value on top regardless), but worth surfacing so a user
isn't silently surprised that an unrelated pre-existing variable got
overridden for the run.
"""

from __future__ import annotations

import os
import shutil
import socket
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

import anyio
import httpx2
from mcp import ClientSession

from mcp_drifter.cli.agent_adapters import AdapterError, adapter_command
from mcp_drifter.cli.config import (
    AgentConfig,
    ConfigError,
    DrifterConfig,
    PolicyConfig,
    ServerConfig,
    allowlist_origins,
    ignored_env_warnings,
    load_config,
    load_project_calibration,
    tasks_file_problem,
)
from mcp_drifter.auth.diagnose import AuthFinding, diagnose_auth
from mcp_drifter.auth.errors import UpstreamAuthRejected
from mcp_drifter.cli.stats import resolve_runs_dir
from mcp_drifter.cli.upstream import UpstreamGrant, connect_upstream, fetch_tool_manifest
from mcp_drifter.policy.classify import Classification, classify_manifest
from mcp_drifter.record.calibration import Calibration
from mcp_drifter.record.schema import ToolDescriptor
from mcp_drifter.replay.coverage import estimate_coverage


@dataclass
class ServerCheck:
    name: str
    ok: bool
    detail: str


def _describe_server(server: ServerConfig) -> str:
    """F-39: a `url`-configured server has no `command` to join -- joining
    `None` would raise `TypeError`, not report a useful message. This is
    the one place that distinction is made for `doctor`'s own messages,
    matching `cli/observe.py`'s identical `description` derivation."""
    return server.url if server.url is not None else " ".join(server.command)


async def _check_server(server: ServerConfig, timeout_seconds: float, grant: UpstreamGrant | None = None) -> ServerCheck:
    """Connects to `server` (stdio or, F-39, a `url`-configured Streamable
    HTTP endpoint) and attempts a real MCP `initialize` handshake.

    Bounded by `timeout_seconds` for the whole attempt — a command that
    spawns (or a URL that accepts a connection) but never speaks MCP
    (wrong executable, a plain shell command, a server hung at startup, an
    unrelated HTTP service on that URL) would otherwise block doctor
    forever rather than reporting "unreachable." `stdio_client`'s own
    shutdown sequence (mcp/client/stdio.py) tears the subprocess down
    cleanly even when its caller is cancelled mid-handshake — every wait
    inside is bounded and shielded — so a `fail_after` timeout here
    doesn't leak the spawned process; verified directly in
    tests/cli/test_doctor.py with a real-subprocess reproduction, not
    assumed from reading the SDK.
    """
    # `except*` (PEP 654), not plain `except`, throughout this try: an
    # httpx2 connectivity error (the F-39/url case) arrives wrapped in an
    # ExceptionGroup, not bare — confirmed empirically before writing this,
    # not assumed — since streamable_http_client only actually attempts a
    # connection once a real request is sent, deep inside the task group
    # `connect_upstream`/`ClientSession.initialize` opens; `except*`
    # handles both that and a plain (stdio-case) exception uniformly. PEP
    # 654 forbids `return` inside an `except*` block, so each clause sets
    # `failure` instead, returned once, after the try/except finishes.
    failure: ServerCheck | None = None
    try:
        with anyio.fail_after(timeout_seconds):
            async with connect_upstream(server, grant=grant) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    if grant is not None:
                        # F-46: the scopes the server granted exist now, once the credential has been exchanged;
                        # the connection closes right after, so read them inside it.
                        grant.snapshot()
    except* UpstreamAuthRejected as eg:
        # F-41/F-44: the server answered 401/403 to the configured credentials. Said plainly,
        # with the variable and the status, instead of the SDK's opaque error response.
        failure = ServerCheck(server.name, False, str(eg.exceptions[0]))
    except* ConfigError as eg:
        # The configured credential cannot even be built (variable unset, auth type not
        # supported yet): nothing was sent to the server.
        failure = ServerCheck(server.name, False, str(eg.exceptions[0]))
    except* TimeoutError:
        failure = ServerCheck(
            server.name,
            False,
            f"no response to initialize within {timeout_seconds:.0f}s "
            f"({_describe_server(server)!r}) — is this an MCP server?",
        )
    except* OSError as eg:
        # stdio_client's own contract (its docstring): OSError if the
        # server process cannot be spawned at all — bad executable path,
        # not found on PATH, no permission to execute, etc.
        failure = ServerCheck(
            server.name,
            False,
            f"could not start command {_describe_server(server)!r}: {eg.exceptions[0]}",
        )
    except* httpx2.TransportError as eg:
        failure = ServerCheck(
            server.name,
            False,
            f"could not connect to {_describe_server(server)!r}: {eg.exceptions[0]}",
        )
    except* Exception as eg:
        failure = ServerCheck(
            server.name,
            False,
            f"unexpected error talking to {server.name!r} ({_describe_server(server)!r}): {eg.exceptions[0]}",
        )
    if failure is not None:
        return failure
    return ServerCheck(server.name, True, "initialize handshake succeeded")


def _risk_phrase(risk: str) -> str:
    """A risk level as a reader would say it: both read-only levels are "read-only"."""
    return "read-only" if risk.startswith("read_only") else risk.replace("_", " ")


def _classify_server(server: ServerConfig, tools: list[ToolDescriptor], policy: PolicyConfig) -> dict[str, Classification]:
    return classify_manifest(tools, destructive_override=policy.destructive)


async def _check_and_classify_all(
    servers: list[ServerConfig], timeout_seconds: float, policy: PolicyConfig, runs_dir: Path | None = None
) -> list[tuple[ServerCheck, dict[str, Classification] | None, list[AuthFinding]]]:
    """One `anyio.run` for the whole doctor pass (connectivity + F-26
    classification together), rather than a separate `anyio.run` call per
    concern — classification is only even attempted for a server whose
    connectivity check already passed, and `None` distinguishes "not
    attempted, server unreachable" from "attempted, manifest fetch itself
    failed" (an empty dict) for `run_doctor`'s own reporting.

    Sequential, deliberately (kept from the previous connectivity-only
    version of this loop): Gate 1's real config has exactly one server,
    and interleaved subprocess spawns/output would only make a failure's
    cause harder to read for no real speed benefit here.
    """
    results: list[tuple[ServerCheck, dict[str, Classification] | None, list[AuthFinding]]] = []
    for server in servers:
        grant = UpstreamGrant(server)
        check = await _check_server(server, timeout_seconds, grant)
        # F-46: what the connection check cannot say (which step of the login chain is broken, whether the grant
        # drifted from the recorded sessions). Independent of connectivity, so it is reported either way.
        findings = await diagnose_auth(
            server,
            runs_dir=runs_dir or Path(".drifter/runs"),
            environ=os.environ,
            timeout_seconds=timeout_seconds,
            granted_scopes=grant.snapshot_scopes,
            connected=check.ok,
        )
        if not check.ok:
            results.append((check, None, findings))
            continue
        tools = await fetch_tool_manifest(server, timeout_seconds)
        classifications = _classify_server(server, tools, policy) if tools is not None else None
        results.append((check, classifications, findings))
    return results


def _check_http_agent_mode(agent: AgentConfig) -> ServerCheck:
    """`agent.mode: http` (F-38) has no `servers[]`-style connectivity to
    check — there's no URL to dial yet, only a port Drifter itself will
    bind when a real `drifter run` starts. What CAN be verified now: that
    binding a loopback ephemeral port actually works in this environment
    (a real, fast, harmless probe — bind, then close immediately), and
    whether `agent.env_var`'s name is already set (a warning, not a
    failure: `run_agent_subprocess_http` overlays its own value on top of
    the real environment regardless — see that function's own docstring
    for why replacing rather than overlaying was the bug this fix
    corrected — so a collision is never silently broken, only silently
    surprising if the user isn't told).
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
        finally:
            sock.close()
    except OSError as e:
        return ServerCheck("agent (mode: http)", False, f"could not bind a loopback port: {e}")

    if agent.env_var in os.environ:
        return ServerCheck(
            "agent (mode: http)",
            True,
            f"loopback binding OK; note: ${agent.env_var} is already set in this "
            "environment and will be overridden for the run",
        )
    return ServerCheck("agent (mode: http)", True, "loopback binding OK")


def _check_agent_adapter(agent: AgentConfig, servers: list[ServerConfig]) -> tuple[ServerCheck, list[str]]:
    """F-57: what `drifter run` would refuse for a built-in adapter, said before a run. The program must be on PATH
    (unless `executable` names it), and a server whose name the adapter cannot address is a warning, since the run
    may use another server."""
    assert agent.adapter is not None
    name = f"agent ({agent.adapter})"
    warnings = []
    for server in servers:
        try:
            adapter_command(agent.adapter, server.name, agent.executable)
        except AdapterError:
            warnings.append(
                f"[WARN] {name}: server {server.name!r} cannot be used with {agent.adapter} (names must be letters, "
                "digits, `_` and `-`)\n"
            )
    if agent.executable is not None:
        return ServerCheck(name, True, "executable set explicitly; not looked up on PATH"), warnings
    program = adapter_command(agent.adapter, "probe", None)[0]
    found = shutil.which(program)
    if found is None:
        return ServerCheck(name, False, f"`{program}` was not found on PATH; install it or set agent.executable"), warnings
    return ServerCheck(name, True, f"`{program}` found at {found}"), warnings


def run_doctor(config_path: Path | None = None, output_stream: TextIO = sys.stdout) -> bool:
    """Runs every Gate 1 doctor check, printing PASS/FAIL per check.

    Returns True iff every check passed — cli/app.py uses this to pick the
    process exit code (docs/SPEC.md §12: exit code 4 = config/connectivity
    error).
    """
    display_path = config_path or Path("drifter.yaml")
    try:
        config = load_config(config_path, merge_tasks=False)
        calibration = load_project_calibration(config_path)
    except ConfigError as e:
        output_stream.write(f"[FAIL] config ({display_path}): {e}\n")
        return False
    output_stream.write(f"[ OK ] config ({display_path}): parses, {len(config.servers)} server(s) declared\n")
    for server in config.servers:
        output_stream.writelines(f"[WARN] {line}\n" for line in ignored_env_warnings(server))
    # A broken tasks file only stops `run`/`report`, so it is a warning here, not a
    # failure: doctor's exit code 4 is for problems that stop the tool working.
    tasks_problem = tasks_file_problem(config, config_path)
    if tasks_problem:
        output_stream.write(
            f"[WARN] tasks_file: {tasks_problem} — `drifter run`/`report` will refuse until it is fixed\n"
        )

    timeout_seconds = calibration.doctor.connectivity_timeout_seconds

    runs_dir = resolve_runs_dir(config, config_path)
    results = anyio.run(_check_and_classify_all, config.servers, timeout_seconds, config.policy, runs_dir)
    all_ok = True
    for check, classifications, auth_findings in results:
        marker = "[ OK ]" if check.ok else "[FAIL]"
        output_stream.write(f"{marker} server {check.name!r}: {check.detail}\n")
        all_ok = all_ok and check.ok
        # F-46: a failed auth step stops the run (exit 4) like a failed connection; a warning never does.
        for finding in auth_findings:
            level = {"ok": "[ OK ]", "warn": "[WARN]", "fail": "[FAIL]"}[finding.level]
            output_stream.write(f"{level} auth {check.name!r} {finding.check}: {finding.detail}\n")
            all_ok = all_ok and finding.level != "fail"

        # F-26: only attempted when connectivity already succeeded (see
        # _check_and_classify_all) — reported as its own line(s), never
        # counted against all_ok (docs/PHASES.md's F-26 note: no live-mode
        # gate exists yet to actually block on this, only a surfaced
        # review, matching the http-agent-mode env_var-collision warning's
        # own precedent just above for "worth surfacing, not fatal").
        if check.ok and classifications is None:
            output_stream.write(f"[WARN] server {check.name!r}: could not fetch tool manifest for classification\n")
        elif classifications is not None:
            unresolved = sorted(name for name, c in classifications.items() if c.source == "unresolved")
            if unresolved:
                output_stream.write(
                    f"[WARN] server {check.name!r}: {len(unresolved)} of {len(classifications)} tool(s) have "
                    f"unresolved risk classification — review before live-mode use: {', '.join(unresolved)}\n"
                )
            else:
                output_stream.write(f"[ OK ] server {check.name!r}: all {len(classifications)} tool(s) classified\n")
            # F-52 (1.0.1): a tool whose name overruled a safer annotation. Not a failure (the more dangerous
            # level is already what is used), but the server is claiming something about the tool that is not true.
            # F-56: an allowlisted tool that is classified destructive is allowed on purpose or by mistake; either
            # way it is said out loud, never silently.
            # A tool that is also confirmation_required is not allowlisted at all (policy/safety.py), so it is warned
            # about whatever its classification: the allowlist entry is dead and the user should know.
            origins = allowlist_origins(config, config_path)
            confirmation = set(config.policy.confirmation_required)
            for name, classification in sorted(classifications.items()):
                where = ", ".join(origins.get(name, []))
                if where and name in confirmation:
                    output_stream.write(
                        f"[WARN] server {check.name!r}: {name} is allowlisted ({where}) but also "
                        "confirmation_required; the allowlist has no effect on it and its calls are still flagged\n"
                    )
                elif where and classification.risk == "destructive":
                    output_stream.write(
                        f"[WARN] server {check.name!r}: {name} is allowlisted ({where}) but classified destructive; "
                        "its calls will be reported, not flagged\n"
                    )
                if classification.overruled_annotation is not None:
                    output_stream.write(
                        f"[WARN] server {check.name!r}: {name}: annotation says "
                        f"{_risk_phrase(classification.overruled_annotation)}, name says "
                        f"{_risk_phrase(classification.risk)}; treated as {_risk_phrase(classification.risk)}\n"
                    )

    if config.agent is not None and config.agent.mode == "http":
        agent_check = _check_http_agent_mode(config.agent)
        marker = "[ OK ]" if agent_check.ok else "[FAIL]"
        output_stream.write(f"{marker} {agent_check.name}: {agent_check.detail}\n")
        all_ok = all_ok and agent_check.ok
    if config.agent is not None and config.agent.adapter is not None:
        adapter_check, adapter_warnings = _check_agent_adapter(config.agent, config.servers)
        marker = "[ OK ]" if adapter_check.ok else "[FAIL]"
        output_stream.write(f"{marker} {adapter_check.name}: {adapter_check.detail}\n")
        output_stream.writelines(adapter_warnings)
        all_ok = all_ok and adapter_check.ok

    _report_replay_coverage(config, calibration, output_stream, config_path)

    return all_ok


def _report_replay_coverage(
    config: DrifterConfig, calibration: Calibration, output_stream: TextIO, config_path: Path | None = None
) -> None:
    """DEC-027(c): projected replay coverage per configured server, from the
    recorded corpus alone (docs/CHANGELOG.md).

    Reported as [WARN]/[ OK ]/[INFO] and deliberately NEVER counted against
    `run_doctor`'s own return value: a thin corpus is a real, actionable
    finding but not a broken configuration, and doctor's boolean drives
    docs/SPEC.md §12's exit code 4 ("config/connectivity error"), which this
    is not. Same "surfaced, not fatal" precedent F-26's unresolved-
    classification warning above already set.

    Doctor is where this belongs for standalone use: `drifter run` shows the
    same estimate in its own pre-flight, but only once a user is already
    committed to a run and has a fixture argument in hand. A user asking
    "is my setup ready?" should be able to learn their corpus can't support
    a verdict without constructing a run to find out.
    """
    runs_dir = resolve_runs_dir(config, config_path)
    if not runs_dir.exists():
        output_stream.write(f"[INFO] replay corpus: nothing recorded yet at {runs_dir} — run `drifter observe` first\n")
        return

    session_paths = sorted(runs_dir.glob("*.jsonl"))
    for server in config.servers:
        estimate = estimate_coverage(session_paths, server.name)
        if not estimate.estimable:
            output_stream.write(f"[INFO] replay coverage {server.name!r}: {estimate.reason}\n")
            continue
        coverage = estimate.coverage or 0.0
        marker = "[WARN]" if coverage < calibration.fidelity_floor else "[ OK ]"
        detail = (
            f"~{coverage * 100:.0f}% projected from {estimate.sessions} recorded session(s) "
            f"({estimate.misses}/{estimate.total_calls} calls would MISS)"
        )
        if coverage < calibration.fidelity_floor:
            detail += (
                f" — below the {calibration.fidelity_floor:.2f} fidelity floor, so most "
                f"`drifter run` repeats would be excluded and the verdict UNKNOWN"
            )
        output_stream.write(f"{marker} replay coverage {server.name!r}: {detail}\n")
