#!/usr/bin/env python3
"""Offline report for explicit ECO-002 stage log samples; no network or identity export."""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from app.services.routing_stage_metrics import OUTCOMES, STAGES
from app.services.turn_latency_trace import PERCENTILE_MIN_SAMPLES, _percentile

EVENT = re.compile(
    r"(?:^|\s)eco002_route_stage stage=([a-z_]+) outcome=([a-z_]+) duration_ms=([0-9]+(?:\.[0-9]+)?)\s*$",
    re.ASCII,
)


def summarize(lines: Iterable[str]) -> dict:
    """Retain only fixed stage/outcome and valid numeric samples."""
    samples: dict[tuple[str, str], list[float]] = defaultdict(list)
    rejected = 0
    for line in lines:
        message = line.strip()
        if not message:
            continue
        if message.startswith("{"):
            try:
                payload = json.loads(message)
                message = payload.get("message") if isinstance(payload, dict) else None
            except (ValueError, TypeError):
                message = None
        match = EVENT.search(message) if isinstance(message, str) else None
        if not match:
            rejected += 1
            continue
        stage, outcome, raw = match.groups()
        value = float(raw)
        if stage not in STAGES or outcome not in OUTCOMES or not math.isfinite(value):
            rejected += 1
            continue
        samples[(stage, outcome)].append(value)
    rows = []
    for (stage, outcome), values in sorted(samples.items()):
        values.sort()
        row = {"stage": stage, "outcome": outcome, "n": len(values)}
        for label, pct in (("p50", 50.0), ("p95", 95.0)):
            row[label + "_ms"] = (round(_percentile(values, pct), 3)
                                   if len(values) >= PERCENTILE_MIN_SAMPLES[label] else None)
        rows.append(row)
    return {"accepted_samples": sum(len(v) for v in samples.values()), "rejected_lines": rejected,
            "stages": rows, "measurement_scope": "supplied_log_samples_only",
            "live_baseline_certified": False, "optimization_authorized": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with args.input.open(encoding="utf-8") as f:
        report = summarize(f)
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output is not None:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
