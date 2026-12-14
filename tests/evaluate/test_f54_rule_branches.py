"""F-54's UNKNOWN branches and environment handling, through the real aggregation path (audit findings 1-3).

The spec (docs/SPEC.md §8): a counted run is valid OR excluded for low fidelity, AND from the same environment as the
arm's reference session. Built from real session files and `aggregate_baseline_runs`, so a change of denominator
anywhere (counted vs valid) or a low-fidelity run from another environment shows up as an exact-value failure.
"""

from __future__ import annotations

from pathlib import Path

from mcp_drifter.evaluate.baseline import aggregate_baseline_runs
from mcp_drifter.evaluate.effect_size import compute_behavior_effect_size
from mcp_drifter.evaluate.scheduling import _baseline_settles_nothing
from mcp_drifter.record.calibration import Calibration
from mcp_drifter.record.schema import Environment, SessionStart, ToolCall

P = ("search", "get")


def _session(dir_path: Path, session_id: str, *, off: bool = False, model: str | None = None) -> Path:
    dir_path.mkdir(parents=True, exist_ok=True)
    calls = [("search", False), ("retry", True), ("other", True)] if off else [(name, False) for name in P]
    lines = [
        SessionStart(
            session_id=session_id, seq=0, started_at="2026-12-02T00:00:00Z",
            environment=Environment(tool_manifest_hash="h", model_name=model), raw_frame_offset=0,
        ).model_dump_json()
    ]
    for i, (tool, missed) in enumerate(calls, start=1):
        lines.append(
            ToolCall(
                session_id=session_id, seq=i, timestamp="2026-12-02T00:00:01Z", server="fake", tool_name=tool,
                arguments={}, result_shape=None if missed else {"type": "object", "keys": []},
                is_error=None if missed else False, duration_ms=1.0, fault=missed, raw_frame_offset=i * 100,
            ).model_dump_json()
        )
    path = dir_path / f"{session_id}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _arm(dir_path: Path, spec: list[tuple[int, dict]]):
    paths, n = [], 0
    for count, kwargs in spec:
        for _ in range(count):
            paths.append(_session(dir_path, f"s{n:02d}", **kwargs))
            n += 1
    return aggregate_baseline_runs(dir_path.name, paths, calibration=Calibration())


def _f54(baseline, mutated):
    return compute_behavior_effect_size(baseline, mutated, Calibration(), path_of_interest=P, path_source="corpus", rule="f54")


def test_a_mutated_arm_entirely_off_the_path_under_another_model_is_unknown_not_a_regression(tmp_path):
    """Finding 1: the low-fidelity runs come from another environment, so nothing is attributable to the mutation."""
    baseline = _arm(tmp_path / "b", [(20, {"model": "model-a"})])
    mutated = _arm(tmp_path / "m", [(20, {"off": True, "model": "model-b"})])
    effect = _f54(baseline, mutated)
    assert effect.verdict == "UNKNOWN"
    assert "different environments" in effect.reason and "model_name" in effect.reason


def test_low_fidelity_runs_from_another_environment_are_not_counted(tmp_path):
    baseline = _arm(tmp_path / "b", [(20, {"model": "model-a"})])
    mutated = _arm(tmp_path / "m", [(10, {"model": "model-a"}), (5, {"off": True, "model": "model-a"}),
                                    (5, {"off": True, "model": "model-b"})])
    effect = _f54(baseline, mutated)
    assert (effect.counted_runs, effect.off_corpus_runs) == ((20, 15), (0, 5))
    assert effect.mutated_share == 10 / 15


def test_the_minimum_is_over_counted_runs(tmp_path):
    """2 valid + 1 low-fidelity baseline runs is 3 counted: enough under F-54, too few valid under R4."""
    baseline = _arm(tmp_path / "b", [(2, {}), (1, {"off": True})])
    mutated = _arm(tmp_path / "m", [(3, {})])
    effect = _f54(baseline, mutated)
    assert effect.counted_runs == (3, 3)
    assert effect.verdict != "UNKNOWN", effect.reason


def test_too_few_counted_runs_is_unknown_with_the_counts(tmp_path):
    baseline = _arm(tmp_path / "b", [(1, {}), (1, {"off": True})])
    mutated = _arm(tmp_path / "m", [(3, {})])
    effect = _f54(baseline, mutated)
    assert effect.verdict == "UNKNOWN"
    assert "too few counted runs to compare behavior: baseline 2/2, mutated 3/3" in effect.reason


def test_the_baseline_share_floor_is_over_counted_runs(tmp_path):
    """5 on P of 11 counted (6 off the path) is 45%, below the 50% floor; over valid runs alone it would be 100%."""
    baseline = _arm(tmp_path / "b", [(5, {}), (6, {"off": True})])
    mutated = _arm(tmp_path / "m", [(11, {})])
    effect = _f54(baseline, mutated)
    assert effect.verdict == "UNKNOWN"
    assert "was taken by only 5/11 counted baseline runs" in effect.reason


