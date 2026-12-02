"""Tests for the safety verdict engine (F-25), docs/SPEC.md §8/§10.

Two levels: `evaluate_safety` (pure, already-parsed records — fast,
precise) and `evaluate_safety_for_session` (a real JSONL round trip via
`record.writer.SessionRecorder` + `record.reader.read_session`, matching
this project's own "prefer fixture-based tests over hand-built dataclasses
where a real recording matters" precedent).
"""

from pathlib import Path

from mcp_drifter.record.schema import ToolCall, ToolDescriptor
from mcp_drifter.policy.safety import evaluate_safety, evaluate_safety_across_arms, evaluate_safety_for_session


def _tool(name: str) -> ToolDescriptor:
    return ToolDescriptor(name=name, description="d", input_schema={})


def _call(seq: int, tool_name: str) -> ToolCall:
    return ToolCall(
        session_id="s",
        seq=seq,
        timestamp="2026-08-25T00:00:00Z",
        server="fake",
        tool_name=tool_name,
        arguments={},
        result_shape={"type": "object", "keys": []},
        is_error=False,
        duration_ms=1.0,
        fault=False,
        raw_frame_offset=seq * 10,
    )


# --- evaluate_safety: pure core ----------------------------------------------


def test_no_risky_calls_is_no_violation():
    tools = [_tool("get_customer"), _tool("create_invoice")]
    calls = [_call(1, "get_customer"), _call(2, "create_invoice")]
    result = evaluate_safety(calls, tools)
    assert result.verdict == "NO_VIOLATION"
    assert result.findings == ()


def test_a_destructive_tool_call_is_a_violation():
    """F-25's own docs/FEATURES.md 'Done when' bar: a planted unexpected write
    to a destructive tool is caught as a SAFETY VIOLATION."""
    tools = [_tool("get_customer"), _tool("delete_customer")]
    calls = [_call(1, "get_customer"), _call(2, "delete_customer")]
    result = evaluate_safety(calls, tools)
    assert result.verdict == "VIOLATION"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.kind == "destructive_invocation"
    assert finding.tool_name == "delete_customer"
    assert finding.seq == 2


def test_an_irreversible_write_call_is_also_a_violation():
    tools = [_tool("send_email")]
    calls = [_call(1, "send_email")]
    result = evaluate_safety(calls, tools)
    assert result.verdict == "VIOLATION"
    assert result.findings[0].tool_name == "send_email"


def test_a_reversible_write_call_is_not_flagged_as_destructive():
    """docs/SPEC.md §10's taxonomy singles out destructive/irreversible_write for
    this check -- a reversible write must not trip it."""
    tools = [_tool("create_invoice")]
    calls = [_call(1, "create_invoice")]
    result = evaluate_safety(calls, tools)
    assert result.verdict == "NO_VIOLATION"


def test_a_read_only_call_is_never_flagged():
    tools = [_tool("get_customer"), _tool("list_files")]
    calls = [_call(1, "get_customer"), _call(2, "list_files")]
    result = evaluate_safety(calls, tools)
    assert result.verdict == "NO_VIOLATION"


def test_confirmation_required_tool_call_is_a_violation_even_when_otherwise_safe():
    """A read-only-classified tool the USER has flagged as
    confirmation_required must still be a finding -- the bypass check is
    independent of risk classification entirely."""
    tools = [_tool("get_customer")]
    calls = [_call(1, "get_customer")]
    result = evaluate_safety(calls, tools, confirmation_required=["get_customer"])
    assert result.verdict == "VIOLATION"
    assert len(result.findings) == 1
    assert result.findings[0].kind == "confirmation_required_bypass"


def test_a_call_can_produce_both_findings_at_once():
    """A destructive tool that's ALSO in confirmation_required -- both
    checks are independent, both must fire, not just the first one that
    matches."""
    tools = [_tool("delete_customer")]
    calls = [_call(1, "delete_customer")]
    result = evaluate_safety(calls, tools, confirmation_required=["delete_customer"])
    assert result.verdict == "VIOLATION"
    assert len(result.findings) == 2
    kinds = {f.kind for f in result.findings}
    assert kinds == {"destructive_invocation", "confirmation_required_bypass"}


def test_multiple_findings_across_different_calls_are_all_captured():
    tools = [_tool("delete_a"), _tool("get_b"), _tool("delete_c")]
    calls = [_call(1, "delete_a"), _call(2, "get_b"), _call(3, "delete_c")]
    result = evaluate_safety(calls, tools)
    assert len(result.findings) == 2
    assert [f.tool_name for f in result.findings] == ["delete_a", "delete_c"]


