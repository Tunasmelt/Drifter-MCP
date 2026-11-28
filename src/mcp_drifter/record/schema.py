"""Record schema for Drifter session logs (docs/SPEC.md §6).

One JSONL file per session; every line is one of the record models below,
disambiguated by `record_type`. `schema_version` is stamped on every record
so `record/reader.py` can validate compatibility as the schema evolves.

Field-inclusion rule (docs/SPEC.md §6): a field is recorded only if it cannot be
derived later from what *is* recorded. The fields below marked "cannot be
added retroactively" are the exception list from docs/SPEC.md §6 — they exist in
full now even though the logic that populates most of them doesn't land
until later gates (F-05 environment fingerprinting, F-08 data-flow
references, F-26 tool risk classification, F-21/F-22 baseline fidelity).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_serializer

RecordSchemaVersion = Literal["0.1", "1.0"]
SCHEMA_VERSION: RecordSchemaVersion = "1.0"

RiskLevel = Literal[
    "unknown",
    "read_only_local",
    "read_only_external",
    "reversible_write",
    "irreversible_write",
    "destructive",
]

ClassificationSource = Literal[
    "mcp_annotation",
    "heuristic",
    "observed_behavior",
    "user_override",
    # F-26 (docs/CHANGELOG.md): none of the four tiers above produced a
    # confident answer -- distinct from "heuristic," which means the
    # heuristic tier DID produce one. Labeling an unresolved "unknown"
    # classification as "heuristic" would claim a tier ran and answered
    # when none did, exactly the "plausible but wrong value" pattern
    # CLAUDE.md's testing-discipline note warns against.
    "unresolved",
]

# "synthetic" is F-17 tool_addition's placeholder: a mutation-injected
# tool that CANNOT have a prior recording, and so is excluded from the
# fidelity denominator entirely (docs/SPEC.md §7).
#
# "synthetic_miss" is F-14's general synthesis, and is deliberately a
# SEPARATE value rather than a reuse: a general miss is a call that
# could have had a recording and did not, so it counts in the
# denominator as a miss. Collapsing the two would let a run that missed
# every call exclude every call, compute fidelity 1.0 vacuously, and
# clear the floor on no evidence -- the DEC-027 defect via a new route.
# See tests/evaluate/test_synthetic_miss_fidelity.py.
ResultProvenance = Literal["real", "synthetic", "synthetic_miss", "authored_fixture"]

# A private key a synthetic-response producer (e.g. replay_proxy.py's
# tool_addition support, F-14-scoped-to-tool_addition) can set on the
# raw `result` dict it hands to SessionRecorder.observe() ONLY -- never
# sent to the actual connecting agent (see replay_proxy.py's on_call_tool,
# which builds two separate dicts: a clean one returned on the wire, and
# a second, marker-carrying one passed to on_message for recording only).
# observe() strips this key before computing result_shape, so it never
# leaks into a recorded ToolCall's own shape as if it were a real field.
SYNTHETIC_RESULT_MARKER_KEY = "_drifter_result_provenance"

# docs/SPEC.md §7's three-tier replay key scheme -- all three now reachable
# (F-12/inverse-mutation, F-40's parameter_rename, docs/CHANGELOG.md).
# Duplicated here rather than imported from replay/replay_store.py's own
# MatchTier: record/ is upstream of replay/ in this project's module
# dependency order (CLAUDE.md), so schema.py cannot import from replay/
# without inverting that order. Keep both definitions in sync by hand if a
# fourth tier is ever built.
MatchTier = Literal["exact", "semantic", "inverse"]

# Same pattern as SYNTHETIC_RESULT_MARKER_KEY above, for the same reason:
# replay_proxy.py's on_call_tool knows which tier resolved a HIT
# (ReplayStore.lookup's return value), but the actual wire response sent
# to the connecting agent must stay a clean, ordinary CallToolResult --
# this marker only ever appears on the SEPARATE dict handed to on_message
# for recording, never on the real one returned to the agent.
MATCH_TIER_MARKER_KEY = "_drifter_match_tier"

SegmentationMethod = Literal["trace_context", "heuristic"]


class Environment(BaseModel):
    """Agent/model/server identity for one session (F-05)."""

    model_config = ConfigDict(extra="allow")

    agent_identity: str | None = None
    model_name: str | None = None
    server_versions: dict[str, str] = {}
    tool_manifest_hash: str | None = None
    # Hash of the fields above. Cannot be added retroactively — recomputing
    # it later would require re-deriving identity from data we chose not to
    # keep once shape-only redaction has already applied.
    fingerprint: str | None = None
    # F-46 (docs/SPEC.md §6, "Fingerprint evolution"). THREE states, never collapsed:
    #   auth_type None                  no auth fields written at all: every pre-0.3.0 session and every session
    #                                   against an unauthenticated server (provably unauthenticated, not unknown);
    #   auth_type set, scopes a list    a KNOWN grant, possibly the empty list;
    #   auth_type set, scopes None      an UNKNOWN grant (an opaque static bearer token), written as an explicit null.
    # Never a token, secret or code: the type and the scope NAMES only.
    auth_type: str | None = None
    granted_scopes: list[str] | None = None

    @model_serializer(mode="wrap")
    def _omit_auth_when_unauthenticated(self, handler):
        data = handler(self)
        if self.auth_type is None:
            # Absent, not null, so a 0.3.0 recording of an unauthenticated server is byte-identical to a 0.2.0 one.
            data.pop("auth_type", None)
            data.pop("granted_scopes", None)
        return data


class ToolDescriptor(BaseModel):
    """One tool as it appeared in a `tools/list` response."""

    model_config = ConfigDict(extra="allow")

    name: str
    description: str
    input_schema: dict = {}
    # F-26 (docs/CHANGELOG.md): the tool's raw MCP annotations block from the
    # `tools/list` wire response (`readOnlyHint`/`destructiveHint`/
    # `idempotentHint`/`openWorldHint`), if the server sent one -- the input
    # to classification tier 1 (docs/SPEC.md §10). Cannot be added
    # retroactively: this is real wire data only ever available at the
    # moment `tools/list`'s response is observed, same class of field as
    # `timestamp`/`is_error` above. `None` means the server sent no
    # `annotations` key at all (a real, common case -- the field is
    # optional in the spec), not "unknown due to a schema gap"; a record
    # from before this field existed is indistinguishable from that at
    # read time, which is fine here specifically -- unlike `is_error`/
    # `fault`, nothing downstream needs to tell "genuinely absent" apart
    # from "recorded before this existed" for classification purposes,
    # since either way tier 1 has nothing to work with and falls through
    # to tier 2 identically.
    annotations: dict | None = None
    # F-14: the tool's declared `outputSchema` from the `tools/list` wire
    # response, if the server sent one -- what a synthesized miss response
    # is built from and validated against. Same class of field as
    # `annotations` above (real wire data, capturable only at the moment
    # tools/list is observed, never reconstructible afterward), and added
    # under the same schema-evolution procedure.
    #
    # Unlike `annotations`, the None-vs-{} distinction here IS load-bearing
    # downstream and must not be collapsed: `None` means "no output
    # contract known" (the server declared none, or the record predates
    # this field), while `{}` means the server explicitly sent an empty
    # schema. F-14 synthesizes structured content only for a real non-empty
    # schema; treating `None` as `{}` would let it claim a schema
    # conformance it never verified. See
    # tests/record/test_output_schema_field.py.
    output_schema: dict | None = None
    # F-26. Populated once policy/ exists; None at Gate 1.
    risk: RiskLevel | None = None
    classification_source: ClassificationSource | None = None


class DataFlowReference(BaseModel):
    """One argument value traced back to a prior call's result (F-08)."""

    model_config = ConfigDict(extra="allow")

    source_seq: int
    source_path: str
    target_path: str


