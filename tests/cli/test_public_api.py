"""The public Drifter CLI surface and deprecation behavior."""

import argparse
import importlib.metadata
import subprocess
import sys
from pathlib import Path

import pytest

from mcp_drifter.cli.app import _build_parser, main
from mcp_drifter.cli import run

HELP_REFERENCE = Path(__file__).parent.parent / "fixtures" / "cli_help.txt"


def _help_sections(parser):
    yield f"$ {parser.prog} --help\n{parser.format_help()}"
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                yield from _help_sections(child)


def test_all_public_cli_help_matches_snapshot(monkeypatch):
    monkeypatch.setenv("COLUMNS", "88")
    monkeypatch.setenv("NO_COLOR", "1")
    actual = "\n".join(_help_sections(_build_parser()))
    # argparse wraps usage differently across supported Python versions.
    assert actual.split() == HELP_REFERENCE.read_text(encoding="utf-8").split()


def test_version_matches_installed_package():
    result = subprocess.run([sys.executable, "-m", "mcp_drifter.cli", "--version"],
                            capture_output=True, text=True, check=True)
    assert result.stdout == f"drifter {importlib.metadata.version('mcp-drifter')}\n"
    assert result.stderr == ""


def test_run_force_warns_once_and_keeps_working(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["drifter", "run", "--fixture", "fixture.jsonl", "--server", "server", "--force"])
    calls = []
    monkeypatch.setattr(run, "run_run", lambda **kwargs: calls.append(kwargs))
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 0
    assert len(calls) == 1 and calls[0]["force"] is True
    assert capsys.readouterr().err.splitlines() == [
        "drifter run: warning: --force is deprecated. Remove this flag. Each run uses a new experiment directory.",
    ]


def test_run_fail_on_unknown_reaches_the_exit_code(monkeypatch):
    """F-55: the flag is parsed and applied; without it the same UNKNOWN result exits 0 (DEC-036)."""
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
    monkeypatch.setattr(run, "run_run", lambda **kwargs: unknown)
    for extra, expected in (([], 0), (["--fail-on-unknown"], 6)):
        monkeypatch.setattr(sys, "argv", ["drifter", "run", "--fixture", "f.jsonl", "--server", "s", *extra])
        with pytest.raises(SystemExit) as exit_info:
            main()
        assert exit_info.value.code == expected, extra