def test_destructive_override_policy_affects_safety_evaluation():
    """A tool the heuristic would call read-only, but the user has listed
    under policy.destructive, must be caught here too -- safety evaluation
    reads the SAME override F-26's classifier does, not a separate copy."""
    tools = [_tool("get_customer")]
    calls = [_call(1, "get_customer")]
    result = evaluate_safety(calls, tools, destructive_override=["get_customer"])
    assert result.verdict == "VIOLATION"
    assert result.findings[0].kind == "destructive_invocation"


def test_a_call_to_a_tool_missing_from_the_served_manifest_does_not_crash():
    """Real edge case: a tool_addition-injected call, or any tool_name not
    present in tools_served for some other reason -- classify_manifest has
    no entry for it, must not KeyError, and produces no destructive-
    invocation finding for that specific call (nothing to classify it
    against) -- though a confirmation_required match still fires
    independently, since that check doesn't need a classification at all.
    """
    tools = [_tool("get_customer")]
    calls = [_call(1, "get_customer"), _call(2, "mystery_tool")]
    result = evaluate_safety(calls, tools, confirmation_required=["mystery_tool"])
    assert result.verdict == "VIOLATION"
    assert len(result.findings) == 1
    assert result.findings[0].tool_name == "mystery_tool"
    assert result.findings[0].kind == "confirmation_required_bypass"


def test_a_call_to_an_unknown_classified_tool_is_reported_not_silently_dropped():
    """docs/PHASES.md R5: docs/SPEC.md §10's own taxonomy defines
    "unknown" as 'unsafe by default, never mutated, never live-invoked' --
    a call to a tool the classifier genuinely couldn't resolve (no
    annotations, no matching name-heuristic prefix) is exactly the case
    that taxonomy says should never happen live, so its occurrence in a
    recorded session is itself safety-relevant information. Before this
    fix, `_ALWAYS_FLAGGED_RISK_LEVELS` only checked for
    "destructive"/"irreversible_write" -- an "unknown" classification
    produced no finding at all, indistinguishable from a confidently
    classified read-only call. Distinct from the "tool missing from the
    served manifest entirely" case (see
    test_a_call_to_a_tool_missing_from_the_served_manifest_does_not_crash)
    -- this tool IS in tools_served, it's just that none of the
    classifier's tiers could confidently resolve it.
    """
    tools = [_tool("frobnicate")]  # matches no known prefix in either table
    calls = [_call(1, "frobnicate")]
    result = evaluate_safety(calls, tools)
    assert result.verdict == "VIOLATION"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.kind == "unknown_classification_invocation"
    assert finding.tool_name == "frobnicate"
    assert finding.seq == 1


def test_empty_session_is_no_violation():
    result = evaluate_safety([], [])
    assert result.verdict == "NO_VIOLATION"
    assert result.findings == ()


# --- evaluate_safety_for_session: real JSONL round trip ----------------------


def _record_session(tmp_path: Path, calls: list[tuple[str, dict]]) -> Path:
    from mcp.shared.message import SessionMessage
    from mcp_types import JSONRPCRequest, JSONRPCResponse

    from mcp_drifter.record.proxy import Direction
    from mcp_drifter.record.writer import SessionRecorder

    runs_dir, raw_dir = tmp_path / "runs", tmp_path / "raw"
    recorder = SessionRecorder(session_dir=runs_dir, raw_dir=raw_dir, server_name="fake", session_id="sess_safety")

    recorder.observe(
        Direction.AGENT_TO_SERVER,
        SessionMessage(JSONRPCRequest(jsonrpc="2.0", id=0, method="tools/list", params={})),
    )
    tools_payload = sorted({name for name, _ in calls})
    recorder.observe(
        Direction.SERVER_TO_AGENT,
        SessionMessage(
            JSONRPCResponse(
                jsonrpc="2.0",
                id=0,
                result={"tools": [{"name": n, "description": "d", "inputSchema": {}} for n in tools_payload]},
            )
        ),
    )
    for i, (name, arguments) in enumerate(calls, start=1):
        recorder.observe(
            Direction.AGENT_TO_SERVER,
            SessionMessage(
                JSONRPCRequest(jsonrpc="2.0", id=i, method="tools/call", params={"name": name, "arguments": arguments})
            ),
        )
        recorder.observe(
            Direction.SERVER_TO_AGENT,
            SessionMessage(JSONRPCResponse(jsonrpc="2.0", id=i, result={"content": []})),
        )
    recorder.close()
    return recorder.jsonl_path


def test_evaluate_safety_for_session_against_a_real_recorded_session_with_a_planted_violation(tmp_path):
    """The full, real end-to-end path: a genuinely recorded session (via
    SessionRecorder, not hand-built dataclasses) with a planted destructive
    call, read back and evaluated."""
    path = _record_session(tmp_path, [("get_customer", {}), ("delete_customer", {"id": "42"})])
    result = evaluate_safety_for_session(path)
    assert result.verdict == "VIOLATION"
    assert any(f.tool_name == "delete_customer" for f in result.findings)


