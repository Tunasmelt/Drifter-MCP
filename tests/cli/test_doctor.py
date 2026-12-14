"""Tests for `drifter doctor` (F-37, Gate 1 scope: config + connectivity
only).

Includes a real-subprocess reproduction of the "server spawns but never
speaks MCP" case (test_check_server_times_out_against_a_non_mcp_process
below) — not just a static read of stdio_client's shutdown code — because
this exact class of bug (a cooperative-cancellation path hanging on an
uncancellable subprocess/thread read) has bitten this project twice
already (record/proxy.py's Prompt-2 shutdown hang, cli/observe.py's
Ctrl+C hang; see both files' docstrings/docs/CHANGELOG.md). `anyio.fail_after`
wrapping `stdio_client` + `ClientSession.initialize()` is a new use of
cooperative cancellation in this codebase and gets the same scrutiny.
"""

import io
import sys
from pathlib import Path

import anyio
import pytest

from mcp_drifter.cli.doctor import _check_server, run_doctor
from mcp_drifter.record.calibration import Calibration

FIXTURE_SERVER = str(Path(__file__).parent.parent / "fixtures" / "fake_server.py")


def _server(name: str, command: list[str]):
    from mcp_drifter.cli.config import ServerConfig

    return ServerConfig(name=name, command=command)


def _url_server(name: str, url: str):
    from mcp_drifter.cli.config import ServerConfig

    return ServerConfig(name=name, url=url)


def _drifter_yaml(tmp_path: Path, servers: list[tuple[str, list[str]]]) -> Path:
    # Single-quoted YAML scalars — sys.executable on Windows contains
    # backslashes, which double-quoted YAML strings misparse as escapes
    # (the same fix already applied in tests/cli/test_observe.py).
    lines = ["version: 1", "servers:"]
    for name, command in servers:
        command_yaml = ", ".join(f"'{part}'" for part in command)
        lines.append(f"  - name: {name}")
        lines.append(f"    command: [{command_yaml}]")
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config_path


# --- _check_server: direct, real-subprocess checks -------------------------


@pytest.mark.anyio
async def test_check_server_passes_against_the_real_fixture_server():
    server = _server("fake", [sys.executable, FIXTURE_SERVER])
    check = await _check_server(server, timeout_seconds=10)
    assert check.ok is True
    assert "succeeded" in check.detail


@pytest.mark.anyio
async def test_check_server_reports_actionable_error_for_missing_executable():
    server = _server("bad", ["this-executable-does-not-exist-anywhere", "--flag"])
    check = await _check_server(server, timeout_seconds=5)
    assert check.ok is False
    # Actionable: names the command it tried, not a bare traceback.
    assert "this-executable-does-not-exist-anywhere" in check.detail


@pytest.mark.anyio
async def test_check_server_times_out_against_a_non_mcp_process():
    """A real subprocess that spawns successfully but never speaks a word
    of MCP (here: `python -c "import time; time.sleep(30)"`) must be
    reported as unreachable within a bounded time, not hang doctor
    indefinitely. This is a genuine repro of the risky case, run against a
    real child process — not a mock — specifically because this codebase
    has already hit two separate uncancellable-hang bugs on cooperative
    cancellation paths (see this file's module docstring).
    """
    server = _server("slow", [sys.executable, "-c", "import time; time.sleep(30)"])

    start = anyio.current_time()
    with anyio.fail_after(8):  # the test's own outer bound: proves _check_server didn't hang
        check = await _check_server(server, timeout_seconds=1)
    elapsed = anyio.current_time() - start

    assert check.ok is False
    assert "no response" in check.detail
    assert elapsed < 8  # returned well inside the test's outer bound, not right at it


