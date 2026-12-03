"""CLI flags must actually reach the code they name.

Written after an external reviewer found that TWO `drifter run` flags were
registered with argparse, accepted without error, and then silently
discarded: `--replay-discovered-values` and `--force`. Both were parsed into
`args` and never passed to `run_run`.

The cost was not theoretical. An A/B experiment for R0 (docs/SPEC.md §15
limitation 17) was run and reported as a real result; because the flag never
reached the code, it was two control runs, and the "treatment" arm proved
nothing. A flag that is silently ignored is worse than a missing one -- a
missing flag errors, an ignored flag produces confident, wrong evidence.

Both breaks shared one cause: a source edit applied with an unasserted
string replacement that silently matched nothing (or matched a DIFFERENT
command's dispatch block). Nothing downstream failed, because every
individual piece existed -- the argparse registration, the parameter, the
implementation. Only the CONNECTION was missing, and no test looked at
connections.

So these tests assert plumbing specifically: that a flag set on the command
line arrives at `run_run`'s parameter of the same name. They deliberately do
not test what the flag DOES -- that belongs with the feature.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mcp_drifter.cli import app as app_module


def _run_cli(monkeypatch, argv: list[str]) -> dict:
    """Invokes the real CLI parser+dispatch, capturing run_run's kwargs."""
    captured: dict = {}

    def _fake_run_run(**kwargs):
        captured.update(kwargs)
        return None  # None means "no comparison ran", so main() exits cleanly

    monkeypatch.setattr("mcp_drifter.cli.run.run_run", _fake_run_run)
    monkeypatch.setattr("sys.argv", ["drifter", *argv])
    try:
        app_module.main()
    except SystemExit as exc:
        assert exc.code in (0, None), f"CLI exited {exc.code}"
    return captured


_BASE = [
    "run",
    "--fixture", "corpus",
    "--server", "srv",
    "--task-id", "t",
    "--prompt", "p",
]


