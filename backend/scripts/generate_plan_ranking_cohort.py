"""Generate the frozen synthetic cohort for the plan-ranking ablation (NEXUS-DG-001).

Deterministic: the same seed always writes the same bytes. Each case has three
ready, direct candidate Plays with hidden true win rates. The ledger shows an
observed record drawn from those rates, with a random sample count, so some
records fall below the ledger's evidence minimum. ``truth`` is the candidate
with the highest true rate. Synthetic data only, not customer evidence.

Usage: python scripts/generate_plan_ranking_cohort.py > app/ml/ablation/plan_ranking_cohort.json
"""
from __future__ import annotations

import json
import random
import sys

SEED = 20261213
CASES = 200


def build() -> dict:
    rng = random.Random(SEED)
    cases = []
    for i in range(CASES):
        keys = rng.sample(["play_alpha", "play_bravo", "play_charlie", "play_delta", "play_echo"], 3)
        candidates = []
        for key in keys:
            true_rate = round(rng.uniform(0.1, 0.9), 3)
            samples = rng.randint(0, 30)
            wins = sum(1 for _ in range(samples) if rng.random() < true_rate)
            candidates.append({"playKey": key, "trueRate": true_rate, "decidedSamples": samples,
                               "winRate": round(wins / samples, 4) if samples else None})
        truth = max(candidates, key=lambda c: (c["trueRate"], c["playKey"]))["playKey"]
        cases.append({"id": f"case-{i:03d}", "candidates": candidates, "truth": truth})
    return {"generator": "scripts/generate_plan_ranking_cohort.py", "seed": SEED, "synthetic": True, "cases": cases}


if __name__ == "__main__":
    json.dump(build(), sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")
