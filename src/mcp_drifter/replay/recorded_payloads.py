"""Content-aware replay (F-64, v1.5 P5): serve each recorded response's real payload, read from the session's existing
`.frames` file. Opt-in (`drifter run --replay-recorded-payloads`), local only, never a new recording mode (DEC-035).

Why: replay is shape-only by default, so a HIT comes back content-empty and an agent that reads a result to build its
next call loses the path (docs/SPEC.md §15 limitation 17). The payload was never missing: the raw mirror
(`record/writer.py`, `<raw>/<session_id>.frames`) already holds every response, redacted with the same rule as the
JSONL. Nothing here records anything new.

How a payload is found, and when it is refused:
- `ToolCall.raw_frame_offset` is the byte offset of the call's RESPONSE frame. The frame there must be a JSON-RPC
  response with a `result`, answering a `tools/call` request (the last one with its id before it) that names the
  record's tool with the record's (redacted) arguments, and its `compute_result_shape` must equal the record's
  `result_shape`. So a frames file from another session, or an edited one, is not trusted. Anything else counts as
  `unusable` and the call falls back to shape-only content.
- A payload with image, audio or blob content is not served (`binary`): redaction's entropy rule rewrites runs
  inside base64 data, so it would reach the agent corrupted.
- Only `result_provenance == "real"`, non-fault calls to the named server are read. A protocol fault is replayed as a
  fault, as before.
- Every payload is redacted AGAIN as it is loaded (`redact_secrets`, the current rule). A frame written by 1.0.0,
  before 1.0.1's key-name and token-format rules (F-53), would otherwise reach the agent with a value those rules
  catch: DEC-035's gate is "after 1.0.1's redaction fix", and this is what makes it hold for older recordings too.
- When several recordings share a request (same `replay_key`), the latest recording is served, by the same rule
  `ReplayStore` uses for the HIT: sessions in `started_at` order, later records replacing earlier ones.

Where the frames file is looked for, most specific first: `<session dir>/<id>.frames` (a corpus copied with its
frames), `$DRIFTER_RAW_DIR/<id>.frames` (what `drifter observe` honours; read relative to the current directory,
where observe reads it relative to drifter.yaml's), then `<session dir>/../raw/<id>.frames` (observe's default layout).
Paths are returned resolved, so `experiment.json` names them absolutely.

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
from mcp_drifter.record.schema import SessionStart, ToolCall
from mcp_drifter.record.writer import compute_result_shape
from mcp_drifter.replay.authored_responses import AuthoredResponses
from mcp_drifter.replay.replay_store import replay_key


@dataclass(frozen=True)
class RecordedPayloads:
    """What `load_recorded_payloads` found. `calls` counts every real, non-fault call to the server; each is `served`
    (a usable payload; a later recording of the same request replaces it), `missing_frames` (its session has no frames
    file), `unusable` (the frame failed a check above) or `binary` (it holds non-text content, not served)."""

    by_key: dict[str, types.CallToolResult] = field(default_factory=dict)
    calls: int = 0
    served: int = 0
    missing_frames: int = 0
    unusable: int = 0
    binary: int = 0
    frames_paths: tuple[Path, ...] = ()


def frames_path_for(session_path: Path, session_id: str) -> Path | None:
    name = f"{session_id}.frames"
    candidates = [session_path.parent / name]
    if os.environ.get("DRIFTER_RAW_DIR"):
        candidates.append(Path(os.environ["DRIFTER_RAW_DIR"]) / name)
    candidates.append(session_path.parent.parent / "raw" / name)
    return next((path.resolve() for path in candidates if path.is_file()), None)


def _response_frames(frames: Path) -> dict[int, tuple[dict, dict | None]]:
    """`{byte offset: (response, the tools/call request with its id sent before it)}`, read in one pass. Only
    `tools/call` requests are paired: the agent sends those, so a server-initiated request reusing the id (F-50) is
    never taken for it."""
    index: dict[int, tuple[dict, dict | None]] = {}
    requests: dict[object, dict] = {}
    offset = 0
    with frames.open("rb") as handle:
        for line in handle:
            here, offset = offset, offset + len(line)
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if message.get("method") == "tools/call":
                requests[_id_key(message.get("id"))] = message
            elif "method" not in message and isinstance(message.get("result"), dict):
                index[here] = (message, requests.pop(_id_key(message.get("id")), None))
    return index


def _id_key(value: object) -> str:
    return json.dumps(value)  # 1 and "1" are different JSON-RPC ids


def _has_binary(result: dict) -> bool:
    content = result.get("content")
    blocks: list = content if isinstance(content, list) else []
    return any(
        isinstance(b, dict) and (b.get("type") in ("image", "audio") or isinstance((b.get("resource") or {}).get("blob"), str))
        for b in blocks
    )


def _payload(entry: tuple[dict, dict | None] | None, call: ToolCall) -> types.CallToolResult | None:
    """The frame's payload, if it is this call's response: the request it answers names the same tool with the same
    (redacted) arguments, and its shape is the recorded one. Found by audit: shape alone let a same-shaped response
    from another session's frames through."""
    if entry is None:
        return None
    response, request = entry
    if request is None:
        return None
    raw_params = request.get("params")
    params: dict = raw_params if isinstance(raw_params, dict) else {}
    if params.get("name") != call.tool_name or redact_secrets(params.get("arguments") or {}) != call.arguments:
        return None
    result = response["result"]
    if compute_result_shape(result) != call.result_shape:
        return None
    try:
        return types.CallToolResult.model_validate(redact_secrets(result))
    except ValidationError:
        return None


def _started_at(session_path: Path) -> str:
    try:
        first = next(iter(read_session(session_path)))
    except Exception:
        return ""
    return first.started_at if isinstance(first, SessionStart) else ""


def load_recorded_payloads(session_paths: Sequence[Path], server: str) -> RecordedPayloads:
    """Sessions are read in recording order (`SessionStart.started_at`) and a later recording of the same request
    replaces an earlier one: the same last-writer-wins rule `ReplayStore.index_sessions` resolves a HIT with, so the
    payload served is the one the HIT came from (found by audit: the first, in file-name order, was served)."""
    by_key: dict[str, types.CallToolResult] = {}
    calls = served = missing = unusable = binary = 0
    used: list[Path] = []
    for session_path in sorted(session_paths, key=_started_at):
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
        index = _response_frames(frames)
        session_served = 0
        for record in records:
            entry = index.get(record.raw_frame_offset)
            payload = _payload(entry, record)
            if payload is None:
                unusable += 1
                continue
            if entry is not None and _has_binary(entry[0]["result"]):
                binary += 1
                continue
            by_key[replay_key(server, record.tool_name, record.arguments)] = payload
            session_served += 1
        served += session_served
        if session_served:
            used.append(frames)
    return RecordedPayloads(by_key, calls, served, missing, unusable, binary, tuple(used))


def with_recorded_payloads(
    authored: AuthoredResponses | None, payloads: RecordedPayloads, server: str
) -> AuthoredResponses:
    """One response source for replay: authored fixtures first, then recorded payloads. `lookup_source` says which."""
    authored_keys = frozenset(authored.by_key) if authored is not None else frozenset()
    by_key = {**payloads.by_key, **(authored.by_key if authored is not None else {})}
    return AuthoredResponses(server=server, by_key=by_key, authored_keys=authored_keys)
