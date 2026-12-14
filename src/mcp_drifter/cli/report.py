"""`drifter report` (F-36's own second half), docs/SPEC.md §12/§13.

`drifter score` (`cli/score.py`) already meets F-36's literal "Done when" bar
(Gate 2's exit test: re-score a corpus with zero new execution) by aggregating
a whole runs directory as one undifferentiated group. What it does NOT do —
and what this module is for — is render docs/SPEC.md §13's actual report format
(BEHAVIOR/TASK/SAFETY, the exact shape `drifter run` prints right after a real
comparison) from a comparison that already happened, without re-running
anything. `cli/run.py`'s `render_run_result` already exists and is reused
directly, not reimplemented — this module's only job is reconstructing a
`RunResult` purely from what `run_mutation_comparison` already wrote to disk.

Zero execution, structurally, matching `cli/score.py`'s own established
standard — and genuinely, not just by this file's own direct imports:
`RunResult`/`render_run_result` live in `cli/report_format.py`, a small,
deliberately execution-free module split out of `cli/run.py` specifically so
this file never has to import `cli.run` itself (which transitively pulls in
`cli.subprocess_adapter`'s real subprocess-spawning code merely by being
imported, even though this module would never call any of it — importing it
"just for the dataclass" would have quietly broken the zero-execution
guarantee). This file imports only `cli.config`/`cli.report_format`/
`cli.stats`/`evaluate.baseline`/`evaluate.effect_size`/`policy.safety`/
`record.calibration` — none of which import `cli.subprocess_adapter`,
`replay.replay_proxy`, or any MCP client/server package, checked directly,
not assumed transitively clean. `test_report.py` asserts this by inspecting
the module's actual imports, matching `test_score.py`'s own precedent.

The operator and `RunResult.mutation_log` come from `mutations.jsonl`, the
F-18 audit `run_mutation_comparison` writes before the mutated arm runs. This
module originally predated that audit and always rendered the operator as
unknown with no log, which broke the release gate's "rebuilding the report
must reproduce the original results exactly". A run directory with no audit
(pre-F-18) still renders that way: nothing else on disk says which mutation
produced its sessions.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path
from typing import TextIO

from mcp_drifter.cli.config import (
    ConfigError,
    DrifterConfig,
    PolicyConfig,
    assertions_for,
    effective_policy,
    find_task,
    load_config,
    load_project_calibration,
)
from mcp_drifter.cli.report_format import (
    BEHAVIOR_PATH_FILE,
    BEHAVIOR_RULE_FILE,
    RunResult,
    budget_exceeded_from_excluded_runs,
    render_run_result,
)
from mcp_drifter.cli.experiment import assertions_from_settings, load_experiment_settings, resolve_experiment_dir
from mcp_drifter.cli.stats import resolve_runs_dir
from mcp_drifter.evaluate.assertions import TaskAssertions, evaluate_task
from mcp_drifter.evaluate.baseline import aggregate_baseline_runs
from mcp_drifter.evaluate.effect_size import BehaviorRule, compute_behavior_effect_size
from mcp_drifter.mutate.audit import read_mutation_audit
from mcp_drifter.mutate.description_update import MutationLogEntry
from mcp_drifter.mutate.tool_removal import removed_tools_from_log
from mcp_drifter.mutate.tool_rename import tool_aliases_from_log
from mcp_drifter.policy.safety import evaluate_safety_across_arms
from mcp_drifter.record.calibration import Calibration

_OPERATOR_UNKNOWN = "(unknown — reconstructed from stored sessions, not re-verified)"


def _mutation_from_audit(audit_path: Path) -> tuple[str, list[MutationLogEntry]]:
    """The operator and mutation log, from the F-18 audit `drifter run` writes
    before the mutated arm. Without it (a run directory predating F-18, or one
    whose audit was removed) nothing on disk says which mutation produced the
    sessions, so the operator stays explicitly unknown and the log empty. A
    log whose entries disagree about the operator is reported as unknown too,
    rather than picking one."""
    if not audit_path.exists():
        return _OPERATOR_UNKNOWN, []
    records = read_mutation_audit(audit_path)
    entries = [
        MutationLogEntry(
            tool_name=r.tool_name, operator=r.operator, before=r.before, after=r.after,
            inverse=r.inverse, seed=r.seed, injection_flagged=r.injection_flagged,
        )
        for r in records
    ]
    operators = {r.operator for r in records}
    return (operators.pop() if len(operators) == 1 else _OPERATOR_UNKNOWN), entries


def build_report_result(
    task_id: str,
    runs_dir: Path,
    policy: PolicyConfig | None = None,
    calibration: Calibration | None = None,
    assertions: TaskAssertions | None = None,
    experiment: str | None = None,
    *,
    config_path: Path | None = None,
) -> RunResult:
    """The pure reconstruction core — given a `runs_dir` matching
    `cli/run.py`'s own `session_dir = runs_dir / "run" / task_id` layout
    (with `baseline/`/`mutated/` subdirectories of session JSONL, exactly
    what `run_mutation_comparison` already writes), rebuilds the same
    `RunResult` shape `drifter run` produced live, purely from disk.

    Raises `ConfigError` if `task_id` was never run at all (the directory
    doesn't exist) — an actionable message, not a bare "0 sessions found"
    that could be confused with "ran, but nothing valid came of it."
    """
    # docs/PHASES.md R2: the named experiment, else the latest, else a pre-R2
    # directory. Settings persisted with the experiment take precedence over
    # anything passed in: a report must rebuild what was run, not re-evaluate it
    # under today's config.
    session_dir = resolve_experiment_dir(runs_dir, task_id, experiment)
    settings = load_experiment_settings(session_dir)
    experiment_id = None
    if settings is not None:
        experiment_id = settings["experiment_id"]
        policy = PolicyConfig.model_validate(settings["policy"])
        calibration = Calibration.model_validate(settings["calibration"])
        assertions = assertions_from_settings(settings["assertions"])

    calibration = calibration or load_project_calibration(config_path)
    policy = policy or PolicyConfig()

    baseline_dir = session_dir / "baseline"
    mutated_dir = session_dir / "mutated"
    baseline_paths = sorted(baseline_dir.glob("*.jsonl")) if baseline_dir.exists() else []
    mutated_paths = sorted(mutated_dir.glob("*.jsonl")) if mutated_dir.exists() else []

    baseline_result = aggregate_baseline_runs(task_id, baseline_paths, calibration=calibration)
    # F-61: a tool_rename's {new: old}, from the audit, so the rebuilt mutated paths and assertions are read in the
    # original names exactly as the run read them.
    operator, mutation_log = _mutation_from_audit(session_dir / "mutations.jsonl")
    tool_aliases = tool_aliases_from_log(mutation_log) or None
    mutated_result = aggregate_baseline_runs(
        f"{task_id}__mutated", mutated_paths, calibration=calibration, tool_aliases=tool_aliases
    )
    # docs/PHASES.md R4: the path of interest `drifter run` chose from the corpus.
    # A run directory without it (older runs) falls back to the baseline arm's
    # dominant path, which the report labels as biased.
    behavior_path = session_dir / BEHAVIOR_PATH_FILE
    path_of_interest = path_source = None
    if behavior_path.exists():
        stored = json.loads(behavior_path.read_text(encoding="utf-8"))
        path_of_interest, path_source = tuple(stored["path"]), stored.get("source")
    # F-54: rebuild with the rule the experiment was scored with; one made before F-54 has no record and was
    # scored with "r4" (R4 plus the F-51 guard), so it rebuilds byte for byte.
    rule_path = session_dir / BEHAVIOR_RULE_FILE
    # Only a MISSING record means legacy: a record that is there but unreadable must not quietly rescore with "r4".
    recorded: object = "r4"
    if rule_path.exists():
        try:
            stored = json.loads(rule_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            raise ConfigError(f"{rule_path} is not a readable Behavior rule record ({type(exc).__name__})") from None
        recorded = stored.get("rule") if isinstance(stored, dict) else None
    if recorded == "r4":
        rule: BehaviorRule = "r4"
    elif recorded == "f54":
        rule = "f54"
    else:
        raise ConfigError(f"{rule_path} names Behavior rule {recorded!r}, which this version of drifter does not know")
    effect = compute_behavior_effect_size(
        baseline_result, mutated_result, calibration=calibration,
        path_of_interest=path_of_interest, path_source=path_source, rule=rule,
        removed_tools=removed_tools_from_log(mutation_log),
    )
    safety = evaluate_safety_across_arms(
        session_dir, policy.destructive, policy.confirmation_required, policy.max_risk, policy.allow,
        tool_aliases=tool_aliases,
    )

    # F-24: unlike `mutation_log`, task assertions ARE reconstructable from
    # disk -- they are evaluated against the recorded trajectories
    # themselves, which is exactly what this function already has. So a
    # re-rendered report carries a real Task verdict, not a degraded one,
    # provided the caller supplies the same assertions the run used.
    effective_assertions = assertions or TaskAssertions()
    result = RunResult(
        task_id=task_id,
        experiment_id=experiment_id,
        operator=operator,
        baseline=baseline_result,
        mutated=mutated_result,
        effect=effect,
        mutation_log=mutation_log,
        safety=safety,
        baseline_task=evaluate_task(baseline_result.valid_session_paths, effective_assertions),
        mutated_task=evaluate_task(
            mutated_result.valid_session_paths, effective_assertions,
            excluded_session_paths=tuple(r.path for r in mutated_result.excluded_runs if r.path is not None),
            tool_aliases=tool_aliases,
        ),
    )
    # `budget_exceeded` can't be read off the tracker (there isn't one here,
    # only recorded sessions) — reconstructed from `ExcludedRun.reason` text
    # instead. See `budget_exceeded_from_excluded_runs`'s own docstring for
    # the real limitation this carries.
    return dataclasses.replace(result, budget_exceeded=budget_exceeded_from_excluded_runs(result))


def run_report(
    config_path: Path | None = None,
    runs_dir: Path | None = None,
    task_id: str = "task",
    output_stream: TextIO = sys.stdout,
    experiment: str | None = None,
) -> RunResult:
    """Returns the reconstructed `RunResult` — `cli/app.py` uses it to
    compute docs/SPEC.md §12's verdict-specific exit code via
    `cli.report_format.compute_exit_code`."""
    config: DrifterConfig | None = None
    if runs_dir is None:
        config = load_config(config_path)
        runs_dir = resolve_runs_dir(config, config_path)
    # F-56: the run's policy is the project policy plus the task's `allowed:`; a directory with persisted settings
    # uses those instead (`build_report_result`).
    policy = effective_policy(config.policy, find_task(config.tasks, task_id)) if config is not None else None
    assertions = assertions_for(config.tasks, task_id) if config is not None else TaskAssertions()

    result = build_report_result(
        task_id, runs_dir, policy=policy, assertions=assertions, experiment=experiment, config_path=config_path
    )
    output_stream.write(render_run_result(result))
    return result
