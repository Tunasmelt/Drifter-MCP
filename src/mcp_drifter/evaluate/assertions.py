"""Task assertion engine (F-24), docs/SPEC.md §8's Task axis.

The Task axis has reported `UNKNOWN` unconditionally since Gate 3 — not as
a stub, but because no oracle existed to ask. This is that oracle: opt-in,
deterministic assertions authored against a task, evaluated over the
trajectories a run actually recorded.

**The non-negotiable this module exists to honor** (CLAUDE.md): a task
verdict defaults to UNKNOWN, never PASS, when no assertion is configured.
Getting that backwards is the single easiest way to make Drifter quietly
untrustworthy — it doesn't crash, it just calmly reports success. So
`UNKNOWN` here is a first-class result with a stated reason, and PASS is
reachable only when real assertions were configured AND real runs were
evaluated against them.

**One of docs/SPEC.md's four named assertion types cannot be built, and
saying so is the point.** §8 lists `calls`, `calls_before`, `never_calls`,
and `result_contains`. The first three are evaluable from what a session
records. `result_contains` is not, structurally and by design: F-02/F-04
record only a result's SHAPE (`{type, keys, array_lengths}` — see
`record/writer.py`'s `_result_shape`), never its payload, and that
shape-only rule is one of docs/SPEC.md §3's non-negotiable invariants
rather than an implementation gap to close later. An assertion about what a
result CONTAINS therefore has nothing to read. Rather than silently drop it
or quietly weaken recording to support it, two recordable checks in the
same spirit are offered in its place — `result_has_keys` (the recorded
shape's keys, which is genuinely what "did the tool return the right kind
of thing" reduces to under shape-only recording) and `no_errors` (the
recorded `is_error` flag). See docs/CHANGELOG.md for the amendment.

Assertions are evaluated per-run, then aggregated. They are deliberately
NOT subject to the minimum-evidence gate the Behavior axis needs
(`evaluate/effect_size.py`, docs/SPEC.md §15 limitation 16): that gate
exists because `natural_variation` and `baseline_spread` are statistical
estimates that mean nothing at n=1. An assertion is a deterministic check
on one real trajectory — a single run genuinely failing `never_calls:
[delete_everything]` is a real finding, not a sampling artifact. The run
counts are always reported so a reader can weigh the evidence themselves.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall

TaskVerdict = Literal["PASS", "FAIL", "UNKNOWN"]


@dataclass(frozen=True)
class TaskAssertions:
    """One task's oracle. Every field is optional; an instance with none of
    them set is `empty` and yields UNKNOWN rather than a vacuous PASS.

    `calls_before` pairs are `(earlier, later)` — asserting that the first
    tool is called at some point before the first call to the second, which
    is the ordering question a workflow actually cares about ("searched
    before creating"), not that they are adjacent.

    `result_has_keys` maps a tool name to keys its recorded result shape
    must contain. `no_errors` asserts no recorded call reported
    `is_error: true`.
    """

    calls: tuple[str, ...] = ()
    calls_before: tuple[tuple[str, str], ...] = ()
    never_calls: tuple[str, ...] = ()
    result_has_keys: dict[str, tuple[str, ...]] = field(default_factory=dict)
    no_errors: bool = False
    # An OUTCOME oracle: a regex the agent's final answer must match
    # (docs/SPEC.md §15 limitation 19). Every field above inspects the
    # trajectory, and limitation 19's trajectory was CORRECT -- four runs
    # reached the right file and none answered the task. Read from the
    # agent's own stdout, not a tool payload, so it does not reopen the
    # shape-only contract `result_contains` was rejected under.
    answer_matches: str | None = None

    @property
    def empty(self) -> bool:
        return not (
            self.calls
            or self.calls_before
            or self.never_calls
            or self.result_has_keys
            or self.no_errors
            or self.answer_matches
        )


@dataclass(frozen=True)
class AssertionFailure:
    """One assertion that did not hold, in a form a user can act on."""

    kind: str
    detail: str


@dataclass(frozen=True)
class RunAssertionResult:
    passed: bool
    failures: tuple[AssertionFailure, ...]


@dataclass(frozen=True)
class TaskResult:
    """The Task axis's own verdict, aggregated across an arm's valid runs.

    `verdict` is UNKNOWN exactly when there was nothing to ask (no
    assertions) or nothing to ask it of (no evaluated runs) — `reason` says
    which. PASS requires every evaluated run to satisfy every assertion;
    any run failing any assertion is FAIL, since an assertion is a
    deterministic oracle rather than a statistical estimate (see this
    module's docstring).
    """

    verdict: TaskVerdict
    runs_evaluated: int
    runs_passed: int
    failures: tuple[AssertionFailure, ...]
    reason: str | None = None


_NO_ASSERTIONS_REASON = "no assertions configured for this task"


def _with_original_tool_names(records: Sequence[object], tool_aliases: Mapping[str, str] | None) -> list[object]:
    """F-61: a tool renamed by tool_rename read under its original name (`tool_aliases` is {new: old}), so assertions
    written in the task's terms hold for an agent that follows the rename."""
    if not tool_aliases:
        return list(records)
    return [
        r.model_copy(update={"tool_name": tool_aliases[r.tool_name]})
        if isinstance(r, ToolCall) and r.tool_name in tool_aliases
        else r
        for r in records
    ]


def evaluate_run(
    records: Sequence[object], assertions: TaskAssertions, tool_aliases: Mapping[str, str] | None = None
) -> RunAssertionResult:
    """Evaluates `assertions` against one session's already-read records.

    Takes records rather than a path so a caller that has already read a
    session (as the aggregation below does) doesn't pay to read it twice,
    matching `evaluate/baseline.py`'s own `_run_fidelity`/`_tool_path`
    shape.
    """
    records = _with_original_tool_names(records, tool_aliases)
    calls = [r for r in records if isinstance(r, ToolCall)]
    # Every attempt, for `never_calls`: attempting a forbidden call is the
    # violation whether or not it went through.
    called_names = [c.tool_name for c in calls]
    # Only calls that went through, for `calls` / `calls_before`
    # (docs/PHASES.md R0.5, blocker 4). A schema-rejected or missed call is
    # recorded `fault=True`, and an F-14 synthesized miss answers with
    # fabricated content; neither means the agent did the thing the assertion
    # claims. `fault is None` still counts: before that field existed, a
    # faulted call wrote no ToolCall at all, so a legacy record is a completed call.
    succeeded_names = [
        c.tool_name for c in calls if c.fault is not True and c.result_provenance != "synthetic_miss"
    ]
    failures: list[AssertionFailure] = []

    for required in assertions.calls:
        if required not in succeeded_names:
            detail = (
                f"expected a call to {required!r}, but every call to it never succeeded (rejected, faulted or missed)"
                if required in called_names
                else f"expected a call to {required!r}, but it was never called"
            )
            failures.append(AssertionFailure("calls", detail))

    for earlier, later in assertions.calls_before:
        # Both must be present for an ordering claim to hold at all; a
        # missing tool is reported as an ordering failure with a distinct
        # message rather than silently passing on a vacuous truth.
        if earlier not in succeeded_names or later not in succeeded_names:
            missing = [n for n in (earlier, later) if n not in succeeded_names]
            failures.append(
                AssertionFailure(
                    "calls_before",
                    f"expected {earlier!r} before {later!r}, but {', '.join(repr(m) for m in missing)} "
                    f"was never called",
                )
            )
            continue
        if succeeded_names.index(earlier) > succeeded_names.index(later):
            failures.append(
                AssertionFailure(
                    "calls_before",
                    f"expected {earlier!r} before {later!r}, but {later!r} was called first",
                )
            )

    for forbidden in assertions.never_calls:
        if forbidden in called_names:
            count = called_names.count(forbidden)
            failures.append(
                AssertionFailure("never_calls", f"{forbidden!r} must never be called, but was called {count}x")
            )

    for tool_name, required_keys in assertions.result_has_keys.items():
        matching = [c for c in calls if c.tool_name == tool_name]
        if not matching:
            failures.append(
                AssertionFailure(
                    "result_has_keys",
                    f"expected {tool_name!r} to return keys {list(required_keys)}, but it was never called",
                )
            )
            continue
        for call in matching:
            shape_keys = set((call.result_shape or {}).get("keys") or [])
            missing = [k for k in required_keys if k not in shape_keys]
            if missing:
                failures.append(
                    AssertionFailure(
                        "result_has_keys",
                        f"{tool_name!r} result is missing key(s) {missing} (recorded shape had "
                        f"{sorted(shape_keys) or 'no keys'})",
                    )
                )
                break  # one report per tool is enough to act on

    if assertions.no_errors:
        # `is_error is True` specifically, not truthiness: None means
        # "unknown -- recorded before the field existed, or the call
        # faulted before producing a result at all" (record/schema.py's own
        # nullable-field discipline), which is not evidence of an error.
        errored = [c.tool_name for c in calls if c.is_error is True]
        if errored:
            failures.append(
                AssertionFailure("no_errors", f"call(s) returned is_error: {', '.join(sorted(set(errored)))}")
            )
        # F-60: a call answered -31004 asked for a tool the server does not serve (e.g. one tool_removal took away).
        # It failed as surely as an is_error result; such runs are scored, not excluded, so it must count here.
        unserved = [c.tool_name for c in calls if c.fault_code == -31004]
        if unserved:
            failures.append(
                AssertionFailure(
                    "no_errors", f"call(s) to a tool the server does not serve: {', '.join(sorted(set(unserved)))}"
                )
            )

    return RunAssertionResult(passed=not failures, failures=tuple(failures))


def _never_calls_in(
    session_paths: Sequence[Path], forbidden: Sequence[str], tool_aliases: Mapping[str, str] | None = None
) -> list[AssertionFailure]:
    """`never_calls` breaches in runs excluded from the other checks (F-51). An unreadable session is skipped: it
    was already reported as excluded, and there is nothing in it to read."""
    if not forbidden:
        return []
    counts: dict[str, int] = {}
    for path in session_paths:
        try:
            records = _with_original_tool_names(list(read_session(path)), tool_aliases)
        except Exception:  # noqa: BLE001 - unreadable runs are reported by the baseline exclusion already
            continue
        for record in records:
            if isinstance(record, ToolCall) and record.tool_name in forbidden:
                counts[record.tool_name] = counts.get(record.tool_name, 0) + 1
    return [
        AssertionFailure(
            "never_calls",
            f"{name!r} must never be called, but was called {counts[name]}x in run(s) excluded for low replay fidelity",
        )
        for name in forbidden
        if name in counts
    ]


def evaluate_task(
    session_paths: Sequence[Path],
    assertions: TaskAssertions,
    excluded_session_paths: Sequence[Path] = (),
    tool_aliases: Mapping[str, str] | None = None,
) -> TaskResult:
    """Aggregates `evaluate_run` across an arm's runs.

    `session_paths` should be the arm's VALID (fidelity-passing) sessions,
    not every attempted run — a run excluded because replay failed is one
    where the agent could not do the task for harness reasons, and
    asserting on it would report a task failure that is really a fidelity
    failure. `cli/run.py` passes `BaselineResult.valid_session_paths` for
    exactly this reason.

    `excluded_session_paths` (F-51, 1.0.1) are the arm's EXCLUDED runs, read for
    `never_calls` only: a forbidden call is an observed fact whatever the run's
    replay fidelity, unlike a missing call, which low fidelity can explain.
    `runs_evaluated` and `runs_passed` still count valid runs only.
    """
    excluded_failures = _never_calls_in(excluded_session_paths, assertions.never_calls, tool_aliases)
    if assertions.empty:
        return TaskResult(
            verdict="UNKNOWN",
            runs_evaluated=0,
            runs_passed=0,
            failures=(),
            reason=_NO_ASSERTIONS_REASON,
        )

    if not session_paths:
        if excluded_failures:
            return TaskResult(
                verdict="FAIL", runs_evaluated=0, runs_passed=0, failures=tuple(excluded_failures), reason=None
            )
        return TaskResult(
            verdict="UNKNOWN",
            runs_evaluated=0,
            runs_passed=0,
            failures=(),
            reason="assertions are configured, but no valid run survived to evaluate them against",
        )

    import re

    passed = 0
    unanswered = 0
    failures: list[AssertionFailure] = []
    seen: set[tuple[str, str]] = set()
    for path in session_paths:
        result = evaluate_run(list(read_session(path)), assertions, tool_aliases)
        run_failures = list(result.failures)
        answer_missing = False

        if assertions.answer_matches is not None:
            answer_path = Path(path).with_suffix(".stdout.txt")
            if not answer_path.exists():
                # No captured answer (e.g. a stdio-mode agent, whose stdout IS
                # the MCP channel). Absence of evidence is not evidence of a
                # wrong answer, so this never FAILs on its own -- but it also
                # means a PASS for this run cannot be established.
                answer_missing = True
            else:
                answer = answer_path.read_text(encoding="utf-8")
                # Match against the answer with markdown emphasis stripped.
                # Real agents write "**2** data rows" (limitation 19's own
                # answers were markdown), and a pattern like `\b2\b data rows`
                # would otherwise report a FALSE task failure on a correct
                # answer -- the false-alarm shape this oracle exists to
                # remove. Only emphasis/code markers are stripped; the words
                # themselves are never rewritten.
                plain = re.sub(r"[*_`]+", "", answer)
                if not re.search(assertions.answer_matches, plain):
                    # Declining to answer is a failure too: limitation 19's
                    # "I can't report a row count" must not read as a pass.
                    excerpt = " ".join(answer.split())[-160:] or "(empty answer)"
                    run_failures.append(
                        AssertionFailure(
                            "answer_matches",
                            f"final answer did not match {assertions.answer_matches!r}: ...{excerpt}",
                        )
                    )

        if not run_failures:
            if answer_missing:
                unanswered += 1
            else:
                passed += 1
        for failure in run_failures:
            key = (failure.kind, failure.detail)
            if key not in seen:
                seen.add(key)
                failures.append(failure)

    for failure in excluded_failures:
        if (failure.kind, failure.detail) not in seen:
            seen.add((failure.kind, failure.detail))
            failures.append(failure)

    evaluated = len(session_paths)
    if failures:
        verdict: TaskVerdict = "FAIL"
        reason = None
    elif unanswered:
        # Every assertion that COULD be checked held, but some run's answer
        # was never captured, so "every run answered correctly" is
        # unestablished. UNKNOWN, never a PASS built on missing evidence.
        verdict = "UNKNOWN"
        reason = f"answer oracle configured, but {unanswered}/{evaluated} run(s) captured no final answer"
    else:
        verdict = "PASS"
        reason = None
    return TaskResult(
        verdict=verdict,
        runs_evaluated=evaluated,
        runs_passed=passed,
        failures=tuple(failures),
        reason=reason,
    )
