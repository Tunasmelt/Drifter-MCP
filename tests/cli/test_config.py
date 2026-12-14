"""Unit tests for cli/config.py's minimal drifter.yaml loader (F-09)."""

import os
import re

import pytest
from mcp.client.stdio import StdioServerParameters

from mcp_drifter.cli.config import ConfigError, ServerConfig, assertions_for, find_task, load_config, server_target

VALID_YAML = """
version: 1
servers:
  - name: crm
    command: ["npx", "-y", "@mcp/server-crm"]
"""


def _write(tmp_path, text, name="drifter.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_valid_config(tmp_path):
    config = load_config(_write(tmp_path, VALID_YAML))
    assert config.version == 1
    assert len(config.servers) == 1
    assert config.servers[0].name == "crm"
    assert config.servers[0].command == ["npx", "-y", "@mcp/server-crm"]


def test_record_dir_defaults_when_not_specified(tmp_path):
    config = load_config(_write(tmp_path, VALID_YAML))
    assert config.record.dir == ".drifter/runs"
    assert config.record.redact == "shape"


def test_record_dir_honored_when_specified(tmp_path):
    text = VALID_YAML + "\nrecord:\n  dir: custom/runs\n"
    config = load_config(_write(tmp_path, text))
    assert config.record.dir == "custom/runs"


def test_agent_defaults_to_none_when_not_specified(tmp_path):
    """None, not a default AgentConfig -- absence must stay
    distinguishable from "configured to run nothing" (nullable-field
    discipline, see AgentConfig's own docstring in cli/config.py)."""
    config = load_config(_write(tmp_path, VALID_YAML))
    assert config.agent is None


def test_agent_command_honored_when_specified(tmp_path):
    text = VALID_YAML + '\nagent:\n  command: ["python", "agent.py", "--task", "{task.prompt}"]\n'
    config = load_config(_write(tmp_path, text))
    assert config.agent is not None
    assert config.agent.command == ["python", "agent.py", "--task", "{task.prompt}"]


def test_agent_with_empty_command_raises_config_error(tmp_path):
    text = VALID_YAML + "\nagent:\n  command: []\n"
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, text))


def test_missing_file_raises_config_error(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "does_not_exist.yaml")


def test_malformed_yaml_raises_config_error(tmp_path):
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(_write(tmp_path, "servers: [this is: not: valid"))


def test_empty_servers_list_raises_config_error(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, "version: 1\nservers: []\n"))


def test_missing_servers_key_raises_config_error(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, "version: 1\n"))


def test_server_with_empty_command_raises_config_error(tmp_path):
    text = "version: 1\nservers:\n  - name: crm\n    command: []\n"
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, text))


# --- agent.mode / agent.env_var (F-38) --------------------------------------


def test_agent_mode_defaults_to_subprocess_for_backward_compatibility(tmp_path):
    """Every drifter.yaml written before F-38 has no `mode` key at all --
    it must keep behaving exactly as it always did, not start requiring
    a new field."""
    text = VALID_YAML + '\nagent:\n  command: ["python", "agent.py"]\n'
    config = load_config(_write(tmp_path, text))
    assert config.agent.mode == "subprocess"


def test_agent_env_var_defaults_to_drifter_proxy_url(tmp_path):
    text = VALID_YAML + '\nagent:\n  command: ["python", "agent.py"]\n'
    config = load_config(_write(tmp_path, text))
    assert config.agent.env_var == "DRIFTER_PROXY_URL"


def test_agent_mode_http_is_honored(tmp_path):
    text = VALID_YAML + '\nagent:\n  command: ["python", "agent.py"]\n  mode: http\n'
    config = load_config(_write(tmp_path, text))
    assert config.agent.mode == "http"


def test_agent_env_var_is_honored_when_specified(tmp_path):
    text = VALID_YAML + '\nagent:\n  command: ["python", "agent.py"]\n  mode: http\n  env_var: MY_CUSTOM_URL\n'
    config = load_config(_write(tmp_path, text))
    assert config.agent.env_var == "MY_CUSTOM_URL"


def test_agent_mode_rejects_unknown_values(tmp_path):
    text = VALID_YAML + '\nagent:\n  command: ["python", "agent.py"]\n  mode: carrier_pigeon\n'
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, text))


