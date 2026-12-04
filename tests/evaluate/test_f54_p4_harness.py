"""F-54 validation study, tool_removal and param_now_required cells: the harness is what PREREGISTRATION.txt says.

The study is run by hand (1,600 runs per cell) and its results are committed separately. The harness is frozen once
pre-registered: every file is pinned by content hash, so any edit (server, client, runner or protocol) is a red test.
The other tests say, readably, what the pinned design is.
"""

from __future__ import annotations

import hashlib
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


# Line endings normalised: a Windows checkout may carry CRLF.
PINNED = {'PREREGISTRATION.txt': '583f361b9069992951a6ce0a0d63e0f3a657aab6148133822714950b09bb874d', 'run_study.py': '97349570691714a990ba9152803eb94543c19fbcaf8bdd16fb5c90d20083763d', 'study_client.py': '3b49cac23be219b10654c3579d7522dfaff091302666b036674a862019824654', 'study_orders_server.py': '01754a1aeed5e0d4b31702f1d1be28213c5c2e07b732c58e51a92265e861128b'}


def test_the_harness_is_frozen_as_pre_registered():
    actual = {name: hashlib.sha256((HARNESS / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for name in PINNED}
    assert actual == PINNED
    assert sorted(p.name for p in HARNESS.iterdir() if p.is_file()) == sorted(PINNED)


def test_the_design_is_the_pre_registered_one():
    study = _load("run_study")
    assert (study.EXPERIMENTS, study.RUNS_PER_ARM) == (20, 20)
    assert study.SUBJECTS == {"planted_regression": 0.7, "control": 0.0}
    assert study.CORPUS_SESSIONS == ("get_order", "get_order", "get_order_total")
    assert (study.PROMPT, study.ORACLE, study.TIMEOUT_S) == (
        "What is acme's latest order total?", r"\btotal: 1240 dollars\b", 60.0)
    assert study.seed_for("tool_removal", "control", 7) == "tool_removal:control:7"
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
