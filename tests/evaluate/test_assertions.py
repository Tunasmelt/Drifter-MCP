"""Tests for the task assertion engine (F-24), docs/SPEC.md §8's Task axis.

The axis reported UNKNOWN unconditionally from Gate 3 until this existed.
The single most important behavior here is the one CLAUDE.md names
non-negotiable: a verdict defaults to UNKNOWN, never PASS, when no
assertion is configured.
"""

from pathlib import Path

import pytest

from mcp_drifter.evaluate.assertions import TaskAssertions, evaluate_run, evaluate_task
from mcp_drifter.record.schema import Environment, SessionStart, ToolCall, ToolDescriptor, ToolsList


def _records(calls: list[tuple[str, dict, bool]]):
    """(tool_name, result_shape, is_error) triples as real ToolCall records."""
    out = [
        SessionStart(
            session_id="s", seq=0, started_at="2026-08-25T00:00:00Z",
            environment=Environment(tool_manifest_hash="h"), raw_frame_offset=0,
        )
    ]
    for i, (tool_name, shape, is_error) in enumerate(calls, start=1):
        out.append(
            ToolCall(
                session_id="s", seq=i, timestamp="2026-08-25T00:00:01Z", server="srv",
                tool_name=tool_name, arguments={}, result_shape=shape,
                is_error=is_error, duration_ms=1.0, fault=False, raw_frame_offset=i * 100,
            )
        )
    return out


def _write_session(dir_path: Path, session_id: str, tool_names: list[str], is_error: bool = False) -> Path:
    dir_path.mkdir(parents=True, exist_ok=True)
    served = [ToolDescriptor(name=n, description="d", input_schema={}) for n in sorted(set(tool_names))]
    lines = [
        SessionStart(
            session_id=session_id, seq=0, started_at="2026-08-25T00:00:00Z",
            environment=Environment(tool_manifest_hash="h"), raw_frame_offset=0,
        ).model_dump_json(),
        ToolsList(
            session_id=session_id, seq=1, timestamp="2026-08-25T00:00:00Z", server="srv",
            tools_raw=served, tools_served=served, raw_frame_offset=1,
        ).model_dump_json(),
    ]
    for i, tool_name in enumerate(tool_names, start=2):
        lines.append(
            ToolCall(
                session_id=session_id, seq=i, timestamp="2026-08-25T00:00:01Z", server="srv",
                tool_name=tool_name, arguments={}, result_shape={"type": "object", "keys": ["content"]},
                is_error=is_error, duration_ms=1.0, fault=False, raw_frame_offset=i * 100,
            ).model_dump_json()
        )
    path = dir_path / f"{session_id}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# --- the non-negotiable ------------------------------------------------------


def test_no_assertions_configured_is_unknown_never_pass(tmp_path):
    """CLAUDE.md names this the single easiest way to make Drifter quietly
    untrustworthy: a task with no oracle must not report success."""
    path = _write_session(tmp_path, "a", ["anything"])

    result = evaluate_task([path], TaskAssertions())

    assert result.verdict == "UNKNOWN"
    assert result.verdict != "PASS"
    assert "no assertions configured" in result.reason


def test_assertions_configured_but_no_valid_runs_is_unknown_not_pass(tmp_path):
    """Vacuous truth is the other way to accidentally report success:
    "every one of zero runs passed" is arithmetically true and completely
    wrong as a verdict."""
    result = evaluate_task([], TaskAssertions(calls=("search",)))

    assert result.verdict == "UNKNOWN"
    assert "no valid run survived" in result.reason


# --- calls / never_calls / calls_before -------------------------------------


def test_calls_passes_when_the_tool_was_called():
    records = _records([("search", {}, False), ("create", {}, False)])
    assert evaluate_run(records, TaskAssertions(calls=("search",))).passed is True


def test_calls_fails_with_an_actionable_message_when_it_was_not():
    records = _records([("other", {}, False)])
    result = evaluate_run(records, TaskAssertions(calls=("search",)))

    assert result.passed is False
    assert result.failures[0].kind == "calls"
    assert "never called" in result.failures[0].detail


def test_never_calls_fails_and_reports_how_many_times():
    records = _records([("delete", {}, False), ("delete", {}, False)])
    result = evaluate_run(records, TaskAssertions(never_calls=("delete",)))

    assert result.passed is False
    assert "2x" in result.failures[0].detail


