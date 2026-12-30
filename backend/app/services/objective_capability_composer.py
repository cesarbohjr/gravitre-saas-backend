"""Objective-first capability composition for Outcome Ownership.

This is deliberately resource-agnostic: the planner composes evidence and action
resources around an objective instead of treating connectors as the only tools.

The same module carries the whole objective loop the cognitive planner runs:
objective contract (canonical metric, definition, target, period), baseline
and gap from verified results, resources (Plays from any Outcome Pack) with
each capability resolved across alternative providers, feasibility (a target
is not a promise), the recommended plan, progress and replanning. Nothing is
keyed by department or objective type; metrics, Plays, capabilities and
recipes come from the Outcome Pack registry.
"""
from __future__ import annotations

import re
import math
import hashlib
import json
from copy import deepcopy
from collections import OrderedDict
from threading import Lock
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from postgrest.exceptions import APIError

from app.core.logging import get_logger
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.learning_strategy_keys import VERIFIED_PLAY_RESULT_SOURCE as VERIFIED_PLAY_RESULT_SOURCE

logger = get_logger(__name__)


RESOURCE_KINDS = frozenset(
    {"connector", "agent", "workflow", "play", "knowledge", "dataset", "internet"}
)


@dataclass(frozen=True)
class CapabilityResource:
    resource_id: str
    kind: str
    capabilities: frozenset[str]
    # Callers state connection explicitly; raw runtime descriptors without a
    # "connected" flag are treated as disconnected by the planner.
    connected: bool = True
    writable: bool = False
    verified: bool = False
    priority: int = 100


def compose_capability_resources(
    *,
    required_capabilities: set[str],
    resources: list[CapabilityResource],
    require_write: bool = False,
    write_capabilities: set[str] | None = None,
) -> dict[str, Any]:
    """Greedy capability cover over connected resources.

    ``write_capabilities`` names the capabilities that must be served by a
    writable resource (e.g. ``crm.update`` but not ``web.search``);
    ``require_write`` applies that to every capability.
    """
    required = {str(x).strip() for x in required_capabilities if str(x).strip()}
    needs_write = set(required) if require_write else {
        str(x).strip() for x in (write_capabilities or set()) if str(x).strip()
    } & required

    def servable(r: CapabilityResource) -> set[str]:
        caps = set(r.capabilities) & required
        return caps if r.writable else caps - needs_write

    eligible = [r for r in resources if r.kind in RESOURCE_KINDS and r.connected and servable(r)]
    eligible.sort(key=lambda r: (r.priority, r.kind, r.resource_id))

    selected: list[CapabilityResource] = []
    covered: set[str] = set()
    # Greedy set cover with stable priority tie-breaking. The output is an
    # execution candidate set, not a completion claim.
    while required - covered:
        remaining = required - covered
        candidates = [r for r in eligible if servable(r) & remaining and r not in selected]
        if not candidates:
            break
        candidates.sort(
            key=lambda r: (
                -len(servable(r) & remaining),
                r.priority,
                r.kind,
                r.resource_id,
            )
        )
        chosen = candidates[0]
        selected.append(chosen)
        covered |= servable(chosen)

    missing = sorted(required - covered)
    ready = not missing
    return {
        "selected": [
            {
                "resource_id": r.resource_id,
                "kind": r.kind,
                "capabilities": sorted(r.capabilities),
                "serves": sorted(servable(r)),
                "writable": r.writable,
                "verified": r.verified,
            }
            for r in selected
        ],
        "covered_capabilities": sorted(covered & required),
        "missing_capabilities": missing,
        "write_capabilities": sorted(needs_write),
        # "ready" = every capability has an eligible resource; it is a plan, not
        # an outcome. "complete" is kept as a deprecated alias for older readers.
        "ready": ready,
        "complete": ready,
        "verification_ready": ready and all(r.verified for r in selected),
    }


# =========================================================================== objective loop

PERIOD_RANGE = {"week": "7d", "month": "30d", "quarter": "90d", "year": "365d"}
PERIOD_DAYS = {"week": 7, "month": 30, "quarter": 90, "year": 365}
REPLAN_EVERY = timedelta(days=7)
_WINDOW_UNSET = object()

_PERIOD_PATTERNS = (
    (r"\b(per|a|each|every|this|next|in a)\s+week\b|\bweekly\b|/\s*w(ee)?k\b", "week"),
    (r"\b(per|a|each|every|this|next|in a)\s+month\b|\bmonthly\b|/\s*mo(nth)?\b|\bmo\b", "month"),
    (r"\b(per|a|each|every|this|next|in a)\s+quarter\b|\bquarterly\b|/\s*q(tr)?\b|\bq[1-4]\b", "quarter"),
    (r"\b(per|a|each|every|this|next|in a)\s+year\b|\byearly\b|\bannually\b|/\s*y(ea)?r\b", "year"),
)
_DECREASE_WORDS = ("reduce", "lower", "decrease", "cut", "shorten", "faster", "drop", "minimi", "less ")
_GOAL_VERBS = (
    "help me", "i want", "we want", "we need", "i need", "get us", "grow", "increase", "generate",
    "improve", "reduce", "lower", "boost", "hit", "reach", "achieve", "double", "book", "close",
    "retain", "win", "drive", "raise", "cut",
)
_TIME_UNITS = {"minute": 1.0, "min": 1.0, "hour": 60.0, "hr": 60.0, "day": 1440.0}
_TO_MINUTES = {"minutes": 1.0, "hours": 60.0, "days": 1440.0}
_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k|m|%|percent)?(?![\w])", re.I)


# The words just before a percentage that make it a level to reach.
_LEVEL_BEFORE = re.compile(r"\b(?:to|(?:to|of|be|is|keep|stay|stays) at least|reach|reaches|hit|above|at|below|under) $")
# "By at least 10%" and "by anywhere up to 10%" are still changes.
_CHANGE_BEFORE = re.compile(r"\bby (?:(?:anywhere|up|to|at|least|most|as|much|around|about|roughly|over|above|under|below) )*$")
# "From 80% to 95%", "from $40k to $50k": the first number is where it starts, not the target.
_STARTING_VALUE = re.compile(
    r"\bfrom\s+(?:(?:about|around|roughly|just|currently)\s+)?\$?\d[\d,]*(?:\.\d+)?\s*(?:k|m|%|percent)?(?:\s+[a-z]+){0,2}?\s+(?:up\s+|down\s+)?"
    r"(?=to\s+(?:(?:about|around|roughly|at\s+least|over|under)\s+)?\$?\d)")
# "By 5 to 10%" names no single number.
_CHANGE_RANGE = re.compile(r"\bby\s+\d+(?:\.\d+)?\s*(?:%|percent)?\s*(?:to|-|–)\s*\d+(?:\.\d+)?\s*(?:%|percent)")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- understand


_GEO_TERMS: dict[str, str] = {
    "canada": "Canada", "canadian": "Canada",
    "united states": "United States", "usa": "United States", "u.s.": "United States", "us-based": "United States",
    "american": "United States",
    "united kingdom": "United Kingdom", "uk": "United Kingdom", "british": "United Kingdom",
    "australia": "Australia", "australian": "Australia", "new zealand": "New Zealand",
    "germany": "Germany", "german": "Germany", "france": "France", "french": "France",
    "ireland": "Ireland", "irish": "Ireland", "netherlands": "Netherlands", "dutch": "Netherlands",
    "europe": "Europe", "european": "Europe", "emea": "EMEA", "apac": "APAC",
    "north america": "North America", "north american": "North America",
    "latin america": "Latin America", "latam": "Latin America",
}
_GEO_RE = re.compile(
    r"\b(" + "|".join(sorted((re.escape(k) for k in _GEO_TERMS), key=len, reverse=True)) + r")(?![\w])",
    re.I,
)
_US_TOKEN_RE = re.compile(r"(?<![\w.])US(?![\w.])")
_SIZE_NOUN = r"(?:employees?|staff|people|persons?|headcount|ftes?|seats?)"
_EMP_RANGE_RE = re.compile(r"(\d{1,6})\s*(?:-|–|—|to)\s*(\d{1,6})\s*" + _SIZE_NOUN, re.I)
_EMP_MIN_RE = re.compile(r"(?:over|more than|at least|above|minimum of)\s+(\d{1,6})\s*" + _SIZE_NOUN + r"|(\d{1,6})\s*\+\s*" + _SIZE_NOUN, re.I)
_EMP_MAX_RE = re.compile(r"(?:under|fewer than|less than|below|up to|at most)\s+(\d{1,6})\s*" + _SIZE_NOUN, re.I)
_GENERIC_SEGMENT = frozenset(
    {"companies", "company", "businesses", "business", "firms", "accounts", "organizations", "organisations",
     "orgs", "leads", "prospects", "customers", "ones", "them", "those", "people", "contacts", "a", "an", "the",
     "and", "or"}
)
_SEGMENT_STOP = r"(?:with|in|that|who|having|from|based|of|and|only|instead|please|per|each|every|$)"
_SEGMENT_AFTER_GEO_RE = re.compile(
    r"(?:" + "|".join(sorted((re.escape(k) for k in _GEO_TERMS), key=len, reverse=True)) + r")\s+"
    r"([A-Za-z][\w&/-]*(?:\s+[A-Za-z][\w&/-]*){0,2}?)\s*(?=\b" + _SEGMENT_STOP + r"\b|[,.;!?]|$)",
    re.I,
)
_SEGMENT_LEAD_RE = re.compile(
    r"(?:make (?:that|it)|only|target|focus on|just|switch to|change (?:it|that) to)\s+(?:to\s+)?"
    r"([A-Za-z][\w&/-]*(?:\s+[A-Za-z][\w&/-]*){0,2}?)\s*(?=\b" + _SEGMENT_STOP + r"\b|[,.;!?]|$)",
    re.I,
)


def _constraint_spans(text: str) -> list[tuple[int, int]]:
    return [m.span() for r in (_EMP_RANGE_RE, _EMP_MIN_RE, _EMP_MAX_RE) for m in r.finditer(text)]


def extract_constraints(text: str) -> dict[str, Any]:
    """Audience constraints stated in plain language: geography, segment and company size.

    Deterministic and vendor-neutral. The result is merged into the objective
    contract so a correction changes only the constraints it names.
    """
    raw = str(text or "")
    out: dict[str, Any] = {}
    geos = []
    for m in _GEO_RE.finditer(raw):
        if m.group(1).lower() == "us" or (m.group(1).lower() == "uk" and not m.group(1).isupper()):
            continue
        geo = _GEO_TERMS[m.group(1).lower()]
        if geo not in geos:
            geos.append(geo)
    # "US" only as an uppercase token, so the pronoun in "help us" is never a country.
    if _US_TOKEN_RE.search(raw) and "United States" not in geos:
        geos.append("United States")
    if geos:
        out["geography"] = geos
    employees: dict[str, int] = {}
    m = _EMP_RANGE_RE.search(raw)
    if m:
        lo, hi = sorted((int(m.group(1)), int(m.group(2))))
        employees = {"min": lo, "max": hi}
    else:
        m = _EMP_MIN_RE.search(raw)
        if m:
            employees["min"] = int(m.group(1) or m.group(2))
        m = _EMP_MAX_RE.search(raw)
        if m:
            employees["max"] = int(m.group(1))
    if employees:
        out["employees"] = employees
    segment = None
    for pattern in (_SEGMENT_AFTER_GEO_RE, _SEGMENT_LEAD_RE):
        for m in pattern.finditer(raw):
            words = [
                w for w in m.group(1).split()
                if len(w) > 1 and w.lower() not in _GENERIC_SEGMENT and not _GEO_RE.fullmatch(w) and w != "US"
            ]
            if words and not any(w.isdigit() for w in words):
                segment = " ".join(words)
                break
        if segment:
            break
    if segment:
        out["segment"] = segment
    return out


def describe_constraints(constraints: dict[str, Any] | None) -> str:
    """'Canadian MSPs with 20–100 employees' style phrase, or '' when there are none."""
    c = constraints or {}
    parts: list[str] = []
    if c.get("segment"):
        parts.append(str(c["segment"]))
    else:
        parts.append("companies")
    if c.get("geography"):
        parts.append("in " + " or ".join(c["geography"]))
    emp = c.get("employees") or {}
    if emp.get("min") is not None and emp.get("max") is not None:
        parts.append(f"with {emp['min']}–{emp['max']} employees")
    elif emp.get("min") is not None:
        parts.append(f"with at least {emp['min']} employees")
    elif emp.get("max") is not None:
        parts.append(f"with up to {emp['max']} employees")
    return " ".join(parts) if (c.get("segment") or c.get("geography") or emp) else ""


def parse_objective(text: str) -> dict[str, Any]:
    """Extract target, period, direction and candidate canonical metrics from plain language."""
    from app.outcome_packs.registry import match_metrics, metric_definition

    raw = str(text or "").strip()
    lowered = raw.lower()
    target_value: float | None = None
    relative = False
    levelled = False
    time_unit = None
    stated_currency = None
    target_text = lowered
    for start, end in sorted(_constraint_spans(lowered), reverse=True):
        target_text = target_text[:start] + " " * (end - start) + target_text[end:]
    match = None if _CHANGE_RANGE.search(target_text) else _NUMBER.search(target_text)
    start = _STARTING_VALUE.search(target_text)
    if match and start and start.start() < match.start() < start.end() and not re.match(r"from (?:19|20)\d\d to (?:19|20)\d\d\b", target_text[start.start():]):
        match = _NUMBER.search(target_text, start.end())
    if match:
        number = float(match.group(1).replace(",", ""))
        suffix = (match.group(2) or "").lower()
        if suffix == "k":
            number *= 1_000
        elif suffix == "m":
            number *= 1_000_000
        relative = suffix in {"%", "percent"}
        lead = re.sub(r"\s+", " ", target_text[:match.start()])
        levelled = relative and bool(_LEVEL_BEFORE.search(lead)) and not _CHANGE_BEFORE.search(lead)
        target_value = number
        # Only an explicit, uppercase currency code immediately next to the
        # numeric target can establish the denomination. A dollar sign alone cannot.
        before_code = re.search(r"\b([A-Z]{3})\s*\$?\s*$", raw[:match.start()])
        after_code = re.match(r"\s+([A-Z]{3})\b", raw[match.end():])
        if not relative and (before_code or after_code) and not (before_code and after_code and before_code[1] != after_code[1]):
            stated_currency = (before_code or after_code)[1]
        after = target_text[match.end():match.end() + 12].strip()
        time_unit = next((u for u in _TIME_UNITS if after.startswith(u)), None)
    period = next((p for pattern, p in _PERIOD_PATTERNS if re.search(pattern, lowered)), None)
    direction_hint = "decrease" if any(w in lowered for w in _DECREASE_WORDS) else None

    ranked = match_metrics(raw, limit=4)
    if match and relative:
        # Rank what the user wants to change by the stated percentage before
        # considering metrics mentioned as follow-up analysis or actions.
        target_clause = re.split(r"[.!?;]\s+", target_text[:match.start()])[-1]
        target_metrics = match_metrics(target_clause, limit=4)
        if target_metrics:
            target_keys = {key for key, _ in target_metrics}
            ranked = (target_metrics + [item for item in ranked if item[0] not in target_keys])[:4]

    candidates = []
    for key, score in ranked:
        definition = metric_definition(key) or {}
        candidates.append({"metricKey": key, "label": definition.get("label") or key, "score": round(score, 3)})
    return {
        "statement": raw,
        "target": target_value,
        "relative": relative,
        "levelled": levelled,
        "period": period,
        "directionHint": direction_hint,
        "timeUnit": time_unit,
        "currency": stated_currency,
        "candidates": candidates,
        "constraints": extract_constraints(raw),
    }


def looks_like_objective(text: str) -> bool:
    """A business objective names an outcome metric and an ambition, not a lookup."""
    lowered = f" {str(text or '').lower()} "
    if "?" in lowered and not any(v in lowered for v in ("help me", "can you help", "how do i", "how can we")):
        return False
    if not any(v in lowered for v in _GOAL_VERBS):
        return False
    parsed = parse_objective(text)
    if not parsed["candidates"]:
        return False
    top = parsed["candidates"][0]
    return bool(parsed["target"] is not None or parsed["period"] or top["score"] >= 1.5)


# --------------------------------------------------------------------------- contract


def _definition_for(client: Any, org_id: str, metric_key: str) -> dict[str, Any]:
    from app.outcome_packs.registry import metric_definition
    from app.services.cognitive_metrics import get_org_metric_semantics

    definition = dict(metric_definition(metric_key) or {})
    try:
        semantics = get_org_metric_semantics(client, org_id, metric_key) if client is not None else {}
    except Exception:  # noqa: BLE001
        semantics = {}
    definition["orgSemantics"] = semantics or {}
    return definition


def _baseline(client: Any, org_id: str, metric_key: str, period: str | None, *,
              environment_name: str | None = None, constraints: dict[str, Any] | None = None) -> dict[str, Any]:
    from app.services.business_metrics_service import _finite_measurement, compute_business_metrics

    range_key = PERIOD_RANGE.get(period or "month", "30d")
    from app.services.objective_execution_scope import active_environment_id

    workspace_id = None
    try:
        if constraints:
            # The metric ledger measures the whole workspace, not an ICP slice.
            row = {"value": None, "status": "scope_not_verified",
                   "reason": "No verified audience-specific measurement is available."}
        else:
            scope = {}
            if environment_name is not None:
                workspace_id = active_environment_id(client, org_id, environment_name)
                if not workspace_id:
                    raise ValueError("Objective workspace unavailable")
                scope = {"environment_id": workspace_id, "environment_name": environment_name}
            row = compute_business_metrics(client, org_id, range_key=range_key, metric_keys=[metric_key], **scope)["metrics"][0]
            if workspace_id and active_environment_id(client, org_id, environment_name) != workspace_id:
                raise ValueError("Objective workspace changed during the baseline read")
    except Exception as exc:  # noqa: BLE001
        logger.debug("objective_baseline_failed org_id=%s metric=%s err=%s", org_id, metric_key, exc)
        row = {"value": None, "status": "insufficient_data", "reason": "The workspace baseline could not be read."}
    from app.services.objective_baseline import baseline_basis

    if row.get("status") == "verified" and not _finite_measurement(row.get("value")):
        row = {**row, "value": None, "status": "insufficient_data", "reason": "The verified baseline is not finite."}
    baseline = {
        "value": row.get("value") if row.get("status") == "verified" else None,
        "status": row.get("status"),
        "reason": row.get("reason"),
        "range": range_key,
        **({"currency": row.get("currency")} if row.get("unit") == "currency" else {}),
        "verifiedResultCount": row.get("verifiedResultCount", 0),
        **({"environmentId": workspace_id} if workspace_id else {}),
        **({"currency": row.get("currency")} if row.get("unit") == "currency" else {}),
    }
    # What the objective is measured against; progress is reported on the same basis.
    return {**baseline, "basis": baseline_basis(baseline)}


