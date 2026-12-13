"""Plan-ranking decision for the preregistered NEXUS-DG-001 ablation.

The decision under test is the first Play from the real
``recommend_plan``. A cohort case supplies the candidates and their ledger
records; nothing else is mocked. Switching off ``strategy_ledger`` passes no
evidence, which is exactly what the planner sees when the ledger is unreadable.
``control_unused_input`` changes an input the planner never reads, so it is a
negative control.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ml.nexus_ablation import load_frozen_cohort, load_preregistration, run_ablation

ABLATION_DIR = Path(__file__).with_name("ablation")
PREREGISTRATION = ABLATION_DIR / "plan_ranking_prereg.json"


def _resource(candidate: dict[str, Any]) -> dict[str, Any]:
    return {"playKey": candidate["playKey"], "name": candidate["playKey"], "objective": "", "status": "ready",
            "movesPrimary": True, "capabilities": [], "approvals": [], "measurement": [], "connectorGroups": []}


def decide(case: dict[str, Any], disabled: frozenset[str]) -> str | None:
    from app.services.objective_capability_composer import recommend_plan

    contract = {"metricKey": "won_revenue", "constraints": {"audience": "control"}}
    if "control_unused_input" in disabled:
        contract = {**contract, "constraints": {}}
    evidence = {} if "strategy_ledger" in disabled else {
        c["playKey"]: {"decidedSamples": c["decidedSamples"], "winRate": c["winRate"]} for c in case["candidates"]
    }
    plan = recommend_plan(contract, [_resource(c) for c in case["candidates"]], evidence=evidence)
    return plan["steps"][0]["playKey"] if plan["steps"] else None


def run() -> dict[str, Any]:
    prereg = load_preregistration(PREREGISTRATION)
    return run_ablation(prereg, load_frozen_cohort(prereg, ABLATION_DIR), decide)


if __name__ == "__main__":
    import json

    print(json.dumps(run(), indent=1, sort_keys=True))
