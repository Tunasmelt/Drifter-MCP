"""Baseline calibration (F-21), docs/SPEC.md §7/§8.

Runs a task N times (default `calibration.yaml`'s `baseline.repeats`) and
establishes what's *normal* for it before any mutation is active: the
dominant tool-call path, how often each variant occurs, and how much the
agent naturally wobbles run to run (`natural_variation`/`baseline_spread`
— F-23's later `effect_size = (deviation_rate − natural_variation) /
baseline_spread` reads these two values directly, so they're named and
computed here to match that formula's units, not renamed later).

Scope, deliberately: this module owns the aggregation/analysis logic only.
`run_once` is injected — the real subprocess agent adapter (F-34) and a
replay-serving proxy mode don't exist yet, and building them is its own
task with real architectural decisions (how a stdio-based agent gets
pointed at a replay-serving server) that aren't settled anywhere in
docs/SPEC.md yet. A future real `run_once` implementation plugs into this same
slot without this module's contract changing. Fidelity gating (F-22) and
effect-size scoring against a mutation arm (F-23) are separate, later
checklist items — not attempted here.

Explicit design change from docs/PHASES.md's original sketch (per
.drifter/GATE_STATUS's `gate_1_note`): the real-world null rate for
`SessionStart.environment.tool_manifest_hash` was never measured — the
Gate 1 trial that would have told us was skipped. So this module never
assumes the hash is populated. A run with a null hash is excluded from
the path/variant/natural_variation/baseline_spread computation and
reported separately, with a reason — never silently treated as if its
fingerprint matched everything (which would be exactly the "field
populated with a plausible-but-wrong value" bug pattern CLAUDE.md's
testing-discipline note warns about, just with "unpopulated" standing in
for "populated").

Second exclusion reason, added once `run_once` had a real implementation
to fail (cli/subprocess_adapter.py's `make_run_once`, wired for the
first time in the integration test this exclusion path was built
for): a repeat whose `run_once()` call itself raises — subprocess spawn
failure, an unresolved timeout, anything — is excluded the same way,
with its own distinct reason, rather than letting the exception
propagate out of `run_baseline` and abort the whole run, discarding
every already-successful repeat. Same principle as the null-hash case:
a single flaky repeat degrades `valid_runs`, it doesn't nuke the run.
`ExcludedRun.session_id`/`.path` are `None` for this reason specifically
— there is no session to point at when `run_once` never produced one.

Third exclusion reason — fidelity gating (docs/SPEC.md §7/§8, DEC-020, F-22),
now implemented since a real replay-served pipeline exists to gate. Per-run
fidelity is `_run_fidelity`'s own `(exact_hits + semantic_weight *
semantic_hits) / total_attempted_calls` — docs/SPEC.md §7's formula, minus
the still-unbuilt `inverse` term (F-12). Originally shipped tier-blind (a
plain `fault is False` hit ratio); F-15's remaining gap (a semantic HIT
resolving identically to an exact one at the wire level, so it counted as a
full 1.0-weight hit) is now closed — `record/schema.py`'s `ToolCall` gained
a `match_tier` field, set by `replay/replay_proxy.py`'s `on_call_tool` via
the same private-marker-key pattern `SYNTHETIC_RESULT_MARKER_KEY` already
used for `result_provenance`, so the served session's own records now carry
which tier resolved each call. A confirmed hit with `match_tier is None`
(a record from before this field existed) is treated as `"exact"`, not
unknown — see `ToolCall.match_tier`'s own docstring for why that's the
verified-correct reading of old data, not an assumption.

STOP-AND-CHECK done before writing this, not assumed: does a replay MISS
or FAULT actually reach the recorded session as a `ToolCall` at all, or
does the recorder's write path silently drop it (no `CallToolResult` to
build one from)? Read `record/writer.py`'s `observe()`/`_write_tool_call*`
branch structure directly — a `JSONRPCError` response for a `tools/call`
already routes to `_write_tool_call_fault`, writing a real `ToolCall`
with `fault=True`, `result_shape=None` (added v1.0.10, per docs/CHANGELOG.md,
and already exercised by `tests/replay/test_replay_proxy.py`'s
`test_on_message_lets_sessionrecorder_produce_a_valid_new_session`,
which asserts the MISS call IS recorded with `fault=True`). So the
denominator here is NOT silently missing every miss — no prerequisite
writer.py fix was needed.

`calibration.fidelity_floor` (0.70) already existed in `calibration.yaml`
as an unconsumed constant — same situation `idle_gap_seconds` was in
before Gate 1 Prompt 6 actually read it. This module is now the first
reader. `calibration.fidelity_flag_threshold` (0.90) also already exists;
docs/SPEC.md §8's table describes a fuller three-tier scheme (below floor:
excluded; between floor and flag_threshold: included but flagged
degraded; at/above flag_threshold: clean) — only the floor-based
exclusion is built here. The "flagged but included" middle tier is a
real, documented gap left for a later prompt, not silently built or
silently dropped.

`baseline_fidelity` (mean fidelity across valid, non-excluded runs) is
subject to the exact same truthiness trap `has_data` was added to catch
for `natural_variation`/`baseline_spread`: a genuinely low, real
fidelity (say `0.1`, a run that mostly missed) is Python-truthy but so
is a *high* one, and a fidelity of exactly `0.0` is Python-falsy but
fully real (every call missed, still a valid measurement, not "unknown
fidelity"). `has_data`/`valid_runs == 0` is what actually distinguishes
"never computed" (`None`) from "computed, and it's bad" (`0.0`) — same
rule as the other three aggregate fields, checked explicitly here rather
than assumed safe because it "returns a float."

Execution/analysis split (F-36, `drifter score`, Gate 2's actual exit
test): docs/SPEC.md §5's architecture diagram already draws this as a hard
line ("above: costs money, has side effects / below: free, instant,
repeatable") — `drifter score` re-analyzes already-recorded session
JSONL with zero new agent execution. STOP-AND-CHECK before building
that command found this line was NOT yet a real function boundary in
code: `run_baseline` only ever computed dominant_path/
natural_variation/baseline_fidelity/exclusions as a side effect of
calling `run_once` itself — there was no way to hand it a list of
session paths that already exist on disk and get the same analysis
back, decoupled from execution. `aggregate_baseline_runs` below is that
extraction: the pure analysis core, taking only paths, never touching
`run_once`. `run_baseline` is now a thin wrapper — call `run_once`
`repeats` times, collect the paths (or a `run_once raised` exclusion
per failure, unchanged from before), delegate to
`aggregate_baseline_runs`. Same reads for the same reasons — this
function had no behavior change from the extraction, confirmed by the
full existing test suite passing unmodified against the new structure.

`aggregate_baseline_runs` also gained a fourth exclusion reason that
`run_baseline`'s original inline loop never needed: a session PATH that
exists but fails to read (`read_session` raises, or the file has no
`SessionStart` record at all) — plausible for `drifter score`, which
reads whatever `*.jsonl` files happen to sit in a directory, in a way
it never was for `run_baseline`, which only ever saw paths its own
`run_once` had just produced. Same exclude-not-crash treatment as the
other three; distinct reason string, `session_id`/`path=None`/the given
path respectively where each is knowable.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from mcp_drifter.record.calibration import Calibration, load_calibration
from mcp_drifter.record.reader import read_session
from collections import Counter

from mcp_drifter.record.fingerprint import compute_fingerprint, diff_environments, normalize_scopes
from mcp_drifter.record.schema import Environment, SessionEnd, SessionStart, ToolCall

_NULL_HASH_REASON = "tool_manifest_hash is null"
_NO_TASK_ATTEMPT_REASON = (
    "no task attempt: the run completed without a tool call or a final answer "
    "(a connectivity probe, not a zero-tool task)"
)


def _incomplete_run_reason(end: SessionEnd) -> str:
    """docs/PHASES.md R1: a run that crashed, timed out or was interrupted is
    not evidence about the task, whatever it managed to record first."""
    code = f" (exit code {end.exit_code})" if end.exit_code is not None else ""
    return f"run {end.run_outcome}{code}"


def _run_once_failed_reason(exc: Exception) -> str:
    return f"run_once raised: {exc}"


def _fidelity_excluded_reason(fidelity: float, floor: float) -> str:
    return f"fidelity {fidelity:.2f} below floor {floor:.2f}"


def _unreadable_session_reason(exc: Exception) -> str:
    # str(exc) is empty for a bare StopIteration -- exactly what
    # `next(...)` raises reading an empty/truncated file with no
    # SessionStart record at all (confirmed live: cli/score.py run
    # against .drifter/runs/ hit real zero-byte session files there,
    # from claude mcp get/health-check connections polluting the corpus
    # -- see this project's own memory of that finding). A blank reason
    # string is a useless diagnostic for exactly the case that actually
    # occurs in practice, so fall back to the exception type plus a
    # concrete hint rather than an empty message.
    detail = str(exc) or f"{type(exc).__name__} (e.g. an empty or truncated file with no SessionStart record)"
    return f"session unreadable: {detail}"


@dataclass(frozen=True)
class ExcludedRun:
    """One baseline repeat excluded from the computation, and why.

    Four distinct reasons currently reach here. `session_id`/`path` are
    only meaningful when a session was actually identified: `None` for
    `run_once raised` (no session was ever produced) and for
    `session unreadable` when even the path's own SessionStart couldn't
    be read (`path` is still set there — the path is known, just not
    what's in it).
    """

    session_id: str | None
    path: Path | None
    reason: str
    # F-51 (1.0.1): True only for a run excluded because its replay fidelity fell below the floor, i.e. a run that
    # left the recorded path. The exclusion-asymmetry guard counts these and nothing else: a null hash, an
    # unattempted task or a crash says nothing about what the mutation did to the agent.
    low_fidelity: bool = False
    # F-54: the environment a low-fidelity run was recorded in (manifest hash corrected from SessionEnd as for valid
    # runs), so the rule counts only those from the arm's reference environment. None for every other exclusion.
    environment: Environment | None = None


@dataclass(frozen=True)
class BaselineResult:
    task_id: str
    total_runs: int

    # Computed over `valid_runs` (runs that passed every exclusion check:
    # non-null tool_manifest_hash, run_once didn't raise, fidelity at or
    # above calibration.fidelity_floor) only. All five are None (or {}
    # for variant_frequencies) exactly when valid_runs == 0 — confirmed
    # by construction (see run_baseline's two return statements), not
    # just by convention.
    #
    # DO NOT check these fields' truthiness to ask "is there data" —
    # `dominant_path` can genuinely be `()` (every valid run called no
    # tools), `natural_variation`/`baseline_spread` can genuinely be
    # `0.0` (a perfectly stable baseline — the *best* real outcome, not
    # an edge case), and `baseline_fidelity` can genuinely be `0.0` too
    # (every surviving call missed — still a real, computed measurement,
    # not "fidelity unknown"). All four are Python-falsy, identically to
    # `None`. `if not result.dominant_path:` silently conflates "no
    # data" with "real answer, perfectly stable/fully missed." Check
    # `valid_runs == 0` (or the `has_data` property below), or use
    # `is None` explicitly — never bare truthiness.
    valid_runs: int
    dominant_path: tuple[str, ...] | None
    variant_frequencies: dict[tuple[str, ...], int]
    natural_variation: float | None
    baseline_spread: float | None
    baseline_fidelity: float | None

    # Runs excluded from the computation above, and why. Never silently
    # dropped — see this module's docstring.
    excluded_runs: list[ExcludedRun] = field(default_factory=list)

    # Replay-provenance breakdown across every ToolCall in the VALID runs
    # only (matching baseline_fidelity's own "computed over valid_runs"
    # scope) -- counts, not percentages, so a report can compute its own
    # denominator rather than trusting a pre-divided float. Keys are
    # "exact"/"inverse"/"semantic" (docs/SPEC.md §7's three replay tiers,
    # all reachable as of F-12/F-40), "synthetic" (tool_addition's fixed
    # placeholder responses, excluded from fidelity itself but real calls
    # that happened), and "unresolved" (a replay MISS or protocol fault --
    # see `_run_fidelity`'s own docstring for why these can't be told
    # apart from each other by this field alone). `None` exactly when
    # `valid_runs == 0`, same convention as the other fields above.
    provenance_breakdown: dict[str, int] | None = None

    # Request-match TIER across every confirmed hit in the valid runs, counted
    # independently of where the response content came from. The provenance
    # breakdown above files an authored body under `authored_fixture` before
    # looking at the tier, so a mutated arm whose agent sent the renamed
    # parameter (`inverse`) read identically to one that changed nothing
    # (docs/SPEC.md §15 limitations 21/22). Keys "exact"/"inverse"/"semantic".
    # Misses, faults and synthesized responses carry no tier and are not
    # counted. `None` exactly when `valid_runs == 0`.
    match_tier_breakdown: dict[str, int] | None = None

    # The sessions that actually counted — every run that passed all
    # exclusion checks, in run order. Added for F-24's task assertions,
    # which must be evaluated ONLY over valid runs: a run excluded because
    # replay fidelity collapsed is one where the agent couldn't do the task
    # for harness reasons, and asserting on it would report a task failure
    # that is really a fidelity failure. Empty (not None) when nothing was
    # valid — unlike the statistics above, "no valid sessions" and "an
    # empty list of them" are the same fact here, with no third state to
    # distinguish.
    valid_session_paths: tuple[Path, ...] = ()

    # docs/PHASES.md R2: the environment every valid run in this arm shares --
    # the arm's most common environment (agent identity, model name, server
    # versions, manifest hash), ties broken by first appearance. Sessions that
    # differ from it are excluded with the differing fields named. `None`
    # exactly when no session survived the checks before this one.
    reference_environment: Environment | None = None

    @property
    def has_data(self) -> bool:
        """The one unambiguous "was anything computed" signal — prefer
        this (or `valid_runs == 0`) over checking dominant_path/
        natural_variation/baseline_spread/baseline_fidelity's
        truthiness, which conflates "no data" with a real-but-empty/zero
        answer. See the field comments above.
        """
        return self.valid_runs > 0

    @property
    def low_fidelity_runs(self) -> int:
        """Runs excluded for falling below the fidelity floor (F-51); other exclusion reasons are not counted."""
        return sum(1 for r in self.excluded_runs if r.low_fidelity)

    @property
    def fingerprint_warning(self) -> str | None:
        """A ready-to-surface warning string, or None if every repeat
        contributed. Whoever reads a BaselineResult should not have to
        re-derive this from excluded_runs by hand to notice some repeats
        weren't counted. Name kept from when null-hash exclusion was the
        only reason; now covers any exclusion reason (see ExcludedRun),
        each repeat identified by session_id where one exists, or its
        reason alone when it doesn't (run_once itself failed)."""
        if not self.excluded_runs:
            return None
        details = ", ".join(
            f"{r.session_id} ({r.reason})" if r.session_id is not None else r.reason for r in self.excluded_runs
        )
        return f"{len(self.excluded_runs)} of {self.total_runs} run(s) excluded: {details}"


def _tool_path(records: list, tool_aliases: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """The ordered sequence of tool names called in a session — docs/SPEC.md
    §8's "path" (e.g. the report format's `search → get_customer →
    create_invoice`). Whole-session, not per-trajectory: a baseline run
    is one task, one session, so there's no need to segment further here.

    A call answered -31004 (a tool the served manifest does not have, e.g. one
    tool_removal took away, F-60) never reached a tool, so it is not a step on
    the path: counting it kept an agent that only ever hit the removed tool on
    the path of interest, and Behavior read it as unaffected.
    """
    aliases = tool_aliases or {}
    # F-61: a tool renamed by tool_rename is read under its original name (`tool_aliases`, {new: old}), so an agent
    # that follows the rename took the same path as the corpus.
    return tuple(
        aliases.get(r.tool_name, r.tool_name) for r in records if isinstance(r, ToolCall) and r.fault_code != -31004
    )


def _run_fidelity(records: list, semantic_weight: float = 1.0) -> float:
    """`(exact_hits + inverse_hits + semantic_weight * semantic_hits) /
    total_attempted_calls` for one session's ToolCall records — docs/SPEC.md
    §7's formula, in full as of F-12/F-40 (both `exact` and `inverse` are
    now reachable). `fault is False` is the only "confirmed hit" signal —
    a replay MISS or a replayed protocol fault are both recorded as
    `fault=True` (replay_proxy.py's own deliberate, documented choice:
    both look identical on the wire, so both are recorded identically),
    and `fault is None` (a legacy pre-v1.0.10 corpus, not something a
    freshly replay-served run ever produces) is treated as "not a
    confirmed hit" too — conservative, matching this project's nullable-
    field discipline rather than assuming an unknown fault status was fine.

    Among confirmed hits, `match_tier` (F-13/F-15, docs/CHANGELOG.md) decides
    the weight: `"exact"` and `"inverse"` are both full weight (1.0) —
    docs/SPEC.md §7's own formula groups them together, since an inverse
    resolution recovers the exact original recorded call under a known,
    deterministic transformation rather than approximating it, so it
    carries the same confidence as an exact hit despite being tracked as
    its own tier for reporting (`BaselineResult.provenance_breakdown`).
    `"semantic"` gets `semantic_weight` (`calibration.yaml`'s
    `semantic_weight`, 0.8 by default — passed in by the caller, not read
    from calibration directly, matching this function's existing "caller
    owns configuration" shape). `match_tier is None` on a confirmed hit is
    treated as `"exact"`, NOT as unknown/excluded — see `ToolCall.
    match_tier`'s own docstring: every tier besides `"exact"` postdates
    this field's own introduction, so a confirmed hit recorded before the
    field existed structurally cannot have been anything but an exact-tier
    hit. This is the one nullable-field case in this project where `None`
    does NOT mean "conservatively treat as unknown" — confirmed by
    `tests/evaluate/test_baseline.py`'s
    `test_a_pre_field_hit_with_no_recorded_tier_is_treated_as_exact_not_unknown`.

    Calls with `result_provenance == "synthetic"` (F-17's tool_addition,
    F-14-scoped) are excluded from this computation entirely — docs/SPEC.md
    §7's own text: "tool_addition calls are excluded from the fidelity
    denominator (no prior recording can exist by definition) and
    reported separately." They're neither a hit nor a miss for THIS
    purpose; counting them either way would misrepresent what fraction
    of the session's genuinely-checkable calls actually matched a real
    recording.

    A run with zero remaining (non-synthetic) ToolCall records — either
    no calls at all, or every call was to a tool_addition-injected tool
    — gets fidelity 1.0, vacuously: there are no unfaithful calls among
    what's being measured, matching the existing "empty path is a valid
    variant" precedent.
    """
    # -31003 is a served-contract rejection: replay answered correctly and
    # the agent may recover on a later attempt. It is contract-compliance
    # evidence, not a replay-availability miss, so it is outside this metric.
    # -31004 (a call to a tool the served manifest does not have, e.g. one
    # tool_removal took away, F-60) is the same kind of answer: it is what the
    # real server would say, so it is outside this metric too.
    calls = [
        r for r in records
        if isinstance(r, ToolCall)
        and r.result_provenance != "synthetic"
        and r.fault_code not in (-31003, -31004)
    ]
    if not calls:
        return 1.0
    weighted_hits = 0.0
    for c in calls:
        # F-14: a synthesized miss answered on the wire, so it carries
        # fault=False -- the same signal a genuine hit carries. Guarded
        # explicitly and BEFORE the fault check, because without this it
        # would score as a full-weight hit and drive fidelity UP in exact
        # proportion to how badly replay was failing. It stays in `calls`
        # (and so in the denominator) on purpose: it is a miss, not an
        # exclusion. See tests/evaluate/test_synthetic_miss_fidelity.py.
        if c.result_provenance == "synthetic_miss":
            continue
        if c.fault is not False:
            continue
        weighted_hits += semantic_weight if c.match_tier == "semantic" else 1.0
    return weighted_hits / len(calls)


_PROVENANCE_BUCKETS = ("exact", "inverse", "semantic", "authored_fixture", "synthetic", "synthetic_miss", "unresolved")


def _provenance_counts(records: list) -> dict[str, int]:
    """Categorizes every `ToolCall` in `records` into exactly one of
    `BaselineResult.provenance_breakdown`'s six buckets — see that
    field's own docstring for what each means. Synthetic calls are
    checked first since `result_provenance` and `match_tier` are
    otherwise independent fields (a synthetic call has no `match_tier`
    at all — it never went through `ReplayStore.lookup`)."""
    counts = dict.fromkeys(_PROVENANCE_BUCKETS, 0)
    for call in records:
        if not isinstance(call, ToolCall):
            continue
        if call.result_provenance == "synthetic":
            counts["synthetic"] += 1
        # F-14: checked before the fault branch for the same reason
        # `_run_fidelity` guards it first -- a synthesized miss carries
        # fault=False and would otherwise land in `exact`. Reported in
        # its own bucket rather than folded into `unresolved`, since
        # "replay answered with a fabricated shape" and "the call
        # hard-failed" are different operational facts.
        elif call.result_provenance == "synthetic_miss":
            counts["synthetic_miss"] += 1
        # Authored bodies get their own bucket (docs/SPEC.md §15 limitation 20).
        # The REQUEST matched a real recorded key exactly -- the loader
        # refuses anything else -- so this still counts toward request-match
        # coverage in `_run_fidelity`. But the CONTENT was hand-written, not
        # recorded, and filing it under `exact` printed "exact 100%" for a run
        # served entirely from authored responses.
        elif call.result_provenance == "authored_fixture":
            counts["authored_fixture"] += 1
        elif call.fault is not False:
            counts["unresolved"] += 1
        elif call.match_tier == "semantic":
            counts["semantic"] += 1
        elif call.match_tier == "inverse":
            counts["inverse"] += 1
        else:
            counts["exact"] += 1
    return counts


_MATCH_TIERS = ("exact", "inverse", "semantic")


def _match_tier_counts(records: list) -> dict[str, int]:
    """Counts confirmed hits by request-match tier, whatever their content
    provenance. A hit is `fault is False` and not synthesized; `match_tier is
    None` on a hit is `exact`, for the same pre-field reason `_run_fidelity`
    gives."""
    counts = dict.fromkeys(_MATCH_TIERS, 0)
    for call in records:
        if not isinstance(call, ToolCall) or call.fault is not False:
            continue
        if call.result_provenance in ("synthetic", "synthetic_miss"):
            continue
        tier = call.match_tier if call.match_tier in _MATCH_TIERS else "exact"
        counts[tier] += 1
    return counts


def _merge_provenance_counts(counts_list: list[dict[str, int]]) -> dict[str, int]:
    merged = dict.fromkeys(_PROVENANCE_BUCKETS, 0)
    for counts in counts_list:
        for key, value in counts.items():
            merged[key] += value
    return merged


def _environment_signature(environment: Environment) -> tuple:
    """The cohort key. F-46: the auth type and the granted scopes are part of it, because a server may list
    different tools under different grants. `None` (no auth: legacy and new unauthenticated agree), `None`
    scopes (an UNKNOWN grant) and `()` (a known empty grant) are three distinct keys."""
    scopes = normalize_scopes(environment.granted_scopes)
    return (
        environment.agent_identity,
        environment.model_name,
        tuple(sorted(environment.server_versions.items())),
        environment.tool_manifest_hash,
        environment.auth_type,
        None if scopes is None else tuple(scopes),
    )


def aggregate_baseline_runs(
    task_id: str,
    session_paths: Sequence[Path],
    calibration: Calibration | None = None,
    pre_excluded: Sequence[ExcludedRun] = (),
    tool_aliases: Mapping[str, str] | None = None,
) -> BaselineResult:
    """The pure analysis core (docs/SPEC.md §5's "below the line": free,
    instant, repeatable, zero execution). Computes a `BaselineResult`
    entirely from already-existing session JSONL paths on disk — no
    `run_once`, no subprocess, no proxy, no execution of any kind. This
    is what `cli/score.py`'s `drifter score` calls directly, re-
    analyzing already-recorded data with zero new agent execution, per
    F-36's "Done when" (docs/PHASES.md's Gate 2 exit test).

    `pre_excluded` carries exclusions that happened *before* a session
    even existed — today, only `run_baseline`'s "run_once raised" case.
    Passed through untouched so `run_baseline` can still report those
    without this function knowing anything about `run_once`.
    `total_runs` is `len(session_paths) + len(pre_excluded)` — every
    attempted run is either a path handed in here, or already accounted
    for in `pre_excluded`.
    """
    calibration = calibration or load_calibration()
    total_runs = len(session_paths) + len(pre_excluded)

    valid_paths: list[tuple[str, ...]] = []
    valid_fidelities: list[float] = []
    valid_provenance_counts: list[dict[str, int]] = []
    valid_tier_counts: list[dict[str, int]] = []
    valid_session_paths: list[Path] = []
    excluded_runs: list[ExcludedRun] = list(pre_excluded)
    candidates: list[tuple[Path, str, Environment, list, float]] = []

    for session_path in session_paths:
        try:
            records = list(read_session(session_path))
            session_start = next(r for r in records if isinstance(r, SessionStart))
        except Exception as exc:
            excluded_runs.append(
                ExcludedRun(session_id=None, path=session_path, reason=_unreadable_session_reason(exc))
            )
            continue

        # R1: SessionEnd is absent from every session recorded before it
        # existed; each check below applies only when the field was recorded.
        session_end = next((r for r in records if isinstance(r, SessionEnd)), None)
        if session_end is not None and session_end.run_outcome in ("crashed", "timeout", "interrupted"):
            excluded_runs.append(
                ExcludedRun(session_id=session_start.session_id, path=session_path, reason=_incomplete_run_reason(session_end))
            )
            continue

        # Limitation 14: the hash may have arrived after SessionStart was written.
        manifest_hash = session_start.environment.tool_manifest_hash or (
            session_end.tool_manifest_hash if session_end is not None else None
        )
        if manifest_hash is None:
            excluded_runs.append(
                ExcludedRun(session_id=session_start.session_id, path=session_path, reason=_NULL_HASH_REASON)
            )
            continue

        # Limitation 12: only an explicit False excludes; unknown keeps the old behaviour.
        if (
            session_end is not None
            and session_end.task_attempted is False
            and not any(isinstance(r, ToolCall) for r in records)
        ):
            excluded_runs.append(
                ExcludedRun(session_id=session_start.session_id, path=session_path, reason=_NO_TASK_ATTEMPT_REASON)
            )
            continue

        environment = session_start.environment
        if environment.tool_manifest_hash != manifest_hash:
            # SessionStart is append-only. Recompute the comparison identity
            # when SessionEnd is the source of the recorded manifest hash.
            fingerprint = compute_fingerprint(
                environment.agent_identity, environment.model_name, environment.server_versions,
                manifest_hash, environment.auth_type, environment.granted_scopes,
            )
            environment = environment.model_copy(update={
                "tool_manifest_hash": manifest_hash, "fingerprint": fingerprint,
            })

        fidelity = _run_fidelity(records, semantic_weight=calibration.semantic_weight)
        if fidelity < calibration.fidelity_floor:
            excluded_runs.append(
                ExcludedRun(
                    session_id=session_start.session_id,
                    path=session_path,
                    reason=_fidelity_excluded_reason(fidelity, calibration.fidelity_floor),
                    low_fidelity=True,
                    environment=environment,
                )
            )
            continue
        candidates.append((session_path, session_start.session_id, environment, records, fidelity))

    # docs/PHASES.md R2 (limitation 18, open finding): fingerprints were
    # recorded but never enforced, so sessions from different agents, models
    # or experiments aggregated into one arm without comment.
    reference_environment: Environment | None = None
    if candidates:
        signatures = [_environment_signature(env) for _, _, env, _, _ in candidates]
        counts = Counter(signatures)
        reference_signature = next(s for s in signatures if counts[s] == max(counts.values()))
        reference_index = signatures.index(reference_signature)
        reference_environment = candidates[reference_index][2]
        reference_session = candidates[reference_index][1]
        for (session_path, session_id, environment, records, fidelity), signature in zip(candidates, signatures):
            if signature != reference_signature:
                excluded_runs.append(
                    ExcludedRun(
                        session_id=session_id,
                        path=session_path,
                        reason=(
                            f"environment differs from this arm's reference session {reference_session}: "
                            + "; ".join(diff_environments(environment, reference_environment))
                        ),
                    )
                )
                continue
            valid_paths.append(_tool_path(records, tool_aliases))
            valid_fidelities.append(fidelity)
            valid_provenance_counts.append(_provenance_counts(records))
            valid_tier_counts.append(_match_tier_counts(records))
            valid_session_paths.append(session_path)

    if not valid_paths:
        return BaselineResult(
            task_id=task_id,
            total_runs=total_runs,
            valid_runs=0,
            dominant_path=None,
            variant_frequencies={},
            natural_variation=None,
            baseline_spread=None,
            baseline_fidelity=None,
            excluded_runs=excluded_runs,
            provenance_breakdown=None,
        )

    variant_frequencies: dict[tuple[str, ...], int] = {}
    for path in valid_paths:
        variant_frequencies[path] = variant_frequencies.get(path, 0) + 1
    # Most frequent wins; ties broken by first-seen order (dict insertion
    # order over valid_paths, which is run order) — deterministic and
    # traceable back to which run set it, not an arbitrary hash order.
    dominant_path = max(variant_frequencies, key=lambda p: variant_frequencies[p])

    # natural_variation: fraction of valid runs that deviated from the
    # dominant path (a rate, 0..1 — same unit F-23's deviation_rate will
    # later use, so the two are directly comparable). baseline_spread:
    # population stdev of that same per-run binary indicator, i.e. how
    # much the deviation rate itself varies — the denominator that turns
    # a future (deviation_rate - natural_variation) difference into an
    # effect size rather than a bare rate difference.
    deviated = [0 if path == dominant_path else 1 for path in valid_paths]
    natural_variation = statistics.mean(deviated)
    baseline_spread = statistics.pstdev(deviated)

    baseline_fidelity = statistics.mean(valid_fidelities)

    return BaselineResult(
        task_id=task_id,
        total_runs=total_runs,
        valid_runs=len(valid_paths),
        dominant_path=dominant_path,
        variant_frequencies=variant_frequencies,
        natural_variation=natural_variation,
        baseline_spread=baseline_spread,
        baseline_fidelity=baseline_fidelity,
        excluded_runs=excluded_runs,
        provenance_breakdown=_merge_provenance_counts(valid_provenance_counts),
        match_tier_breakdown={t: sum(c[t] for c in valid_tier_counts) for t in _MATCH_TIERS},
        valid_session_paths=tuple(valid_session_paths),
        reference_environment=reference_environment,
    )


def run_baseline(
    task_id: str,
    run_once: Callable[[], Path],
    repeats: int | None = None,
    calibration: Calibration | None = None,
    tool_aliases: Mapping[str, str] | None = None,
) -> BaselineResult:
    """Runs `task_id` `repeats` times via `run_once` (each call must
    return the path to that run's session JSONL), then delegates to
    `aggregate_baseline_runs` for the analysis. `repeats` defaults to
    `calibration.yaml`'s `baseline.repeats` when not given explicitly,
    matching `record/writer.py`'s existing `calibration or
    load_calibration()` pattern.

    Thin execution wrapper only — see `aggregate_baseline_runs` for the
    actual aggregation logic and the execution/analysis split this
    function's extraction was built to support.
    """
    calibration = calibration or load_calibration()
    if repeats is None:
        repeats = calibration.baseline.repeats

    session_paths: list[Path] = []
    pre_excluded: list[ExcludedRun] = []
    for _ in range(repeats):
        try:
            session_paths.append(run_once())
        except Exception as exc:
            pre_excluded.append(ExcludedRun(session_id=None, path=None, reason=_run_once_failed_reason(exc)))

    return aggregate_baseline_runs(
        task_id, session_paths, calibration=calibration, pre_excluded=pre_excluded, tool_aliases=tool_aliases
    )
