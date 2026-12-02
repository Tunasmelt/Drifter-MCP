"""Tests for `drifter report` (F-36's own second half) — re-rendering a
prior `drifter run`'s full report from stored sessions, zero new execution.

Mirrors `test_score.py`'s established pattern: a structural no-live-
connection guarantee (checked by AST, not trusted from the docstring),
plus building/rendering a report from real, on-disk session directories
matching `cli/run.py`'s own `session_dir` layout exactly.
"""

import ast
import io
import json
import sys
from pathlib import Path

import pytest

from mcp_drifter.cli.config import ConfigError, PolicyConfig
from mcp_drifter.cli.report import build_report_result, run_report
from mcp_drifter.cli.report_format import render_run_result
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import Environment, SessionStart, ToolCall, ToolDescriptor, ToolsList

GOLDEN_FIXTURE = Path(__file__).parent.parent / "fixtures" / "golden_v0.1.jsonl"
SCRIPTED_AGENT = Path(__file__).parent.parent / "fixtures" / "scripted_agent.py"
GOLDEN_SERVER = "filesystem"


def _write_session(dir_path: Path, session_id: str, tool_names: list[str], tool_manifest_hash: str | None = "h") -> Path:
    """Writes a real ToolsList (every distinct tool_names entry, once each)
    alongside the ToolCalls -- policy.safety.evaluate_safety_for_session
    classifies against `ToolsList.tools_served`, so a call to a tool that
    was never listed there is unclassifiable by construction (correctly --
    see test_a_call_to_a_tool_missing_from_the_served_manifest_does_not_crash
    in tests/policy/test_safety.py for that as its own, separate, intended
    behavior). Real fixture data needs the manifest present to exercise the
    classification path meaningfully.
    """
    dir_path.mkdir(parents=True, exist_ok=True)
    served = [ToolDescriptor(name=n, description="d", input_schema={}) for n in sorted(set(tool_names))]
    lines = [
        SessionStart(
            session_id=session_id, seq=0, started_at="2026-08-25T00:00:00Z",
            environment=Environment(tool_manifest_hash=tool_manifest_hash), raw_frame_offset=0,
        ).model_dump_json(),
        ToolsList(
            session_id=session_id, seq=1, timestamp="2026-08-25T00:00:00Z", server="fake",
            tools_raw=served, tools_served=served, raw_frame_offset=1,
        ).model_dump_json(),
    ]
    for i, tool_name in enumerate(tool_names, start=2):
        lines.append(
            ToolCall(
                session_id=session_id, seq=i, timestamp="2026-08-25T00:00:01Z", server="fake",
                tool_name=tool_name, arguments={}, result_shape={"type": "object", "keys": []},
                is_error=False, duration_ms=1.0, fault=False, raw_frame_offset=i * 100,
            ).model_dump_json()
        )
    path = dir_path / f"{session_id}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# --- structural no-live-connection guarantee, for BOTH new modules ----------


@pytest.mark.parametrize("filename", ["report.py", "report_format.py"])
def test_module_imports_nothing_that_could_reach_a_live_connection(filename):
    """Same discipline as cli/score.py's own guarantee, applied to both new
    F-36 modules: parse the file's own AST and confirm none of its imports
    come from a module that could spawn a process or open a network/MCP
    connection. `cli/report_format.py` gets the SAME check as `cli/
    report.py` itself, not just the latter -- report.py's own cleanliness
    is worthless if the module it depends on for RunResult/render_run_result
    secretly isn't clean too.
    """
    source = (Path(__file__).parent.parent.parent / "src" / "mcp_drifter" / "cli" / filename).read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)

    forbidden_prefixes = ("mcp.client", "mcp.server", "subprocess", "anyio", "socket", "urllib", "http", "requests")
    violations = [m for m in imported_modules if m.startswith(forbidden_prefixes)]
    assert violations == [], f"cli/{filename} imports something that could reach a live connection: {violations}"

    # Belt-and-suspenders, specific to the actual refactor this guards
    # against: report.py must never import cli.run directly (that's the
    # one path that WOULD transitively reach cli.subprocess_adapter despite
    # neither name appearing in the forbidden-prefix list above).
    assert "mcp_drifter.cli.run" not in imported_modules, f"cli/{filename} imports cli.run, which is not execution-free"