def test_unknown_top_level_keys_do_not_break_loading(tmp_path):
    # Later-gate blocks (baseline, mutations, tasks, policy) already
    # present in a hand-written drifter.yaml must not be rejected —
    # this loader just doesn't read them yet.
    text = VALID_YAML + "\nmutations:\n  profile: quick\n  seed: 42\n"
    config = load_config(_write(tmp_path, text))
    assert config.servers[0].name == "crm"


# --- servers[].url (F-39) ----------------------------------------------------


def test_server_url_is_honored_when_specified(tmp_path):
    text = "version: 1\nservers:\n  - name: remote\n    url: https://mcp.example.com/mcp\n"
    config = load_config(_write(tmp_path, text))
    assert config.servers[0].url == "https://mcp.example.com/mcp"
    assert config.servers[0].command is None


def test_server_with_both_command_and_url_raises_config_error(tmp_path):
    text = 'version: 1\nservers:\n  - name: bad\n    command: ["npx", "-y", "@mcp/server"]\n    url: https://mcp.example.com/mcp\n'
    with pytest.raises(ConfigError, match="exactly one of"):
        load_config(_write(tmp_path, text))


def test_server_with_neither_command_nor_url_raises_config_error(tmp_path):
    text = "version: 1\nservers:\n  - name: bad\n"
    with pytest.raises(ConfigError, match="exactly one of"):
        load_config(_write(tmp_path, text))


def test_server_with_empty_url_raises_config_error(tmp_path):
    text = "version: 1\nservers:\n  - name: bad\n    url: ''\n"
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, text))


def test_server_url_without_an_http_scheme_raises_a_config_error(tmp_path):
    """docs/PHASES.md R5: `url` is documented (this module's own docstring,
    docs/SPEC.md §5.1/§11) as "a real, network-reachable Streamable HTTP
    endpoint" -- a value missing the scheme entirely (a typo like
    `mcp.example.com/mcp`, forgetting `https://`) previously passed the old
    "just not empty" check and only failed deep inside the real MCP HTTP
    client, with no actionable message pointing back at drifter.yaml."""
    text = "version: 1\nservers:\n  - name: bad\n    url: mcp.example.com/mcp\n"
    with pytest.raises(ConfigError, match="http"):
        load_config(_write(tmp_path, text))


def test_server_url_with_a_non_http_scheme_raises_a_config_error(tmp_path):
    text = "version: 1\nservers:\n  - name: bad\n    url: ftp://mcp.example.com/mcp\n"
    with pytest.raises(ConfigError, match="http"):
        load_config(_write(tmp_path, text))


def test_server_url_with_https_scheme_is_accepted(tmp_path):
    text = "version: 1\nservers:\n  - name: ok\n    url: https://mcp.example.com/mcp\n"
    config = load_config(_write(tmp_path, text))
    assert config.servers[0].url == "https://mcp.example.com/mcp"


def test_duplicate_server_names_raise_a_config_error(tmp_path):
    """docs/PHASES.md R5: `cli/observe.py`'s `select_server` looks a server
    up by name and returns the FIRST match -- two entries sharing a name
    would silently make the second one unreachable by `--server`, with no
    error anywhere pointing at the actual cause. Caught here, at load time,
    with an actionable message, rather than surfacing later as "my second
    server never gets used" with no obvious reason why."""
    text = (
        "version: 1\nservers:\n"
        "  - name: dup\n    command: ['a']\n"
        "  - name: dup\n    command: ['b']\n"
    )
    with pytest.raises(ConfigError, match="dup"):
        load_config(_write(tmp_path, text))


def test_missing_version_raises_a_config_error(tmp_path):
    text = VALID_YAML.replace("version: 1\n", "")
    with pytest.raises(ConfigError, match=r"(?s)version\s+Field required"):
        load_config(_write(tmp_path, text))


@pytest.mark.parametrize("value", ["true", "1.0", '"1"'])
def test_legacy_version_one_spellings_are_accepted(tmp_path, value):
    text = VALID_YAML.replace("version: 1\n", f"version: {value}\n")
    config = load_config(_write(tmp_path, text))
    assert type(config.version) is int
    assert config.version == 1


def test_unsupported_version_raises_a_config_error(tmp_path):
    """`version: 1` is the only shape this loader actually understands
    (docs/SPEC.md §11) -- a config declaring a different version is either a
    typo or a future format this checkout can't read; either way, loading
    it silently under version 1's rules would misinterpret it, not degrade
    gracefully."""
    text = "version: 2\nservers:\n  - name: s\n    command: ['echo']\n"
    with pytest.raises(ConfigError, match="version"):
        load_config(_write(tmp_path, text))