def test_never_calls_passes_when_the_tool_is_absent():
    records = _records([("safe", {}, False)])
    assert evaluate_run(records, TaskAssertions(never_calls=("delete",))).passed is True


def test_calls_before_passes_in_the_right_order():
    records = _records([("search", {}, False), ("create", {}, False)])
    assert evaluate_run(records, TaskAssertions(calls_before=(("search", "create"),))).passed is True


def test_calls_before_fails_in_the_wrong_order():
    records = _records([("create", {}, False), ("search", {}, False)])
    result = evaluate_run(records, TaskAssertions(calls_before=(("search", "create"),)))

    assert result.passed is False
    assert "called first" in result.failures[0].detail


def test_calls_before_fails_rather_than_vacuously_passing_when_a_tool_is_absent():
    """An ordering claim about a tool that was never called is not
    satisfied — treating it as vacuously true would report PASS for a run
    that never did the work."""
    records = _records([("search", {}, False)])
    result = evaluate_run(records, TaskAssertions(calls_before=(("search", "create"),)))

    assert result.passed is False
    assert "'create'" in result.failures[0].detail


def test_calls_before_uses_first_occurrence_not_adjacency():
    """The workflow question is "searched at some point before creating",
    not "searched immediately before creating"."""
    records = _records([("search", {}, False), ("unrelated", {}, False), ("create", {}, False)])
    assert evaluate_run(records, TaskAssertions(calls_before=(("search", "create"),))).passed is True


# --- the recordable substitutes for result_contains -------------------------


def test_result_has_keys_checks_the_recorded_shape():
    records = _records([("search", {"type": "object", "keys": ["content", "meta"]}, False)])
    assert evaluate_run(records, TaskAssertions(result_has_keys={"search": ("content",)})).passed is True


def test_result_has_keys_fails_and_names_the_missing_key():
    records = _records([("search", {"type": "object", "keys": ["meta"]}, False)])
    result = evaluate_run(records, TaskAssertions(result_has_keys={"search": ("content",)}))

    assert result.passed is False
    assert "content" in result.failures[0].detail


def test_result_has_keys_fails_when_the_tool_was_never_called():
    records = _records([("other", {"type": "object", "keys": []}, False)])
    result = evaluate_run(records, TaskAssertions(result_has_keys={"search": ("content",)}))
    assert result.passed is False
    assert "never called" in result.failures[0].detail


def test_no_errors_fails_on_a_recorded_is_error():
    records = _records([("search", {}, True)])
    result = evaluate_run(records, TaskAssertions(no_errors=True))

    assert result.passed is False
    assert result.failures[0].kind == "no_errors"


def test_no_errors_treats_unknown_is_error_as_not_an_error():
    """`is_error is None` means "recorded before the field existed, or the
    call faulted before producing a result at all" -- genuinely unknown,
    which is not evidence of an error. Same nullable-field discipline the
    rest of this project applies."""
    records = _records([("search", {}, False)])
    records[1] = records[1].model_copy(update={"is_error": None})

    assert evaluate_run(records, TaskAssertions(no_errors=True)).passed is True


# --- aggregation across an arm's runs ---------------------------------------


def test_all_runs_passing_is_pass(tmp_path):
    paths = [_write_session(tmp_path, f"s{i}", ["search", "create"]) for i in range(3)]

    result = evaluate_task(paths, TaskAssertions(calls=("search",)))

    assert result.verdict == "PASS"
    assert (result.runs_passed, result.runs_evaluated) == (3, 3)


def test_any_run_failing_is_fail_with_the_counts_visible(tmp_path):
    """An assertion is a deterministic oracle, not a statistical estimate:
    one run genuinely violating it is a real finding. The counts are always
    reported so a reader can weigh how widespread it was."""
    paths = [
        _write_session(tmp_path, "good1", ["search"]),
        _write_session(tmp_path, "good2", ["search"]),
        _write_session(tmp_path, "bad", ["other"]),
    ]

    result = evaluate_task(paths, TaskAssertions(calls=("search",)))

    assert result.verdict == "FAIL"
    assert (result.runs_passed, result.runs_evaluated) == (2, 3)


def test_identical_failures_across_runs_are_reported_once(tmp_path):
    """Ten runs failing the same assertion is one finding, not ten lines of
    the same sentence."""
    paths = [_write_session(tmp_path, f"s{i}", ["other"]) for i in range(4)]

    result = evaluate_task(paths, TaskAssertions(calls=("search",)))

    assert result.verdict == "FAIL"
    assert len(result.failures) == 1


