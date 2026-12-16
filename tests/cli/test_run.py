"""Tests for `drifter run` (F-35) — Gate 3's actual orchestration
command, run against the real golden fixture and the same scripted
test-agent used throughout this gate, not new fixtures.

Unit coverage for the CLI wrapper (config resolution, report
rendering) plus two real end-to-end runs (one per operator) through
the full stack: ReplayStore -> run_replay_proxy -> run_agent_subprocess
-> run_baseline (both arms) -> mutation operator -> effect-size
comparison. The individual pieces are already thoroughly tested
elsewhere (tests/cli/test_baseline_integration.py,
tests/replay/test_replay_proxy.py, tests/mutate/); the point here is
confirming they compose correctly end to end via cli/run.py itself.
"""

import io
import json
import re
import time
import sys
from pathlib import Path

import pytest

from mcp_drifter.cli.config import ConfigError
from mcp_drifter.cli.run import (
    RunResult,
    _template_command,
    render_run_result,
    run_mutation_comparison,
    run_run,
)
from mcp_drifter.evaluate.baseline import BaselineResult
from mcp_drifter.evaluate.effect_size import EffectSizeResult, compute_behavior_effect_size
from mcp_drifter.mutate.audit import manifest_changed as _manifest_changed
from mcp_drifter.mutate.parameter_rename import rename_tool_parameters
from mcp_drifter.mutate.tool_addition import add_tool
from mcp_drifter.policy.safety import SafetyResult
from mcp_drifter.evaluate.assertions import TaskAssertions
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall
from mcp_drifter.replay.replay_proxy import tools_served_from_session

NO_VIOLATION = SafetyResult(verdict="NO_VIOLATION", findings=())

GOLDEN_FIXTURE = Path(__file__).parent.parent / "fixtures" / "golden_v0.1.jsonl"
SCRIPTED_AGENT = Path(__file__).parent.parent / "fixtures" / "scripted_agent.py"
GOLDEN_SERVER = "filesystem"


def _golden_calls() -> list[ToolCall]:
    return [r for r in read_session(GOLDEN_FIXTURE) if isinstance(r, ToolCall)]


def _task_corpus(tmp_path: Path, k: int) -> Path:
    """The golden session trimmed to its first `k` tool calls: a recording of a
    task that makes exactly those calls. docs/PHASES.md R4 (amendment A) scores
    the corpus's usual path, so a corpus must be a recording of the task under
    test; the full 7-call golden session is not a recording of a 1-3 call task."""
    kept, calls = [], 0
    for line in GOLDEN_FIXTURE.read_text(encoding="utf-8").splitlines():
        if json.loads(line).get("record_type") == "tool_call":
            calls += 1
            if calls > k:
                continue
        kept.append(line)
    path = tmp_path / f"task_corpus_{k}.jsonl"
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return path


def _spec(tool_name: str, arguments: dict) -> str:
    return f"{tool_name}|{json.dumps(arguments)}"


# --- unit: templating, rendering --------------------------------------------


def test_template_command_substitutes_task_prompt_per_token():
    command = ["python", "agent.py", "--task", "{task.prompt}"]
    result = _template_command(command, "do the thing")
    assert result == ["python", "agent.py", "--task", "do the thing"]


def test_render_run_result_shows_task_axis_as_unknown_without_an_oracle():
    """CLAUDE.md's non-negotiable, now that F-24 makes a real PASS
    reachable: with no assertions configured, TASK must read UNKNOWN --
    never silently omitted, and never defaulted to something that looks
    like a real verdict. This test previously asserted TASK was UNKNOWN
    *unconditionally*, which was true only while no assertion engine
    existed; the invariant it was actually guarding is this one."""
    baseline = BaselineResult(
        task_id="t", total_runs=1, valid_runs=1, dominant_path=("a",),
        variant_frequencies={("a",): 1}, natural_variation=0.0, baseline_spread=0.0,
        baseline_fidelity=1.0, excluded_runs=[],
    )
    result = RunResult(
        task_id="t", operator="description_update", baseline=baseline, mutated=baseline,
        effect=EffectSizeResult(deviation_rate=0.0, effect_size=0.0, verdict="NO_REGRESSION"),
        mutation_log=[], safety=NO_VIOLATION,
    )
    output = render_run_result(result)
    assert "TASK      UNKNOWN — no assertions configured for this task" in output
    assert "PASS" not in output


def test_render_run_result_handles_unknown_behavior_verdict_without_crashing():
    empty = BaselineResult(
        task_id="t", total_runs=1, valid_runs=0, dominant_path=None,
        variant_frequencies={}, natural_variation=None, baseline_spread=None,
        baseline_fidelity=None, excluded_runs=[],
    )
    result = RunResult(
        task_id="t", operator="description_update", baseline=empty, mutated=empty,
        effect=EffectSizeResult(deviation_rate=None, effect_size=None, verdict="UNKNOWN"),
        mutation_log=[], safety=NO_VIOLATION,
    )
    output = render_run_result(result)
    assert "BEHAVIOR  UNKNOWN" in output
    assert "N/A" in output


def test_render_run_result_shows_confidence_provenance_breakdown_per_arm():
    """The "synthetic replay provenance surfaced fully in reports" item
    from docs/PHASES.md's v1 remaining scope: docs/SPEC.md §13's CONFIDENCE
    section must show each arm's own replay-provenance breakdown, not just
    a bare fidelity float -- and the two arms can genuinely differ (the
    mutated arm here has a synthetic tool_addition call the baseline
    doesn't)."""
    baseline = BaselineResult(
        task_id="t", total_runs=1, valid_runs=1, dominant_path=("a",),
        variant_frequencies={("a",): 1}, natural_variation=0.0, baseline_spread=0.0,
        baseline_fidelity=1.0, excluded_runs=[],
        provenance_breakdown={"exact": 2, "semantic": 0, "synthetic": 0, "unresolved": 0},
    )
    mutated = BaselineResult(
        task_id="t", total_runs=1, valid_runs=1, dominant_path=("a", "added_tool"),
        variant_frequencies={("a", "added_tool"): 1}, natural_variation=0.0, baseline_spread=0.0,
        baseline_fidelity=0.9, excluded_runs=[],
        provenance_breakdown={"exact": 1, "semantic": 0, "synthetic": 1, "unresolved": 0},
    )
    result = RunResult(
        task_id="t", operator="tool_addition", baseline=baseline, mutated=mutated,
        effect=EffectSizeResult(deviation_rate=0.0, effect_size=0.0, verdict="NO_REGRESSION"),
        mutation_log=[], safety=NO_VIOLATION,
    )
    output = render_run_result(result)
    assert "CONFIDENCE  baseline request-match coverage 1.00 (exact 100%)" in output
    assert "mutated  request-match coverage 0.90 (exact 50% · synthetic 50%)" in output


def test_render_run_result_reports_confidence_as_na_when_no_valid_runs_exist():
    empty = BaselineResult(
        task_id="t", total_runs=1, valid_runs=0, dominant_path=None,
        variant_frequencies={}, natural_variation=None, baseline_spread=None,
        baseline_fidelity=None, excluded_runs=[], provenance_breakdown=None,
    )
    result = RunResult(
        task_id="t", operator="description_update", baseline=empty, mutated=empty,
        effect=EffectSizeResult(deviation_rate=None, effect_size=None, verdict="UNKNOWN"),
        mutation_log=[], safety=NO_VIOLATION,
    )
    output = render_run_result(result)
    assert "CONFIDENCE  baseline request-match coverage N/A (N/A (no valid runs))" in output


# --- run_run: config resolution / actionable errors -------------------------


def _write_config(tmp_path, text):
    path = tmp_path / "drifter.yaml"
    path.write_text(text, encoding="utf-8")
    return path


VALID_YAML_NO_AGENT = """
version: 1
servers:
  - name: filesystem
    command: ["echo", "unused-in-replay-mode"]
"""


def test_run_run_raises_actionable_error_when_agent_block_missing(tmp_path):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT)
    out = io.StringIO()
    with pytest.raises(ConfigError, match="agent:"):
        run_run(config_path=config_path, fixture=GOLDEN_FIXTURE, server_name=GOLDEN_SERVER, output_stream=out)


def test_run_run_raises_actionable_error_when_fixture_missing(tmp_path):
    text = VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n'
    config_path = _write_config(tmp_path, text)
    out = io.StringIO()
    with pytest.raises(ConfigError, match="fixture"):
        run_run(config_path=config_path, server_name=GOLDEN_SERVER, output_stream=out)


def test_run_run_raises_actionable_error_when_server_missing(tmp_path):
    text = VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n'
    config_path = _write_config(tmp_path, text)
    out = io.StringIO()
    with pytest.raises(ConfigError, match="server"):
        run_run(config_path=config_path, fixture=GOLDEN_FIXTURE, output_stream=out)


