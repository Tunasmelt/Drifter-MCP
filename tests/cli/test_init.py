"""Tests for `drifter init` (F-33), docs/SPEC.md §11.

Built red-test-first per this project's own hard requirement, not
skipped as "just a config scanner": found while sanity-checking Gate
4's own handoff checklist that `drifter init` -- literally the first
command a second user is told to run -- didn't exist as a CLI
subcommand at all (docs/CHANGELOG.md's corresponding entry).

The default scan writes config without starting servers. The explicit
classification path exercises the same F-26 tool-risk rules as doctor.
"""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

from mcp_drifter.cli.config import ConfigError, load_config
from mcp_drifter.cli.init import ServerConfig, run_init, scan_mcp_configs


@pytest.fixture(autouse=True)
def _hermetic_home(tmp_path_factory, monkeypatch):
    """F-58 made init read `~/.claude.json`: no test may depend on the machine's real home directory."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


# --- scan_mcp_configs: extraction, skip rules, precedence -------------------


def test_scan_extracts_a_real_shaped_stdio_server_from_mcp_json(tmp_path):
    _write_json(
        tmp_path / ".mcp.json",
        {"mcpServers": {"filesystem": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]}}},
    )
    servers, skipped, found_files = scan_mcp_configs(tmp_path)

    assert len(servers) == 1
    assert servers[0].name == "filesystem"
    assert servers[0].command == ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
    assert skipped == []
    assert (tmp_path / ".mcp.json") in found_files


def test_scan_extracts_from_cursor_mcp_json_too(tmp_path):
    _write_json(tmp_path / ".cursor" / "mcp.json", {"mcpServers": {"git": {"command": "uvx", "args": ["mcp-server-git"]}}})
    servers, skipped, found_files = scan_mcp_configs(tmp_path)

    assert len(servers) == 1
    assert servers[0].name == "git"
    assert servers[0].command == ["uvx", "mcp-server-git"]


def test_scan_server_with_no_args_field(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"time": {"command": "mcp-server-time"}}})
    servers, _, _ = scan_mcp_configs(tmp_path)
    assert servers[0].command == ["mcp-server-time"]


def test_scan_skips_non_stdio_transports_with_an_explicit_reason(tmp_path):
    """Drifter's v0 architecture is stdio-only (docs/SPEC.md) -- an http/sse/ws
    entry must never be silently dropped OR silently mis-parsed as if it
    were a stdio command; it's reported as skipped with a reason."""
    _write_json(
        tmp_path / ".mcp.json",
        {
            "mcpServers": {
                "remote-api": {"type": "http", "url": "https://mcp.example.com/mcp"},
                "sse-server": {"type": "sse", "url": "https://api.example.com/sse"},
            }
        },
    )
    servers, skipped, _ = scan_mcp_configs(tmp_path)

    assert servers == []
    assert {s.name for s in skipped} == {"remote-api", "sse-server"}
    for s in skipped:
        assert "stdio" in s.reason.lower()


def test_scan_skips_malformed_entries_without_crashing(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"broken": {"args": ["no-command-field"]}}})
    servers, skipped, _ = scan_mcp_configs(tmp_path)

    assert servers == []
    assert len(skipped) == 1
    assert skipped[0].name == "broken"


def test_scan_tolerates_a_config_file_with_no_mcpservers_key(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"unrelated": "content"})
    servers, skipped, found_files = scan_mcp_configs(tmp_path)
    assert servers == []
    assert skipped == []


def test_scan_tolerates_invalid_json_without_crashing(tmp_path):
    path = tmp_path / ".mcp.json"
    path.write_text("{not valid json", encoding="utf-8")
    servers, skipped, found_files = scan_mcp_configs(tmp_path)
    assert servers == []
    # The unreadable file is still reported found, so the user knows why
    # nothing came out of it, rather than the scan silently ignoring it.
    assert path in found_files


def test_scan_returns_no_servers_and_no_found_files_when_nothing_exists(tmp_path, monkeypatch):
    import mcp_drifter.cli.init as init_mod

    monkeypatch.setattr(init_mod, "claude_desktop_config_path", lambda: None)
    servers, skipped, found_files = scan_mcp_configs(tmp_path)
    assert servers == []
    assert skipped == []
    assert found_files == []


