"""Qualification-only research through Core's existing audited read path."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta, time
from time import monotonic
from typing import Any, Callable

from app.services.objective_research_evidence import (
    MAX_RECORDS, Observation, _unknown, qualification_enabled, complete_census, recovery_proposal,
)


def _bounded_won_search(read, contract: dict, now: datetime) -> list[dict] | None:
    """Recover a complete provider-filtered cohort, never a truncated estimate.

    Only invoked after an explicit, internally consistent full-account cap.
    Dates are UTC, and the provider's won marker is independently verified by
    the stage recipe on every returned record. Missing/future won dates refuse.
    """
    from app.services.objective_target_window import source_record_day

    window = (contract.get("target") or {}).get("window") or {}
    start, end = source_record_day(window.get("start")), source_record_day(window.get("end"))
    today = now.astimezone(timezone.utc).date()
    if (window.get("kind") != "dated" or window.get("timezone") != "UTC"
            or start is None or end is None or str(start) != window.get("start")
            or str(end) != window.get("end") or not today <= start <= end):
        return None
    span = (end - start).days + 1
    if span > 366:
        return None
    lower = today - timedelta(days=span * 2)
    tomorrow = today + timedelta(days=1)

    def epoch(day):
        return str(int(datetime.combine(day, time.min, timezone.utc).timestamp() * 1000))

    won = {"propertyName": "hs_is_closed_won", "operator": "EQ", "value": "true"}
    def search(*groups):
        return complete_census(read("hubspot.deals.search", {
            "limit": MAX_RECORDS, "max_records": MAX_RECORDS,
            "properties": ["closedate", "hs_is_closed_won"],
            "filter_groups": [{"filters": [won, *filters]} for filters in groups],
        }))

    invalid = search([{"propertyName": "closedate", "operator": "NOT_HAS_PROPERTY"}],
                     [{"propertyName": "closedate", "operator": "GTE", "value": epoch(tomorrow)}])
    if invalid != []:
        return None
    rows = search([{"propertyName": "closedate", "operator": "GTE", "value": epoch(lower)},
                   {"propertyName": "closedate", "operator": "LT", "value": epoch(today)}])
    if rows is None:
        return None
    for row in rows:
        props = row.get("properties")
        if not isinstance(props, dict) or (props.get("hs_is_closed_won") != "true" and props.get("hs_is_closed_won") is not True):
            return None
        day = source_record_day(props.get("closedate"))
        if day is None or not lower <= day < today:
            return None
    return rows


def _explicit_census_cap(data: Any) -> bool:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return False
    coverage = data.get("coverage")
    ids = [str(row["id"]) for row in data["results"] if isinstance(row, dict)
           and type(row.get("id")) in (str, int) and str(row["id"])]
    return (len(ids) == len(set(ids)) == MAX_RECORDS and isinstance(coverage, dict) and data.get("truncated") is True
            and coverage.get("complete") is False
            and type(data.get("total")) is int and data["total"] > MAX_RECORDS
            and len(data["results"]) == MAX_RECORDS
            and type(coverage.get("returned")) is int and coverage["returned"] == MAX_RECORDS
            and type(coverage.get("total_reported")) is int and coverage["total_reported"] == data["total"])


def research_objective(client: Any, org: str, contract: dict, environment: str,
                       settings: Any, actor_id: str | None, *, now: datetime,
                       authorization_check: Callable[[], bool] | None = None) -> dict | None:
    # Do not even look up connectors unless this scope has been explicitly enabled.
    if (getattr(settings, "objective_source_research_qualification_enabled", False) is not True
            or not qualification_enabled(settings, org, getattr(settings, "objective_source_research_environment_id", None), environment)):
        return None
    from app.services.objective_execution_scope import active_environment_id
    from app.services.objective_continuation import current_execution_role
    from app.services.sealed_read_execution import attributable_read_actor_id, invoke_compiled_read
    from app.services.tool_types import ToolContext
    from app.services.approved_measurement_source import connector_account, observed_read_source
    from app.connectors.repository import get_connector, ACTIVE_CONNECTOR_STATUSES
    from app.connectors.action_catalog.registry import get_action_spec
    from app.outcome_packs.registry import get_recipe
    from app.services.play_outcome_measurement import evaluate_contribution, measurement_windows, read_params

    try:
        workspace = active_environment_id(client, org, environment)
        actor = attributable_read_actor_id(actor_id)
        if not workspace or not qualification_enabled(settings, org, workspace, environment) or not actor:
            return None
        if not current_execution_role(client, org, actor):
            return None
        if authorization_check is not None and not authorization_check():
            return _unknown("research_scope_changed")
        target = contract.get("target") or {}
        if (contract.get("metricKey") != "won_revenue" or contract.get("constraints")
                or target.get("value") is not None or target.get("requested") is not None or target.get("relative") or not target.get("window")
                or contract.get("definitionSource") != "platform"
                or contract.get("environmentId") not in (None, workspace)
                or (contract.get("baseline") or {}).get("environmentId") not in (None, workspace)):
            return None
        found = get_recipe(contract.get("verificationRecipe") or "")
        if not found:
            return _unknown("source_recipe_unavailable")
        recipe = found[1]
        contributions = [c for c in recipe.contributions if c.metric_key == contract["metricKey"]]
        # HubSpot's normalized evidence is currently the only account-attested
        # closed-deal shape. Other sources fail closed until registered/proven.
        if (recipe.key != "crm-deal-progress" or recipe.source_system != contract.get("sourceSystem")
                or len(contributions) != 1 or recipe.baseline_read):
            return _unknown("dated_source_shape_unqualified")
        contribution = contributions[0]
        list_action = f"{recipe.source_system}.{recipe.record_type}s.list"
        for action in (list_action, recipe.read_action):
            spec = get_action_spec(action)
            if spec is None or spec.kind != "read" or spec.requires_approval or spec.destructive:
                return _unknown("catalog_read_not_admitted")
        # Resolve exactly one connector in the actual environment, not an
        # environment-fallback helper or caller-selected arbitrary account.
        connectors = (client.table("connectors").select("id,org_id,type,environment,status,config")
                      .eq("org_id", org).eq("environment", environment).eq("type", recipe.source_system)
                      .in_("status", sorted(ACTIVE_CONNECTOR_STATUSES)).is_("deleted_at", "null")
                      .limit(2).execute().data or [])
        if len(connectors) != 1:
            return _unknown("unique_source_connector_required")
        connector = connectors[0]
        cid, account = connector.get("id"), connector_account(connector)
        if not cid or not account:
            return _unknown("source_account_unverified")
        if connector.get("org_id") != org or connector.get("environment") != environment:
            return _unknown("source_scope_unverified")

        def still_authorized():
            row = get_connector(client, org, cid, environment_name=environment)
            return bool((authorization_check is None or authorization_check())
                        and active_environment_id(client, org, environment) == workspace
                        and current_execution_role(client, org, actor)
                        and row and row.get("id") == cid and row.get("environment") == environment and row.get("org_id") == org
                        and row.get("type") == recipe.source_system and row.get("status") in ACTIVE_CONNECTOR_STATUSES
                        and connector_account(row) == account)

        started = monotonic()
        deadline = started + 8
        read_failure = None
        read_count = 0
        ctx = ToolContext(settings=settings, client=client, org_id=org, actor_id=actor,
                          environment_name=environment, connector_id=cid, connector_timeout_seconds=3)

        def read(action, params):
            nonlocal read_failure, read_count
            # One capped list, four filtered searches and at most MAX_RECORDS
            # independent record reads. The deadline never permits extra calls.
            if read_count >= 1 + 4 + MAX_RECORDS:
                read_failure = "source_census_call_budget_exceeded"
                return None
            if monotonic() >= deadline:
                read_failure = "source_research_deadline_exceeded"
                return None
            if not still_authorized():
                read_failure = "research_scope_changed"
                return None
            if monotonic() >= deadline:
                read_failure = "source_research_deadline_exceeded"
                return None
            read_count += 1
            result = invoke_compiled_read(ctx, action, {**params, "connector_id": cid})
            if monotonic() >= deadline:
                read_failure = "source_research_deadline_exceeded"
                return None
            if not still_authorized():
                read_failure = "research_scope_changed"
                return None
            if monotonic() >= deadline:
                read_failure = "source_research_deadline_exceeded"
                return None
            if not result.success or result.connector_id != cid:
                read_failure = "source_record_read_failed"
                return None
            return result.data

        raw = read(list_action, {"limit": MAX_RECORDS, "max_records": MAX_RECORDS})
        listed = complete_census(raw)
        filtered = False
        if listed is None and _explicit_census_cap(raw):
            # Exact cap proof admits only the two scoped discovery searches.
            # Do not borrow time for ordinary failed connector reads.
            deadline = started + 16
            search_spec = get_action_spec("hubspot.deals.search")
            if search_spec is None or search_spec.kind != "read" or search_spec.requires_approval or search_spec.destructive:
                return _unknown("catalog_read_not_admitted")
            listed = _bounded_won_search(read, contract, now)
            filtered = True
            if listed:
                # Core's shared connector admission enforces its own rate limit;
                # a complete cohort needs one call per row and two stability
                # searches after discovery. Reserve a deterministic overall
                # budget proportional to the proven cohort, not a renewed
                # timeout per call. The absolute 75s ceiling is qualification
                # only and never waives connector/actor/tenant checks.
                deadline = started + min(75, 16 + 3 * (len(listed) + 2))
        if not listed:
            empty = listed == [] and not filtered and read_failure is None
            return _unknown("source_has_no_records" if empty else read_failure or "source_census_incomplete")
        ids = [str(r["id"]) for r in listed if type(r.get("id")) in (str, int) and str(r["id"])]
        if len(ids) != len(listed) or len(set(ids)) != len(ids):
            return _unknown("source_record_identity_unverified")
        observations = []
        windows = measurement_windows(now - timedelta(days=recipe.measure_window_days), now, recipe)
        for rid in ids:
            data = read(recipe.read_action, read_params(recipe, rid, windows, baseline=False))
            if not isinstance(data, dict):
                return _unknown(read_failure or "source_record_read_failed")
            source = observed_read_source(client, org, connector_id=cid, record_type=recipe.record_type, data=data)
            if source != {"connector_id": cid, "environment": environment, "account": account, "record_id": rid}:
                return _unknown("record_or_account_scope_unverified")
            evidence = data.get("evidence")
            if (not isinstance(evidence, dict) or evidence.get("system") != recipe.source_system
                    or evidence.get("record_type") != recipe.record_type or str(evidence.get("record_id")) != rid):
                return _unknown("recipe_evidence_identity_unverified")
            decision = evaluate_contribution(contribution, {"current": data}, direction=contract["direction"])
            if filtered:
                from app.services.objective_target_window import source_record_day
                expected = source_record_day(next(row["properties"]["closedate"] for row in listed if str(row["id"]) == rid))
                if (evidence.get("stage_outcome") != "won"
                        or source_record_day(evidence.get("closedate")) != expected):
                    return _unknown("filtered_census_record_changed")
                if not decision.currency:
                    return _unknown("currency_or_amount_unverified")
                if decision.decision != "success" or source_record_day(decision.effective_date) != expected:
                    return _unknown("record_measurement_unverified")
            observations.append(Observation(rid, cid, account, evidence.get("stage_outcome"),
                                            decision.decision, decision.effective_date,
                                            decision.value, decision.currency))
        if filtered:
            # Confirm the filtered membership and dates were stable across the
            # independent reads; a changed cohort never establishes a target.
            final = _bounded_won_search(read, contract, now)
            if final is None or sorted(final, key=lambda row: str(row.get("id"))) != sorted(listed, key=lambda row: str(row.get("id"))):
                return _unknown(read_failure or "filtered_census_changed")
        if not still_authorized():
            return _unknown("research_scope_changed")
        if monotonic() >= deadline:
            return _unknown("source_research_deadline_exceeded")
        result = recovery_proposal(contract=contract, org=org, workspace=workspace, connector=cid,
                                   account=account, recipe=recipe.key, source=recipe.source_system,
                                   observations=observations, complete=True, as_of=now.astimezone(timezone.utc).date())
        if filtered:
            result["sourceCensusScope"] = "provider_won_marker_two_historical_windows"
        return result
    except Exception:
        # Unknown is safer than inventing a target on refused/incomplete reads.
        return _unknown("governed_source_read_unavailable")


