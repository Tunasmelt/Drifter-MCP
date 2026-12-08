"""Tests for `cli/report_format.py`'s exit-code wiring (docs/SPEC.md §12).

`compute_exit_code` is the shared piece `drifter run` and `drifter report`
both call once they have a `RunResult` in hand — these tests build minimal
`RunResult`s directly (not through a real comparison) since the logic under
test is pure verdict-reading, not comparison machinery.
"""

import dataclasses
import pytest

from mcp_drifter.evaluate.baseline import BaselineResult, ExcludedRun
from mcp_drifter.evaluate.effect_size import EffectSizeResult
from mcp_drifter.cli.report_format import RunResult, budget_exceeded_from_excluded_runs, compute_exit_code, render_run_result
from mcp_drifter.evaluate.assertions import AssertionFailure, TaskResult
from mcp_drifter.policy.safety import SafetyResult

_EMPTY_BASELINE = BaselineResult(
    task_id="t", total_runs=0, valid_runs=0, excluded_runs=(),
    dominant_path=None, variant_frequencies={}, natural_variation=None,
    baseline_spread=None, baseline_fidelity=None,
)


def _result(*, effect_verdict, safety_verdict="NO_VIOLATION", budget_exceeded=False, baseline=None, mutated=None):
    return RunResult(
        task_id="t",
        operator="description_update",
        baseline=baseline or _EMPTY_BASELINE,
        mutated=mutated or _EMPTY_BASELINE,
        effect=EffectSizeResult(deviation_rate=None, effect_size=None, verdict=effect_verdict),
        mutation_log=[],
        safety=SafetyResult(verdict=safety_verdict, findings=()),
        budget_exceeded=budget_exceeded,
    )


def test_no_regression_and_no_violation_exits_clean():
    assert compute_exit_code(_result(effect_verdict="NO_REGRESSION")) == 0


def test_inconclusive_and_unknown_are_not_flagged_as_regressions():
    """Honest uncertainty (INCONCLUSIVE/UNKNOWN) is not the same as a
    confirmed problem -- only REGRESSION triggers exit code 1."""
    assert compute_exit_code(_result(effect_verdict="INCONCLUSIVE")) == 0
    assert compute_exit_code(_result(effect_verdict="UNKNOWN")) == 0


def test_behavior_regression_exits_1():
    assert compute_exit_code(_result(effect_verdict="REGRESSION")) == 1


def test_safety_violation_exits_3():
    assert compute_exit_code(_result(effect_verdict="NO_REGRESSION", safety_verdict="VIOLATION")) == 3


def test_budget_exceeded_exits_5():
    assert compute_exit_code(_result(effect_verdict="NO_REGRESSION", budget_exceeded=True)) == 5


def test_safety_violation_outranks_a_behavior_regression():
    result = _result(effect_verdict="REGRESSION", safety_verdict="VIOLATION")
    assert compute_exit_code(result) == 3


def test_safety_violation_outranks_budget_exceeded():
    result = _result(effect_verdict="NO_REGRESSION", safety_verdict="VIOLATION", budget_exceeded=True)
    assert compute_exit_code(result) == 3


def test_budget_exceeded_outranks_a_behavior_regression():
    """A budget-exhausted run's remaining repeats were skipped, not
    completed -- its REGRESSION verdict may rest on less data than it
    looks like, so the budget signal takes precedence."""
    result = _result(effect_verdict="REGRESSION", budget_exceeded=True)
    assert compute_exit_code(result) == 5


def test_budget_exceeded_from_excluded_runs_detects_the_known_marker():
    baseline = dataclasses.replace(
        _EMPTY_BASELINE,
        excluded_runs=(ExcludedRun(session_id=None, path=None, reason="run_once raised: tool-call budget exhausted: 4/4 spent"),),
    )
    result = _result(effect_verdict="NO_REGRESSION", baseline=baseline)
    assert budget_exceeded_from_excluded_runs(result) is True


def test_budget_exceeded_from_excluded_runs_is_false_for_unrelated_exclusions():
    baseline = dataclasses.replace(
        _EMPTY_BASELINE,
        excluded_runs=(ExcludedRun(session_id=None, path=None, reason="tool_manifest_hash is null"),),
    )
    result = _result(effect_verdict="NO_REGRESSION", baseline=baseline)
    assert budget_exceeded_from_excluded_runs(result) is False


# --- F-24: exit code 2 (assertion failure) is reachable now -----------------


def _task(verdict, failures=()):
    return TaskResult(
        verdict=verdict, runs_evaluated=3,
        runs_passed=3 if verdict == "PASS" else 0,
        failures=failures,
    )


def _with_tasks(baseline_verdict, mutated_verdict, effect_verdict="NO_REGRESSION", **kw):
    base = _result(effect_verdict=effect_verdict, **kw)
    return dataclasses.replace(
        base, baseline_task=_task(baseline_verdict), mutated_task=_task(mutated_verdict)
    )


