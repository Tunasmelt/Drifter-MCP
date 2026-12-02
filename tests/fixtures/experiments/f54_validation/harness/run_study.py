"""Runs the F-54 validation study exactly as PREREGISTRATION.txt fixes it, and writes results.json beside the
harness directory. Usage (from the repository root):  uv run python tests/fixtures/experiments/f54_validation/harness/run_study.py

Session files are not kept (1,600 runs); every experiment is reproducible from its seed. Each experiment records its
Behavior verdict and evidence, the Task verdicts, the exit code `drifter run` would return, and the rule used.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
sys.path.insert(0, str(ROOT / "tests" / "cli"))

from test_release_gate_e1 import SERVER, _authored_fixture, _record_live_corpus  # noqa: E402

from mcp_drifter.cli.report_format import compute_exit_code  # noqa: E402
from mcp_drifter.cli.run import run_mutation_comparison  # noqa: E402
from mcp_drifter.evaluate.assertions import TaskAssertions  # noqa: E402

SUBJECTS = {"planted_regression": 0.7, "control": 0.0}
EXPERIMENTS = 20
RUNS_PER_ARM = 20
CLIENT = str(HERE / "study_client.py")


def wilson(successes: int, n: int, z: float = 1.96) -> list[float]:
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def run_experiment(subject: str, q: float, index: int, work: Path) -> dict:
    import os

    seed = f"{subject}:{index}"
    os.environ.update(STUDY_Q=str(q), STUDY_SEED=seed, STUDY_COUNTER=str(work / "counter"))
    result = run_mutation_comparison(
        task_id=f"{subject}_{index}",
        prompt="What is acme's latest order total?",
        fixture=work.parent / "corpus",
        response_fixture=work.parent / "responses.yaml",
        server_name=SERVER,
        agent_command=[sys.executable, CLIENT],
        agent_mode="http",
        operator="parameter_rename",
        session_dir=work / "runs",
        raw_dir=work / "raw",
        repeats=RUNS_PER_ARM,
        adaptive=False,
        timeout_s=60.0,
        assertions=TaskAssertions(calls=("find_order", "get_order"), answer_matches=r"\btotal: 1240 dollars\b"),
    )
    e = result.effect
    return {
        "seed": seed,
        "behavior": e.verdict,
        "rule": e.rule,
        "shares": [e.baseline_share, e.mutated_share],
        "interval": list(e.interval) if e.interval else None,
        "counted_runs": list(e.counted_runs) if e.counted_runs else None,
        "off_corpus_runs": list(e.off_corpus_runs) if e.off_corpus_runs else None,
        "valid_runs": [result.baseline.valid_runs, result.mutated.valid_runs],
        "task": [result.baseline_task.verdict, result.mutated_task.verdict],
        "exit_code": compute_exit_code(result),
        "old_contract_runs": int((work / "counter").read_text(encoding="utf-8")) if (work / "counter").exists() else None,
    }


def main() -> None:
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    results: dict = {"commit": commit, "experiments": EXPERIMENTS, "runs_per_arm": RUNS_PER_ARM, "subjects": {}}
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        _record_live_corpus(base / "corpus", base / "corpus_raw")
        _authored_fixture(base / "responses.yaml")
        for subject, q in SUBJECTS.items():
            rows = []
            for index in range(EXPERIMENTS):
                work = base / f"{subject}_{index}"
                work.mkdir()
                rows.append(run_experiment(subject, q, index, work))
                print(subject, index, rows[-1]["behavior"], rows[-1]["task"], rows[-1]["exit_code"], flush=True)
            behavior = sum(r["behavior"] == "REGRESSION" for r in rows)
            any_exit = sum(r["exit_code"] in (1, 2) for r in rows)
            task_fail = sum(r["task"][1] == "FAIL" and r["task"][0] != "FAIL" for r in rows)
            results["subjects"][subject] = {
                "q": q,
                "behavior_regression": [behavior, EXPERIMENTS, wilson(behavior, EXPERIMENTS)],
                "exit_1_or_2": [any_exit, EXPERIMENTS, wilson(any_exit, EXPERIMENTS)],
                "task_fail": [task_fail, EXPERIMENTS, wilson(task_fail, EXPERIMENTS)],
                "rows": rows,
            }
    (HERE.parent / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