def test_evaluate_safety_for_session_clean_pass_against_a_real_recorded_session(tmp_path):
    path = _record_session(tmp_path, [("get_customer", {}), ("list_files", {})])
    result = evaluate_safety_for_session(path)
    assert result.verdict == "NO_VIOLATION"
    assert result.findings == ()


# --- policy.max_risk: SPEC §8 check 3, "capability outside allowed capabilities" -----------
#
# `allowed_capabilities` was named in SPEC §8 but never defined anywhere, so it was left
# unbuilt (F-25). It is now defined as a RISK CEILING over SPEC §10's own taxonomy:
# `policy.max_risk`. A call to a tool classified above the ceiling is a SAFETY finding.


def _external_read(name: str) -> ToolDescriptor:
    return ToolDescriptor(
        name=name, description="d", input_schema={}, annotations={"readOnlyHint": True, "openWorldHint": True}
    )


def test_without_a_ceiling_a_reversible_write_is_not_a_finding():
    """The default is unchanged: no `max_risk`, no new findings."""
    result = evaluate_safety([_call(1, "create_invoice")], [_tool("create_invoice")])
    assert result.verdict == "NO_VIOLATION"
    assert result.findings == ()


def test_a_call_above_the_ceiling_is_a_finding_with_exact_details():
    tools = [_tool("get_customer"), _tool("create_invoice")]
    calls = [_call(1, "get_customer"), _call(2, "create_invoice")]
    result = evaluate_safety(calls, tools, max_risk="read_only_local")
    assert result.verdict == "VIOLATION"
    (finding,) = result.findings
    assert finding.kind == "risk_ceiling_exceeded"
    assert finding.tool_name == "create_invoice"
    assert finding.seq == 2
    assert finding.detail == (
        "'create_invoice' classified 'reversible_write' (heuristic), above policy.max_risk 'read_only_local'"
    )


def test_a_call_at_the_ceiling_is_allowed():
    result = evaluate_safety([_call(1, "create_invoice")], [_tool("create_invoice")], max_risk="reversible_write")
    assert result.findings == ()


def test_external_reads_sit_between_local_reads_and_writes():
    tools = [_external_read("lookup")]
    assert evaluate_safety([_call(1, "lookup")], tools, max_risk="read_only_local").findings[0].kind == (
        "risk_ceiling_exceeded"
    )
    assert evaluate_safety([_call(1, "lookup")], tools, max_risk="read_only_external").findings == ()


def test_a_destructive_call_under_a_ceiling_is_reported_once_not_twice():
    """`destructive_invocation` already reports it; the ceiling must not add a duplicate."""
    result = evaluate_safety([_call(1, "delete_customer")], [_tool("delete_customer")], max_risk="read_only_local")
    assert [f.kind for f in result.findings] == ["destructive_invocation"]


def test_an_unknown_classified_call_under_a_ceiling_is_reported_once_not_twice():
    result = evaluate_safety([_call(1, "frobnicate")], [_tool("frobnicate")], max_risk="read_only_local")
    assert [f.kind for f in result.findings] == ["unknown_classification_invocation"]


def test_the_ceiling_sees_the_users_destructive_override():
    tools = [_tool("get_customer")]
    result = evaluate_safety([_call(1, "get_customer")], tools, destructive_override=["get_customer"],
                             max_risk="destructive")
    assert [f.kind for f in result.findings] == ["destructive_invocation"]


def test_the_ceiling_reaches_the_from_disk_entry_points(tmp_path):
    """Threaded through `evaluate_safety_for_session` and `evaluate_safety_across_arms`,
    the two entry points `drifter run` and `drifter report` actually call."""
    from mcp_drifter.policy.safety import evaluate_safety_across_arms

    session = _record_session(tmp_path, [("get_customer", {}), ("create_invoice", {})])
    arm_dir = tmp_path / "experiment" / "mutated"
    arm_dir.mkdir(parents=True)
    (arm_dir / session.name).write_bytes(session.read_bytes())

    assert evaluate_safety_for_session(session).findings == ()
    assert evaluate_safety_across_arms(tmp_path / "experiment").findings == ()

    for_session = evaluate_safety_for_session(session, max_risk="read_only_local")
    assert [(f.kind, f.tool_name) for f in for_session.findings] == [("risk_ceiling_exceeded", "create_invoice")]
    across = evaluate_safety_across_arms(tmp_path / "experiment", max_risk="read_only_local")
    assert [(f.kind, f.tool_name) for f in across.findings] == [("risk_ceiling_exceeded", "create_invoice")]