def _supporting_metrics(metric_key: str) -> list[str]:
    """Funnel metrics the same Plays move, so progress is visible before the primary metric moves."""
    from app.outcome_packs.registry import metric_definition, plays_for_metric

    seen: list[str] = []
    for _, play in plays_for_metric(metric_key):
        for key in play.kpi_keys:
            definition = metric_definition(key) or {}
            if key != metric_key and key not in seen and definition.get("verification_recipe"):
                seen.append(key)
    return seen[:6]


def build_objective_contract(
    client: Any,
    org_id: str,
    statement: str,
    *,
    metric_key: str | None = None,
    target: float | None = None,
    period: str | None = None,
    constraints: dict[str, Any] | None = None,
    environment_name: str | None = None,
    target_window: Any = _WINDOW_UNSET,
    target_currency: str | None = None,
) -> dict[str, Any]:
    from app.services.objective_target_window import explicit_calendar_window

    parsed = parse_objective(statement)
    key = (metric_key or (parsed["candidates"][0]["metricKey"] if parsed["candidates"] else "")).strip().lower()
    if not key:
        return {
            "statement": parsed["statement"],
            "status": "needs_metric",
            "candidates": [],
            "question": (
                "Which business result should move? For example qualified leads, meetings booked, "
                "pipeline, organic clicks, ticket resolution time or retained customers."
            ),
        }
    definition = _definition_for(client, org_id, key)
    window = explicit_calendar_window(parsed["statement"], _now()) if target_window is _WINDOW_UNSET else target_window
    period = period or (window or {}).get("period") or parsed["period"] or "month"
    if window and window.get("period") != period:
        window = None
    from app.outcome_packs.registry import get_recipe
    recipe_key = definition.get("verification_recipe")
    registered_recipe = get_recipe(str(recipe_key)) if recipe_key else None
    recipe = registered_recipe[1] if registered_recipe else None
    target_value = target if target is not None else parsed["target"]
    direction = str(definition.get("direction") or "increase")
    audience = constraints if constraints is not None else parsed["constraints"]
    baseline = _baseline(client, org_id, key, period, environment_name=environment_name, constraints=audience)
    unit = str(definition.get("unit") or "count")
    if parsed["levelled"] and unit == "percent" and (parsed["directionHint"] == "decrease") == (direction == "decrease"):
        # "Raise SLA compliance to 95%" names the level to reach, not a 95% change. When the words and
        # the metric point opposite ways ("reduce breaches to 5%"), the level isn't the metric's own.
        parsed = {**parsed, "relative": False}
    if target_value is not None and parsed.get("timeUnit") and unit in _TO_MINUTES and target is None:
        # "4 hours" against a metric kept in minutes (or days) is converted, never misread.
        target_value = target_value * _TIME_UNITS[parsed["timeUnit"]] / _TO_MINUTES[unit]
    if target_value is not None and parsed["relative"]:
        if isinstance(baseline["value"], (int, float)):
            factor = target_value / 100.0
            absolute = baseline["value"] * (1 - factor if direction == "decrease" else 1 + factor)
        else:
            absolute = None  # a % change needs a verified baseline before it becomes a number
    else:
        absolute = target_value
    from app.outcome_packs.monetary import currency_code
    baseline_currency = currency_code(baseline.get("currency"))
    explicit_currency = currency_code(target_currency or parsed.get("currency"))
    target_currency = (explicit_currency or (baseline_currency if parsed["relative"] else None)) if unit == "currency" else None
    if unit == "currency" and parsed["relative"] and (not target_currency or target_currency != baseline_currency):
        absolute = None
    gap = None
    if (unit != "currency" or (target_currency is not None and target_currency == baseline_currency)) and isinstance(absolute, (int, float)) and isinstance(baseline["value"], (int, float)):
        gap = (baseline["value"] - absolute) if direction == "decrease" else (absolute - baseline["value"])
        gap = max(gap, 0.0)
    definition_text = definition.get("definition_prompt") or definition.get("description") or definition.get("label")
    org_override = bool((definition.get("orgSemantics") or {}).get("qualifying_values"))
    return {
        "statement": parsed["statement"],
        "status": "proposed",
        "metricKey": key,
        "metricLabel": definition.get("label") or key,
        "unit": definition.get("unit") or "count",
        "direction": direction,
        "definition": definition_text,
        "definitionSource": "org" if org_override else "platform",
        "definitionConfirmed": org_override,
        "sourceSystem": definition.get("source_system"),
        "sourceRecordType": definition.get("source_record_type"),
        "verificationRecipe": definition.get("verification_recipe"),
        "target": {
            "value": absolute,
            "requested": target_value,
            "relative": parsed["relative"],
            "period": period,
            **({"window": window} if window else {}),
            **({"currency": target_currency} if target_currency else {}),
            "numericStatus": "specified" if absolute is not None else
                ("needs_verified_baseline" if parsed["relative"] else "not_established"),
        },
        "baseline": baseline,
        **({"measurement": {
            "method": "registered_verification_recipe",
            "recipe": recipe.key,
            "sourceSystem": recipe.source_system,
            "recordType": recipe.record_type,
        }} if recipe else {}),
        "gap": gap,
        "successMetrics": [key, *_supporting_metrics(key)],
        "alternatives": [c for c in parsed["candidates"] if c["metricKey"] != key],
        # Who the objective is about (ICP filters). Execution steps receive them
        # as parameters; they never change which metric or verification applies.
        "constraints": audience,
    }


# --------------------------------------------------------------------------- context + resources


def org_context(client: Any, org_id: str, *, environment_name: str = "production", settings: Any = None) -> dict[str, Any]:
    from app.capabilities.registry import connected_vendors
    from app.services.capability_availability import load_blocks, web_research_available

    try:
        connected = sorted(connected_vendors(client, org_id, environment_name))
    except Exception:  # noqa: BLE001
        connected = []
    blocks = load_blocks(client, org_id)
    installs: dict[str, dict[str, Any]] = {}
    try:
        rows = (
            client.table("play_installations")
            .select("id, play_key, operating_mode, status")
            .eq("org_id", org_id)
            .eq("environment_name", environment_name)
            .limit(500)
            .execute()
            .data
            or []
        )
        installs = {str(r.get("play_key")): r for r in rows if r.get("play_key")}
    except Exception:  # noqa: BLE001
        installs = {}
    tier = None
    if settings is not None:
        try:
            from app.middleware.entitlements import resolve_entitlements

            tier = resolve_entitlements(settings, org_id).get("tier")
        except Exception:  # noqa: BLE001
            tier = None
    return {
        "connected": connected,
        "blocks": blocks,
        "playInstallations": installs,
        "webResearch": web_research_available(settings),
        "plan": tier,
    }


def _readable_vendor(vendor: str) -> str:
    names = {
        "pdl": "People Data Labs", "gravitre": "web research", "hubspot": "HubSpot", "linkedin": "LinkedIn",
        "google_search_console": "Google Search Console", "google_analytics": "Google Analytics",
        "quickbooks": "QuickBooks", "zendesk": "Zendesk", "freshservice": "Freshservice", "netsuite": "NetSuite",
        "salesforce": "Salesforce", "pagerduty": "PagerDuty", "connectwise": "ConnectWise",
    }
    return names.get(vendor, vendor.replace("_", " ").title())


def _join_names(vendors: list[str]) -> str:
    names = [_readable_vendor(v) for v in vendors]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def _group_resolution(
    group: list[str],
    *,
    context: dict[str, Any],
) -> dict[str, Any]:
    """Resolve one OR group of capabilities to the best available provider.

    Every provider the capability supports is evaluated on the readiness ladder
    (supported, connected, authorized, entitled, healthy, executable). Only an
    executable provider is selected; better-ranked providers that are supported
    but not connected become optional improvements the plan can mention, and
    connected providers refused by plan, auth or health stay visible as skipped
    so the plan can say why they were not used.
    """
    from app.capability_ontology.registry import get_capability
    from app.services.capability_availability import provider_states

    skipped: list[dict[str, Any]] = []
    connect_options: list[str] = []
    providers: list[dict[str, Any]] = []
    for capability_id in group:
        definition = get_capability(capability_id)
        if definition is None:
            continue
        states = provider_states(
            capability_id,
            connected=context["connected"],
            blocks=context["blocks"],
            web_research=bool(context.get("webResearch")),
        )
        providers.extend({**p, "capability": capability_id} for p in states)
        skipped.extend(
            {"vendor": p["vendor"], "action": p["action"], "state": p["blockedState"], "reason": p["reason"], "capability": capability_id}
            for p in states
            if p["supported"] and p["connected"] and not p["executable"] and p["blockedState"]
        )
        executable = [p for p in states if p["executable"] and not p["builtin"]]
        improvements: list[str] = []
        for p in states:
            if executable and p is executable[0]:
                break
            if p["supported"] and not p["builtin"] and p["state"] == "not_connected" and p["vendor"] not in improvements:
                improvements.append(p["vendor"])
        if executable:
            chosen = executable[0]
            return {
                "group": list(group),
                "status": "ready",
                "capability": capability_id,
                "vendor": chosen["vendor"],
                "action": chosen["action"],
                "alternatives": [p["vendor"] for p in executable[1:]],
                "skipped": skipped,
                "improvements": improvements,
                "providers": providers,
                "writable": definition.kind == "write",
            }
        connect_options.extend(
            p["vendor"] for p in states if p["supported"] and not p["builtin"] and p["vendor"] not in connect_options
        )
    for capability_id in group:
        research = next(
            (p for p in providers if p["capability"] == capability_id and p["builtin"] and p["executable"]), None
        )
        if research is not None:
            return {
                "group": list(group),
                "status": "research",
                "capability": capability_id,
                "vendor": "gravitre",
                "action": research["action"],
                "alternatives": [],
                "skipped": skipped,
                "improvements": [v for v in connect_options if v not in {s["vendor"] for s in skipped}][:6],
                "providers": providers,
                "writable": False,
            }
    return {
        "group": list(group),
        "status": "blocked" if skipped else "missing",
        "capability": group[0] if group else None,
        "vendor": None,
        "action": None,
        "alternatives": [],
        "skipped": skipped,
        "improvements": [],
        "providers": providers,
        "connectOptions": connect_options[:6],
        "writable": False,
    }


def _resolve_source_bound_groups(play: Any, groups: list[dict[str, Any]], *,
                                 context: dict[str, Any]) -> list[dict[str, Any]]:
    """Plan same-source record reads and writes on a jointly usable provider.

    The dependency is the existing workflow binding, not a connector or Play
    allowlist. The runtime still pins the exact connection and its gate seal.
    """
    from app.capability_ontology.registry import get_capability

    configs = {step.get("id"): step.get("config") or {} for step in play.workflow_steps
               if isinstance(step, dict)}
    group_indices = {cap: i for i, group in enumerate(groups) for cap in group["group"]}
    components: list[set[int]] = []
    for config in configs.values():
        if not isinstance(config, dict):
            continue
        sources = config.get("param_sources")
        source = sources.get("connector_id") if isinstance(sources, dict) else None
        if not isinstance(source, dict) or source.get("path") != ["record_read_source", "connector_id"]:
            continue
        read = configs.get(source.get("from_step"))
        if not isinstance(read, dict):
            continue
        ri = group_indices.get(read.get("capability_id"))
        wi = group_indices.get(config.get("capability_id"))
        if ri is None or wi is None or ri == wi:
            continue
        connected_component = {ri, wi}
        for existing in components[:]:
            if existing & connected_component:
                connected_component.update(existing)
                components.remove(existing)
        components.append(connected_component)

    for component in components:
        indices = sorted(component)
        # Binding order defines the preference. Resolve each complete OR group
        # using the existing availability ladder; match only connected systems.
        vendors = list(dict.fromkeys(binding.vendor
                     for i in indices for cap in groups[i]["group"]
                     for definition in [get_capability(cap)] if definition is not None
                     for binding in definition.bindings if binding.vendor in context["connected"]))
        qualified = []
        for vendor in vendors:
            scoped = {**context, "connected": [vendor], "webResearch": False}
            resolutions = [_group_resolution(groups[i]["group"], context=scoped) for i in indices]
            if all(r["status"] == "ready" and r["vendor"] == vendor for r in resolutions):
                qualified.append((vendor, resolutions))
        if not qualified:
            # Existing missing/blocked states already explain their provider
            # constraints. Individually ready groups, however, must never
            # present an executable plan when their provider sets are disjoint.
            if all(groups[i]["status"] == "ready" for i in indices):
                first = indices[0]
                groups[first] = {**groups[first], "status": "blocked", "vendor": None, "action": None,
                                 "alternatives": [], "improvements": [], "writable": False,
                                 "bindingConstraint": "same_source_provider_unavailable"}
            continue
        chosen, resolutions = qualified[0]
        improvements = [v for v in groups[indices[0]]["improvements"]
                        if all(v in groups[i]["improvements"] for i in indices)]
        for i, resolution in zip(indices, resolutions):
            groups[i] = {**groups[i], "status": "ready", "capability": resolution["capability"],
                         "vendor": chosen, "action": resolution["action"], "writable": resolution["writable"],
                         "alternatives": [v for v, _ in qualified[1:]], "improvements": improvements}
    return groups


def _approvals_for(play: Any) -> list[dict[str, Any]]:
    out = []
    for item in play.write_actions:
        cap = str(item.get("capability") or item.get("action") or "")
        approval = str(item.get("approval") or "policy")
        out.append({"capability": cap, "approval": "always" if approval == "always" else "policy"})
    for step in play.workflow_steps:
        if str(step.get("type") or "") == "approval":
            out.append({"capability": str(step.get("id")), "approval": "always"})
    return out


def _primary_measurement(contract: dict, play: Any, actions: dict, vendors: dict) -> str | None:
    """Check a proposed primary write against the same registry used for receipt readback.

    Connection readiness and declared KPI relevance don't establish a measurable effect.
    Account, record, reviewer, receipt generation and later observation remain runtime gates.
    """
    from app.capability_ontology.registry import get_capability
    from app.connectors.sdk.registry import get_public_partner_action
    from app.outcome_packs.registry import get_recipe, metric_definition
    from app.services.approved_measurement_source import record_id_fields

    metric = contract.get("metricKey")
    if not play or metric not in play.kpi_keys or not play.write_actions:
        return None
    definition = metric_definition(metric) or {}
    recipe_key = definition.get("verification_recipe")
    if not recipe_key and not contract.get("verificationRecipe"):
        return None  # No registered per-record primary contract (e.g. aggregate ratios).
    registered = get_recipe(recipe_key)
    if not registered or len(play.write_actions) != 1:
        return "advisory"
    recipe = registered[1]
    if (contract.get("verificationRecipe") != recipe.key or contract.get("sourceSystem") != recipe.source_system
            or contract.get("sourceRecordType") != recipe.record_type):
        return "advisory"

    write = play.write_actions[0]
    cap = write.get("capability")
    action = actions.get(cap) if cap else write.get("action")
    if not isinstance(action, str) or not action:
        return "advisory"
    provider = action.partition(".")[0]
    if (not cap and provider == "manual" and write.get("approval") == "attested"
            and action in recipe.match_actions):
        return None  # Member attestation, no governed connector write proposed.
    capability = get_capability(cap) if cap else None
    if cap and (not capability or capability.kind != "write" or vendors.get(cap) != provider
                or not any(b.action_key == action and b.vendor == provider for b in capability.bindings)):
        return "advisory"
    matches = [item for item in recipe.contributions if item.metric_key == metric]
    if len(matches) != 1:
        return "advisory"
    allowed = matches[0].effective_date_actions or recipe.match_actions
    if provider != recipe.source_system:
        # A registered SDK equivalent can still target the KPI under its own
        # approval gate. It has no measurement claim on the original source.
        partner = get_public_partner_action(action)
        if (capability and partner and partner.kind == "write" and partner.requires_approval
                and not partner.destructive and write.get("approval") == "always"
                and any(b.vendor == recipe.source_system and b.action_key in recipe.match_actions
                        and b.action_key in allowed for b in capability.bindings)):
            return "supporting"
        return "advisory"
    if action not in recipe.match_actions or action not in allowed or not record_id_fields(action):
        return "advisory"
    return "receipt_required"


def _targets_primary(contract: dict, play: Any, role: str | None, vendors: dict) -> bool:
    """Preserve cross-system planning intent, never use it to authorize a write.

    A renewal task in a CRM can target Stripe retention. A write on the
    measurement system itself must match the recipe to target its record.
    """
    if not play or contract.get("metricKey") not in play.kpi_keys:
        return False
    if role != "advisory":
        return True
    if len(play.write_actions) != 1:
        return False
    vendor = vendors.get(play.write_actions[0].get("capability"))
    return bool(vendor and contract.get("sourceSystem") and vendor != contract["sourceSystem"])


def measurement_steps(steps: list[dict], contract: dict) -> list[dict]:
    """Project legacy revisions without rewriting stored plans or changing claim digests."""
    from app.outcome_packs.registry import play_asset

    result = []
    for step in steps:
        play = play_asset(step.get("playKey"))
        vendors = safe_normalize_stored_dict(step, key="capabilityVendors")
        role = _primary_measurement(contract, play, safe_normalize_stored_dict(step, key="capabilityActions"), vendors)
        saved = step.get("measurementEligibility")
        if saved is not None and (saved == "advisory" or role != saved):
            role = "advisory"  # A later catalog change cannot silently authorize a saved refusal.
        if role:
            step = {**step, "measurementEligibility": role}
            if role != "receipt_required":
                step.update(measurement=[])
            if role == "advisory" and not _targets_primary(contract, play, role, vendors):
                step.update(movesPrimary=False)
        result.append(step)
    return result


