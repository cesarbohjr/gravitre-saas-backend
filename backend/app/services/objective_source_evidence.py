"""Source-of-record evidence for an objective plan (DG-001 stages 3-4, gap D02/D03).

Before Gravitre recommends a plan it reads the metric's own system of record and
says what it found. Everything this module reads comes from the metric's
definition and verification recipe, never from provider-specific code:

* the census read is the source system's catalog ``<record_type>s.list`` read action;
* listed records are independently re-read through Core: an eligible native
  batch uses the same admitted read and connector; other recipes retain their
  individual ``invoke_compiled_read`` path;
* each record is scored with the recipe's own contribution rule for the metric
  (``evaluate_contribution``), so planning and measurement count the same way.

The packet keeps three things apart:

* ``facts``: counts and sums over records Gravitre actually read, each with the
  record ids it rests on;
* ``estimates``: rates and potentials derived from those facts, each with its
  method and sample size;
* ``unknowns``: what the read could not establish (no source defined, not
  connected, read refused, records without a value, a capped sample).

It never raises and never writes. It is advisory input to the plan; Core still
authorizes and executes every step.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

DEFAULT_SAMPLE_LIMIT = 20
DEFAULT_TIME_BUDGET_S = 8.0
MAX_CITED_RECORDS = 10

# (action, params) -> {"success": bool, "data": Any, "error": str | None}
ListReader = Callable[[str, dict[str, Any]], dict[str, Any]]


def census_action(source_system: str, record_type: str) -> str | None:
    """The source system's catalog list read for this record type, if it has one."""
    from app.connectors.action_catalog.registry import get_action_spec

    system = str(source_system or "").strip().lower()
    rtype = str(record_type or "").strip().lower()
    if not system or not rtype:
        return None
    for candidate in (f"{system}.{rtype}s.list", f"{system}.{rtype}.list"):
        spec = get_action_spec(candidate)
        if spec is not None and str(getattr(spec, "kind", "")) == "read":
            return candidate
    return None


def _require_planning_context(client: Any, org_id: str, context: Any):
    """Reuse the authenticated Core context; never invent an actor or environment."""
    from app.services.tool_types import ToolContext

    if (not isinstance(context, ToolContext) or context.client is not client
            or not org_id or context.org_id != org_id or not str(context.actor_id or "").strip()
            or not str(context.environment_name or "").strip()):
        raise ValueError("Scoped planning read context required")
    return context


def _invoke_planning_read(ctx: Any, action: str, params: dict[str, Any]):
    """Non-F1 goes through Core too, but only when cataloged as a read."""
    from app.connectors.action_catalog.f1_read_slice import catalog_action_key
    from app.connectors.action_catalog.registry import get_action_spec
    from app.services.sealed_read_execution import invoke_compiled_read
    from app.services.tool_types import NormalizedResult

    spec = get_action_spec(catalog_action_key(action))
    if spec is None or spec.kind != "read":
        return NormalizedResult(success=False, action=action, error_code="PLANNING_READ_NOT_ALLOWED")
    from app.services.objective_execution_scope import active_environment_id

    expected = ctx.planning_environment_id
    if not expected or active_environment_id(ctx.client, ctx.org_id, ctx.environment_name) != expected:
        return NormalizedResult(success=False, action=action, error_code="PLANNING_WORKSPACE_CHANGED")
    return invoke_compiled_read(ctx, action, params)


def governed_list_reader(
    client: Any, org_id: str, settings: Any = None, *,
    planning_context: Any = None, batch_deadline: float | None = None,
) -> ListReader:
    """List reads through the canonical compiled-read path (audited, rate limited)."""
    ctx = _require_planning_context(client, org_id, planning_context)
    if batch_deadline is not None:
        from dataclasses import replace
        from app.services.planning_batch_scope import PlanningBatchScope

        ctx = replace(ctx, planning_batch_scope=PlanningBatchScope(
            ctx.org_id, ctx.actor_id, ctx.environment_name, ctx.planning_environment_id, batch_deadline,
        ))

    def read(action: str, params: dict[str, Any]) -> dict[str, Any]:
        result = _invoke_planning_read(ctx, action, params)
        return {
            "success": bool(result.success),
            "data": result.data if result.success else None,
            "connector": getattr(result, "connector_id", None),
            "verified_deals": getattr(result, "planning_verified_deals", None) if result.success else None,
            "error": None if result.success else "read refused",
        }

    return read


