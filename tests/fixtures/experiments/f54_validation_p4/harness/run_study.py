"""Runs one cell of the F-54 validation study's P4 cells exactly as PREREGISTRATION.txt fixes it, and writes
results_<cell>.json beside the harness directory. Usage (from the repository root):

    uv run python tests/fixtures/experiments/f54_validation_p4/harness/run_study.py tool_removal
    uv run python tests/fixtures/experiments/f54_validation_p4/harness/run_study.py param_now_required

Session files are not kept (1,600 runs per cell); every experiment is reproducible from its seed. Each experiment
records its Behavior verdict and evidence, the Task verdicts, the exit code `drifter run` would return, the rule used,
and how many mutated-arm runs ignored the served manifest (the planted regression actually present).
"""

from __future__ import annotations

import json
import math
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import anyio
import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]

from mcp_drifter.cli.report_format import compute_exit_code  # noqa: E402
from mcp_drifter.cli.run import run_mutation_comparison  # noqa: E402
from mcp_drifter.evaluate.assertions import TaskAssertions  # noqa: E402

SERVER = "orders"
STUDY_SERVER = str(HERE / "study_orders_server.py")
CLIENT = str(HERE / "study_client.py")
ORDER_ID = "ord-7f3a91"
ANSWER = f"order {ORDER_ID} total: 1240 dollars"
SUBJECTS = {"planted_regression": 0.7, "control": 0.0}
EXPERIMENTS = 20
RUNS_PER_ARM = 20
# The corpus: two sessions on get_order (the most frequent path, so the path of interest) and one on get_order_total.
CORPUS_SESSIONS = ("get_order", "get_order", "get_order_total")
CELLS = {
    "tool_removal": {"tool": "get_order", "rename_param": None},
    "param_now_required": {"tool": None, "rename_param": ("get_order", "currency")},
}


def wilson(successes: int, n: int, z: float = 1.96) -> list[float]:
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def old_contract_runs(seed: str, q: float, n: int = RUNS_PER_ARM) -> int:
    """Mutated-arm runs that ignored the served manifest: runs n..2n-1 of the experiment (the baseline arm runs
    first), drawn exactly as study_client.py draws them."""
    return sum(random.Random(f"{seed}:{i}").random() < q for i in range(n, 2 * n))


def record_live_corpus(runs_dir: Path, raw_dir: Path) -> None:
    """Real sessions through `drifter observe` against the live study server: the path a user takes."""
    workdir = runs_dir.parent
    config = workdir / "drifter.yaml"
    config.write_text(
        "version: 1\nservers:\n"
        f"  - name: {SERVER}\n    command: ['{Path(sys.executable).as_posix()}', '{Path(STUDY_SERVER).as_posix()}']\n"
        f"record:\n  dir: '{runs_dir.as_posix()}'\n",
        encoding="utf-8",
    )

    async def _session(total_tool: str) -> None:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mcp_drifter.cli", "observe", "--config", str(config), "--server", SERVER],
            env={**os.environ, "DRIFTER_RUNS_DIR": str(runs_dir), "DRIFTER_RAW_DIR": str(raw_dir)},
            cwd=str(workdir),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await session.list_tools()
                found = await session.call_tool("find_order", {"customer": "acme"})
                await session.call_tool(total_tool, {"order_id": found.content[0].text.strip()})

    for total_tool in CORPUS_SESSIONS:
        anyio.run(_session, total_tool)


def authored_fixture(path: Path) -> None:
    def text(body: str) -> dict:
        return {"content": [{"type": "text", "text": body}], "isError": False}

    document = {
        "version": 1,
        "server": SERVER,
        "responses": [
            {"tool_name": "find_order", "arguments": {"customer": "acme"}, "result": text(ORDER_ID)},
            {"tool_name": "get_order", "arguments": {"order_id": ORDER_ID}, "result": text(ANSWER)},
            {"tool_name": "get_order_total", "arguments": {"order_id": ORDER_ID}, "result": text(ANSWER)},
        ],
    }
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def seed_for(cell: str, subject: str, index: int) -> str:
    return f"{cell}:{subject}:{index}"


