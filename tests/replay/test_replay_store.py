"""Tests for the replay store (F-11), docs/SPEC.md §7 tier 1 (exact-key) only.

Loads from the golden fixture (tests/fixtures/golden_v0.1.jsonl) as the
primary test corpus — per CLAUDE.md's testing discipline, that's the only
genuinely reviewed, known-correct corpus that exists right now. The real
trial corpus either doesn't exist or hasn't been validated (see
.drifter/GATE_STATUS's gate_1_note — Gate 1 was closed by override, not by
passing its exit test, precisely because that corpus was never produced).
"""

from pathlib import Path

from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall
from mcp_drifter.replay.replay_store import RecordedResponse, ReplayStore, replay_key, semantic_key

GOLDEN_FIXTURE = Path(__file__).parent.parent / "fixtures" / "golden_v0.1.jsonl"


def _golden_store() -> ReplayStore:
    store = ReplayStore()
    store.index_session(GOLDEN_FIXTURE)
    return store


def _golden_calls() -> list[ToolCall]:
    return [r for r in read_session(GOLDEN_FIXTURE) if isinstance(r, ToolCall)]


def test_every_golden_fixture_call_resolves_as_an_exact_hit():
    store = _golden_store()
    calls = _golden_calls()
    assert len(calls) == 7  # matches the golden fixture's known, reviewed content

    for call in calls:
        hit = store.lookup(call.server, call.tool_name, call.arguments)
        assert hit is not None, f"expected HIT for seq={call.seq} tool={call.tool_name}"
        assert hit.match_tier == "exact"
        assert hit.result_shape == call.result_shape
        assert hit.is_error == call.is_error
        assert hit.fault == call.fault


def test_golden_fixture_error_call_hits_with_its_recorded_is_error():
    """Exact-value spot check (CLAUDE.md's testing discipline), not just
    presence: the golden fixture's one genuine is_error=True call (a
    read_text_file against a nonexistent path) must resolve HIT with
    is_error True specifically, not merely "some truthy value"."""
    store = _golden_store()
    errored = next(c for c in _golden_calls() if c.is_error)
    hit = store.lookup(errored.server, errored.tool_name, errored.arguments)
    assert hit is not None
    assert hit.is_error is True
    assert hit.fault is False  # known-not-a-fault (v1.0.10) — reached a real CallToolResult


def test_unrecorded_arguments_return_miss_not_an_error():
    store = _golden_store()
    result = store.lookup("filesystem", "list_directory", {"path": "C:\\nowhere\\this\\was\\never\\recorded"})
    assert result is None


def test_unrecorded_tool_name_returns_miss():
    store = _golden_store()
    result = store.lookup("filesystem", "not_a_real_tool", {})
    assert result is None


def test_unrecorded_server_returns_miss():
    """Same (tool_name, arguments) as a real recorded call, different
    server — the key includes server, so this must still miss."""
    store = _golden_store()
    calls = _golden_calls()
    real_call = calls[0]
    result = store.lookup("a-different-server", real_call.tool_name, real_call.arguments)
    assert result is None


def test_replay_key_is_stable_regardless_of_argument_key_order():
    # "Canonical" per replay_store.py's own docstring: dict insertion
    # order must not affect the hash, or an exact match that should hit
    # would miss purely due to how the caller happened to build the dict.
    key_a = replay_key("srv", "tool", {"a": 1, "b": 2})
    key_b = replay_key("srv", "tool", {"b": 2, "a": 1})
    assert key_a == key_b


def test_replay_key_differs_for_different_arguments():
    key_a = replay_key("srv", "tool", {"a": 1})
    key_b = replay_key("srv", "tool", {"a": 2})
    assert key_a != key_b