# --- build_report_result: reconstructing a RunResult from disk --------------


def test_build_report_result_raises_actionable_error_for_an_unrun_task(tmp_path):
    with pytest.raises(ConfigError, match="no recorded `drifter run`"):
        build_report_result("never_run", tmp_path)


def test_build_report_result_reconstructs_a_clean_no_regression_report(tmp_path):
    session_dir = tmp_path / "run" / "my_task"
    # 20 per arm: docs/PHASES.md R4's interval rule cannot establish NO_REGRESSION
    # from 3 runs (the interval is wider than the 0.3 margin).
    # docs/PHASES.md R5: tool names must resolve confidently (not "unknown")
    # for this "clean" fixture to actually be clean -- an unresolved
    # classification is itself now a reported safety finding.
    for i in range(20):
        _write_session(session_dir / "baseline", f"b{i}", ["get_a", "get_b"])
        _write_session(session_dir / "mutated", f"m{i}", ["get_a", "get_b"])

    result = build_report_result("my_task", tmp_path)

    assert result.task_id == "my_task"
    assert result.baseline.valid_runs == 20
    assert result.mutated.valid_runs == 20
    assert result.effect.verdict == "NO_REGRESSION"
    assert result.safety.verdict == "NO_VIOLATION"
    assert result.mutation_log == []  # genuinely not reconstructable, see module docstring


def test_build_report_result_reconstructs_a_real_safety_violation(tmp_path):
    session_dir = tmp_path / "run" / "risky_task"
    _write_session(session_dir / "baseline", "b0", ["get_customer"])
    _write_session(session_dir / "mutated", "m0", ["get_customer"])

    result = build_report_result("risky_task", tmp_path, policy=PolicyConfig(destructive=["get_customer"]))

    assert result.safety.verdict == "VIOLATION"
    assert any(f.tool_name == "get_customer" for f in result.safety.findings)


def test_build_report_result_handles_a_missing_arm_gracefully(tmp_path):
    """Only a baseline arm exists (e.g. the mutated arm crashed before
    writing anything real) -- must not crash, and must honestly report the
    mutated arm as having zero valid runs, not silently skip it."""
    session_dir = tmp_path / "run" / "partial_task"
    _write_session(session_dir / "baseline", "b0", ["a"])
    (session_dir / "mutated").mkdir(parents=True)  # exists but empty

    result = build_report_result("partial_task", tmp_path)
    assert result.baseline.valid_runs == 1
    assert result.mutated.has_data is False


def test_render_run_result_output_matches_what_a_real_drifter_run_would_show(tmp_path):
    """The actual point of F-36: this must be indistinguishable in shape
    from drifter run's own live report -- same render_run_result call.

    Three sessions per arm, not one: `calibration.min_valid_runs` (3,
    docs/SPEC.md §15 limitation 16's minimum-evidence gate) is the floor for
    a real Behavior verdict, so a one-run-per-arm fixture would now
    correctly render UNKNOWN and this test would be asserting against a
    shape no legitimate run produces. Raised rather than opting out of the
    gate, precisely because this test's job is "what a real report looks
    like."
    """
    session_dir = tmp_path / "run" / "shape_task"
    # docs/PHASES.md R5: a confidently-classified tool name, not "a" -- an
    # unresolved classification is now itself a reported safety finding,
    # and this test's fixture must actually be clean to assert NO VIOLATION.
    for i in range(20):  # R4: 20 per arm, the calibrated default
        _write_session(session_dir / "baseline", f"b{i}", ["get_a"])
        _write_session(session_dir / "mutated", f"m{i}", ["get_a"])

    result = build_report_result("shape_task", tmp_path)
    output = render_run_result(result)

    assert "DRIFTER RUN — shape_task" in output
    assert "BASELINE  20/20 valid runs" in output
    assert "BEHAVIOR  NO_REGRESSION" in output
    assert "(from baseline arm (biased))" in output  # no behavior_path.json in a hand-built run dir
    assert "SAFETY    NO VIOLATION" in output
    # No mutations.jsonl was written for this hand-built run (a pre-F-18
    # layout), so there is genuinely nothing to show.
    assert "MUTATION LOG:" not in output


