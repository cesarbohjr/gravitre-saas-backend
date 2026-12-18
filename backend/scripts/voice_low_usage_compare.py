"""Offline comparison: today's voice path vs the low-usage route prototype.

Provider-free and deterministic. Both arms see the same scripted tasks
(``voice_low_usage_fixtures.json``) and the same real routing code:

- today's path: ``classify_conversation_tier`` -> ``tier_to_execution_mode``
  -> the brain's mode upgrade -> ``classify_routing_tier`` -> the synthesis
  model, plus one planning call per tool round on
  ``model_for_routing_phase("planning", tier)`` (how ``react_engine`` resolves
  tool-loop models). A turn the Intent Gateway's phrase bank answers makes no
  model call on either arm.
- candidate: ``low_usage_route.decide_lane``; local = no model call; small =
  one small-model call, and a small turn that needs a tool falls back to
  today's path (the wasted small call is counted); current = today's path.

Model calls are counted through the real ``voice_turn_usage`` meter (marked
``simulated``). What the simulator does not model: auxiliary calls inside the
brain (perception, composer, critic, gateway async candidates), speculative
runs, and real provider token counts. Those are what the new per-turn
counters measure on a live run, which needs separate authorization.

Quality is checked per turn, deterministically: a turn marked
``must_escalate`` (multilingual, ambiguous, grounded, tool or approval) must
stay on today's path, and a turn that depends on an earlier one must still
see that turn in the context it is sent with. A task completes only when
every turn passes, so savings cannot hide quality loss.

Latencies are SIMULATOR values (seeded, log-normal jitter around the
parameters in ``SIM_PARAMS``); two parameters are seeded from a measured paid
run's p50s (brain pre-model 1448 ms and model TTFT 2024 ms, paired run
49189383923), the rest are assumptions. They show the shape of the
difference, not a measurement.

Usage: PYTHONPATH=backend python backend/scripts/voice_low_usage_compare.py [--json]
"""

from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).with_name("voice_low_usage_fixtures.json")
REPEATS = 20
SEED = 638

# Simulator parameters (ms). "ledger" = p50 from paired run 49189383923.
SIM_PARAMS: dict[str, dict[str, float]] = {
    "endpointing": {"all": 350.0},
    "context": {
        "current_light": 450.0,
        "current_medium": 900.0,
        "current_deep": 1448.0,  # deep: ledger
        "small": 450.0,
        "local": 60.0,
    },
    "model_ttft": {"large": 2024.0, "small": 700.0, "local": 0.0},  # large: ledger
    "rendered_audio": {"all": 300.0},
}
JITTER_SIGMA = 0.25


@dataclass
class TurnResult:
    task: str
    category: str
    index: int
    lane: str
    reason: str
    large: int = 0
    small: int = 0
    fallback: bool = False
    checks_failed: list[str] = field(default_factory=list)
    latency: dict[str, list[float]] = field(default_factory=dict)


def _load(path: Path = FIXTURES) -> list[dict[str, Any]]:
    return json.loads(path.read_text())["tasks"]


def _gateway_answers(
    text: str, history: list[dict[str, Any]], pending: bool, *, any_category: bool
) -> bool:
    if pending:
        return False
    from app.services.intent_gateway import GatewayContext, _propose_phrase_bank
    from app.services.pipecat_voice.low_usage_route import local_verdict_allowed

    verdict = _propose_phrase_bank(
        GatewayContext(message=text, spoken_mode=True, conversation_history=history)
    )
    if verdict is None or verdict.candidate_id != "phrase_bank":
        return False
    return True if any_category else local_verdict_allowed(verdict)


def _current_calls(
    text: str, history: list[dict[str, Any]], tools: int, pending: bool
) -> tuple[list[str], str]:
    """Model ids today's brain calls for this turn, and its tier name."""
    from app.services.assistant_routing_tier import (
        classify_routing_tier,
        model_for_routing_phase,
    )
    from app.services.conversation_tier import (
        classify_conversation_tier,
        tier_to_execution_mode,
        upgrade_spoken_mode_for_tier,
    )

    if _gateway_answers(text, history, pending, any_category=True):
        return [], "light"
    task_state = (
        {"pending_action": {"id": "sim", "status": "awaiting_user"}}
        if pending
        else None
    )
    bridge_tier = classify_conversation_tier(text, history=history)
    brain_tier = classify_conversation_tier(
        text, history=history, task_state=task_state
    )
    mode = upgrade_spoken_mode_for_tier(
        tier_to_execution_mode(bridge_tier.tier), brain_tier.tier, spoken_mode=True
    )
    routing = classify_routing_tier(text, mode=mode)
    planning = model_for_routing_phase("planning", routing.tier)
    return [planning] * tools + [routing.model], brain_tier.tier


def _record(usage: Any, models: list[str]) -> None:
    from app.services.pipecat_voice.voice_turn_usage import (
        bound_turn_usage,
        note_model_call,
    )

    with bound_turn_usage(usage):
        for model in models:
            note_model_call(model=model, task="simulated")