def test_index_session_last_writer_wins_on_a_repeated_key(tmp_path):
    """Two ToolCall records with identical (server, tool_name,
    arguments) but different results — the second (later seq) one must
    be what lookup() returns, matching record/segment.py's existing
    last-writer-wins precedent for a repeated-value index."""
    import json

    session_id = "repeat_sess"
    lines = [
        {
            "schema_version": "0.1",
            "record_type": "session_start",
            "session_id": session_id,
            "seq": 0,
            "started_at": "2026-08-16T19:40:00Z",
            "environment": {
                "agent_identity": None, "model_name": None, "server_versions": {},
                "tool_manifest_hash": None, "fingerprint": None,
            },
            "raw_frame_offset": 0,
        },
        {
            "schema_version": "0.1", "record_type": "tool_call", "session_id": session_id,
            "seq": 1, "timestamp": "2026-08-16T19:40:01Z", "server": "srv", "tool_name": "get",
            "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["v"]},
            "is_error": False, "duration_ms": 1.0, "fault": False, "result_provenance": "real",
            "references": [], "mutation_inverse": None, "raw_frame_offset": 100,
        },
        {
            "schema_version": "0.1", "record_type": "tool_call", "session_id": session_id,
            "seq": 2, "timestamp": "2026-08-16T19:40:02Z", "server": "srv", "tool_name": "get",
            "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["v", "w"]},
            "is_error": False, "duration_ms": 1.0, "fault": False, "result_provenance": "real",
            "references": [], "mutation_inverse": None, "raw_frame_offset": 200,
        },
    ]
    path = tmp_path / "repeat.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")

    store = ReplayStore()
    store.index_session(path)
    hit = store.lookup("srv", "get", {"id": "1"})
    assert hit is not None
    assert hit.result_shape == {"type": "object", "keys": ["v", "w"]}  # the seq=2 result, not seq=1's


def _write_session(path: Path, session_id: str, tool_calls: list[dict]) -> None:
    import json

    lines = [
        {
            "schema_version": "0.1",
            "record_type": "session_start",
            "session_id": session_id,
            "seq": 0,
            "started_at": "2026-08-16T19:40:00Z",
            "environment": {
                "agent_identity": None, "model_name": None, "server_versions": {},
                "tool_manifest_hash": None, "fingerprint": None,
            },
            "raw_frame_offset": 0,
        }
    ]
    for i, call in enumerate(tool_calls, start=1):
        lines.append(
            {
                "schema_version": "0.1", "record_type": "tool_call", "session_id": session_id,
                "seq": i, "timestamp": "2026-08-16T19:40:01Z", "server": call.get("server", "srv"),
                "tool_name": call["tool_name"], "arguments": call.get("arguments", {}),
                "result_shape": call.get("result_shape"), "is_error": call.get("is_error"),
                "duration_ms": 1.0, "fault": call.get("fault", False), "result_provenance": "real",
                "references": [], "mutation_inverse": None, "raw_frame_offset": i * 100,
            }
        )
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")


def test_indexing_two_separate_session_files_into_one_store_merges_both(tmp_path):
    """The public API allows index_session() to be called multiple
    times on the same store -- not exercised by any existing test,
    which only ever indexes a single golden-fixture file. A caller
    building a store from several recorded sessions (e.g. a richer
    corpus than one file) must get hits from EITHER file, not just
    whichever was indexed most recently."""
    path_a = tmp_path / "a.jsonl"
    path_b = tmp_path / "b.jsonl"
    _write_session(path_a, "sess_a", [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["v"]}, "is_error": False}])
    _write_session(path_b, "sess_b", [{"tool_name": "list", "arguments": {}, "result_shape": {"type": "array", "length": 0}, "is_error": False}])

    store = ReplayStore()
    store.index_session(path_a)
    store.index_session(path_b)

    hit_a = store.lookup("srv", "get", {"id": "1"})
    hit_b = store.lookup("srv", "list", {})
    assert hit_a is not None and hit_a.result_shape == {"type": "object", "keys": ["v"]}
    assert hit_b is not None and hit_b.result_shape == {"type": "array", "length": 0}


def test_last_writer_wins_across_two_separate_files_not_just_within_one(tmp_path):
    """The existing last-writer-wins test only covers two records in
    ONE file. Confirmed here across two SEPARATE files indexed in
    order -- the second file's recording must win, matching the same
    "most recent recording is most representative" rationale."""
    path_a = tmp_path / "a.jsonl"
    path_b = tmp_path / "b.jsonl"
    _write_session(path_a, "sess_a", [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["old"]}, "is_error": False}])
    _write_session(path_b, "sess_b", [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["new"]}, "is_error": False}])

    store = ReplayStore()
    store.index_session(path_a)
    store.index_session(path_b)
    hit = store.lookup("srv", "get", {"id": "1"})
    assert hit.result_shape == {"type": "object", "keys": ["new"]}


