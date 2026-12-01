"""Unit tests for record/redact.py's pattern coverage and false-positive rate.

test_redaction.py (the F-04 integration test) proves the three named secret
shapes never reach disk end-to-end. These tests are narrower and faster:
they pin down what the high-entropy catch-all does and doesn't flag, since
an over-eager catch-all would make Drifter's recordings useless (every tool
name and identifier redacted) in the name of a guarantee nothing needed.
"""

import json

from mcp_drifter.record.redact import is_redaction_marker, redact_rpc_payload, redact_secrets, redact_string

PLANTED_OPENAI_KEY = "sk-" + "abcd1234EFGH5678ijkl9012MNOP3456qrst7890UVWX"
PLANTED_BEARER_TOKEN = "Bearer xT9fL2mQ8vC4nR7pW1sD6hK3jY5bE0gA"
PLANTED_JWT = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0."
    "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
)


def test_openai_key_redacted():
    assert PLANTED_OPENAI_KEY not in redact_string(f"key={PLANTED_OPENAI_KEY}")


def test_bearer_token_redacted():
    assert PLANTED_BEARER_TOKEN not in redact_string(f"Authorization: {PLANTED_BEARER_TOKEN}")


def test_jwt_redacted():
    assert PLANTED_JWT not in redact_string(f"token={PLANTED_JWT}")


def test_high_entropy_catch_all_redacts_random_token_of_unknown_shape():
    # 32 random-looking chars, no recognizable prefix/structure.
    random_token = "aQ7xM2pL9zR4vN8kT1wC6hB3jY5fD0gS"
    assert is_redaction_marker(redact_string(random_token))


# --- F-10 fix: the marker distinguishes different secrets ------------------
# Previously a real, documented limitation (FEATURES.md F-10, fixed this
# round): every secret redacted to the SAME fixed "[REDACTED]" placeholder,
# so `drifter stats`' retry-rate heuristic (identical-consecutive-arguments)
# misdetected two calls using two DIFFERENT real secrets as a retry. Fixed by
# making the marker a deterministic hash of the matched value instead of a
# constant -- these tests pin down the two properties that actually matter:
# different secrets must produce different markers (the fix), and the SAME
# secret must always produce the SAME marker (required for `drifter stats`'
# retry detection AND `replay/replay_store.py`'s tier-1 exact-key replay to
# keep working at all -- see redact.py's own module docstring for why this
# can't be salted).


def test_two_different_secrets_redact_to_different_markers():
    key_a = "sk-" + "a" * 30
    key_b = "sk-" + "b" * 30
    assert redact_string(key_a) != redact_string(key_b)


def test_the_same_secret_always_redacts_to_the_same_marker():
    assert redact_string(PLANTED_OPENAI_KEY) == redact_string(PLANTED_OPENAI_KEY)
    assert redact_secrets({"k": PLANTED_JWT}) == redact_secrets({"k": PLANTED_JWT})


def test_ordinary_identifiers_survive_untouched():
    for benign in [
        "invoice_creation",
        "get_customer",
        "customer-42-onboarding-flow",
        "a normal English sentence with several words in it",
        "https://api.example.com/v1/customers/42",
    ]:
        assert redact_string(benign) == benign


def test_redact_secrets_recurses_through_nested_structures():
    nested = {"outer": {"inner": [PLANTED_OPENAI_KEY, {"deep": PLANTED_JWT}]}}
    result = redact_secrets(nested)
    assert is_redaction_marker(result["outer"]["inner"][0])
    assert is_redaction_marker(result["outer"]["inner"][1]["deep"])


def test_redact_secrets_does_not_mutate_input():
    original = {"api_key": PLANTED_OPENAI_KEY}
    redact_secrets(original)
    assert original["api_key"] == PLANTED_OPENAI_KEY


def test_non_string_non_container_values_pass_through_unchanged():
    """redact_secrets recurses into dict/list and redacts str -- every
    other type (int, bool, None, float) has no string to match against
    and must survive completely untouched, not be stringified or
    dropped."""
    for value in (42, True, False, None, 3.14):
        assert redact_secrets(value) == value
        assert redact_secrets({"k": value})["k"] == value


