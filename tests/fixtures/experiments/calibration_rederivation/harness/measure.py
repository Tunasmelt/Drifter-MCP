"""Re-derivation of calibration.yaml against the committed real-agent corpus (PHASES Gate 2's open item).

Reads every Claude Code session archived under the experiment directories named in EXPERIMENTS (each is archived
and never modified) and writes ../results.json: per arm, the replay-fidelity distribution, the gaps between
consecutive tool calls, and the trajectory count per session. Deterministic: sorted paths, no clocks, no network.

    python tests/fixtures/experiments/calibration_rederivation/harness/measure.py
"""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from mcp_drifter.evaluate.baseline import _run_fidelity
from mcp_drifter.record.reader import read_session
from mcp_drifter.record.schema import SessionEnd, SessionStart, ToolCall, TrajectoryEnd

HERE = Path(__file__).resolve().parent
EXPERIMENTS_ROOT = HERE.parent.parent
EXPERIMENTS = [
    "limitation_20", "limitation_21_e2", "limitation_22_gate", "limitation_23_s1_time", "limitation_23_s2_econ",
    "r4_live_trials",
]
SEMANTIC_WEIGHT = 0.8  # calibration.yaml's value; no session in the corpus has a semantic-tier hit


def _arm(relative: Path) -> str:
    parts = relative.parts
    if any(part == "corpus" or part.endswith("_corpus") for part in parts):
        return "live"  # recorded against the real server: no replay, no fidelity
    return "mutated" if "mutated" in parts else "unmutated"


def _seconds(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _order(item: tuple[str, int]) -> tuple[int, float, str]:
    """Numeric keys in numeric order (2.0 before 13.0), then the rest ("None", outcomes) by name."""
    try:
        return (0, float(item[0]), "")
    except ValueError:
        return (1, 0.0, item[0])


def measure() -> dict:
    arms: dict[str, dict] = {}
    for name in EXPERIMENTS:
        for path in sorted((EXPERIMENTS_ROOT / name).rglob("*.jsonl")):
            if path.name == "mutations.jsonl":
                continue  # a mutation log, not a session
            records = list(read_session(path))
            start = next((r for r in records if isinstance(r, SessionStart)), None)
            if start is None or not (start.environment.agent_identity or "").startswith("claude-code/"):
                continue
            arm = arms.setdefault(_arm(path.relative_to(EXPERIMENTS_ROOT)), {
                "sessions": 0, "outcomes": Counter(), "fidelity": Counter(), "low_fidelity_sessions": [],
                "call_gaps_s": Counter(), "trajectories_per_session": Counter(), "match_tiers": Counter(),
            })
            calls = [r for r in records if isinstance(r, ToolCall)]
            end = next((r for r in records if isinstance(r, SessionEnd)), None)
            arm["sessions"] += 1
            arm["outcomes"][str(end.run_outcome if end else None)] += 1
            arm["trajectories_per_session"][str(sum(isinstance(r, TrajectoryEnd) for r in records))] += 1
            arm["match_tiers"].update(str(c.match_tier) for c in calls)
            stamps = [_seconds(c.timestamp) for c in calls]
            arm["call_gaps_s"].update(str((b - a).total_seconds()) for a, b in zip(stamps, stamps[1:]))
            if calls:
                fidelity = round(_run_fidelity(records, semantic_weight=SEMANTIC_WEIGHT), 3)
                arm["fidelity"][str(fidelity)] += 1
                if fidelity < 1.0:
                    arm["low_fidelity_sessions"].append(
                        {"session": path.relative_to(EXPERIMENTS_ROOT).as_posix(), "fidelity": fidelity})
    return {"semantic_weight": SEMANTIC_WEIGHT, "experiments": EXPERIMENTS, "arms": {
        arm: {key: dict(sorted(value.items(), key=_order)) if isinstance(value, Counter) else value
              for key, value in data.items()}
        for arm, data in sorted(arms.items())
    }}


def render() -> str:
    return json.dumps(measure(), indent=2, sort_keys=False) + "\n"


if __name__ == "__main__":
    (HERE.parent / "results.json").write_text(render(), encoding="utf-8")
