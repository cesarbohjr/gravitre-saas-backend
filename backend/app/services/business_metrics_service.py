"""Business metric values computed only from source-of-record verified Play results.

Definitions come from the canonical catalog (Outcome Pack metrics + legacy
platform defaults, with ``org_metric_definitions`` overrides winning). Values
come only from counted VERIFIED SUCCESS rows on the Play outcome ledger. No
verified evidence means ``value: null`` with a reason, never ``0``.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any

from app.outcome_packs.monetary import currency_code, finite_number
from app.plays.impact import counts_in_total, range_since
from app.plays.outcomes import list_play_business_results

TRUTH_RULE = (
    "Values come only from results verified by re-reading the source of record. "
    "Missing evidence is shown as unknown, never as zero."
)

DEPARTMENTS = [
    {"id": "growth", "label": "Growth"},
    {"id": "marketing", "label": "Marketing"},
    {"id": "sales", "label": "Sales"},
    {"id": "customer_success", "label": "Customer Success"},
    {"id": "support", "label": "Support"},
    {"id": "msp", "label": "MSP Service Desk"},
    {"id": "operations", "label": "Operations"},
    {"id": "finance", "label": "Finance"},
    {"id": "executive", "label": "Executive"},
]


def _definitions(client: Any, org_id: str) -> dict[str, dict[str, Any]]:
    from app.services.cognitive_metrics import list_metric_definitions, list_platform_defaults

    out: dict[str, dict[str, Any]] = {}
    for row in list_platform_defaults():
        key = str(row.get("metric_key") or "").lower()
        out[key] = {**row, "owner": "platform"}
    for row in list_metric_definitions(client, org_id, limit=500):
        key = str(row.get("metric_key") or "").lower()
        base = out.get(key, {"metric_key": key, "kind": "business", "aggregation": "count", "unit": "count"})
        out[key] = {
            **base,
            "label": row.get("label") or base.get("label") or key,
            "formula": row.get("formula") or base.get("formula"),
            "source_system": row.get("source_system") or base.get("source_system"),
            "owner": "org",
        }
    return out


def _public_definition(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "metricKey": row.get("metric_key"),
        "label": row.get("label") or row.get("metric_key"),
        "description": row.get("description") or row.get("formula") or "",
        "department": row.get("department"),
        "departments": list(row.get("departments") or []),
        "kind": row.get("kind") or "business",
        "unit": row.get("unit") or "count",
        "direction": "down" if row.get("direction") == "decrease" else "up",
        "sourceSystem": row.get("source_system"),
        "sourceRecordType": row.get("source_record_type"),
        "verificationMethod": row.get("verification_recipe"),
        "aggregation": row.get("aggregation") or "count",
        "numerator": row.get("numerator"),
        "denominator": row.get("denominator"),
        "owner": row.get("owner") or "platform",
        "packs": list(row.get("packs") or []),
        "verifiable": bool(row.get("verification_recipe")) or row.get("aggregation") == "ratio",
    }


def business_metric_catalog(client: Any, org_id: str) -> dict[str, Any]:
    defs = _definitions(client, org_id)
    return {
        "metrics": [_public_definition(row) for _, row in sorted(defs.items())],
        "departments": DEPARTMENTS,
    }


def workspace_play_results(client: Any, org_id: str, rows: list[dict[str, Any]], *,
                           environment_id: str, environment_name: str) -> list[dict[str, Any]]:
    """Admit only ledger rows whose originating run is bound to this workspace ID.

    A display name, copied result metadata, or reused environment name is not
    workspace authority. Legacy/unbound results remain in org-wide reporting,
    but cannot drive a scoped Objective's automatic replan.
    """
    ids = sorted({str(r["workflow_run_id"]) for r in rows if r.get("workflow_run_id")})
    runs = {}
    for offset in range(0, len(ids), 100):
        batch = ids[offset:offset + 100]
        query = client.table("workflow_runs").select("id,org_id,environment,parameters").eq("org_id", org_id)
        if hasattr(query, "in_"):
            found = query.in_("id", batch).execute().data or []
        else:
            # Small storage adapters may expose only equality filtering.
            found = [r for run_id in batch for r in (
                client.table("workflow_runs").select("id,org_id,environment,parameters")
                .eq("org_id", org_id).eq("id", run_id).limit(1).execute().data or [])]
        for run in found:
            params = run.get("parameters") or {}
            if (str(run.get("org_id")) == org_id and run.get("environment") == environment_name
                    and isinstance(params, dict) and str(params.get("_core_objective_environment")) == environment_id):
                runs[str(run["id"])] = params
    scoped = []
    for row in rows:
        params = runs.get(str(row.get("workflow_run_id")))
        if params is None or str(row.get("org_id")) != org_id:
            continue
        meta = row.get("metadata") or {}
        if not isinstance(meta, dict):
            continue
        play = params.get("play") or {}
        if (not isinstance(play, dict)
                or (meta.get("objective_id") and meta.get("objective_id") != play.get("objective_id"))
                or (meta.get("play_key") and meta.get("play_key") != play.get("key"))):
            continue
        source = meta.get("measurement_source") or {}
        if source and (not isinstance(source, dict) or source.get("environment") != environment_name):
            continue
        scoped.append(row)
    return scoped


def aware_moment(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else None


def _verified_rows(client: Any, org_id: str, range_key: str | None, *,
                   environment_id: str | None = None, environment_name: str | None = None,
                   decision_at: datetime | None = None, results: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    since = range_since(range_key, decision_at=decision_at)
    if results is None:
        rows = list_play_business_results(client, org_id, limit=5000, since=since, max_limit=5000,
                                          **({"paginate": True} if environment_id else {}))
    else:  # The caller read a window at least this long.
        start = datetime.fromisoformat(since) if since else None
        rows = [row for row in results if start is None or ((at := aware_moment(row.get("created_at"))) and at >= start)]
    if environment_id:
        if not environment_name:
            return []
        rows = workspace_play_results(client, org_id, rows, environment_id=environment_id, environment_name=environment_name)
    out = []
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        if str(meta.get("verification_state") or "").upper() == "VERIFIED SUCCESS":
            out.append(row)
    return out


def _finite_measurement(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _aggregate(definition: dict[str, Any], rows: list[dict[str, Any]], *,
               window: tuple[datetime | None, datetime] | None = None) -> dict[str, Any]:
    """Aggregate counted verified rows for one non-ratio metric."""
    counted = [r for r in rows if counts_in_total(r.get("metadata") or {})]
    assisted = len(rows) - len(counted)
    latest = max((str(r.get("measured_at") or r.get("created_at") or "") for r in counted), default=None) or None
    base = {"verifiedResultCount": len(counted), "assistedResultCount": assisted, "latestVerifiedAt": latest}
    if not counted:
        reason = (
            "No source-of-record verification is declared for this metric yet."
            if not definition.get("verification_recipe")
            else "No Play result for this metric has been verified in the source system yet."
        )
        return {**base, "value": None, "currency": None, "status": "no_verified_evidence", "reason": reason}
    aggregation = definition.get("aggregation") or "count"
    unit = definition.get("unit") or "count"
    if any((r.get("metadata") or {}).get("unit") not in (None, "", unit) for r in counted):
        return {**base, "value": None, "currency": None, "status": "insufficient_data",
                "reason": "Counted results do not all use the metric's defined unit."}
    if window:
        # Strategic reads require explicit canonical source verification, not
        # a legacy success label or implicit counted flag. Reject the entire
        # measurement rather than silently dropping an unproven contribution.
        if any((r.get("metadata") or {}).get("source_of_record_verified") is not True
               or (r.get("metadata") or {}).get("counted_in_total") is not True for r in counted):
            return {**base, "value": None, "currency": None, "status": "insufficient_data",
                    "reason": "A counted result lacks explicit independent source verification."}
        start, end = window
        for row in counted:
            try:
                stamp = datetime.fromisoformat(str(row.get("measured_at") or row.get("created_at")).replace("Z", "+00:00"))
                if stamp.tzinfo is None or stamp > end or (start is not None and stamp < start):
                    raise ValueError("Invalid measurement window")
            except (TypeError, ValueError, OverflowError):
                return {**base, "value": None, "currency": None, "status": "insufficient_data",
                        "reason": "A counted result has a measurement time outside the verified reporting window."}
    from app.outcome_packs.monetary import currency_code

    currencies = {currency_code((r.get("metadata") or {}).get("currency")) for r in counted}
    if definition.get("unit") == "currency" and (len(currencies) != 1 or None in currencies):
        return {**base, "value": None, "currency": None, "status": "insufficient_data",
                "reason": "Every counted monetary result must identify the same currency."}
    currency = next(iter(currencies)) if len(currencies) == 1 else None
    currency = currency or None
    raw = ([r.get("after_value") for r in counted] if aggregation == "avg"
           else [(r.get("metadata") or {}).get("delta_value") for r in counted])
    # Do not silently omit a counted result or treat an absent delta as zero.
    # A partial sum/average can falsely trigger a strategic shortfall.
    if not all(_finite_measurement(v) for v in raw):
        return {**base, "value": None, "currency": currency, "status": "insufficient_data",
                "reason": "At least one counted verified result has no finite numeric measurement."}
    value = sum(float(v) for v in raw)
    if aggregation == "avg":
        value /= len(raw)
    if not _finite_measurement(value):
        return {**base, "value": None, "currency": currency, "status": "insufficient_data",
                "reason": "The aggregate exceeds the supported numeric range."}
    return {**base, "value": value, "currency": currency, "status": "verified", "reason": None}


def _definition_identity(definitions: dict[str, Any], key: str, seen: tuple[str, ...] = ()) -> str | None:
    """Fingerprint the actual aggregation semantics, including ratio dependencies."""
    definition = definitions.get(key)
    if not definition or key in seen:
        return None
    fields = ("metric_key", "aggregation", "unit", "formula", "source_system", "source_record_type",
              "verification_recipe", "numerator", "denominator", "direction", "owner")
    data = [definition.get(field) for field in fields]
    if definition.get("aggregation") == "ratio":
        for component in ("numerator", "denominator"):
            child = _definition_identity(definitions, str(definition.get(component) or ""), (*seen, key))
            if child is None:
                return None
            data.append(child)
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def compute_business_metrics(
    client: Any,
    org_id: str,
    *,
    range_key: str | None = "30d",
    metric_keys: list[str] | None = None,
    environment_id: str | None = None,
    environment_name: str | None = None,
    decision_at: datetime | None = None,
    results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    at = decision_at if decision_at is not None else datetime.now(timezone.utc)
    if at.utcoffset() is None:
        raise ValueError("Business measurement clock must be timezone-aware")
    at = at.astimezone(timezone.utc)
    defs = _definitions(client, org_id)
    since = range_since(range_key, decision_at=at)
    rows = _verified_rows(client, org_id, range_key, environment_id=environment_id, environment_name=environment_name,
                          decision_at=at, results=results)
    window = ((datetime.fromisoformat(since) if since else None), at) if environment_id else None
    by_metric: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key = str((row.get("metadata") or {}).get("metric_key") or "").lower()
        by_metric.setdefault(key, []).append(row)

    wanted = [k.strip().lower() for k in (metric_keys or sorted(defs)) if k and k.strip()]
    cache: dict[str, dict[str, Any]] = {}

    def value_for(key: str) -> dict[str, Any]:
        if key in cache:
            return cache[key]
        definition = defs.get(key)
        if definition is None:
            cache[key] = {"metricKey": key, "value": None, "unit": None, "currency": None, "status": "not_defined",
                          "reason": "This metric is not defined for your workspace.", "verifiedResultCount": 0,
                          "assistedResultCount": 0, "latestVerifiedAt": None}
            return cache[key]
        unit = definition.get("unit") or "count"
        if definition.get("aggregation") == "ratio":
            num = value_for(str(definition.get("numerator") or ""))
            den = value_for(str(definition.get("denominator") or ""))
            if not _finite_measurement(num["value"]) or not _finite_measurement(den["value"]) or den["value"] == 0:
                result = {"value": None, "currency": None, "status": "no_verified_evidence" if den["value"] is None else "insufficient_data",
                          "reason": f"Needs verified {definition.get('numerator')} and {definition.get('denominator')}.",
                          "verifiedResultCount": num["verifiedResultCount"] + den["verifiedResultCount"],
                          "assistedResultCount": 0, "latestVerifiedAt": max(filter(None, [num["latestVerifiedAt"], den["latestVerifiedAt"]]), default=None)}
            else:
                ratio = float(num["value"]) / float(den["value"])
                result = {"value": ratio * 100 if unit == "percent" else ratio, "currency": None, "status": "verified", "reason": None,
                          "verifiedResultCount": num["verifiedResultCount"] + den["verifiedResultCount"],
                          "assistedResultCount": num["assistedResultCount"] + den["assistedResultCount"],
                          "latestVerifiedAt": max(filter(None, [num["latestVerifiedAt"], den["latestVerifiedAt"]]), default=None)}
        else:
            result = _aggregate(definition, by_metric.get(key, []), window=window)
        cache[key] = {"metricKey": key, "unit": unit, "measurementDefinitionId": _definition_identity(defs, key), **result}
        return cache[key]

    return {
        "range": range_key,
        "metrics": [value_for(key) for key in wanted],
        "truthRule": TRUTH_RULE,
    }


def business_metric_evidence(
    client: Any,
    org_id: str,
    metric_key: str,
    *,
    range_key: str | None = "30d",
    limit: int = 100,
) -> dict[str, Any]:
    key = str(metric_key or "").strip().lower()
    summary = compute_business_metrics(client, org_id, range_key=range_key, metric_keys=[key])["metrics"][0]
    rows = list_play_business_results(client, org_id, limit=5000, since=range_since(range_key), max_limit=5000)
    contributions = []
    exceptions = []
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        if str(meta.get("metric_key") or "").lower() != key:
            continue
        state = str(meta.get("verification_state") or "").upper()
        play_key = str(meta.get("play_key") or "")
        if state == "VERIFIED SUCCESS":
            contributions.append(
                {
                    "outcomeId": row.get("id"),
                    "playKey": play_key,
                    "value": meta.get("delta_value"),
                    "resultValue": row.get("after_value"),
                    "baselineValue": row.get("before_value"),
                    "unit": meta.get("unit"),
                    "currency": meta.get("currency"),
                    "attributionType": meta.get("attribution_type"),
                    "attributionWeight": meta.get("attribution_weight"),
                    "countedInTotal": counts_in_total(meta),
                    "sourceRecords": list(meta.get("source_records") or []),
                    "verificationMethod": meta.get("verification_method"),
                    "verifiedAt": row.get("measured_at") or row.get("created_at"),
                    "evidenceHref": f"/plays/{play_key}/results/{row.get('id')}",
                }
            )
        elif state in {"VERIFIED FAILURE", "INCONCLUSIVE"}:
            exceptions.append(
                {
                    "outcomeId": row.get("id"),
                    "kind": "verified_failure" if state == "VERIFIED FAILURE" else "inconclusive",
                    "message": meta.get("inconclusive_reason")
                    or ("The source record shows this result did not happen." if state == "VERIFIED FAILURE" else "No decisive evidence."),
                    "playKey": play_key,
                }
            )
    return {
        **summary,
        "range": range_key,
        "contributions": contributions[: max(1, min(int(limit), 500))],
        "exceptions": exceptions[:100],
    }