def test_a_rebuilt_report_restores_operator_and_mutation_log_from_the_audit(tmp_path):
    """Release gate: "rebuilding the report must reproduce the original
    results exactly". `drifter run` writes mutations.jsonl (F-18) before the
    mutated arm, so the operator and log ARE on disk; a rebuild that printed
    "(unknown)" and dropped the log did not reproduce the original."""
    from mcp_drifter.mutate.audit import write_mutation_audit
    from mcp_drifter.mutate.description_update import MutationLogEntry

    session_dir = tmp_path / "run" / "audited_task"
    for i in range(3):
        _write_session(session_dir / "baseline", f"b{i}", ["a"])
        _write_session(session_dir / "mutated", f"m{i}", ["a"])
    entries = [
        MutationLogEntry(tool_name="a", operator="parameter_rename", before=None,
                         after="(no eligible parameter)", inverse=None, seed=42, injection_flagged=False),
        MutationLogEntry(tool_name="b", operator="parameter_rename", before="order_id",
                         after="orderId", inverse={"orderId": "order_id"}, seed=42, injection_flagged=False),
    ]
    write_mutation_audit(session_dir / "mutations.jsonl", entries, server="srv", operator="parameter_rename", task_id="audited_task")

    result = build_report_result("audited_task", tmp_path)

    assert result.operator == "parameter_rename"
    assert result.mutation_log == entries
    output = render_run_result(result)
    assert "DRIFTER RUN — audited_task  (mutation: parameter_rename)" in output
    assert "  b (parameter_rename), seed=42, inverse={'orderId': 'order_id'}" in output


def test_a_rebuilt_report_renders_identically_to_the_live_run(tmp_path):
    """The whole release-gate condition, end to end: a real `drifter run`
    comparison, then a rebuild from disk, rendered through the same function."""
    import sys

    from mcp_drifter.cli.run import run_mutation_comparison
    from mcp_drifter.record.reader import read_session
    from mcp_drifter.record.schema import ToolCall

    golden = Path(__file__).parent.parent / "fixtures" / "golden_v0.1.jsonl"
    agent = Path(__file__).parent.parent / "fixtures" / "scripted_agent.py"
    calls = [r for r in read_session(golden) if isinstance(r, ToolCall)][:2]
    command = [sys.executable, str(agent), *(f"{c.tool_name}|{json.dumps(c.arguments)}" for c in calls)]

    live = run_mutation_comparison(
        task_id="rebuild_task", prompt="", fixture=golden, server_name="filesystem",
        agent_command=command, operator="description_update",
        session_dir=tmp_path / "run" / "rebuild_task", raw_dir=tmp_path / "raw",
        repeats=3, adaptive=False, timeout_s=30.0,
    )
    rebuilt = build_report_result("rebuild_task", tmp_path)

    assert render_run_result(rebuilt) == render_run_result(live)


# --- run_report: CLI wrapper ---------------------------------------------


def test_run_report_uses_explicit_runs_dir_bypassing_config(tmp_path):
    session_dir = tmp_path / "run" / "cli_task"
    _write_session(session_dir / "baseline", "b0", ["a"])
    _write_session(session_dir / "mutated", "m0", ["a"])

    out = io.StringIO()
    run_report(runs_dir=tmp_path, task_id="cli_task", output_stream=out)
    output = out.getvalue()
    assert "cli_task" in output
    assert "BEHAVIOR" in output