def test_earlier_config_location_wins_on_a_duplicate_server_name(tmp_path):
    """.mcp.json is checked before .cursor/mcp.json (docs/SPEC.md §11's own
    location order) -- a same-named server in both is deterministic, not
    "whichever the filesystem happens to iterate last." """
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"git": {"command": "from-mcp-json"}}})
    _write_json(tmp_path / ".cursor" / "mcp.json", {"mcpServers": {"git": {"command": "from-cursor"}}})

    servers, _, _ = scan_mcp_configs(tmp_path)
    assert len(servers) == 1
    assert servers[0].command == ["from-mcp-json"]


# --- run_init: writing behavior, overwrite protection, actionable errors ----


def test_run_init_writes_a_drifter_yaml_that_load_config_accepts(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"filesystem": {"command": "npx", "args": ["-y", "server-filesystem"]}}})
    output_path = tmp_path / "drifter.yaml"

    run_init(output_path=output_path, search_root=tmp_path)

    config = load_config(output_path)
    assert config.servers[0].name == "filesystem"
    assert config.servers[0].command == ["npx", "-y", "server-filesystem"]


def test_run_init_refuses_to_overwrite_an_existing_drifter_yaml_without_force(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x"}}})
    output_path = tmp_path / "drifter.yaml"
    output_path.write_text("# a real, already-hand-edited config\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        run_init(output_path=output_path, search_root=tmp_path)

    # Never touched -- an overwrite-protection refusal must not partially
    # write, matching the "reversible over destructive" default this
    # project's own operating instructions require for any hard-to-reverse
    # local action.
    assert output_path.read_text(encoding="utf-8") == "# a real, already-hand-edited config\n"


def test_run_init_force_overwrites_an_existing_drifter_yaml(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x"}}})
    output_path = tmp_path / "drifter.yaml"
    output_path.write_text("old content", encoding="utf-8")

    run_init(output_path=output_path, search_root=tmp_path, force=True)

    assert "old content" not in output_path.read_text(encoding="utf-8")


def test_run_init_raises_actionable_config_error_when_no_servers_found(tmp_path, monkeypatch):
    import mcp_drifter.cli.init as init_mod

    monkeypatch.setattr(init_mod, "claude_desktop_config_path", lambda: None)
    output_path = tmp_path / "drifter.yaml"

    with pytest.raises(ConfigError):
        run_init(output_path=output_path, search_root=tmp_path)
    assert not output_path.exists()


def test_run_init_reports_skipped_non_stdio_servers_to_the_status_stream(tmp_path):
    import io

    _write_json(
        tmp_path / ".mcp.json",
        {"mcpServers": {"ok": {"command": "x"}, "remote": {"type": "http", "url": "https://example.com"}}},
    )
    output_path = tmp_path / "drifter.yaml"
    out = io.StringIO()

    run_init(output_path=output_path, search_root=tmp_path, status_stream=out)

    report = out.getvalue()
    assert "remote" in report
    assert "ok" in report


def test_run_init_output_is_valid_yaml_with_expected_top_level_keys(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x", "args": ["y"]}}})
    output_path = tmp_path / "drifter.yaml"

    run_init(output_path=output_path, search_root=tmp_path)

    data = yaml.safe_load(output_path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["servers"] == [{"name": "a", "command": ["x", "y"]}]
    assert "record" in data


def test_run_init_handles_windows_style_backslash_paths_without_yaml_corruption(tmp_path):
    """Real regression precedent (tests/cli/test_observe.py's _drifter_yaml,
    cited in the repo's own root drifter.yaml comment): a double-quoted YAML
    scalar containing backslashes gets corrupted by escape-sequence
    interpretation. A real Windows command arg is exactly this shape."""
    _write_json(
        tmp_path / ".mcp.json",
        {"mcpServers": {"filesystem": {"command": "cmd", "args": ["/c", "npx", "-y", "server-filesystem", "C:\\Users\\user\\Desktop"]}}},
    )
    output_path = tmp_path / "drifter.yaml"

    run_init(output_path=output_path, search_root=tmp_path)

    config = load_config(output_path)
    assert config.servers[0].command[-1] == "C:\\Users\\user\\Desktop"


# --- run_init: the starter calibration.yaml (pre-publish gap) ---------------
#
# Found in the pre-publish packaging audit: every doc tells the user to
# "edit calibration.yaml", but a pip-installed user has no such file --
# it lived only in the repo checkout. `record/calibration.py` falls back
# to its own field defaults when the file is absent, so this was never a
# correctness bug (the numbers are identical either way), purely a
# discoverability one: the knobs docs/SPEC.md §9 says are tunable were
# not reachable without cloning. `drifter init` -- already the "get me a
# working setup" command -- now writes the starter file alongside
# drifter.yaml. See docs/CHANGELOG.md.


def test_run_init_writes_a_starter_calibration_yaml_next_to_the_config(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x"}}})
    output_path = tmp_path / "drifter.yaml"

    run_init(output_path=output_path, search_root=tmp_path)

    calibration_path = tmp_path / "calibration.yaml"
    assert calibration_path.exists()
    written = yaml.safe_load(calibration_path.read_text(encoding="utf-8"))
    # Exact values, not mere presence -- this project's recurring bug
    # pattern is plausible-but-wrong values, so assert the ones the
    # gating logic actually reads.
    assert written["fidelity_floor"] == 0.70
    assert written["semantic_weight"] == 0.8
    assert written["min_valid_runs"] == 3


def test_run_init_never_overwrites_an_existing_calibration_yaml_even_with_force(tmp_path):
    """--force is about drifter.yaml, which init generates and can
    regenerate. calibration.yaml is the opposite: once a user has tuned a
    threshold, that file is hand-authored data init cannot reconstruct.
    Clobbering it as a side effect of a flag aimed at a different file
    would be exactly the kind of quiet destructive action this project's
    operating rules forbid.
    """
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x"}}})
    tuned = "calibration:\n  fidelity_floor: 0.95  # tuned by hand\n"
    (tmp_path / "calibration.yaml").write_text(tuned, encoding="utf-8")

    run_init(output_path=tmp_path / "drifter.yaml", search_root=tmp_path, force=True)

    assert (tmp_path / "calibration.yaml").read_text(encoding="utf-8") == tuned


def test_starter_calibration_is_byte_identical_to_the_repo_calibration(tmp_path):
    """The packaged starter and the repo's own calibration.yaml are two
    copies of one thing. Tests and dev runs read the repo copy from the
    CWD; installed users get the packaged one. If they drift, installed
    users silently get different thresholds than every test in this suite
    validated -- so make drift a failing test rather than a discovery.
    """
    from mcp_drifter.cli.init import starter_calibration_text

    repo_copy = Path(__file__).resolve().parents[2] / "calibration.yaml"
    assert starter_calibration_text() == repo_copy.read_text(encoding="utf-8")

def test_init_classifies_discovered_tools_over_stdio(tmp_path, monkeypatch):
    import mcp_drifter.cli.init as init_mod

    monkeypatch.setattr(init_mod, "claude_desktop_config_path", lambda: None)
    server = Path(__file__).resolve().parents[1] / "fixtures" / "orders_server.py"
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {
        "orders": {"command": sys.executable, "args": [str(server)]},
        "unreachable": {"command": str(tmp_path / "missing-server")},
    }})
    output = tmp_path / "drifter.yaml"
    status = io.StringIO()
    run_init(output, tmp_path, status_stream=status, classify=True)

    assert [server.name for server in load_config(output).servers] == ["orders", "unreachable"]
    assert "get_order: read_only_local" in status.getvalue()
    assert "could not fetch tool manifest" in status.getvalue()


def test_init_without_classify_does_not_start_discovered_servers(tmp_path, monkeypatch):
    import mcp_drifter.cli.init as init_mod

    monkeypatch.setattr(init_mod, "claude_desktop_config_path", lambda: None)
    marker = tmp_path / "started"
    command = f"from pathlib import Path; Path({str(marker)!r}).touch()"
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {
        "local": {"command": sys.executable, "args": ["-c", command]},
    }})
    run_init(tmp_path / "drifter.yaml", tmp_path)
    assert not marker.exists()



# --- F-58 (v1.5 P3): ~/.claude.json, `env` as references only, a working `agent:` block --------------------------


SECRET = "sk-live-0123456789abcdef"  # a literal secret value that must never reach drifter.yaml or the terminal


def test_a_literal_secret_in_claude_json_becomes_a_var_reference_and_no_secret_bytes_are_written(tmp_path, _hermetic_home):
    """FEATURES F-58's done-criterion. Local scope: `projects -> <this project's absolute path> -> mcpServers`, the
    location Claude Code's MCP docs give for `claude mcp add` run in a project."""
    _write_json(
        _hermetic_home / ".claude.json",
        {"projects": {str(tmp_path.resolve()): {"mcpServers": {
            "crm": {"type": "stdio", "command": "crm-server", "args": ["--fast"],
                    "env": {"CRM_API_KEY": SECRET, "CRM_REGION": "${REGION}"}},
        }}}},
    )
    output_path = tmp_path / "drifter.yaml"
    status = io.StringIO()
    run_init(output_path=output_path, search_root=tmp_path, status_stream=status)

    written = output_path.read_text(encoding="utf-8")
    assert SECRET not in written and SECRET not in status.getvalue()
    data = yaml.safe_load(written)
    assert data["servers"] == [{
        "name": "crm", "command": ["crm-server", "--fast"],
        "env": {"CRM_API_KEY": "${CRM_API_KEY}", "CRM_REGION": "${REGION}"},
    }]
    assert "export CRM_API_KEY (its value was in " in status.getvalue()
    assert load_config(output_path).servers[0].env == {"CRM_API_KEY": "${CRM_API_KEY}", "CRM_REGION": "${REGION}"}


def test_a_default_or_partial_reference_counts_as_a_literal_too(tmp_path):
    """`${VAR:-default}` and `Bearer ${TOKEN}` can carry literal text; only a whole `${VAR}` is kept as written."""
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x", "env": {
        "URL": "${BASE:-https://internal.example}", "AUTH": "Bearer ${TOKEN}",
    }}}})
    output_path = tmp_path / "drifter.yaml"
    run_init(output_path=output_path, search_root=tmp_path, status_stream=io.StringIO())
    text = output_path.read_text(encoding="utf-8")
    assert "internal.example" not in text and "Bearer" not in text
    assert yaml.safe_load(text)["servers"][0]["env"] == {"AUTH": "${AUTH}", "URL": "${URL}"}


