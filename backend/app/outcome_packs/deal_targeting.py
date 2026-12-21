"""Deterministic target for an approval proposal, never authority to perform a write."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

# Stored on the analysis step at definition time. Do not reinterpret old installations.
RISK = "open_stage_risk_value_v1"
AGE = "open_update_age_value_v1"
TARGET_POLICIES = {"pipeline-progression": RISK, "stalled-deal-recovery": AGE}


def _number(value: Any) -> Decimal | None:
    if type(value) not in (str, int, float):
        return None
    literal = str(value)
    if not re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,16})?", literal):
        return None
    return Decimal(literal)


def _last_update(row: dict) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(row.get("updatedAt"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def choose_deal(policy: str, read: dict, *, now: datetime) -> dict | None:
    """Rank only a complete, comparable open set. An unknown contender could win.

    Risk is inverse stated stage win probability, never inferred from labels or age.
    Age orders by time since last update, not an assertion of a breached stage norm.
    Higher amount in one currency breaks ties, then lexical record ID.
    """
    coverage = read.get("coverage")
    records = read.get("results")
    source, catalog = read.get("record_read_source"), read.get("stage_catalog")
    if (policy not in (RISK, AGE) or not isinstance(records, list) or not records
            or read.get("invoke_action") != "hubspot.deals.search"
            or not isinstance(coverage, dict) or coverage.get("scope") != "provider_confirmed_open_stage"
            or coverage.get("complete") is not True or read.get("truncated") is not False
            or coverage.get("returned") != len(records)
            or not isinstance(source, dict) or not source.get("connector_id")
            or not isinstance(catalog, dict) or catalog.get("vendor") != "hubspot"
            or catalog.get("connector_id") != source["connector_id"] or not now.tzinfo):
        return None
    probabilities = read.get("stage_win_probability_by_deal")
    candidates: dict[str, tuple[Any, Decimal, str]] = {}
    currency = None
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get("properties"), dict):
            return None
        rid, props = row.get("id"), row["properties"]
        if not isinstance(rid, str) or not re.fullmatch(r"[0-9]{1,32}", rid) or rid in candidates:
            return None
        unit = props.get("deal_currency_code")
        amount = _number(props.get("amount"))
        if (not isinstance(unit, str) or not re.fullmatch("[A-Z]{3}", unit)
                or currency not in (None, unit) or amount is None or amount <= 0):
            return None
        currency = unit
        score: Any
        if policy == RISK:
            score = _number(probabilities.get(rid)) if isinstance(probabilities, dict) else None
            if score is None or score > 1:
                return None
        else:
            score = _last_update(row)
            if score is None or score > now:
                return None
        candidates[rid] = (score, -amount, rid)
    winner = min(candidates.values())[2]
    return next(row for row in records if row["id"] == winner)


def matches_proposal(answer: Any, target: dict) -> bool:
    """Never retarget a generated proposal or carry a different field into approval."""
    if not isinstance(answer, str):
        return False
    try:
        proposal = json.loads(answer)
    except (ValueError, RecursionError):
        return False
    if not isinstance(proposal, dict) or proposal.get("deal_id") != target["id"]:
        return False
    edits = proposal.get("properties")
    return (isinstance(edits, dict) and set(edits) == {"hs_next_step"}
            and isinstance(edits["hs_next_step"], str) and bool(edits["hs_next_step"].strip()))