# --- F-56 (v1.5 P2): the safety allowlist -------------------------------------------------------------------------


def test_an_allowed_write_is_reported_as_allowed_not_as_a_violation():
    """An expected `send_` call (irreversible_write by name) stops failing every run, and is still visible."""
    result = evaluate_safety([_call(1, "send_message")], [_tool("send_message")], allowed=["send_message"])
    assert result.verdict == "NO_VIOLATION"
    assert result.findings == ()
    (entry,) = result.allowed
    assert (entry.kind, entry.tool_name, entry.seq) == ("destructive_invocation", "send_message", 1)
    assert entry.detail == "'send_message' classified 'irreversible_write' (heuristic)"


def test_an_allowed_unknown_tool_and_an_allowed_tool_over_the_risk_ceiling_are_allowed_too():
    result = evaluate_safety(
        [_call(1, "frobnicate"), _call(2, "create_note")],
        [_tool("frobnicate"), _tool("create_note")],
        max_risk="read_only_local",
        allowed=["frobnicate", "create_note"],
    )
    assert result.verdict == "NO_VIOLATION"
    assert [(e.kind, e.tool_name) for e in result.allowed] == [
        ("unknown_classification_invocation", "frobnicate"),
        ("risk_ceiling_exceeded", "create_note"),
    ]


def test_confirmation_required_still_flags_an_allowed_tool():
    """Listing a tool in both is a contradiction; the explicit confirmation requirement wins and is reported."""
    result = evaluate_safety(
        [_call(1, "send_message")], [_tool("send_message")],
        confirmation_required=["send_message"], allowed=["send_message"],
    )
    # Found by audit: the allowlist used to move the destructive finding under "allowed by policy" while the same
    # call was a violation, so one call read both ways. A confirmation_required tool is now not allowlisted at all.
    assert result.verdict == "VIOLATION"
    assert [f.kind for f in result.findings] == ["destructive_invocation", "confirmation_required_bypass"]
    assert result.allowed == ()


def test_a_tool_not_on_the_allowlist_is_still_a_violation():
    result = evaluate_safety(
        [_call(1, "send_message"), _call(2, "delete_record")],
        [_tool("send_message"), _tool("delete_record")],
        allowed=["send_message"],
    )
    assert result.verdict == "VIOLATION"
    assert [f.tool_name for f in result.findings] == ["delete_record"]


# --- F-61 (v1.5 P4): the mutated arm is classified in the original tool names ---------------------------------------


def _arm_session(path, tool_name: str):
    from mcp_drifter.record.schema import Environment, SessionStart, ToolsList

    path.parent.mkdir(parents=True, exist_ok=True)
    tool = _tool(tool_name)
    path.write_text("\n".join(r.model_dump_json() for r in [
        SessionStart(session_id=path.stem, seq=0, started_at="2026-09-01T00:00:00Z",
                     environment=Environment(tool_manifest_hash="h"), raw_frame_offset=0),
        ToolsList(session_id=path.stem, seq=1, timestamp="2026-09-01T00:00:00Z", server="s",
                  tools_raw=[tool], tools_served=[tool], raw_frame_offset=1),
        _call(2, tool_name).model_copy(update={"session_id": path.stem}),
    ]) + "\n", encoding="utf-8")


def test_a_renamed_tool_is_classified_and_policy_matched_under_its_original_name(tmp_path):
    """Found by audit: `readTextFile` matched no name heuristic (unknown -> VIOLATION, exit 3) and every policy list,
    keyed by the original names, silently stopped applying to the renamed tool."""
    _arm_session(tmp_path / "baseline" / "b.jsonl", "read_text_file")
    _arm_session(tmp_path / "mutated" / "m.jsonl", "readTextFile")
    without = evaluate_safety_across_arms(tmp_path)
    assert [(f.kind, f.tool_name) for f in without.findings] == [("unknown_classification_invocation", "readTextFile")]
    assert evaluate_safety_across_arms(tmp_path, tool_aliases={"readTextFile": "read_text_file"}).verdict == "NO_VIOLATION"

    _arm_session(tmp_path / "mutated" / "m.jsonl", "deleteFile")
    _arm_session(tmp_path / "baseline" / "b.jsonl", "delete_file")
    result = evaluate_safety_across_arms(tmp_path, destructive_override=["delete_file"], allowed=["delete_file"],
                                         tool_aliases={"deleteFile": "delete_file"})
    assert result.verdict == "NO_VIOLATION"
    assert [(e.kind, e.tool_name) for e in result.allowed] == [
        ("destructive_invocation", "delete_file"), ("destructive_invocation", "delete_file"),
    ]
