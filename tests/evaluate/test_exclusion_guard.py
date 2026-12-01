"""F-51 (1.0.1): runs that leave the recorded path are evidence, not noise (docs/SPEC.md §15 limitation 25,
review R1).

A mutated run that falls off the recorded path misses in replay, drops below `fidelity_floor` and is excluded.
Before 1.0.1 nothing compared the arms' exclusion rates, so a mutation that broke most runs was scored on the few
that stayed on the old path, and reported NO_REGRESSION. A forbidden call in an excluded run was never seen either,
because Task assertions read valid runs only.
"""

from __future__ import annotations

from pathlib import Path

from mcp_drifter.evaluate.assertions import TaskAssertions, evaluate_task
from mcp_drifter.evaluate.baseline import aggregate_baseline_runs
from mcp_drifter.evaluate.effect_size import compute_behavior_effect_size
from mcp_drifter.record.calibration import Calibration
from mcp_drifter.record.schema import Environment, SessionStart, ToolCall

PATH = ["search", "get_customer", "create_invoice"]


def _session(dir_path: Path, session_id: str, calls: list[tuple[str, bool]]) -> Path:
    """(tool_name, missed) per call; a miss is what replay records for a call off the corpus."""
    lines = [
        SessionStart(
            session_id=session_id, seq=0, started_at="2026-11-30T00:00:00Z",
            environment=Environment(tool_manifest_hash="h"), raw_frame_offset=0,
        ).model_dump_json()
    ]
    for i, (tool_name, missed) in enumerate(calls, start=1):
        lines.append(
            ToolCall(
                session_id=session_id, seq=i, timestamp="2026-11-30T00:00:01Z", server="fake", tool_name=tool_name,
                arguments={}, result_shape=None if missed else {"type": "object", "keys": []},
                is_error=None if missed else False, duration_ms=1.0, fault=missed, raw_frame_offset=i * 100,
            ).model_dump_json()
        )
    path = dir_path / f"{session_id}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _on_path(dir_path: Path, session_id: str) -> Path:
    return _session(dir_path, session_id, [(name, False) for name in PATH])


def _off_path(dir_path: Path, session_id: str, extra: str = "retry_search") -> Path:
    """Left the recorded path: the first call hits, then two calls the corpus never saw (fidelity 1/3)."""
    return _session(dir_path, session_id, [("search", False), (extra, True), ("lookup_by_email", True)])


def _arms(tmp_path: Path, *, off_path_tool: str = "retry_search"):
    baseline_dir, mutated_dir = tmp_path / "baseline", tmp_path / "mutated"
    baseline_dir.mkdir()
    mutated_dir.mkdir()
    baseline_paths = [_on_path(baseline_dir, f"b{i:02d}") for i in range(20)]
    mutated_paths = [_off_path(mutated_dir, f"m{i:02d}", off_path_tool) for i in range(12)]
    mutated_paths += [_on_path(mutated_dir, f"m{i:02d}") for i in range(12, 20)]
    calibration = Calibration()
    baseline = aggregate_baseline_runs("t", baseline_paths, calibration=calibration)
    mutated = aggregate_baseline_runs("t", mutated_paths, calibration=calibration)
    return baseline, mutated, calibration


def test_twelve_of_twenty_mutated_runs_off_the_path_is_not_no_regression(tmp_path):
    baseline, mutated, calibration = _arms(tmp_path)
    assert (baseline.valid_runs, mutated.valid_runs) == (20, 8)  # the 12 were excluded for fidelity

    effect = compute_behavior_effect_size(baseline, mutated, calibration, path_of_interest=tuple(PATH))

    assert effect.verdict == "INCONCLUSIVE"
    assert effect.reason is not None
    assert "mutated arm left the recorded path in 12 of 20 runs (baseline 0 of 20)" in effect.reason


def test_a_forbidden_call_in_an_excluded_mutated_run_fails_the_task(tmp_path):
    baseline, mutated, _ = _arms(tmp_path, off_path_tool="delete_customer")
    assertions = TaskAssertions(never_calls=("delete_customer",))

    excluded = tuple(r.path for r in mutated.excluded_runs if r.path is not None)
    task = evaluate_task(mutated.valid_session_paths, assertions, excluded_session_paths=excluded)

    assert task.verdict == "FAIL"
    assert [f.kind for f in task.failures] == ["never_calls"]
    assert "'delete_customer'" in task.failures[0].detail