def test_a_secret_embedded_in_surrounding_text_preserves_the_rest():
    """redact_string does a substring substitution (pattern.sub), not a
    whole-string replace-if-matched -- confirmed here with exact expected
    output, not just "the secret is gone" (already covered) but "the
    surrounding benign text survives," which matters for keeping redacted
    recordings actually useful to read."""
    text = f"Please use this key: {PLANTED_OPENAI_KEY} when calling the API."
    result = redact_string(text)
    assert result.startswith("Please use this key: [REDACTED:")
    assert result.endswith("] when calling the API.")
    assert PLANTED_OPENAI_KEY not in result


def test_empty_string_and_empty_containers_do_not_crash():
    assert redact_string("") == ""
    assert redact_secrets({}) == {}
    assert redact_secrets([]) == []
    assert redact_secrets({"nested": {"empty_list": []}}) == {"nested": {"empty_list": []}}


# --- redact_rpc_payload: structural scoping (F-03's raw-mirror path) --------
# Previously untested directly -- only exercised indirectly through
# test_redaction.py's end-to-end planted-secret check, which never
# confirmed the ENVELOPE fields (jsonrpc/id/method) survive untouched
# specifically because they're structurally exempt, not because no
# secret-shaped string happened to land there.


def test_redact_rpc_payload_only_touches_params_result_and_error_data():
    raw = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"api_key": PLANTED_OPENAI_KEY},
        "result": {"token": PLANTED_JWT},
    }
    redacted = redact_rpc_payload(raw)
    assert redacted["jsonrpc"] == "2.0"  # envelope fields untouched
    assert redacted["id"] == 7
    assert redacted["method"] == "tools/call"
    assert is_redaction_marker(redacted["params"]["api_key"])
    assert is_redaction_marker(redacted["result"]["token"])


def test_redact_rpc_payload_redacts_error_data_specifically():
    raw = {
        "jsonrpc": "2.0",
        "id": 8,
        "error": {"code": -32000, "message": "failed", "data": {"leaked": PLANTED_BEARER_TOKEN}},
    }
    redacted = redact_rpc_payload(raw)
    assert redacted["error"]["code"] == -32000  # structural error fields untouched
    assert redacted["error"]["message"] == "failed"
    assert is_redaction_marker(redacted["error"]["data"]["leaked"])


def test_redact_rpc_payload_does_not_mutate_the_input_dict():
    raw = {"jsonrpc": "2.0", "id": 1, "params": {"api_key": PLANTED_OPENAI_KEY}}
    redact_rpc_payload(raw)
    assert raw["params"]["api_key"] == PLANTED_OPENAI_KEY


def test_redact_rpc_payload_handles_a_message_with_none_of_the_optional_fields():
    """A bare request/response with no params, result, or error at all
    (e.g. a notification) must pass through without KeyError."""
    raw = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert redact_rpc_payload(raw) == raw


# --- error.message: a real leak, found by external review (Codex) --------
#
# `redact_rpc_payload` was scoped to params / result / error.data, and its
# own docstring said so. The scoping is wrong: `error.message` is
# caller-visible text a server frequently builds by interpolating the very
# credential that failed ("authentication failed for sk-ant-..."), so it is
# exactly as secret-bearing as the fields already covered, and it reaches
# the raw mirror on disk.
#
# Verified as a real leak before this fix, not assumed: the same planted
# key was correctly redacted in result.content, error.data and
# params.arguments, and survived verbatim in error.message alone.


_PLANTED = "sk-ant-api03-" + "A" * 48


def test_a_secret_in_error_message_is_redacted():
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -32000, "message": f"authentication failed for {_PLANTED}"},
    }

    out = json.dumps(redact_rpc_payload(payload))

    assert _PLANTED not in out