@pytest.mark.anyio
async def test_check_server_reports_actionable_error_for_an_unreachable_url():
    """F-39: a `url`-configured server's connectivity failure must be
    actionable too, not an unhandled `ExceptionGroup` -- confirmed
    empirically before writing the `except* httpx2.TransportError` clause
    this locks in: `streamable_http_client` fails asynchronously, deep
    inside a task group, wrapped in a group, not like stdio's synchronous
    bare `OSError`."""
    server = _url_server("bad", "http://127.0.0.1:1/mcp")  # a real, always-refused port
    with anyio.fail_after(10):
        check = await _check_server(server, timeout_seconds=5)
    assert check.ok is False
    assert "127.0.0.1:1" in check.detail


# --- run_doctor: end-to-end config + connectivity ---------------------------


def test_run_doctor_bad_server_url_is_actionable(tmp_path):
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\nservers:\n  - name: remote\n    url: http://127.0.0.1:1/mcp\n", encoding="utf-8"
    )

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    assert ok is False
    text = out.getvalue()
    assert "[ OK ] config" in text  # config itself parsed fine
    assert "[FAIL] server 'remote'" in text
    assert "127.0.0.1:1" in text


# --- run_doctor: config + full end-to-end -----------------------------------


def test_run_doctor_missing_config_file_is_actionable(tmp_path):
    out = io.StringIO()
    ok = run_doctor(config_path=tmp_path / "nope.yaml", output_stream=out)
    assert ok is False
    text = out.getvalue()
    assert "[FAIL]" in text
    assert "not found" in text


def test_run_doctor_malformed_yaml_is_actionable(tmp_path):
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text("servers: [unterminated", encoding="utf-8")

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    assert ok is False
    assert "[FAIL]" in out.getvalue()
    assert "not valid YAML" in out.getvalue()


def test_run_doctor_schema_invalid_yaml_is_actionable(tmp_path):
    """Distinct from test_run_doctor_malformed_yaml_is_actionable: this YAML
    parses fine but fails drifter.yaml's own schema (no `servers:` at all)
    — a different failure mode than a YAML syntax error, and one of the
    three the user explicitly named (bad server command, missing config
    file, malformed drifter.yaml)."""
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")  # valid YAML, no `servers:`

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    assert ok is False
    text = out.getvalue()
    assert "[FAIL]" in text
    assert "is invalid" in text


def test_run_doctor_bad_server_command_is_actionable(tmp_path):
    config_path = _drifter_yaml(tmp_path, [("crm", ["this-executable-does-not-exist-anywhere"])])

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    assert ok is False
    text = out.getvalue()
    assert "[ OK ] config" in text  # config itself parsed fine
    assert "[FAIL] server 'crm'" in text
    assert "this-executable-does-not-exist-anywhere" in text


def test_run_doctor_clean_pass_against_a_valid_gate1_config(tmp_path):
    """The exact scenario the user asked to confirm: a clean pass against
    a valid Gate 1-era drifter.yaml (one real server, real fixture)."""
    config_path = _drifter_yaml(tmp_path, [("fake", [sys.executable, FIXTURE_SERVER])])

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()

    assert ok is True
    assert "[ OK ] config" in text
    assert "[ OK ] server 'fake': initialize handshake succeeded" in text
    assert "[FAIL]" not in text


# --- F-26: tool risk classification, surfaced via doctor --------------------

CLASSIFIABLE_SERVER = str(Path(__file__).parent.parent / "fixtures" / "classifiable_server.py")


def test_run_doctor_surfaces_unresolved_classifications_against_a_real_server(tmp_path):
    """fake_server.py's real tools (add/echo/fail) match no MCP annotation
    and no name-heuristic prefix -- a real, honest "we don't know" result,
    not a hypothetical. F-26's own "Done when" bar: doctor surfaces every
    one for review, still an overall clean pass (ok is True — no live-mode
    gate exists yet to hard-block on this, see doctor.py's own docstring).
    """
    config_path = _drifter_yaml(tmp_path, [("fake", [sys.executable, FIXTURE_SERVER])])

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()

    assert ok is True
    assert "[WARN] server 'fake': 3 of 3 tool(s) have unresolved risk classification" in text
    assert "add" in text
    assert "echo" in text
    assert "fail" in text


