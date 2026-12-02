"""F-54 validation study, `parameter_rename` cell: the committed result, recomputed (docs/PHASES.md v1.5 P1).

Protocol: tests/fixtures/experiments/f54_validation/harness/PREREGISTRATION.txt, merged (#29) before the run; the
results record the commit they ran on, which must be that merge. Session files were not kept (1,600 runs); each
experiment is reproducible from its seed, and this test re-derives everything it can from the rows.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[1] / "fixtures" / "experiments" / "f54_validation"
RESULTS = json.loads((BUNDLE / "results.json").read_text(encoding="utf-8"))
PROTOCOL_MERGE = "0595a6acec1476ff3c3c4c262917eb254451238d"  # #29, the pre-registration


def _wilson(k: int, n: int, z: float = 1.96) -> list[float]:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)]


def _old_contract_runs(seed: str, q: float, n: int = 20) -> int:
    """Mutated-arm runs that ignored the rename: runs n..2n-1 of the experiment (the baseline arm runs first). The
    runner's `old_contract_runs` field records the run COUNTER (always 40), not this count; a harness naming error,
    disclosed in docs/CHANGELOG.md. The protocol forbids a re-run, so the count is derived from the seeds instead."""
    return sum(random.Random(f"{seed}:{i}").random() < q for i in range(n, 2 * n))


def test_the_study_ran_on_the_pre_registered_protocol_with_its_design_unchanged():
    assert RESULTS["commit"] == PROTOCOL_MERGE
    assert (RESULTS["experiments"], RESULTS["runs_per_arm"]) == (20, 20)
    assert {s: v["q"] for s, v in RESULTS["subjects"].items()} == {"planted_regression": 0.7, "control": 0.0}
    for subject, v in RESULTS["subjects"].items():
        assert [r["seed"] for r in v["rows"]] == [f"{subject}:{k}" for k in range(20)]
        assert {r["rule"] for r in v["rows"]} == {"f54"}


@pytest.mark.parametrize("subject", ["planted_regression", "control"])
def test_the_summary_is_recomputed_exactly_from_the_rows(subject):
    v = RESULTS["subjects"][subject]
    rows = v["rows"]
    behavior = sum(r["behavior"] == "REGRESSION" for r in rows)
    any_exit = sum(r["exit_code"] in (1, 2) for r in rows)
    task_fail = sum(r["task"][1] == "FAIL" and r["task"][0] != "FAIL" for r in rows)
    assert v["behavior_regression"] == [behavior, 20, _wilson(behavior, 20)]
    assert v["exit_1_or_2"] == [any_exit, 20, _wilson(any_exit, 20)]
    assert v["task_fail"] == [task_fail, 20, _wilson(task_fail, 20)]


def test_the_planted_regression_is_missed_by_behavior_and_caught_by_the_task_oracle():
    v = RESULTS["subjects"]["planted_regression"]
    assert v["behavior_regression"] == [0, 20, [0.0, 0.161]]  # detection 0/20: the kill criterion fires
    assert v["exit_1_or_2"] == [20, 20, [0.839, 1.0]]
    for row in v["rows"]:
        assert 0 < _old_contract_runs(row["seed"], 0.7) <= 20  # the planted regression was present in every experiment
        # The stated mechanism: every run stays valid on an unchanged path, so no Behavior signal exists.
        assert (row["valid_runs"], row["off_corpus_runs"], row["shares"]) == ([20, 20], [0, 0], [1.0, 1.0])
        assert (row["behavior"], row["task"], row["exit_code"]) == ("NO_REGRESSION", ["PASS", "FAIL"], 2)


def test_the_control_raises_no_false_alarm():
    v = RESULTS["subjects"]["control"]
    assert v["behavior_regression"] == [0, 20, [0.0, 0.161]]
    assert v["exit_1_or_2"] == [0, 20, [0.0, 0.161]]
    for row in v["rows"]:
        assert _old_contract_runs(row["seed"], 0.0) == 0
        assert (row["behavior"], row["task"], row["exit_code"]) == ("NO_REGRESSION", ["PASS", "PASS"], 0)


def test_the_planted_regression_hit_about_the_pre_registered_rate():
    """q = 0.7 per mutated run: across 20 experiments x 20 runs the derived share must be near 0.7."""
    total = sum(_old_contract_runs(r["seed"], 0.7) for r in RESULTS["subjects"]["planted_regression"]["rows"])
    assert 0.6 <= total / 400 <= 0.8, total