def test_user_scope_servers_at_the_top_of_claude_json_are_found_after_project_and_local_ones(tmp_path, _hermetic_home):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"shared": {"command": "from-project"}}})
    _write_json(
        _hermetic_home / ".claude.json",
        {
            "mcpServers": {"shared": {"command": "from-user"}, "notes": {"command": "notes-server"}},
            "projects": {
                str(tmp_path.resolve()): {"mcpServers": {"mine": {"command": "local-server"}}},
                "/some/other/project": {"mcpServers": {"theirs": {"command": "never-read"}}},
            },
        },
    )
    servers, skipped, found = scan_mcp_configs(tmp_path)
    assert [(s.name, s.command) for s in servers] == [
        ("shared", ["from-project"]), ("mine", ["local-server"]), ("notes", ["notes-server"]),
    ]
    assert found == [tmp_path / ".mcp.json", _hermetic_home / ".claude.json"]


def test_init_writes_agent_claude_code_when_a_claude_code_config_supplied_the_servers(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x"}}})
    output_path = tmp_path / "drifter.yaml"
    run_init(output_path=output_path, search_root=tmp_path, status_stream=io.StringIO())
    assert yaml.safe_load(output_path.read_text(encoding="utf-8"))["agent"] == "claude-code"
    assert load_config(output_path).agent.adapter == "claude-code"


def test_init_writes_no_agent_block_when_only_another_client_supplied_the_servers(tmp_path):
    _write_json(tmp_path / ".cursor" / "mcp.json", {"mcpServers": {"a": {"command": "x"}}})
    output_path = tmp_path / "drifter.yaml"
    run_init(output_path=output_path, search_root=tmp_path, status_stream=io.StringIO())
    text = output_path.read_text(encoding="utf-8")
    assert "agent" not in yaml.safe_load(text)
    assert "# agent: claude-code" in text  # the one-line form is still shown, commented


def test_only_the_kept_definition_of_a_duplicated_server_asks_for_exports(tmp_path, _hermetic_home):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"crm": {"command": "crm", "env": {"REGION": "${REGION}"}}}})
    _write_json(_hermetic_home / ".claude.json", {"mcpServers": {"crm": {"command": "crm-old", "env": {"KEY": SECRET}}}})
    status = io.StringIO()
    run_init(output_path=tmp_path / "drifter.yaml", search_root=tmp_path, status_stream=status)
    assert "export" not in status.getvalue()  # the ~/.claude.json definition lost to .mcp.json, so nothing to export
    assert SECRET not in (tmp_path / "drifter.yaml").read_text(encoding="utf-8")