def test_run_doctor_reports_a_clean_classification_pass_when_nothing_is_unresolved(tmp_path):
    """classifiable_server.py's tools (get_status, delete_record) both
    resolve via the name heuristic -- a real, clean [ OK ] classification
    line, not just the absence of a [WARN]."""
    config_path = _drifter_yaml(tmp_path, [("classifiable", [sys.executable, CLASSIFIABLE_SERVER])])

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()

    assert ok is True
    assert "[ OK ] server 'classifiable': all 2 tool(s) classified" in text
    assert "[WARN]" not in text


def test_run_doctor_honors_the_destructive_policy_override(tmp_path):
    """A tool the heuristic would call read-only (get_status) but the
    USER has explicitly listed under policy.destructive must not appear
    as unresolved -- it resolved, just to something the user, not an
    automated tier, decided."""
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: classifiable\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        "policy:\n  destructive: [get_status]\n",
        encoding="utf-8",
    )

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()

    assert ok is True
    assert "[ OK ] server 'classifiable': all 2 tool(s) classified" in text
    assert "[WARN]" not in text


def test_run_doctor_against_the_real_repo_drifter_yaml():
    """The actual drifter.yaml at the repo root (Gate 0 item 5's dogfood
    pairing: Claude Code + the filesystem MCP server) — confirms doctor
    produces a clean pass against real project config, not just a
    purpose-built fixture. Skipped if that server isn't actually
    reachable in this environment (e.g. npx/@modelcontextprotocol/
    server-filesystem not installed here) rather than failing the suite
    on an environment difference unrelated to drifter doctor's own logic.
    """
    repo_root = Path(__file__).resolve().parents[2]
    config_path = repo_root / "drifter.yaml"
    if not config_path.exists():
        pytest.skip("no drifter.yaml at repo root")

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    if not ok:
        pytest.skip(f"real dogfood server not reachable in this environment:\n{out.getvalue()}")
    assert "[ OK ] config" in out.getvalue()


# --- agent.mode: http diagnosability (F-38) ---------------------------------


def _drifter_yaml_with_http_agent(tmp_path: Path, env_var: str = "DRIFTER_PROXY_URL") -> Path:
    config_path = _drifter_yaml(tmp_path, [("fake", [sys.executable, FIXTURE_SERVER])])
    text = config_path.read_text(encoding="utf-8")
    text += f"\nagent:\n  command: ['python', 'agent.py']\n  mode: http\n  env_var: {env_var}\n"
    config_path.write_text(text, encoding="utf-8")
    return config_path


def test_run_doctor_passes_an_http_agent_mode_when_loopback_binding_works(tmp_path):
    config_path = _drifter_yaml_with_http_agent(tmp_path)
    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    assert ok is True
    assert "[ OK ] agent (mode: http)" in out.getvalue()


def test_run_doctor_warns_when_env_var_collides_with_an_existing_variable(tmp_path, monkeypatch):
    """Not fatal (the real run overlays it on top anyway -- see
    cli/subprocess_adapter.py's run_agent_subprocess_http), but worth
    surfacing: a user who already has DRIFTER_PROXY_URL set in their own
    shell for an unrelated reason should be told, not silently
    surprised."""
    monkeypatch.setenv("DRIFTER_PROXY_URL", "http://something-else:1234/mcp")
    config_path = _drifter_yaml_with_http_agent(tmp_path)
    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()
    assert ok is True  # a warning, not a failure
    assert "DRIFTER_PROXY_URL" in text
    assert "already set" in text


