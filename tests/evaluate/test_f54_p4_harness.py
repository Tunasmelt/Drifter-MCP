"""F-54 validation study, tool_removal and param_now_required cells: the harness is what PREREGISTRATION.txt says.

The study is run by hand (1,600 runs per cell) and its results are committed separately; this pins the design it was
pre-registered with, so a later edit cannot change the server, the client's draw or the cells without a red test.
"""

from __future__ import annotations

import importlib.util
import random
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1] / "fixtures" / "experiments" / "f54_validation_p4" / "harness"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"f54_p4_{name}", HARNESS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_design_is_the_pre_registered_one():
    study = _load("run_study")
    assert (study.EXPERIMENTS, study.RUNS_PER_ARM) == (20, 20)
    assert study.SUBJECTS == {"planted_regression": 0.7, "control": 0.0}
    assert study.CORPUS_SESSIONS == ("get_order", "get_order", "get_order_total")
    assert study.CELLS == {
        "tool_removal": {"tool": "get_order", "rename_param": None},
        "param_now_required": {"tool": None, "rename_param": ("get_order", "currency")},
    }


def test_the_server_offers_an_optional_currency_and_a_second_way_to_the_total():
    server = _load("study_orders_server")
    assert server.get_order("ord-7f3a91") == server.get_order_total("ord-7f3a91") == "order ord-7f3a91 total: 1240 dollars"
    assert server.find_order("ACME") == "ord-7f3a91"


def test_the_runner_counts_the_old_contract_runs_the_client_draws(tmp_path, monkeypatch):
    """The client draws run n from random.Random(f"{seed}:{n}"); the mutated arm is runs 20..39."""
    study = _load("run_study")
    client = _load("study_client")
    monkeypatch.setenv("STUDY_SEED", "tool_removal:planted_regression:3")
    monkeypatch.setenv("STUDY_Q", "0.7")
    monkeypatch.setenv("STUDY_COUNTER", str(tmp_path / "counter"))
    draws = [client._ignores_the_served_manifest() for _ in range(40)]
    assert sum(draws[20:]) == study.old_contract_runs("tool_removal:planted_regression:3", 0.7)
    assert draws == [random.Random(f"tool_removal:planted_regression:3:{n}").random() < 0.7 for n in range(40)]