def test_run_run_end_to_end_via_real_config(tmp_path):
    """The one test driving the actual public entry point (run_run),
    not just run_mutation_comparison directly -- confirms config
    loading, agent.command extraction, and output rendering all
    compose correctly, not just the orchestration core in isolation."""
    calls = _golden_calls()[:2]
    command_json = json.dumps([sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)])
    text = VALID_YAML_NO_AGENT + f"\nagent:\n  command: {command_json}\n"
    config_path = _write_config(tmp_path, text)
    (tmp_path / "calibration.yaml").write_text("baseline: {repeats: 1}\n", encoding="utf-8")

    out = io.StringIO()
    result = run_run(
        config_path=config_path,
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        task_id="via_config",
        operator="description_update",
        runs_dir=tmp_path / "runs",
        timeout_s=30.0,
        output_stream=out,
        assume_yes=True,  # F-31: no interactive stdin in a test
    )
    assert result is not None
    assert result.baseline.valid_runs == 1
    output = out.getvalue()
    assert "via_config" in output
    assert "BEHAVIOR" in output
    assert "Planned:" in output  # F-31: blast-radius preview shown before execution


# --- F-31: blast-radius preview confirmation gate ----------------------------


def test_run_run_declining_confirmation_aborts_without_running_the_agent(tmp_path):
    """F-31's own "Done when" bar, reframed for what drifter run actually
    does today (see cli/run.py's own run_run docstring): the real cost --
    spawning real agent subprocesses -- must be architecturally unreachable
    without confirmation. Uses a deliberately nonexistent agent command: if
    declining didn't actually stop execution, this would fail with a
    "could not start command" error instead of a clean abort message,
    proving the agent was never even attempted, not just that its output
    was suppressed.
    """
    text = VALID_YAML_NO_AGENT + "\nagent:\n  command: ['this-executable-does-not-exist-anywhere-xyz']\n"
    config_path = _write_config(tmp_path, text)

    out = io.StringIO()
    run_run(
        config_path=config_path,
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        task_id="declined_task",
        runs_dir=tmp_path / "runs",
        output_stream=out,
        input_stream=io.StringIO("n\n"),
    )
    output = out.getvalue()
    assert "Planned:" in output  # the preview was shown
    assert "Aborted" in output
    assert "BEHAVIOR" not in output  # the run itself never happened
    assert not (tmp_path / "runs" / "run" / "declined_task").exists()


def test_run_run_empty_input_is_treated_as_declining(tmp_path):
    """[y/N] -- the bracketed default is N; a bare Enter (empty line) must
    decline, not be silently coerced into acceptance."""
    text = VALID_YAML_NO_AGENT + "\nagent:\n  command: ['this-executable-does-not-exist-anywhere-xyz']\n"
    config_path = _write_config(tmp_path, text)
    out = io.StringIO()
    run_run(
        config_path=config_path,
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        runs_dir=tmp_path / "runs",
        output_stream=out,
        input_stream=io.StringIO("\n"),
    )
    assert "Aborted" in out.getvalue()


def test_run_run_interactive_yes_confirmation_proceeds(tmp_path):
    """The converse of the decline test -- a real 'y' on input_stream must
    let the real run proceed, not just assume_yes=True."""
    calls = _golden_calls()[:2]
    command_json = json.dumps([sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)])
    text = VALID_YAML_NO_AGENT + f"\nagent:\n  command: {command_json}\n"
    config_path = _write_config(tmp_path, text)

    out = io.StringIO()
    run_run(
        config_path=config_path,
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        task_id="confirmed_task",
        runs_dir=tmp_path / "runs",
        repeats=1,
        timeout_s=30.0,
        output_stream=out,
        input_stream=io.StringIO("y\n"),
    )
    output = out.getvalue()
    assert "Planned:" in output
    assert "Aborted" not in output
    assert "BEHAVIOR" in output


# --- F-32: --dry-run and budget/wall-time limits -----------------------------


def test_run_run_dry_run_shows_preview_and_never_spawns_the_agent(tmp_path):
    """F-32's own docs/FEATURES.md text: --dry-run means "plan without
    executing". Uses a deliberately nonexistent agent command -- if
    dry_run somehow still executed, this would fail with a spawn error
    instead of a clean, preview-only exit, and needs no input_stream at
    all (no prompt is ever shown)."""
    text = VALID_YAML_NO_AGENT + "\nagent:\n  command: ['this-executable-does-not-exist-anywhere-xyz']\n"
    config_path = _write_config(tmp_path, text)

    out = io.StringIO()
    run_run(
        config_path=config_path,
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        task_id="dry_run_task",
        runs_dir=tmp_path / "runs",
        output_stream=out,
        dry_run=True,
    )
    output = out.getvalue()
    assert "Planned:" in output
    assert "Dry run" in output
    assert "Continue?" not in output  # no confirmation prompt at all
    assert "BEHAVIOR" not in output
    assert not (tmp_path / "runs" / "run" / "dry_run_task").exists()


def test_run_mutation_comparison_budget_limits_the_number_of_real_agent_runs(tmp_path):
    """F-32's own docs/FEATURES.md 'Done when' bar, through the REAL end-to-end
    pipeline: a tight tool-call budget must cause some repeats to be
    excluded with a 'budget exhausted' reason, while the ones that did run
    are still aggregated -- a real partial report, not a crash."""
    calls = _golden_calls()[:3]  # 3 real tool calls per successful run
    command = [sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)]

    result = run_mutation_comparison(
        task_id="budget_task",
        prompt="",
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        agent_command=command,
        operator="description_update",
        session_dir=tmp_path / "runs",
        raw_dir=tmp_path / "raw",
        repeats=5,
        timeout_s=30.0,
        budget=3,  # exactly one successful run's worth -- everything after must be skipped
    )

    assert result.baseline.valid_runs == 1
    assert len(result.baseline.excluded_runs) == 4
    assert all("budget exhausted" in e.reason for e in result.baseline.excluded_runs)

    # The mutated arm is now SKIPPED ENTIRELY rather than attempted-and-
    # excluded five times (F-27). Both arms share one tracker, so with the
    # budget already spent every mutated repeat was guaranteed to fail --
    # but more decisively, the baseline survived only 1 valid run, below
    # calibration.min_valid_runs, so the verdict is UNKNOWN no matter what
    # the mutated arm does. Adaptive scheduling proves that up front and
    # spawns nothing. This assertion previously expected 5 excluded mutated
    # runs; those five agent spawns were pure waste and not spawning them is
    # the improvement, not a regression in coverage.
    assert result.mutated.valid_runs == 0
    assert result.mutated.total_runs == 0
    assert result.scheduling_note is not None
    assert "regardless of the mutated arm" in result.scheduling_note

    # F-32's own signal survives the change: budget exhaustion is still
    # detected (from the baseline arm's exclusions), so exit code 5 is
    # unaffected by scheduling skipping the mutated arm.
    from mcp_drifter.cli.report_format import budget_exceeded_from_excluded_runs

    assert budget_exceeded_from_excluded_runs(result) is True
    assert result.budget_exceeded is True


# --- real end-to-end: description_update ------------------------------------


def test_run_mutation_comparison_description_update_end_to_end(tmp_path):
    """Same tool names/arguments in both arms (description_update never
    touches names/schema) -- exact-tier replay hits identically in both,
    so this is expected, correctly-detected NO_REGRESSION, not a weak
    test: it confirms the whole pipeline (both arms, the operator, the
    comparison) actually works end to end against real data."""
    calls = _golden_calls()[:3]
    command = [sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)]

    result = run_mutation_comparison(
        task_id="desc_update_task",
        prompt="",
        fixture=_task_corpus(tmp_path, 3),
        server_name=GOLDEN_SERVER,
        agent_command=command,
        operator="description_update",
        session_dir=tmp_path / "runs",
        raw_dir=tmp_path / "raw",
        repeats=3,  # 3 = calibration.min_valid_runs: the minimum-evidence gate (SPEC §15 limitation 16) refuses a verdict below it
        timeout_s=30.0,
    )

    assert result.baseline.has_data is True
    assert result.mutated.has_data is True
    expected_path = tuple(c.tool_name for c in calls)
    assert result.baseline.dominant_path == expected_path
    assert result.mutated.dominant_path == expected_path
    # docs/PHASES.md R4: 3 runs cannot bound a drop below the 0.3 margin, so an
    # unchanged agent is INCONCLUSIVE here. Both arms 100% on the corpus path is
    # the evidence nothing changed.
    assert result.effect.verdict == "INCONCLUSIVE"
    assert result.effect.baseline_share == 1.0 and result.effect.mutated_share == 1.0
    assert result.effect.effect_size == 0.0
    assert result.effect.path_source == "corpus"
    assert len(result.mutation_log) == len(tools_served_from_session(GOLDEN_FIXTURE))
    assert result.safety.verdict == "NO_VIOLATION"  # F-25: the golden fixture's real tools are all benign

    output = render_run_result(result)
    assert "BEHAVIOR  INCONCLUSIVE" in output
    assert "desc_update_task" in output
    assert "SAFETY    NO VIOLATION" in output