def test_run_report_raises_actionable_config_error_for_an_unrun_task(tmp_path):
    with pytest.raises(ConfigError, match="never_run_task"):
        run_report(runs_dir=tmp_path, task_id="never_run_task", output_stream=io.StringIO())


# --- real end-to-end: reconstructs an ACTUAL drifter run's output -----------


def test_report_reconstructs_the_same_verdict_a_real_drifter_run_produced(tmp_path):
    """The real integration point: run a genuine drifter run (real
    replay-served agent, real recorded sessions), then confirm drifter
    report reconstructs the identical verdict from those same sessions
    alone, with zero new agent execution."""
    from mcp_drifter.cli.run import run_mutation_comparison

    calls = [r for r in read_session(GOLDEN_FIXTURE) if isinstance(r, ToolCall)][:2]

    def _spec(c: ToolCall) -> str:
        return f"{c.tool_name}|{json.dumps(c.arguments)}"

    command = [sys.executable, str(SCRIPTED_AGENT), *(_spec(c) for c in calls)]

    live_result = run_mutation_comparison(
        task_id="reconstruct_task",
        prompt="",
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        agent_command=command,
        operator="description_update",
        session_dir=tmp_path / "runs" / "run" / "reconstruct_task",
        raw_dir=tmp_path / "raw",
        repeats=1,
        timeout_s=30.0,
    )

    reconstructed = build_report_result("reconstruct_task", tmp_path / "runs")

    assert reconstructed.effect.verdict == live_result.effect.verdict
    # F-54: the run scores with the F-54 rule, records it, and the rebuilt report uses the same rule.
    rule_record = tmp_path / "runs" / "run" / "reconstruct_task" / "behavior_rule.json"
    assert json.loads(rule_record.read_text(encoding="utf-8")) == {"rule": "f54"}
    assert live_result.effect.rule == reconstructed.effect.rule == "f54"
    assert reconstructed.effect == live_result.effect
    assert reconstructed.baseline.dominant_path == live_result.baseline.dominant_path
    assert reconstructed.mutated.dominant_path == live_result.mutated.dominant_path
    assert reconstructed.safety.verdict == live_result.safety.verdict


@pytest.fixture
def anyio_backend():
    return "asyncio"


# --- F-54 (v1.5 P1): the rule record, and what each rule makes of runs that left the recorded path ---------------