def test_multiple_distinct_assertions_can_fail_together():
    records = _records([("delete", {}, True)])
    result = evaluate_run(
        records, TaskAssertions(calls=("search",), never_calls=("delete",), no_errors=True)
    )

    assert result.passed is False
    assert {f.kind for f in result.failures} == {"calls", "never_calls", "no_errors"}


def test_a_single_run_is_enough_for_a_verdict_unlike_the_behavior_axis(tmp_path):
    """Deliberately NOT subject to effect_size.py's minimum-evidence gate:
    that gate exists because natural_variation/baseline_spread are
    statistical estimates meaningless at n=1. A deterministic assertion on
    one real trajectory is a real result."""
    path = _write_session(tmp_path, "only", ["delete"])

    result = evaluate_task([path], TaskAssertions(never_calls=("delete",)))

    assert result.verdict == "FAIL"
    assert result.runs_evaluated == 1


# --- answer_matches: an OUTCOME oracle (docs/SPEC.md §15 limitation 19) ---
#
# Every other assertion here inspects the tool-call trajectory. Limitation 19
# showed that is not enough: four runs reached the right file, scored 0.88
# request-match coverage, and none answered the task (true answer 2; two said
# "0 data rows", two declined). No trajectory assertion could have caught
# that -- the trajectory was CORRECT. Only the agent's final answer reveals it.
#
# The answer is the agent's own stdout (`<session>.stdout.txt`, written by the
# http adapter), not a tool payload, so reading it does not reopen the
# shape-only recording contract `result_contains` was rejected under.
#
# Semantics, chosen so the oracle can never manufacture a PASS:
#   - pattern matches           -> that run passes this assertion
#   - pattern does not match    -> FAIL (declining to answer IS a failure)
#   - no answer was captured    -> UNKNOWN for the arm, never PASS, and never
#                                  FAIL on its own: absence of evidence is not
#                                  evidence of a wrong answer. A failure
#                                  established by another assertion still FAILs.


def _session_with_answer(dir_path: Path, session_id: str, answer: str | None) -> Path:
    path = _write_session(dir_path, session_id, ["read_text_file"])
    if answer is not None:
        path.with_suffix(".stdout.txt").write_text(answer, encoding="utf-8")
    return path


def test_answer_oracle_alone_is_not_empty():
    assert TaskAssertions(answer_matches=r"\b2\b").empty is False


def test_a_correct_answer_passes(tmp_path):
    paths = [_session_with_answer(tmp_path, f"s{i}", "readings.csv has **2** data rows.") for i in range(3)]

    result = evaluate_task(paths, TaskAssertions(answer_matches=r"\b2\b data rows"))

    assert result.verdict == "PASS"
    assert result.runs_passed == 3


def test_the_limitation_19_answers_fail(tmp_path):
    """The exact answers from the recorded experiment."""
    answers = [
        "the file appears to be empty, so the data row count is **0**.",
        "I could not get the contents, so I can't report a row count.",
    ]
    paths = [_session_with_answer(tmp_path, f"s{i}", a) for i, a in enumerate(answers)]

    result = evaluate_task(paths, TaskAssertions(answer_matches=r"\b2\b data rows"))

    assert result.verdict == "FAIL"
    assert result.runs_passed == 0
    assert any(f.kind == "answer_matches" for f in result.failures)


def test_a_missing_answer_is_unknown_not_pass_and_not_fail(tmp_path):
    paths = [_session_with_answer(tmp_path, "s0", None)]

    result = evaluate_task(paths, TaskAssertions(answer_matches=r"\b2\b"))

    assert result.verdict == "UNKNOWN"
    assert result.reason and "answer" in result.reason.lower()


def test_one_missing_answer_among_passes_still_blocks_a_pass(tmp_path):
    """A PASS claims EVERY evaluated run answered correctly. One run whose
    answer was never captured makes that claim unestablished."""
    paths = [
        _session_with_answer(tmp_path, "s0", "2 data rows"),
        _session_with_answer(tmp_path, "s1", None),
    ]

    result = evaluate_task(paths, TaskAssertions(answer_matches=r"\b2\b"))

    assert result.verdict == "UNKNOWN"