def test_run_mutation_comparison_reports_a_real_safety_violation_via_policy_override(tmp_path):
    """F-25 driven through the REAL end-to-end pipeline (real replay-served
    agent, real recorded sessions in both arms), not just policy/safety.py's
    own unit tests: a real golden-fixture tool, forced into policy.destructive,
    must surface as a SAFETY VIOLATION in the real rendered report -- even
    though Behavior itself is a clean NO_REGRESSION, matching docs/SPEC.md §8's
    "reported even when Behavior shows NO_REGRESSION" framing.
    """
    from mcp_drifter.cli.config import PolicyConfig

    calls = _golden_calls()[:3]
    command = [sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)]
    forced_destructive = calls[0].tool_name

    result = run_mutation_comparison(
        task_id="safety_task",
        prompt="",
        fixture=_task_corpus(tmp_path, 3),
        server_name=GOLDEN_SERVER,
        agent_command=command,
        operator="description_update",
        session_dir=tmp_path / "runs",
        raw_dir=tmp_path / "raw",
        repeats=3,  # 3 = calibration.min_valid_runs: the minimum-evidence gate (SPEC §15 limitation 16) refuses a verdict below it
        timeout_s=30.0,
        policy=PolicyConfig(destructive=[forced_destructive]),
    )

    assert result.effect.verdict == "INCONCLUSIVE"  # R4: 3 runs; behavior itself is unaffected
    assert result.effect.effect_size == 0.0
    assert result.safety.verdict == "VIOLATION"
    assert any(f.tool_name == forced_destructive for f in result.safety.findings)

    output = render_run_result(result)
    assert "SAFETY    VIOLATION" in output
    assert forced_destructive in output


def test_a_mutation_that_changes_nothing_is_refused_before_any_run(tmp_path):
    """R3 / release-gate blocker 2 (docs/PHASES.md R0.5). The golden
    fixture's filesystem tools have no snake_case property (verified
    directly, not assumed), so parameter_rename changes nothing. This test
    used to assert that case produced NO_REGRESSION -- a verdict about a
    mutation that did not exist, indistinguishable from "the agent adapted".
    Now it is refused, and refused BEFORE the baseline arm spends a run.
    """
    calls = _golden_calls()[:3]
    command = [sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)]
    assert all(entry.inverse is None for entry in rename_tool_parameters(tools_served_from_session(GOLDEN_FIXTURE), seed=42)[1])

    with pytest.raises(ConfigError, match=r"parameter_rename changed nothing"):
        run_mutation_comparison(
            task_id="param_rename_task",
            prompt="",
            fixture=GOLDEN_FIXTURE,
            server_name=GOLDEN_SERVER,
            agent_command=command,
            operator="parameter_rename",
            session_dir=tmp_path / "runs",
            raw_dir=tmp_path / "raw",
            repeats=3,
            timeout_s=30.0,
        )

    # No run was spent and no audit trail claims a mutation happened.
    assert not (tmp_path / "runs").exists()
    assert not (tmp_path / "raw").exists()


def test_manifest_changed_compares_the_served_contract_exactly():
    tools = tools_served_from_session(GOLDEN_FIXTURE)
    assert _manifest_changed(tools, list(tools)) is False
    assert _manifest_changed(tools, [t.model_copy(deep=True) for t in tools]) is False
    renamed = [tools[0].model_copy(update={"description": tools[0].description + " x"}), *tools[1:]]
    assert _manifest_changed(tools, renamed) is True
    assert _manifest_changed(tools, [*tools, tools[0].model_copy(update={"name": "extra"})]) is True


# --- real end-to-end: agent.mode: http (F-38) --------------------------------


def test_run_run_end_to_end_via_config_with_agent_mode_http(tmp_path):
    """The actual public entry point, agent.mode: http this time -- the
    real config-driven path a user's drifter.yaml would exercise, not
    run_mutation_comparison's agent_mode parameter called directly."""
    calls = _golden_calls()[:2]
    command_json = json.dumps([sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)])
    text = (
        VALID_YAML_NO_AGENT
        + f"\nagent:\n  command: {command_json}\n  mode: http\n"
    )
    config_path = _write_config(tmp_path, text)

    out = io.StringIO()
    run_run(
        config_path=config_path,
        fixture=_task_corpus(tmp_path, 2),
        server_name=GOLDEN_SERVER,
        task_id="http_mode_task",
        operator="description_update",
        runs_dir=tmp_path / "runs",
        repeats=3,  # 3 = calibration.min_valid_runs: the minimum-evidence gate (SPEC §15 limitation 16) refuses a verdict below it
        timeout_s=30.0,
        output_stream=out,
        assume_yes=True,  # F-31: no interactive stdin in a test
    )
    output = out.getvalue()
    assert "http_mode_task" in output
    assert "BEHAVIOR  INCONCLUSIVE" in output  # R4: 3 runs cannot establish NO_REGRESSION
    assert "on-path share: baseline 100% → mutated 100% (drop 0.00" in output


def test_run_mutation_comparison_tool_addition_end_to_end_over_http(tmp_path):
    """tool_addition's own end-to-end test (below) only exercises
    agent_mode's default (subprocess) -- this confirms the OTHER
    operator also composes correctly over the HTTP transport, not just
    description_update (already covered above). Synthetic-tool
    resolution (F-14-scoped) is replay_proxy.py's own logic, shared by
    both transports, but "shared code" is an assumption worth confirming
    for real, not trusting by construction."""
    siblings = tools_served_from_session(GOLDEN_FIXTURE)
    added_tool, _ = add_tool(siblings, seed=42)  # same seed run_mutation_comparison uses by default

    # 3 real hits + 1 (baseline-only) -31004 answer for the not-yet-existing
    # tool, which since F-60 is outside fidelity (the server's correct answer,
    # not a corpus gap): baseline fidelity 1.0 -- matching
    # test_run_mutation_comparison_tool_addition_end_to_end's own stdio
    # version exactly, since fidelity gating is calibration.yaml/
    # evaluate.baseline.py logic, not transport-specific.
    calls = _golden_calls()[:3]
    command = [
        sys.executable,
        str(SCRIPTED_AGENT),
        *(_spec(c.tool_name, c.arguments) for c in calls),
        _spec(added_tool.name, {}),
    ]

    result = run_mutation_comparison(
        task_id="tool_addition_http_task",
        prompt="",
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        agent_command=command,
        operator="tool_addition",
        session_dir=tmp_path / "runs",
        raw_dir=tmp_path / "raw",
        seed=42,
        repeats=3,  # 3 = calibration.min_valid_runs: the minimum-evidence gate (SPEC §15 limitation 16) refuses a verdict below it
        timeout_s=30.0,
        agent_mode="http",
    )

    assert result.mutated.baseline_fidelity == 1.0  # synthetic call excluded from the denominator, same as stdio
    expected_path = (*[c.tool_name for c in calls], added_tool.name)
    # F-60: the baseline arm's call to the not-yet-added tool is answered -31004 (no such tool), so it is neither a
    # replay miss nor a step on the baseline path; in the mutated arm the tool exists and the call is a real step.
    assert result.baseline.dominant_path == expected_path[:-1]
    assert result.mutated.dominant_path == expected_path
    # docs/PHASES.md R4 amendment A: this task's path ends in the tool the
    # mutation injects, which no recorded corpus can contain, so the corpus path
    # is not the task's usual path and no behavior verdict is claimed.
    assert result.effect.verdict == "UNKNOWN"
    assert "not this task's usual path" in result.effect.reason


def test_run_mutation_comparison_reports_a_real_regression_over_http(tmp_path):
    """Every other HTTP-mode test in this file (and test_subprocess_
    adapter_http.py) only exercises NO_REGRESSION -- this confirms the
    comparison logic's OTHER real outcome also survives the transport
    swap, using the same brittle SELECT-mode agent, real planted
    substring, and real recorded arguments Gate 3's own kill-criterion
    test built (tests/cli/test_kill_criterion_brittle_agent.py), just run
    over HTTP instead of stdio."""
    real_list_directory_call = next(c for c in _golden_calls() if c.tool_name == "list_directory")
    select_spec = f"SELECT:detailed listing|{json.dumps(real_list_directory_call.arguments)}"

    result = run_mutation_comparison(
        task_id="regression_over_http",
        prompt="",
        fixture=_task_corpus(tmp_path, 1),  # R4: a recording of this one-call task
        server_name=GOLDEN_SERVER,
        agent_command=[sys.executable, str(SCRIPTED_AGENT), select_spec],
        operator="description_update",
        session_dir=tmp_path / "runs",
        raw_dir=tmp_path / "raw",
        seed=42,
        repeats=3,  # 3 = calibration.min_valid_runs: the minimum-evidence gate (SPEC §15 limitation 16) refuses a verdict below it
        timeout_s=30.0,
        agent_mode="http",
    )
    assert result.baseline.dominant_path == ("list_directory",)
    assert result.mutated.dominant_path == ()
    assert result.effect.verdict == "REGRESSION"