class SessionStart(BaseModel):
    """First line of every session JSONL file."""

    model_config = ConfigDict(extra="allow")

    schema_version: RecordSchemaVersion = SCHEMA_VERSION
    record_type: Literal["session_start"] = "session_start"
    session_id: str
    seq: int
    started_at: str
    environment: Environment
    raw_frame_offset: int


class ToolsList(BaseModel):
    """One `tools/list` exchange.

    `tools_raw` (as declared by the real server) and `tools_served` (what
    the agent actually received) are both always recorded — at Gate 1,
    before mutate/ exists, they are identical, but the schema carries both
    from commit one since a mutated manifest can't be reconstructed later
    from the served version alone.
    """

    model_config = ConfigDict(extra="allow")

    schema_version: RecordSchemaVersion = SCHEMA_VERSION
    record_type: Literal["tools_list"] = "tools_list"
    session_id: str
    seq: int
    # ISO 8601 UTC, captured when the response was observed. Cannot be
    # added retroactively — see the note on ToolCall.timestamp below.
    timestamp: str
    server: str
    tools_raw: list[ToolDescriptor]
    tools_served: list[ToolDescriptor]
    raw_frame_offset: int


class ToolCall(BaseModel):
    """One `tools/call` request/response pair."""

    model_config = ConfigDict(extra="allow")

    schema_version: RecordSchemaVersion = SCHEMA_VERSION
    record_type: Literal["tool_call"] = "tool_call"
    session_id: str
    seq: int
    # ISO 8601 UTC, captured when the response was observed. Added in
    # Prompt 6 (docs/CHANGELOG.md) — F-07's idle-gap segmentation and F-28's
    # signature normalization both presuppose a per-call timestamp exists,
    # but docs/SPEC.md §6's original field list never named one. Genuinely
    # transient data: cannot be added retroactively to an already-recorded
    # call, so it belongs on this same list going forward.
    timestamp: str
    server: str
    tool_name: str
    arguments: dict = {}
    # Type/keys/length only — never the payload itself (F-02, F-04).
    result_shape: dict | None = None
    # Added in Prompt 8 (docs/CHANGELOG.md), for the same reason as `timestamp`:
    # F-10's error rate needs to know whether this specific call failed,
    # and `result_shape` deliberately never stores values — only type/keys/
    # length — so a result's `isError: true` (MCP's CallToolResult field;
    # SHOULD be how tool-execution failures are reported, per the SDK's own
    # docstring, rather than a protocol-level JSON-RPC error) would
    # otherwise be indistinguishable from `isError: false` once written.
    # Cannot be added retroactively — the boolean is gone the moment
    # result_shape is computed and the raw result is discarded.
    #
    # `| None`, deliberately, unlike `timestamp`'s plain `str`: `timestamp`
    # was added (Prompt 6) when no real recorded data existed anywhere to
    # protect. `is_error`/`duration_ms` are being added with a real weekly
    # trial imminent (docs/PHASES.md Gate 1's exit test), so a record written
    # before this field existed must still parse — `record/reader.py`
    # raising a raw pydantic ValidationError on old data, or a required
    # field silently coercing to a default, are exactly the two failure
    # modes CLAUDE.md's testing-discipline note warns about (a field
    # populated, or in this case *unpopulated*, with a value that reads as
    # legitimate). `None` here means either "unknown — recorded before this
    # field existed" OR "not applicable — this call is a `fault` (below):
    # it never produced a CallToolResult to read isError from at all." Both
    # render identically in `cli/stats.py` (excluded from error_rate's
    # denominator, never coerced to `False`/0) because both are genuinely
    # "can't say whether the tool itself succeeded" — not the same claim as
    # "the tool succeeded."
    is_error: bool | None = None
    # Milliseconds between this call's request being observed and its
    # response being observed, measured with a monotonic clock in
    # record/writer.py. Added in Prompt 8 alongside `is_error`, for F-10's
    # latency percentiles — `timestamp` alone can't serve this: it's an
    # ISO 8601 string with one-second resolution, far too coarse for a
    # typical tool-call round trip, and only one is recorded per call
    # rather than a request/response pair. Cannot be added retroactively:
    # the monotonic-clock delta only exists at the instant the response
    # arrives, mid-request. `| None` for the same backward-compatibility
    # reason as `is_error` above.
    duration_ms: float | None = None
    # Added in this prompt (docs/CHANGELOG.md), closing the exact gap the
    # is_error investigation surfaced: through v1.0.9, a `tools/call` that
    # failed at the protocol level (a JSON-RPC error response, not a
    # CallToolResult — record/writer.py's `observe()` JSONRPCError branch)
    # wrote no ToolCall record at all. No per-tool attribution was
    # possible for it, and it was invisible to `drifter stats` entirely —
    # the same "silently missing, not just wrong" shape as the is_error
    # gap, just for a different cause. `fault` marks this case.
    #
    # Deliberately a separate field from `is_error`, not a shared
    # "did-this-call-succeed" boolean: `is_error` is specifically
    # CallToolResult.isError — semantic, tool-reported, and often
    # legitimate business behavior (a filesystem `search` reporting no
    # matches). `fault` is transport/protocol-level — the call never got
    # far enough to produce a result at all. Conflating them into one
    # column would read a "no matches found" the same as a broken
    # connection; `cli/stats.py` reports them as separate columns for
    # exactly this reason.
    #
    # `| None`, default `None`, for the same backward-compatibility reason
    # as `is_error`/`duration_ms` (CHANGELOG v1.0.8) — verified directly,
    # not assumed, per the same investigation: a naive `fault: bool = False`
    # silently reports `fault_rate == 0.0` for a record that predates this
    # field, rather than the genuinely-unknown `None` it should be. See
    # tests/cli/test_stats.py's pre-fault-field test, written and shown to
    # fail against that naive version before this one replaced it.
    fault: bool | None = None
    # JSON-RPC error code for a protocol-level fault. Nullable for every
    # historical record written before this field existed. Replay uses this
    # to distinguish an agent's served-schema violation (-31003) from a real
    # replay miss or transport failure.
    fault_code: int | None = None
    # docs/PHASES.md R1: True for a tools/call whose request was seen but whose
    # response never arrived before the session closed (a hang, crash or
    # interrupt), written at close. False for every call that got an answer.
    # None for every record written before this field existed -- unknown, not
    # "answered".
    unanswered: bool | None = None
    result_provenance: ResultProvenance = "real"
    references: list[DataFlowReference] = []
    # Inverse mapping consumed by replay's F-12 key resolution when this
    # call was made under an active mutation. None at Gate 1 (mutate/
    # doesn't exist yet) but the field must exist now — the inverse can
    # only be captured at the moment the mutation was applied.
    mutation_inverse: dict | None = None
    # Which docs/SPEC.md §7 tier resolved this call during replay-serving
    # (F-13, docs/CHANGELOG.md) -- set only by replay/replay_proxy.py's
    # on_call_tool, via MATCH_TIER_MARKER_KEY, for a call that actually hit
    # against a ReplayStore. `None` covers three genuinely different cases,
    # deliberately not distinguished from each other by this field alone
    # (evaluate/baseline.py's fidelity weighting is what tells them apart,
    # using `fault` alongside this field): (1) a live-recorded session
    # (`drifter observe`, no replay involved at all -- there is no tier
    # concept here), (2) a call that MISSED or FAULTed during replay (no
    # HIT occurred, so no tier resolved it), (3) a HIT recorded before this
    # field existed. Case 3 is NOT the usual "genuinely unknown" nullable-
    # field case this project otherwise treats conservatively: every
    # `MatchTier` value besides "exact" postdates this field's own
    # introduction (semantic resolution, F-13, and this field, shipped
    # together), so a pre-existing `fault is False` record with
    # `match_tier is None` can ONLY have been an exact-tier hit when it was
    # recorded -- there was no other tier for it to have been. Verified
    # against this project's own history, not assumed: `replay_store.py`'s
    # `MatchTier` literally had no other value before this change.
    match_tier: MatchTier | None = None
    raw_frame_offset: int