def discover_resources(
    client: Any,
    org_id: str,
    contract: dict[str, Any],
    *,
    context: dict[str, Any],
) -> list[dict[str, Any]]:
    """Every Play that can move the objective's metrics, resolved against this org."""
    from app.outcome_packs.registry import get_recipe, metric_definition, plays_for_metric

    primary = str(contract.get("metricKey") or "")
    metrics = list(contract.get("successMetrics") or [primary])
    seen: set[str] = set()
    resources: list[dict[str, Any]] = []
    for metric in metrics:
        for pack, play in plays_for_metric(metric):
            if play.key in seen:
                continue
            seen.add(play.key)
            groups = [_group_resolution(list(g), context=context) for g in play.capability_groups]
            groups = _resolve_source_bound_groups(play, groups, context=context)
            connector_groups = []
            for group in play.required_connector_groups:
                hit = next((v for v in group if v in context["connected"]), None)
                connector_groups.append({"anyOf": list(group), "connected": hit})
            statuses = {g["status"] for g in groups}
            connectors_ok = all(c["connected"] for c in connector_groups)
            if not connectors_ok or statuses & {"blocked", "missing"}:
                status = "blocked"
            elif "research" in statuses:
                status = "degraded"
            else:
                status = "ready"
            vendors = {g["capability"]: g["vendor"] for g in groups if g.get("vendor")}
            role = _primary_measurement(
                contract, play, {g["capability"]: g["action"] for g in groups if g.get("action")}, vendors,
            )
            recipes = []
            measure = []
            for key in play.kpi_keys:
                recipe_key = (metric_definition(key) or {}).get("verification_recipe")
                found = get_recipe(recipe_key) if recipe_key else None
                if found and recipe_key not in recipes:
                    recipes.append(recipe_key)
                    _, recipe = found
                    measure.append(
                        {
                            "recipe": recipe.key,
                            "sourceSystem": recipe.source_system,
                            "afterHours": recipe.measure_after_hours,
                            "windowDays": recipe.measure_window_days,
                        }
                    )
            install = context["playInstallations"].get(play.key) or {}
            resources.append(
                {
                    "playKey": play.key,
                    "name": play.name,
                    "objective": play.objective or play.description,
                    "packId": pack.pack_id,
                    "department": pack.department,
                    "kpiKeys": list(play.kpi_keys),
                    "movesPrimary": _targets_primary(contract, play, role, vendors),
                    **({"measurementEligibility": role} if role else {}),
                    "status": status,
                    "capabilities": groups,
                    "connectorGroups": connector_groups,
                    "approvals": _approvals_for(play),
                    "measurement": [] if role in {"advisory", "supporting"} else measure,
                    "installation": {
                        "id": install.get("id"),
                        "operatingMode": install.get("operating_mode"),
                        "status": install.get("status"),
                    }
                    if install
                    else None,
                }
            )
    return resources


def compose(resources: list[dict[str, Any]], context: dict[str, Any]) -> dict[str, Any]:
    """Run the objective capability composer over this org's real resources."""
    from app.capability_ontology.registry import get_capability
    required: set[str] = set()
    write_caps: set[str] = set()
    for resource in resources:
        if resource["status"] == "blocked":
            continue
        for group in resource["capabilities"]:
            if group.get("capability"):
                required.add(group["capability"])
                definition = get_capability(group["capability"])
                if definition is not None and definition.kind == "write":
                    write_caps.add(group["capability"])
    return compose_capability_resources(
        required_capabilities=required,
        resources=capability_resources(context, required),
        write_capabilities=write_caps,
    )


def capability_resources(context: dict[str, Any], capabilities: set[str]) -> list[Any]:
    """Connected providers (and built-in web research) as composer resources."""
    from app.capability_ontology.registry import get_capability
    from app.services.capability_availability import _binds_web_research, ordered_alternatives
    by_vendor: dict[str, dict[str, set[str]]] = {}
    for capability_id in capabilities:
        definition = get_capability(capability_id)
        if definition is None:
            continue
        usable, _ = ordered_alternatives(capability_id, connected=context["connected"], blocks=context["blocks"])
        for vendor, _action in usable:
            entry = by_vendor.setdefault(vendor, {"caps": set(), "write": set()})
            entry["caps"].add(capability_id)
            if definition.kind == "write":
                entry["write"].add(capability_id)
    resources = [
        CapabilityResource(
            resource_id=f"connector:{vendor}",
            kind="connector",
            capabilities=frozenset(entry["caps"]),
            connected=True,
            writable=bool(entry["write"]),
            verified=True,
            priority=10,
        )
        for vendor, entry in sorted(by_vendor.items())
    ]
    if context.get("webResearch"):
        research = frozenset(c for c in capabilities if _binds_web_research(c))
        if research:
            resources.append(
                CapabilityResource(
                    resource_id="internet:gravitre-web-research",
                    kind="internet",
                    capabilities=research,
                    connected=True,
                    writable=False,
                    verified=False,
                    priority=90,
                )
            )
    return resources


# --------------------------------------------------------------------------- feasibility + plan


def assess_feasibility(contract: dict[str, Any], resources: list[dict[str, Any]], composition: dict[str, Any]) -> dict[str, Any]:
    direct = [r for r in resources if r["movesPrimary"] and r["status"] in {"ready", "degraded"}]
    supporting = [r for r in resources if not r["movesPrimary"] and r["status"] in {"ready", "degraded"}]
    blocked = [r for r in resources if r["status"] == "blocked"]
    constraints: list[dict[str, Any]] = []
    if not contract.get("definitionConfirmed"):
        constraints.append({"kind": "definition", "message": f"Confirm how a result counts: {contract.get('definition')}"})
    baseline = contract.get("baseline") or {}
    if baseline.get("value") is None:
        constraints.append(
            {
                "kind": "baseline_unknown",
                "message": "There is no verified baseline yet, so the gap to the target is unknown until results are measured.",
            }
        )
    for resource in blocked:
        for group in resource["capabilities"]:
            if group["status"] == "blocked":
                reasons = ", ".join(f"{_readable_vendor(s['vendor'])} ({s['state'].replace('_', ' ')})" for s in group["skipped"])
                if group.get("bindingConstraint") == "same_source_provider_unavailable":
                    reasons = "the source read and approved write need one jointly available connected system"
                constraints.append({"kind": "provider_unavailable", "play": resource["playKey"], "message": f"{resource['name']}: {reasons}."})
            elif group["status"] == "missing":
                options = _join_names(list(group.get("connectOptions") or [])) if group.get("connectOptions") else "a supported system"
                constraints.append(
                    {"kind": "connect", "play": resource["playKey"], "message": f"{resource['name']} needs {options} connected."}
                )
        for group in resource["connectorGroups"]:
            if not group["connected"]:
                constraints.append(
                    {"kind": "connect", "play": resource["playKey"], "message": f"{resource['name']} needs {_join_names(list(group['anyOf']))} connected."}
                )
    degraded = [r for r in resources if r["status"] == "degraded"]
    if degraded:
        constraints.append(
            {
                "kind": "degraded",
                "message": "Some research runs on public web results instead of a data provider, so lists need review before outreach.",
            }
        )
    lags = [m["afterHours"] for r in direct for m in r["measurement"]]
    if lags:
        constraints.append(
            {
                "kind": "measurement_lag",
                "message": f"Results count only after the source system confirms them, at least {min(lags)} hours after each action.",
            }
        )
    if direct:
        verdict = "achievable_plan"
    elif supporting:
        verdict = "partial"
    else:
        verdict = "blocked"
    return {
        "verdict": verdict,
        "targetIsNotAPromise": True,
        "explanation": (
            "The target is what the plan aims for, not a guarantee. Progress counts only results "
            "re-read from the source system, and the plan is re-checked as results come in."
        ),
        "directPlays": len(direct),
        "supportingPlays": len(supporting),
        "blockedPlays": len(blocked),
        "constraints": constraints,
        "composition": {
            "ready": composition.get("ready"),
            "missingCapabilities": composition.get("missing_capabilities", []),
            "selected": [s["resource_id"] for s in composition.get("selected", [])],
        },
    }


def strategy_evidence(org_id: str, metric_key: Any, play_keys: list[str], *, environment_name: str = "production",
                      environment_id: str | None = None, settings: Any = None,
                      decision_at: datetime | None = None) -> dict[str, dict[str, Any]]:
    """Verified-outcome record of each candidate Play on this metric, from the strategy ledger.

    Read-only and best-effort: an unreadable ledger yields no evidence, never a guess.
    """
    from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key

    keys = {pk: play_strategy_key(pk) for pk in play_keys if play_strategy_key(pk)}
    if not keys or not environment_id:
        return {}
    segment = objective_segment_key(metric_key)
    try:
        from app.core.async_bridge import run_coro_sync
        from app.services.strategy_performance_ledger import get_strategy_performance_ledger

        stats = run_coro_sync(
            get_strategy_performance_ledger(settings).rank_strategies(
                org_id, sorted(set(keys.values())), segment_key=segment, provenance=VERIFIED_PLAY_RESULT_SOURCE,
                environment=environment_name, environment_id=environment_id,
                **({"decision_at": decision_at} if decision_at is not None else {})),
            timeout=3,
        )
    except Exception:  # noqa: BLE001
        return {}
    by_key = {str(s.get("strategy_key") or ""): s for s in stats or [] if isinstance(s, dict)}
    # A missing candidate is an incomplete cohort, not a measured zero.
    if set(by_key) != set(keys.values()) or len(stats or []) != len(by_key):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for pk, key in keys.items():
        item = by_key[key]
        count, rate = item.get("decided_samples"), item.get("win_rate")
        if (type(count) is not int or count < 0 or item.get("evidence_unavailable")
                or (count == 0 and rate is not None)
                or (count > 0 and (type(rate) not in (int, float) or not math.isfinite(rate) or not 0 <= rate <= 1))):
            return {}
        out[pk] = {"strategyKey": key, "segment": segment, "decidedSamples": count, "winRate": rate}
        if item.get("learning_candidate_ids"):
            out[pk]["learningCandidateIds"] = item["learning_candidate_ids"]
    return out


def _evidence_rank(evidence: dict[str, Any] | None) -> float:
    """Ledger win rate once it clears the ledger's own evidence minimum; otherwise neutral."""
    from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB

    item = evidence or {}
    count, rate = item.get("decidedSamples"), item.get("winRate")
    if (type(count) is not int or count < MIN_SAMPLES_FOR_UCB
            or type(rate) not in (int, float) or not math.isfinite(rate) or not 0 <= rate <= 1):
        return 0.5
    return float(rate)


def strategy_comparison(plan: dict[str, Any]) -> dict[str, Any]:
    """Explain the actual proposed order, not a forecast or dispatch authorization."""
    from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB

    candidates = []
    for index, step in enumerate(plan.get("steps") or [], 1):
        evidence = step.get("strategyEvidence") or {}
        count, rate = evidence.get("decidedSamples"), evidence.get("winRate")
        valid = (type(count) is int and count >= 0 and type(rate) in (int, float)
                 and math.isfinite(rate) and 0 <= rate <= 1)
        qualified = valid and count >= MIN_SAMPLES_FOR_UCB and not evidence.get("stale")
        item = {
            "playKey": step["playKey"], "rank": index, "readiness": step.get("status"),
            "movesPrimary": bool(step.get("movesPrimary")),
            "requiresApproval": any(a.get("approval") == "always" for a in step.get("approvals") or []),
            "evidenceState": ("stale" if evidence.get("stale") else "qualified" if qualified
                              else "insufficient" if evidence else "unavailable"),
            "decidedSamples": count if type(count) is int and count >= 0 else None,
            "observedWinRate": float(rate) if qualified else None,
            **({"shortfallReview": step["shortfallReview"]} if isinstance(step.get("shortfallReview"), dict) else {}),
        }
        if qualified:
            # Wilson interval describes uncertainty in the historical proportion;
            # it does not estimate future goal attainment or causal lift.
            z = 1.96
            denominator = 1 + z*z/count
            center = (rate + z*z/(2*count))/denominator
            half = z*math.sqrt(rate*(1-rate)/count + z*z/(4*count*count))/denominator
            item["historicalInterval95"] = [max(0.0, center-half), min(1.0, center+half)]
        candidates.append(item)
    return {
        "policy": plan.get("strategyPolicy", "readiness_then_primary_metric_then_qualified_observed_rate_then_stable_key"),
        "candidates": candidates,
        "blockedAlternatives": [u["playKey"] for u in plan.get("unlocks") or []],
        "forecast": None,
        "decisionAuthority": "recommendation_only",
        **({"shortfallAdaptation": plan["shortfallAdaptation"]} if plan.get("shortfallAdaptation") else {}),
        "limitations": "Historical outcome proportions are not predictions, causal lift or authorization. Stale evidence may preserve prior order.",
    }


