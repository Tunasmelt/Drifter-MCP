"""Explicit response fixtures for content-dependent offline replay.

These values are authored test data. They are never inferred from recorded
payloads and never written into the shape-only observation format.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml
from mcp import types
from pydantic import TypeAdapter, ValidationError

from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import ToolCall
from mcp_drifter.replay.replay_store import recorded_arguments, replay_key


class AuthoredResponseError(ValueError):
    pass


@dataclass(frozen=True)
class AuthoredResponses:
    server: str
    by_key: dict[str, types.CallToolResult]
    # F-64: which keys are authored fixtures, when recorded payloads share this source
    # (`replay/recorded_payloads.with_recorded_payloads`). None means every key is authored.
    authored_keys: frozenset[str] | None = None

    def _key(self, tool_name: str, arguments: dict, inverse_param_map: dict[str, str] | None) -> str | None:
        """Exact key, then the inverse-mapped one; authored fixtures are tried on both before any recorded payload
        (found by audit: a recorded payload on the exact key beat an authored one on the inverse key)."""
        keys = [replay_key(self.server, tool_name, arguments)]
        if inverse_param_map:
            keys.append(replay_key(self.server, tool_name, recorded_arguments(arguments, inverse_param_map)))
        authored = [k for k in keys if k in self.by_key and (self.authored_keys is None or k in self.authored_keys)]
        return next(iter(authored), next((k for k in keys if k in self.by_key), None))

    def lookup(
        self,
        tool_name: str,
        arguments: dict,
        inverse_param_map: dict[str, str] | None = None,
    ) -> types.CallToolResult | None:
        return self.lookup_source(tool_name, arguments, inverse_param_map)[0]

    def lookup_source(
        self,
        tool_name: str,
        arguments: dict,
        inverse_param_map: dict[str, str] | None = None,
    ) -> tuple[types.CallToolResult | None, bool]:
        """The response for this request and whether it is an authored fixture (False for a recorded payload)."""
        key = self._key(tool_name, arguments, inverse_param_map)
        if key is None:
            return None, False
        authored = self.authored_keys is None or key in self.authored_keys
        return self.by_key[key].model_copy(deep=True), authored


def load_authored_responses(
    path: Path,
    server: str,
    session_paths: Sequence[Path],
) -> AuthoredResponses:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise AuthoredResponseError(f"cannot read authored response fixture {path}: {exc}") from exc
    if not isinstance(document, dict) or document.get("version") != 1:
        raise AuthoredResponseError("authored response fixture must be a mapping with version: 1")
    if document.get("server") != server:
        raise AuthoredResponseError(
            f"authored response fixture server {document.get('server')!r} does not match {server!r}"
        )
    responses = document.get("responses")
    if not isinstance(responses, list) or not responses:
        raise AuthoredResponseError("authored response fixture needs a non-empty responses list")

    corpus_keys = {
        replay_key(record.server, record.tool_name, record.arguments)
        for session_path in session_paths
        for record in read_session(session_path)
        if isinstance(record, ToolCall) and record.server == server and record.result_provenance == "real"
    }
    adapter = TypeAdapter(types.CallToolResult)
    indexed: dict[str, types.CallToolResult] = {}
    for number, entry in enumerate(responses, 1):
        if not isinstance(entry, dict) or not isinstance(entry.get("tool_name"), str) or not isinstance(entry.get("arguments"), dict):
            raise AuthoredResponseError(f"response {number} needs tool_name, arguments, and result")
        key = replay_key(server, entry["tool_name"], entry["arguments"])
        if key not in corpus_keys:
            raise AuthoredResponseError(
                f"response {number} ({entry['tool_name']}) is not present in the recorded corpus"
            )
        if key in indexed:
            raise AuthoredResponseError(f"response {number} duplicates an earlier exact request")
        try:
            indexed[key] = adapter.validate_python(entry.get("result"))
        except ValidationError as exc:
            raise AuthoredResponseError(f"response {number} has an invalid CallToolResult: {exc}") from exc
    return AuthoredResponses(server=server, by_key=indexed)