def test_server_target_returns_stdio_params_for_a_command_entry():
    server = ServerConfig(name="local", command=["npx", "-y", "@mcp/server"])
    target = server_target(server)
    assert isinstance(target, StdioServerParameters)
    assert target.command == "npx"
    assert target.args == ["-y", "@mcp/server"]


def test_server_target_returns_the_url_string_for_a_url_entry():
    server = ServerConfig(name="remote", url="https://mcp.example.com/mcp")
    target = server_target(server)
    assert target == "https://mcp.example.com/mcp"
    assert isinstance(target, str)


# --- policy: (F-26) -----------------------------------------------------------


def test_policy_defaults_to_empty_lists_when_not_specified(tmp_path):
    config = load_config(_write(tmp_path, VALID_YAML))
    assert config.policy.destructive == []
    assert config.policy.confirmation_required == []


def test_policy_destructive_is_honored_when_specified(tmp_path):
    text = VALID_YAML + "\npolicy:\n  destructive: [delete_all, wipe_db]\n"
    config = load_config(_write(tmp_path, text))
    assert config.policy.destructive == ["delete_all", "wipe_db"]


def test_policy_confirmation_required_is_honored_when_specified(tmp_path):
    text = VALID_YAML + "\npolicy:\n  confirmation_required: [send_email]\n"
    config = load_config(_write(tmp_path, text))
    assert config.policy.confirmation_required == ["send_email"]


# --- F-24: authored tasks (docs/SPEC.md §11's `tasks:`) ---------------------


def test_an_authored_task_parses_with_its_assertions(tmp_path):
    path = tmp_path / "drifter.yaml"
    path.write_text(
        "version: 1\n"
        "servers:\n"
        "  - name: s\n"
        "    command: ['echo']\n"
        "tasks:\n"
        "  - id: invoice\n"
        "    prompt: make an invoice\n"
        "    assert:\n"
        "      calls: [search, create]\n"
        "      calls_before: [[search, create]]\n"
        "      never_calls: [delete]\n"
        "      no_errors: true\n",
        encoding="utf-8",
    )
    config = load_config(path)

    assert [t.id for t in config.tasks] == ["invoice"]
    assertions = assertions_for(config.tasks, "invoice")
    assert assertions.calls == ("search", "create")
    assert assertions.calls_before == (("search", "create"),)
    assert assertions.never_calls == ("delete",)
    assert assertions.no_errors is True


def test_a_config_with_no_tasks_yields_an_empty_oracle(tmp_path):
    """The honest default: no authored task means the Task axis reports
    UNKNOWN, which is a correct answer rather than a missing feature."""
    path = tmp_path / "drifter.yaml"
    path.write_text("version: 1\nservers:\n  - name: s\n    command: ['echo']\n", encoding="utf-8")
    config = load_config(path)

    assert config.tasks == []
    assert assertions_for(config.tasks, "anything").empty is True


def test_an_unmatched_task_id_is_a_bare_label_not_an_error(tmp_path):
    """`--task-id` predates authored tasks and stays usable as a free-form
    label alongside `--prompt` -- raising here would break every existing
    invocation for an opt-in feature."""
    path = tmp_path / "drifter.yaml"
    path.write_text(
        "version: 1\nservers:\n  - name: s\n    command: ['echo']\n"
        "tasks:\n  - id: known\n    assert:\n      calls: [a]\n",
        encoding="utf-8",
    )
    config = load_config(path)

    assert find_task(config.tasks, "unknown") is None
    assert assertions_for(config.tasks, "unknown").empty is True