class TrajectoryEnd(BaseModel):
    """Closes one segmented trajectory (F-06/F-07)."""

    model_config = ConfigDict(extra="allow")

    schema_version: RecordSchemaVersion = SCHEMA_VERSION
    record_type: Literal["trajectory_end"] = "trajectory_end"
    session_id: str
    seq: int
    # ISO 8601 UTC, when this trajectory was closed (see ToolCall.timestamp).
    timestamp: str
    trajectory_id: str
    call_seqs: list[int] = []
    segmentation_method: SegmentationMethod | None = None
    segmentation_confidence: float | None = None
    # F-21/F-22. Populated only for trajectories that are baseline-arm
    # runs, once evaluate/ exists; None otherwise.
    baseline_fidelity: float | None = None
    raw_frame_offset: int


RunOutcome = Literal["completed", "crashed", "timeout", "interrupted"]


class SessionEnd(BaseModel):
    """The last record of a session (docs/PHASES.md R1). Absent from every
    session recorded before it existed; every field but the envelope is
    nullable, so an unknown stays unknown.

    - `run_outcome` / `exit_code`: how the agent process ended, set only by a
      caller that ran it (the subprocess adapter). `observe` and
      `replay-serve` cannot know, and leave both None.
    - `task_attempted`: the agent made a tool call or produced a final answer.
      False only when a completed run did neither (a connectivity probe,
      limitation 12); None when it cannot be observed (stdio agents have no
      separate answer channel).
    - `tool_manifest_hash`: the manifest hash as known at close. SessionStart
      is append-only and may have been written before the first tools/list
      (limitation 14); this is the hash's late-arriving home.
    """

    model_config = ConfigDict(extra="allow")

    schema_version: RecordSchemaVersion = SCHEMA_VERSION
    record_type: Literal["session_end"] = "session_end"
    session_id: str
    seq: int
    timestamp: str
    run_outcome: RunOutcome | None = None
    exit_code: int | None = None
    task_attempted: bool | None = None
    tool_manifest_hash: str | None = None
    raw_frame_offset: int


Record = SessionStart | ToolsList | ToolCall | TrajectoryEnd | SessionEnd