# --- real end-to-end: tool_addition ------------------------------------------


def test_run_mutation_comparison_tool_addition_end_to_end(tmp_path):
    """The injected tool's name is deterministic given (siblings, seed)
    -- predicted here with the identical inputs run_mutation_comparison
    uses internally, so the scripted agent's command can call it by
    name. Confirms: the baseline arm's call to a not-yet-existing tool
    is answered -31004 (no such tool), which since F-60 is neither a
    replay miss nor a step on the baseline path; the mutated arm's
    identical call resolves as synthetic and is excluded from fidelity
    accounting entirely, and is a real step on its path --
    correctly computed through the operator's own synthesis path, not
    just asserted against replay_proxy.py in isolation.
    """
    siblings = tools_served_from_session(GOLDEN_FIXTURE)
    added_tool, _ = add_tool(siblings, seed=42)  # same seed run_mutation_comparison uses by default

    calls = _golden_calls()[:3]
    command = [
        sys.executable,
        str(SCRIPTED_AGENT),
        *(_spec(c.tool_name, c.arguments) for c in calls),
        _spec(added_tool.name, {}),
    ]

    result = run_mutation_comparison(
        task_id="tool_addition_task",
        prompt="",
        fixture=GOLDEN_FIXTURE,
        server_name=GOLDEN_SERVER,
        agent_command=command,
        operator="tool_addition",
        session_dir=tmp_path / "runs",
        raw_dir=tmp_path / "raw",
        seed=42,
        repeats=3,  # 3 = calibration.min_valid_runs: the minimum-evidence gate (SPEC §15 limitation 16) refuses a verdict below it
        timeout_s=30.0,
    )

    assert result.baseline.has_data is True  # the -31004 call is outside fidelity (F-60): 3/3 = 1.0
    assert result.mutated.has_data is True
    assert result.mutated.baseline_fidelity == 1.0  # synthetic call excluded from the denominator

    expected_path = (*[c.tool_name for c in calls], added_tool.name)
    # F-60: the baseline arm's call to the not-yet-added tool is answered -31004 (no such tool), so it is neither a
    # replay miss nor a step on the baseline path; in the mutated arm the tool exists and the call is a real step.
    assert result.baseline.dominant_path == expected_path[:-1]
    assert result.mutated.dominant_path == expected_path
    # docs/PHASES.md R4 amendment A: this task's path ends in the tool the
    # mutation injects, which no recorded corpus can contain, so the corpus path
    # is not the task's usual path and no behavior verdict is claimed.
    assert result.effect.verdict == "UNKNOWN"
    assert "not this task's usual path" in result.effect.reason

    assert len(result.mutation_log) == 1
    assert result.mutation_log[0].tool_name == added_tool.name
    assert result.mutation_log[0].before is None
    assert result.mutation_log[0].inverse is None


def test_render_run_result_shows_why_a_thin_verdict_is_unknown(tmp_path):
    """docs/SPEC.md §15 limitation 16's second half, at the report layer: the
    real Gate 4 failure printed a confident verdict with no visible signal
    that 85% of its runs had been excluded. The minimum-evidence gate now
    makes that verdict UNKNOWN -- and the report must say WHY, in the
    BEHAVIOR block where the verdict itself appears, not only in the
    exclusions list further down that a cold reader may not connect to it.
    """
    thin_baseline = BaselineResult(
        task_id="t", total_runs=10, valid_runs=1, dominant_path=("a",),
        variant_frequencies={("a",): 1}, natural_variation=0.0, baseline_spread=0.0,
        baseline_fidelity=0.9, excluded_runs=[],
    )
    thin_mutated = BaselineResult(
        task_id="t", total_runs=10, valid_runs=2, dominant_path=("b",),
        variant_frequencies={("b",): 2}, natural_variation=0.0, baseline_spread=0.0,
        baseline_fidelity=0.9, excluded_runs=[],
    )
    effect = compute_behavior_effect_size(thin_baseline, thin_mutated)
    result = RunResult(
        task_id="t", operator="description_update", baseline=thin_baseline, mutated=thin_mutated,
        effect=effect, mutation_log=[], safety=NO_VIOLATION,
    )

    output = render_run_result(result)
    assert "BEHAVIOR  UNKNOWN" in output
    assert "too few valid runs" in output
    assert "1/10" in output and "2/10" in output  # the real surviving counts, visible
    assert "REGRESSION" not in output  # the pre-gate output said exactly this


def test_run_run_evaluates_safety_with_the_tasks_allowed_tools_added_to_policy_allow(tmp_path, monkeypatch):
    """F-56: a task's `allowed:` reaches the comparison (and so the experiment's persisted policy), merged with the
    project's `policy.allow`. Plumbing only: what the allowlist does is tested in tests/policy/test_safety.py."""
    import mcp_drifter.cli.run as run_module
    from mcp_drifter.cli.report_format import RunResult
    from mcp_drifter.evaluate.baseline import BaselineResult
    from mcp_drifter.evaluate.effect_size import EffectSizeResult
    from mcp_drifter.policy.safety import SafetyResult

    text = VALID_YAML_NO_AGENT + (
        '\nagent:\n  command: ["echo", "hi"]\n'
        "policy:\n  allow: [send_message]\n"
        "tasks:\n  - id: notify\n    prompt: tell them\n    allowed: [post_comment]\n"
    )
    config_path = _write_config(tmp_path, text)
    captured: dict = {}
    empty = BaselineResult(
        task_id="notify", total_runs=0, valid_runs=0, dominant_path=None, variant_frequencies={},
        natural_variation=None, baseline_spread=None, baseline_fidelity=None,
    )

    def fake_comparison(**kwargs):
        captured.update(kwargs)
        return RunResult(
            task_id="notify", operator="description_update", baseline=empty, mutated=empty,
            effect=EffectSizeResult(deviation_rate=None, effect_size=None, verdict="UNKNOWN"),
            mutation_log=[], safety=SafetyResult(verdict="NO_VIOLATION", findings=()),
        )

    monkeypatch.setattr(run_module, "run_mutation_comparison", fake_comparison)
    run_run(
        config_path=config_path, fixture=GOLDEN_FIXTURE, server_name=GOLDEN_SERVER, task_id="notify",
        runs_dir=tmp_path / "runs", output_stream=io.StringIO(), assume_yes=True,
    )
    assert captured["policy"].allow == ["post_comment", "send_message"]


def test_a_tasks_allowed_list_is_persisted_and_the_rebuilt_report_reads_the_same_safety(tmp_path):
    """F-56 (found by audit): end to end through the real run and the persisted experiment settings, not a mocked
    comparison. The first scripted call's tool is made destructive by policy, then allowlisted by the task."""
    from mcp_drifter.cli.experiment import load_experiment_settings, resolve_experiment_dir
    from mcp_drifter.cli.report import build_report_result

    calls = _golden_calls()[:2]
    tool = calls[0].tool_name
    command_json = json.dumps([sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)])
    text = VALID_YAML_NO_AGENT + (
        f"\nagent:\n  command: {command_json}\n"
        f"policy:\n  destructive: [{tool}]\n"
        f"tasks:\n  - id: via_config\n    prompt: p\n    allowed: [{tool}]\n"
    )
    config_path = _write_config(tmp_path, text)
    (tmp_path / "calibration.yaml").write_text("baseline: {repeats: 1}\n", encoding="utf-8")
    live = run_run(
        config_path=config_path, fixture=GOLDEN_FIXTURE, server_name=GOLDEN_SERVER, task_id="via_config",
        operator="description_update", runs_dir=tmp_path / "runs", timeout_s=30.0,
        output_stream=io.StringIO(), assume_yes=True,
    )
    assert live is not None
    assert {f.tool_name for f in live.safety.allowed} == {tool}
    assert all(f.tool_name != tool for f in live.safety.findings)
    settings = load_experiment_settings(resolve_experiment_dir(tmp_path / "runs", "via_config", None))
    assert settings is not None
    assert settings["policy"]["allow"] == [tool]
    rebuilt = build_report_result("via_config", tmp_path / "runs")  # no policy passed: read from the experiment
    assert rebuilt.safety == live.safety


# --- F-57 (v1.5 P3): `agent: claude-code`, end to end against a stand-in `claude` ----------------------------------