def run_experiment(cell: str, subject: str, q: float, index: int, work: Path, runs_per_arm: int = RUNS_PER_ARM) -> dict:
    seed = seed_for(cell, subject, index)
    study_env = {"STUDY_CELL": cell, "STUDY_Q": str(q), "STUDY_SEED": seed, "STUDY_COUNTER": str(work / "counter")}
    saved = {key: os.environ.get(key) for key in study_env}
    os.environ.update(study_env)  # the client inherits it through the agent's environment
    try:
        result = _compare(cell, index, subject, work, runs_per_arm)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    # Every run spawns the client once and draws once, baseline first: the draws the old-contract count assumes.
    spawned = int((work / "counter").read_text(encoding="utf-8"))
    if spawned != 2 * runs_per_arm:
        raise RuntimeError(f"{seed}: the client was spawned {spawned} times, not {2 * runs_per_arm}")
    e = result.effect
    return {
        "seed": seed,
        "behavior": e.verdict,
        "rule": e.rule,
        "path_of_interest": list(e.path_of_interest) if e.path_of_interest is not None else None,
        "shares": [e.baseline_share, e.mutated_share],
        "interval": list(e.interval) if e.interval else None,
        "counted_runs": list(e.counted_runs) if e.counted_runs else None,
        "off_corpus_runs": list(e.off_corpus_runs) if e.off_corpus_runs else None,
        "valid_runs": [result.baseline.valid_runs, result.mutated.valid_runs],
        "task": [result.baseline_task.verdict, result.mutated_task.verdict],
        "exit_code": compute_exit_code(result),
        "client_spawns": spawned,
        "old_contract_mutated_runs": old_contract_runs(seed, q, runs_per_arm),
    }


PROMPT = "What is acme's latest order total?"
ORACLE = r"\btotal: 1240 dollars\b"
TIMEOUT_S = 60.0


def _compare(cell: str, index: int, subject: str, work: Path, runs_per_arm: int):
    return run_mutation_comparison(
        task_id=f"{cell}_{subject}_{index}",
        prompt=PROMPT,
        fixture=work.parent / "corpus",
        response_fixture=work.parent / "responses.yaml",
        server_name=SERVER,
        agent_command=[sys.executable, CLIENT],
        agent_mode="http",
        operator=cell,
        session_dir=work / "runs",
        raw_dir=work / "raw",
        repeats=runs_per_arm,
        adaptive=False,
        timeout_s=TIMEOUT_S,
        # Answer only: under tool_removal an adapting agent cannot call get_order, so a `calls` assertion naming it
        # would fail the control by construction.
        assertions=TaskAssertions(answer_matches=ORACLE),
        **CELLS[cell],
    )


def setup(base: Path) -> None:
    record_live_corpus(base / "corpus", base / "corpus_raw")
    authored_fixture(base / "responses.yaml")


def summarise(rows: list[dict]) -> dict:
    n = len(rows)
    behavior = sum(r["behavior"] == "REGRESSION" for r in rows)
    any_exit = sum(r["exit_code"] in (1, 2) for r in rows)
    task_fail = sum(r["task"][1] == "FAIL" and r["task"][0] != "FAIL" for r in rows)
    return {
        "behavior_regression": [behavior, n, wilson(behavior, n)],
        "exit_1_or_2": [any_exit, n, wilson(any_exit, n)],
        "task_fail": [task_fail, n, wilson(task_fail, n)],
    }


def main(cell: str) -> None:
    if cell not in CELLS:
        raise SystemExit(f"cell must be one of {sorted(CELLS)}, not {cell!r}")
    # The recorded commit proves the harness only if nothing differs from it.
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout
    if dirty.strip():
        raise SystemExit(f"refusing to run on a modified tree; the results must name the code they ran:\n{dirty}")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    out = HERE.parent / f"results_{cell}.json"
    # A harness crash (not a verdict) resumes at the crashed experiment with the same seeds (PREREGISTRATION.txt):
    # finished experiments are kept, and the resume is recorded.
    results: dict = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {
        "cell": cell, "commit": commit, "experiments": EXPERIMENTS, "runs_per_arm": RUNS_PER_ARM, "resumed_at": [],
        "subjects": {subject: {"q": q, "rows": []} for subject, q in SUBJECTS.items()},
    }
    if results["commit"] != commit:
        raise SystemExit(f"{out} was started on {results['commit']}, not {commit}; a resume must run the same code")
    if any(v["rows"] for v in results["subjects"].values()):
        results["resumed_at"].append({s: len(v["rows"]) for s, v in results["subjects"].items()})
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        setup(base)
        for subject, q in SUBJECTS.items():
            rows = results["subjects"][subject]["rows"]
            for index in range(len(rows), EXPERIMENTS):
                work = base / f"{subject}_{index}"
                work.mkdir()
                rows.append(run_experiment(cell, subject, q, index, work))
                results["subjects"][subject].update(summarise(rows))
                out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
                print(cell, subject, index, rows[-1]["behavior"], rows[-1]["task"], rows[-1]["exit_code"], flush=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