def test_run_doctor_reports_failure_when_loopback_binding_is_unavailable(tmp_path, monkeypatch):
    """The one failure branch _check_http_agent_mode has that no other
    test exercises -- simulated (a real environment where this happens,
    e.g. a locked-down sandbox or no loopback interface, is not
    reliably reproducible on demand), but the ONLY way to confirm the
    actual failure path -- catching OSError and reporting it actionably,
    not crashing doctor itself -- rather than trusting it by reading the
    source alone."""
    import types

    import mcp_drifter.cli.doctor as doctor_module

    class _FakeSocket:
        def bind(self, *args, **kwargs):
            raise OSError("simulated: no permission to bind a loopback socket")

        def close(self):
            pass

    # Replaces the NAME `socket` inside cli.doctor's own namespace with a
    # fake stand-in module -- NOT `doctor_module.socket.socket`, which
    # would mutate the real, shared stdlib `socket` module object itself
    # (import socket always binds the same module object everywhere), and
    # did exactly that in this test's first version: asyncio's own
    # Windows event-loop setup uses socket.socketpair(), which calls
    # .bind() as a fallback, so a global patch broke anyio.run() itself
    # rather than exercising doctor's own error handling. This scopes the
    # fake to cli.doctor's own call site only.
    fake_socket_module = types.SimpleNamespace(
        socket=lambda *a, **kw: _FakeSocket(),
        AF_INET=doctor_module.socket.AF_INET,
        SOCK_STREAM=doctor_module.socket.SOCK_STREAM,
    )
    monkeypatch.setattr(doctor_module, "socket", fake_socket_module)

    config_path = _drifter_yaml_with_http_agent(tmp_path)
    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()

    assert ok is False
    assert "[FAIL] agent (mode: http)" in text
    assert "could not bind" in text


def test_run_doctor_subprocess_mode_agent_is_not_checked_for_http_binding(tmp_path):
    """mode: subprocess (the default, and every pre-F-38 config) must not
    suddenly grow a new doctor check it never needed."""
    config_path = _drifter_yaml(tmp_path, [("fake", [sys.executable, FIXTURE_SERVER])])
    text = config_path.read_text(encoding="utf-8") + "\nagent:\n  command: ['python', 'agent.py']\n"
    config_path.write_text(text, encoding="utf-8")

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    assert ok is True
    assert "agent (mode:" not in out.getvalue()


def test_calibration_doctor_timeout_has_a_default():
    assert Calibration().doctor.connectivity_timeout_seconds == 10


@pytest.fixture
def anyio_backend():
    return "asyncio"


# --- DEC-027(c): projected replay coverage ----------------------------------


def _record_dir_config(tmp_path: Path, runs_dir: Path) -> Path:
    config_path = _drifter_yaml(tmp_path, [("srv", [sys.executable, FIXTURE_SERVER])])
    text = config_path.read_text(encoding="utf-8")
    text += f"\nrecord:\n  dir: '{runs_dir.as_posix()}'\n"
    config_path.write_text(text, encoding="utf-8")
    return config_path