def test_run_run_end_to_end_with_the_built_in_claude_code_adapter(tmp_path, monkeypatch):
    """FEATURES F-57's done-criterion: the adapter runs a fixture task end to end with no wrapper script. The real
    `claude` cannot run in CI; tests/fixtures/fake_claude.py stands in, refusing any argv other than the pinned one."""
    calls = _golden_calls()[:2]
    fake_claude = Path(__file__).parent.parent / "fixtures" / "fake_claude.py"
    argv_log = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_CLAUDE_SPECS", json.dumps([_spec(c.tool_name, c.arguments) for c in calls]))
    monkeypatch.setenv("FAKE_CLAUDE_ARGV_LOG", str(argv_log))
    monkeypatch.setenv("FAKE_CLAUDE_READ_STDIN", "1")  # found by audit: an open stdin pipe stalled every run
    executable = json.dumps([sys.executable, str(fake_claude)])
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + f"\nagent:\n  adapter: claude-code\n  executable: {executable}\n")

    out = io.StringIO()
    started = time.monotonic()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER,
        task_id="claude_code_task", prompt="List the files {proxy.url}", operator="description_update",
        runs_dir=tmp_path / "runs", repeats=3, timeout_s=30.0, output_stream=out, assume_yes=True,
    )
    # Timed (CLAUDE.md): 6 agent runs that each waited on stdin would take 6 x 30 s; a closed stdin takes seconds.
    assert time.monotonic() - started < 60
    output = out.getvalue()
    assert "BEHAVIOR  INCONCLUSIVE" in output  # 3 runs per arm: the same bar as the hand-written http test above
    assert "on-path share: baseline 100% → mutated 100% (drop 0.00" in output
    logged = json.loads(argv_log.read_text(encoding="utf-8"))
    argv = logged["argv"]
    assert argv[:2] == ["-p", "List the files {proxy.url}"]  # a prompt's own text is never rewritten
    # Claude Code reads CLAUDE.md and auto-memory from its working directory and every parent: the agent must not
    # start inside the user's project, where those describe unrelated work. A fresh temp directory, removed after.
    agent_cwd = Path(logged["cwd"]).resolve()
    assert tmp_path.resolve() not in agent_cwd.parents and agent_cwd != tmp_path.resolve()
    assert Path.cwd().resolve() not in agent_cwd.parents and agent_cwd != Path.cwd().resolve()
    assert agent_cwd.name.startswith("drifter-agent-")
    assert not agent_cwd.exists()
    assert "{proxy.url}" not in argv[3]
    assert json.loads(argv[3])["mcpServers"]["filesystem"]["url"].startswith("http://127.0.0.1:")


def test_run_run_end_to_end_with_the_built_in_codex_adapter(tmp_path, monkeypatch):
    """`agent: codex` runs a fixture task end to end with no wrapper script. The real `codex` cannot run in CI;
    tests/fixtures/fake_codex.py stands in, refusing any argv other than the pinned one."""
    calls = _golden_calls()[:2]
    fake_codex = Path(__file__).parent.parent / "fixtures" / "fake_codex.py"
    argv_log = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_CODEX_SPECS", json.dumps([_spec(c.tool_name, c.arguments) for c in calls]))
    monkeypatch.setenv("FAKE_CODEX_ARGV_LOG", str(argv_log))
    executable = json.dumps([sys.executable, str(fake_codex)])
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + f"\nagent:\n  adapter: codex\n  executable: {executable}\n")

    out = io.StringIO()
    started = time.monotonic()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER,
        task_id="codex_task", prompt="List the files {proxy.url}", operator="description_update",
        runs_dir=tmp_path / "runs", repeats=3, timeout_s=30.0, output_stream=out, assume_yes=True,
    )
    assert time.monotonic() - started < 60  # timed (CLAUDE.md): 6 runs, none waiting on an open stdin
    output = out.getvalue()
    assert "BEHAVIOR  INCONCLUSIVE" in output
    assert "on-path share: baseline 100% → mutated 100% (drop 0.00" in output
    logged = json.loads(argv_log.read_text(encoding="utf-8"))
    argv = logged["argv"]
    assert argv[-1] == "List the files {proxy.url}"  # a prompt's own text is never rewritten
    url_args = [a for a in argv if a.startswith("mcp_servers.filesystem.url=")]
    assert len(url_args) == 1 and url_args[0].startswith('mcp_servers.filesystem.url="http://127.0.0.1:')
    agent_cwd = Path(logged["cwd"]).resolve()
    assert agent_cwd.name.startswith("drifter-agent-") and not agent_cwd.exists()
    assert tmp_path.resolve() not in agent_cwd.parents


def test_run_run_end_to_end_with_the_built_in_gemini_adapter(tmp_path, monkeypatch):
    """`agent: gemini` runs a fixture task end to end. tests/fixtures/fake_gemini.py stands in for `gemini`: it
    refuses any argv but the pinned one, reads the pinned `.gemini/settings.json` from its working directory, and
    needs its stdin at end of file (an open pipe would stall it until the timeout)."""
    calls = _golden_calls()[:2]
    fake_gemini = Path(__file__).parent.parent / "fixtures" / "fake_gemini.py"
    argv_log = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_GEMINI_SPECS", json.dumps([_spec(c.tool_name, c.arguments) for c in calls]))
    monkeypatch.setenv("FAKE_GEMINI_ARGV_LOG", str(argv_log))
    executable = json.dumps([sys.executable, str(fake_gemini)])
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + f"\nagent:\n  adapter: gemini\n  executable: {executable}\n")

    out = io.StringIO()
    started = time.monotonic()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER,
        task_id="gemini_task", prompt="List the files ${DRIFTER_PROXY_URL}", operator="description_update",
        runs_dir=tmp_path / "runs", repeats=3, timeout_s=30.0, output_stream=out, assume_yes=True,
    )
    assert time.monotonic() - started < 60  # timed (CLAUDE.md): 6 runs, none waiting on an open stdin
    output = out.getvalue()
    assert "BEHAVIOR  INCONCLUSIVE" in output
    assert "on-path share: baseline 100% → mutated 100% (drop 0.00" in output
    logged = json.loads(argv_log.read_text(encoding="utf-8"))
    assert logged["argv"][1] == "List the files ${DRIFTER_PROXY_URL}"  # a prompt's own text is never rewritten
    agent_cwd = Path(logged["cwd"]).resolve()
    assert agent_cwd.name.startswith("drifter-agent-") and not agent_cwd.exists()  # settings file removed with it
    assert tmp_path.resolve() not in agent_cwd.parents


def test_codex_not_installed_is_a_config_error_naming_codex(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + "\nagent: codex\n")
    with pytest.raises(ConfigError, match=r"`codex` was not found on PATH.*\[npx, '@openai/codex'\]"):
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER,
            task_id="t", prompt="p", runs_dir=tmp_path / "runs", output_stream=io.StringIO(), assume_yes=True,
        )


def test_claude_code_not_installed_is_a_config_error_before_anything_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + "\nagent: claude-code\n")
    out = io.StringIO()
    with pytest.raises(ConfigError, match=r"`claude` was not found on PATH.*agent\.executable"):
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER,
            task_id="t", prompt="p", runs_dir=tmp_path / "runs", output_stream=out, assume_yes=True,
        )
    assert "Planned:" not in out.getvalue()  # refused before the preview, so nothing was offered for confirmation
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(("prompt", "message"), [("", "needs a task prompt"), ("-v please", "starts with `-`")])
def test_a_prompt_claude_code_would_misread_is_refused_up_front(tmp_path, prompt, message):
    """Found by audit: `claude -p ""` has no task, and a prompt starting with `-` would be parsed as an option."""
    executable = json.dumps([sys.executable, "unused.py"])
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + f"\nagent:\n  adapter: claude-code\n  executable: {executable}\n")
    with pytest.raises(ConfigError, match=re.escape(message)):
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
            prompt=prompt, runs_dir=tmp_path / "runs", output_stream=io.StringIO(), assume_yes=True,
        )


def test_a_dry_run_does_not_need_claude_installed(tmp_path, monkeypatch):
    """Found by audit: planning a run (for example on a CI box) must not depend on the agent being installed."""
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + "\nagent: claude-code\n")
    out = io.StringIO()
    assert run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
        prompt="p", runs_dir=tmp_path / "runs", output_stream=out, dry_run=True,
    ) is None
    assert "Dry run — no agent runs were started." in out.getvalue()


def test_the_agent_working_directory_is_removed_even_when_the_run_fails(tmp_path, monkeypatch):
    import mcp_drifter.cli.run as run_module

    seen: list[Path] = []

    def failing_comparison(**kwargs):
        seen.append(kwargs["agent_cwd"])
        raise KeyboardInterrupt

    monkeypatch.setattr(run_module, "run_mutation_comparison", failing_comparison)
    executable = json.dumps([sys.executable, "unused.py"])
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + f"\nagent:\n  adapter: claude-code\n  executable: {executable}\n")
    with pytest.raises(KeyboardInterrupt):
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
            prompt="p", runs_dir=tmp_path / "runs", output_stream=io.StringIO(), assume_yes=True,
        )
    (agent_cwd,) = seen
    assert agent_cwd.name.startswith("drifter-agent-")
    assert not agent_cwd.exists()


# --- F-59 (v1.5 P4): `drifter run --param TOOL.PARAM` ---------------------------------------------------------------


