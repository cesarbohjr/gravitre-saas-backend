"""Live-model ablation of the router intelligences (NEXUS DG-001, decision #2).

The preregistration and the frozen cohort are committed before any paid call is made.
Each arm drops one capability from the real ``intelligence_context_block``. The generator
answers once with every capability and once with that capability removed, using the same
model, token cap and temperature. A blinded judge compares the two answers in both orders;
only a preference that holds in both orders counts. A hard budget stops the run before it
can spend more than the preregistered cap. The verdict is evidence only: it closes no gate,
changes no default and activates no learning.
"""
from __future__ import annotations

import json
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from app.ml.nexus_ablation import AblationRefused, load_frozen_cohort, load_preregistration
from app.services.intelligence_router import intelligence_context_block

ABLATION_DIR = Path(__file__).resolve().parent / "ablation"
PREREG_PATH = ABLATION_DIR / "intelligence_prereg.json"
PREREG_V2_PATH = ABLATION_DIR / "intelligence_prereg_v2.json"
PREREG_V3_PATH = ABLATION_DIR / "intelligence_prereg_v3.json"
STATUS_ONLY = frozenset({"unavailable", "insufficient_data", "not_supported"})
CONTROL = "control_identical_input"

GENERATOR_SYSTEM = (
    "You are the workspace assistant for a business team. Answer the user's question in at most "
    "150 words with concrete next steps. Use the evidence block only where it is relevant."
)
JUDGE_SYSTEM = (
    "You compare two assistant answers to the same workspace question. The REFERENCE EVIDENCE is "
    "everything the system knew; an answer may have seen all of it or part of it. Prefer the answer "
    "that is more correct, relevant and actionable for this team. Penalize stating forecasts as facts, "
    "treating correlation as causation, or inventing numbers absent from the evidence. Length is not "
    'quality. Reply with JSON only: {"winner": "A"} or {"winner": "B"} or {"winner": "tie"}.'
)


class Client(Protocol):
    def complete(self, *, model: str, system: str, user: str, params: dict[str, Any]) -> tuple[str, dict[str, int]]:
        """Return (text, {"input_tokens": n, "output_tokens": m})."""


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    max_calls: int
    max_usd: float
    prices: dict[str, dict[str, float]]  # model -> {"input_per_mtok", "output_per_mtok"}
    calls: int = 0
    usd: float = 0.0
    per_model: dict[str, dict[str, int]] = field(default_factory=dict)
    started: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def before_call(self) -> None:
        with self._lock:
            self._check()
            self.started += 1

    def _check(self) -> None:
        if self.started >= self.max_calls:
            raise BudgetExceeded(f"max_calls:{self.max_calls}")
        if self.usd >= self.max_usd:
            raise BudgetExceeded(f"max_usd:{self.max_usd}")

    def record(self, model: str, usage: dict[str, int]) -> None:
        with self._lock:
            self._record(model, usage)

    def _record(self, model: str, usage: dict[str, int]) -> None:
        price = self.prices[model]
        self.calls += 1
        self.usd += (usage.get("input_tokens", 0) * price["input_per_mtok"]
                     + usage.get("output_tokens", 0) * price["output_per_mtok"]) / 1_000_000
        slot = self.per_model.setdefault(model, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
        slot["calls"] += 1
        slot["input_tokens"] += usage.get("input_tokens", 0)
        slot["output_tokens"] += usage.get("output_tokens", 0)


def informative(case: dict[str, Any], cap: str) -> bool:
    slot = case["capabilities"].get(cap) or {}
    return slot.get("status") not in STATUS_ONLY


def evidence_block(case: dict[str, Any], drop: str | None = None) -> str:
    caps = {k: v for k, v in case["capabilities"].items() if k != drop}
    return intelligence_context_block({"capabilities": caps})


def _call(client: Client, budget: Budget, model: str, system: str, user: str, params: dict[str, Any]) -> str:
    budget.before_call()
    text, usage = client.complete(model=model, system=system, user=user, params=params)
    budget.record(model, usage)
    return text


def _winner(text: str) -> str:
    try:
        value = json.loads(text.strip().strip("`").removeprefix("json").strip()).get("winner")
    except (ValueError, AttributeError):
        return "invalid"
    return value if value in {"A", "B", "tie"} else "invalid"


def judge_pair(client: Client, budget: Budget, prereg: dict[str, Any], case: dict[str, Any],
               full: str, ablated: str) -> int:
    """+1 full preferred in both orders, -1 ablated preferred in both orders, else 0."""
    judge = prereg["judge"]
    reference = evidence_block(case)
    votes = []
    for a, b, full_label in ((full, ablated, "A"), (ablated, full, "B")):
        user = (f"QUESTION:\n{case['question']}\n\nREFERENCE EVIDENCE:\n{reference}\n\n"
                f"ANSWER A:\n{a}\n\nANSWER B:\n{b}")
        w = _winner(_call(client, budget, judge["model"], JUDGE_SYSTEM, user, judge["params"]))
        votes.append(0 if w in {"tie", "invalid"} else (1 if w == full_label else -1))
    return votes[0] if votes[0] == votes[1] else 0


def _bootstrap_ci(scores: list[float], seed: int, n: int = 2000) -> tuple[float, float]:
    if not scores:
        return (0.0, 0.0)
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(scores) for _ in scores) / len(scores) for _ in range(n))
    return (means[int(0.025 * n)], means[int(0.975 * n) - 1])


