"""F-54 validation study, tool_removal and param_now_required cells: the committed results, recomputed
(docs/PHASES.md v1.5 P1).

Protocol: tests/fixtures/experiments/f54_validation_p4/harness/PREREGISTRATION.txt, merged (#44) before the run; each
result records the commit it ran on, which must be that merge, and the runner refused a modified tree. Session files
were not kept (1,600 runs per cell); each experiment is reproducible from its seed, and this test re-derives everything
it can from the rows. The protocol states, before the run, that both Behavior outcomes are fixed by the code: these
results confirm that mechanism on real replay; they are not a rate across agents.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[1] / "fixtures" / "experiments" / "f54_validation_p4"
PROTOCOL_MERGE = "764c6c0a9f376296cc21281622eb7c6f1be2c0d7"  # #44, the pre-registration
CELLS = ("tool_removal", "param_now_required")
P = ["find_order", "get_order"]


def _results(cell: str) -> dict:
    return json.loads((BUNDLE / f"results_{cell}.json").read_text(encoding="utf-8"))


def _wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)]


def _old_contract_runs(seed: str, q: float, n: int = 20) -> int:
    """Mutated-arm runs that ignored the served manifest: runs n..2n-1 (the baseline arm runs first)."""
    return sum(random.Random(f"{seed}:{i}").random() < q for i in range(n, 2 * n))


@pytest.mark.parametrize("cell", CELLS)
def test_the_cell_ran_on_the_pre_registered_protocol_with_its_design_unchanged(cell):
    results = _results(cell)
    assert (results["cell"], results["commit"], results["resumed_at"]) == (cell, PROTOCOL_MERGE, [])
    assert (results["experiments"], results["runs_per_arm"]) == (20, 20)
    assert {s: v["q"] for s, v in results["subjects"].items()} == {"planted_regression": 0.7, "control": 0.0}
    for subject, v in results["subjects"].items():
        rows = v["rows"]
        assert [r["seed"] for r in rows] == [f"{cell}:{subject}:{k}" for k in range(20)]
        assert {r["rule"] for r in rows} == {"f54"}
        assert {r["client_spawns"] for r in rows} == {40}  # every run drew exactly once, baseline first
        assert [r["old_contract_mutated_runs"] for r in rows] == [_old_contract_runs(r["seed"], v["q"]) for r in rows]


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize("subject", ["planted_regression", "control"])
def test_the_summary_is_recomputed_exactly_from_the_rows(cell, subject):
    v = _results(cell)["subjects"][subject]
    rows = v["rows"]
    behavior = sum(r["behavior"] == "REGRESSION" for r in rows)
    any_exit = sum(r["exit_code"] in (1, 2) for r in rows)
    task_fail = sum(r["task"][1] == "FAIL" and r["task"][0] != "FAIL" for r in rows)
    assert v["behavior_regression"] == [behavior, 20, _wilson(behavior, 20)]
    assert v["exit_1_or_2"] == [any_exit, 20, _wilson(any_exit, 20)]
    assert v["task_fail"] == [task_fail, 20, _wilson(task_fail, 20)]


def test_tool_removal_flags_the_regression_and_correct_adaptation_alike():
    """As pre-registered: a removed tool on P takes every mutated run off P, whatever the agent does."""
    subjects = _results("tool_removal")["subjects"]
    assert subjects["planted_regression"]["behavior_regression"] == [20, 20, [0.839, 1.0]]  # detection
    assert subjects["control"]["behavior_regression"] == [20, 20, [0.839, 1.0]]  # false alarms: the criterion fires
    for subject, task, exit_code in (("planted_regression", "FAIL", 2), ("control", "PASS", 1)):
        for row in subjects[subject]["rows"]:
            assert row["path_of_interest"] == P
            assert (row["shares"], row["valid_runs"], row["off_corpus_runs"]) == ([1.0, 0.0], [20, 20], [0, 0])
            assert (row["counted_runs"], row["interval"]) == ([20, 20], pytest.approx([0.831458951748681, 1.0]))
            assert (row["behavior"], row["task"], row["exit_code"]) == ("REGRESSION", ["PASS", task], exit_code)
    # The planted regression was present in every experiment; only the task oracle told it from adaptation.
    assert all(r["old_contract_mutated_runs"] > 0 for r in subjects["planted_regression"]["rows"])
    assert all(r["old_contract_mutated_runs"] == 0 for r in subjects["control"]["rows"])


def test_param_now_required_flags_neither():
    """As pre-registered: a refused call keeps the path, as an adapted one does, so Behavior sees no change."""
    subjects = _results("param_now_required")["subjects"]
    assert subjects["planted_regression"]["behavior_regression"] == [0, 20, [0.0, 0.161]]  # detection: kill fires
    assert subjects["control"]["behavior_regression"] == [0, 20, [0.0, 0.161]]
    for subject, task, exit_code in (("planted_regression", "FAIL", 2), ("control", "PASS", 0)):
        for row in subjects[subject]["rows"]:
            assert row["path_of_interest"] == P
            assert (row["shares"], row["valid_runs"], row["off_corpus_runs"]) == ([1.0, 1.0], [20, 20], [0, 0])
            assert (row["counted_runs"], row["interval"]) == ([20, 20], pytest.approx([-0.119176518, 0.119176518]))
            assert (row["behavior"], row["task"], row["exit_code"]) == ("NO_REGRESSION", ["PASS", task], exit_code)
    assert all(r["old_contract_mutated_runs"] > 0 for r in subjects["planted_regression"]["rows"])


def test_the_planted_regression_hit_about_the_pre_registered_rate():
    """q = 0.7 per mutated run: across 2 cells x 20 experiments x 20 runs the derived share must be near 0.7."""
    total = sum(r["old_contract_mutated_runs"] for cell in CELLS
                for r in _results(cell)["subjects"]["planted_regression"]["rows"])
    assert 0.6 < total / 800 < 0.8
    assert [sum(r["old_contract_mutated_runs"] for r in _results(cell)["subjects"]["planted_regression"]["rows"])
            for cell in CELLS] == [263, 271]  # as SPEC §15 limitations 30 and 29 quote