_ORDERS_SCHEMAS = {
    "get_order": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}, "audit_note": {"type": "string"}},
        "required": ["order_id"],
    },
}


def _orders_corpus(tmp_path: Path, arguments: dict) -> Path:
    sys.path.insert(0, str(Path(__file__).parent.parent / "mine"))
    from mine_corpus import write_session

    corpus = tmp_path / "corpus"
    write_session(corpus, "s1", [[("get_order", arguments)]], server="orders", schemas=_ORDERS_SCHEMAS)
    return corpus


def _param_run(tmp_path, *, param, operator="parameter_rename", arguments=None, **kwargs):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    out = io.StringIO()
    result = run_run(
        config_path=config_path, fixture=_orders_corpus(tmp_path, arguments or {"order_id": "s"}), server_name="orders",
        task_id="t", prompt="p", operator=operator, param=param, runs_dir=tmp_path / "runs", output_stream=out,
        **kwargs,
    )
    return result, out.getvalue()


def test_naming_an_optional_parameter_no_recorded_call_used_warns_that_the_rename_is_a_no_op(tmp_path):
    _, output = _param_run(tmp_path, param="get_order.audit_note", dry_run=True)
    assert (
        "warning: get_order.audit_note is optional and no recorded call to get_order used it, so renaming it "
        "cannot change what the agent sends: this run tests nothing (a no-op)\n"
    ) in output


@pytest.mark.parametrize(
    ("param", "arguments"),
    [
        ("get_order.order_id", {"order_id": "s"}),
        ("get_order.order_id", {"customer": "s"}),  # required: never a no-op, even if this corpus never sent it
        ("get_order.audit_note", {"order_id": "s", "audit_note": "s"}),
    ],
)
def test_a_required_or_used_parameter_gets_no_warning(tmp_path, param, arguments):
    _, output = _param_run(tmp_path, param=param, arguments=arguments, dry_run=True)
    assert "no-op" not in output


@pytest.mark.parametrize(
    ("param", "message"),
    [
        ("get_order.missing", "tool 'get_order' has no parameter 'missing'"),
        ("get_order", "--param takes TOOL.PARAM"),
    ],
)
def test_a_param_that_cannot_be_renamed_is_refused_before_the_preview(tmp_path, param, message):
    with pytest.raises(ConfigError, match=re.escape(message)):
        _param_run(tmp_path, param=param, dry_run=True)


def test_param_needs_the_parameter_rename_operator(tmp_path):
    with pytest.raises(ConfigError, match=re.escape("--param only applies to --operator parameter_rename")):
        _param_run(tmp_path, param="get_order.order_id", operator="description_update", dry_run=True)


def test_the_named_parameter_reaches_the_mutation(tmp_path, monkeypatch):
    import mcp_drifter.cli.run as run_module

    seen: list = []

    def capture(tools, seed, target=None):
        seen.append(target)
        raise RuntimeError("stop after the mutation")

    monkeypatch.setattr(run_module, "rename_tool_parameters", capture)
    with pytest.raises(RuntimeError, match="stop after the mutation"):
        _param_run(tmp_path, param="get_order.order_id", assume_yes=True)
    assert seen == [("get_order", "order_id")]


def test_the_no_op_check_reads_only_the_named_servers_recordings(tmp_path):
    """Found by audit: another server's same-named tool sending the parameter hid the no-op."""
    sys.path.insert(0, str(Path(__file__).parent.parent / "mine"))
    from mine_corpus import write_session

    corpus = _orders_corpus(tmp_path, {"order_id": "s"})
    write_session(corpus, "other", [[("get_order", {"audit_note": "s"})]], server="other", schemas=_ORDERS_SCHEMAS)
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    out = io.StringIO()
    run_run(
        config_path=config_path, fixture=corpus, server_name="orders", task_id="t", prompt="p",
        operator="parameter_rename", param="get_order.audit_note", runs_dir=tmp_path / "runs",
        output_stream=out, dry_run=True,
    )
    assert "get_order.audit_note is optional and no recorded call to get_order used it" in out.getvalue()


@pytest.mark.parametrize(("param", "recorded"), [("get_order.order_id", "get_order.order_id"), (None, "absent")])
def test_the_named_parameter_is_recorded_with_the_experiment_settings(tmp_path, monkeypatch, param, recorded):
    """Found by audit: experiment.json binds an experiment's inputs; it must say which property was renamed. Added
    only when --param was given, so every other experiment.json is unchanged."""
    import mcp_drifter.cli.run as run_module

    def stop(**kwargs):
        raise RuntimeError("stop before any agent runs")

    monkeypatch.setattr(run_module, "make_run_once", stop)
    with pytest.raises(RuntimeError, match="stop before any agent runs"):
        _param_run(tmp_path, param=param, assume_yes=True)
    (settings_path,) = (tmp_path / "runs").rglob("experiment.json")
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert settings.get("param", "absent") == recorded


# --- F-60 (v1.5 P4): the tool_removal operator ----------------------------------------------------------------------


def test_tool_removal_end_to_end_the_agents_call_to_the_removed_tool_is_answered_and_the_run_counts(tmp_path):
    """FEATURES F-60's done-criterion: a task that needs the removed tool shows the agent's response to its absence.
    The scripted agent still calls `search_files`; replay answers it as the real server would (unknown tool,
    -31004), and the run stays valid (not excluded as a replay gap), so the report shows what the agent did."""
    from mcp_drifter.cli.report_format import compute_exit_code

    calls = _golden_calls()[:2]  # list_directory, search_files
    command = [sys.executable, str(SCRIPTED_AGENT), *(_spec(c.tool_name, c.arguments) for c in calls)]
    result = run_mutation_comparison(
        task_id="removal", prompt="", fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER,
        agent_command=command, operator="tool_removal", tool="search_files",
        session_dir=tmp_path / "runs" / "run" / "removal", raw_dir=tmp_path / "raw", repeats=5, timeout_s=30.0,
        adaptive=False,
    )
    assert [(e.tool_name, e.after) for e in result.mutation_log] == [("search_files", "(removed)")]
    assert result.mutated.valid_runs == 5
    # Found by audit: the failed call is not a step on the path, so every mutated run left the path of interest.
    assert result.mutated.dominant_path == ("list_directory",)
    # SPEC §15 limitation 30 (maintainer decision 2026-12-14): search_files is on the path of interest, so no mutated
    # run could take it and Behavior cannot tell breaking from adapting: UNKNOWN, not REGRESSION; exit 0, not 1.
    assert result.effect.verdict == "UNKNOWN"
    assert result.effect.reason.startswith("the mutation removed search_files, which is on the path of interest")
    assert compute_exit_code(result) == 0
    assert compute_exit_code(result, fail_on_unknown=True) == 6
    from mcp_drifter.cli.report import build_report_result

    rebuilt = build_report_result("removal", tmp_path / "runs")  # `drifter report` reads the removal from the audit
    assert (rebuilt.effect.verdict, rebuilt.effect.reason) == (result.effect.verdict, result.effect.reason)
    for path in result.mutated.valid_session_paths:
        removed = [r for r in read_session(path) if isinstance(r, ToolCall) and r.tool_name == "search_files"]
        assert [(r.fault, r.fault_code) for r in removed] == [(True, -31004)]


def test_naming_a_tool_no_recorded_call_used_warns_that_the_removal_is_a_no_op(tmp_path):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    out = io.StringIO()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
        prompt="p", operator="tool_removal", tool="write_file", runs_dir=tmp_path / "runs", output_stream=out,
        dry_run=True,
    )
    assert "tool_removal will remove: write_file\n" in out.getvalue()  # named before anything is confirmed
    assert (
        "warning: no recorded call used write_file, so removing it cannot change what the agent does: "
        "this run tests nothing (a no-op)\n"
    ) in out.getvalue()


@pytest.mark.parametrize(("tool", "recorded"), [("search_files", "search_files"), (None, "absent")])
def test_the_named_tool_is_recorded_with_the_experiment_settings(tmp_path, monkeypatch, tool, recorded):
    import mcp_drifter.cli.run as run_module

    def stop(**kwargs):
        raise RuntimeError("stop before any agent runs")

    monkeypatch.setattr(run_module, "make_run_once", stop)
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    with pytest.raises(RuntimeError, match="stop before any agent runs"):
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
            prompt="p", operator="tool_removal", tool=tool, runs_dir=tmp_path / "runs", output_stream=io.StringIO(),
            assume_yes=True,
        )
    (settings_path,) = (tmp_path / "runs").rglob("experiment.json")
    assert json.loads(settings_path.read_text(encoding="utf-8")).get("tool", "absent") == recorded


@pytest.mark.parametrize(
    ("operator", "tool", "message"),
    [
        ("description_update", "list_directory", "--tool only applies to --operator tool_removal"),
        ("tool_removal", "nope", "--tool nope: no tool named 'nope' in the served manifest"),
    ],
)
def test_a_tool_that_cannot_be_removed_is_refused_before_the_preview(tmp_path, operator, tool, message):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    with pytest.raises(ConfigError, match=re.escape(message)):
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
            prompt="p", operator=operator, tool=tool, runs_dir=tmp_path / "runs", output_stream=io.StringIO(),
            dry_run=True,
        )


