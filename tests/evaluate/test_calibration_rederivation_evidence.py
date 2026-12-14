"""PHASES Gate 2's open item: calibration.yaml checked against the committed real-agent corpus.

The derivation's numbers are archived in tests/fixtures/experiments/calibration_rederivation/results.json, built by
its harness from experiment directories that are themselves archived and never modified. This rebuilds them byte for
byte and pins the facts docs/CHANGELOG.md "calibration.yaml re-derived" rests on, so a change to either fails here.
"""

import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "tests" / "fixtures" / "experiments" / "calibration_rederivation"


def _harness():
    spec = importlib.util.spec_from_file_location("calibration_measure", BUNDLE / "harness" / "measure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_results_rebuild_byte_for_byte():
    assert _harness().render() == (BUNDLE / "results.json").read_text(encoding="utf-8")


def test_the_facts_the_calibration_rests_on():
    arms = json.loads((BUNDLE / "results.json").read_text(encoding="utf-8"))["arms"]
    unmutated = arms["unmutated"]
    # fidelity_floor: every unmutated replay is 1.0 except the four runs replayed without a response fixture
    # (limitation_20 fx-off), the highest of which is 0.667 -- below the floor, as a replay miss should be.
    assert unmutated["fidelity"] == {"0.5": 2, "0.571": 1, "0.667": 1, "1.0": 164}
    assert all(s["session"].startswith("limitation_20/run/fx-off/") for s in unmutated["low_fidelity_sessions"])
    calibration = yaml.safe_load((ROOT / "calibration.yaml").read_text(encoding="utf-8"))
    assert 0.667 < calibration["fidelity_floor"] <= 1.0
    # semantic_weight: no semantic-tier hit anywhere, so the corpus says nothing about it.
    assert all("semantic" not in arm["match_tiers"] for arm in arms.values())
    # segmentation.idle_gap_seconds: no gap between calls of one task reaches it (largest: 13 s), and no
    # session was split into two trajectories.
    gaps = [float(gap) for arm in arms.values() for gap in arm["call_gaps_s"]]
    assert max(gaps) == 13.0 < calibration["segmentation"]["idle_gap_seconds"]
    assert all(set(arm["trajectories_per_session"]) <= {"0", "1"} for arm in arms.values())


def test_the_shipped_calibration_matches_the_repository_copy():
    shipped = ROOT / "src" / "mcp_drifter" / "calibration.yaml"
    assert shipped.read_text(encoding="utf-8") == (ROOT / "calibration.yaml").read_text(encoding="utf-8")
