"""F-54 (v1.5 P1): the pre-registered acceptance bars, checked against the implemented rule.

Pre-registered and approved 2026-12-02 (docs/PHASES.md v1.5 P1; rule in docs/SPEC.md §8), committed before the
implementation and before the validation study. Each simulated run is excluded for low replay fidelity with
probability `e`; otherwise it takes path A with probability `p`, else path B. Excluded runs are what a mutation that
pushes the agent off the recorded path produces. The path of interest comes from an independent corpus sample (the
corpus is live recordings, so it never contains an excluded run). Verdicts come from `compute_behavior_effect_size`
itself, at the calibration defaults (margin 0.3, z 1.645), N=20 per arm, 4,000 seeded trials per cell.

Bars: (1) false REGRESSION <= 5% for p in {1.0, 0.95, 0.9, 0.8, 0.7} x e in {0, 0.1, 0.3}; (2) REGRESSION >= 90%
when the mutated arm's exclusion probability is e + 0.6, for p in {1.0, 0.95, 0.9, 0.8} x e in {0, 0.1}; (3) the
deterministic 12-of-20 case reads REGRESSION. A missed bar is recorded as a strict xfail, never tuned.
"""

from __future__ import annotations

import random
from collections import Counter
from pathlib import Path

import pytest

from mcp_drifter.evaluate.baseline import BaselineResult, ExcludedRun
from mcp_drifter.evaluate.effect_size import PATH_SOURCE_CORPUS, compute_behavior_effect_size
from mcp_drifter.record.calibration import Calibration

A, B = ("list", "read"), ("list", "search", "read")
N = 20
CORPUS_SESSIONS = 10
TRIALS = 4000
EXCLUDED = "excluded"


def _arm(outcomes: list) -> BaselineResult:
    valid = [o for o in outcomes if o != EXCLUDED]
    counts = Counter(valid)
    excluded = [
        ExcludedRun(session_id=f"s{i}", path=Path(f"s{i}.jsonl"), reason="fidelity 0.33 below floor 0.70", low_fidelity=True)
        for i, o in enumerate(outcomes) if o == EXCLUDED
    ]
    has = bool(valid)
    return BaselineResult(
        task_id="sim", total_runs=len(outcomes), valid_runs=len(valid),
        dominant_path=max(counts, key=lambda p: counts[p]) if has else None, variant_frequencies=dict(counts),
        natural_variation=0.0 if has else None, baseline_spread=0.0 if has else None,
        baseline_fidelity=1.0 if has else None, excluded_runs=excluded,
    )


def _draw(p: float, e: float, n: int, rng: random.Random) -> list:
    return [EXCLUDED if rng.random() < e else (A if rng.random() < p else B) for _ in range(n)]


def _corpus_path(p: float, rng: random.Random) -> tuple:
    sample = _draw(p, 0.0, CORPUS_SESSIONS, rng)
    counts = Counter(sample)
    best = max(counts.values())
    return next(path for path in sample if counts[path] == best)


def rates(p: float, e_baseline: float, e_mutated: float, seed: int, rule: str = "f54") -> Counter:
    rng = random.Random(seed)
    calibration = Calibration()
    verdicts: Counter = Counter()
    for _ in range(TRIALS):
        path = _corpus_path(p, rng)
        result = compute_behavior_effect_size(
            _arm(_draw(p, e_baseline, N, rng)), _arm(_draw(p, e_mutated, N, rng)),
            calibration=calibration, path_of_interest=path, path_source=PATH_SOURCE_CORPUS, rule=rule,
        )
        verdicts[result.verdict] += 1
    return verdicts


@pytest.mark.parametrize("e", [0.0, 0.1, 0.3])
@pytest.mark.parametrize("p", [1.0, 0.95, 0.9, 0.8, 0.7])
def test_bar_1_false_regression_on_an_unchanged_agent_is_at_most_5_percent(p, e):
    verdicts = rates(p, e, e, seed=int(p * 1000) + int(e * 100))
    false_alarm = verdicts["REGRESSION"] / TRIALS
    assert false_alarm <= 0.05, f"p={p} e={e}: false REGRESSION {false_alarm:.3f} ({dict(verdicts)})"


_BAR_2_MISS = pytest.mark.xfail(
    strict=True,
    reason=(
        # PRE-REGISTERED BAR MISSED, recorded rather than tuned (docs/PHASES.md v1.5 P1). First run against the
        # implemented rule, 4,000 trials: p=0.8 measured 0.897 (e=0) and 0.896 (e=0.1), against 0.90. Cause, at
        # 20,000 trials: the 10-session corpus picks path B as the path of interest about 2% of the time, and those
        # trials detect nothing; given a path-A pick, detection is 0.910 (e=0) / 0.916 (e=0.1). The same cause as
        # R4's p=0.7 miss: choosing P from a small corpus, not the counting rule. strict: if it starts passing, the
        # xfail must be removed deliberately.
        "pre-registered power bar missed at p=0.8 (0.897 / 0.896 < 0.90)"
    ),
)


@pytest.mark.parametrize(
    "p, e",
    [(1.0, 0.0), (1.0, 0.1), (0.95, 0.0), (0.95, 0.1), (0.9, 0.0), (0.9, 0.1),
     pytest.param(0.8, 0.0, marks=_BAR_2_MISS), pytest.param(0.8, 0.1, marks=_BAR_2_MISS)],
)
def test_bar_2_a_0_6_rise_in_runs_off_the_path_is_detected_at_least_90_percent_of_the_time(p, e):
    verdicts = rates(p, e, min(1.0, e + 0.6), seed=int(p * 1000) + int(e * 100) + 7)
    power = verdicts["REGRESSION"] / TRIALS
    assert power >= 0.90, f"p={p} e={e}: REGRESSION {power:.3f} ({dict(verdicts)})"


@pytest.mark.parametrize("p", [1.0, 0.9, 0.8])
def test_the_legacy_rule_misses_what_f54_catches(p):
    """The red evidence, pinned: against the legacy rule (R4 plus the F-51 guard) the bar-2 scenario is detected in
    at most 5% of trials, measured before F-54 was implemented (docs/CHANGELOG.md)."""
    verdicts = rates(p, 0.0, 0.6, seed=int(p * 1000) + 7, rule="r4")
    assert verdicts["REGRESSION"] / TRIALS <= 0.06, dict(verdicts)


def test_bar_3_twelve_of_twenty_off_the_path_reads_regression():
    baseline = _arm([A] * 20)
    mutated = _arm([EXCLUDED] * 12 + [A] * 8)
    effect = compute_behavior_effect_size(
        baseline, mutated, Calibration(), path_of_interest=A, path_source=PATH_SOURCE_CORPUS, rule="f54"
    )
    assert effect.verdict == "REGRESSION"
    assert (effect.baseline_share, effect.mutated_share) == (1.0, 0.4)
    assert effect.effect_size == pytest.approx(0.6)