def recommend_plan(contract: dict[str, Any], resources: list[dict[str, Any]], *,
                   evidence: dict[str, dict[str, Any]] | None = None,
                   source_evidence: dict[str, Any] | None = None,
                   previous_steps: list[dict[str, Any]] | None = None,
                   without_result: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    """Strongest achievable plan: direct, ready Plays first; no evidence overrides readiness.

    ``without_result`` (results-driven replanning): Plays the previous revision ran whose
    measured actions earned no verified result. They are left out while another runnable
    Play remains, and listed as ``triedWithoutResult``; with no alternative the plan keeps
    them, so the caller sees an unchanged approach and records that instead.
    """
    order = {"ready": 0, "degraded": 1, "blocked": 2}
    scoped = bool(contract.get("metricKey") and evidence and any(
        isinstance(v, dict) and "segment" in v for v in evidence.values()))
    if scoped and not _complete_history(contract, resources, evidence):
        scoped, evidence = False, None
    include_evidence = evidence is not None
    evidence = evidence or {}
    packet = source_evidence or {}
    source = packet.get("source") or {}
    coverage = packet.get("coverage") or {}
    read = coverage.get("read")
    adequate = (
        packet.get("status") == "ok" and coverage.get("complete") is True and type(read) is int and read > 0
        and source.get("metricKey") == contract.get("metricKey")
        and source.get("recipe") and source.get("system")
        and bool(packet.get("verifiedFindings"))
    )

    def grounded(resource: dict[str, Any]) -> bool:
        return bool(adequate and contract["metricKey"] in resource.get("kpiKeys", []) and any(
            m.get("recipe") == source["recipe"] and m.get("sourceSystem") == source["system"]
            for m in resource.get("measurement") or []
        ))

    ranked = sorted(resources, key=lambda r: (
        # Keep the existing KPI relevance order, including advisory recommendations.
        order[r["status"]], 0 if r["movesPrimary"] or r.get("measurementEligibility") == "advisory" else 1,
        -_evidence_rank(evidence.get(r["playKey"])), not grounded(r), r["playKey"],
    ))
    tried = [r for r in ranked if r["playKey"] in without_result and r["status"] != "blocked"]
    if tried and any(r["status"] != "blocked" and r["playKey"] not in without_result for r in ranked):
        ranked = [r for r in ranked if r not in tried]
    else:
        tried = []
    steps = []
    unlocks = []
    for resource in ranked:
        vendors = {g["capability"]: g["vendor"] for g in resource["capabilities"] if g.get("vendor")}
        actions = {g["capability"]: g["action"] for g in resource["capabilities"] if g.get("action")}
        if resource["status"] == "blocked":
            unlocks.append({"playKey": resource["playKey"], "name": resource["name"]})
            continue
        steps.append(
            {
                "playKey": resource["playKey"],
                "name": resource["name"],
                "why": resource["objective"],
                "movesPrimary": resource["movesPrimary"],
                **({"measurementEligibility": resource["measurementEligibility"]}
                   if resource.get("measurementEligibility") else {}),
                "status": resource["status"],
                "capabilityVendors": vendors,
                "capabilityActions": actions,
                "approvals": resource["approvals"],
                "measurement": resource["measurement"],
                **({"strategyEvidence": evidence.get(resource["playKey"])} if resource["playKey"] in evidence else {}),
            }
        )
    candidate_ids = sorted({candidate_id for step in steps for candidate_id in
                            (step.get("strategyEvidence") or {}).get("learningCandidateIds", ())})
    result = {
        "steps": steps,
        "unlocks": unlocks,
        "capabilityLedger": capability_ledger(resources),
        "cadence": {"measure": "daily", "replanEveryDays": REPLAN_EVERY.days},
        "requiresApproval": any(a["approval"] == "always" for s in steps for a in s["approvals"]),
        **({"sourceGrounding": {
            "status": packet.get("status"), "metricKey": contract.get("metricKey"),
            "rankedPlayKeys": [r["playKey"] for r in ranked if r["status"] != "blocked" and grounded(r)],
            "completeSurvey": coverage.get("complete") is True,
        }} if source_evidence is not None else {}),
        **({"strategySelection": {"source": "strategy_performance_ledger", "evidenceUsed": any(
            _evidence_rank(evidence.get(s["playKey"])) != 0.5 for s in steps),
            **({"learningCandidateIds": candidate_ids} if candidate_ids else {})}} if include_evidence else {}),
        **({"triedWithoutResult": [{"playKey": r["playKey"], "name": r["name"]} for r in tried]} if tried else {}),
    }

    # Unscoped analytics can still inspect the raw rate ranking. Goal plans
    # admit only complete, metric-bound ledger reads, or the no-reuse control.
    if scoped or not include_evidence:
        result["strategyPolicy"] = "verified_play_wilson_retention_v1"
    result["strategyComparison"] = strategy_comparison(result)
    if scoped:
        _guard_strategy_order(result, previous_steps or [])
    return result


def _verified_reuse_qualification(environment_name: str, settings: Any, *, client: Any = None, org_id: str | None = None) -> bool:
    """Explicit synthetic or exact loopback staging scope; no production admission."""
    from app.services.objective_execution_scope import active_environment_id
    from app.services.objective_qualification_scope import allows_verified_reuse
    return allows_verified_reuse(client, org_id, environment_name, settings, active_environment=active_environment_id)


def _has_rankable_evidence(plan: dict[str, Any]) -> bool:
    from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB

    for step in plan.get("steps") or []:
        evidence = step.get("strategyEvidence") or {}
        count, rate = evidence.get("decidedSamples"), evidence.get("winRate")
        if (not evidence.get("stale") and type(count) is int and count >= MIN_SAMPLES_FOR_UCB and type(rate) in (int, float)
                and math.isfinite(rate) and 0 <= rate <= 1):
            return True
    return False


def _complete_history(contract: dict, resources: list[dict], evidence: dict) -> bool:
    return (bool(evidence) and set(evidence) == {r["playKey"] for r in resources}
            and all(_applicable_history(contract.get("metricKey"), key, row)
                    for key, row in evidence.items()))


def _applicable_history(metric: str, key: str, item: dict[str, Any]) -> bool:
    """Require the same bindings and rounded proportions as the verified reader."""
    from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key
    from app.services.strategy_performance_ledger import VERIFIED_COHORT_LIMIT

    if (not metric or not isinstance(item, dict) or item.get("stale")
            or item.get("strategyKey") != play_strategy_key(key)
            or item.get("segment") != objective_segment_key(metric)):
        return False
    count, rate = item.get("decidedSamples"), item.get("winRate")
    if type(count) is not int or not 0 <= count <= VERIFIED_COHORT_LIMIT:
        return False
    if not count:
        return rate is None
    if type(rate) not in (int, float) or not 0 <= rate <= 1:
        return False
    observed = round(rate * count) / count
    return rate in (observed, round(observed, 4))


def _guard_strategy_order(plan: dict[str, Any], previous: list[dict[str, Any]]) -> None:
    """Guard a complete, scoped proposal before the Goal can adopt its order."""
    steps = plan["steps"]
    selection = plan["strategySelection"]
    selection["evidenceUsed"] = False
    if len(steps) < 2:
        return

    def tier(step):
        direct = step["movesPrimary"] or step.get("measurementEligibility") == "advisory"
        return step["status"] != "ready", not direct

    rows = {r["playKey"]: r for r in plan["strategyComparison"]["candidates"]}
    # An observed decline below the evidence floor ends the old preference.
    # Never explain the decline as revocation or expiry without provenance.
    from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB

    prior = {}
    # A previously blocked or unclassified step has no saved ready position
    # to protect. Use the ordinary eligible order until evidence supports a move.
    if previous and previous[0].get("status") == "ready":
        incumbent = previous[0]["playKey"]
        supported = set()
        for step in previous:
            count = (step.get("strategyEvidence") or {}).get("decidedSamples")
            if (step.get("movesPrimary") and step.get("status") == "ready"
                    and type(count) is int and count >= MIN_SAMPLES_FOR_UCB):
                supported.add(step["playKey"])
        # An empty reference can have led only because the observed peers
        # lost. In that case the supporting history belongs to those peers.
        basis = {incumbent} if incumbent in supported else supported
        if (incumbent in rows and rows[incumbent]["readiness"] == "ready"
                and all(rows.get(k, {}).get("evidenceState") == "qualified" for k in basis)):
            prior = {step["playKey"]: i for i, step in enumerate(previous)}
    grounding = plan.get("sourceGrounding")
    grounded = set((grounding or {}).get("rankedPlayKeys", []))
    # Restore the saved order only among peers. Availability and explicit
    # removal of a failed approach take precedence over historical results.
    steps.sort(key=lambda s: (tier(s), prior.get(s["playKey"], len(prior)),
                              s["playKey"] not in grounded, s["playKey"]))
    peers = [s for s in steps if tier(s) == (False, False)]
    if len(peers) >= 2 and all(s["movesPrimary"] and s.get("measurementEligibility") in (None, "receipt_required")
                               for s in peers):
        bounds = {}
        for step in peers:
            key = step["playKey"]
            row = rows[key]
            if row["evidenceState"] == "qualified":
                bounds[key] = row["historicalInterval95"]
            elif row["decidedSamples"] == 0:
                # The existing empty-history reference is neutral, never a measured win.
                bounds[key] = (0.5, 0.5)
            else:
                break
        else:
            leader = max(peers, key=lambda s: bounds[s["playKey"]][0])
            if (leader is not peers[0] and bounds[leader["playKey"]][0] >
                    max(bounds[s["playKey"]][1] for s in peers if s is not leader)):
                steps.remove(leader)
                steps.insert(0, leader)
                selection["evidenceUsed"] = True
    if grounding:
        grounding["rankedPlayKeys"] = [s["playKey"] for s in steps if s["playKey"] in grounded]
    plan["strategyComparison"] = strategy_comparison(plan)


def plan_objective(
    client: Any,
    org_id: str,
    statement: str,
    *,
    metric_key: str | None = None,
    target: float | None = None,
    period: str | None = None,
    environment_name: str = "production",
    settings: Any = None,
    constraints: dict[str, Any] | None = None,
    planning_context: Any = None,
    existing_contract: dict[str, Any] | None = None,
    previous_steps: list[dict[str, Any]] | None = None,
    target_window: Any = _WINDOW_UNSET,
    target_currency: str | None = None,
    research_actor_id: str | None = None,
    decision_at: datetime | None = None,
    without_result: set[str] | frozenset[str] = frozenset(),
    set_aside: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # A single internal decision clock is shared by the planner and ledger.
    decision_at = decision_at if decision_at is not None else _now()
    if decision_at.utcoffset() is None:
        raise ValueError("Objective decision clock must be timezone-aware")
    decision_at = decision_at.astimezone(timezone.utc)
    # A replan adjusts the approach, not the agreed metric/target/baseline.
    contract = deepcopy(existing_contract) if existing_contract is not None else build_objective_contract(
        client, org_id, statement, metric_key=metric_key, target=target, period=period, constraints=constraints,
        environment_name=environment_name, target_window=target_window, target_currency=target_currency,
    )
    if contract.get("status") == "needs_metric":
        return {"contract": contract, "resources": [], "feasibility": None, "plan": None, "summary": contract["question"]}
    context = org_context(client, org_id, environment_name=environment_name, settings=settings)
    resources = discover_resources(client, org_id, contract, context=context)
    composition = compose(resources, context)
    feasibility = assess_feasibility(contract, resources, composition)
    # Offline qualification only. No live/customer environment is eligible until
    # the consent and Nexus admission policy are independently qualified.
    from app.services.objective_execution_scope import active_environment_id
    from app.services.objective_qualification_scope import allows_verified_reuse

    qualification = allows_verified_reuse(
        client, org_id, environment_name, settings, active_environment=active_environment_id
    )
    source_packet = None
    plan_target_proposal = None
    if qualification and environment_name == "staging" and planning_context is not None and existing_contract is None and not research_actor_id:
        from app.services.objective_source_evidence import source_evidence

        if planning_context.environment_name == environment_name:
            target = contract.get("target") or {}
            can_propose = target.get("value") is None and target.get("requested") is None
            source_packet = source_evidence(
                client, org_id, contract.get("metricKey"),
                connected=context["connected"], planning_context=planning_context, settings=settings,
                proposal_contract=contract if can_propose else None, now=_now(),
            )
            if can_propose:
                plan_target_proposal = source_packet.get("targetProposal") or {
                    "status": "unknown", "reason": "no_verified_comparable_baseline",
                }
    evidence_complete = False
    if qualification:
        from app.services.objective_execution_scope import active_environment_id

        workspace_id = active_environment_id(client, org_id, environment_name)
        if workspace_id and (not contract.get("environmentId") or contract["environmentId"] == workspace_id):
            evidence = strategy_evidence(
                org_id, contract.get("metricKey"), [r["playKey"] for r in resources],
                environment_name=environment_name, environment_id=workspace_id, settings=settings,
                decision_at=decision_at,
            )
            evidence_complete = _complete_history(contract, resources, evidence)
            plan = recommend_plan(contract, resources, evidence=evidence if evidence_complete else None,
                                  without_result=without_result, previous_steps=previous_steps,
                                  **({"source_evidence": source_packet} if source_packet is not None else {}))
        else:
            plan = recommend_plan(contract, resources, without_result=without_result)
    else:
        plan = recommend_plan(contract, resources, without_result=without_result)
    if set_aside:
        _mark_set_aside(plan, set_aside)
    if evidence_complete:
        plan["strategySelection"]["decisionAt"] = decision_at.isoformat()
    from app.services.objective_scenario_intelligence import evaluate_scenarios

    plan["scenarioIntelligence"] = evaluate_scenarios(client, org_id, contract, context=context, resources=resources)
    plan["audience"] = safe_normalize_stored_dict(contract.get("constraints"))
    summary = summarize(contract, feasibility, plan)
    # Research is advisory. Never change the agreed target, rank writes by
    # unconfirmed targets, or feed provider record IDs into execution inputs.
    if research_actor_id and existing_contract is None:
        from app.services.objective_governed_research import research_objective

        research = research_objective(client, org_id, contract, environment_name, settings, research_actor_id, now=_now())
        if research is not None:
            from app.services.objective_research_evidence import requires_research_confirmation, strategic_candidates

            plan["targetResearch"] = research
            # A failed or incomplete source census is not a consent shortcut.
            # Keep the same goal as a refreshable draft until evidence resolves.
            if requires_research_confirmation(research):
                contract["targetConfirmationRequired"] = True
            if research.get("status") == "proposal":
                research["candidateStrategies"] = strategic_candidates(research, plan)
                from app.services.objective_multi_source_research import discover_research_context

                research["crossSourceContext"] = discover_research_context(
                    client, settings, org=org_id, environment=environment_name, actor=research_actor_id,
                    proposal=research, now=_now())
                proposal = research["target"]
                summary += (f"\nResearch suggestion only: {research['currency']} {proposal['value']} "
                            f"for {proposal['start']} through the day before {proposal['endExclusive']}. "
                            "This restores a previously observed CRM revenue level; it is not a forecast or an approved target. "
                            "Confirm the amount and currency before using it to judge success.")
                if research["crossSourceContext"].get("status") == "observational_context":
                    summary += "\nRecent CRM and analytics diagnostics offer separate context, not verified cross-platform revenue attribution."
            elif research.get("status") == "unknown":
                summary += _research_gap(research)
    option_evidence = None
    finding_recommendations = []
    if source_packet is not None:
        from app.services.objective_recommendation_evidence import describe_finding_recommendations, describe_recommendations

        option_evidence = describe_recommendations(contract, plan, source_packet)
        finding_recommendations = describe_finding_recommendations(contract, source_packet, plan)
        if option_evidence["status"] == "survey_basis_available":
            count = len(option_evidence["options"])
            steps = {row["playKey"]: row for row in plan.get("steps") or []}
            names = ", ".join(str(steps[item["playKey"]]["name"]) for item in option_evidence["options"][:3])
            summary += f"\nSource evidence supports reviewing {count} distinct ready option(s): {names}. This is not an impact forecast."
    if (plan_target_proposal or {}).get("status") == "proposal":
        item = plan_target_proposal
        summary += (
            f"\nSuggested target: {item['currency']} {item['target']['value']}. "
            f"The latest verified baseline was {item['currency']} {item['baseline']['value']}, "
            "and the target matches a previously verified period. Confirm before using it."
        )
    elif plan_target_proposal is not None:
        summary += "\nNo numeric target suggested: there is no verified comparable baseline."
    return {
        "_context": context,
        "_strategy_evidence_complete": evidence_complete,
        "contract": contract,
        "context": {
            "connected": context["connected"],
            "unavailableProviders": [
                {"vendor": b.vendor, "action": b.action, "state": b.state} for b in context["blocks"]
            ],
            "webResearch": context["webResearch"],
            "plan": context["plan"],
        },
        "resources": resources,
        "feasibility": feasibility,
        "plan": plan,
        "summary": summary,
        **({"targetProposal": plan_target_proposal} if plan_target_proposal is not None else {}),
        **({"recommendationEvidence": option_evidence,
            "findingRecommendations": finding_recommendations} if option_evidence is not None else {}),
    }


# --------------------------------------------------------------------------- conversation objective

_REVISION_MARKERS = (
    "actually", "make that", "make it", "instead", "only ", "change ", "switch", "rather", "wait",
    "limit ", "focus on", "just ", "no,", "no ", "narrow", "target ", "update ", "let's do", "lets do",
)


def objective_state(brief: dict[str, Any], *, prior: dict[str, Any] | None = None, change: str | None = None) -> dict[str, Any]:
    """Compact, surface-neutral record of the conversation's objective for task_state.

    Text, voice and agent turns all write and read this same record, so a follow-up
    on any surface revises one objective rather than creating a parallel one.
    """
    contract = brief.get("contract") or {}
    plan = brief.get("plan") or {}
    revision = int((prior or {}).get("revision") or 0) + 1
    history = list((prior or {}).get("history") or [])[-5:]
    history.append({"revision": revision, "change": change or "created", "at": _now().isoformat()})
    return {
        "statement": contract.get("statement"),
        "metricKey": contract.get("metricKey"),
        "metricLabel": contract.get("metricLabel"),
        "target": contract.get("target"),
        "constraints": contract.get("constraints") or {},
        "definition": contract.get("definition"),
        "verificationRecipe": contract.get("verificationRecipe"),
        "sourceSystem": contract.get("sourceSystem"),
        "baseline": contract.get("baseline"),
        **({"targetConfirmationRequired": True} if contract.get("targetConfirmationRequired") is True else {}),
        **({"targetResearch": plan["targetResearch"]} if plan.get("targetResearch") else {}),
        "feasibility": (brief.get("feasibility") or {}).get("verdict"),
        "planSteps": [s.get("playKey") for s in plan.get("steps") or []],
        "unlocks": [u.get("playKey") for u in plan.get("unlocks") or []],
        "capabilityLedger": plan.get("capabilityLedger") or {},
        "requiresApproval": bool(plan.get("requiresApproval")),
        "objectiveId": (prior or {}).get("objectiveId") or brief.get("objectiveId"),
        "revision": revision,
        "history": history,
    }


def is_objective_revision(text: str, active: dict[str, Any] | None) -> bool:
    """A follow-up that changes the active objective's audience, target or period.

    A sentence that states a different business metric is a new objective, not a
    revision. A question or chit-chat is neither.
    """
    if not isinstance(active, dict) or not active.get("metricKey"):
        return False
    lowered = f" {str(text or '').lower().strip()} "
    parsed = parse_objective(text)
    if parsed["candidates"] and looks_like_objective(text):
        top = parsed["candidates"][0]
        if top["metricKey"] != active.get("metricKey") and top["score"] >= 1.5:
            return False
    if not any(marker in lowered for marker in _REVISION_MARKERS):
        return False
    return bool(parsed["constraints"] or parsed["target"] is not None or parsed["period"])


def _describe_change(before: dict[str, Any], after: dict[str, Any]) -> str:
    parts: list[str] = []
    if (before.get("constraints") or {}) != (after.get("constraints") or {}):
        who = describe_constraints(after.get("constraints"))
        parts.append(f"audience is now {who}" if who else "audience constraints were cleared")
    if (before.get("target") or {}).get("value") != (after.get("target") or {}).get("value"):
        parts.append(f"target is now {_fmt((after.get('target') or {}).get('value'), after.get('unit'))}")
    if (before.get("target") or {}).get("period") != (after.get("target") or {}).get("period"):
        parts.append(f"period is now per {(after.get('target') or {}).get('period')}")
    if (before.get("target") or {}).get("window") != (after.get("target") or {}).get("window"):
        parts.append("calendar horizon changed")
    return "; ".join(parts) or "no material change"


def revise_objective(
    client: Any,
    org_id: str,
    active: dict[str, Any],
    text: str,
    *,
    environment_name: str = "production",
    settings: Any = None,
) -> dict[str, Any]:
    """Apply a correction to the active objective, preserving everything it does not name."""
    from app.services.objective_target_window import explicit_calendar_window

    parsed = parse_objective(text)
    stated_window = explicit_calendar_window(text, _now())
    prior_constraints = safe_normalize_stored_dict(active.get("constraints"))
    merged = {**prior_constraints, **parsed["constraints"]}
    prior_target = active.get("target") or {}
    if parsed["target"] is not None:
        target = parsed["target"]
    else:
        target = prior_target.get("requested") if prior_target.get("relative") else prior_target.get("value")
    brief = plan_objective(
        client,
        org_id,
        str(active.get("statement") or ""),
        metric_key=active.get("metricKey"),
        target=target,
        period=(stated_window or {}).get("period") or parsed["period"] or prior_target.get("period"),
        environment_name=environment_name,
        settings=settings,
        constraints=merged,
        target_currency=parsed.get("currency") or prior_target.get("currency"),
        target_window=stated_window if stated_window is not None else
            (prior_target.get("window") if not parsed["period"] or parsed["period"] == prior_target.get("period") else None),
    )
    before = {"constraints": prior_constraints, "target": prior_target}
    change = _describe_change(before, brief.get("contract") or {})
    brief["revision"] = {"change": change, "text": str(text or "")[:300], "preserved": sorted(
        k for k in ("metricKey", "definition", "verificationRecipe", "sourceSystem")
        if (brief.get("contract") or {}).get(k) == active.get(k)
    )}
    return brief


def public_brief(brief: dict[str, Any]) -> dict[str, Any]:
    """The brief without the planner-only raw context."""
    return {k: v for k, v in brief.items() if not k.startswith("_")}


def _fmt(value: Any, unit: str | None, currency: str | None = None) -> str:
    if value is None:
        return "unknown"
    number = float(value)
    text = f"{number:,.0f}" if abs(number) >= 10 or number == int(number) else f"{number:,.2f}"
    if unit == "currency":
        return f"{currency} {text}" if currency else f"{text} (currency unconfirmed)"
    if unit in {"percent"}:
        return f"{text}%"
    if unit in {"minutes", "hours", "days"}:
        return f"{text} {unit}"
    return text


_REFUSAL_WORDS = {
    "plan_limit": "its current plan does not include this action",
    "auth_expired": "its connection needs to be re-authorized",
    "permission_denied": "it is missing a required permission",
    "rate_limited": "it is rate limited right now",
    "unhealthy": "it is not responding right now",
}


def capability_ledger(resources: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """One row per capability the plan needs: chosen provider, refused, fallbacks, optional improvements.

    This is the modality-neutral record of capability reasoning that text, voice,
    Plays and scheduled replans all read, so the same tenant state yields the
    same provider decisions on every surface.
    """
    ledger: dict[str, dict[str, Any]] = {}
    for resource in resources:
        for group in resource.get("capabilities") or []:
            cap = group.get("capability")
            if not cap or cap in ledger:
                continue
            ledger[cap] = {
                "status": group.get("status"),
                "selected": group.get("vendor"),
                "alternatives": list(group.get("alternatives") or []),
                "refused": sorted({f"{s['vendor']}:{s['state']}" for s in group.get("skipped") or []}),
                "improvements": list(group.get("improvements") or []),
                "connectOptions": list(group.get("connectOptions") or []),
                "states": {
                    p["vendor"]: p["state"] for p in group.get("providers") or [] if p.get("capability") == cap
                },
            }
    return ledger


def provider_notes(plan: dict[str, Any]) -> list[str]:
    """Plain-language notes on refused providers and optional improvements (no ids, no action keys)."""
    from app.capability_ontology.registry import get_capability

    notes: list[str] = []
    seen: set[str] = set()
    for item in plan.get("capabilityLedger", {}).items() if isinstance(plan.get("capabilityLedger"), dict) else []:
        cap, row = item
        definition = get_capability(cap)
        label = (definition.label if definition else cap).lower()
        for refused in row.get("refused") or []:
            vendor, _, state = refused.partition(":")
            key = f"refused:{vendor}:{state}"
            if key in seen:
                continue
            seen.add(key)
            instead = row.get("selected")
            tail = (
                f", so I'm using {_readable_vendor(instead)} to {label} instead."
                if instead
                else f", and nothing else can {label} right now."
            )
            notes.append(f"{_readable_vendor(vendor)} is connected, but {_REFUSAL_WORDS.get(state, 'it is unavailable')}{tail}")
        improvements = list(row.get("improvements") or [])[:3]
        if improvements and row.get("status") in {"research", "ready"}:
            key = f"improve:{','.join(improvements)}:{row.get('selected')}"
            if key in seen:
                continue
            seen.add(key)
            notes.append(
                f"Optional: connecting {_join_names(improvements)} would give stronger results than "
                f"{_readable_vendor(row.get('selected') or '')} to {label}."
            )
    return notes[:4]


def summarize(contract: dict[str, Any], feasibility: dict[str, Any], plan: dict[str, Any]) -> str:
    """Plain-language brief for the chat answer (no ids, no tool names)."""
    label = str(contract.get("metricLabel") or "the result").lower()
    unit = contract.get("unit")
    target = (contract.get("target") or {}).get("value")
    period = (contract.get("target") or {}).get("period") or "month"
    baseline = (contract.get("baseline") or {}).get("value")
    tgt = contract.get("target") or {}
    aggregation = "avg" if unit in {"minutes", "hours", "days", "position", "percent", "score", "ratio"} else "sum"
    more = "lower" if contract.get("direction") == "decrease" else "more"
    if target is not None and aggregation == "avg":
        lines = [f"Goal: {label} of {_fmt(target, unit, tgt.get('currency'))}, measured over each {period}."]
    elif target is not None:
        lines = [f"Goal: {_fmt(target, unit, tgt.get('currency'))} {label} per {period}."]
    elif tgt.get("relative") and tgt.get("requested") is not None:
        lines = [f"Goal: {_fmt(tgt['requested'], None)}% {more} {label} per {period}, set against the baseline once it is verified."]
    elif aggregation == "avg":
        better = "lower" if contract.get("direction") == "decrease" else "higher"
        lines = [f"Goal: a {better} {label}, measured over each {period}."]
    else:
        lines = [f"Goal: {more} {label} per {period}."]
    if tgt.get("window"):
        window = tgt["window"]
        lines[0] = lines[0].replace(f"per {period}", f"from {window['start']} through {window['end']} (UTC)").replace(f"over each {period}", f"from {window['start']} through {window['end']} (UTC)")
    who = describe_constraints(contract.get("constraints"))
    if who:
        lines.append(f"Who: {who}.")
    lines.append(f"How it counts: {contract.get('definition')}")
    if baseline is None:
        lines.append("Baseline: unknown. " + str((contract.get("baseline") or {}).get("reason") or
                                                 "No verified baseline is available."))
    else:
        gap = contract.get("gap")
        lines.append(f"Baseline: {_fmt(baseline, unit, (contract.get('baseline') or {}).get('currency'))} in the last {period}; gap {_fmt(gap, unit, tgt.get('currency'))}.")
    active = [s for s in plan["steps"] if not _set_aside(s)]
    ready = [s for s in active if s["movesPrimary"]][:3] or active[:3]
    if ready:
        lines.append("Plan: " + "; ".join(s["name"] for s in ready) + ".")
    paused = [s["name"] for s in plan["steps"] if _set_aside(s)]
    if paused:
        lines.append("Set aside: " + "; ".join(paused) + ", after verified results showed no progress on this goal.")
    for c in feasibility["constraints"][:3]:
        if c["kind"] in {"provider_unavailable", "connect", "degraded"}:
            lines.append(c["message"])
    lines.extend(provider_notes(plan))
    lines.append(feasibility["explanation"])
    if plan.get("requiresApproval"):
        lines.append("Every write to your systems waits for your approval.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- persistence, progress, replan

GOAL_CATEGORY = "objective"


def save_objective(client: Any, org_id: str, brief: dict[str, Any], *, status: str = "draft") -> dict[str, Any]:
    """Persist on goals/goal_plans: the contract lives in goals.success_metrics, the plan in goal_plans."""
    contract = brief["contract"]
    plan = brief.get("plan") or {}
    now = _now().isoformat()
    goal = (
        client.table("goals")
        .insert(
            {
                "org_id": org_id,
                "objective": contract["statement"][:800],
                "category": GOAL_CATEGORY,
                "department": next((r["department"] for r in brief.get("resources") or [] if r.get("movesPrimary")), None),
                "success_metrics": {"contract": contract, "planned_at": now},
                "connected_systems": list((brief.get("context") or {}).get("connected") or []),
                "status": status,
                "created_at": now,
                "updated_at": now,
            }
        )
        .execute()
        .data
        or [{}]
    )[0]
    goal_id = str(goal.get("id") or "")
    revision_id = _save_plan(client, org_id, goal_id, brief, revision=1, reason="initial")
    return {"objectiveId": goal_id, **public_brief(brief), "revisionId": revision_id}


def save_continuing_objective(
    client: Any, org_id: str, brief: dict[str, Any], consent: dict[str, str],
) -> dict[str, Any]:
    """Persist a server-checked opt-in and its first plan. Do not start execution."""
    fields = objective_plan_fields(brief, revision=1, reason="initial")
    rows = client.rpc("save_continuing_objective", {
        "p_org": org_id,
        "p_environment": consent["environmentId"],
        "p_actor": consent["actorId"],
        "p_contract": brief["contract"],
        "p_confirmer": consent["definitionConfirmedBy"],
        "p_department": next((r["department"] for r in brief.get("resources") or [] if r.get("movesPrimary")), None),
        "p_connected": list((brief.get("context") or {}).get("connected") or []),
        "p_steps": fields["proposed_steps"],
        "p_connectors": fields["required_connectors"],
        "p_approval_gates": fields["approval_gates"],
        "p_impact": fields["estimated_impact"],
    }).execute().data
    if not isinstance(rows, list) or len(rows) != 1 or not all(
        rows[0].get(key) for key in ("objective_id", "revision_id", "consented_at")
    ):
        raise RuntimeError("Objective continuation persistence did not return a complete receipt")
    return {
        **public_brief(brief),
        "objectiveId": rows[0]["objective_id"],
        "revisionId": rows[0]["revision_id"],
        "continuation": {
            "state": "consent_recorded",
            "mode": consent["mode"],
            "definitionConfirmedBy": consent["definitionConfirmedBy"],
            "consentedAt": rows[0]["consented_at"],
        },
    }


def objective_plan_fields(brief: dict[str, Any], *, revision: int, reason: str, planned_at: datetime | None = None) -> dict[str, Any]:
    from app.services.objective_performance_identity import performance_contract_identity

    plan = brief.get("plan") or {}
    contract = brief.get("contract")
    contract = contract if isinstance(contract, dict) else {}
    performance_identity = performance_contract_identity(contract)
    connectors = sorted({v for s in plan.get("steps") or [] for v in s["capabilityVendors"].values() if v and v != "gravitre"})
    return {
        "proposed_steps": plan.get("steps") or [],
        "required_connectors": connectors,
        "approval_gates": [a for s in plan.get("steps") or [] for a in s["approvals"]],
        "estimated_impact": {
            "feasibility": brief.get("feasibility"),
            "unlocks": plan.get("unlocks") or [],
            "strategyComparison": strategy_comparison(plan),
            **({"performanceContractId": performance_identity} if performance_identity else {}),
            **({"targetResearch": plan["targetResearch"]} if plan.get("targetResearch") else {}),
            **({"targetConfirmation": contract["targetConfirmation"]}
               if contract.get("targetConfirmation") else {}),
            **({"scenarioIntelligence": plan["scenarioIntelligence"]}
               if "scenarioIntelligence" in plan else {}),
            "revision": revision,
            **({"environmentId": contract["environmentId"]}
               if contract.get("environmentId") else {}),
            "reason": reason,
            **({"verifiedProgress": brief["verifiedProgress"]} if brief.get("verifiedProgress") else {}),
            **({"strategyReviewRequired": True} if brief.get("strategyReviewRequired") else {}),
            **({"strategyChanged": False} if brief.get("strategyChanged") is False else {}),
            **({"strategyReview": brief["strategyReview"]} if brief.get("strategyReview") else {}),
            **({"datedVerdict": brief["datedVerdict"]} if brief.get("datedVerdict") else {}),
            "planned_at": (planned_at or _now()).isoformat(),
            **{key: plan[key] for key in ("setAside", "releasedFailures") if plan.get(key)},
            **({"strategySelection": plan["strategySelection"]} if isinstance(plan.get("strategySelection"), dict) else {}),
        },
    }


def _save_plan(client: Any, org_id: str, goal_id: str, brief: dict[str, Any], *,
               revision: int, reason: str, promotion_root_id: str | None = None,
               predecessor: str | None = None, shortfall_signal: str | None = None,
               planned_at: datetime | None = None,
               required_agents: list[str] | None = None,
               lineage: dict[str, Any] | None = None) -> str | None:
    """Insert one plan revision and return its id: the ``revisionId`` clients confirm against.

    ``None`` when the store returned no row; callers then report the revision as
    unknown rather than guessing it from a later read that may be another writer's.
    """
    fields = objective_plan_fields(brief, revision=revision, reason=reason, planned_at=planned_at)
    if promotion_root_id:
        fields["estimated_impact"]["promotionRootId"] = promotion_root_id
    if shortfall_signal:
        fields["estimated_impact"]["shortfallSignal"] = shortfall_signal
    if lineage:
        fields["estimated_impact"]["replanLineage"] = lineage
    row = {"org_id": org_id, "goal_id": goal_id, **fields}
    # The planner only recomposes Plays/connectors; it owns no authority to
    # remove independently recorded agent dependencies from an existing plan.
    if required_agents is not None:
        row["required_agents"] = list(required_agents)
    if predecessor:
        from uuid import NAMESPACE_URL, uuid5
        # One successor slot per current revision, shared by scheduled and
        # requested replans. A concurrent loser never claims a saved revision.
        row["id"] = str(uuid5(NAMESPACE_URL, f"gravitre:objective-replan:{org_id}:{goal_id}:{predecessor}"))
        fields["estimated_impact"]["predecessorId"] = predecessor
    try:
        rows = client.table("goal_plans").insert(row).execute().data or []
    except Exception as exc:
        if predecessor and getattr(exc, "code", None) == "23505":
            return None
        raise
    acknowledged = _revision_id(rows[0]) if len(rows) == 1 else None
    return acknowledged if not predecessor or acknowledged == row["id"] else None


def _revision_id(plan: Any) -> str | None:
    """A plan row's id as the canonical UUID string ``inputs/confirm`` compares, else ``None``."""
    from uuid import UUID

    try:
        return str(UUID(str((plan or {}).get("id"))))
    except (AttributeError, TypeError, ValueError):
        return None


def _saved_ranking_explanation(plans: list[dict], environment: str | None) -> str | None:
    """Describe a recorded input change without re-ranking or inferring why evidence disappeared."""
    current = plans[0].get("estimated_impact") or {}
    reason = current.get("reason")
    if reason not in ("requested", "scheduled", "verified_strategy_change"):
        return None
    from app.services import objective_revision_copy as copy

    unknown = copy.SCHEDULED_REVIEW if reason == "scheduled" else copy.UNKNOWN_REVISION
    if len(plans) < 2 or not _revision_id(plans[0]) or not environment or current.get("environmentId") != environment:
        return unknown
    previous = plans[1].get("estimated_impact") or {}
    # Unconfirmed or unsupported definitions have no frozen identity. Two omissions
    # do not establish comparability. Accept only the digest written by this contract.
    contract_id = current.get("performanceContractId")
    if not isinstance(contract_id, str) or not re.fullmatch(r"[0-9a-f]{64}", contract_id):
        return unknown
    if (not _revision_id(plans[1]) or current.get("predecessorId") != _revision_id(plans[1])
            or previous.get("environmentId") != environment
            or previous.get("performanceContractId") != contract_id
            or type(previous.get("revision")) is not int or type(current.get("revision")) is not int
            or current["revision"] != previous["revision"] + 1):
        return unknown

    from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB

    def snapshot(impact: dict) -> tuple[dict[str, int], bool] | None:
        comparison = impact.get("strategyComparison")
        selection = impact.get("strategySelection")
        if (not isinstance(comparison, dict) or not isinstance(selection, dict)
                or comparison.get("decisionAuthority") != "recommendation_only"
                or selection.get("source") != "strategy_performance_ledger"):
            return None
        rows = comparison.get("candidates")
        if not isinstance(rows, list) or not rows:
            return None
        counts = {}
        for rank, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                return None
            key, samples = row.get("playKey"), row.get("decidedSamples")
            if (not isinstance(key, str) or not key or key in counts
                    or type(row.get("rank")) is not int or row["rank"] != rank
                    or row.get("readiness") != "ready" or row.get("movesPrimary") is not True
                    or row.get("shortfallReview") is not None
                    or type(samples) is not int or samples < 0
                    or row.get("evidenceState") not in ("qualified", "insufficient")):
                return None
            # "Insufficient" can also mean malformed rate data at or above the floor.
            if (samples >= MIN_SAMPLES_FOR_UCB) != (row["evidenceState"] == "qualified"):
                return None
            rate = row.get("observedWinRate")
            if row["evidenceState"] == "qualified" and (type(rate) not in (float, int) or not 0 <= rate <= 1):
                return None
            counts[key] = samples
        if selection.get("evidenceUsed") is True and any(r["evidenceState"] == "qualified" for r in rows):
            return counts, True
        if selection.get("evidenceUsed") is False and all(r["evidenceState"] == "insufficient" for r in rows):
            return counts, False
        return None

    before, after = snapshot(previous), snapshot(current)
    if not before or not after:
        return unknown
    old_counts, old_used = before
    new_counts, new_used = after
    policy = current["strategyComparison"].get("policy")
    if not policy or policy != previous["strategyComparison"].get("policy") or old_counts.keys() != new_counts.keys():
        return unknown
    if list(old_counts) == list(new_counts):
        return copy.UNCHANGED_ORDER
    if old_used and not new_used and any(new_counts[k] < n for k, n in old_counts.items()):
        return copy.FEWER_SAMPLES
    if new_used and not old_used and any(new_counts[k] > n for k, n in old_counts.items()):
        return copy.ENOUGH_SAMPLES
    return unknown


def load_objective(client: Any, org_id: str, objective_id: str) -> dict[str, Any] | None:
    from app.core.asked_once import asked_together

    together, rows = asked_together(client), None
    if together:
        try:
            rows = (client.table("goals").select("*,goal_plans(*)").eq("org_id", org_id).eq("id", objective_id)
                    .eq("category", GOAL_CATEGORY).eq("goal_plans.org_id", org_id)
                    .order("created_at", desc=True, foreign_table="goal_plans").limit(20, foreign_table="goal_plans")
                    .limit(1).execute().data or [])
        except APIError as exc:
            if not str(exc.code or "").startswith("PGRST2"):  # Only: this database doesn't know the two belong together.
                raise
            logger.warning("goal_and_plans_asked_apart code=%s", exc.code)
    if rows is None:
        rows = (
            client.table("goals").select("*").eq("org_id", org_id).eq("id", objective_id).eq("category", GOAL_CATEGORY).limit(1).execute().data
            or []
        )
    if not rows:
        return None
    goal = dict(rows[0])
    came_along = goal.pop("goal_plans", None)
    query = client.table("goal_plans").select("*").eq("org_id", org_id).eq("goal_id", objective_id)
    metrics = goal.get("success_metrics") or {}
    if isinstance(metrics.get("promotion"), dict):
        # Preserve legacy plans without admitting them to the canonical lineage.
        root = metrics["promotion"].get("revisionId")
        environment = (metrics.get("contract") or {}).get("environmentId")
        if not root or not environment:
            return None
        query = query.eq("estimated_impact->>promotionRootId", root).eq("estimated_impact->>environmentId", environment)
        came_along = None
    plans = came_along if isinstance(came_along, list) else query.order("created_at", desc=True).limit(20).execute().data or []
    if together:
        goal["planRows"] = list(plans)  # A page's own runs were usually made from one of these.
    plans.sort(key=lambda p: int(((p.get("estimated_impact") or {}).get("revision") or 0)), reverse=True)
    goal["plan"] = plans[0] if plans else None
    goal["planHistory"] = [
        {"revision": (p.get("estimated_impact") or {}).get("revision"), "reason": (p.get("estimated_impact") or {}).get("reason")}
        for p in plans
    ]
    if plans:
        explanation = _saved_ranking_explanation(plans, (metrics.get("contract") or {}).get("environmentId"))
        if explanation:
            goal["planHistory"][0]["explanation"] = explanation
    return goal


def objective_progress(client: Any, org_id: str, objective_id: str, *,
                       decision_at: datetime | None = None) -> dict[str, Any] | None:
    """Verified progress on the objective's canonical metrics, plus what this objective's Plays verified."""
    decision_at = decision_at if decision_at is not None else _now()
    if decision_at.utcoffset() is None:
        return None
    decision_at = decision_at.astimezone(timezone.utc)
    from app.plays.outcomes import list_play_business_results
    from app.core.asked_once import asked_together
    from app.services.business_metrics_service import aware_moment, compute_business_metrics, range_since, workspace_play_results
    from app.services.objective_outcome_receipts import credit_objective_results

    goal = load_objective(client, org_id, objective_id)
    if goal is None:
        return None
    contract = ((goal.get("success_metrics") or {}).get("contract")) or {}
    period = (contract.get("target") or {}).get("period") or "month"
    keys = list(contract.get("successMetrics") or [contract.get("metricKey")])
    workspace = {}
    bound = contract.get("environmentId")
    if bound:
        from app.services.objective_execution_scope import active_environment_name, objective_environment_id

        name = active_environment_name(client, org_id, bound)
        if not name or objective_environment_id(client, org_id, name, goal) != bound:
            return None
        workspace = {"environment_id": bound, "environment_name": name}
    range_key, together = PERIOD_RANGE.get(period, "30d"), {}
    if workspace and asked_together(client):
        # One window always lies inside the other, so the longer one's results hold both.
        starts = [aware_moment(range_since(range_key, decision_at=decision_at)), aware_moment(goal.get("created_at"))]
        if all(starts):
            together = {"results": list_play_business_results(client, org_id, limit=5000, since=min(starts).isoformat(),
                                                              max_limit=5000, paginate=True)}
    metrics = compute_business_metrics(client, org_id, range_key=range_key,
                                       metric_keys=keys, decision_at=decision_at, **workspace, **together)["metrics"]
    if together:
        rows = [row for row in together["results"] if (at := aware_moment(row.get("created_at"))) and at >= starts[1]]
    else:
        rows = list_play_business_results(client, org_id, limit=5000, since=goal.get("created_at"), max_limit=5000,
                                          **({"paginate": True} if workspace else {}))
    all_rows = rows
    if workspace:
        rows = workspace_play_results(client, org_id, rows, **workspace)
        # Recheck after reads so a removed/replaced workspace never receives progress.
        from app.core.asked_once import asked_again

        with asked_again():
            if objective_environment_id(client, org_id, workspace["environment_name"], goal) != bound:
                return None
    credit = credit_objective_results(rows, objective_id)
    primary = next((m for m in metrics if m["metricKey"] == contract.get("metricKey")), None) or {}
    target = (contract.get("target") or {}).get("value")
    # Audience filters affect execution inputs, not the ledger's aggregation.
    # Keep workspace-wide supporting metrics visible but never call them a
    # measured result for an audience-specific objective.
    audience_unverified = bool(contract.get("constraints"))
    value = primary.get("value") if not audience_unverified else None
    from app.services.objective_baseline import progress_on_basis
    from app.outcome_packs.monetary import currency_code

    from app.outcome_packs.monetary import currency_code, finite_number

    money = contract.get("unit") == "currency" or primary.get("unit") == "currency"
    target_currency = currency_code((contract.get("target") or {}).get("currency"))
    current_currency = currency_code(primary.get("currency"))
    baseline_currency = currency_code((contract.get("baseline") or {}).get("currency"))
    comparable = not money or (current_currency is not None and current_currency == target_currency)
    window = (contract.get("target") or {}).get("window")
    status = "scope_not_verified" if audience_unverified else primary.get("status")
    pace = None
    if window:
        # Dated progress uses only the existing receipt/approval/lineage join.
        value = None
        if not audience_unverified:
            status = "not_started" if decision_at.date().isoformat() < window.get("start", "") else "dated_measurement_unavailable"
            if bound and workspace:
                from app.services.objective_verified_pace import scoped_target_pace

                pace = scoped_target_pace(client, org_id, goal, workspace["environment_name"],
                                          bound, all_rows, decision_at)
                if pace:
                    value, status = pace["measured"], "verified"
                    current_currency = pace["currency"]
                    comparable = not money or current_currency == target_currency
    if not finite_number(value):
        value = None
    # A rolling workspace baseline is not comparable to dated objective-only contributions.
    baseline_value = value if not window and (not money or (current_currency is not None and current_currency == baseline_currency)) else None
    measured = progress_on_basis(contract.get("baseline"), baseline_value, contract.get("direction"))
    result = {
        "objectiveId": objective_id,
        "statement": goal.get("objective"),
        "status": goal.get("status"),
        "metricKey": contract.get("metricKey"),
        "target": target,
        "period": period,
        "current": value,
        "currentStatus": status,
        **({"targetWindow": window, "supportingMetricScope": "rolling_not_dated_target"} if window else {}),
        **({"currentCurrency": current_currency if not window or pace else None, "targetCurrency": target_currency} if money else {}),
        **({"datedOutcome": pace} if pace else {}),
        **({"datedVerdict": (goal.get("plan") or {}).get("estimated_impact", {}).get("datedVerdict")}
           if ((goal.get("plan") or {}).get("estimated_impact") or {}).get("datedVerdict") else {}),
        "measurementScope": "workspace_aggregate_not_audience" if audience_unverified else (
            "receipted_objective_contribution" if pace else ("dated_measurement_unavailable" if window else ("workspace" if workspace else "organization_legacy"))),
        "remaining": (max(float(target) - float(value), 0.0) if contract.get("direction") != "decrease" else max(float(value) - float(target), 0.0))
        if comparable and finite_number(target) and finite_number(value)
        else None,
        "metrics": metrics,
        "baselineBasis": measured["basis"],
        "changeFromBaseline": measured["change"],
        "measuredAs": measured["measuredAs"],
        "attributedToObjective": credit["attributedToObjective"],
        **{k: credit[k] for k in ("attributedCurrencies", "attributionUnavailable") if k in credit},
        "actionsAwaitingVerification": credit["actionsAwaitingVerification"],
        "measurementsAwaitingVerification": credit["measurementsAwaitingVerification"],
        "measurementsClosedWithoutCredit": credit["measurementsClosedWithoutCredit"],
        "verifiedWithoutReceipt": credit["verifiedWithoutReceipt"],
        "plan": measurement_steps((goal.get("plan") or {}).get("proposed_steps") or [], contract),
        "planHistory": goal.get("planHistory") or [],
        # The current revision; inputs/confirm and a prepared execute require exactly this id.
        "revisionId": _revision_id(goal.get("plan")),
        **({"strategyReviewRequired": True} if _review_required(goal.get("plan") or {}) else {}),
        "truthRule": "Only results re-read from the source system count. Unknown is shown as unknown, never zero.",
    }
    from app.services.objective_completion import dated_completion_lifecycle
    from app.services.objective_research_lifecycle import research_lifecycle

    lifecycle = research_lifecycle(goal, result, now=decision_at)
    completion = lifecycle if lifecycle is not None else dated_completion_lifecycle(goal, result, now=decision_at)
    if completion is not None:
        result["completionLifecycle"] = completion
    if lifecycle is not None:
        result["researchLifecycle"] = lifecycle
        if contract.get("targetConfirmation"):
            from app.services.objective_intervention_policy import history_for_objective, intervention_review

            result["interventionReview"] = intervention_review(
                goal, lifecycle, history_for_objective(client, org=org_id, objective=objective_id), org=org_id)
    return result


def _holds_confirmed_inputs(plan: Any) -> bool:
    """A scheduled optimization must not discard member-confirmed input authority."""
    impact = safe_normalize_stored_dict(safe_normalize_stored_dict(plan).get("estimated_impact"))
    return (impact.get("bindingDispatchable") is False
            or "capabilityInputBinding" in impact or "bindingParentId" in impact)


def _research_gap(research: dict[str, Any]) -> str:
    """Say why no target was found. Only a complete, empty read may be called missing data."""
    empty = ("\nThere is not enough data to analyze: the connected source returned no records of the type "
             "this goal is measured from." if research.get("reason") == "source_has_no_records" else "")
    return empty + "\nSource research could not establish a comparable target. No target was invented."


def _set_aside(step: dict[str, Any]) -> bool:
    """A verified result showed this approach did not work for the objective."""
    return safe_normalize_stored_dict(step.get("shortfallReview")).get("disposition") == "defer_failed_supporting_approach"


def _set_aside_record(value: Any) -> dict[str, Any]:
    """The stored record, without entries that do not have the server's own shape."""
    return {key: deepcopy(row) for key, row in safe_normalize_stored_dict(value).items()
            if isinstance(row, dict) and _set_aside({"shortfallReview": row.get("review")})
            and isinstance(row.get("failedResultIds"), list)}


def _mark_set_aside(plan: dict[str, Any], record: Any) -> bool:
    """Mark the plan's steps that the objective's stored set-aside record names."""
    held = _set_aside_record(record)
    marked = [s for s in plan.get("steps") or [] if s["playKey"] in held and not _set_aside(s)]
    for step in marked:
        step["shortfallReview"] = held[step["playKey"]]["review"]
    return bool(marked)


def _carry_set_aside(plan: dict[str, Any], impact: dict[str, Any], progress: dict[str, Any] | None, *,
                     requested: bool) -> list[str]:
    """Keep the set-aside record on the plan, not only on its steps: an unavailable Play has no step.

    A Play leaves the record when a verified result succeeds or a member asks for a new plan.
    The member's release covers the failures known then; a later failure sets the Play aside again.
    Returns the Plays a member's request released.
    """
    outcome = safe_normalize_stored_dict(progress, key="datedOutcome")
    failures = safe_normalize_stored_dict(outcome.get("failedResultIds"))
    held = _set_aside_record(impact.get("setAside"))
    released = deepcopy(safe_normalize_stored_dict(impact.get("releasedFailures")))
    freed = sorted(held) if requested else []
    for key in freed:
        released[key] = sorted({*released.get(key, []), *held.pop(key)["failedResultIds"]})
    worked = outcome.get("successfulPlayKeys") or []
    for key in worked:
        held.pop(key, None)
    for step in plan.get("steps") or []:
        if _set_aside(step) and step["playKey"] in worked:
            del step["shortfallReview"]  # a retained plan still carries the old marker
        elif _set_aside(step) and step["playKey"] in failures:
            held[step["playKey"]] = {"review": deepcopy(step["shortfallReview"]),
                                     "failedResultIds": list(failures[step["playKey"]])}
    plan.update(setAside=held, releasedFailures=released)
    return freed


def _apply_dated_shortfall_review(plan: dict[str, Any], outcome: dict[str, Any], released: Any = None) -> bool:
    """Adapt recommendations only from exact, verified failed-only approaches.

    Keep the established ready-primary ordering rule. A supporting Play may
    also have a verified primary-metric loss from its governed receipt.
    Explicitly defer that attempted supporting approach and recommend ready
    unaffected alternatives for review, without pretending that supporting
    actions are primary, altering readiness, or authorizing another run.
    """
    from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB

    failed, successful = outcome.get("failedPlayKeys"), outcome.get("successfulPlayKeys")
    if (outcome.get("status") != "behind" or not isinstance(failed, list)
            or not isinstance(successful, list)
            or not all(isinstance(key, str) and key for key in failed + successful)
            or _has_rankable_evidence(plan)):
        return False
    steps = plan.get("steps") or []
    if any(type((s.get("strategyEvidence") or {}).get("decidedSamples")) is int
           and s["strategyEvidence"]["decidedSamples"] >= MIN_SAMPLES_FOR_UCB for s in steps):
        return False
    fingerprint = outcome.get("evidenceFingerprint")
    if not isinstance(fingerprint, str) or len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint):
        return False
    known, failures = safe_normalize_stored_dict(released), safe_normalize_stored_dict(outcome.get("failedResultIds"))
    # A member already released these Plays knowing about every one of these failures.
    accepted = {key for key in failed if failures.get(key) and set(failures[key]) <= set(known.get(key) or [])}
    failed_only = set(failed) - set(successful) - accepted
    primary_slots = [i for i, step in enumerate(steps)
                     if step.get("status") == "ready" and step.get("movesPrimary") is True]
    primary = [steps[i] for i in primary_slots]
    primary_alts = [step for step in primary if step["playKey"] not in failed]
    primary_deferred = [step for step in primary if step["playKey"] in failed_only]
    deferred_keys, alternative_keys = [], []
    if primary_alts and primary_deferred:
        ordered = [step for step in primary if step["playKey"] not in failed_only] + primary_deferred
        if [step["playKey"] for step in ordered] != [step["playKey"] for step in primary]:
            for i, step in zip(primary_slots, ordered):
                steps[i] = step
            deferred_keys.extend(step["playKey"] for step in primary_deferred)
            alternative_keys.extend(step["playKey"] for step in primary_alts)
    supporting_slots = [i for i, step in enumerate(steps)
                        if step.get("status") == "ready" and step.get("movesPrimary") is False]
    supporting = [steps[i] for i in supporting_slots]
    supporting_deferred = [step for step in supporting if step["playKey"] in failed_only]
    supporting_alts = [step for step in supporting if step["playKey"] not in failed]
    # Prefer a ready primary alternative, but do not change its readiness or
    # imply that the observed supporting loss proves an alternative's win.
    review_alts = primary_alts or supporting_alts
    supporting_review = None
    if supporting_deferred and review_alts:
        for step in supporting_deferred:
            step["shortfallReview"] = {"disposition": "defer_failed_supporting_approach",
                                      "evidenceFingerprint": fingerprint, "executionAuthorized": False}
        for step in review_alts:
            step["shortfallReview"] = {"disposition": "review_unfailed_alternative",
                                      "evidenceFingerprint": fingerprint, "executionAuthorized": False}
        if supporting_alts:
            ordered = [step for step in supporting if step["playKey"] not in failed_only] + supporting_deferred
            for i, step in zip(supporting_slots, ordered):
                steps[i] = step
        supporting_review = {
            "deferredPlayKeys": [step["playKey"] for step in supporting_deferred],
            "alternativePlayKeys": [step["playKey"] for step in review_alts],
            "basis": "receipted_primary_metric_loss_from_supporting_approach",
        }
        deferred_keys.extend(supporting_review["deferredPlayKeys"])
        alternative_keys.extend(supporting_review["alternativePlayKeys"])
    if not deferred_keys:
        return False
    plan["shortfallAdaptation"] = {
        "policy": "verified_failed_only_approach_review",
        "evidenceFingerprint": fingerprint,
        "deferredPlayKeys": list(dict.fromkeys(deferred_keys)),
        "alternativePlayKeys": list(dict.fromkeys(alternative_keys)),
        "executionAuthorized": False, "causalSuperiorityEstablished": False,
        **({"supportingReview": supporting_review} if supporting_review else {}),
    }
    return True


def _review_required(plan: dict[str, Any]) -> bool:
    """Include progress-only successors saved before the explicit marker existed."""
    impact = plan.get("estimated_impact") or {}
    lineage = impact.get("replanLineage") or {}
    return impact.get("strategyReviewRequired") is True or bool(
        impact.get("reason") == "below_target" and impact.get("shortfallSignal")
        and impact.get("verifiedProgress") and lineage.get("trigger") == "schedule"
        and lineage.get("basedOnMeasurementId") and lineage.get("actionsBefore") is not None
        and lineage.get("actionsBefore") == lineage.get("actionsAfter")
    )


def _retained_brief(contract: dict, steps: list, impact: dict) -> dict:
    # Never copy a new planner's choices or present old ranking evidence as fresh.
    plan = {k: deepcopy(impact[k]) for k in ("unlocks", "targetResearch", "scenarioIntelligence") if k in impact}
    plan["steps"] = deepcopy(steps)
    for step in plan["steps"]:
        if step.get("strategyEvidence"):
            step["strategyEvidence"]["stale"] = True
    return {"contract": contract, "plan": plan, "feasibility": impact.get("feasibility"),
            "strategyReviewRequired": True, "strategyChanged": False}


def replan_objective(
    client: Any,
    org_id: str,
    objective_id: str,
    *,
    environment_name: str = "production",
    settings: Any = None,
    reason: str = "scheduled",
    review_actor: str | None = None,
    review: dict[str, Any] | None = None,
    force: bool = False,
    require_workspace_binding: bool = False,
    shortfall_signal: str | None = None,
    shortfall_evidence: str | None = None,
    expected_revision: str | None = None,
    verified_progress: dict[str, Any] | None = None,
    dated_verdict: dict[str, Any] | None = None,
    decision_at: datetime | None = None,
    without_result: set[str] | frozenset[str] = frozenset(),
    lineage: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Re-resolve resources against current availability; save a new plan revision when it changed.

    A results-driven replan passes the Plays that earned no verified result
    (``without_result``) and the measurement it is based on (``lineage``); it saves a
    revision only when the approach changed, never a repeat of the measured plan.
    """
    decision_at = decision_at if decision_at is not None else _now()
    if decision_at.utcoffset() is None:
        return None
    decision_at = decision_at.astimezone(timezone.utc)
    goal = load_objective(client, org_id, objective_id)
    if goal is None:
        return None
    from app.services.objective_research_confirmation import pending_research

    if pending_research(goal):
        return None  # preserve the exact proposal until member confirmation or explicit replacement
    contract = ((goal.get("success_metrics") or {}).get("contract")) or {}
    bound_environment = contract.get("environmentId")
    prior_plan = goal.get("plan") or {}
    # Only the second scheduled pass has both the matched no-alternative
    # lineage and the verified shortfall. An ordinary replan stays independent.
    guarded = _review_required(prior_plan) or bool(lineage and shortfall_signal)
    if review is not None and (not guarded or reason != "requested"):
        return None
    if guarded:
        if not bound_environment or not _revision_id(prior_plan):
            return None
        require_workspace_binding = True
    if require_workspace_binding:
        from app.services.objective_execution_scope import objective_environment_id

        if goal.get("status") != "active" or (goal.get("success_metrics") or {}).get("promotion"):
            return None
        if not objective_environment_id(client, org_id, environment_name, goal):
            return None
        if _holds_confirmed_inputs(goal.get("plan")):
            return None
    if bound_environment:
        from app.services.objective_execution_scope import active_environment_id

        if active_environment_id(client, org_id, environment_name) != bound_environment:
            return None
    previous = prior_plan.get("proposed_steps") or []
    required_agents = prior_plan.get("required_agents")
    if required_agents is not None and not isinstance(required_agents, list):
        return None  # malformed persisted dependencies cannot be safely replaced
    predecessor = _revision_id(prior_plan)
    previous_impact = (goal.get("plan") or {}).get("estimated_impact") or {}
    if expected_revision is not None and predecessor != expected_revision:
        return None
    if shortfall_signal and previous_impact.get("shortfallSignal") == shortfall_signal:
        return None
    if dated_verdict and (previous_impact.get("datedVerdict") or {}).get("identity") == dated_verdict.get("identity"):
        return None
    revision = int((((goal.get("plan") or {}).get("estimated_impact") or {}).get("revision")) or 1)
    target = (contract.get("target") or {})
    retained = guarded and reason != "requested"
    unchanged = {"objectiveId": objective_id, "revisionId": predecessor, "revision": revision,
                 "changed": False, "changes": []}
    if retained:
        last = previous_impact.get("verifiedProgress") or {}
        meaningful = bool(shortfall_signal and verified_progress
                          and any(last.get(k) != verified_progress.get(k)
                                  for k in ("current", "remaining", "currentStatus")))
        if not meaningful and not dated_verdict:
            return unchanged
        brief = _retained_brief(contract, previous, previous_impact)
        force = True
    else:
        brief = plan_objective(
            client,
            org_id,
            contract.get("statement") or goal.get("objective") or "",
            metric_key=contract.get("metricKey"),
            target=target.get("value") if not target.get("relative") else target.get("requested"),
            period=target.get("period"),
            environment_name=environment_name,
            settings=settings,
            constraints=contract.get("constraints"),
            existing_contract=contract, decision_at=decision_at, previous_steps=previous,
            **({"without_result": without_result} if without_result else {}),
        )
    prior_verdict = previous_impact.get("datedVerdict") or {}
    if dated_verdict or (prior_verdict and prior_verdict.get("window") == target.get("window")
                         and prior_verdict.get("target") == target.get("value")
                         and prior_verdict.get("currency") == target.get("currency")):
        brief["datedVerdict"] = dated_verdict or prior_verdict
    if reason == "verified_strategy_change":
        # Adaptive ticks are planning-only. No saved change may originate from
        # an incomplete/unreadable cohort or an under-sampled strategy.
        if not (_verified_reuse_qualification(environment_name, settings, client=client, org_id=org_id)
                and brief.get("_strategy_evidence_complete")
                and _has_rankable_evidence(brief.get("plan") or {})):
            return None
    if verified_progress and (shortfall_signal or reason in {"verified_strategy_change", "dated_outcome_verdict"}):
        # The agreed target and baseline stay frozen; the new plan exposes the
        # independently verified shortfall separately as a planning input.
        brief["verifiedProgress"] = {key: verified_progress.get(key) for key in ("current", "remaining", "currentStatus")}
        if verified_progress.get("datedOutcome"):
            brief["verifiedProgress"]["datedOutcome"] = verified_progress["datedOutcome"]
    if bound_environment:
        # Recheck after resolving dynamic connectors; never label a replaced
        # environment as the workspace of an earlier plan.
        if active_environment_id(client, org_id, environment_name) != bound_environment:
            return None
        brief["contract"]["environmentId"] = bound_environment
    new_steps = (brief.get("plan") or {}).get("steps") or []
    # A failed evidence read must not undo established learned preferences on
    # unrelated scheduled/shortfall ticks. Keep the previous relative order
    # among still equally eligible steps; readiness always wins.
    if (not retained and _verified_reuse_qualification(environment_name, settings, client=client, org_id=org_id)
            and not brief.get("_strategy_evidence_complete")
            and any(s.get("strategyEvidence") for s in previous)):
        old_order = {s["playKey"]: i for i, s in enumerate(previous)}
        readiness = {"ready": 0, "degraded": 1, "blocked": 2}
        prior_evidence = {s["playKey"]: s["strategyEvidence"] for s in previous if s.get("strategyEvidence")}
        for step in new_steps:
            if step["playKey"] in prior_evidence:
                step["strategyEvidence"] = {**prior_evidence[step["playKey"]], "stale": True}
        new_steps.sort(key=lambda s: (readiness.get(s.get("status"), 3),
                                     not bool(s.get("movesPrimary")),
                                     old_order.get(s["playKey"], len(old_order)), s["playKey"]))
        if isinstance(brief.get("feasibility"), dict):
            brief["summary"] = summarize(brief["contract"], brief["feasibility"], brief["plan"])
    if (not retained and require_workspace_binding and bound_environment and verified_progress
            and reason in {"below_target", "provider_unavailable", "scheduled"}
            and _verified_reuse_qualification(environment_name, settings, client=client, org_id=org_id)):
        from app.services.objective_completion import validated_dated_outcome

        outcome = validated_dated_outcome(verified_progress, contract, bound_environment,
            objective_id=objective_id, revision_id=predecessor, now=decision_at)
        if (outcome and outcome["status"] == "behind"
                and (shortfall_signal or previous_impact.get("shortfallSignal"))
                == "dated:behind:" + outcome["evidenceFingerprint"]
                and _apply_dated_shortfall_review(brief.get("plan") or {}, outcome,
                                                  previous_impact.get("releasedFailures"))
                and isinstance(brief.get("feasibility"), dict)):
            brief["summary"] = summarize(brief["contract"], brief["feasibility"], brief["plan"])
    freed: list[str] = []
    if brief.get("plan"):
        freed = _carry_set_aside(brief["plan"], previous_impact, verified_progress, requested=reason == "requested")
        if _mark_set_aside(brief["plan"], brief["plan"]["setAside"]) and isinstance(brief.get("feasibility"), dict):
            brief["summary"] = summarize(brief["contract"], brief["feasibility"], brief["plan"])
    if brief.get("plan"):
        brief["plan"]["strategyComparison"] = strategy_comparison(brief["plan"])
    before = {s["playKey"]: s.get("capabilityVendors") for s in previous}
    after = {s["playKey"]: s.get("capabilityVendors") for s in new_steps}
    changes = [{"playKey": key, "change": "no_longer_set_aside"} for key in freed]
    for key in sorted(set(before) | set(after)):
        if key not in after:
            changes.append({"playKey": key, "change": "removed"})
        elif key not in before:
            changes.append({"playKey": key, "change": "added"})
        elif before[key] != after[key]:
            changes.append({"playKey": key, "change": "providers", "before": before[key], "after": after[key]})
    before_order = [s["playKey"] for s in previous]
    after_order = [s["playKey"] for s in new_steps]
    if before_order != after_order and set(before_order) == set(after_order):
        changes.append({"change": "shortfall_review_order" if (brief.get("plan") or {}).get("shortfallAdaptation") else "ranking",
                        "before": before_order, "after": after_order})
    before_steps = {s["playKey"]: s for s in previous}
    after_steps = {s["playKey"]: s for s in new_steps}
    for key in sorted(set(before_steps) & set(after_steps)):
        for field in ("capabilityActions", "status", "approvals", "shortfallReview"):
            if before_steps[key].get(field) != after_steps[key].get(field):
                changes.append({"playKey": key, "change": field,
                                "before": before_steps[key].get(field), "after": after_steps[key].get(field)})
    previous_scenarios = previous_impact.get("scenarioIntelligence")
    new_scenarios = (brief.get("plan") or {}).get("scenarioIntelligence")
    if isinstance(previous_scenarios, dict) and isinstance(new_scenarios, dict) and previous_scenarios != new_scenarios:
        changes.append({"change": "scenario_exposure"})
    if reason == "verified_strategy_change" and not any(change["change"] == "ranking" for change in changes):
        return None
    if guarded and reason == "requested":
        from app.services.objective_continuation import current_execution_role

        if not changes:
            return None if review is not None else unchanged
        if not review_actor or not current_execution_role(client, org_id, review_actor):
            return None
        # Bind the confirmation to the server's freshly recomputed proposal.
        # Decision time varies across requests and is not a strategy input.
        payload = [org_id, bound_environment, objective_id, review_actor, predecessor,
                   required_agents, contract, new_steps, changes, new_scenarios]
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                           allow_nan=False).encode()).hexdigest()
        identity = {"revisionId": predecessor, "fingerprint": digest}
        if review is None:
            steps = [{k: step[k] for k in ("playKey", "name", "status", "capabilityVendors",
                                            "capabilityActions", "approvals") if k in step}
                     for step in new_steps]
            return {**unchanged, "strategyProposal": {**identity, "steps": steps,
                    "changes": [{k: v for k, v in delta.items() if k in {"playKey", "change"}} for delta in changes],
                    "executionAuthorized": False}}
        if review != {**identity, "confirmed": True}:
            return None
        brief["strategyReviewRequired"] = True
        brief["strategyReview"] = {**identity, "memberId": review_actor,
                                   "confirmedAt": decision_at.isoformat(), "executionAuthorized": False}
        if previous_impact.get("verifiedProgress"):
            brief["verifiedProgress"] = previous_impact["verifiedProgress"]
    revision_id = predecessor
    if changes or force:
        if require_workspace_binding:
            # Recheck state after the potentially slow planning read. The
            # deterministic successor key still fences concurrent plan writers.
            latest = load_objective(client, org_id, objective_id)
            if (not latest or latest.get("status") != "active"
                    or _revision_id(latest.get("plan")) != predecessor
                    or _holds_confirmed_inputs(latest.get("plan"))
                    or (latest.get("plan") or {}).get("required_agents") != required_agents
                    or latest.get("success_metrics") != goal.get("success_metrics")):
                return None
        if review is not None:
            from app.services.objective_continuation import current_execution_role

            if not review_actor or not current_execution_role(client, org_id, review_actor):
                return None
        promotion = (goal.get("success_metrics") or {}).get("promotion") or {}
        revision_lineage = None
        if lineage:
            revision_lineage = {**lineage, "previousRevisionId": predecessor,
                                "actionsBefore": [s.get("playKey") for s in previous],
                                "actionsAfter": [s.get("playKey") for s in new_steps],
                                "triedWithoutResult": (brief.get("plan") or {}).get("triedWithoutResult") or []}
        revision_id = _save_plan(client, org_id, objective_id, brief, revision=revision + 1, reason=reason,
                                 promotion_root_id=promotion.get("revisionId"), predecessor=predecessor,
                                 shortfall_signal=(shortfall_signal or shortfall_evidence
                                                   or previous_impact.get("shortfallSignal")),
                                 planned_at=decision_at, required_agents=required_agents,
                                 **({"lineage": revision_lineage} if revision_lineage else {}))
        if revision_id is None:
            return None
    return {"objectiveId": objective_id, "changed": bool(changes), "changes": changes,
            "revision": revision + (1 if changes or force else 0), **public_brief(brief), "revisionId": revision_id}


REPLAN_AUDIT_ACTION = "objective.replanned_below_target"
_DECIDED = {"VERIFIED SUCCESS", "VERIFIED FAILURE", "INCONCLUSIVE"}
# Research lifecycles after which no further shortfall-driven plan is written.
_RESEARCH_CLOSED = frozenset({"verified_target_met", "window_closed_target_met", "window_closed_review_required",
                              "window_closed_prior_verified_target_met", "confirmation_inconsistent"})


def _scheduled_replan_scope(client: Any, org_id: str, goal: dict[str, Any]) -> tuple[str, str, str] | None:
    """The bound workspace name and id and the current revision a scheduled replan may write for.

    None for a promoted (review-only) objective, one with no bound active workspace
    (production is never guessed), or one whose plan holds member-confirmed inputs.
    """
    from app.services.objective_execution_scope import objective_environment_id

    metrics = goal.get("success_metrics") or {}
    if metrics.get("promotion"):
        return None
    bound_id = (metrics.get("contract") or {}).get("environmentId")
    if not bound_id:
        return None
    rows = client.table("environments").select("name").eq("org_id", org_id).eq(
        "id", bound_id).eq("is_active", True).limit(2).execute().data or []
    if len(rows) != 1 or not isinstance(rows[0].get("name"), str) or not rows[0]["name"].strip():
        return None
    environment_name = rows[0]["name"]
    if objective_environment_id(client, org_id, environment_name, goal) != bound_id:
        return None
    plan = goal.get("plan") or {}
    revision_id = _revision_id(plan)
    if not revision_id or _holds_confirmed_inputs(plan):
        return None
    return environment_name, bound_id, revision_id


def _acted_revision(client: Any, org_id: str, action: dict[str, Any]) -> str | None:
    """The revision an ACTIONED result executed under, proven from its claimed, approved run.

    Play parameters alone are not trusted; a receipt that reports a different revision
    than the proven one names none.
    """
    from app.services.verified_play_learning import _bound_learning_run, _receipt_plan_revision

    meta = action.get("metadata") if isinstance(action.get("metadata"), dict) else {}
    receipt = meta.get("governed_receipt") if isinstance(meta.get("governed_receipt"), dict) else {}
    source = receipt.get("source") if isinstance(receipt.get("source"), dict) else {}
    run = _bound_learning_run(client, org_id, str(receipt.get("runId") or ""),
                              meta.get("objective_environment_id"), str(source.get("environment") or ""))
    if not run:
        return None
    revision = _receipt_plan_revision(client, org_id, run, receipt, meta.get("objective_id"), meta.get("play_key"))
    lineage = receipt.get("lineage") if isinstance(receipt.get("lineage"), dict) else {}
    reported = lineage.get("planRevisionId")
    return None if reported and reported != revision else revision


def revision_results(client: Any, org_id: str, goal: dict[str, Any]) -> dict[str, Any] | None:
    """What the objective's current revision did and how it measured, or None if it has not acted.

    Only actions proven to have executed under this revision count. ``settled`` is False while
    any of their required measurements is undecided. ``withoutResult`` are the Plays whose
    actions earned no credited result; ``measurementId`` is the latest decision on them.
    """
    from app.plays.outcomes import list_play_business_results
    from app.services.objective_outcome_receipts import credit_objective_results

    objective_id = str(goal.get("id") or "")
    revision_id = _revision_id(goal.get("plan"))
    if not objective_id or not revision_id:
        return None
    rows = list_play_business_results(client, org_id, limit=5000, since=goal.get("created_at"), max_limit=5000)
    actions: dict[str, dict[str, Any]] = {}
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        if (str(meta.get("verification_state") or "") == "ACTIONED" and str(meta.get("objective_id") or "") == objective_id
                and row.get("id") and _acted_revision(client, org_id, row) == revision_id):
            actions[str(row["id"])] = row
    if not actions:
        return None
    decisions = [r for r in rows if isinstance(r.get("metadata"), dict)
                 and str(r["metadata"].get("verified_from_actioned_outcome_id") or "") in actions
                 and str(r["metadata"].get("verification_state") or "") in _DECIDED]
    credit = credit_objective_results([*actions.values(), *decisions], objective_id)
    by_play: dict[str, list[dict[str, Any]]] = {}
    for action_id, action in actions.items():
        play_key = str((action.get("metadata") or {}).get("play_key") or "")
        if play_key:
            mine = [d for d in decisions if str(d["metadata"].get("verified_from_actioned_outcome_id")) == action_id]
            by_play.setdefault(play_key, []).extend([action, *mine])
    without_result = sorted(k for k, played in by_play.items()
                            if credit_objective_results(played, objective_id)["creditedReceipts"] == 0)
    latest = max(decisions, key=lambda d: str(d.get("measured_at") or d.get("created_at") or ""), default=None)
    return {
        "revisionId": revision_id,
        "settled": credit["actionsAwaitingVerification"] == 0 and latest is not None,
        "measurementId": str(latest["id"]) if latest else None,
        "triedPlays": sorted(by_play),
        "withoutResult": without_result,
    }


def replan_below_target(client: Any, org_id: str, objective_id: str, *, settings: Any = None,
                        trigger: str = "schedule", now: datetime | None = None) -> dict[str, Any]:
    """When the current revision acted, its measurements settled and the objective is still
    below target, save a new revision that changes the approach, based on that measurement.

    Unknown progress never triggers it, nor does a closed or met lifecycle. The workspace is
    the objective's own bound, active one. The new revision carries ``replanLineage`` (the
    measurement, the previous revision, the actions before and after). It runs only through
    the normal Execute path, approval gates included; nothing here dispatches.
    """
    from app.services.business_metrics_service import _finite_measurement
    from app.services.objective_completion import CLOSED_OR_MET
    from app.services.objective_in_run_confirmation import target_settlement_required

    goal = load_objective(client, org_id, objective_id)
    outcome: dict[str, Any] = {"objectiveId": objective_id, "trigger": trigger}
    if goal is None or str(goal.get("status") or "") != "active":
        return {**outcome, "outcome": "not_active"}
    scope = _scheduled_replan_scope(client, org_id, goal)
    if scope is None:
        return {**outcome, "outcome": "workspace_unavailable"}
    environment_name, bound_id, revision_id = scope
    if target_settlement_required(settings, org_id, environment_name, goal):
        return {**outcome, "outcome": "target_settlement_pending", "revisionId": revision_id}
    results = revision_results(client, org_id, goal)
    if results is None:
        return {**outcome, "outcome": "revision_not_acted"}
    if not results["settled"]:
        return {**outcome, "outcome": "measurement_pending", "revisionId": results["revisionId"]}
    progress = objective_progress(client, org_id, objective_id, **({"decision_at": now} if now else {})) or {}
    remaining = progress.get("remaining")
    # A measurement read for a concurrently changed plan is not this revision's.
    if (not _finite_measurement(remaining)
            or progress.get("revisionId") not in (None, results["revisionId"])):
        return {**outcome, "outcome": "progress_unknown", "revisionId": results["revisionId"]}
    if remaining <= 0:
        return {**outcome, "outcome": "target_met", "revisionId": results["revisionId"]}
    if ((progress.get("completionLifecycle") or {}).get("status") in CLOSED_OR_MET
            or (progress.get("researchLifecycle") or {}).get("status") in _RESEARCH_CLOSED):
        return {**outcome, "outcome": "lifecycle_closed", "revisionId": results["revisionId"]}
    # The successor records which verified shortfall it answers, so a later tick does not
    # replan again from the same evidence. It is not a gate here: this revision acted.
    _, _, _, evidence = _scheduled_shortfall((goal.get("success_metrics") or {}).get("contract") or {}, progress,
                                             bound_id=bound_id, objective_id=objective_id,
                                             revision_id=revision_id, now=now or _now())
    lineage = {"basedOnMeasurementId": results["measurementId"], "trigger": trigger,
               "measured": {"current": progress.get("current"), "target": progress.get("target"),
                            "remaining": remaining, "metricKey": progress.get("metricKey")}}
    replanned = replan_objective(client, org_id, objective_id, environment_name=environment_name, settings=settings,
                                 reason="below_target", without_result=set(results["withoutResult"]), lineage=lineage,
                                 require_workspace_binding=True, expected_revision=results["revisionId"],
                                 shortfall_evidence=evidence, **({"decision_at": now} if now else {}))
    if not replanned:
        return {**outcome, "outcome": "not_replanned", "revisionId": results["revisionId"]}
    outcome.update({"previousRevisionId": results["revisionId"], "basedOnMeasurementId": results["measurementId"],
                    "withoutResult": results["withoutResult"]})
    if not replanned["changed"]:
        # Every runnable alternative has been tried: no repeat revision; a member decides next.
        outcome["outcome"] = "no_alternative"
        # A separate scheduled review can still save the verified shortfall.
        # Bind its evidence to this workspace and observation across the reload.
        if trigger == "schedule" and evidence:
            outcome.update({"shortfallSignal": evidence, "environmentId": bound_id})
    else:
        outcome.update({"outcome": "replanned", "revisionId": replanned["revisionId"],
                        "changes": replanned["changes"]})
    _record_replan(client, org_id, goal, outcome)
    return outcome


def _record_replan(client: Any, org_id: str, goal: dict[str, Any], outcome: dict[str, Any]) -> None:
    logger.info("objective_replan_below_target objective_id=%s outcome=%s", outcome.get("objectiveId"),
                outcome.get("outcome"))
    continuation = (goal.get("success_metrics") or {}).get("continuation") or {}
    actor = continuation.get("actorId") if isinstance(continuation, dict) else None
    if not actor:
        return  # the revision's replanLineage is the durable record; the audit needs a member actor
    try:
        from app.workflows.audit import write_audit_event

        write_audit_event(client, org_id, str(actor), REPLAN_AUDIT_ACTION, "goal", str(outcome["objectiveId"]), outcome)
    except Exception as exc:  # noqa: BLE001
        logger.warning("objective_replan_audit_failed objective_id=%s err=%s", outcome.get("objectiveId"), exc)


def _verified_shortfall_signal(progress: dict[str, Any] | None, *, direction: str, unit: str, now: datetime) -> str | None:
    """Stable evidence identity: unknown, NaN, bool and stale payloads cannot trigger."""
    if not isinstance(progress, dict) or progress.get("currentStatus") != "verified":
        return None
    remaining, current, target = (progress.get(k) for k in ("remaining", "current", "target"))
    from app.services.business_metrics_service import _finite_measurement

    if not all(_finite_measurement(v) for v in (remaining, current, target)) or remaining <= 0:
        return None
    if direction not in {"increase", "decrease"} or remaining != max(
            0, float(target) - float(current) if direction == "increase" else float(current) - float(target)):
        return None
    primary = next((m for m in progress.get("metrics") or []
                    if m.get("metricKey") == progress.get("metricKey")), {})
    count = primary.get("verifiedResultCount")
    if (primary.get("status") != "verified" or type(count) is not int or count <= 0
            or not progress.get("metricKey") or not progress.get("period")
            or not unit or unit == "currency" or primary.get("unit") != unit
            or not _finite_measurement(primary.get("value")) or primary["value"] != current):
        return None
    from app.plays.impact import RANGE_DAYS

    try:
        stamp = datetime.fromisoformat(str(primary.get("latestVerifiedAt")).replace("Z", "+00:00"))
        days = RANGE_DAYS[PERIOD_RANGE[progress["period"]]]
        if not stamp.tzinfo or not now - timedelta(days=days) <= stamp <= now:
            return None
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
    evidence = [progress.get("metricKey"), progress.get("period"), float(target),
                float(current), float(remaining), primary.get("verifiedResultCount"),
                primary.get("latestVerifiedAt")]  # retain persisted replay identity across upgrades
    return hashlib.sha256(json.dumps(evidence, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _dated_progress_outcome(progress: dict, contract: dict, workspace: str) -> dict | None:
    """Check the dated measurement packet before using it as a planning signal."""
    from app.outcome_packs.monetary import currency_code, finite_number

    target = contract.get("target") or {}
    window = target.get("window") or {}
    outcome = progress.get("datedOutcome") or {}
    if (progress.get("currentStatus") != "verified"
            or progress.get("measurementScope") != "receipted_objective_contribution"
            or outcome.get("basis") != "receipted_objective_contribution"
            or outcome.get("status") not in {"behind", "missed", "met", "on_pace"}
            or outcome.get("environmentId") != workspace
            or outcome.get("windowStart") != window.get("start")
            or outcome.get("windowEnd") != window.get("end")
            or outcome.get("target") != target.get("value")
            or outcome.get("metricKey") != contract.get("metricKey")
            or outcome.get("currency") != currency_code(target.get("currency"))
            or not all(finite_number(outcome.get(k)) for k in ("measured", "expected", "target"))
            or outcome["target"] <= 0 or outcome["measured"] != progress.get("current")
            or (outcome["status"] == "met") != (outcome["measured"] >= outcome["target"])
            or (outcome["status"] == "behind" and outcome["measured"] >= outcome["expected"])
            or type(outcome.get("evidenceCount")) is not int or outcome["evidenceCount"] <= 0
            or not isinstance(outcome.get("evidenceFingerprint"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", outcome["evidenceFingerprint"])):
        return None
    return outcome


# Bounded process-local rotation; a restart resets the cursor, not plan state.
# The persisted successor fence remains the cross-worker write authority.
_replan_scan_lock = Lock()
_replan_scan_cursors: OrderedDict[str | None, str] = OrderedDict()


def _scan_active_objectives(client: Any, org_id: str | None, limit: int) -> list[dict[str, Any]]:
    if type(limit) is not int or limit <= 0:
        return []
    limit = min(limit, 1000)
    with _replan_scan_lock:
        cursor = _replan_scan_cursors.get(org_id)

        def page(after: str | None) -> list[dict[str, Any]]:
            query = client.table("goals").select("id, org_id, status, updated_at").eq(
                "category", GOAL_CATEGORY).eq("status", "active")
            if org_id:
                query = query.eq("org_id", org_id)
            if after:
                query = query.gt("id", after)
            return query.order("id").limit(limit).execute().data or []

        rows = page(cursor)
        if not rows and cursor:
            rows = page(None)
        if len(rows) >= limit and rows[-1].get("id"):
            _replan_scan_cursors[org_id] = str(rows[-1]["id"])
            _replan_scan_cursors.move_to_end(org_id)
            if len(_replan_scan_cursors) > 128:
                _replan_scan_cursors.popitem(last=False)
        else:
            _replan_scan_cursors.pop(org_id, None)
        return rows


def _scheduled_shortfall(contract: dict[str, Any], progress: dict[str, Any] | None, *, bound_id: str,
                         objective_id: str, revision_id: str | None, now: datetime) -> tuple:
    """The verified shortfall a scheduled tick acts on: ``(same_progress, agreed, outcome, signal)``.

    ``signal`` identifies the evidence. A revision that records it is not replanned
    again for the same evidence, whichever scheduled path saved it.
    """
    from app.services.objective_completion import (
        agreed_dated_target,
        validated_dated_outcome,
    )

    # A measurement read for a concurrently changed plan cannot trigger this revision.
    target = contract.get("target") or {}
    same_progress = bool(contract.get("definitionConfirmed") and not contract.get("constraints")
                         and contract.get("unit")
                         and progress and progress.get("revisionId") == revision_id
                         and progress.get("metricKey") == contract.get("metricKey")
                         and progress.get("target") == target.get("value")
                         and progress.get("period") == (target.get("period") or "month"))
    dated = target.get("window")
    signal = None
    agreed = agreed_dated_target(contract, bound_id) if dated else None
    outcome = validated_dated_outcome(progress, contract, bound_id, objective_id=objective_id,
        revision_id=revision_id, now=now) if same_progress and agreed else None
    if same_progress:
        if dated and outcome and outcome["status"] == "behind":
            signal = "dated:" + outcome["status"] + ":" + outcome["evidenceFingerprint"]
        elif not dated and contract["unit"] != "currency":
            signal = _verified_shortfall_signal(progress, direction=contract.get("direction") or "increase",
                                                unit=contract["unit"], now=now)
    return same_progress, agreed, outcome, signal


def _shortfall_lineage(below: dict[str, Any], progress: dict[str, Any], *, objective_id: str,
                       bound_id: str, revision_id: str, signal: str) -> dict[str, Any] | None:
    """Carry the settled revision's measurement only across an identical scheduled shortfall."""
    if (not signal or below.get("outcome") != "no_alternative" or below.get("trigger") != "schedule"
            or below.get("objectiveId") != objective_id or below.get("environmentId") != bound_id
            or below.get("previousRevisionId") != revision_id or progress.get("revisionId") != revision_id
            or below.get("shortfallSignal") != signal or not below.get("basedOnMeasurementId")):
        return None
    return {"basedOnMeasurementId": below["basedOnMeasurementId"], "trigger": "schedule",
            "measured": {key: progress.get(key) for key in ("current", "target", "remaining", "metricKey")}}


def replan_due_objectives(
    client: Any,
    *,
    settings: Any = None,
    org_id: str | None = None,
    now: datetime | None = None,
    limit: int = 50,
) -> dict[str, int]:
    """Replan aged, provider-blocked, or verifiably below-target bound objectives."""
    now = now if now is not None else _now()
    if now.utcoffset() is None:
        return {"scanned": 0, "replanned": 0}
    now = now.astimezone(timezone.utc)
    try:
        goals = _scan_active_objectives(client, org_id, limit)
    except Exception as exc:
        logger.warning("objective_replan_scan_failed err=%s", exc)
        return {"scanned": 0, "replanned": 0}
    from app.services.capability_availability import load_blocks
    from app.services.objective_execution_scope import objective_environment_id
    from app.services.objective_completion import CLOSED_OR_MET, dated_completion_lifecycle

    replanned = 0
    for goal in goals:
        goal_org = str(goal.get("org_id") or "")
        if not goal_org or (org_id and goal_org != org_id):
            continue
        try:
            # Results-driven first: a revision that acted, settled and is still below target.
            # It applies the same workspace, promotion and settlement checks as the rest.
            try:
                below = replan_below_target(client, goal_org, str(goal["id"]), settings=settings,
                                            trigger="schedule", now=now)
            except Exception as exc:  # the checks below still decide this objective
                logger.warning("objective_below_target_replan_failed goal_id=%s err=%s", goal.get("id"), exc)
                below = {}
            if below.get("outcome") == "replanned":
                replanned += 1
                continue
            current = load_objective(client, goal_org, str(goal["id"]))
            if not current or current.get("status") != "active":
                continue
            # Review-only promoted objectives have no authorized measurement path, and
            # production is never guessed for a scheduled write.
            scope = _scheduled_replan_scope(client, goal_org, current)
            if scope is None:
                continue
            environment_name, bound_id, revision_id = scope
            contract = (current.get("success_metrics") or {}).get("contract") or {}
            plan = current.get("plan") or {}
            # For the qualified unattended targetless path, settlement must
            # win the same successor fence before any scheduled strategy change.
            # No authority or measurement is inferred while the gate is pending.
            from app.services.objective_in_run_confirmation import target_settlement_required, settle_confirmed_target

            if target_settlement_required(settings, goal_org, environment_name, current):
                replanned += int(settle_confirmed_target(client, settings, goal_org, environment_name, current, now=now))
                continue
            impact = plan.get("estimated_impact") or {}
            try:
                planned_at = datetime.fromisoformat(str(impact.get("planned_at") or "").replace("Z", "+00:00"))
                stale = planned_at.tzinfo is None or planned_at < now - REPLAN_EVERY
            except (TypeError, ValueError):
                stale = True
            try:
                progress = objective_progress(client, goal_org, str(goal["id"]), decision_at=now)
            except Exception as exc:  # noqa: BLE001
                # A failed read is unknown progress: no shortfall and no verdict are
                # claimed, and a closed window stays closed. It must not also stop an
                # aged or provider-blocked plan from being replanned.
                logger.warning("objective_replan_progress_unavailable goal_id=%s err=%s", goal.get("id"), exc)
                progress = None
            target = contract.get("target") or {}
            dated = target.get("window")
            same_progress, agreed, outcome, signal = _scheduled_shortfall(
                contract, progress, bound_id=bound_id, objective_id=str(goal["id"]), revision_id=revision_id, now=now)
            below_target = bool(signal and signal != impact.get("shortfallSignal"))
            verdict = None
            if same_progress and agreed:
                _, end = agreed
                if end and now.astimezone(timezone.utc).date() > end:
                    previous_verdict = impact.get("datedVerdict") or {}
                    if (previous_verdict.get("window") != dated or previous_verdict.get("target") != target.get("value")
                            or previous_verdict.get("currency") != target.get("currency")):
                        previous_verdict = {}
                    conclusively_measured = bool(outcome and outcome["status"] in {"met", "missed"})
                    # A failed read never overwrites previously verified evidence.
                    if conclusively_measured or not previous_verdict.get("evidenceFingerprint"):
                        from app.services.objective_strategic_intelligence import _digest

                        # Receipted contributions are not a census of all business results.
                        # Meeting the absolute target establishes a lower bound; a missed
                        # contribution target is not proof the whole business missed it.
                        status = "succeeded" if conclusively_measured and outcome["status"] == "met" else "inconclusive"
                        fingerprint = outcome.get("evidenceFingerprint") if conclusively_measured else None
                        identity = _digest([bound_id, goal["id"], contract.get("metricKey"), target, status, fingerprint])
                        if identity != previous_verdict.get("identity"):
                            verdict = {"identity": identity, "verdict": status, "window": dated,
                                       "target": target.get("value"), "currency": target.get("currency"),
                                       "scope": "receipted_objective_contribution",
                                       "evidenceFingerprint": fingerprint, "recordedAt": now.isoformat(),
                                       **({"contributionStatus": outcome["status"], "evidence": outcome} if conclusively_measured else {})}
            if contract.get("targetConfirmation"):
                from app.services.objective_research_lifecycle import research_lifecycle

                lifecycle = research_lifecycle(current, progress or {}, now=now) or {}
                if lifecycle.get("status") in _RESEARCH_CLOSED:
                    if verdict and lifecycle.get("status") != "confirmation_inconsistent":
                        # Record the existing dated verdict exactly once; never treat closed/missed
                        # contribution pace as authority for another execution or below-target cycle.
                        result = replan_objective(client, goal_org, str(goal["id"]),
                            environment_name=environment_name, settings=settings, reason="dated_outcome_verdict",
                            force=True, require_workspace_binding=True, expected_revision=revision_id,
                            verified_progress=progress, dated_verdict=verdict, decision_at=now)
                        replanned += int(bool(result and result.get("revisionId") and result["revisionId"] != revision_id))
                    continue
            elif dated:
                completion = dated_completion_lifecycle(current, progress, now=now) or {}
                if completion.get("status") in CLOSED_OR_MET:
                    # Persist only a terminal verdict, never another shortfall/provider-driven plan.
                    if verdict:
                        result = replan_objective(client, goal_org, str(goal["id"]),
                            environment_name=environment_name, settings=settings, reason="dated_outcome_verdict",
                            force=True, require_workspace_binding=True, expected_revision=revision_id,
                            verified_progress=progress, dated_verdict=verdict, decision_at=now)
                        replanned += int(bool(result and result.get("revisionId") and result["revisionId"] != revision_id))
                    continue
            active_blocks = load_blocks(client, goal_org, now=now)
            blocked = {b.vendor for b in active_blocks if b.action == "*"}
            blocked_actions = {b.action for b in active_blocks if b.action != "*"}
            uses_blocked = any(
                v in blocked for step in plan.get("proposed_steps") or [] for v in (step.get("capabilityVendors") or {}).values()
            ) or any(
                a in blocked_actions for step in plan.get("proposed_steps") or [] for a in (step.get("capabilityActions") or {}).values()
            )
            # A verified loss can be the first outcome, before the primary
            # metric has any counted success. Unknown progress is not claimed
            # as a shortfall; a complete, qualified strategy cohort can still
            # improve the proposed order. A met target does not trigger this.
            unknown_progress = (same_progress and not dated and contract["unit"] != "currency" and progress.get("currentStatus") == "no_verified_evidence"
                                and progress.get("current") is None and progress.get("remaining") is None)
            adaptive = bool((signal or unknown_progress)
                            and _verified_reuse_qualification(environment_name, settings, client=client, org_id=goal_org))
            if stale or uses_blocked or below_target or adaptive or verdict:
                lineage = None
                if below_target and signal and progress:
                    lineage = _shortfall_lineage(below, progress, objective_id=str(goal["id"]),
                                                 bound_id=bound_id, revision_id=revision_id, signal=signal)
                if below.get("outcome") == "no_alternative" and not lineage and not verdict:
                    continue  # no matching new observation to record on this revision
                result = replan_objective(
                    client, goal_org, str(goal["id"]), environment_name=environment_name, settings=settings,
                    reason=("provider_unavailable" if uses_blocked else "below_target" if below_target
                            else "dated_outcome_verdict" if verdict else "scheduled" if stale else "verified_strategy_change"),
                    force=stale or below_target or bool(verdict), require_workspace_binding=True,
                    shortfall_signal=signal if below_target else None, expected_revision=revision_id,
                    verified_progress=progress if signal or adaptive or verdict else None,
                    decision_at=now,
                    **({"lineage": lineage} if lineage else {}),
                    **({"dated_verdict": verdict} if verdict else {}),
                )
                replanned += int(bool(result and result.get("revisionId") and result["revisionId"] != revision_id))
        except Exception as exc:
            logger.warning("objective_replan_failed goal_id=%s err=%s", goal.get("id"), exc)
    return {"scanned": len(goals), "replanned": replanned}


def execution_requests(goal_plan_steps: list[dict[str, Any]], installations: dict[str, dict[str, Any]], objective_id: str) -> list[dict[str, Any]]:
    """What each plan step needs before it can run under the canonical Play runtime."""
    out = []
    for step in goal_plan_steps:
        install = installations.get(step["playKey"]) or {}
        mode = str(install.get("operating_mode") or "")
        reason = None
        if step.get("status") != "ready":
            state = "not_started"
            reason = "This step is recommendation-only until its required capabilities are ready. Replan before executing."
        elif _set_aside(step):
            state = "not_started"
            reason = "This step is set aside: its verified result did not move this goal. Review the other steps, or request a new plan."
        elif step.get("measurementEligibility") == "advisory":
            state = "not_started"
            reason = "This step is recommendation-only. Its write cannot verify the Goal metric."
        elif not install or not install.get("id"):
            state = "needs_setup"
        elif mode not in {"ACT WITH APPROVAL", "ACT WITHIN POLICY"}:
            state = "needs_action_mode"
        else:
            state = "runnable"
        out.append(
            {
                "playKey": step["playKey"],
                "name": step["name"],
                "state": state,
                "installationId": install.get("id"),
                "objectiveId": objective_id,
                "capabilityVendors": step.get("capabilityVendors") or {},
                **({"reason": reason} if reason else {}),
            }
        )
    return out


def capability_resources_for_planner(brief: dict[str, Any]) -> dict[str, Any]:
    """task_state entries the cognitive planner composes (objective_contract + capability_resources)."""
    from app.capability_ontology.registry import get_capability

    required: set[str] = set()
    writes: set[str] = set()
    for step in (brief.get("plan") or {}).get("steps") or []:
        for capability in step.get("capabilityVendors") or {}:
            required.add(capability)
            definition = get_capability(capability)
            if definition is not None and definition.kind == "write":
                writes.add(capability)
    context = brief.get("_context") or {}
    resources = [
        {
            "resource_id": r.resource_id,
            "kind": r.kind,
            "capabilities": sorted(r.capabilities),
            "connected": r.connected,
            "writable": r.writable,
            "verified": r.verified,
            "priority": r.priority,
        }
        for r in (capability_resources(context, required) if context else [])
    ]
    contract = brief.get("contract") or {}
    return {
        "objective_contract": {
            "objective": contract.get("statement"),
            "metric_key": contract.get("metricKey"),
            "required_capabilities": sorted(required),
            "write_capabilities": sorted(writes),
            "requires_write": False,
        },
        "capability_resources": resources,
    }


