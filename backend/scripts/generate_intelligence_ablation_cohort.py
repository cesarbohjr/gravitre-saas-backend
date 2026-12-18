"""Generate the frozen synthetic cohort for the router-intelligence ablation.

Every case is synthetic: there is no customer data, no employee data and no HR source.
Each case has a workspace question and evidence slots shaped like the router's
``enrichments["capabilities"]``. In about half the cases a capability carries informative
evidence. In the others it is status-only (unavailable or insufficient data), as it is in
production. There is no answer key: the judge compares two answers to each other.

Run: python scripts/generate_intelligence_ablation_cohort.py > app/ml/ablation/intelligence_cohort.json
"""
from __future__ import annotations

import json
import random
import sys

SEED = 20261214
N_CASES = 120
CAPS = ("contextual", "causal", "temporal", "relational", "adaptive", "predictive")

DOMAINS = {
    "pipeline": {
        "metric": "qualified pipeline", "unit": "$", "entity": "deal",
        "questions": [
            "How should we close the gap to our pipeline target this month?",
            "Which deals should the team focus on this week?",
            "Why is pipeline coverage lower than last quarter and what should we do?",
            "What is the most useful thing to do today to grow pipeline?",
        ],
    },
    "renewals": {
        "metric": "renewal rate", "unit": "%", "entity": "account",
        "questions": [
            "Which renewals are at risk and what should we do about them?",
            "How do we keep next month's renewal rate on target?",
            "Where should account managers spend time before quarter end?",
        ],
    },
    "support": {
        "metric": "median first response time", "unit": "min", "entity": "ticket queue",
        "questions": [
            "How do we bring first response time back under target?",
            "What should the support lead change this week?",
            "Is the backlog getting worse and what should we do?",
        ],
    },
    "marketing": {
        "metric": "inbound leads", "unit": "", "entity": "campaign",
        "questions": [
            "Which campaigns should we put more budget into next month?",
            "Why did inbound leads drop and what should we try?",
            "What should marketing prioritize to hit the lead target?",
        ],
    },
    "operations": {
        "metric": "on-time fulfilment", "unit": "%", "entity": "warehouse",
        "questions": [
            "How do we improve on-time fulfilment next week?",
            "Which site needs attention first and why?",
            "What is driving late orders and what can we change?",
        ],
    },
    "billing": {
        "metric": "overdue receivables", "unit": "$", "entity": "invoice",
        "questions": [
            "How should we reduce overdue receivables this month?",
            "Which overdue invoices should we chase first?",
            "Is collections getting better or worse, and what should change?",
        ],
    },
}

STATUS_ONLY = ("unavailable", "insufficient_data")


def _names(rng: random.Random, entity: str, k: int) -> list[str]:
    letters = rng.sample("ABCDEFGHJKLMNPQRSTUVWXYZ", k)
    return [f"{entity.title()} {ch}{rng.randint(10, 99)}" for ch in letters]


def _evidence(rng: random.Random, cap: str, d: dict, informative: bool) -> dict:
    if not informative:
        return {"status": rng.choice(STATUS_ONLY), "source": "router", "advisory_only": True}
    metric, unit, entity = d["metric"], d["unit"], d["entity"]
    if cap == "contextual":
        return {"status": "available", "source": "context_assembler", "data": {
            "connected_systems": rng.sample(["CRM", "billing", "helpdesk", "analytics", "ERP"], 2),
            "current_value": rng.randint(40, 900), "target_value": rng.randint(60, 1000),
            "metric": metric, "unit": unit, "period": "this month"}}
    if cap == "causal":
        return {"status": "correlational", "source": "causal_inference", "data": {
            "candidate_drivers": [
                {"driver": rng.choice(["response delay", "discount depth", "owner changes", "late follow-up", "seasonal demand"]),
                 "association": round(rng.uniform(0.2, 0.7), 2)}],
            "causation_established": False}}
    if cap == "temporal":
        return {"status": "available", "source": "temporal_patterns", "data": {
            "trend_8w": rng.choice(["rising", "falling", "flat"]),
            "weekly_change_pct": round(rng.uniform(-12, 12), 1),
            "seasonality": rng.choice(["end-of-month peak", "Monday dip", "none detected"])}}
    if cap == "relational":
        ents = _names(rng, entity, 3)
        return {"status": "available", "source": "knowledge_graph", "data": {
            "linked_entities": [{"name": n, "linked_to": rng.choice(["same owner", "same region", "shared contact"])} for n in ents]}}
    if cap == "adaptive":
        return {"status": "available", "source": "strategy_performance_ledger", "data": {
            "past_strategies": [
                {"strategy": s, "verified_win_rate": round(rng.uniform(0.1, 0.8), 2), "samples": rng.randint(5, 60)}
                for s in rng.sample(["targeted follow-up", "bundle offer", "escalate to manager", "reassign owner", "automated reminder"], 2)]}}
    if cap == "predictive":
        low = rng.randint(30, 500)
        return {"status": "available", "source": "forecasting", "data": {
            "metric": metric, "horizon": "end of month", "forecast_low": low,
            "forecast_high": low + rng.randint(10, 200), "is_fact": False}}
    raise ValueError(cap)


def build(seed: int = SEED, n_cases: int = N_CASES) -> dict:
    rng = random.Random(seed)
    cases = []
    domain_names = sorted(DOMAINS)
    for i in range(n_cases):
        name = domain_names[i % len(domain_names)]
        d = DOMAINS[name]
        caps = {cap: _evidence(rng, cap, d, rng.random() < 0.5) for cap in CAPS}
        # Workspace surface: sentiment never runs (founder decision 2026-12-13).
        caps["sentiment"] = {"status": "not_supported", "source": "router", "advisory_only": True}
        cases.append({"id": f"ia-{i:03d}", "domain": name, "question": rng.choice(d["questions"]),
                      "capabilities": caps})
    return {"seed": seed, "synthetic": True, "cases": cases}


def build_framed_forecast(seed: int, n_cases: int) -> dict:
    """v3: every case carries forecast evidence framed with its current value, unit and a not-a-fact reading."""
    cohort = build(seed, n_cases)
    rng = random.Random(seed + 1)
    for case in cohort["cases"]:
        d = DOMAINS[case["domain"]]
        current = rng.randint(40, 900)
        low = max(1, int(current * rng.uniform(0.8, 1.05)))
        case["capabilities"]["predictive"] = {"status": "available", "source": "forecasting", "data": {
            "metric": d["metric"], "unit": d["unit"], "horizon": "end of month",
            "current_value": current, "forecast_low": low, "forecast_high": low + rng.randint(5, max(6, current // 4)),
            "is_fact": False,
            "reading": "Projected range for the period end if nothing changes. Not an observed result; "
                       "use it to size the remaining gap, not as evidence that an action will work."}}
    cohort["variant"] = "framed_forecast"
    return cohort


if __name__ == "__main__":
    if sys.argv[1:2] == ["framed"]:
        json.dump(build_framed_forecast(int(sys.argv[2]), int(sys.argv[3])), sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
        raise SystemExit(0)
    # Optional: <seed> <n_cases> (v2 cohort: 20261215 140). No args = the frozen v1 cohort.
    args = [int(a) for a in sys.argv[1:3]]
    json.dump(build(*args), sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")