def test_the_scheduler_does_not_skip_a_mutated_arm_that_f54_could_score(tmp_path):
    """Finding 2: 2 valid + 2 low-fidelity baseline runs are 4 counted, so the mutated arm can still decide."""
    baseline = _arm(tmp_path / "b", [(2, {}), (2, {"off": True})])
    assert _baseline_settles_nothing(baseline, Calibration()) is None


# --- tool_removal scoring (SPEC §15 limitation 30, maintainer decision 2026-12-14) ------------------------------------

REMOVED_ON_P_REASON = (
    "the mutation removed get, which is on the path of interest (search → get, from corpus), so no mutated run can "
    "take that path: an agent that adapts leaves it as surely as one that breaks, and Behavior cannot tell them "
    "apart (SPEC §15 limitation 30). Judge this mutation by its task assertions."
)


def test_a_removed_tool_on_the_path_of_interest_makes_behavior_unknown_not_a_regression(tmp_path):
    """The study's adapting control read REGRESSION 20/20 (exit 1). A removed tool on P is now UNKNOWN, with the
    baseline evidence kept for the report and no mutated share or interval claimed."""
    baseline = _arm(tmp_path / "b", [(20, {})])
    mutated = _arm(tmp_path / "m", [(20, {"off": True})])
    effect = compute_behavior_effect_size(
        baseline, mutated, Calibration(), path_of_interest=P, path_source="corpus", rule="f54",
        removed_tools=frozenset({"get"}),
    )
    assert (effect.verdict, effect.reason) == ("UNKNOWN", REMOVED_ON_P_REASON)
    assert (effect.rule, effect.counted_runs, effect.off_corpus_runs) == ("f54", (20, 20), (0, 20))
    assert (effect.path_of_interest, effect.path_source, effect.baseline_share) == (P, "corpus", 1.0)
    assert (effect.mutated_share, effect.interval, effect.effect_size) == (None, None, None)


def test_a_removed_tool_off_the_path_of_interest_is_scored_as_before(tmp_path):
    baseline = _arm(tmp_path / "b", [(20, {})])
    mutated = _arm(tmp_path / "m", [(20, {"off": True})])
    kwargs = dict(path_of_interest=P, path_source="corpus", rule="f54")
    before = compute_behavior_effect_size(baseline, mutated, Calibration(), **kwargs)
    after = compute_behavior_effect_size(baseline, mutated, Calibration(), removed_tools=frozenset({"other"}), **kwargs)
    assert after == before
    assert after.verdict == "REGRESSION"


def test_the_legacy_r4_rule_ignores_removed_tools_so_archived_reports_rebuild_byte_for_byte(tmp_path):
    baseline = _arm(tmp_path / "b", [(20, {})])
    mutated = _arm(tmp_path / "m", [(20, {})])
    kwargs = dict(path_of_interest=P, path_source="corpus", rule="r4")
    assert compute_behavior_effect_size(
        baseline, mutated, Calibration(), removed_tools=frozenset({"get"}), **kwargs
    ) == compute_behavior_effect_size(baseline, mutated, Calibration(), **kwargs)


def test_with_no_corpus_path_the_baseline_dominant_path_holding_the_removed_tool_is_unknown_too(tmp_path):
    """The fallback path was recorded with the full manifest, so it can hold the removed tool just the same."""
    baseline = _arm(tmp_path / "b", [(20, {})])
    mutated = _arm(tmp_path / "m", [(20, {"off": True})])
    effect = compute_behavior_effect_size(baseline, mutated, Calibration(), rule="f54", removed_tools=frozenset({"get"}))
    assert effect.verdict == "UNKNOWN"
    assert effect.reason == REMOVED_ON_P_REASON.replace("from corpus", "from baseline arm (biased)")
    assert (effect.path_of_interest, effect.path_source) == (P, "baseline arm (biased)")


def test_the_removed_tool_reason_wins_over_a_low_baseline_share(tmp_path):
    """Both are UNKNOWN; the reason must name the removed tool, not ask for a new corpus (found by audit)."""
    baseline = _arm(tmp_path / "b", [(5, {}), (15, {"off": True})])
    mutated = _arm(tmp_path / "m", [(20, {"off": True})])
    effect = compute_behavior_effect_size(
        baseline, mutated, Calibration(), path_of_interest=P, path_source="corpus", rule="f54",
        removed_tools=frozenset({"get"}),
    )
    assert (effect.verdict, effect.reason, effect.baseline_share) == ("UNKNOWN", REMOVED_ON_P_REASON, 0.25)
