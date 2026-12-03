"""Content-aware replay (F-64, v1.5 P5): serve each recorded response's real payload, read from the session's existing
`.frames` file. Opt-in (`drifter run --replay-recorded-payloads`), local only, never a new recording mode (DEC-035).

Why: replay is shape-only by default, so a HIT comes back content-empty and an agent that reads a result to build its
next call loses the path (docs/SPEC.md §15 limitation 17). The payload was never missing: the raw mirror
(`record/writer.py`, `<raw>/<session_id>.frames`) already holds every response, redacted with the same rule as the
JSONL. Nothing here records anything new.

How a payload is found, and when it is refused:
- `ToolCall.raw_frame_offset` is the byte offset of the call's RESPONSE frame. The frame there must be a JSON-RPC
  response with a `result` (not an error, not a request) that parses as a `CallToolResult`, and its
  `compute_result_shape` must equal the record's own `result_shape`, so a frames file that does not belong to the
  session (or was edited) is not trusted. Anything else counts as `unusable` and the call falls back to shape-only
  content.
- Only `result_provenance == "real"`, non-fault calls to the named server are read. A protocol fault is replayed as a
  fault, as before.
- Every payload is redacted AGAIN as it is loaded (`redact_secrets`, the current rule). A frame written by 1.0.0,
  before 1.0.1's key-name and token-format rules (F-53), would otherwise reach the agent with a value those rules
  catch: DEC-035's gate is "after 1.0.1's redaction fix", and this is what makes it hold for older recordings too.
- When several recordings share a request (same `replay_key`), the first in corpus order is served.

Where the frames file is looked for, most specific first: `<session dir>/<id>.frames` (a corpus copied with its
frames), `$DRIFTER_RAW_DIR/<id>.frames` (what `drifter observe` honours), then `<session dir>/../raw/<id>.frames`
(observe's default layout).

What it is not: it does not change matching, fidelity or the record schema. A served payload is still an ordinary
`real` HIT in the run's recording (the frozen `ResultProvenance` has no new value). Authored response fixtures win over
recorded payloads (`with_recorded_payloads`).
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from mcp import types
from pydantic import ValidationError

from mcp_drifter.record.reader import read_session
from mcp_drifter.record.redact import redact_secrets
from mcp_drifter.record.schema import ToolCall
from mcp_drifter.record.writer import compute_result_shape
from mcp_drifter.replay.authored_responses import AuthoredResponses
from mcp_drifter.replay.replay_store import replay_key


@dataclass(frozen=True)
class RecordedPayloads:
    """What `load_recorded_payloads` found. `calls` counts every real, non-fault call to the server; each is `served`
    (a usable payload, possibly shared with an earlier identical request), `missing_frames` (its session has no
    frames file) or `unusable` (the frame failed a check above)."""

    by_key: dict[str, types.CallToolResult] = field(default_factory=dict)
    calls: int = 0
    served: int = 0
    missing_frames: int = 0
    unusable: int = 0
    frames_paths: tuple[Path, ...] = ()


def frames_path_for(session_path: Path, session_id: str) -> Path | None:
    name = f"{session_id}.frames"
    candidates = [session_path.parent / name]
    if os.environ.get("DRIFTER_RAW_DIR"):
        candidates.append(Path(os.environ["DRIFTER_RAW_DIR"]) / name)
    candidates.append(session_path.parent.parent / "raw" / name)
    return next((path for path in candidates if path.is_file()), None)


def _payload_at(frames: Path, call: ToolCall) -> types.CallToolResult | None:
    with frames.open("rb") as handle:
        handle.seek(call.raw_frame_offset)
        line = handle.readline()
    try:
        message = json.loads(line)
    except ValueError:
        return None
    if not isinstance(message, dict) or "method" in message or not isinstance(message.get("result"), dict):
        return None
    result = message["result"]
    if compute_result_shape(result) != call.result_shape:
        return None
    try:
        return types.CallToolResult.model_validate(redact_secrets(result))
    except ValidationError:
        return None


def load_recorded_payloads(session_paths: Sequence[Path], server: str) -> RecordedPayloads:
    by_key: dict[str, types.CallToolResult] = {}
    calls = served = missing = unusable = 0
    used: list[Path] = []
    for session_path in session_paths:
        records = [
            r for r in read_session(session_path)
            if isinstance(r, ToolCall) and r.server == server and r.result_provenance == "real" and not r.fault
        ]
        if not records:
            continue
        calls += len(records)
        frames = frames_path_for(session_path, records[0].session_id)
        if frames is None:
            missing += len(records)
            continue
        session_served = 0
        for record in records:
            payload = _payload_at(frames, record)
            if payload is None:
                unusable += 1
                continue
            by_key.setdefault(replay_key(server, record.tool_name, record.arguments), payload)
            session_served += 1
        served += session_served
        if session_served:
            used.append(frames)
    return RecordedPayloads(by_key, calls, served, missing, unusable, tuple(used))


def with_recorded_payloads(
    authored: AuthoredResponses | None, payloads: RecordedPayloads, server: str
) -> AuthoredResponses:
    """One response source for replay: authored fixtures first, then recorded payloads. `lookup_source` says which."""
    authored_keys = frozenset(authored.by_key) if authored is not None else frozenset()
    by_key = {**payloads.by_key, **(authored.by_key if authored is not None else {})}
    return AuthoredResponses(server=server, by_key=by_key, authored_keys=authored_keys)