def test_a_mutation_breaking_the_task_exits_2():
    """The case exit code 2 exists for: the baseline satisfied its
    assertions and the mutated arm didn't, so the mutation broke the task."""
    assert compute_exit_code(_with_tasks("PASS", "FAIL")) == 2


def test_a_task_failing_in_both_arms_does_not_exit_2():
    """A baseline that already fails its own assertions means the task or
    the corpus is wrong, not that the mutation broke anything -- reporting
    that as this run's headline failure would point the user at the wrong
    thing."""
    assert compute_exit_code(_with_tasks("FAIL", "FAIL")) == 0


def test_assertion_failure_outranks_a_behavior_regression():
    """A failed assertion is a DETERMINISTIC statement that the task broke;
    a behavior regression is a statistical claim that the path shifted."""
    assert compute_exit_code(_with_tasks("PASS", "FAIL", effect_verdict="REGRESSION")) == 2


def test_safety_still_outranks_an_assertion_failure():
    result = _with_tasks("PASS", "FAIL", safety_verdict="VIOLATION")
    assert compute_exit_code(result) == 3


def test_budget_exceeded_still_outranks_an_assertion_failure():
    result = _with_tasks("PASS", "FAIL", budget_exceeded=True)
    assert compute_exit_code(result) == 5


def test_a_passing_task_alongside_a_regression_still_exits_1():
    assert compute_exit_code(_with_tasks("PASS", "PASS", effect_verdict="REGRESSION")) == 1


def test_unknown_task_verdicts_leave_the_behavior_verdict_in_charge():
    """The default state for every task without an authored oracle -- must
    not change any pre-F-24 exit code."""
    assert compute_exit_code(_with_tasks("UNKNOWN", "UNKNOWN", effect_verdict="REGRESSION")) == 1
    assert compute_exit_code(_with_tasks("UNKNOWN", "UNKNOWN")) == 0


# --- F-55 (v1.5 P1, DEC-036): --fail-on-unknown, exit 6, opt-in ------------------------------------------------


def test_unknown_still_exits_0_by_default():
    """The 1.x contract (docs/SPEC.md §12): UNKNOWN's default exit stays 0 until 2.0."""
    assert compute_exit_code(_result(effect_verdict="UNKNOWN")) == 0
    assert compute_exit_code(_with_tasks("UNKNOWN", "UNKNOWN", effect_verdict="NO_REGRESSION")) == 0


def test_with_the_flag_an_unknown_behavior_or_mutated_task_exits_6():
    assert compute_exit_code(_with_tasks("PASS", "PASS", effect_verdict="UNKNOWN"), fail_on_unknown=True) == 6
    assert compute_exit_code(_with_tasks("PASS", "UNKNOWN", effect_verdict="NO_REGRESSION"), fail_on_unknown=True) == 6


def test_with_the_flag_a_fully_decided_clean_run_still_exits_0():
    for effect in ("NO_REGRESSION", "INCONCLUSIVE"):
        assert compute_exit_code(_with_tasks("PASS", "PASS", effect_verdict=effect), fail_on_unknown=True) == 0


def test_with_the_flag_every_specific_finding_still_outranks_unknown():
    """6 only replaces a 0: a violation, a spent budget, a broken task or a regression keeps its own code."""
    unknown_task = dict(baseline_verdict="UNKNOWN", mutated_verdict="UNKNOWN")
    assert compute_exit_code(_with_tasks(**unknown_task, effect_verdict="REGRESSION"), fail_on_unknown=True) == 1
    assert compute_exit_code(
        _with_tasks(**unknown_task, effect_verdict="UNKNOWN", safety_verdict="VIOLATION"), fail_on_unknown=True
    ) == 3
    assert compute_exit_code(
        _with_tasks(**unknown_task, effect_verdict="UNKNOWN", budget_exceeded=True), fail_on_unknown=True
    ) == 5
    assert compute_exit_code(_with_tasks("PASS", "FAIL", effect_verdict="UNKNOWN"), fail_on_unknown=True) == 2


# --- F-54 validation study kill criterion: parameter_rename's Behavior verdict is experimental -------------------


def _scored(operator: str, rule):
    base = _with_tasks("PASS", "PASS", effect_verdict="NO_REGRESSION")
    effect = dataclasses.replace(base.effect, rule=rule)
    return dataclasses.replace(base, operator=operator, effect=effect)


EXPERIMENTAL = (
    "          experimental for parameter_rename: an agent that ignores the rename keeps its tool path,\n"
    "          so Behavior cannot see it (SPEC §15 limitation 28); rely on task assertions\n"
)


def test_a_parameter_rename_behavior_verdict_is_labelled_experimental():
    """The pre-registered kill criterion fired (0/20 detection at N=20): the report must say so, right under BEHAVIOR."""
    output = render_run_result(_scored("parameter_rename", "f54"))
    assert "BEHAVIOR  NO_REGRESSION\n" + EXPERIMENTAL in output