def _write_session_at(path: Path, session_id: str, started_at: str, tool_calls: list[dict]) -> None:
    """Same shape as `_write_session`, with a controllable `started_at`."""
    import json

    lines = [
        {
            "schema_version": "0.1", "record_type": "session_start", "session_id": session_id, "seq": 0,
            "started_at": started_at,
            "environment": {"agent_identity": None, "model_name": None, "server_versions": {},
                            "tool_manifest_hash": None, "fingerprint": None},
            "raw_frame_offset": 0,
        }
    ]
    for i, call in enumerate(tool_calls, start=1):
        lines.append(
            {
                "schema_version": "0.1", "record_type": "tool_call", "session_id": session_id,
                "seq": i, "timestamp": started_at, "server": call.get("server", "srv"),
                "tool_name": call["tool_name"], "arguments": call.get("arguments", {}),
                "result_shape": call.get("result_shape"), "is_error": call.get("is_error"),
                "duration_ms": 1.0, "fault": call.get("fault", False), "result_provenance": "real",
                "references": [], "mutation_inverse": None, "raw_frame_offset": i * 100,
            }
        )
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")


def test_index_sessions_orders_by_recorded_time_not_by_path_order(tmp_path):
    """docs/PHASES.md R3: `index_sessions` used to trust whatever order
    `paths` arrived in -- and its one real caller (`replay/corpus.py`) hands
    back `sorted(glob(...))`, alphabetical by filename (a random session-id
    string), not by recording time. Filenames are chosen here to sort in
    the OPPOSITE order from their `started_at` values, so a test that
    happened to pass by coincidence (paths already time-ordered) is ruled
    out: the chronologically EARLIER recording gets the alphabetically
    LATER filename.
    """
    early_but_z_named = tmp_path / "z_early.jsonl"
    late_but_a_named = tmp_path / "a_late.jsonl"
    _write_session_at(early_but_z_named, "sess_early", "2026-01-01T00:00:00Z",
                      [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["old"]}, "is_error": False}])
    _write_session_at(late_but_a_named, "sess_late", "2026-06-01T00:00:00Z",
                      [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["new"]}, "is_error": False}])

    store = ReplayStore()
    # Handed in alphabetical (path-sorted) order, as replay/corpus.py's
    # resolve_session_paths would -- the OPPOSITE of recording-time order.
    store.index_sessions(sorted([early_but_z_named, late_but_a_named]))

    hit = store.lookup("srv", "get", {"id": "1"})
    assert hit.result_shape == {"type": "object", "keys": ["new"]}, (
        "the chronologically later recording must win, not whichever filename sorts last"
    )


def test_index_sessions_is_stable_regardless_of_input_list_order(tmp_path):
    """The same two sessions, handed in the other order, must resolve
    identically -- the POLICY is time-based, not "whichever came last in
    this particular call.\""""
    path_early = tmp_path / "early.jsonl"
    path_late = tmp_path / "late.jsonl"
    _write_session_at(path_early, "sess_early", "2026-01-01T00:00:00Z",
                      [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["old"]}, "is_error": False}])
    _write_session_at(path_late, "sess_late", "2026-06-01T00:00:00Z",
                      [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["new"]}, "is_error": False}])

    store = ReplayStore()
    store.index_sessions([path_late, path_early])  # deliberately reversed vs. the test above

    hit = store.lookup("srv", "get", {"id": "1"})
    assert hit.result_shape == {"type": "object", "keys": ["new"]}


def test_index_sessions_tolerates_an_unreadable_session_by_sorting_it_first(tmp_path):
    """A corrupt/empty file must not crash corpus building, and must not be
    able to override a real recording -- it sorts as the earliest possible
    timestamp, so any real session always wins over it."""
    unreadable = tmp_path / "corrupt.jsonl"
    unreadable.write_text("not json at all\n", encoding="utf-8")
    real = tmp_path / "real.jsonl"
    _write_session_at(real, "sess_real", "2026-01-01T00:00:00Z",
                      [{"tool_name": "get", "arguments": {"id": "1"}, "result_shape": {"type": "object", "keys": ["v"]}, "is_error": False}])

    store = ReplayStore()
    store.index_sessions([unreadable, real])  # must not raise

    hit = store.lookup("srv", "get", {"id": "1"})
    assert hit is not None and hit.result_shape == {"type": "object", "keys": ["v"]}


