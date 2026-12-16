"""`drifter run` (F-35), docs/SPEC.md §12/§13.

Orchestrates the pieces this gate and Gate 2 built into one command:
baseline (`evaluate.baseline.run_baseline` via
`cli.subprocess_adapter.make_run_once`), one mutation operator
(`mutate.description_update`/`mutate.tool_addition`), the replay-
serving proxy, and behavior comparison (`evaluate.effect_size`).

Scope, deliberately minimal — this is Gate 3's actual exit test (one
real fragility found in the real dogfood agent), not the polished v1
command surface: no `--budget`/`--dry-run`, no adaptive repeat
scheduling (F-27), no docs/SPEC.md §13's full calibration-footnote
reporting — only what's needed to run a baseline, apply one operator,
run the mutated arm, and report Behavior-axis
NO_REGRESSION/INCONCLUSIVE/REGRESSION/UNKNOWN. Task axis reports UNKNOWN
unconditionally (no assertion engine exists — F-24 depends on F-30, task
definitions, which isn't scheduled until later; see this prompt's own
STOP-AND-CHECK) — that's the correct, honest default per the
non-negotiable "verdict defaults to UNKNOWN" invariant, not a stub
standing in for something unbuilt.

Safety axis (F-25/F-26, docs/CHANGELOG.md) IS wired, added once both existed:
`policy.safety.evaluate_safety_across_arms` evaluates every recorded session
from both arms (not just "valid" ones — Safety has no fidelity gate,
docs/SPEC.md §8's own text: "evaluated on every run regardless of
configuration") against `config.policy`'s destructive-override/confirmation-
required lists. Lives in `policy/safety.py`, not here — `cli/report.py`
(F-36) needs the identical from-disk logic and `policy/` sits below `cli/`
in this project's module order, so the shared piece has to live on the
`policy/` side.

STOP-AND-CHECK findings, load-bearing for this module's design (not
re-derived here — see the session record for the full investigation):
no `Task` type exists anywhere in this codebase, and docs/SPEC.md §11's
`tasks: [...]` was never expanded into a real schema. Rather than
inventing a `tasks:` YAML block / mining-and-approval workflow (F-30's
job, not this prompt's), a task here is exactly two CLI-level values:
`--task-id` and `--prompt` — matching precisely what
`evaluate.baseline.run_baseline` already accepts (a bare `task_id: str`
label) and what `{task.prompt}` templating needs, nothing richer.

Also per that STOP-AND-CHECK: docs/PHASES.md states "Gate 3 stays in replay
mode throughout" — this command never spawns or connects to a live
server. It builds a `ReplayStore`/manifest from ALREADY-RECORDED
sessions (`--fixture`), and spawns only the real agent under test (via
`cli.subprocess_adapter`) against the replay-serving proxy, for both
the baseline and mutated arms. The corpus this reads must already
exist (from a prior `drifter observe` run, or the golden fixture) —
this command does not record one.

`--fixture` takes a whole corpus as of DEC-027(b) (docs/CHANGELOG.md):
any number of session files, directories of them, or a mix, all indexed
into one store. That is limitation 16's only honest lever — coverage,
not looser matching — though explicitly not a claim that it closes it;
see `replay/corpus.py` and docs/SPEC.md §7's own cross-reference.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from mcp_drifter.cli.agent_adapters import (
    INSTALL_HINTS,
    PROXY_URL_TOKEN,
    AdapterError,
    adapter_command,
    adapter_workspace_files,
)
from mcp_drifter.cli.config import ConfigError, PolicyConfig, effective_policy, find_task, load_config, load_project_calibration
from mcp_drifter.cli.report_format import RunResult, render_run_result
from mcp_drifter.cli.stats import resolve_runs_dir
from mcp_drifter.cli.subprocess_adapter import make_run_once
from mcp_drifter.evaluate.assertions import TaskAssertions, evaluate_task
from mcp_drifter.evaluate.baseline import run_baseline
from mcp_drifter.evaluate.scheduling import run_mutated_adaptively
from mcp_drifter.evaluate.effect_size import (
    PATH_SOURCE_CORPUS,
    compute_behavior_effect_size,
    path_of_interest_from_sessions,
)
from mcp_drifter.cli.experiment import new_experiment_id, write_experiment_settings
from mcp_drifter.cli.report_format import BEHAVIOR_PATH_FILE, BEHAVIOR_RULE_FILE
from mcp_drifter.replay.corpus_facts import build_corpus_facts
from mcp_drifter.replay.authored_responses import AuthoredResponseError, load_authored_responses
from mcp_drifter.replay.recorded_payloads import RecordedPayloads, load_recorded_payloads, with_recorded_payloads
from mcp_drifter.mutate.audit import write_mutation_audit
from mcp_drifter.mutate.audit import manifest_changed
from mcp_drifter.mutate.description_update import mutate_tool_manifest
from mcp_drifter.mutate.param_now_required import ParamNowRequiredError, make_param_required
from mcp_drifter.mutate.tool_removal import ToolRemovalError, remove_tool, removed_tools_from_log
from mcp_drifter.mutate.type_or_enum_change import TypeOrEnumChangeError, change_bites, change_type_or_enum
from mcp_drifter.mutate.tool_rename import ToolRenameError, rename_tool, tool_aliases_from_log
from mcp_drifter.mutate.parameter_rename import (
    ParameterRenameError,
    check_rename_target,
    inverse_map_from_log,
    rename_tool_parameters,
)
from mcp_drifter.mutate.tool_addition import add_tool
from mcp_drifter.policy.blast_radius import compute_blast_radius, render_blast_radius
from mcp_drifter.policy.budget import BudgetTracker, budget_limited
from mcp_drifter.policy.safety import evaluate_safety_across_arms
from mcp_drifter.record.calibration import Calibration, load_calibration
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall, ToolDescriptor
from mcp_drifter.replay.corpus import load_corpus, render_corpus_summary
from mcp_drifter.replay.coverage import estimate_coverage, render_coverage
from mcp_drifter.replay.replay_store import ReplayStore

OPERATORS = (
    "description_update", "tool_addition", "parameter_rename", "tool_removal", "tool_rename", "param_now_required",
    "type_or_enum_change",
)

DEFAULT_TIMEOUT_S = 60.0



# F-64 (DEC-035): said before anything runs, every time the flag is on.
RECORDED_PAYLOADS_WARNING = (
    "warning: --replay-recorded-payloads serves the agent the response payloads recorded in this corpus's .frames "
    "files. They were redacted when recorded and are redacted again now, but may still hold data you would not "
    "share: keep this run, its experiment directory and its recordings local\n"
)
# F-49: deprecated for one minor release before removal; F-64 replaces it.
DISCOVERED_VALUES_DEPRECATION = (
    "warning: --replay-discovered-values (corpus facts) is deprecated and will be removed in the next minor release; "
    "use --replay-recorded-payloads, which serves the recorded responses themselves\n"
)


def render_recorded_payloads(payloads: RecordedPayloads) -> str:
    """How much of the corpus can be served with its recorded payload; the rest falls back to shape-only content."""
    line = f"recorded payloads: {payloads.served} of {payloads.calls} recorded call(s) can be served with their content"
    gaps = [
        f"{n} {why}" for n, why in (
            (payloads.missing_frames, "have no .frames file"), (payloads.unusable, "have a frame that does not match"),
            (payloads.binary, "hold binary content"),
        ) if n
    ]
    return line + (f" ({'; '.join(gaps)}: served shape-only)" if gaps else "") + "\n"


def render_recorded_payloads_hint(baseline_low: int, mutated_low: int, payloads: RecordedPayloads) -> str:
    """Said after a run WITHOUT --replay-recorded-payloads when runs fell below the fidelity floor and the corpus's
    .frames files could have served real responses. Found by the v1.5 P3 exit run: the same task was UNKNOWN without
    the flag (every baseline run below the floor, limitation 17) and PASS with it, and nothing in the report said so.
    Empty when either half is missing: the flag cannot help a run that stayed on path, or a corpus with no frames."""
    if not (baseline_low or mutated_low) or not payloads.served:
        return ""
    arms = " and ".join(f"{n} {arm}" for n, arm in ((baseline_low, "baseline"), (mutated_low, "mutated")) if n)
    return (
        f"hint: {arms} run(s) fell below the fidelity floor, and .frames files beside this corpus hold the recorded "
        f"responses for {payloads.served} of {payloads.calls} call(s). --replay-recorded-payloads serves them, so an "
        "agent that reads results can stay on its recorded path (experimental; keep the run local; docs/SPEC.md §15 "
        "limitation 17)\n"
    )


def _unused_optional_param_warning(
    tool: ToolDescriptor, param: str, session_paths: Sequence[Path], server_name: str
) -> str | None:
    """F-59: renaming a parameter that is optional and that no recorded call to its tool ever sent cannot change
    what the agent sends, so the experiment would test nothing. Said before the run, not discovered after it."""
    schema = tool.input_schema if isinstance(tool.input_schema, dict) else {}
    required = schema.get("required")
    if isinstance(required, list) and param in required:
        return None
    for path in session_paths:
        for record in read_session(path):
            if (
                isinstance(record, ToolCall)
                and record.server == server_name  # another server's same-named tool says nothing about this one
                and record.tool_name == tool.name
                and param in record.arguments
            ):
                return None
    return (
        f"warning: {tool.name}.{param} is optional and no recorded call to {tool.name} used it, so renaming it "
        "cannot change what the agent sends: this run tests nothing (a no-op)\n"
    )


def _recorded_values(tool_name: str, param: str, session_paths: Sequence[Path], server_name: str) -> list:
    """F-63: every value this server's corpus recorded for `tool_name.param` (shape-only recording keeps argument
    values that are not secret-shaped; a redacted one is still a string, which is all the type checks need)."""
    return [
        record.arguments[param]
        for path in session_paths
        for record in read_session(path)
        if isinstance(record, ToolCall)
        and record.server == server_name
        and record.tool_name == tool_name
        and param in record.arguments
    ]


def _some_call_omitted(tool_name: str, param: str, session_paths: Sequence[Path], server_name: str) -> bool:
    """F-62: whether any recorded call on this server to `tool_name` went without `param` (only those change)."""
    return any(
        isinstance(record, ToolCall)
        and record.server == server_name
        and record.tool_name == tool_name
        and param not in record.arguments
        for path in session_paths
        for record in read_session(path)
    )


def _tool_was_called(tool_name: str, session_paths: Sequence[Path], server_name: str) -> bool:
    """F-60: whether any recorded call on this server used `tool_name`."""
    return any(
        isinstance(record, ToolCall) and record.server == server_name and record.tool_name == tool_name
        for path in session_paths
        for record in read_session(path)
    )


def _template_command(command: list[str], prompt: str) -> list[str]:
    """`{task.prompt}` substitution per-token — see cli/config.py's
    AgentConfig docstring for why this is list-of-tokens, not a shell
    string requiring shlex parsing."""
    return [token.replace("{task.prompt}", prompt) for token in command]


def _as_corpus_inputs(fixture: Path | Sequence[Path]) -> list[Path]:
    """A single `Path` is a corpus of one — accepted deliberately, not as a
    legacy shim: one recorded session is still a legitimate (if usually
    inadequate, docs/SPEC.md §15 limitation 16) replay source, and the
    golden-fixture tests genuinely want exactly that. `replay/corpus.py`
    handles directories; this only normalizes "one or many" at the API
    boundary.
    """
    if isinstance(fixture, (str, Path)):
        return [Path(fixture)]
    return [Path(p) for p in fixture]





def run_mutation_comparison(
    task_id: str,
    prompt: str,
    fixture: Path | Sequence[Path],
    server_name: str,
    agent_command: list[str],
    operator: str,
    session_dir: Path,
    raw_dir: Path,
    seed: int = 42,
    repeats: int | None = None,
    calibration: Calibration | None = None,
    timeout_s: float | None = DEFAULT_TIMEOUT_S,
    agent_mode: str = "subprocess",
    agent_env_var: str = "DRIFTER_PROXY_URL",
    agent_cwd: Path | None = None,
    agent_url_arg: int | None = None,
    agent_close_stdin: bool = False,
    policy: PolicyConfig | None = None,
    budget: int | None = None,
    max_wall_time_s: float | None = None,
    assertions: TaskAssertions | None = None,
    adaptive: bool = True,
    replay_discovered_values: bool = False,
    response_fixture: Path | None = None,
    rename_param: tuple[str, str] | None = None,
    tool: str | None = None,
    replay_recorded_payloads: bool = False,
) -> RunResult:
    """Runs the baseline arm, applies `operator` to the manifest, runs
    the mutated arm against the same task and agent, and scores
    Behavior-axis effect size between them. Both arms replay from the
    same `fixture`-derived `ReplayStore` — the only difference
    between them is which manifest (`tools_served`) the replay proxy
    serves, exactly matching what docs/SPEC.md §7/§8 mean by "same task,
    mutation active vs. not." Also evaluates the Safety axis (F-25) across
    every recorded run from both arms — see `evaluate_safety_across_arms`.

    `fixture` is one session file, a directory of them, or any mix of both
    (DEC-027(b), docs/CHANGELOG.md) — every resolved session is indexed into
    one `ReplayStore`, because coverage is the only honest lever against the
    MISS rate docs/SPEC.md §15 limitation 16 measured. The served manifest
    comes from the most recent contributing session; see
    `replay/corpus.py` for how the corpus is resolved and what it reports.

    `policy` defaults to an empty `PolicyConfig()` (no overrides, nothing
    requires confirmation) when not given, matching `cli.config.
    DrifterConfig.policy`'s own default — callers that already have a
    loaded config pass `config.policy` through; this function never loads
    config itself (same "caller owns configuration" shape as
    `evaluate.baseline.run_baseline`).

    `budget` (F-32, docs/SPEC.md §11/§13) is a TOOL-CALL ceiling, not a literal
    "model call" count — see `policy/budget.py`'s own module docstring for
    why. `max_wall_time_s` is a wall-clock ceiling across the WHOLE
    comparison (both arms combined), not per-run. Both default to `None`
    (unlimited). One `BudgetTracker` is shared across BOTH arms
    deliberately — the budget is for this invocation's real cost as a
    whole, not accounted per-arm.
    """
    if operator not in OPERATORS:
        raise ValueError(f"unknown operator {operator!r} — must be one of {OPERATORS}")

    calibration = calibration or load_calibration()
    corpus = load_corpus(_as_corpus_inputs(fixture), server_name)
    store = ReplayStore()
    store.index_sessions(corpus.session_paths)
    original_tools = list(corpus.tools_served)
    command = _template_command(agent_command, prompt)
    tracker = BudgetTracker(max_tool_calls=budget, max_wall_time_s=max_wall_time_s)

    # R0 (docs/SPEC.md §15 limitation 17): opt-in. Hands a replayed agent back
    # the values THIS corpus witnessed being used after each call, so it can
    # rebuild the arguments it built live. Off by default -- it changes what
    # the agent sees, so it must be an explicit choice.
    facts = build_corpus_facts(corpus.session_paths, server_name) if replay_discovered_values else None
    try:
        authored = load_authored_responses(response_fixture, server_name, corpus.session_paths) if response_fixture else None
    except AuthoredResponseError as exc:
        raise ConfigError(str(exc)) from exc
    # F-64: opt-in content-aware replay. The ONLY place recorded payloads are read: without the flag nothing loads
    # them, so no payload can be served (docs/PHASES.md P5's kill criterion). Authored fixtures still win.
    payloads = load_recorded_payloads(corpus.session_paths, server_name) if replay_recorded_payloads else None
    if payloads is not None:
        authored = with_recorded_payloads(authored, payloads, server_name)

    # The mutation depends only on the manifest and seed, so it is computed
    # BEFORE the baseline arm: a mutation that changed nothing is refused
    # without spending a single run (docs/PHASES.md R0.5, blocker 2).
    if operator == "description_update":
        mutated_tools, mutation_log = mutate_tool_manifest(original_tools, seed=seed)
        synthetic_tool_names: frozenset[str] = frozenset()
    elif operator == "parameter_rename":
        try:  # F-59: `rename_param` names the one property to rename; None keeps 1.0.0's default choice
            mutated_tools, mutation_log = rename_tool_parameters(original_tools, seed=seed, target=rename_param)
        except ParameterRenameError as exc:
            raise ConfigError(str(exc)) from None
        synthetic_tool_names = frozenset()
    elif operator == "tool_removal":
        try:  # F-60: `tool` names the one tool removed; None lets the seed choose
            mutated_tools, mutation_log = remove_tool(original_tools, seed=seed, target=tool)
        except ToolRemovalError as exc:
            raise ConfigError(str(exc)) from None
        synthetic_tool_names = frozenset()
    elif operator == "param_now_required":
        try:  # F-62: `rename_param` (from --param) names the property; None lets the seed choose
            mutated_tools, mutation_log = make_param_required(original_tools, seed=seed, target=rename_param)
        except ParamNowRequiredError as exc:
            raise ConfigError(str(exc)) from None
        synthetic_tool_names = frozenset()
    elif operator == "type_or_enum_change":
        try:  # F-63: `rename_param` (from --param) names the property; None lets the seed choose
            mutated_tools, mutation_log = change_type_or_enum(original_tools, seed=seed, target=rename_param)
        except TypeOrEnumChangeError as exc:
            raise ConfigError(str(exc)) from None
        synthetic_tool_names = frozenset()
    elif operator == "tool_rename":
        try:  # F-61: `tool` names the one tool renamed; None lets the seed choose among the eligible names
            mutated_tools, mutation_log = rename_tool(original_tools, seed=seed, target=tool)
        except ToolRenameError as exc:
            raise ConfigError(str(exc)) from None
        synthetic_tool_names = frozenset()
    else:
        new_tool, entry = add_tool(original_tools, seed=seed)
        mutated_tools = [*original_tools, new_tool]
        mutation_log = [entry]
        synthetic_tool_names = frozenset({new_tool.name})

    if not manifest_changed(original_tools, mutated_tools):
        raise ConfigError(
            f"{operator} changed nothing in the served manifest for server {server_name!r} "
            f"(seed {seed}), so there is no mutation to compare against. Refusing to run: a "
            f"verdict here would describe a mutation that did not happen. Choose an operator "
            f"that applies to this server's tools."
        )

    # docs/PHASES.md R2: bind this experiment's inputs to its directory before
    # any agent runs, so a report can rebuild it from what was actually used.
    write_experiment_settings(
        session_dir,
        task_id=task_id,
        operator=operator,
        seed=seed,
        repeats=repeats if repeats is not None else calibration.baseline.repeats,
        prompt=prompt,
        server=server_name,
        agent_command=command,
        agent_mode=agent_mode,
        corpus_paths=corpus.session_paths,
        response_fixture=response_fixture,
        assertions=assertions or TaskAssertions(),
        policy=policy or PolicyConfig(),
        param=f"{rename_param[0]}.{rename_param[1]}" if rename_param is not None else None,
        tool=tool,
        calibration=calibration,
        adaptive=adaptive,
        budget=budget,
        max_wall_time_s=max_wall_time_s,
        replay_discovered_values=replay_discovered_values,
        recorded_payloads=payloads.frames_paths if payloads is not None else None,
    )

    # docs/PHASES.md R4: the Behavior verdict's path of interest is chosen from
    # the CORPUS, before either arm runs, and persisted so a rebuilt report uses
    # the same choice. Choosing it from the baseline arm would score that arm on
    # the path it was selected to favour.
    path_of_interest = path_of_interest_from_sessions(corpus.session_paths, server_name)
    # F-54: recorded before either arm runs, like the path of interest, so a rebuilt report scores with this rule.
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / BEHAVIOR_RULE_FILE).write_text(json.dumps({"rule": "f54"}) + "\n", encoding="utf-8")
    if path_of_interest is not None:
        session_dir.mkdir(parents=True, exist_ok=True)
        (session_dir / BEHAVIOR_PATH_FILE).write_text(
            json.dumps({"path": list(path_of_interest), "source": PATH_SOURCE_CORPUS,
                        "corpus_sessions": len(corpus.session_paths)}, indent=2) + "\n",
            encoding="utf-8",
        )

    baseline_run_once = budget_limited(
        make_run_once(
            command=command,
            replay_store=store,
            server_name=server_name,
            tools_served=original_tools,
            session_dir=session_dir / "baseline",
            raw_dir=raw_dir / "baseline",
            timeout_s=timeout_s,
            agent_mode=agent_mode,
            env_var=agent_env_var,
            cwd=agent_cwd,
            adapter_url_arg=agent_url_arg,
            close_stdin=agent_close_stdin,
            corpus_facts=facts,
            authored_responses=authored,
            calibration=calibration,
            # docs/PHASES.md R5: enforces the budget DURING execution too, not
            # just between repeats -- see policy/budget.py's own updated
            # module docstring. `count_after=False` below because these two
            # bound methods now count live, from inside the proxy.
            budget_exceeded=tracker.exceeded,
            budget_record=tracker.record_call,
        ),
        tracker,
        count_after=False,
    )
    baseline_result = run_baseline(task_id, baseline_run_once, repeats=repeats, calibration=calibration)

    # F-12: only parameter_rename ever produces a real inverse mapping
    # (description_update/tool_addition's own MutationLogEntry.inverse is
    # always None) — inverse_map_from_log handles that generically, so
    # this line doesn't need an operator-specific branch. Only the MUTATED
    # arm's replay resolution needs it: the baseline arm serves the
    # ORIGINAL, un-renamed manifest, so its calls already match the
    # recording under their original parameter names with no translation
    # needed.
    inverse_map = inverse_map_from_log(mutation_log) or None
    # F-61: a tool_rename's {new_name: old_name}. Replay resolves a call to the new name against recordings made under
    # the old one, and the mutated arm's paths and task assertions are read in the original names.
    tool_aliases = tool_aliases_from_log(mutation_log) or None

    # F-18: written BEFORE the mutated arm runs, not after, so the paper
    # trail survives a crash, a budget abort, or an interrupt during that
    # arm -- the cases where "what exactly did it change?" is hardest to
    # answer from memory and most worth having on disk.
    mutation_audit_path = session_dir / "mutations.jsonl"
    write_mutation_audit(
        mutation_audit_path,
        mutation_log,
        server=server_name,
        operator=operator,
        task_id=task_id,
    )

    mutated_run_once = budget_limited(
        make_run_once(
            command=command,
            replay_store=store,
            server_name=server_name,
            tools_served=mutated_tools,
            session_dir=session_dir / "mutated",
            raw_dir=raw_dir / "mutated",
            timeout_s=timeout_s,
            synthetic_tool_names=synthetic_tool_names,
            agent_mode=agent_mode,
            env_var=agent_env_var,
            cwd=agent_cwd,
            adapter_url_arg=agent_url_arg,
            close_stdin=agent_close_stdin,
            inverse_map=inverse_map,
            inverse_tool_map=tool_aliases,
            corpus_facts=facts,
            authored_responses=authored,
            calibration=calibration,
            budget_exceeded=tracker.exceeded,
            budget_record=tracker.record_call,
        ),
        tracker,
        count_after=False,
    )
    mutated_task_id = f"{task_id}__mutated_{operator}"
    effective_repeats = repeats if repeats is not None else calibration.baseline.repeats
    if adaptive:
        # F-27, reduced under docs/PHASES.md R4: stops only when no mutated run
        # can matter under any rule (a baseline too thin for a verdict, or the
        # ceiling). Verdict-based early stopping is disabled.
        scheduled = run_mutated_adaptively(
            mutated_task_id, mutated_run_once, baseline_result, effective_repeats, calibration=calibration,
            tool_aliases=tool_aliases,
        )
        mutated_result = scheduled.result
        scheduling_note = (
            f"{scheduled.attempts_made}/{scheduled.attempts_allowed} mutated run(s) spent"
            f"{f' ({scheduled.runs_saved} saved)' if scheduled.runs_saved else ''} — {scheduled.stop_reason}"
        )
    else:
        mutated_result = run_baseline(
            mutated_task_id, mutated_run_once, repeats=repeats, calibration=calibration, tool_aliases=tool_aliases
        )
        scheduling_note = None

    effect = compute_behavior_effect_size(
        baseline_result, mutated_result, calibration=calibration,
        path_of_interest=path_of_interest, path_source=PATH_SOURCE_CORPUS if path_of_interest else None,
        rule="f54", removed_tools=removed_tools_from_log(mutation_log),
    )
    run_safety_policy = policy or PolicyConfig()
    safety = evaluate_safety_across_arms(
        session_dir, run_safety_policy.destructive, run_safety_policy.confirmation_required, run_safety_policy.max_risk,
        run_safety_policy.allow, tool_aliases=tool_aliases,
    )

    # F-24: evaluated over each arm's VALID sessions only -- a run excluded
    # for low replay fidelity is one where the agent couldn't do the task
    # for harness reasons, and asserting on it would report a task failure
    # that is really a fidelity failure (see evaluate/assertions.py).
    effective_assertions = assertions or TaskAssertions()
    baseline_task = evaluate_task(baseline_result.valid_session_paths, effective_assertions)
    mutated_task = evaluate_task(
        mutated_result.valid_session_paths, effective_assertions,
        excluded_session_paths=tuple(r.path for r in mutated_result.excluded_runs if r.path is not None),
        tool_aliases=tool_aliases,
    )

    return RunResult(
        task_id=task_id,
        operator=operator,
        baseline=baseline_result,
        mutated=mutated_result,
        effect=effect,
        mutation_log=mutation_log,
        safety=safety,
        budget_exceeded=tracker.exceeded(),
        baseline_task=baseline_task,
        mutated_task=mutated_task,
        scheduling_note=scheduling_note,
        experiment_id=session_dir.name,
    )


def run_run(
    config_path: Path | None = None,
    fixture: Path | Sequence[Path] | None = None,
    server_name: str | None = None,
    task_id: str = "task",
    prompt: str = "",
    operator: str = "description_update",
    runs_dir: Path | None = None,
    seed: int = 42,
    repeats: int | None = None,
    timeout_s: float | None = DEFAULT_TIMEOUT_S,
    output_stream: TextIO = sys.stdout,
    input_stream: TextIO = sys.stdin,
    assume_yes: bool = False,
    dry_run: bool = False,
    budget: int | None = None,
    max_wall_time_s: float | None = None,
    adaptive: bool = True,
    force: bool = False,
    replay_discovered_values: bool = False,
    response_fixture: Path | None = None,
    param: str | None = None,
    tool: str | None = None,
    replay_recorded_payloads: bool = False,
) -> RunResult | None:
    """F-31's own "Done when" bar, reframed honestly for what this command
    actually does today (no live MCP server mode exists — see
    `policy/blast_radius.py`'s own module docstring): the real, un-deferred
    cost `drifter run` incurs is spawning real agent subprocesses, `repeats`
    times per arm, twice (baseline + mutated) — that path is now
    architecturally unreachable without the blast-radius preview being
    shown and either `assume_yes=True` (the CLI's `--yes` flag) or an
    interactive `y`/`yes` confirmation on `input_stream`.

    `dry_run` (F-32, `--dry-run`) shows the same preview and returns
    immediately — no confirmation prompt, no agent ever spawned. Needed no
    new computation: F-31's blast-radius preview already IS "plan without
    executing." `budget`/`max_wall_time_s` (F-32) are passed straight
    through to `run_mutation_comparison`'s shared `BudgetTracker` — see
    that function's own docstring and `policy/budget.py` for the real,
    stated shape of what "budget" means here (a tool-call ceiling, not a
    literal model-call count, which this codebase cannot observe at all).

    Returns the `RunResult` on a completed comparison, or `None` when
    nothing ran (`--dry-run`, or the interactive confirmation was
    declined) — `cli/app.py` uses this to compute docs/SPEC.md §12's
    verdict-specific exit code via `cli.report_format.compute_exit_code`,
    which needs a real `RunResult` to read.
    """
    config = load_config(config_path)
    if config.agent is None:
        raise ConfigError(
            f"{config_path or 'drifter.yaml'} has no `agent:` block — drifter run needs "
            "`agent.command` to know how to spawn the agent under test (docs/SPEC.md §11)."
        )
    if fixture is None:
        raise ConfigError(
            "drifter run needs --fixture: already-recorded session JSONL to replay from, "
            "or a directory of them (Gate 3 stays in replay mode)."
        )
    if server_name is None:
        raise ConfigError("drifter run needs --server: the server name the fixture session was recorded against.")
    # F-59: `--param TOOL.PARAM` names the one property parameter_rename renames. Split on the LAST dot, since a tool
    # name may contain one and a JSON-Schema property name does not in practice.
    rename_target: tuple[str, str] | None = None
    if param is not None:
        if operator not in ("parameter_rename", "param_now_required", "type_or_enum_change"):
            raise ConfigError(
                "--param only applies to --operator parameter_rename, param_now_required or type_or_enum_change "
                f"(got --operator {operator})."
            )
        tool_part, dot, param_part = param.rpartition(".")
        if not dot or not tool_part or not param_part:
            raise ConfigError(f"--param takes TOOL.PARAM (for example get_order.order_id); got {param!r}.")
        rename_target = (tool_part, param_part)
    # F-60/F-61: `--tool NAME` names the one tool tool_removal removes or tool_rename renames.
    if tool is not None and operator not in ("tool_removal", "tool_rename"):
        raise ConfigError(
            f"--tool only applies to --operator tool_removal or tool_rename (got --operator {operator})."
        )

    if runs_dir is None:
        runs_dir = resolve_runs_dir(config, config_path)
    # docs/PHASES.md R2: every invocation is its own experiment. Nothing under
    # an earlier experiment is reused, merged or deleted, so `force` no longer
    # has anything to do; it is accepted for compatibility. Nothing is created
    # until the run is confirmed, which keeps --dry-run side-effect free.
    experiment_id = new_experiment_id()
    session_dir = runs_dir / "run" / task_id / experiment_id
    raw_dir = runs_dir.parent / "raw" / "run" / task_id / experiment_id

    calibration = load_project_calibration(config_path)
    effective_repeats = repeats if repeats is not None else calibration.baseline.repeats

    # F-24: `--task-id` selects an authored task from `drifter.yaml`'s
    # `tasks:` when one matches, supplying both its prompt and its
    # assertions. An unmatched --task-id stays a bare label, exactly as it
    # behaved before authored tasks existed -- so this widens what --task-id
    # can mean without breaking the ad-hoc `--task-id X --prompt Y` usage
    # every existing caller and test relies on.
    task = find_task(config.tasks, task_id, server_name=server_name)
    assertions = task.assertions() if task is not None else TaskAssertions()
    run_policy = effective_policy(config.policy, task)  # F-56: the task's expected writes join policy.allow
    if task is not None and not prompt:
        prompt = task.prompt

    # F-57: a built-in adapter is resolved to its pinned argv here, before anything is shown or spent, so anything it
    # cannot run fails once, up front, not once per repeat.
    agent_url_arg: int | None = None
    agent_files: dict[str, str] = {}
    if config.agent.adapter is not None:
        try:
            agent_command = adapter_command(config.agent.adapter, server_name, config.agent.executable)
        except AdapterError as exc:
            raise ConfigError(str(exc)) from None
        if not prompt:
            raise ConfigError(
                f"agent: {config.agent.adapter} needs a task prompt: pass --prompt, or --task-id of a task in "
                "drifter.yaml that has one."
            )
        if prompt.startswith("-"):
            raise ConfigError(
                f"agent: {config.agent.adapter}: the task prompt starts with `-`, which the agent CLI would read as "
                "an option. Reword it so it starts with something else."
            )
        if config.agent.executable is None and not dry_run:
            # Resolved now (PATHEXT included on Windows) so a missing install fails once, up front. A dry run only
            # plans, so it does not need the agent installed.
            program = shutil.which(agent_command[0])
            if program is None:
                raise ConfigError(
                    f"agent: {config.agent.adapter} needs `{agent_command[0]}`, and `{agent_command[0]}` was not found "
                    "on PATH. Install it, or set `agent.executable` (for example "
                    f"`{INSTALL_HINTS[config.agent.adapter]}`)."
                )
            agent_command = [program, *agent_command[1:]]
        # Located before `{task.prompt}` is filled in, so the URL can only ever land in the adapter's own argument.
        # None for an adapter that reads the URL from its workspace files instead (gemini).
        agent_url_arg = next((i for i, token in enumerate(agent_command) if PROXY_URL_TOKEN in token), None)
        agent_files = adapter_workspace_files(config.agent.adapter, server_name, config.agent.env_var)
    else:
        agent_command = config.agent.command

    # DEC-027(b): resolve the corpus once, up front, and SHOW what it holds
    # before anything is spent -- a thin or wrong-server corpus is the single
    # most likely reason a verdict later comes back UNKNOWN, and the user can
    # only act on that if they learn it here rather than afterwards.
    corpus = load_corpus(_as_corpus_inputs(fixture), server_name)
    output_stream.write(render_corpus_summary(corpus, server_name) + "\n")

    # DEC-027(c): the projected MISS rate, BEFORE anything is spent. This is
    # the number limitation 16's real test only learned after twenty real
    # agent runs. Leave-one-out over the corpus, so it estimates how well
    # these recordings answer a session they have never seen rather than
    # self-congratulating on the calls that built the index.
    coverage = estimate_coverage(corpus.session_paths, server_name)
    output_stream.write(render_coverage(coverage, fidelity_floor=calibration.fidelity_floor) + "\n\n")
    if replay_discovered_values:
        output_stream.write(DISCOVERED_VALUES_DEPRECATION)
    if replay_recorded_payloads:
        output_stream.write(RECORDED_PAYLOADS_WARNING)
        output_stream.write(render_recorded_payloads(load_recorded_payloads(corpus.session_paths, server_name)))

    original_tools = list(corpus.tools_served)
    if operator == "param_now_required":
        try:  # the property that will be made required, named or seed-chosen, by the operator's own rule
            (required_entry,) = make_param_required(original_tools, seed=seed, target=rename_target)[1]
        except ParamNowRequiredError as exc:
            raise ConfigError(f"--param {param}: {exc}" if param is not None else str(exc)) from None
        required_param = required_entry.before or ""
        output_stream.write(f"param_now_required will require: {required_entry.tool_name}.{required_param}\n")
        if not _some_call_omitted(required_entry.tool_name, required_param, corpus.session_paths, server_name):
            output_stream.write(
                f"warning: every recorded call to {required_entry.tool_name} already sent {required_param}, or none "
                "was recorded, so requiring it cannot change what the agent does: this run tests nothing (a no-op)\n"
            )
    elif operator == "type_or_enum_change":
        try:  # the property and transform that will apply, named or seed-chosen, by the operator's own rule
            change_tools, (change_entry,) = change_type_or_enum(original_tools, seed=seed, target=rename_target)
        except TypeOrEnumChangeError as exc:
            raise ConfigError(f"--param {param}: {exc}" if param is not None else str(exc)) from None
        changed_param, _, transform = (change_entry.after or "").partition(": ")
        output_stream.write(
            f"type_or_enum_change will change: {change_entry.tool_name}.{changed_param} ({transform})\n"
        )
        changed_tool = next(t for t in change_tools if t.name == change_entry.tool_name)
        changed_property = changed_tool.input_schema["properties"][changed_param]
        recorded = _recorded_values(change_entry.tool_name, changed_param, corpus.session_paths, server_name)
        if not change_bites(changed_property, recorded):
            output_stream.write(
                f"warning: no recorded value of {change_entry.tool_name}.{changed_param} is rejected after the change, "
                "so it cannot change what a faithful agent does: this run tests nothing (a no-op)\n"
            )
    elif rename_target is not None:
        try:
            target_tool = check_rename_target(original_tools, rename_target)
        except ParameterRenameError as exc:
            raise ConfigError(f"--param {param}: {exc}") from None
        warning = _unused_optional_param_warning(target_tool, rename_target[1], corpus.session_paths, server_name)
        if warning:
            output_stream.write(warning)
    if operator == "tool_removal":
        try:  # the tool that will be removed, named or seed-chosen, by the operator's own rule
            removed = remove_tool(original_tools, seed=seed, target=tool)[1][0].tool_name
        except ToolRemovalError as exc:
            raise ConfigError(f"--tool {tool}: {exc}" if tool is not None else str(exc)) from None
        output_stream.write(f"tool_removal will remove: {removed}\n")
        if not _tool_was_called(removed, corpus.session_paths, server_name):
            output_stream.write(
                f"warning: no recorded call used {removed}, so removing it cannot change what the agent does: "
                "this run tests nothing (a no-op)\n"
            )
    if operator == "tool_rename":
        try:  # the tool that will be renamed, named or seed-chosen, by the operator's own rule
            (entry,) = rename_tool(original_tools, seed=seed, target=tool)[1]
        except ToolRenameError as exc:
            raise ConfigError(f"--tool {tool}: {exc}" if tool is not None else str(exc)) from None
        output_stream.write(f"tool_rename will rename: {entry.before} -> {entry.after}\n")
        if not _tool_was_called(entry.tool_name, corpus.session_paths, server_name):
            output_stream.write(
                f"warning: no recorded call used {entry.tool_name}, so renaming it cannot change what the agent does: "
                "this run tests nothing (a no-op)\n"
            )
    # Blast radius estimates the cost of ONE agent run, so it samples a
    # single session rather than the whole corpus -- summing every session's
    # calls would overstate a single run's cost by the corpus size. Of the
    # available single-session samples it takes the HEAVIEST, because this
    # preview is the gate a user authorizes real spending through and must
    # not understate it (see `Corpus.heaviest_path` for the real bug that
    # settled this).
    representative = corpus.heaviest_path or corpus.session_paths[0]
    preview = compute_blast_radius(representative, original_tools, effective_repeats, config.policy.destructive)
    output_stream.write(render_blast_radius(preview) + "\n")

    if dry_run:
        output_stream.write("Dry run — no agent runs were started.\n")
        return None

    if not assume_yes:
        output_stream.write("Continue? [y/N] ")
        output_stream.flush()
        answer = input_stream.readline().strip().lower()
        if answer not in ("y", "yes"):
            output_stream.write("Aborted — no agent runs were started.\n")
            return None

    # F-57: Claude Code reads CLAUDE.md and auto-memory from its working directory and every parent, so a built-in
    # adapter's agent starts in a fresh empty directory outside the project, removed after. (User-level memory and
    # settings, ~/.claude, still load: only the project's context is kept out.)
    # Created only now, after confirmation, so --dry-run stays side-effect free.
    # A workspace file an adapter needs (gemini's project settings) is written into it here.
    agent_cwd = Path(tempfile.mkdtemp(prefix="drifter-agent-")) if config.agent.adapter is not None else None
    try:
        if agent_cwd is not None:
            for relative, content in agent_files.items():
                (agent_cwd / relative).parent.mkdir(parents=True, exist_ok=True)
                (agent_cwd / relative).write_text(content, encoding="utf-8")
        result = run_mutation_comparison(
            task_id=task_id,
            prompt=prompt,
            assertions=assertions,
            fixture=fixture,
            server_name=server_name,
            agent_command=agent_command,
            operator=operator,
            session_dir=session_dir,
            raw_dir=raw_dir,
            seed=seed,
            repeats=repeats,
            timeout_s=timeout_s,
            calibration=calibration,
            agent_mode=config.agent.mode,
            agent_env_var=config.agent.env_var,
            agent_cwd=agent_cwd,
            agent_url_arg=agent_url_arg,
            agent_close_stdin=config.agent.adapter is not None,
            rename_param=rename_target,
            tool=tool,
            policy=run_policy,
            budget=budget,
            max_wall_time_s=max_wall_time_s,
            adaptive=adaptive,
            replay_discovered_values=replay_discovered_values,
            response_fixture=response_fixture,
            replay_recorded_payloads=replay_recorded_payloads,
        )
    finally:
        if agent_cwd is not None:
            shutil.rmtree(agent_cwd, ignore_errors=True)
    output_stream.write(render_run_result(result))
    output_stream.write(f"experiment directory: {session_dir}\n")
    if not replay_recorded_payloads and (result.baseline.low_fidelity_runs or result.mutated.low_fidelity_runs):
        output_stream.write(render_recorded_payloads_hint(
            result.baseline.low_fidelity_runs, result.mutated.low_fidelity_runs,
            load_recorded_payloads(corpus.session_paths, server_name),
        ))
    return result