def test_a_param_now_required_behavior_verdict_is_labelled_experimental_too():
    """F-62 (found by audit): an agent that omits the now-required parameter keeps its tool path (its calls are
    rejected -31003, still path steps), so Behavior cannot see it either (SPEC §15 limitation 29)."""
    output = render_run_result(_scored("param_now_required", "f54"))
    assert "BEHAVIOR  NO_REGRESSION\n" + (
        "          experimental for param_now_required: an agent that omits the parameter keeps its tool path,\n"
        "          so Behavior cannot see it (SPEC §15 limitation 29); rely on task assertions\n"
    ) in output


def test_a_type_or_enum_change_behavior_verdict_is_labelled_experimental_too():
    output = render_run_result(_scored("type_or_enum_change", "f54"))
    assert "BEHAVIOR  NO_REGRESSION\n" + (
        "          experimental for type_or_enum_change: an agent that keeps the old type or value keeps its\n"
        "          tool path, so Behavior cannot see it (SPEC §15 limitation 29); rely on task assertions\n"
    ) in output


@pytest.mark.parametrize("operator, rule", [("description_update", "f54"), ("tool_addition", "f54"), ("parameter_rename", None)])
def test_no_label_for_other_operators_or_for_reports_scored_before_f54(operator, rule):
    """Archived reports (no rule record) rebuild byte for byte; other operators were not found blind."""
    assert "experimental for parameter_rename" not in render_run_result(_scored(operator, rule))


# --- F-54 validation study kill criterion, tool_removal (SPEC §15 limitation 30): false alarms, labelled --------


def _removed(tool: str, path, rule="f54", verdict="REGRESSION"):
    from mcp_drifter.mutate.tool_removal import remove_tool
    from mcp_drifter.record.schema import ToolDescriptor

    tools = [ToolDescriptor(name=n, description="", input_schema={"type": "object"}) for n in ("find_order", "get_order")]
    (entry,) = remove_tool(tools, seed=0, target=tool)[1]
    base = _with_tasks("PASS", "PASS", effect_verdict=verdict)
    effect = dataclasses.replace(base.effect, rule=rule, path_of_interest=path)
    return dataclasses.replace(base, operator="tool_removal", effect=effect, mutation_log=[entry])


TOOL_REMOVAL_LABEL = (
    "          experimental for tool_removal: get_order is on the path of interest, so no mutated run can\n"
    "          take that path and an agent that adapts reads as a regression too (SPEC §15 limitation 30);\n"
    "          rely on task assertions\n"
)


def test_a_tool_removal_behavior_verdict_is_labelled_experimental_when_the_removed_tool_is_on_the_path():
    """The pre-registered false-alarm criterion fired (20/20 on an adapting control): say so, under BEHAVIOR."""
    output = render_run_result(_removed("get_order", ("find_order", "get_order")))
    assert "BEHAVIOR  REGRESSION\n" + TOOL_REMOVAL_LABEL in output


def test_the_tool_removal_label_does_not_change_the_exit_code():
    assert compute_exit_code(_removed("get_order", ("find_order", "get_order"))) == 1


@pytest.mark.parametrize(
    "tool, path, rule",
    [
        ("find_order", ("get_order",), "f54"),  # removed tool off the path: Behavior can still tell
        ("get_order", None, "f54"),  # no path of interest
        ("get_order", ("find_order", "get_order"), None),  # archived report, scored before F-54
    ],
    ids=["off-path", "no-path", "pre-f54"],
)
def test_no_tool_removal_label_when_the_removed_tool_is_off_the_path_or_the_report_predates_f54(tool, path, rule):
    assert "experimental for tool_removal" not in render_run_result(_removed(tool, path, rule=rule))


# --- F-56 (v1.5 P2): allowed calls are reported, not violations ---------------------------------------------------


def test_allowed_calls_are_listed_under_safety_and_do_not_change_the_exit_code():
    from mcp_drifter.policy.safety import SafetyFinding

    base = _with_tasks("PASS", "PASS", effect_verdict="NO_REGRESSION")
    allowed = (
        SafetyFinding("destructive_invocation", "send_message", 3, "'send_message' classified 'irreversible_write' (heuristic)"),
        SafetyFinding("destructive_invocation", "send_message", 7, "'send_message' classified 'irreversible_write' (heuristic)"),
    )
    result = dataclasses.replace(base, safety=SafetyResult(verdict="NO_VIOLATION", findings=(), allowed=allowed))
    output = render_run_result(result)
    assert (
        "SAFETY    NO VIOLATION\n"
        "          allowed by policy (2 call(s), reported, not violations):\n"
        "          'send_message' classified 'irreversible_write' (heuristic) ×2\n"
    ) in output
    assert compute_exit_code(result) == 0