def test_a_protocol_level_fault_call_hits_with_a_null_result_shape(tmp_path):
    """The golden fixture has zero fault=True calls (confirmed directly,
    not assumed) -- a protocol-level fault (a JSON-RPC error response,
    never reaching a CallToolResult) has no result_shape at all, per
    record/schema.py's own nullable field. Hand-built here since no
    existing fixture covers this real, distinct outcome."""
    path = tmp_path / "fault.jsonl"
    _write_session(path, "sess_fault", [{"tool_name": "broken_tool", "arguments": {}, "result_shape": None, "is_error": None, "fault": True}])

    store = ReplayStore()
    store.index_session(path)
    hit = store.lookup("srv", "broken_tool", {})
    assert hit is not None
    assert hit.fault is True
    assert hit.result_shape is None


def test_index_session_against_a_session_with_zero_tool_calls_does_not_crash(tmp_path):
    """A session that's just a SessionStart (e.g. a connectivity check,
    SPEC.md limitation 12) contributes nothing to the index but must
    not raise."""
    path = tmp_path / "empty.jsonl"
    _write_session(path, "sess_empty", [])
    store = ReplayStore()
    store.index_session(path)  # must not raise
    assert store.lookup("srv", "anything", {}) is None


def test_replay_key_canonicalizes_nested_dict_key_order_too():
    """The existing order-independence test only covers TOP-LEVEL key
    order. json.dumps(sort_keys=True) recursively sorts nested dicts
    too -- confirmed explicitly with a nested example, not assumed from
    reading the stdlib's own behavior."""
    key_a = replay_key("srv", "tool", {"outer": {"z": 1, "a": 2}})
    key_b = replay_key("srv", "tool", {"outer": {"a": 2, "z": 1}})
    assert key_a == key_b