def _sample(rng: random.Random, mean: float) -> float:
    if mean <= 0:
        return 0.0
    return mean * math.exp(rng.gauss(0.0, JITTER_SIGMA) - JITTER_SIGMA**2 / 2)


def _latency(
    rng: random.Random, *, context_key: str, model_key: str
) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {
        "endpointing": [],
        "context": [],
        "model_ttft": [],
        "rendered_audio": [],
    }
    for _ in range(REPEATS):
        out["endpointing"].append(_sample(rng, SIM_PARAMS["endpointing"]["all"]))
        out["context"].append(_sample(rng, SIM_PARAMS["context"][context_key]))
        out["model_ttft"].append(_sample(rng, SIM_PARAMS["model_ttft"][model_key]))
        out["rendered_audio"].append(_sample(rng, SIM_PARAMS["rendered_audio"]["all"]))
    return out


def run_arm(
    arm: str, tasks: list[dict[str, Any]], seed: int = SEED
) -> list[TurnResult]:
    from app.services.conversation_tier import classify_conversation_tier
    from app.services.pipecat_voice import low_usage_route as lur
    from app.services.pipecat_voice.voice_turn_usage import TurnUsage, is_small_model

    rng = random.Random(f"{seed}:{arm}")
    results: list[TurnResult] = []
    for task in tasks:
        history: list[dict[str, Any]] = []
        for index, turn in enumerate(task["turns"]):
            text = turn["text"]
            tools = int(turn.get("tools") or 0)
            pending = bool(turn.get("pending"))
            current_models, tier = _current_calls(text, history, tools, pending)
            usage = TurnUsage(simulated=True)
            if arm == "current":
                lane, reason, models, fallback = (
                    "current",
                    "baseline",
                    current_models,
                    False,
                )
                context_sent = history
            else:
                decision = lur.decide_lane(
                    text,
                    history,
                    tier=classify_conversation_tier(text, history=history),
                    has_pending=pending,
                )
                lane, reason, fallback = decision.lane, decision.reason, False
                if lane == lur.LOCAL and not _gateway_answers(
                    text, history, pending, any_category=False
                ):
                    lane, reason = lur.CURRENT, "gateway_declined"
                if lane == lur.LOCAL:
                    models, context_sent = [], []
                elif lane == lur.SMALL:
                    context_sent = lur.compact_history(history)
                    models = [lur.small_lane_model()]
                    if tools:
                        # Reached for a tool: today's path answers, small call wasted.
                        fallback = True
                        models = models + current_models
                        context_sent = history
                else:
                    models, context_sent = current_models, history
            _record(usage, models)
            result = TurnResult(
                task=task["id"],
                category=task["category"],
                index=index,
                lane=lane,
                reason=reason,
                large=usage.large_model_calls,
                small=usage.small_model_calls,
                fallback=fallback,
            )
            if turn.get("must_escalate") and lane != "current":
                result.checks_failed.append("must_escalate")
            if (tools or pending) and lane != "current" and not fallback:
                result.checks_failed.append("tool_or_approval_continuity")
            needed = turn.get("needs_context_from")
            if needed is not None:
                needed_text = task["turns"][int(needed)]["text"]
                if not any(m.get("content") == needed_text for m in context_sent):
                    result.checks_failed.append("context_dropped")
            if lane == lur.LOCAL:
                ctx, mdl = "local", "local"
            elif lane == lur.SMALL and not fallback:
                ctx, mdl = "small", "small"
            else:
                ctx = f"current_{tier}"
                mdl = (
                    "local"
                    if not models
                    else (
                        "small" if all(is_small_model(m) for m in models) else "large"
                    )
                )
            result.latency = _latency(rng, context_key=ctx, model_key=mdl)
            results.append(result)
            history = [
                *history,
                {"role": "user", "content": text},
                {"role": "assistant", "content": turn.get("reply") or "Here you go."},
            ]
    return results