def test_redacting_an_error_preserves_its_structural_fields():
    """`code` is protocol structure, not payload -- redaction must not
    mangle it, or the raw mirror stops being re-parseable, which is the
    whole reason the envelope is left alone elsewhere.
    """
    payload = {
        "jsonrpc": "2.0",
        "id": 7,
        "error": {"code": -32000, "message": f"bad token {_PLANTED}", "data": {"k": _PLANTED}},
    }

    out = redact_rpc_payload(payload)

    assert out["error"]["code"] == -32000
    assert out["jsonrpc"] == "2.0"
    assert out["id"] == 7
    assert _PLANTED not in json.dumps(out)


def test_an_error_with_no_secret_keeps_its_message_readable():
    """Redaction must not blanket-scrub every error message -- a
    diagnostic that survives is the point of keeping the raw mirror.
    """
    payload = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found"}}

    out = redact_rpc_payload(payload)

    assert out["error"]["message"] == "Method not found"


# --- F-53 (1.0.1): key-named secrets and common token formats ----------------------------------------------
#
# Key matching rule (decided here, documented in record/redact.py): the key is normalised (camelCase split,
# lower-cased, `-` read as `_`) and matches when it EQUALS a listed name or ENDS with `_<name>`. So `Api-Key`,
# `apiKey`, `access_token` and `db_password` are secrets; `password_policy` (the name is a prefix, not the
# subject) is not.

from mcp_drifter.record.redact import _redaction_marker  # noqa: E402

GITHUB_CLASSIC = "ghp_" + "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"  # lowercase + digits: no entropy-rule hit
GITHUB_FINE = "github_pat_" + "11abcdefghij0123456789_" + "abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstu"
GOOGLE = "AIza" + "abcdefghijklmnopqrstuvwxyzabcdefghi"
HEX40 = "0123456789abcdef0123456789abcdef01234567"


def test_values_under_secret_key_names_are_redacted_whatever_they_look_like():
    assert redact_secrets({"password": "hunter2"}) == {"password": _redaction_marker("hunter2")}
    assert redact_secrets({"Api-Key": "abc"}) == {"Api-Key": _redaction_marker("abc")}
    assert redact_secrets({"client_secret": "x"}) == {"client_secret": _redaction_marker("x")}
    assert redact_secrets({"accessToken": "t0k"}) == {"accessToken": _redaction_marker("t0k")}
    assert redact_secrets({"headers": {"Authorization": "Basic dXNlcjpwYXNz"}}) == {
        "headers": {"Authorization": _redaction_marker("Basic dXNlcjpwYXNz")}
    }


def test_known_token_formats_are_redacted_inside_text():
    for secret in ("AKIAIOSFODNN7EXAMPLE", GITHUB_CLASSIC, GITHUB_FINE, "xoxb-123-456-abc", GOOGLE):
        assert redact_string(f"key {secret} end") == f"key {_redaction_marker(secret)} end", secret


def test_look_alikes_are_left_alone():
    assert redact_secrets({"password_policy": "min 8"}) == {"password_policy": "min 8"}
    assert redact_string("order a1b2c3d4e5f6") == "order a1b2c3d4e5f6"  # a 12-char hex id
    uuid = "123e4567-e89b-12d3-a456-426614174000"
    assert redact_string(uuid) == uuid
    assert redact_string("the token expired") == "the token expired"
    assert redact_secrets({"token_count": 3}) == {"token_count": 3}  # not a string: left alone


def test_a_bare_hex_run_is_left_alone_but_a_hex_secret_under_a_secret_key_is_not():
    """1.0.1 decision (docs/CHANGELOG.md): no bare-hex rule. A 40-hex string is a git commit id as often as a
    token, and a marker in a recorded argument makes `fixture capture` refuse the call. Under a secret key name it
    is redacted like any other value."""
    assert redact_string(f"commit {HEX40}") == f"commit {HEX40}"
    assert redact_secrets({"api_key": HEX40}) == {"api_key": _redaction_marker(HEX40)}


def test_a_value_that_is_already_a_marker_is_not_redacted_twice():
    """Replay re-redacts STORED arguments when it builds its index (replay_store.replay_key), so a stored marker
    under a secret key must come back unchanged, or every recording would stop matching itself."""
    marker = _redaction_marker("hunter2")
    assert redact_secrets({"password": marker}) == {"password": marker}