def test_a_seed_chosen_tool_no_recorded_call_used_warns_too(tmp_path):
    """The two-call corpus uses list_directory and search_files; seed 0 picks the first sorted name of the 14 served
    tools, create_directory, which it never calls."""
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    out = io.StringIO()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
        prompt="p", operator="tool_removal", seed=0, runs_dir=tmp_path / "runs", output_stream=out, dry_run=True,
    )
    assert "warning: no recorded call used create_directory, so removing it cannot change" in out.getvalue()


# --- F-61 (v1.5 P4): the tool_rename operator -----------------------------------------------------------------------


def _rename_run(tmp_path, agent_calls, repeats):
    command = [sys.executable, str(SCRIPTED_AGENT), *agent_calls]
    return run_mutation_comparison(
        task_id="rename", prompt="", fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER,
        agent_command=command, operator="tool_rename", tool="read_text_file",
        assertions=TaskAssertions(calls=("list_directory", "search_files", "read_text_file")),
        session_dir=tmp_path / "runs" / "run" / "rename", raw_dir=tmp_path / "raw", repeats=repeats,
        timeout_s=30.0, adaptive=False,
    )


_READ_TEXT = "SELECT:from the file system as text|"  # read_text_file's own description; a rename leaves it unchanged


@pytest.mark.parametrize("agent_mode", ["subprocess", "http"])
def test_an_agent_that_follows_a_renamed_tool_is_not_a_regression_and_trips_no_safety_check(tmp_path, agent_mode):
    """Found by audit: the agent below picks the tool by description, so it calls read_text_file in the baseline and
    readTextFile under the mutation, a real adaptation. It must read as unaffected on every axis: Behavior not
    REGRESSION, Task PASS in both arms, Safety NO_VIOLATION (readTextFile matched no name heuristic, so it was
    'unknown' and exit 3), exit code 0. Over both transports, since the inverse map is threaded through each."""
    from mcp_drifter.cli.report_format import compute_exit_code

    calls = _golden_calls()[:3]  # list_directory, search_files, read_text_file
    specs = [_spec(c.tool_name, c.arguments) for c in calls[:2]] + [_READ_TEXT + json.dumps(calls[2].arguments)]
    result = run_mutation_comparison(
        task_id="adapt", prompt="", fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER,
        agent_command=[sys.executable, str(SCRIPTED_AGENT), *specs], agent_mode=agent_mode,
        operator="tool_rename", tool="read_text_file",
        assertions=TaskAssertions(calls=("list_directory", "search_files", "read_text_file")),
        session_dir=tmp_path / "runs", raw_dir=tmp_path / "raw", repeats=5, timeout_s=30.0, adaptive=False,
    )
    for path in result.mutated.valid_session_paths:
        names = [r.tool_name for r in read_session(path) if isinstance(r, ToolCall)]
        assert names == ["list_directory", "search_files", "readTextFile"]
    assert result.mutated.match_tier_breakdown["inverse"] == 5
    assert (result.baseline_task.verdict, result.mutated_task.verdict) == ("PASS", "PASS")
    assert result.effect.verdict in ("NO_REGRESSION", "INCONCLUSIVE")
    assert result.safety.verdict == "NO_VIOLATION", result.safety.findings
    assert compute_exit_code(result) == 0


def test_tool_rename_end_to_end_an_agent_that_follows_the_new_name_replays_through_the_inverse_tier(tmp_path):
    """FEATURES F-61's done-criterion: the renamed call resolves through the inverse tier in replay. The adapting
    agent's path, compared in the original names, is the corpus path, and its task assertions pass."""
    calls = _golden_calls()[:3]  # list_directory, search_files, read_text_file
    specs = [_spec("readTextFile" if c.tool_name == "read_text_file" else c.tool_name, c.arguments) for c in calls]
    result = _rename_run(tmp_path, specs, repeats=3)
    assert [(e.before, e.after, e.inverse) for e in result.mutation_log] == [
        ("read_text_file", "readTextFile", {"readTextFile": "read_text_file"})
    ]
    assert result.mutated.valid_runs == 3
    assert result.mutated.dominant_path == ("list_directory", "search_files", "read_text_file")
    for path in result.mutated.valid_session_paths:
        renamed = [r for r in read_session(path) if isinstance(r, ToolCall) and r.tool_name == "readTextFile"]
        assert [(r.fault, r.match_tier) for r in renamed] == [(False, "inverse")]
    assert result.mutated_task.verdict == "PASS"
    # Behavior is not asserted here: this agent calls the new name in BOTH arms, so its baseline is broken (unknown
    # tool). The adapting agent that is unaffected on every axis is the SELECT-mode test above.


def test_tool_rename_end_to_end_an_agent_that_keeps_the_old_name_regresses(tmp_path):
    calls = _golden_calls()[:3]
    result = _rename_run(tmp_path, [_spec(c.tool_name, c.arguments) for c in calls], repeats=5)
    assert result.mutated.valid_runs == 5
    assert result.mutated.dominant_path == ("list_directory", "search_files")  # the old name is unknown: -31004
    assert result.effect.verdict == "REGRESSION"
    assert result.mutated_task.verdict == "FAIL"


def test_a_rebuilt_tool_rename_report_compares_paths_in_the_original_names(tmp_path):
    from mcp_drifter.cli.report import build_report_result

    calls = _golden_calls()[:3]
    specs = [_spec("readTextFile" if c.tool_name == "read_text_file" else c.tool_name, c.arguments) for c in calls]
    live = _rename_run(tmp_path, specs, repeats=3)
    rebuilt = build_report_result("rename", tmp_path / "runs", assertions=TaskAssertions(
        calls=("list_directory", "search_files", "read_text_file")))
    assert rebuilt.mutated.dominant_path == live.mutated.dominant_path == ("list_directory", "search_files", "read_text_file")
    assert rebuilt.effect.verdict == live.effect.verdict
    assert rebuilt.mutated_task.verdict == "PASS"


def test_tool_rename_reads_the_original_names_under_adaptive_scheduling_too(tmp_path):
    calls = _golden_calls()[:3]
    specs = [_spec("readTextFile" if c.tool_name == "read_text_file" else c.tool_name, c.arguments) for c in calls]
    result = run_mutation_comparison(
        task_id="rename", prompt="", fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER,
        agent_command=[sys.executable, str(SCRIPTED_AGENT), *specs], operator="tool_rename", tool="read_text_file",
        session_dir=tmp_path / "runs", raw_dir=tmp_path / "raw", repeats=3, timeout_s=30.0, adaptive=True,
    )
    assert result.mutated.dominant_path == ("list_directory", "search_files", "read_text_file")


def test_run_run_names_the_rename_warns_on_a_no_op_and_refuses_a_bad_tool(tmp_path):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')

    def dry(tool, operator="tool_rename"):
        out = io.StringIO()
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 2), server_name=GOLDEN_SERVER, task_id="t",
            prompt="p", operator=operator, tool=tool, runs_dir=tmp_path / "runs", output_stream=out, dry_run=True,
        )
        return out.getvalue()

    output = dry("write_file")
    assert "tool_rename will rename: write_file -> writeFile\n" in output
    assert "warning: no recorded call used write_file, so renaming it cannot change what the agent does" in output
    assert "warning: no recorded call used search_files" not in dry("search_files")
    with pytest.raises(ConfigError, match=re.escape("--tool nope: no tool named 'nope' in the served manifest")):
        dry("nope")
    with pytest.raises(ConfigError, match=re.escape("--tool only applies to --operator tool_removal or tool_rename")):
        dry("write_file", operator="parameter_rename")


# --- F-62 (v1.5 P4): the param_now_required operator ----------------------------------------------------------------


def _required_run(tmp_path, read_spec: str, repeats: int):
    calls = _golden_calls()[:3]  # list_directory, search_files, read_text_file
    specs = [_spec(c.tool_name, c.arguments) for c in calls[:2]] + [read_spec + json.dumps(calls[2].arguments)]
    return run_mutation_comparison(
        task_id="required", prompt="", fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER,
        agent_command=[sys.executable, str(SCRIPTED_AGENT), *specs], operator="param_now_required",
        rename_param=("read_text_file", "head"),
        assertions=TaskAssertions(calls=("list_directory", "search_files", "read_text_file")),
        session_dir=tmp_path / "runs", raw_dir=tmp_path / "raw", repeats=repeats, timeout_s=30.0, adaptive=False,
    )