def test_exports_name_the_kept_scopes_variables_when_local_and_user_scope_share_a_file(tmp_path, _hermetic_home):
    """Found by audit: both scopes live in ~/.claude.json, so matching on the file reported the losing scope's key."""
    _write_json(_hermetic_home / ".claude.json", {
        "mcpServers": {"x": {"command": "user-x", "env": {"B": SECRET}}},
        "projects": {str(tmp_path.resolve()): {"mcpServers": {"x": {"command": "local-x", "env": {"A": "plain"}}}}},
    })
    status = io.StringIO()
    run_init(output_path=tmp_path / "drifter.yaml", search_root=tmp_path, status_stream=status)
    exported = [line for line in status.getvalue().splitlines() if "export" in line and line.startswith("  - ")]
    assert exported == [f"  - x: export A (its value was in {_hermetic_home / '.claude.json'})"]


def test_a_non_string_env_value_becomes_a_reference_instead_of_dropping_the_server(tmp_path):
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x", "env": {"PORT": 8080, "DEBUG": None}}}})
    output_path = tmp_path / "drifter.yaml"
    run_init(output_path=output_path, search_root=tmp_path, status_stream=io.StringIO())
    assert yaml.safe_load(output_path.read_text(encoding="utf-8"))["servers"][0]["env"] == {
        "DEBUG": "${DEBUG}", "PORT": "${PORT}",
    }