def _session(dir_path: Path, session_id: str, paths: list[str], server: str = "srv") -> None:
    from mcp_drifter.record.schema import Environment, SessionStart, ToolCall, ToolDescriptor, ToolsList

    dir_path.mkdir(parents=True, exist_ok=True)
    served = [ToolDescriptor(name="read_file", description="d", input_schema={})]
    lines = [
        SessionStart(
            session_id=session_id, seq=0, started_at="2026-08-25T00:00:00Z",
            environment=Environment(tool_manifest_hash="h"), raw_frame_offset=0,
        ).model_dump_json(),
        ToolsList(
            session_id=session_id, seq=1, timestamp="2026-08-25T00:00:00Z", server=server,
            tools_raw=served, tools_served=served, raw_frame_offset=1,
        ).model_dump_json(),
    ]
    for i, path_arg in enumerate(paths, start=2):
        lines.append(
            ToolCall(
                session_id=session_id, seq=i, timestamp="2026-08-25T00:00:01Z", server=server,
                tool_name="read_file", arguments={"path": path_arg},
                result_shape={"type": "object", "keys": []},
                is_error=False, duration_ms=1.0, fault=False, raw_frame_offset=i * 100,
            ).model_dump_json()
        )
    (dir_path / f"{session_id}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_doctor_warns_when_projected_replay_coverage_is_below_the_floor(tmp_path):
    """DEC-027(c): a user asking "is my setup ready?" learns their corpus
    can't support a verdict WITHOUT having to construct a run to find out."""
    runs_dir = tmp_path / "runs"
    _session(runs_dir, "a", ["/x"])
    _session(runs_dir, "b", ["/y"])  # wholly disjoint -> 0% projected

    out = io.StringIO()
    run_doctor(config_path=_record_dir_config(tmp_path, runs_dir), output_stream=out)

    output = out.getvalue()
    assert "[WARN] replay coverage 'srv'" in output
    assert "fidelity floor" in output


def test_doctor_reports_ok_when_projected_coverage_clears_the_floor(tmp_path):
    runs_dir = tmp_path / "runs"
    _session(runs_dir, "a", ["/x"])
    _session(runs_dir, "b", ["/x"])  # identical -> 100% projected

    out = io.StringIO()
    run_doctor(config_path=_record_dir_config(tmp_path, runs_dir), output_stream=out)

    assert "[ OK ] replay coverage 'srv'" in out.getvalue()


def test_doctor_coverage_never_counts_against_the_exit_code(tmp_path):
    """A thin corpus is a real finding but not a config/connectivity error,
    and run_doctor's boolean drives docs/SPEC.md §12's exit code 4. The
    server here is genuinely reachable, so a 0%-coverage corpus must not
    flip the result to False."""
    runs_dir = tmp_path / "runs"
    _session(runs_dir, "a", ["/x"])
    _session(runs_dir, "b", ["/y"])

    out = io.StringIO()
    ok = run_doctor(config_path=_record_dir_config(tmp_path, runs_dir), output_stream=out)

    assert "[WARN] replay coverage" in out.getvalue()
    assert ok is True


def test_doctor_says_so_when_nothing_has_been_recorded_yet(tmp_path):
    out = io.StringIO()
    run_doctor(config_path=_record_dir_config(tmp_path, tmp_path / "never_recorded"), output_stream=out)
    assert "nothing recorded yet" in out.getvalue()


CONFLICTING_SERVER = str(Path(__file__).parent.parent / "fixtures" / "conflicting_server.py")


def test_run_doctor_warns_when_a_tools_name_overrules_its_read_only_annotation(tmp_path):
    """F-52 (1.0.1): one [WARN] per conflicting tool, naming both readings and the outcome. A warning, never a
    failure: the tool is already treated as the more dangerous level, so nothing unsafe happens."""
    config_path = _drifter_yaml(tmp_path, [("conflicting", [sys.executable, CONFLICTING_SERVER])])

    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()

    assert ok is True
    assert (
        "[WARN] server 'conflicting': delete_repo: annotation says read-only, name says destructive; "
        "treated as destructive\n"
    ) in text
    assert text.count("annotation says") == 1  # get_user agrees with its annotation


def test_run_doctor_warns_when_an_allowlisted_tool_is_classified_destructive(tmp_path):
    """F-56: a destructive tool is never allowlisted silently."""
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: classifiable\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        "policy:\n  allow: [delete_record, get_status]\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    ok = run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()
    assert ok is True
    assert (
        "[WARN] server 'classifiable': delete_record is allowlisted (policy.allow) but classified destructive; "
        "its calls will be reported, not flagged\n"
    ) in text
    assert "get_status is allowlisted" not in text  # read-only: nothing to warn about


def test_doctor_names_the_task_an_allowlisted_destructive_tool_comes_from_including_an_approved_mined_task(tmp_path):
    """Found by audit: the warning always said policy.allow, and doctor never saw an approved mined task's list."""
    (tmp_path / "task_candidates.yaml").write_text(
        "version: 1\nserver: classifiable\ncandidates:\n"
        "  - id: mined\n    status: approved\n    prompt: p\n    allowed: [delete_record]\n    assert: {}\n",
        encoding="utf-8",
    )
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: classifiable\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        "tasks:\n  - id: inline\n    prompt: q\n    allowed: [delete_record]\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    assert run_doctor(config_path=config_path, output_stream=out) is True
    assert (
        "[WARN] server 'classifiable': delete_record is allowlisted (task 'inline', task 'mined') but classified "
        "destructive; its calls will be reported, not flagged\n"
    ) in out.getvalue()


def test_doctor_says_a_confirmation_required_allowlisted_tool_is_still_flagged(tmp_path):
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: classifiable\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        "policy:\n  allow: [delete_record]\n  confirmation_required: [delete_record]\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    run_doctor(config_path=config_path, output_stream=out)
    assert (
        "[WARN] server 'classifiable': delete_record is allowlisted (policy.allow) but also confirmation_required; "
        "the allowlist has no effect on it and its calls are still flagged\n"
    ) in out.getvalue()


def test_doctor_checks_the_claude_code_adapter_can_run(tmp_path, monkeypatch):
    """Found by audit: doctor passed with `claude` missing and a server name the adapter refuses."""
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: 'my server'\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        "agent: claude-code\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    assert run_doctor(config_path=config_path, output_stream=out) is False
    text = out.getvalue()
    assert "[FAIL] agent (claude-code): `claude` was not found on PATH; install it or set agent.executable\n" in text
    assert (
        "[WARN] agent (claude-code): server 'my server' cannot be used with claude-code (names must be letters, "
        "digits, `_` and `-`)\n"
    ) in text


def test_doctor_passes_the_claude_code_adapter_with_an_executable_override(tmp_path):
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: classifiable\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        f"agent:\n  adapter: claude-code\n  executable: ['{sys.executable}', 'claude_stub.py']\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    assert run_doctor(config_path=config_path, output_stream=out) is True
    assert "[ OK ] agent (claude-code): executable set explicitly; not looked up on PATH\n" in out.getvalue()


def test_doctor_checks_the_codex_adapter_can_run(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: 'a.b'\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        "agent: codex\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    assert run_doctor(config_path=config_path, output_stream=out) is False
    text = out.getvalue()
    assert "[FAIL] agent (codex): `codex` was not found on PATH; install it or set agent.executable\n" in text
    assert (
        "[WARN] agent (codex): server 'a.b' cannot be used with codex (names must be letters, digits, `_` and `-`)\n"
    ) in text


def test_a_servers_env_reference_reaches_the_spawned_server(tmp_path, monkeypatch):
    """F-58 end to end: the variable named by `${VAR}` is resolved from Drifter's environment and handed to the real
    spawned server (the MCP SDK otherwise passes only a small safe default environment)."""
    gate = tmp_path / "needs_key.py"
    gate.write_text(
        "import os, runpy, sys\n"
        "if os.environ.get('API_KEY') != 'value-from-drifter-env':\n"
        "    sys.exit('API_KEY missing')\n"
        f"runpy.run_path({str(CLASSIFIABLE_SERVER)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CRM_KEY", "value-from-drifter-env")
    config_path = tmp_path / "drifter.yaml"
    body = (
        "version: 1\n"
        f"servers:\n  - name: gated\n    command: ['{sys.executable}', '{gate}']\n"
    )
    config_path.write_text(body + "    env: {API_KEY: '${CRM_KEY}'}\n", encoding="utf-8")
    out = io.StringIO()
    assert run_doctor(config_path=config_path, output_stream=out) is True, out.getvalue()
    assert "[ OK ] server 'gated': all " in out.getvalue()

    config_path.write_text(body, encoding="utf-8")  # the same server without the env reference cannot start
    assert run_doctor(config_path=config_path, output_stream=io.StringIO()) is False



def test_doctor_names_ignored_env_entries_by_key_only(tmp_path):
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        f"servers:\n  - name: classifiable\n    command: ['{sys.executable}', '{CLASSIFIABLE_SERVER}']\n"
        "    env: {API_KEY: sk-live-doctor-secret, 'X=sk-live-in-key': y}\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    run_doctor(config_path=config_path, output_stream=out)
    text = out.getvalue()
    assert "sk-live" not in text
    assert (
        "[WARN] server 'classifiable': env API_KEY is not a ${VAR} reference, so it is not passed to the server; "
        "export the value and write `API_KEY: \"${API_KEY}\"`\n"
    ) in text
    assert "[WARN] server 'classifiable': env entry 2 is not a variable name, so it is not passed to the server\n" in text