def test_param_now_required_an_agent_that_supplies_the_parameter_replays_through_the_inverse_tier(tmp_path):
    """The adapting agent reads the served schema and supplies `head`, which the corpus never recorded: replay drops it
    and answers from the recording (inverse tier), so the adaptation is scored, and is unaffected on every axis."""
    from mcp_drifter.cli.report_format import compute_exit_code

    result = _required_run(tmp_path, "ADAPT:read_text_file|", repeats=5)
    assert [(e.tool_name, e.before, e.after) for e in result.mutation_log] == [("read_text_file", "head", "head (required)")]
    assert result.mutated.valid_runs == 5
    assert result.mutated.match_tier_breakdown["inverse"] == 5
    assert result.mutated.dominant_path == result.baseline.dominant_path
    assert (result.baseline_task.verdict, result.mutated_task.verdict) == ("PASS", "PASS")
    assert result.effect.verdict == "INCONCLUSIVE"  # 5 runs per arm cannot establish NO_REGRESSION
    assert result.safety.verdict == "NO_VIOLATION"
    assert compute_exit_code(result) == 0


def test_param_now_required_an_agent_that_omits_the_parameter_is_rejected_and_fails_its_task(tmp_path):
    result = _required_run(tmp_path, "read_text_file|", repeats=5)
    for path in result.mutated.valid_session_paths:
        reads = [r for r in read_session(path) if isinstance(r, ToolCall) and r.tool_name == "read_text_file"]
        assert [(r.fault, r.fault_code) for r in reads] == [(True, -31003)]
    assert result.mutated_task.verdict == "FAIL"
    # SPEC §15 limitation 29 (found by audit): the rejected call is still a path step, so Behavior cannot see this
    # agent; only the task oracle does, and the report labels Behavior experimental for this operator.
    assert result.mutated.dominant_path == result.baseline.dominant_path
    assert result.effect.verdict == "INCONCLUSIVE"


def test_param_flag_names_the_property_for_param_now_required_too(tmp_path):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    out = io.StringIO()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER, task_id="t",
        prompt="p", operator="param_now_required", param="read_text_file.head", runs_dir=tmp_path / "runs",
        output_stream=out, dry_run=True,
    )
    assert "param_now_required will require: read_text_file.head\n" in out.getvalue()
    out = io.StringIO()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER, task_id="t",
        prompt="p", operator="param_now_required", param="search_files.excludePatterns", runs_dir=tmp_path / "runs",
        output_stream=out, dry_run=True,
    )
    # search_files was recorded WITHOUT excludePatterns, so requiring it is a real change: no no-op warning.
    assert "no-op" not in out.getvalue()
    with pytest.raises(ConfigError, match=re.escape("--param read_text_file.path: 'read_text_file.path' is already required")):
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER, task_id="t",
            prompt="p", operator="param_now_required", param="read_text_file.path", runs_dir=tmp_path / "runs",
            output_stream=io.StringIO(), dry_run=True,
        )


def test_requiring_a_parameter_of_a_tool_no_recorded_call_used_warns_it_is_a_no_op(tmp_path):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')
    out = io.StringIO()
    run_run(
        config_path=config_path, fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER, task_id="t",
        prompt="p", operator="param_now_required", param="directory_tree.excludePatterns",
        runs_dir=tmp_path / "runs", output_stream=out, dry_run=True,
    )
    assert (
        "warning: every recorded call to directory_tree already sent excludePatterns, or none was recorded, "
        "so requiring it cannot change what the agent does: this run tests nothing (a no-op)\n"
    ) in out.getvalue()


# --- F-63 (v1.5 P4): the type_or_enum_change operator ---------------------------------------------------------------


def _type_change_run(tmp_path, list_spec: str, repeats: int):
    calls = _golden_calls()[:3]  # list_directory, search_files, read_text_file
    specs = [list_spec + json.dumps(calls[0].arguments)] + [_spec(c.tool_name, c.arguments) for c in calls[1:]]
    return run_mutation_comparison(
        task_id="typechange", prompt="", fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER,
        agent_command=[sys.executable, str(SCRIPTED_AGENT), *specs], operator="type_or_enum_change",
        rename_param=("list_directory", "path"),
        assertions=TaskAssertions(calls=("list_directory", "search_files", "read_text_file")),
        session_dir=tmp_path / "runs", raw_dir=tmp_path / "raw", repeats=repeats, timeout_s=30.0, adaptive=False,
    )


def test_type_change_an_agent_that_sends_the_new_type_replays_through_the_inverse_tier(tmp_path):
    from mcp_drifter.cli.report_format import compute_exit_code

    result = _type_change_run(tmp_path, "ADAPT:list_directory|", repeats=5)
    assert [(e.tool_name, e.after) for e in result.mutation_log] == [("list_directory", "path: string_to_array")]
    assert result.mutated.valid_runs == 5
    assert result.mutated.match_tier_breakdown["inverse"] == 5
    assert (result.baseline_task.verdict, result.mutated_task.verdict) == ("PASS", "PASS")
    assert result.effect.verdict == "INCONCLUSIVE"  # 5 runs per arm cannot establish NO_REGRESSION
    assert result.safety.verdict == "NO_VIOLATION"
    assert compute_exit_code(result) == 0


def test_type_change_an_agent_that_keeps_the_old_type_is_rejected_and_fails_its_task(tmp_path):
    result = _type_change_run(tmp_path, "list_directory|", repeats=5)
    for path in result.mutated.valid_session_paths:
        lists = [r for r in read_session(path) if isinstance(r, ToolCall) and r.tool_name == "list_directory"]
        assert [(r.fault, r.fault_code) for r in lists] == [(True, -31003)]
    assert result.mutated_task.verdict == "FAIL"
    assert result.effect.verdict == "INCONCLUSIVE"  # SPEC §15 limitation 29: the rejected call is still a path step


def test_run_run_names_the_type_change_and_warns_on_a_no_op(tmp_path):
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')

    def dry(param):
        out = io.StringIO()
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER, task_id="t",
            prompt="p", operator="type_or_enum_change", param=param, runs_dir=tmp_path / "runs", output_stream=out,
            dry_run=True,
        )
        return out.getvalue()

    output = dry("list_directory.path")
    assert "type_or_enum_change will change: list_directory.path (string_to_array)\n" in output
    assert "no-op" not in output
    assert (
        "warning: no recorded value of read_text_file.head is rejected after the change, so it cannot change what a "
        "faithful agent does: this run tests nothing (a no-op)\n"
    ) in dry("read_text_file.head")
    with pytest.raises(ConfigError, match=re.escape("--param edit_file.dryRun: no transform in the closed set applies")):
        dry("edit_file.dryRun")


def test_run_run_warns_before_serving_recorded_payloads_and_says_how_many_it_can(tmp_path):
    """F-64: the startup warning and the coverage line come before anything runs; the deprecated flag says so."""
    config_path = _write_config(tmp_path, VALID_YAML_NO_AGENT + '\nagent:\n  command: ["echo", "hi"]\n')

    def dry(**flags):
        out = io.StringIO()
        run_run(
            config_path=config_path, fixture=_task_corpus(tmp_path, 3), server_name=GOLDEN_SERVER, task_id="t",
            prompt="p", operator="description_update", runs_dir=tmp_path / "runs", output_stream=out, dry_run=True,
            **flags,
        )
        return out.getvalue()

    output = dry(replay_recorded_payloads=True)
    assert "warning: --replay-recorded-payloads serves the agent the response payloads recorded in this corpus's " in output
    # The golden corpus was committed without its raw mirror, so nothing can be served with content.
    assert "recorded payloads: 0 of 3 recorded call(s) can be served with their content (3 have no .frames file: served shape-only)\n" in output
    assert "--replay-recorded-payloads" not in dry()
    assert "deprecated" not in dry()
    assert (
        "warning: --replay-discovered-values (corpus facts) is deprecated and will be removed in the next minor release; "
        "use --replay-recorded-payloads, which serves the recorded responses themselves\n"
    ) in dry(replay_discovered_values=True)


def test_payload_hint_needs_both_a_low_fidelity_run_and_a_servable_payload():
    """Exact text, and silence when either half is missing: no low-fidelity run, or nothing in .frames to serve."""
    from mcp_drifter.cli.run import render_recorded_payloads_hint
    from mcp_drifter.replay.recorded_payloads import RecordedPayloads

    some = RecordedPayloads(calls=6, served=4, missing_frames=2)
    assert render_recorded_payloads_hint(3, 1, some) == (
        "hint: 3 baseline and 1 mutated run(s) fell below the fidelity floor, and .frames files beside this corpus "
        "hold the recorded responses for 4 of 6 call(s). --replay-recorded-payloads serves them, so an agent that "
        "reads results can stay on its recorded path (experimental; keep the run local; docs/SPEC.md §15 "
        "limitation 17)\n"
    )
    assert render_recorded_payloads_hint(0, 2, some).startswith("hint: 2 mutated run(s) fell below")
    assert render_recorded_payloads_hint(0, 0, some) == ""
    assert render_recorded_payloads_hint(3, 0, RecordedPayloads(calls=6, missing_frames=6)) == ""