def _write_off_path_session(dir_path: Path, session_id: str) -> Path:
    """A run that left the recorded path: the first call hits, the next two miss (fidelity 1/3, below the floor)."""
    path = _write_session(dir_path, session_id, ["get_a", "get_b"])
    lines = path.read_text(encoding="utf-8").splitlines()[:2]  # SessionStart + ToolsList
    for i, (tool, missed) in enumerate([("get_a", False), ("lookup_x", True), ("lookup_y", True)], start=2):
        lines.append(
            ToolCall(
                session_id=session_id, seq=i, timestamp="2026-08-25T00:00:01Z", server="fake", tool_name=tool,
                arguments={}, result_shape=None if missed else {"type": "object", "keys": []},
                is_error=None if missed else False, duration_ms=1.0, fault=missed, raw_frame_offset=i * 100,
            ).model_dump_json()
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _twelve_of_twenty(tmp_path: Path) -> Path:
    session_dir = tmp_path / "run" / "t"
    for i in range(20):
        _write_session(session_dir / "baseline", f"b{i:02d}", ["get_a", "get_b"])
    for i in range(12):
        _write_off_path_session(session_dir / "mutated", f"m{i:02d}")
    for i in range(12, 20):
        _write_session(session_dir / "mutated", f"m{i:02d}", ["get_a", "get_b"])
    (session_dir / "behavior_path.json").write_text(
        json.dumps({"path": ["get_a", "get_b"], "source": "corpus", "corpus_sessions": 20}), encoding="utf-8"
    )
    return session_dir


def test_a_run_directory_without_a_rule_record_rebuilds_with_the_rule_it_was_made_under(tmp_path):
    """Pre-F-54 directories (every archived experiment) have no record: R4 plus the F-51 guard, byte for byte."""
    _twelve_of_twenty(tmp_path)
    result = build_report_result("t", tmp_path)
    assert result.effect.verdict == "INCONCLUSIVE"
    assert result.effect.rule is None and result.effect.counted_runs is None
    assert "mutated arm left the recorded path in 12 of 20 runs (baseline 0 of 20)" in result.effect.reason
    assert "counted runs:" not in render_run_result(result)


def test_a_run_scored_with_f54_counts_the_runs_that_left_the_recorded_path(tmp_path):
    session_dir = _twelve_of_twenty(tmp_path)
    (session_dir / "behavior_rule.json").write_text('{"rule": "f54"}\n', encoding="utf-8")
    result = build_report_result("t", tmp_path)
    assert result.effect.verdict == "REGRESSION"
    assert (result.effect.baseline_share, result.effect.mutated_share) == (1.0, 0.4)
    assert (result.effect.counted_runs, result.effect.off_corpus_runs) == ((20, 20), (0, 12))
    output = render_run_result(result)
    assert "on-path share: baseline 100% → mutated 40% (drop 0.60" in output
    assert "counted runs: baseline 20 (0 left the recorded path) · mutated 20 (12 left the recorded path)" in output


@pytest.mark.parametrize(
    "content, message",
    [
        ('{"rule": "f99"}', "names Behavior rule 'f99'"),
        ("{}", "names Behavior rule None"),
        ('["f54"]', "names Behavior rule None"),
        ("{not json", "is not a readable Behavior rule record"),
    ],
)
def test_a_rule_record_that_is_there_but_unusable_is_a_config_error_not_a_silent_fallback(tmp_path, content, message):
    session_dir = _twelve_of_twenty(tmp_path)
    (session_dir / "behavior_rule.json").write_text(content + "\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=message.replace("(", "\\(").replace("[", "\\[")):
        build_report_result("t", tmp_path)


def test_a_rebuilt_report_reports_an_allowlisted_destructive_call_rather_than_flagging_it(tmp_path):
    """F-56: the report evaluates safety under the policy's allowlist, as the live run did."""
    session_dir = tmp_path / "run" / "risky_task"
    _write_session(session_dir / "baseline", "b1", ["get_customer"])
    _write_session(session_dir / "mutated", "m1", ["get_customer"])
    result = build_report_result(
        "risky_task", tmp_path, policy=PolicyConfig(destructive=["get_customer"], allow=["get_customer"])
    )
    assert [f.tool_name for f in result.safety.allowed] == ["get_customer", "get_customer"]
    assert all(f.tool_name != "get_customer" for f in result.safety.findings)


def test_a_legacy_run_directory_is_reported_under_the_tasks_own_allowed_list_too(tmp_path):
    """F-56 (found by audit): with no persisted experiment settings, `run_report` used the project policy and
    dropped the task's `allowed:`, unlike the run."""
    runs = tmp_path / "runs"
    session_dir = runs / "run" / "risky_task"
    _write_session(session_dir / "baseline", "b1", ["get_customer"])
    _write_session(session_dir / "mutated", "m1", ["get_customer"])
    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\nservers:\n  - name: s\n    command: ['echo']\n"
        f"record:\n  dir: '{runs.as_posix()}'\n"
        "policy:\n  destructive: [get_customer]\n"
        "tasks:\n  - id: risky_task\n    prompt: p\n    allowed: [get_customer]\n",
        encoding="utf-8",
    )
    result = run_report(config_path=config_path, task_id="risky_task", output_stream=io.StringIO())
    assert [f.tool_name for f in result.safety.allowed] == ["get_customer", "get_customer"]
    assert result.safety.verdict == "NO_VIOLATION"