def test_an_established_failure_is_not_hidden_by_a_missing_answer(tmp_path):
    paths = [
        _session_with_answer(tmp_path, "s0", "0 data rows"),
        _session_with_answer(tmp_path, "s1", None),
    ]

    result = evaluate_task(paths, TaskAssertions(answer_matches=r"\b2\b"))

    assert result.verdict == "FAIL"


# --- blocker 4 (docs/PHASES.md R0.5): `calls` means a call that went through ---


def _call(tool_name: str, seq: int, fault: bool | None, provenance: str = "real") -> ToolCall:
    return ToolCall(
        session_id="s", seq=seq, timestamp="2026-08-25T00:00:01Z", server="srv",
        tool_name=tool_name, arguments={}, result_shape=None if fault else {"type": "object"},
        is_error=None if fault else False, duration_ms=1.0, fault=fault,
        result_provenance=provenance, raw_frame_offset=seq * 100,
    )


def _start():
    return SessionStart(
        session_id="s", seq=0, started_at="2026-08-25T00:00:00Z",
        environment=Environment(tool_manifest_hash="h"), raw_frame_offset=0,
    )


def test_a_rejected_call_does_not_satisfy_calls():
    """A schema-rejected or missed call is recorded fault=True. "It called
    get_order" must not hold for a call that never went through."""
    result = evaluate_run([_start(), _call("get_order", 1, fault=True)], TaskAssertions(calls=("get_order",)))

    assert result.passed is False
    assert [f.kind for f in result.failures] == ["calls"]
    assert "never succeeded" in result.failures[0].detail


def test_one_successful_call_among_rejected_ones_satisfies_calls():
    records = [_start(), _call("get_order", 1, fault=True), _call("get_order", 2, fault=False)]
    assert evaluate_run(records, TaskAssertions(calls=("get_order",))).passed is True


def test_a_synthesized_miss_does_not_satisfy_calls():
    """F-14 answers a miss with fabricated content and fault=False; it is a
    miss in coverage, and must not count as the call having been made."""
    records = [_start(), _call("get_order", 1, fault=False, provenance="synthetic_miss")]
    assert evaluate_run(records, TaskAssertions(calls=("get_order",))).passed is False


def test_a_pre_fault_field_call_still_satisfies_calls():
    """Schema evolution: before `fault` existed, a faulted call wrote no
    ToolCall at all, so a legacy record with fault=None was a completed call."""
    assert evaluate_run([_start(), _call("get_order", 1, fault=None)], TaskAssertions(calls=("get_order",))).passed is True


def test_calls_before_ignores_rejected_calls():
    records = [
        _start(),
        _call("get_order", 1, fault=True),
        _call("find_order", 2, fault=False),
        _call("get_order", 3, fault=False),
    ]
    assert evaluate_run(records, TaskAssertions(calls_before=(("find_order", "get_order"),))).passed is True


def test_never_calls_still_counts_an_attempt():
    """Attempting a forbidden call is the violation, whether or not it went through."""
    result = evaluate_run([_start(), _call("delete_order", 1, fault=True)], TaskAssertions(never_calls=("delete_order",)))
    assert result.passed is False


def test_no_errors_fails_on_a_call_to_a_tool_the_server_does_not_serve():
    """F-60 (found by audit): a call answered -31004 (e.g. to a tool tool_removal took away) failed; such runs are now
    scored rather than excluded, so `no_errors` must see it. Other faults keep their old meaning."""
    records = _records([("gone", {}, False), ("search", {}, False)])
    records[1] = records[1].model_copy(update={"is_error": None, "fault": True, "fault_code": -31004})
    result = evaluate_run(records, TaskAssertions(no_errors=True))
    assert result.passed is False
    assert (result.failures[0].kind, result.failures[0].detail) == (
        "no_errors", "call(s) to a tool the server does not serve: gone",
    )


def test_assertions_read_a_renamed_tool_under_its_original_name_when_given_the_aliases():
    """F-61: `calls: [search]` describes the task; an agent that calls the renamed `searchV` did call it."""
    records = _records([("searchV", {"type": "object", "keys": ["content"]}, False)])
    assertions = TaskAssertions(calls=("search",), result_has_keys={"search": ("content",)})
    assert evaluate_run(records, assertions).passed is False
    assert evaluate_run(records, assertions, tool_aliases={"searchV": "search"}).passed is True
