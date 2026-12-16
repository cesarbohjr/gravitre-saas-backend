"""Qualification-only research through Core's existing audited read path."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from time import monotonic
from typing import Any

from app.services.objective_research_evidence import (
    MAX_RECORDS, Observation, _unknown, qualification_enabled, complete_census, recovery_proposal,
)


def research_objective(client: Any, org: str, contract: dict, environment: str,
                       settings: Any, actor_id: str | None, *, now: datetime) -> dict | None:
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
            return bool(active_environment_id(client, org, environment) == workspace
                        and current_execution_role(client, org, actor)
                        and row and row.get("id") == cid and row.get("environment") == environment and row.get("org_id") == org
                        and row.get("type") == recipe.source_system and row.get("status") in ACTIVE_CONNECTOR_STATUSES
                        and connector_account(row) == account)

        deadline = monotonic() + 8
        ctx = ToolContext(settings=settings, client=client, org_id=org, actor_id=actor,
                          environment_name=environment, connector_id=cid, connector_timeout_seconds=3)

        def read(action, params):
            if monotonic() >= deadline or not still_authorized():
                return None
            result = invoke_compiled_read(ctx, action, {**params, "connector_id": cid})
            if monotonic() >= deadline or not still_authorized():
                return None
            return result.data if result.success and result.connector_id == cid else None

        listed = complete_census(read(list_action, {"limit": MAX_RECORDS, "max_records": MAX_RECORDS}))
        if not listed:
            return _unknown("source_census_incomplete")
        ids = [str(r["id"]) for r in listed if type(r.get("id")) in (str, int) and str(r["id"])]
        if len(ids) != len(listed) or len(set(ids)) != len(ids):
            return _unknown("source_record_identity_unverified")
        observations = []
        windows = measurement_windows(now - timedelta(days=recipe.measure_window_days), now, recipe)
        for rid in ids:
            data = read(recipe.read_action, read_params(recipe, rid, windows, baseline=False))
            if not isinstance(data, dict):
                return _unknown("source_record_read_failed")
            source = observed_read_source(client, org, connector_id=cid, record_type=recipe.record_type, data=data)
            if source != {"connector_id": cid, "environment": environment, "account": account, "record_id": rid}:
                return _unknown("record_or_account_scope_unverified")
            evidence = data.get("evidence")
            if (not isinstance(evidence, dict) or evidence.get("system") != recipe.source_system
                    or evidence.get("record_type") != recipe.record_type or str(evidence.get("record_id")) != rid):
                return _unknown("recipe_evidence_identity_unverified")
            decision = evaluate_contribution(contribution, {"current": data}, direction=contract["direction"])
            observations.append(Observation(rid, cid, account, evidence.get("stage_outcome"),
                                            decision.decision, decision.effective_date,
                                            decision.value, decision.currency))
        if not still_authorized():
            return _unknown("research_scope_changed")
        return recovery_proposal(contract=contract, org=org, workspace=workspace, connector=cid,
                                 account=account, recipe=recipe.key, source=recipe.source_system,
                                 observations=observations, complete=True, as_of=now.astimezone(timezone.utc).date())
    except Exception:
        # Unknown is safer than inventing a target on refused/incomplete reads.
        return _unknown("governed_source_read_unavailable")
