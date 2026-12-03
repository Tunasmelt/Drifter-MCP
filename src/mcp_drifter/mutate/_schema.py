"""Shared by the schema-changing operators (F-62, F-63): whether replay will actually enforce a tool's input schema.

`replay_proxy._schema_violation` skips enforcement for a schema with an external `$ref` or one that is itself invalid,
so a mutation of such a schema changes nothing a call can observe: the run would silently test nothing.
"""

from __future__ import annotations

import jsonschema


def has_external_ref(node: object) -> bool:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and not ref.startswith("#"):
            return True
        return any(has_external_ref(v) for v in node.values())
    if isinstance(node, list):
        return any(has_external_ref(v) for v in node)
    return False


def enforceable(schema: dict) -> bool:
    """Whether replay will actually enforce this schema (`replay_proxy._schema_violation` skips a schema with an external
    `$ref` or one that is itself invalid). Found by audit: making a property required in a schema replay does not
    enforce changes nothing, so the run would silently test nothing."""
    if not isinstance(schema.get("properties"), dict) or has_external_ref(schema):
        return False
    try:  # also rejects a `required` that is not a list of names
        jsonschema.validators.validator_for(schema).check_schema(schema)
    except jsonschema.SchemaError:
        return False
    return True