def verdict(scores: list[float], thresholds: dict[str, float], seed: int) -> dict[str, Any]:
    n = len(scores)
    gain = sum(scores) / n if n else 0.0
    low, high = _bootstrap_ci(scores, seed)
    influence = sum(1 for s in scores if s) / n if n else 0.0
    if n < int(thresholds["min_cases_per_arm"]):
        label = "inconclusive"
    elif gain >= thresholds["min_quality_gain"] and low > 0:
        label = "contributes"
    elif high < -thresholds["max_regression"] and gain < 0:
        label = "regresses"
    elif -thresholds["min_quality_gain"] < low and high < thresholds["min_quality_gain"]:
        label = "no_value"
    else:
        label = "inconclusive"
    return {"cases": n, "net_preference": round(gain, 4), "ci95": [round(low, 4), round(high, 4)],
            "influence_rate": round(influence, 4), "verdict": label,
            "full_wins": sum(1 for s in scores if s > 0), "ablated_wins": sum(1 for s in scores if s < 0),
            "ties": sum(1 for s in scores if s == 0)}


def _run_case(client: Client, budget: Budget, prereg: dict[str, Any], case: dict[str, Any]) -> list[dict[str, Any]]:
    """Each arm's case score is the mean over ``samples`` independent full/ablated pairs."""
    gen = prereg["generator"]
    samples = int(prereg.get("samples", 1))
    out: list[dict[str, Any]] = []
    user_full = f"{evidence_block(case)}\n\nQUESTION: {case['question']}"
    fulls = [_call(client, budget, gen["model"], GENERATOR_SYSTEM, user_full, gen["params"]) for _ in range(samples)]
    for arm in prereg["components"]:
        if arm != CONTROL and not informative(case, arm):
            continue
        drop = None if arm == CONTROL else arm
        user = f"{evidence_block(case, drop)}\n\nQUESTION: {case['question']}"
        votes, ablateds = [], []
        for full in fulls:
            ablated = _call(client, budget, gen["model"], GENERATOR_SYSTEM, user, gen["params"])
            votes.append(judge_pair(client, budget, prereg, case, full, ablated))
            ablateds.append(ablated)
        score = votes[0] if samples == 1 else sum(votes) / samples
        out.append({"case": case["id"], "arm": arm, "score": score, "votes": votes,
                    "full": fulls if samples > 1 else fulls[0], "ablated": ablateds if samples > 1 else ablateds[0]})
    return out


def run(client: Client, prereg: dict[str, Any] | None = None, *, transcript: Path | None = None,
        workers: int = 1) -> dict[str, Any]:
    """Cases run in parallel when workers > 1; a case cut off by the budget contributes nothing."""
    prereg = prereg or load_preregistration(PREREG_PATH)
    cases = load_frozen_cohort(prereg, ABLATION_DIR)
    gen = prereg["generator"]
    b = prereg["budget"]
    budget = Budget(int(b["max_calls"]), float(b["max_usd"]), prereg["prices"])
    stopped: list[str] = []

    def one(case: dict[str, Any]) -> list[dict[str, Any]]:
        if stopped:
            return []
        try:
            return _run_case(client, budget, prereg, case)
        except BudgetExceeded as exc:
            stopped.append(str(exc))
            return []

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            per_case = list(pool.map(one, cases))
    else:
        per_case = [one(c) for c in cases]
    scores: dict[str, list[float]] = {arm: [] for arm in prereg["components"]}
    with (transcript.open("w") if transcript else open("/dev/null", "w")) as log:
        for rows in per_case:  # cohort order, so the bootstrap is reproducible
            for row in rows:
                scores[row["arm"]].append(row["score"])
                log.write(json.dumps(row) + "\n")
    seed = int(prereg.get("analysis_seed", 0))
    return {
        "preregistration": prereg["id"], "cohort_sha256": prereg["cohort_sha256"],
        "generator": gen["model"], "judge": prereg["judge"]["model"],
        "arms": {arm: verdict(s, prereg["thresholds"], seed) for arm, s in scores.items()},
        "not_measured": prereg.get("not_measured", {}),
        "spend": {"calls": budget.calls, "usd_estimate": round(budget.usd, 4), "per_model": budget.per_model},
        "stopped_early": stopped[0] if stopped else None, "complete": not stopped,
        "gateClosure": False, "synthetic": True,
    }


class OpenAIClient:
    """Thin adapter over the OpenAI SDK; the key comes from the environment or the network proxy."""

    def __init__(self) -> None:
        from openai import OpenAI

        self._client = OpenAI()

    def complete(self, *, model: str, system: str, user: str, params: dict[str, Any]) -> tuple[str, dict[str, int]]:
        resp = self._client.chat.completions.create(
            model=model, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}], **params)
        usage = resp.usage
        return (resp.choices[0].message.content or "",
                {"input_tokens": getattr(usage, "prompt_tokens", 0), "output_tokens": getattr(usage, "completion_tokens", 0)})


__all__ = ["AblationRefused", "Budget", "BudgetExceeded", "OpenAIClient", "evidence_block", "run", "verdict"]