def test_the_local_scope_matches_a_differently_spelled_project_path(tmp_path, _hermetic_home):
    """Found by audit: an exact key lookup missed a trailing separator (and, on Windows, `/` and drive-letter case)."""
    spelled = str(tmp_path.resolve()) + os.sep
    _write_json(_hermetic_home / ".claude.json", {"projects": {spelled: {"mcpServers": {"m": {"command": "local"}}}}})
    servers, _, _ = scan_mcp_configs(tmp_path)
    assert [s.name for s in servers] == ["m"]


def test_init_classify_names_an_unset_env_variable_instead_of_a_generic_fetch_failure(tmp_path, monkeypatch):
    monkeypatch.delenv("DRIFTER_INIT_UNSET", raising=False)
    _write_json(tmp_path / ".mcp.json", {"mcpServers": {"a": {"command": "x", "env": {"K": "${DRIFTER_INIT_UNSET}"}}}})
    status = io.StringIO()
    run_init(output_path=tmp_path / "drifter.yaml", search_root=tmp_path, status_stream=status, classify=True)
    assert "[WARN] a: server 'a' needs $DRIFTER_INIT_UNSET (for K), which is not set" in status.getvalue()


def test_a_found_config_with_no_servers_is_named_and_says_it_declares_none(tmp_path, monkeypatch):
    """Gate 4 second-user run: with one config file holding no `mcpServers`, init said "0 entry(ies) skipped — see
    below" and printed nothing below, and never said which file it had read."""
    import mcp_drifter.cli.init as init_mod

    monkeypatch.setattr(init_mod, "claude_desktop_config_path", lambda: None)
    config = tmp_path / ".mcp.json"
    _write_json(config, {"mcpServers": {}})

    with pytest.raises(ConfigError) as caught:
        run_init(output_path=tmp_path / "drifter.yaml", search_root=tmp_path)
    message = str(caught.value)
    assert message == (
        f"Found 1 MCP client config file(s), but none declares a stdio server (one with a `command`): {config}. "
        "Add your server to one of them, or write a drifter.yaml by hand (README, Quickstart)."
    )


def test_skipped_entries_are_listed_under_the_files_that_were_read(tmp_path, monkeypatch):
    import mcp_drifter.cli.init as init_mod

    monkeypatch.setattr(init_mod, "claude_desktop_config_path", lambda: None)
    config = tmp_path / ".mcp.json"
    _write_json(config, {"mcpServers": {"remote": {"type": "http", "url": "https://example.com"}}})

    with pytest.raises(ConfigError) as caught:
        run_init(output_path=tmp_path / "drifter.yaml", search_root=tmp_path)
    message = str(caught.value)
    assert message.startswith(
        f"Found 1 MCP client config file(s) ({config}) but no usable stdio server definitions "
        "(1 entry(ies) skipped — see below). Write a drifter.yaml by hand instead.\n  - remote ("
    )