def test_replay_discovered_values_reaches_run_run(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--replay-discovered-values"])

    assert captured["replay_discovered_values"] is True


def test_replay_discovered_values_defaults_off(monkeypatch):
    captured = _run_cli(monkeypatch, _BASE)

    assert captured["replay_discovered_values"] is False


def test_force_reaches_run_run(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--force"])

    assert captured["force"] is True


def test_force_defaults_off(monkeypatch):
    captured = _run_cli(monkeypatch, _BASE)

    assert captured["force"] is False


def test_response_fixture_reaches_run_run(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--response-fixture", "responses.yaml"])

    assert captured["response_fixture"] == Path("responses.yaml")


def test_every_registered_run_flag_is_forwarded(monkeypatch):
    """The general guard, so the next flag added cannot repeat this.

    Compares what the `run` subparser accepts against what `run_run`
    actually receives. A flag registered and then dropped fails here
    without anyone remembering to write a test for it specifically.
    """
    import argparse
    import inspect

    from mcp_drifter.cli.run import run_run

    parser_holder: dict = {}
    real_add_parser = argparse._SubParsersAction.add_parser

    def _spy(self, name, **kwargs):
        sub = real_add_parser(self, name, **kwargs)
        if name == "run":
            parser_holder["run"] = sub
        return sub

    monkeypatch.setattr(argparse._SubParsersAction, "add_parser", _spy)
    captured = _run_cli(monkeypatch, _BASE)

    run_parser = parser_holder["run"]
    dests = {
        a.dest
        for a in run_parser._actions
        if a.dest not in ("help",) and not isinstance(a, argparse._HelpAction)
    }
    accepted = set(inspect.signature(run_run).parameters)

    # Every flag the parser accepts must correspond to a run_run parameter
    # AND actually be passed. `dest` names that run_run spells differently
    # are listed explicitly rather than fuzzily matched, so a rename shows
    # up here as a decision instead of silently passing.
    aliases = {
        "config": "config_path",
        "server": "server_name",
        "timeout": "timeout_s",
        "assume_yes": "assume_yes",
        "max_wall_time_s": "max_wall_time_s",
        "no_adaptive": "adaptive",
    }
    # Flags the dispatch consumes itself instead of forwarding, each with a plumbing test of its own below. Listed
    # by name, so adding one is a decision; `run_run` growing an unused parameter just to satisfy this guard would
    # hide exactly the disconnection it exists to catch.
    consumed_by_dispatch = {"fail_on_unknown"}  # F-55: read by compute_exit_code
    missing = []
    for dest in sorted(dests - consumed_by_dispatch):
        param = aliases.get(dest, dest)
        if param not in accepted:
            missing.append(f"{dest} -> no run_run parameter {param!r}")
        elif param not in captured:
            missing.append(f"{dest} -> parsed but never forwarded as {param!r}")

    assert not missing, "flags registered but not plumbed through:\n  " + "\n  ".join(missing)


def test_fail_on_unknown_reaches_the_exit_code(monkeypatch):
    """F-55: consumed by `main` for the exit code, not forwarded to run_run (see `consumed_by_dispatch` above)."""
    import dataclasses

    from mcp_drifter.cli.report_format import RunResult
    from mcp_drifter.evaluate.baseline import BaselineResult
    from mcp_drifter.evaluate.effect_size import EffectSizeResult
    from mcp_drifter.policy.safety import SafetyResult

    empty = BaselineResult(
        task_id="t", total_runs=0, valid_runs=0, dominant_path=None, variant_frequencies={},
        natural_variation=None, baseline_spread=None, baseline_fidelity=None,
    )
    unknown = RunResult(
        task_id="t", operator="description_update", baseline=empty, mutated=empty,
        effect=EffectSizeResult(deviation_rate=None, effect_size=None, verdict="UNKNOWN"),
        mutation_log=[], safety=SafetyResult(verdict="NO_VIOLATION", findings=()),
    )
    monkeypatch.setattr("mcp_drifter.cli.run.run_run", lambda **kwargs: dataclasses.replace(unknown))
    monkeypatch.setattr("sys.argv", ["drifter", *_BASE, "--fail-on-unknown"])
    with pytest.raises(SystemExit) as exit_info:
        app_module.main()
    assert exit_info.value.code == 6


def test_param_reaches_run_run(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--operator", "parameter_rename", "--param", "get_order.order_id"])
    assert captured["param"] == "get_order.order_id"


def test_param_defaults_off(monkeypatch):
    assert _run_cli(monkeypatch, _BASE)["param"] is None


def test_tool_reaches_run_run(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--operator", "tool_removal", "--tool", "search_files"])
    assert (captured["operator"], captured["tool"]) == ("tool_removal", "search_files")


def test_tool_defaults_off(monkeypatch):
    assert _run_cli(monkeypatch, _BASE)["tool"] is None


def test_tool_reaches_run_run_for_tool_rename(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--operator", "tool_rename", "--tool", "read_file"])
    assert (captured["operator"], captured["tool"]) == ("tool_rename", "read_file")


def test_param_reaches_run_run_for_param_now_required(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--operator", "param_now_required", "--param", "read_file.head"])
    assert (captured["operator"], captured["param"]) == ("param_now_required", "read_file.head")


def test_param_reaches_run_run_for_type_or_enum_change(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--operator", "type_or_enum_change", "--param", "ls.path"])
    assert (captured["operator"], captured["param"]) == ("type_or_enum_change", "ls.path")


def test_replay_recorded_payloads_reaches_run_run(monkeypatch):
    captured = _run_cli(monkeypatch, [*_BASE, "--replay-recorded-payloads"])

    assert captured["replay_recorded_payloads"] is True


def test_replay_recorded_payloads_defaults_off(monkeypatch):
    """F-64's kill criterion starts here: no payload is served unless the flag was given."""
    captured = _run_cli(monkeypatch, _BASE)

    assert captured["replay_recorded_payloads"] is False
