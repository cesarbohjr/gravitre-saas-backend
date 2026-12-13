"""D04: reproducible calculations from the planning evidence packet.

Each calculation carries its formula, its exact inputs, and where every input
came from: a packet estimate (with record count) or a contract field. Anyone
can recompute it from those inputs, and ``verify`` does exactly that.

These are arithmetic consequences of the evidence read, not forecasts. When an
input is missing, the calculation is left out; nothing is defaulted or guessed.
"""
from __future__ import annotations

from typing import Any

_OPS = {
    "multiply": lambda a, b: a * b,
    "divide": lambda a, b: a / b if b else None,
    "subtract": lambda a, b: a - b,
}


def _estimate(packet: dict[str, Any], prefix: str) -> dict[str, Any] | None:
    for est in packet.get("estimates") or []:
        if str(est.get("claim") or "").startswith(prefix) and isinstance(est.get("value"), (int, float)):
            return est
    return None


def _calc(name: str, op: str, a: tuple[str, float, str], b: tuple[str, float, str], *,
          unit: str | None, meaning: str, digits: int = 2) -> dict[str, Any] | None:
    result = _OPS[op](float(a[1]), float(b[1]))
    if result is None:
        return None
    return {
        "name": name,
        "formula": f"{a[0]} {dict(multiply='×', divide='÷', subtract='−')[op]} {b[0]}",
        "op": op,
        "inputs": [{"name": a[0], "value": a[1], "source": a[2]}, {"name": b[0], "value": b[1], "source": b[2]}],
        "result": round(result, digits),
        "digits": digits,
        "unit": unit,
        "meaning": meaning,
        "forecast": False,
    }


def calculations(packet: dict[str, Any] | None, contract: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(packet, dict) or packet.get("status") != "ok":
        return []
    share = _estimate(packet, "Share of decided records that counted")
    potential = _estimate(packet, "Value on records that would count")
    unit = contract.get("unit")
    out: list[dict[str, Any]] = []
    if share and potential:
        expected = _calc(
            "open_value_at_observed_rate", "multiply",
            ("open value", potential["value"], f"source evidence, {potential['basis'].get('records')} open records"),
            ("observed rate", share["value"], f"source evidence, {share['basis'].get('decided')} decided records"),
            unit=unit, meaning="What the open records would add if they convert at the rate seen so far.",
        )
        if expected:
            out.append(expected)
            gap = contract.get("gap")
            if isinstance(gap, (int, float)) and gap > 0:
                coverage = _calc(
                    "gap_covered_by_open_records", "divide",
                    ("open value at observed rate", expected["result"], "calculation open_value_at_observed_rate"),
                    ("gap to target", gap, "objective contract"),
                    unit="ratio", meaning="Share of the gap the open records would close at the observed rate.",
                    digits=3,
                )
                remaining = _calc(
                    "gap_left_for_the_plan", "subtract",
                    ("gap to target", gap, "objective contract"),
                    ("open value at observed rate", expected["result"], "calculation open_value_at_observed_rate"),
                    unit=unit, meaning="What the plan must add beyond the open records.",
                )
                out.extend(c for c in (coverage, remaining) if c)
    return out


def verify(calc: dict[str, Any]) -> bool:
    """Recompute from the recorded inputs; True when the recorded result is reproduced."""
    try:
        a, b = (float(i["value"]) for i in calc["inputs"])
        result = _OPS[calc["op"]](a, b)
    except (KeyError, TypeError, ValueError):
        return False
    return result is not None and round(result, int(calc.get("digits", 2))) == calc["result"]


def calculation_lines(calcs: list[dict[str, Any]]) -> list[str]:
    lines = []
    for c in calcs[:3]:
        inputs = ", ".join(f"{i['name']} {i['value']:,}" for i in c["inputs"])
        lines.append(f"Calculation: {c['formula']} = {c['result']:,} ({inputs}). {c['meaning']}")
    return lines