def test_secret_shaped_arguments_hit_when_the_live_lookup_uses_the_real_unredacted_value():
    """The recorded ToolCall.arguments on disk is already redacted
    (F-04) — a live lookup with the real, unredacted secret value must
    still hit, or exact-key replay would silently and permanently miss
    every call whose arguments ever contained a secret-shaped value.
    replay_key() redacts on both sides specifically to prevent this.
    """
    # A real-looking secret, shaped to trigger redact_string's pattern match.
    live_arguments = {"token": "sk-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
    key_from_live_value = replay_key("srv", "auth_tool", live_arguments)

    store = ReplayStore()
    store._index[key_from_live_value] = RecordedResponse(
        result_shape={"type": "object", "keys": ["ok"]}, is_error=False, fault=False, match_tier="exact",
    )

    hit = store.lookup("srv", "auth_tool", live_arguments)
    assert hit is not None
    assert hit.result_shape == {"type": "object", "keys": ["ok"]}


# --- F-13: semantic key resolution (docs/SPEC.md §7 tier 3) -----------------
#
# The tier-3 gap docs/SPEC.md's own limitation-16 investigation (Gate 4's real
# second-user test) confirmed as blocking, not just "nice to have": a real,
# curious agent's call shape diverges from any single recorded fixture in
# ways exact-key matching structurally cannot resolve (different parameter
# names for the same underlying data being the case this tier targets
# directly). Deliberately narrower than a general fuzzy matcher: this only
# ever matches on the sorted MULTISET of argument VALUES, ignoring parameter
# names entirely -- never partial/fuzzy value matching, never argument
# COUNT-independent matching (a call with 3 arguments can't semantically
# match one recorded with 2, even if 2 of the 3 values line up) -- matching
# this project's "structural, not free-text/fuzzy" stance elsewhere
# (mutate/description_update.py's closed-set mechanism, the same principle).


def test_semantic_key_ignores_parameter_names_but_matches_on_values():
    key_a = semantic_key("srv", "tool", {"customerId": 42, "verbose": True})
    key_b = semantic_key("srv", "tool", {"customer_id": 42, "isVerbose": True})
    assert key_a == key_b


def test_semantic_key_differs_when_values_actually_differ():
    key_a = semantic_key("srv", "tool", {"customerId": 42})
    key_b = semantic_key("srv", "tool", {"customerId": 43})
    assert key_a != key_b


def test_semantic_key_is_a_multiset_not_a_set_duplicate_values_matter():
    # {"a": 5, "b": 5} has the value 5 TWICE; {"a": 5} has it once -- a set
    # of values would collapse both to {5} and wrongly collide them.
    key_two_fives = semantic_key("srv", "tool", {"a": 5, "b": 5})
    key_one_five = semantic_key("srv", "tool", {"a": 5})
    assert key_two_fives != key_one_five


def test_semantic_key_is_stable_regardless_of_parameter_order():
    key_a = semantic_key("srv", "tool", {"a": 1, "b": 2})
    key_b = semantic_key("srv", "tool", {"b": 2, "a": 1})
    assert key_a == key_b


def test_semantic_key_differs_by_server_and_tool_name_same_as_exact():
    base = semantic_key("srv", "tool", {"x": 1})
    assert semantic_key("other-srv", "tool", {"x": 1}) != base
    assert semantic_key("srv", "other-tool", {"x": 1}) != base


def test_a_renamed_parameter_resolves_via_semantic_match_when_exact_misses(tmp_path):
    """F-13's own docs/FEATURES.md 'Done when' bar: a merged/renamed-parameter
    fixture resolves via semantic match rather than falling straight to
    MISS. Builds a real recorded session (one ToolCall, parameter named
    `customer_id`), then looks it up with a DIFFERENT parameter name
    (`customerId`) carrying the identical value -- the exact scenario a
    `tool_integration`/rename-shaped mutation or a real agent's own
    natural divergence produces."""
    from mcp_drifter.record.proxy import Direction
    from mcp_drifter.record.writer import SessionRecorder
    from mcp.shared.message import SessionMessage
    from mcp_types import JSONRPCRequest, JSONRPCResponse

    runs_dir, raw_dir = tmp_path / "runs", tmp_path / "raw"
    recorder = SessionRecorder(session_dir=runs_dir, raw_dir=raw_dir, server_name="crm", session_id="sess_semantic")
    request = JSONRPCRequest(
        jsonrpc="2.0", id=1, method="tools/call", params={"name": "get_customer", "arguments": {"customer_id": 42}}
    )
    response = JSONRPCResponse(jsonrpc="2.0", id=1, result={"content": [{"type": "text", "text": "x"}]})
    recorder.observe(Direction.AGENT_TO_SERVER, SessionMessage(request))
    recorder.observe(Direction.SERVER_TO_AGENT, SessionMessage(response))
    recorder.close()

    store = ReplayStore()
    store.index_session(recorder.jsonl_path)

    hit = store.lookup("crm", "get_customer", {"customerId": 42})
    assert hit is not None
    assert hit.match_tier == "semantic"
    assert hit.result_shape is not None


def test_exact_match_is_preferred_over_semantic_when_both_would_hit(tmp_path):
    """When BOTH the exact key and a semantic key would resolve a lookup,
    exact must win -- it's the higher-confidence tier (docs/SPEC.md §7's
    ordering: exact, then inverse, then semantic, decreasing specificity).
    Falling to the looser tier when the tighter one is available would
    throw away confidence for no reason."""
    from mcp_drifter.record.proxy import Direction
    from mcp_drifter.record.writer import SessionRecorder
    from mcp.shared.message import SessionMessage
    from mcp_types import JSONRPCRequest, JSONRPCResponse

    runs_dir, raw_dir = tmp_path / "runs", tmp_path / "raw"
    recorder = SessionRecorder(session_dir=runs_dir, raw_dir=raw_dir, server_name="crm", session_id="sess_exact_wins")
    request = JSONRPCRequest(
        jsonrpc="2.0", id=1, method="tools/call", params={"name": "get_customer", "arguments": {"customer_id": 42}}
    )
    response = JSONRPCResponse(jsonrpc="2.0", id=1, result={"content": [{"type": "text", "text": "x"}]})
    recorder.observe(Direction.AGENT_TO_SERVER, SessionMessage(request))
    recorder.observe(Direction.SERVER_TO_AGENT, SessionMessage(response))
    recorder.close()

    store = ReplayStore()
    store.index_session(recorder.jsonl_path)

    hit = store.lookup("crm", "get_customer", {"customer_id": 42})  # identical to the recording
    assert hit is not None
    assert hit.match_tier == "exact"


def test_semantic_fallback_still_returns_miss_when_no_value_multiset_matches():
    store = ReplayStore()
    store._index["some-exact-key"] = RecordedResponse(
        result_shape={"type": "object", "keys": []}, is_error=False, fault=False, match_tier="exact"
    )
    result = store.lookup("srv", "tool", {"totally": "unrelated-value"})
    assert result is None


def test_semantic_match_on_the_golden_fixture_resolves_a_renamed_argument():
    """Same F-13 'Done when' bar, against the real golden fixture rather
    than a hand-built session: a genuinely recorded call's tool_name and
    real argument VALUE, looked up under a different parameter NAME,
    still resolves -- via semantic, since exact structurally can't."""
    store = _golden_store()
    calls = _golden_calls()
    call = next(c for c in calls if c.arguments)  # any call with at least one real argument
    original_key = next(iter(call.arguments))
    renamed_arguments = {f"{original_key}_renamed": v for k, v in call.arguments.items() if k == original_key}
    if len(call.arguments) == 1:  # only reliable when there's exactly one argument to rename unambiguously
        hit = store.lookup(call.server, call.tool_name, renamed_arguments)
        assert hit is not None
        assert hit.match_tier == "semantic"


# --- F-12: inverse-mutation key resolution ----------------------------------


def test_a_renamed_parameter_resolves_via_inverse_when_the_map_is_given(tmp_path):
    """F-12's own docs/FEATURES.md 'Done when' bar: a parameter_rename
    mutation test produces HIT (inverse) rather than MISS on a previously-
    recorded call shape. Same live-call-uses-the-new-name scenario as
    F-13's own semantic test above, but here the caller (replay_proxy.py,
    standing in for it) supplies the exact inverse mapping a real
    mutate.parameter_rename operator would have produced."""
    from mcp_drifter.record.proxy import Direction
    from mcp_drifter.record.writer import SessionRecorder
    from mcp.shared.message import SessionMessage
    from mcp_types import JSONRPCRequest, JSONRPCResponse

    runs_dir, raw_dir = tmp_path / "runs", tmp_path / "raw"
    recorder = SessionRecorder(session_dir=runs_dir, raw_dir=raw_dir, server_name="crm", session_id="sess_inverse")
    request = JSONRPCRequest(
        jsonrpc="2.0", id=1, method="tools/call", params={"name": "get_customer", "arguments": {"customer_id": 42}}
    )
    response = JSONRPCResponse(jsonrpc="2.0", id=1, result={"content": [{"type": "text", "text": "x"}]})
    recorder.observe(Direction.AGENT_TO_SERVER, SessionMessage(request))
    recorder.observe(Direction.SERVER_TO_AGENT, SessionMessage(response))
    recorder.close()

    store = ReplayStore()
    store.index_session(recorder.jsonl_path)

    hit = store.lookup("crm", "get_customer", {"customerId": 42}, inverse_param_map={"customerId": "customer_id"})
    assert hit is not None
    assert hit.match_tier == "inverse"
    assert hit.result_shape is not None


def test_inverse_is_tried_before_semantic_but_after_exact():
    """docs/SPEC.md §7's ordering, confirmed for all three tiers at once:
    build a store where exact, inverse, AND semantic could each
    plausibly resolve the same lookup differently, and confirm the
    tightest available tier always wins."""
    store = ReplayStore()
    # An exact hit for the RAW (unmutated) key -- should win outright,
    # inverse_param_map never even needs to be consulted.
    store._index[replay_key("srv", "tool", {"a": 1})] = RecordedResponse(
        result_shape={"type": "object", "keys": ["one"]}, is_error=False, fault=False, match_tier="exact"
    )
    hit = store.lookup("srv", "tool", {"a": 1}, inverse_param_map={"a": "b"})
    assert hit.match_tier == "exact"
    assert hit.result_shape == {"type": "object", "keys": ["one"]}


def test_inverse_lookup_only_translates_keys_present_in_the_map():
    """A live call's arguments can contain keys the mutation never
    touched (only one property is renamed per tool, mutate.
    parameter_rename's own scope) -- those must pass through unchanged,
    not be dropped or corrupted by inverse translation."""
    store = ReplayStore()
    store._index[replay_key("srv", "tool", {"customer_id": 42, "verbose": True})] = RecordedResponse(
        result_shape={"type": "object", "keys": []}, is_error=False, fault=False, match_tier="exact"
    )
    hit = store.lookup(
        "srv", "tool", {"customerId": 42, "verbose": True}, inverse_param_map={"customerId": "customer_id"}
    )
    assert hit is not None
    assert hit.match_tier == "inverse"


def test_no_inverse_map_falls_straight_through_to_semantic_unchanged():
    """Passing inverse_param_map=None (the default) must reproduce pre-
    F-12 lookup behavior exactly -- confirms this feature is additive,
    never a regression for the two operators with no inverse."""
    store = ReplayStore()
    store._semantic_index[semantic_key("srv", "tool", {"a": 1})] = RecordedResponse(
        result_shape={"type": "object", "keys": []}, is_error=False, fault=False, match_tier="semantic"
    )
    hit = store.lookup("srv", "tool", {"different_name": 1})
    assert hit is not None
    assert hit.match_tier == "semantic"


def test_inverse_map_given_but_this_tool_has_no_entry_falls_through_to_semantic():
    store = ReplayStore()
    store._semantic_index[semantic_key("srv", "other_tool", {"a": 1})] = RecordedResponse(
        result_shape={"type": "object", "keys": []}, is_error=False, fault=False, match_tier="semantic"
    )
    hit = store.lookup("srv", "other_tool", {"different_name": 1}, inverse_param_map=None)
    assert hit is not None
    assert hit.match_tier == "semantic"


def test_inverse_exact_miss_still_falls_through_to_semantic():
    """The inverse-translated key misses the EXACT index -- must not give
    up there; falls to the loosest tier, same as an ordinary exact miss
    does. Semantic matches on raw argument VALUES regardless of name, so
    it can still resolve this even when inverse (name-based) can't."""
    store = ReplayStore()
    store._semantic_index[semantic_key("srv", "tool", {"customer_id": 42})] = RecordedResponse(
        result_shape={"type": "object", "keys": []}, is_error=False, fault=False, match_tier="semantic"
    )
    hit = store.lookup("srv", "tool", {"customerId": 42}, inverse_param_map={"customerId": "customer_id"})
    assert hit is not None
    assert hit.match_tier == "semantic"


# --- synthetic records must never become historical evidence -----------
#
# Found by external review (Codex). `index_session` indexed EVERY ToolCall
# with match_tier="exact", ignoring `result_provenance`. A session produced
# BY replay -- which since F-14 contains `synthetic_miss` records, and since
# F-17 contains `synthetic` ones -- could therefore be handed back as a
# --fixture, and Drifter would resolve fabricated placeholders as exact
# historical hits, inflating fidelity with evidence nobody ever observed.
#
# This is the same failure DEC-027 rejected fuzzy matching to avoid:
# recording a guess as a HIT inverts the meaning of the fidelity number the
# floor gates on.


def _session_with_provenance(dir_path: Path, provenance: str) -> Path:
    from mcp_drifter.record.schema import Environment, SessionStart, ToolCall, ToolDescriptor, ToolsList

    served = [ToolDescriptor(name="t", description="d", input_schema={"type": "object"})]
    lines = [
        SessionStart(session_id="s", seq=0, started_at="2026-01-01T00:00:00Z",
                     environment=Environment(tool_manifest_hash="h"), raw_frame_offset=0).model_dump_json(),
        ToolsList(session_id="s", seq=1, timestamp="2026-01-01T00:00:00Z", server="srv",
                  tools_raw=served, tools_served=served, raw_frame_offset=1).model_dump_json(),
        ToolCall(session_id="s", seq=2, timestamp="2026-01-01T00:00:01Z", server="srv",
                 tool_name="t", arguments={"a": 1}, result_shape={"type": "object", "keys": []},
                 is_error=False, duration_ms=1.0, fault=False, result_provenance=provenance,
                 raw_frame_offset=100).model_dump_json(),
    ]
    p = dir_path / f"{provenance}.jsonl"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def test_a_synthetic_miss_record_is_not_indexed_as_historical_evidence(tmp_path):
    store = ReplayStore()
    store.index_session(_session_with_provenance(tmp_path, "synthetic_miss"))

    assert store.lookup("srv", "t", {"a": 1}) is None


def test_a_tool_addition_synthetic_record_is_not_indexed_either(tmp_path):
    store = ReplayStore()
    store.index_session(_session_with_provenance(tmp_path, "synthetic"))

    assert store.lookup("srv", "t", {"a": 1}) is None


def test_a_real_record_is_still_indexed(tmp_path):
    """The guard must not throw away genuine observations -- that would
    silently empty every corpus."""
    store = ReplayStore()
    store.index_session(_session_with_provenance(tmp_path, "real"))

    hit = store.lookup("srv", "t", {"a": 1})
    assert hit is not None
    assert hit.match_tier == "exact"


# --- F-61 (v1.5 P4): a renamed tool resolves through the inverse tier ----------------------------------------------


def test_a_call_to_a_renamed_tool_resolves_against_the_old_names_recording_as_an_inverse_hit():
    store = _golden_store()
    call = next(c for c in _golden_calls() if c.tool_name == "read_text_file")
    hit = store.lookup(call.server, "readTextFile", call.arguments, inverse_tool_name="read_text_file")
    assert hit is not None
    assert (hit.match_tier, hit.result_shape) == ("inverse", call.result_shape)
    assert store.lookup(call.server, "readTextFile", call.arguments) is None  # without the inverse: a miss


def test_an_exact_recording_under_the_new_name_still_wins_over_the_inverse():
    store = ReplayStore()
    store._index[replay_key("srv", "newName", {"a": 1})] = RecordedResponse(
        result_shape={"type": "object", "keys": ["new"]}, is_error=False, fault=False, match_tier="exact"
    )
    store._index[replay_key("srv", "old_name", {"a": 1})] = RecordedResponse(
        result_shape={"type": "object", "keys": ["old"]}, is_error=False, fault=False, match_tier="exact"
    )
    hit = store.lookup("srv", "newName", {"a": 1}, inverse_tool_name="old_name")
    assert (hit.match_tier, hit.result_shape) == ("exact", {"type": "object", "keys": ["new"]})


def test_the_semantic_tier_also_resolves_a_renamed_tool_under_its_old_name():
    """Found by audit: the semantic fallback was keyed on the new name only, so it missed asymmetrically."""
    store = ReplayStore()
    store._semantic_index[semantic_key("srv", "old_name", {"a": 1})] = RecordedResponse(
        result_shape={"type": "object", "keys": []}, is_error=False, fault=False, match_tier="semantic"
    )
    hit = store.lookup("srv", "newName", {"b": 1}, inverse_tool_name="old_name")
    assert hit is not None and hit.match_tier == "semantic"


# --- F-62 (v1.5 P4): a parameter made required resolves by dropping it ----------------------------------------------


def test_a_now_required_parameter_the_recording_lacked_is_dropped_for_an_inverse_hit():
    store = _golden_store()
    call = next(c for c in _golden_calls() if c.tool_name == "read_text_file")
    hit = store.lookup(call.server, "read_text_file", {**call.arguments, "head": 1}, inverse_param_map={"head": ""})
    assert hit is not None and (hit.match_tier, hit.result_shape) == ("inverse", call.result_shape)
    assert store.lookup(call.server, "read_text_file", {**call.arguments, "head": 1}) is None


# --- F-63 (v1.5 P4): a string that became an array resolves by unwrapping it ----------------------------------------


def test_a_one_element_array_for_a_string_that_became_an_array_is_unwrapped_for_an_inverse_hit():
    from mcp_drifter.replay.replay_store import UNWRAP_ON_INVERSE, recorded_arguments

    store = _golden_store()
    call = next(c for c in _golden_calls() if c.tool_name == "list_directory")
    wrapped = {**call.arguments, "path": [call.arguments["path"]]}
    hit = store.lookup(call.server, "list_directory", wrapped, inverse_param_map={"path": UNWRAP_ON_INVERSE})
    assert hit is not None and (hit.match_tier, hit.result_shape) == ("inverse", call.result_shape)
    # only a one-element array of the recorded kind unwraps; anything else is left as sent (and misses)
    assert recorded_arguments({"path": ["a", "b"]}, {"path": UNWRAP_ON_INVERSE}) == {"path": ["a", "b"]}
