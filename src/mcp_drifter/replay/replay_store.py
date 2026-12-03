"""Replay store (F-11 + F-13 + F-12): docs/SPEC.md §7's full three-tier
scheme — exact-key, inverse-mutation, and semantic. F-12 was deferred at
Gate 2 for exactly the reason its own docs/FEATURES.md entry states ("needs a
real mutation's recorded inverse to resolve against") — built once
`mutate.parameter_rename` (F-40) gave it one: `lookup`'s
`inverse_param_map` parameter, populated by `replay/replay_proxy.py` from
the active mutation's own `MutationLogEntry.inverse` mappings.

Indexes every recorded `ToolCall` from one or more session JSONL files under
`sha256(server + tool_name + canonical_json(args))`, so a later request with
identical (server, tool_name, args) resolves to HIT with the originally
recorded `result_shape`/`is_error`/`fault` — no live call needed.

F-13 (semantic, docs/SPEC.md §7 tier 3): built after docs/SPEC.md §15
limitation 16's real evidence (Gate 4's real second-user test) reframed this
from "nice to have for later mutation operators" to "possibly blocking
exact-tier replay's real-world viability against ANY real, curious agent" —
a fresh agent invocation naturally diverges from a single recorded
trajectory (different intermediate calls, different parameter naming a
mutation or the agent's own client library introduces) in ways exact-key
matching structurally cannot resolve. `lookup()` now falls back to a
looser, second index keyed on the sorted MULTISET of argument VALUES,
ignoring parameter names entirely, when the exact key misses. Every
lookup still either resolves (exact or semantic) or MISSes; there is no
fuzzy/partial-value matching at either tier, and MISS remains an ordinary,
expected outcome (falls through to synthetic response generation, F-14 —
not built yet either), never an error.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from mcp_drifter.record.reader import read_session
from mcp_drifter.record.redact import redact_secrets
from mcp_drifter.record.schema import SessionStart, ToolCall

MatchTier = Literal["exact", "semantic", "inverse"]


@dataclass(frozen=True)
class RecordedResponse:
    """What a HIT resolves to — enough to reconstruct a structurally
    faithful synthetic response (F-14, later) without ever needing the
    live tool again. Never carries the actual result payload:
    `result_shape` is exactly what was recorded (F-02/F-04's shape-only,
    secrets-redacted rule) — replay inherits that redaction boundary,
    it doesn't reopen it.
    """

    result_shape: dict | None
    is_error: bool | None
    fault: bool | None
    match_tier: MatchTier


# F-62: an inverse_param_map value meaning "drop this key" (a property param_now_required made required, which the
# recorded call did not send). No JSON-Schema property is named "".
DROP_ON_INVERSE = ""
# F-63: an inverse_param_map value meaning "unwrap a one-element array" (a string type_or_enum_change turned into an
# array of strings; the recorded call sent the bare string). NUL cannot appear in a real property name.
UNWRAP_ON_INVERSE = "\x00unwrap"


def recorded_arguments(arguments: dict, inverse_param_map: dict[str, str]) -> dict:
    """A live call's arguments in the form the corpus recorded them: renamed keys mapped back (parameter_rename), and
    a key mapped to DROP_ON_INVERSE removed (param_now_required, F-62: the recorded call did not send it). The one
    place this translation lives, so the store and authored responses cannot disagree."""
    translated: dict = {}
    for key, value in arguments.items():
        target = inverse_param_map.get(key, key)
        if target == DROP_ON_INVERSE:
            continue
        if target == UNWRAP_ON_INVERSE:
            # F-63: only a one-element array of a string unwraps; anything else is left as sent (and misses).
            translated[key] = value[0] if isinstance(value, list) and len(value) == 1 and isinstance(value[0], str) else value
            continue
        translated[target] = value
    return translated


def replay_key(server: str, tool_name: str, arguments: dict) -> str:
    """`sha256(server + tool + canonical_json(args))` — docs/SPEC.md §7 tier 1.

    Arguments are redacted the same way `record/writer.py` redacts them
    before writing (`redact_secrets`, deterministic, no salt) — a
    recorded `ToolCall.arguments` is already the redacted form, so a
    lookup computed over raw, unredacted live arguments would silently
    and permanently miss every call whose arguments ever contained a
    secret-shaped value. Redacting on both the index and lookup sides
    keeps the two consistent regardless of which one the caller has in
    hand.

    "Canonical" means `sort_keys` + no incidental whitespace: two
    argument dicts built via different code paths (different key
    insertion order) must hash identically when their key/value pairs
    are the same, or an exact match that should hit would miss instead.
    """
    canonical_args = json.dumps(redact_secrets(arguments), sort_keys=True, separators=(",", ":"))
    payload = server + tool_name + canonical_args
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def semantic_key(server: str, tool_name: str, arguments: dict) -> str:
    """`sha256(server + tool + canonical_json(sorted multiset of argument
    VALUES))` — docs/SPEC.md §7 tier 3, ignoring parameter names entirely.

    Redacted the same way and for the same reason `replay_key` already is
    (`record/redact.py`) — a lookup computed over raw, unredacted live
    arguments must still match an index built from already-redacted
    recorded ones.

    "Multiset," not "set": each value is independently canonicalized
    (`sort_keys` + no incidental whitespace, matching `replay_key`'s own
    canonicalization) and the resulting list of canonical value-strings is
    sorted and re-encoded as one JSON array — NOT concatenated as bare
    strings, which would risk an ambiguous boundary between two adjacent
    values. Sorting a `list`, not building a `set`, preserves duplicates:
    `{"a": 5, "b": 5}` (the value 5 twice) must hash differently from
    `{"a": 5}` (5 once), which a set-based multiset would collapse.
    """
    redacted = redact_secrets(arguments)
    canonical_values = sorted(json.dumps(v, sort_keys=True, separators=(",", ":")) for v in redacted.values())
    canonical_multiset = json.dumps(canonical_values, separators=(",", ":"))
    payload = server + tool_name + canonical_multiset
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ReplayStore:
    """In-memory exact-key + semantic (F-11/F-13) index over one or more
    recorded sessions."""

    def __init__(self) -> None:
        self._index: dict[str, RecordedResponse] = {}
        self._semantic_index: dict[str, RecordedResponse] = {}

    def index_session(self, path: Path) -> None:
        """Indexes every `ToolCall` record in one session JSONL file, under
        both its exact key and its semantic key.

        Last-writer-wins on a repeated key (the same call recorded
        twice, e.g. a genuine retry) — the most recent recording is the
        most representative of current tool behavior, matching this
        project's existing precedent for a repeated-value index
        (`record/segment.py`'s data-flow value index uses the same
        rule, for the same reason). Applies independently to each index:
        a repeated EXACT key and a repeated SEMANTIC key are each their
        own last-writer-wins sequence, since the two indexes serve
        different, independently-updated lookups.
        """
        for record in read_session(path):
            if isinstance(record, ToolCall):
                # Only genuinely OBSERVED calls become evidence. A session
                # produced BY replay carries synthesized placeholders --
                # `synthetic` (F-17 tool_addition) and, since F-14,
                # `synthetic_miss` -- and such a session can legitimately be
                # handed back as a --fixture. Indexing those would resolve
                # fabricated content as exact historical hits and inflate
                # the very fidelity number the floor gates on, which is the
                # failure DEC-027 rejected fuzzy matching to avoid. Found
                # by external review; see tests/replay/test_replay_store.py.
                if record.result_provenance != "real":
                    continue
                response = RecordedResponse(
                    result_shape=record.result_shape,
                    is_error=record.is_error,
                    fault=record.fault,
                    match_tier="exact",
                )
                self._index[replay_key(record.server, record.tool_name, record.arguments)] = response
                self._semantic_index[semantic_key(record.server, record.tool_name, record.arguments)] = replace(
                    response, match_tier="semantic"
                )

    def index_sessions(self, paths: Sequence[Path]) -> None:
        """Indexes every session in `paths` into this one store — DEC-027(b)'s
        corpus replay (docs/CHANGELOG.md).

        docs/PHASES.md R3: `index_session`'s own last-writer-wins docstring
        claims "the most recent recording is the most representative," but
        that was only true for repeated keys WITHIN one file (chronological
        by construction — a session's own records are written in order).
        Across MULTIPLE files, this method used to just walk `paths` in
        whatever order the caller handed them — and the one real caller,
        `replay/corpus.py`'s `resolve_session_paths`, hands them back
        `sorted(path.glob("*.jsonl"))`: alphabetical by filename (a random
        session-id hex string), not by recording time. "Most recent wins"
        was therefore accidental — it meant "whichever file happens to sort
        last alphabetically," which `replay/corpus.py`'s own separate
        manifest-selection code already knew to avoid (it explicitly sorts
        candidate manifests by `started_at` before picking the newest).

        Defined policy, explicit now: every session's real recorded
        `SessionStart.started_at` is read first, `paths` are indexed in that
        order, and `index_session`'s per-file last-writer-wins does the rest
        — so the response that ends up served for a repeated key is the one
        from whichever RECORDING actually happened last, not whichever
        FILENAME sorts last. A session with no readable `SessionStart` (a
        corrupt or non-conforming file) sorts first, deliberately, matching
        this project's convention that unusable data does not override real
        data — never that it crashes the corpus build.
        """
        def _started_at(path: Path) -> str:
            try:
                first = next(iter(read_session(path)))
            except Exception:
                return ""
            return first.started_at if isinstance(first, SessionStart) else ""

        for path in sorted(paths, key=_started_at):
            try:
                self.index_session(path)
            except Exception:
                # Matches _started_at's own tolerance above: an unreadable
                # file sorted first (as the "earliest" possible timestamp)
                # and now contributes nothing rather than crashing the
                # whole corpus build over one bad file.
                continue

    def lookup(
        self,
        server: str,
        tool_name: str,
        arguments: dict,
        inverse_param_map: dict[str, str] | None = None,
        inverse_tool_name: str | None = None,
    ) -> RecordedResponse | None:
        """HIT (the recorded response) or MISS (`None`) — never raises
        for an unmatched key. See this module's docstring: MISS is
        ordinary here, not an error condition.

        docs/SPEC.md §7's full three-tier ordering, decreasing specificity:
        exact, inverse, semantic. Tries the exact key first (`arguments`
        as given); only falls back to the next tier on a miss, never the
        reverse, so a tighter match available is never discarded in favor
        of a looser one.

        `inverse_param_map` (F-12), if given, is `{new_param_name:
        old_param_name}` for THIS tool under the currently-active
        mutation (`mutate.parameter_rename`'s own inverse — the caller,
        `replay/replay_proxy.py`, holds the per-tool mapping and passes
        in only the slice relevant to `tool_name`; this class has no
        mutation-specific knowledge itself, matching this project's
        module dependency order — `replay/` is upstream of `mutate/`
        and must not import from it). When given, a live call using the
        NEW parameter name is translated back to the OLD name and looked
        up again under the exact index — recovering the original,
        pre-mutation key exactly, not a fuzzy approximation, which is
        why an inverse hit gets the same full fidelity weight as an
        exact one (`evaluate.baseline._run_fidelity`) despite being
        reported as its own tier. A key in `arguments` that isn't in
        `inverse_param_map` passes through unchanged — this only
        reverses parameters that were actually renamed, not every
        argument on the call. A key mapped to DROP_ON_INVERSE (F-62) is
        removed instead: that recovers the recorded key, but the recording
        answered a call WITHOUT the value, so it is exact only when the
        value matches what the server assumed (SPEC §15 limitation 29).
        """
        exact_hit = self._index.get(replay_key(server, tool_name, arguments))
        if exact_hit is not None:
            return exact_hit
        if inverse_param_map:
            de_mutated_args = recorded_arguments(arguments, inverse_param_map)
            inverse_hit = self._index.get(replay_key(server, tool_name, de_mutated_args))
            if inverse_hit is not None:
                return replace(inverse_hit, match_tier="inverse")
        # F-61: `inverse_tool_name` is the tool's name before tool_rename renamed it. The call is looked up again,
        # exactly, under the name it was recorded with: the same pre-mutation key recovered precisely, so it is an
        # inverse-tier hit with full fidelity weight, like a reversed parameter rename.
        if inverse_tool_name is not None:
            renamed_hit = self._index.get(replay_key(server, inverse_tool_name, arguments))
            if renamed_hit is not None:
                return replace(renamed_hit, match_tier="inverse")
        semantic_hit = self._semantic_index.get(semantic_key(server, tool_name, arguments))
        if semantic_hit is None and inverse_tool_name is not None:
            # The semantic tier too, under the recorded name, so a renamed tool is not missed where the baseline hit.
            semantic_hit = self._semantic_index.get(semantic_key(server, inverse_tool_name, arguments))
        return semantic_hit