def governed_record_reader(client: Any, org_id: str, settings: Any = None, *, planning_context: Any = None, connector_id: str | None = None):
    """Per-record re-read on the measurement path, under the planning actor."""
    from app.services.play_outcome_measurement import read_params
    ctx = _require_planning_context(client, org_id, planning_context)

    def read(recipe: Any, record_id: str, windows: dict[str, Any]) -> dict[str, Any]:
        def exact_read(baseline: bool):
            params = read_params(recipe, record_id, windows, baseline=baseline)
            if connector_id:
                params = {**params, "connector_id": connector_id}
            result = _invoke_planning_read(ctx, recipe.read_action, params)
            if not result.success or (connector_id and getattr(result,"connector_id",None) != connector_id):
                return None
            return result

        current = exact_read(False)
        baseline = exact_read(True) if current is not None and recipe.baseline_read else None
        return {"current": current.data if current is not None else None,
                "connector": getattr(current,"connector_id",None),
                "baseline": baseline.data if baseline is not None else None}

    return read


def _rows(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("results", "records", "items", "data"):
        value = data.get(key)
        if isinstance(value, list):
            return [r for r in value if isinstance(r, dict)]
    return []


def _coverage_complete(data: Any, listed: int) -> bool | None:
    """Never treat an unbounded sample, more pages or contradictory totals as a census."""
    if not isinstance(data, dict) or type(listed) is not int or listed < 0:
        return None
    if data.get("truncated") is True or data.get("has_more") is True or data.get("hasMore") is True:
        return False
    if data.get("next") or data.get("next_cursor") or data.get("nextCursor"):
        return False
    paging = data.get("paging")
    if paging is not None:
        if not isinstance(paging, dict):
            return None
        if paging.get("next"):
            return False
    coverage = data.get("coverage")
    if coverage is not None and not isinstance(coverage, dict):
        return None
    coverage = coverage or {}
    if coverage.get("truncated") is True or coverage.get("complete") is False:
        return False
    total = data.get("total")
    if total is not None:
        if type(total) is not int or total < 0:
            return None
        if total != listed:
            return False
    if "complete" in coverage and type(coverage["complete"]) is not bool:
        return None
    if any(key in data and type(data[key]) is not bool for key in ("truncated", "has_more", "hasMore")):
        return None
    if "truncated" in coverage and type(coverage["truncated"]) is not bool:
        return None
    return True if coverage.get("complete") is True or total == listed else None


def _expand_incomplete_native_sample(action, read, first, limit, *, deadline):
    """Ask Core for one bounded larger read from the same resolved connector.

    Never follow a caller-supplied cursor. Do not use an incomplete or
    inconsistent replacement as stronger evidence than the first sample.
    """
    from app.connectors.action_catalog.registry import get_action_spec

    connector = first.get("connector")
    if not isinstance(connector, str) or not connector or time.monotonic() >= deadline:
        return first, limit
    payload = first.get("data")
    original_rows = _rows(payload)
    if not original_rows or _coverage_complete(payload, len(original_rows)) is not False:
        return first, limit
    action_spec = get_action_spec(action)
    constraints = getattr(action_spec, "provider_constraints", None)
    if not isinstance(constraints, dict):
        return first, limit
    declared_cap = constraints.get("limit_max")
    if type(declared_cap) is not int:
        return first, limit
    expanded_limit = min(declared_cap, 100)
    if expanded_limit <= limit:
        return first, limit
    try:
        candidate = read(action, {"limit": expanded_limit, "connector_id": connector})
    except Exception:  # Preserve the usable original sample if the second read fails.
        return first, limit
    if (time.monotonic() >= deadline or not isinstance(candidate, dict)
            or candidate.get("success") is not True or candidate.get("connector") != connector):
        return first, limit
    replacement = _rows(candidate.get("data"))
    if (not len(original_rows) <= len(replacement) <= expanded_limit
            or _coverage_complete(candidate.get("data"), len(replacement)) is not True):
        return first, limit
    return candidate, expanded_limit


def _record_ids(rows: list[dict[str, Any]], fields: list[str], limit: int) -> list[str]:
    from app.services.play_outcome_measurement import _ids_at

    seen: list[str] = []
    for row in rows:
        for path in fields or ["id"]:
            ids = _ids_at(row, path)
            if ids:
                if ids[0] not in seen:
                    seen.append(ids[0])
                break
        if len(seen) >= limit:
            break
    return seen


def _choose_recipe(definition: dict[str, Any], metric_key: str, connected: list[str] | None) -> tuple[str | None, Any]:
    """The metric's recipe on a connected system: its default first, then any other that counts it.

    A metric can be counted from more than one system of record (one recipe per
    system). Choosing among them by what the org has connected keeps planning
    connector-neutral instead of tied to the default provider.
    """
    from app.outcome_packs.registry import get_recipe, verification_recipes

    default_key = definition.get("verification_recipe")
    candidates: list[tuple[str, Any]] = []
    found = get_recipe(str(default_key)) if default_key else None
    if found:
        candidates.append((str(default_key), found[1]))
    seen = {key for key, _ in candidates}
    for item in verification_recipes():
        recipe = item[1]
        if recipe.key in seen or not any(c.metric_key == metric_key for c in recipe.contributions):
            continue
        seen.add(recipe.key)
        candidates.append((recipe.key, recipe))
    if not candidates:
        return None, None
    if connected is not None:
        live = set(connected)
        for key, recipe in candidates:
            if recipe.source_system in live:
                return key, recipe
    return candidates[0]


def _failed_by_sibling(recipe: Any, contribution: Any, record: dict[str, Any]) -> bool:
    from app.outcome_packs.predicates import evaluate_predicate

    for other in recipe.contributions:
        if other is contribution or other.fail_when is None:
            continue
        try:
            if evaluate_predicate(other.fail_when, record):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _packet(source: dict[str, Any], status: str, *, unknowns: list[str], coverage: dict[str, Any] | None = None,
            facts: list[dict[str, Any]] | None = None, estimates: list[dict[str, Any]] | None = None,
            records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "source": source,
        "status": status,
        "coverage": coverage or {"listed": 0, "read": 0, "complete": None},
        "facts": facts or [],
        "estimates": estimates or [],
        "unknowns": unknowns,
        "records": records or [],
    }


def source_evidence(
    client: Any,
    org_id: str,
    metric_key: str | None,
    *,
    connected: list[str] | None = None,
    settings: Any = None,
    planning_context: Any = None,
    list_reader: ListReader | None = None,
    record_reader: Any = None,
    sample_limit: int = DEFAULT_SAMPLE_LIMIT,
    time_budget_s: float = DEFAULT_TIME_BUDGET_S,
    now: datetime | None = None,
    proposal_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read the metric's system of record and return a cited evidence packet. Never raises."""
    try:
        return _source_evidence(
            client, org_id, metric_key, connected=connected, settings=settings, list_reader=list_reader,
            record_reader=record_reader, planning_context=planning_context, sample_limit=sample_limit, time_budget_s=time_budget_s, now=now,
            proposal_contract=proposal_contract,
        )
    except Exception:  # noqa: BLE001
        logger.warning("objective_source_evidence_failed")
        return _packet({"metricKey": metric_key}, "error", unknowns=["The source system could not be read for this plan."])


def _supports_governed_deal_batch(action: str, recipe: Any) -> bool:
    """Only reuse a batch where the registered read needs normalized deal evidence."""
    return (action == "hubspot.deals.list"
            and recipe.read_action == "hubspot.deals.get"
            and recipe.record_id_param == "deal_id"
            and recipe.verification_method == "crm_deal_stage_reread"
            and recipe.read_params == {"include_evidence": True}
            and not recipe.baseline_read)


def _batch_catalog_limit(action: str) -> int | None:
    from app.connectors.action_catalog.registry import get_action_spec

    constraints = getattr(get_action_spec(action), "provider_constraints", None)
    cap = constraints.get("limit_max") if isinstance(constraints, dict) else None
    return min(cap, 100) if type(cap) is int and cap > 1 else None


def _batch_evidence_reader(listed: dict[str, Any], ids: list[str]):
    connector = listed.get("connector")
    observations = listed.get("verified_deals")
    if (not isinstance(connector, str) or not connector or not ids
            or not isinstance(observations,dict) or observations.keys() != set(ids)
            or any(not isinstance(v,dict) or v.get("system") != "hubspot"
                   or v.get("record_type") != "deal" or v.get("record_id") != k
                   for k,v in observations.items())):
        return None
    def read(_recipe, record_id, _windows):
        evidence = observations.get(record_id)
        return {"current": {"evidence":evidence} if evidence is not None else None,
                "baseline": None, "connector": connector}
    return read


def _source_evidence(
    client: Any,
    org_id: str,
    metric_key: str | None,
    *,
    connected: list[str] | None,
    settings: Any,
    planning_context: Any,
    list_reader: ListReader | None,
    record_reader: Any,
    sample_limit: int,
    time_budget_s: float,
    now: datetime | None,
    proposal_contract: dict[str, Any] | None,
) -> dict[str, Any]:
    from app.outcome_packs.registry import metric_definition
    from app.outcome_packs.predicates import evaluate_value
    from app.services.play_outcome_measurement import evaluate_contribution, measurement_windows

    definition = metric_definition(str(metric_key or "")) if metric_key else None
    if not definition:
        return _packet({"metricKey": metric_key}, "unavailable", unknowns=["No supported metric was chosen, so there is no system of record to read."])
    recipe_key, recipe = _choose_recipe(definition, str(metric_key), connected)
    contribution = next((c for c in (recipe.contributions if recipe else []) if c.metric_key == metric_key), None)
    source = {
        "metricKey": metric_key,
        "system": (recipe.source_system if recipe else definition.get("source_system")),
        "recordType": (recipe.record_type if recipe else definition.get("source_record_type")),
        "recipe": recipe_key,
    }
    if recipe is None or contribution is None:
        return _packet(source, "unavailable", unknowns=[
            "This metric has no verification recipe that counts it from source records, so the plan rests on Play results only."
        ])
    if connected is not None and recipe.source_system not in set(connected):
        return _packet(source, "not_connected", unknowns=[
            f"The system of record for {definition.get('label') or metric_key} is not connected, so current numbers are unknown."
        ])
    action = census_action(recipe.source_system, recipe.record_type)
    source.update({"listAction": action, "readAction": recipe.read_action})
    if action is None:
        return _packet(source, "unavailable", unknowns=[
            "The source system has no list read for this record type, so Gravitre cannot survey existing records."
        ])

    if list_reader is None or record_reader is None:
        try:
            _require_planning_context(client, org_id, planning_context)
        except ValueError:
            return _packet(source, "read_failed", unknowns=["No authorized planning read context was available."])
    deadline = time.monotonic() + time_budget_s
    native_list = list_reader is None
    batch_eligible = native_list and record_reader is None and _supports_governed_deal_batch(action, recipe)
    batch_limit = _batch_catalog_limit(action) if batch_eligible else None
    batch_enabled = batch_limit is not None
    list_reader = list_reader or governed_list_reader(
        client, org_id, settings, planning_context=planning_context,
        batch_deadline=deadline if batch_enabled else None,
    )
    # The native census uses one initial catalog-authorized read, not a
    # 20-row probe followed by another compile and token resolution.
    limit = batch_limit if batch_enabled else max(1, int(sample_limit))
    listed = list_reader(action, {"limit": limit})
    if not listed.get("success"):
        return _packet(source, "read_failed", unknowns=[
            f"The source system refused the survey read ({listed.get('error') or 'no reason given'}), so current numbers are unknown."
        ])
    if native_list and not batch_enabled:
        listed, limit = _expand_incomplete_native_sample(action,list_reader,listed,limit,deadline=deadline)
    rows = _rows(listed.get("data"))
    complete = _coverage_complete(listed.get("data"), len(rows))
    ids = _record_ids(rows, list(recipe.record_id_fields), limit)
    if not ids:
        return _packet(source, "empty", coverage={"listed": len(rows), "read": 0, "complete": complete}, unknowns=[
            "The source system returned no records, so there is no history to plan from."
        ])

    batch_reader = _batch_evidence_reader(listed, ids) if batch_enabled and complete is True else None
    # Keep the original governed fallback and deadline; never score from unseen list rows.
    record_reader = record_reader or batch_reader or governed_record_reader(
        client, org_id, settings, planning_context=planning_context, connector_id=listed.get("connector"))
    now = now or datetime.now(UTC)
    windows = measurement_windows(now - timedelta(days=recipe.measure_window_days), now, recipe)
    direction = str(definition.get("direction") or "increase")
    scored: list[dict[str, Any]] = []
    observations = []
    unread: list[str] = []
    budget_hit = False
    for record_id in ids:
        if time.monotonic() >= deadline:
            budget_hit = True
            break
        try:
            record = record_reader(recipe, record_id, windows)
        except Exception:  # noqa: BLE001
            logger.debug("objective_source_record_read_failed")
            record = {"current": None, "baseline": None}
        if time.monotonic() >= deadline:
            budget_hit = True
            break
        if (not isinstance(record, dict) or record.get("current") is None
                or native_list and listed.get("connector") and record.get("connector") != listed["connector"]):
            unread.append(record_id)
            continue
        decision = evaluate_contribution(contribution, record, direction=direction)
        outcome, reason, potential = decision.decision, decision.reason, None
        if outcome == "undecided" and _failed_by_sibling(recipe, contribution, record):
            # The metric's own rule has no failure condition, but the recipe marks this
            # record as failed (e.g. closed the wrong way), so it can no longer count.
            outcome, reason = "failure", "another rule in this recipe marks the record as failed"
        elif outcome == "undecided":
            potential = evaluate_value(contribution.value, record) if contribution.value.field else None
        if planning_context is not None:
            current = record["current"]
            evidence = current.get("evidence") if isinstance(current, dict) else None
            observations.append({
                "record":record_id, "connector":record.get("connector"), "evidence":evidence if isinstance(evidence,dict) else {},
                "decision":outcome, "value":decision.value,
            })
        scored.append({
            "recordId": record_id,
            "decision": outcome,
            "value": decision.value if decision.decision in {"success", "failure"} else None,
            "potential": potential,
            "currency": decision.currency,
            "reason": reason,
        })

    success = [r for r in scored if r["decision"] == "success"]
    failure = [r for r in scored if r["decision"] == "failure"]
    pending = [r for r in scored if r["decision"] == "undecided"]
    label = str(definition.get("label") or metric_key)
    unit = definition.get("unit")
    currencies = sorted({r["currency"] for r in success if r.get("currency")})

    def cite(rows_: list[dict[str, Any]]) -> list[str]:
        return [r["recordId"] for r in rows_][:MAX_CITED_RECORDS]

    facts: list[dict[str, Any]] = [
        {"claim": f"{len(scored)} source records read", "value": len(scored), "recordIds": cite(scored)},
        {"claim": f"{len(success)} records already count toward {label}", "value": len(success), "recordIds": cite(success)},
        {"claim": f"{len(failure)} records met the recipe's failure condition", "value": len(failure), "recordIds": cite(failure)},
        {"claim": f"{len(pending)} records have not met the success condition yet", "value": len(pending), "recordIds": cite(pending)},
    ]
    if success and contribution.value.field:
        total = sum(float(r["value"] or 0) for r in success)
        facts.append({
            "claim": f"{label} on the records read",
            "value": round(total, 2),
            "unit": unit,
            "currency": currencies[0] if len(currencies) == 1 else None,
            "recordIds": cite(success),
        })

    estimates: list[dict[str, Any]] = []
    decided = len(success) + len(failure)
    if decided:
        estimates.append({
            "claim": "Share of decided records that counted",
            "value": round(len(success) / decided, 3),
            "method": "successes / (successes + failures) over the records read; not a forecast",
            "basis": {"decided": decided, "read": len(scored)},
        })
    open_value = [r for r in pending if isinstance(r.get("potential"), (int, float))]
    if open_value:
        estimates.append({
            "claim": f"Value on records that would count toward {label} if they meet the success condition",
            "value": round(sum(float(r["potential"]) for r in open_value), 2),
            "unit": unit,
            "method": "sum of the recipe's value field on records not yet counted; an upper bound, not a forecast",
            "basis": {"records": len(open_value)},
        })

    unknowns: list[str] = []
    if unread:
        unknowns.append(f"{len(unread)} listed records could not be re-read.")
    missing_value = [r for r in pending if contribution.value.field and r.get("potential") is None]
    if missing_value:
        unknowns.append(f"{len(missing_value)} records have no value in the field this metric counts.")
    if len(currencies) > 1:
        unknowns.append("Records use more than one currency, so the total is not comparable across them.")
    if budget_hit or len(ids) < len(rows) or complete is not True:
        unknowns.append("Only a sample of records was read, so totals describe that sample, not every record.")
    unknowns.append("The survey read is not limited to a date range, so it shows current state rather than a trend.")
    if not decided:
        unknowns.append("No record has been decided yet, so there is no conversion history to compare against.")

    packet = _packet(
        source,
        "ok",
        coverage={
            "listed": len(rows),
            "read": len(scored),
            "sampleLimit": limit,
            **({"verifiedReadMode": "native_batch"} if batch_reader is not None else {}),
            "complete": bool(complete) and not budget_hit and len(ids) >= len(rows) and not unread,
        },
        facts=facts,
        estimates=estimates,
        unknowns=unknowns,
        records=scored[:MAX_CITED_RECORDS],
    )

    if planning_context is not None:
        from app.services.objective_execution_scope import active_environment_id
        from app.services.objective_recommendation_evidence import verified_findings
        from app.services.objective_observed_baseline import verified_baseline_proposal

        context = _require_planning_context(client, org_id, planning_context)
        expected = context.planning_environment_id
        if not expected or active_environment_id(client, org_id, context.environment_name) != expected:
            return _packet(source, "read_failed", unknowns=["The planning workspace changed during source reads."])
        finding = verified_findings(source, observations, complete=packet["coverage"]["complete"], connector=listed.get("connector"))
        if finding is not None:
            packet["verifiedFindings"] = finding
        if finding is not None and batch_enabled:
            from app.services.objective_closed_record_windows import ClosedRecordShape, compare_closed_records

            compared = compare_closed_records(
                observations, complete=packet["coverage"]["complete"], scope=f"{org_id}/{expected}",
                system=source["system"], connector=listed.get("connector"), record_type=source["recordType"],
                as_of=now.astimezone(UTC).date(),
                shape=ClosedRecordShape("stage_outcome","closedate","amount","currency","won","lost","open"),
                days=30,
            )
            if compared:
                packet["closedRecordComparisons"] = compared
            from app.services.objective_open_record_recency import verified_open_record_recency

            recency = verified_open_record_recency(
                observations, complete=packet["coverage"]["complete"], system=source["system"],
                connector=listed.get("connector"), record_type=source["recordType"],
                as_of=now.astimezone(UTC).date(), idle_days=30,
            )
            if recency is not None:
                packet["openRecordRecency"] = recency
            if batch_reader is not None:
                from dataclasses import replace
                from app.services.objective_qualified_contact_trend import contact_census_window, qualified_contact_filter
                from app.services.planning_batch_scope import PlanningBatchScope

                contact_action = "hubspot.contacts.search"
                pinned = listed.get("connector")
                contact_limit = _batch_catalog_limit(contact_action)
                window = contact_census_window(now.astimezone(UTC).date(),30)
                if pinned and contact_limit and window and time.monotonic() < deadline:
                    scoped = replace(
                        context, preflight_result=None,
                        planning_batch_scope=PlanningBatchScope(
                            context.org_id,context.actor_id,context.environment_name,expected,deadline,
                        ),
                        planning_contact_census=(window,pinned),
                    )
                    try:
                        extra = _invoke_planning_read(scoped,contact_action,{
                            "limit": contact_limit, "connector_id":pinned,
                            "filter_groups":qualified_contact_filter(window),
                        })
                    except Exception:  # A failed supplemental read cannot discredit scoped deal evidence.
                        extra = None
                    if active_environment_id(client,org_id,context.environment_name) != expected:
                        return _packet(source,"read_failed",unknowns=["The planning workspace changed during source reads."])
                    if (time.monotonic()<deadline and extra is not None and extra.success
                            and extra.connector_id==pinned and extra.planning_contact_trend is not None):
                        packet["qualifiedContactTrend"] = extra.planning_contact_trend
        if proposal_contract is not None:
            packet["targetProposal"] = verified_baseline_proposal(
                source=source, observations=observations, complete=packet["coverage"]["complete"],
                scope=f"{org_id}/{expected}", connector=listed.get("connector"),
                contract=proposal_contract, as_of=now.astimezone(UTC).date(),
            )
    return packet


def evidence_lines(packet: dict[str, Any] | None) -> list[str]:
    """Plain-language lines for the brief: facts first, then estimates, then unknowns."""
    if not isinstance(packet, dict):
        return []
    lines: list[str] = []
    if packet.get("status") == "ok":
        facts = packet.get("facts") or []
        bits = [f["claim"] if "records" in str(f.get("claim")) else f"{f['claim']}: {f['value']:,}" for f in facts[:5]]
        if bits:
            lines.append("What I found in your system of record: " + "; ".join(bits) + ".")
        for est in (packet.get("estimates") or [])[:2]:
            lines.append(f"Estimate: {est['claim']}: {est['value']:,} ({est['method']}).")
    for unknown in (packet.get("unknowns") or [])[:2]:
        lines.append(f"Unknown: {unknown}")
    return lines