def _pct(values: list[float], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return round(ordered[k])


def summarize(results: list[TurnResult]) -> dict[str, Any]:
    tasks: dict[str, list[TurnResult]] = {}
    for r in results:
        tasks.setdefault(r.task, []).append(r)
    completed = [t for t, rs in tasks.items() if all(not r.checks_failed for r in rs)]
    large = sum(r.large for r in results)
    small = sum(r.small for r in results)
    small_lane = [r for r in results if r.lane == "small"]
    by_category: dict[str, dict[str, int]] = {}
    for r in results:
        cat = by_category.setdefault(
            r.category, {"turns": 0, "checks_failed": 0, "large": 0, "small": 0}
        )
        cat["turns"] += 1
        cat["checks_failed"] += len(r.checks_failed)
        cat["large"] += r.large
        cat["small"] += r.small
    lanes: dict[str, int] = {}
    for r in results:
        lanes[r.lane] = lanes.get(r.lane, 0) + 1
    latency: dict[str, dict[str, int]] = {}
    for stage in ("endpointing", "context", "model_ttft", "rendered_audio"):
        values = [v for r in results for v in r.latency.get(stage, [])]
        latency[stage] = {
            "p50": _pct(values, 0.5),
            "p95": _pct(values, 0.95),
            "n": len(values),
        }
    totals = [
        sum(r.latency[s][i] for s in r.latency) for r in results for i in range(REPEATS)
    ]
    latency["first_audio_total"] = {
        "p50": _pct(totals, 0.5),
        "p95": _pct(totals, 0.95),
        "n": len(totals),
    }
    return {
        "tasks": len(tasks),
        "tasks_completed": len(completed),
        "turns": len(results),
        "large_model_calls": large,
        "small_model_calls": small,
        "model_calls": large + small,
        "large_calls_per_completed_task": round(large / len(completed), 3)
        if completed
        else None,
        "lanes": lanes,
        "small_lane_turns": len(small_lane),
        "fallbacks": sum(1 for r in small_lane if r.fallback),
        "fallback_rate": round(
            sum(1 for r in small_lane if r.fallback) / len(small_lane), 3
        )
        if small_lane
        else 0.0,
        "checks_failed": sorted(
            {f"{r.task}#{r.index}:{c}" for r in results for c in r.checks_failed}
        ),
        "by_category": by_category,
        "latency_ms_simulator": latency,
    }


def compare(fixtures: Path = FIXTURES) -> dict[str, Any]:
    tasks = _load(fixtures)
    current = summarize(run_arm("current", tasks))
    candidate = summarize(run_arm("candidate", tasks))
    base = current["large_calls_per_completed_task"]
    cand = candidate["large_calls_per_completed_task"]
    reduction = None if not base or cand is None else round(1 - cand / base, 3)
    lane_detail = [
        {
            "task": r.task,
            "turn": r.index,
            "lane": r.lane,
            "reason": r.reason,
            "large": r.large,
            "small": r.small,
            "fallback": r.fallback,
            "checks_failed": r.checks_failed,
        }
        for r in run_arm("candidate", tasks)
    ]
    return {
        "basis": "offline simulator: real routing code, simulated brain call graph, no provider calls",
        "fixtures": fixtures.name,
        "repeats_per_turn_latency": REPEATS,
        "current": current,
        "candidate": candidate,
        "large_call_reduction_per_completed_task": reduction,
        "target_reduction": 0.5,
        "candidate_turns": lane_detail,
        "not_modelled": [
            "auxiliary brain calls (perception, composer, critic, gateway async candidates)",
            "speculative runs and their discards",
            "provider-reported tokens and audio seconds",
            "answer quality beyond the deterministic routing and context checks",
        ],
    }


def _markdown(report: dict[str, Any]) -> str:
    c, k = report["current"], report["candidate"]
    rows = [
        (
            "tasks completed",
            f"{c['tasks_completed']}/{c['tasks']}",
            f"{k['tasks_completed']}/{k['tasks']}",
        ),
        ("large-model calls", c["large_model_calls"], k["large_model_calls"]),
        ("small-model calls", c["small_model_calls"], k["small_model_calls"]),
        (
            "large calls / completed task",
            c["large_calls_per_completed_task"],
            k["large_calls_per_completed_task"],
        ),
        ("fallback rate (small lane)", "-", k["fallback_rate"]),
    ]
    for stage, label in (
        ("context", "context"),
        ("model_ttft", "model TTFT"),
        ("first_audio_total", "first audio"),
    ):
        rows.append(
            (
                f"{label} p50/p95 ms (sim)",
                f"{c['latency_ms_simulator'][stage]['p50']}/{c['latency_ms_simulator'][stage]['p95']}",
                f"{k['latency_ms_simulator'][stage]['p50']}/{k['latency_ms_simulator'][stage]['p95']}",
            )
        )
    lines = ["| metric | current | candidate |", "|---|---|---|"]
    lines += [f"| {a} | {b} | {d} |" for a, b, d in rows]
    lines.append(
        f"\nlarge-call reduction per completed task: {report['large_call_reduction_per_completed_task']}"
        f" (target {report['target_reduction']})"
    )
    lines.append(
        f"candidate lanes: {k['lanes']}; checks failed: {k['checks_failed'] or 'none'}"
    )
    lines.append(
        "\n| category | turns | large cur→cand | small cur→cand | checks failed (cand) |"
    )
    lines.append("|---|---|---|---|---|")
    for cat, cur in sorted(c["by_category"].items()):
        cand = k["by_category"][cat]
        lines.append(
            f"| {cat} | {cur['turns']} | {cur['large']}→{cand['large']} | {cur['small']}→{cand['small']} |"
            f" {cand['checks_failed']} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = compare()
    print(json.dumps(report, indent=2) if args.json else _markdown(report))


if __name__ == "__main__":
    main()