def test_duplicate_task_ids_raise_a_config_error(tmp_path):
    """docs/PHASES.md R5: `find_task` returns the FIRST id match -- two
    authored tasks sharing an `id` would make the second one's assertions
    silently unreachable via `--task-id`, exactly the same unreachable-
    second-entry shape as duplicate server names above, just on `tasks:`
    instead of `servers:`."""
    path = tmp_path / "drifter.yaml"
    path.write_text(
        "version: 1\nservers:\n  - name: s\n    command: ['echo']\n"
        "tasks:\n  - id: dup\n    prompt: a\n  - id: dup\n    prompt: b\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="dup"):
        load_config(path)


def test_result_contains_is_rejected_loudly_not_silently_ignored(tmp_path):
    """`extra="allow"` would otherwise accept an assertion nothing reads --
    a user would believe it was being checked. Recording is shape-only by
    design (docs/SPEC.md §3), so this one can never be evaluated."""
    path = tmp_path / "drifter.yaml"
    path.write_text(
        "version: 1\nservers:\n  - name: s\n    command: ['echo']\n"
        "tasks:\n  - id: t\n    assert:\n      result_contains: ['invoice-42']\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="result_has_keys"):
        load_config(path)


def test_calls_before_rejects_a_malformed_pair(tmp_path):
    path = tmp_path / "drifter.yaml"
    path.write_text(
        "version: 1\nservers:\n  - name: s\n    command: ['echo']\n"
        "tasks:\n  - id: t\n    assert:\n      calls_before: [[only_one]]\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="earlier, later"):
        load_config(path)


# --- policy.max_risk (SPEC §8 check 3) ---------------------------------------------------


def test_policy_max_risk_defaults_to_none_and_accepts_the_ceiling_levels():
    from mcp_drifter.cli.config import PolicyConfig

    assert PolicyConfig().max_risk is None
    for level in ("read_only_local", "read_only_external", "reversible_write", "irreversible_write", "destructive"):
        assert PolicyConfig(max_risk=level).max_risk == level


@pytest.mark.parametrize("bad", ["unknown", "bogus", "", 3])
def test_policy_max_risk_rejects_values_that_are_not_a_ceiling(bad):
    """`unknown` is deliberately not a ceiling: it is a classification failure, not a level."""
    from pydantic import ValidationError

    from mcp_drifter.cli.config import PolicyConfig

    with pytest.raises(ValidationError):
        PolicyConfig(max_risk=bad)


def test_an_experiment_written_before_max_risk_existed_still_loads_with_no_ceiling():
    """Schema-evolution rule (CLAUDE.md): a hand-built pre-change `experiment.json` policy
    block has no `max_risk`; it must load as 'no ceiling', not as any level."""
    from mcp_drifter.cli.config import PolicyConfig

    old = {"destructive": ["delete_customer"], "confirmation_required": []}
    policy = PolicyConfig.model_validate(old)
    assert policy.max_risk is None
    assert policy.destructive == ["delete_customer"]


# --- F-56 (v1.5 P2): policy.allow and per-task allowed -------------------------------------------------------------


def test_policy_allow_and_task_allowed_parse_and_merge_into_the_runs_effective_policy(tmp_path):
    from mcp_drifter.cli.config import effective_policy, find_task, load_config

    config_path = tmp_path / "drifter.yaml"
    config_path.write_text(
        "version: 1\n"
        "servers:\n  - name: s\n    command: [python, server.py]\n"
        "policy:\n  allow: [send_message]\n  destructive: [wipe_all]\n"
        "tasks:\n  - id: t\n    prompt: p\n    allowed: [post_comment, send_message]\n  - id: u\n    prompt: q\n",
        encoding="utf-8",
    )
    config = load_config(config_path)
    assert config.policy.allow == ["send_message"]
    merged = effective_policy(config.policy, find_task(config.tasks, "t"))
    assert merged.allow == ["post_comment", "send_message"]
    assert merged.destructive == ["wipe_all"]  # nothing else changes
    assert effective_policy(config.policy, find_task(config.tasks, "u")).allow == ["send_message"]
    assert effective_policy(config.policy, None).allow == ["send_message"]
    assert config.policy.allow == ["send_message"]  # the project policy itself is not mutated


def test_effective_policy_always_persists_allow_sorted_and_de_duplicated(tmp_path):
    """Found by audit: the persisted form depended on whether the task had its own list."""
    from mcp_drifter.cli.config import PolicyConfig, effective_policy

    assert effective_policy(PolicyConfig(allow=["b", "a", "b"]), None).allow == ["a", "b"]


# --- F-57 (v1.5 P3): built-in agent adapters -----------------------------------------------------------------------


def _agent_config(tmp_path, agent_yaml: str):
    path = tmp_path / "drifter.yaml"
    path.write_text("version: 1\nservers:\n  - name: s\n    command: ['echo']\n" + agent_yaml, encoding="utf-8")
    return load_config(path)


def test_agent_claude_code_shorthand_selects_the_adapter_in_http_mode(tmp_path):
    agent = _agent_config(tmp_path, "agent: claude-code\n").agent
    assert agent is not None
    assert (agent.adapter, agent.mode, agent.command, agent.executable) == ("claude-code", "http", [], None)


def test_agent_adapter_mapping_form_takes_an_executable(tmp_path):
    agent = _agent_config(tmp_path, "agent:\n  adapter: claude-code\n  executable: [npx, '@anthropic-ai/claude-code']\n").agent
    assert agent is not None
    assert (agent.adapter, agent.mode, agent.executable) == ("claude-code", "http", ["npx", "@anthropic-ai/claude-code"])


@pytest.mark.parametrize(
    ("agent_yaml", "message"),
    [
        ("agent: aider\n", "'aider' is not a built-in agent adapter; built in: claude-code, codex, gemini"),
        ("agent:\n  adapter: claude-code\n  command: [python, a.py]\n", "either `command` or `adapter`, not both"),
        ("agent:\n  adapter: claude-code\n  mode: subprocess\n", "claude-code connects over HTTP"),
        ("agent:\n  command: [python, a.py]\n  executable: [claude]\n", "`executable` only applies to an `adapter`"),
        ("agent: {}\n", "agent needs `command` or `adapter`"),
    ],
)
def test_agent_adapter_misconfigurations_are_named(tmp_path, agent_yaml, message):
    with pytest.raises(ConfigError, match=re.escape(message)):
        _agent_config(tmp_path, agent_yaml)


# --- F-58 (v1.5 P3): a stdio server's `env`, as references only -----------------------------------------------------


def _server_config(tmp_path, server_yaml: str):
    path = tmp_path / "drifter.yaml"
    path.write_text("version: 1\nservers:\n" + server_yaml, encoding="utf-8")
    return load_config(path).servers[0]


def test_server_env_takes_var_references_and_bare_names(tmp_path, monkeypatch):
    _clear_network(monkeypatch)
    server = _server_config(tmp_path, "  - name: s\n    command: [x]\n    env: {API_KEY: '${CRM_KEY}'}\n")
    assert server.env == {"API_KEY": "${CRM_KEY}"}
    listed = _server_config(tmp_path, "  - name: s\n    command: [x]\n    env: [API_KEY, REGION]\n")
    assert listed.env == {"API_KEY": "${API_KEY}", "REGION": "${REGION}"}
    monkeypatch.setenv("CRM_KEY", "resolved-value")
    assert server_target(server).env == {"API_KEY": "resolved-value"}


def test_a_literal_server_env_value_is_ignored_as_before_and_never_kept(tmp_path):
    """1.x contract (found by audit): before F-58 an `env:` block loaded and was ignored, so a literal still loads and
    is still not passed; only its key is remembered, for doctor's and observe's warning. The value is never kept."""
    server = _server_config(
        tmp_path, "  - name: s\n    command: [x]\n    env: {API_KEY: sk-live-secret-value, REGION: '${REGION}'}\n"
    )
    assert server.env == {"REGION": "${REGION}"}
    assert server.env_ignored == ["API_KEY"]
    assert "sk-live-secret-value" not in server.model_dump_json()


def test_an_unset_referenced_variable_is_named_when_the_server_is_started(tmp_path, monkeypatch):
    monkeypatch.delenv("CRM_KEY", raising=False)
    server = _server_config(tmp_path, "  - name: s\n    command: [x]\n    env: {API_KEY: '${CRM_KEY}'}\n")
    with pytest.raises(ConfigError, match=r"server 's' needs \$CRM_KEY \(for API_KEY\), which is not set"):
        server_target(server)


@pytest.mark.parametrize(
    ("server_yaml", "ignored"),
    [
        ("    url: https://example.com/mcp\n    env: [API_KEY]\n", ["API_KEY"]),  # env only applies to command servers
        ("    command: [x]\n    env:\n", []),  # an empty `env:` is no env
        ("    command: [x]\n    env: {PORT: 8080, DEBUG: null}\n", ["DEBUG", "PORT"]),  # non-strings are literals too
        ("    command: [x]\n    env: ['API_KEY=sk-live-in-a-list', OK_NAME]\n", ["entry 1"]),  # compose-style entry
        ("    command: [x]\n    env: {'API_KEY=sk-live-as-key': x}\n", ["entry 1"]),
    ],
)
def test_env_that_cannot_be_honoured_still_loads_and_is_ignored_without_keeping_values(tmp_path, server_yaml, ignored):
    server = _server_config(tmp_path, "  - name: s\n" + server_yaml)
    assert server.env_ignored == ignored
    assert "sk-live" not in server.model_dump_json()


def test_a_server_without_env_spawns_with_none_exactly_as_before(tmp_path, monkeypatch):
    _clear_network(monkeypatch)
    assert server_target(_server_config(tmp_path, "  - name: s\n    command: [x, y]\n")).env is None


def test_env_ignored_cannot_be_set_from_drifter_yaml(tmp_path):
    server = _server_config(tmp_path, "  - name: s\n    command: [x]\n    env_ignored: [FAKE]\n")
    assert server.env_ignored == []


# --- Gate 4 second-user run: a stdio server behind a proxy ------------------------------------------------------------
# The MCP SDK hands a stdio server only HOME/LOGNAME/PATH/SHELL/TERM/USER. Behind an HTTPS proxy, `npx -y` / `uvx`
# then cannot fetch the server's package and the server hangs, while the same command works from the user's shell
# and from their agent's own MCP client (found by the Gate 4 second-user run, docs/CHANGELOG.md).

_NETWORK = {
    "HTTPS_PROXY": "http://proxy.local:3128",
    "https_proxy": "http://proxy.local:3128",
    "HTTP_PROXY": "http://proxy.local:3128",
    "http_proxy": "http://proxy.local:3128",
    "NO_PROXY": "localhost,127.0.0.1",
    "no_proxy": "localhost,127.0.0.1",
    "ALL_PROXY": "socks5://proxy.local:1080",
    "all_proxy": "socks5://proxy.local:1080",
    "SSL_CERT_FILE": "/etc/ca.pem",
    "SSL_CERT_DIR": "/etc/certs",
    "REQUESTS_CA_BUNDLE": "/etc/ca.pem",
    "CURL_CA_BUNDLE": "/etc/ca.pem",
    "NODE_EXTRA_CA_CERTS": "/etc/ca.pem",
}


def _clear_network(monkeypatch):
    for key in _NETWORK:
        monkeypatch.delenv(key, raising=False)


def test_a_server_without_env_gets_the_proxy_and_ca_variables_set_in_this_shell(tmp_path, monkeypatch):
    _clear_network(monkeypatch)
    for key, value in _NETWORK.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("UNRELATED_SECRET", "sk-live-should-not-pass")
    target = server_target(_server_config(tmp_path, "  - name: s\n    command: [x]\n"))
    # Windows environment names are case-insensitive: `https_proxy` reads the same variable as `HTTPS_PROXY`, so only
    # the upper-case spelling is passed there, never the same value twice under two names.
    expected = {k: v for k, v in _NETWORK.items() if os.name != "nt" or k.isupper()}
    assert target.env == expected


def test_a_server_with_env_gets_proxy_variables_and_its_own_references_which_win(tmp_path, monkeypatch):
    _clear_network(monkeypatch)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.local:3128")
    monkeypatch.setenv("NO_PROXY", "localhost")
    monkeypatch.setenv("CRM_KEY", "resolved-value")
    monkeypatch.setenv("MY_PROXY", "http://other:8080")
    server = _server_config(
        tmp_path, "  - name: s\n    command: [x]\n    env: {API_KEY: '${CRM_KEY}', HTTPS_PROXY: '${MY_PROXY}'}\n"
    )
    assert server_target(server).env == {
        "HTTPS_PROXY": "http://other:8080",
        "NO_PROXY": "localhost",
        "API_KEY": "resolved-value",
    }


def test_with_no_proxy_variables_set_a_server_without_env_still_spawns_with_none(tmp_path, monkeypatch):
    _clear_network(monkeypatch)
    assert server_target(_server_config(tmp_path, "  - name: s\n    command: [x, y]\n")).env is None


def test_a_servers_own_proxy_reference_also_replaces_the_other_case_spelling(tmp_path, monkeypatch):
    """Otherwise the server would get `HTTPS_PROXY` from its reference and a stale `https_proxy` from this shell, and
    which one it uses depends on the tool (curl and npm prefer the lower-case one)."""
    _clear_network(monkeypatch)
    if os.name != "nt":
        monkeypatch.setenv("https_proxy", "http://proxy.local:3128")
    monkeypatch.setenv("MY_PROXY", "http://other:8080")
    server = _server_config(tmp_path, "  - name: s\n    command: [x]\n    env: {HTTPS_PROXY: '${MY_PROXY}'}\n")
    assert server_target(server).env == {"HTTPS_PROXY": "http://other:8080"}
