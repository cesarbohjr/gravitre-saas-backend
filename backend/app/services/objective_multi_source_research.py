"""Bounded reuse of canonical persisted diagnostic evidence, never another execution path."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.objective_research_confirmation import valid_id
from app.services.objective_research_evidence import qualification_enabled, _digest
from app.services.objective_target_window import source_record_day

MAX_RUNS = 20


def _unknown(reason: str) -> dict:
    return {"status": "unknown", "reason": reason, "numericTargetAdjusted": False,
            "executionAuthorized": False, "causalAttribution": "not_established"}


def select_diagnostic_runs(rows: Any, *, org: str, workspace: str, environment: str,
                           now: datetime) -> dict[str, str]:
    """Choose the freshest candidate of each registered shape from a bounded scan."""
    if not isinstance(rows, list) or len(rows) > MAX_RUNS or now.utcoffset() is None:
        return {}
    candidates = []
    for row in rows:
        if (not isinstance(row, dict) or row.get("org_id") != org or row.get("environment_id") != workspace
                or row.get("environment") != environment or row.get("run_type") != "execute"
                or row.get("status") != "completed" or not valid_id(row.get("id"))):
            continue
        try:
            stamp = datetime.fromisoformat(str(row.get("completed_at")).replace("Z", "+00:00"))
            if stamp.utcoffset() is None or not now - timedelta(days=7) <= stamp <= now:
                continue
        except (ValueError, TypeError):
            continue
        snapshot = row.get("definition_snapshot")
        steps = snapshot.get("steps") if isinstance(snapshot, dict) else None
        if not isinstance(steps, list) or not 1 <= len(steps) <= 3:
            continue
        actions = []
        for step in steps:
            config = step.get("config") if isinstance(step, dict) and step.get("type") == "invoke_tool" else None
            if not isinstance(config, dict) or not isinstance(config.get("action"), str):
                break
            actions.append(config["action"])
        if len(actions) != len(steps):
            continue
        source = None
        if actions == ["analytics.reports.run"]:
            source = "analytics"
        elif all(action in {"hubspot.deals.search", "hubspot.contacts.search"} for action in actions):
            source = "crm"
        if source:
            candidates.append((stamp, row["id"], source))
    selected = {}
    for _, rid, source in sorted(candidates, reverse=True):
        selected.setdefault(source, rid)
    return selected


def reconcile_context(assessment: Any, *, org: str, workspace: str, environment: str,
                      runs: dict, proposal: dict) -> dict:
    """Separate source context, never invent a cross-source funnel or revenue target."""
    if (not isinstance(assessment, dict) or assessment.get("org_id") != org
            or assessment.get("environment") != environment or assessment.get("source_runs") != runs
            or proposal.get("environmentId") != workspace or proposal.get("status") != "proposal"
            or len(runs) != 2 or runs.get("crm") == runs.get("analytics")):
        return _unknown("research_context_scope_unavailable")
    evidence = assessment.get("evidence")
    if not isinstance(evidence, list) or len(evidence) > 20:
        return _unknown("research_context_evidence_unavailable")
    crm, analytics = [], []
    for item in evidence:
        if not isinstance(item, dict):
            return _unknown("research_context_evidence_unavailable")
        if (item.get("source") == "hubspot" and item.get("run_id") == runs.get("crm")
                and item.get("metric") == "deals_record_count"
                and item.get("scope") == "complete_persisted_deal_census"
                and type(item.get("value")) is int and item["value"] >= 0
                and source_record_day(item.get("observed_at")) is not None):
            crm.append({"metric": "deals_record_count", "value": item["value"],
                        "observedAt": item.get("observed_at")})
        elif (item.get("source") == "google_analytics" and item.get("run_id") == runs.get("analytics")
                and item.get("scope") == "daily_rows_no_cross_system_attribution"
                and item.get("metric") in {"sessions", "activeUsers", "totalUsers", "eventCount", "keyEvents"}
                and type(item.get("rows_observed")) is int and item["rows_observed"] > 0):
            window = item.get("date_range")
            if not isinstance(window, dict):
                return _unknown("research_context_evidence_unavailable")
            start, end = source_record_day(window.get("start")), source_record_day(window.get("end"))
            if not start or not end or start > end:
                return _unknown("research_context_evidence_unavailable")
            analytics.append({"metric": item["metric"], "observedDays": item["rows_observed"],
                              "window": {"start": str(start), "end": str(end)}})
        else:
            return _unknown("research_context_evidence_unavailable")
    # Multiple counts may be filtered/different scopes. Never choose or sum one.
    if len(crm) != 1 or len(analytics) != 1:
        return _unknown("distinct_unambiguous_source_context_required")
    evidence_context = {"crm": crm[0], "analytics": analytics[0]}
    return {"status": "observational_context", "sourceRuns": dict(runs), "sources": evidence_context,
            "environmentId": workspace, "confidence": "observational_only",
            "contextFingerprint": _digest([org, workspace, runs, evidence_context]),
            "targetEvidenceFingerprint": proposal.get("evidenceFingerprint"),
            "numericTargetAdjusted": False, "executionAuthorized": False, "causalAttribution": "not_established",
            "crossSourceConversionRate": None, "attributedRevenue": None}


def discover_research_context(client: Any, settings: Any, *, org: str, environment: str,
                              actor: str, proposal: dict, now: datetime) -> dict:
    workspace = proposal.get("environmentId")
    if not qualification_enabled(settings, org, workspace, environment):
        return _unknown("research_context_not_admitted")
    try:
        from app.services.objective_execution_scope import active_environment_id
        from app.services.objective_continuation import current_execution_role
        from app.services.cross_source_opportunity_service import assess_cross_source_opportunities

        def allowed():
            return active_environment_id(client, org, environment) == workspace and current_execution_role(client, org, actor)

        if not valid_id(actor) or not allowed():
            return _unknown("research_context_scope_unavailable")
        rows = (client.table("workflow_runs").select("id,org_id,environment,environment_id,run_type,status,completed_at,definition_snapshot")
                .eq("org_id", org).eq("environment", environment).eq("environment_id", workspace)
                .eq("run_type", "execute").eq("status", "completed")
                .gte("completed_at", (now - timedelta(days=7)).isoformat()).lte("completed_at", now.isoformat())
                .order("completed_at", desc=True).order("id", desc=True).limit(MAX_RUNS).execute().data)
        selected = select_diagnostic_runs(rows, org=org, workspace=workspace, environment=environment, now=now)
        if len(selected) != 2 or not allowed():
            return _unknown("recent_cross_source_runs_unavailable")
        result = assess_cross_source_opportunities(client=client, org_id=org, environment_name=environment,
            crm_run_id=selected["crm"], analytics_run_id=selected["analytics"], as_of=now.astimezone(timezone.utc),
            installed_plays=[], workflow_bindings={})
        observed = (client.table("workflow_runs").select("id").eq("org_id", org)
                    .eq("environment", environment).eq("environment_id", workspace)
                    .eq("run_type", "execute").eq("status", "completed")
                    .in_("id", list(selected.values())).limit(2).execute().data or [])
        if not allowed() or {r.get("id") for r in observed if isinstance(r, dict)} != set(selected.values()):
            return _unknown("research_context_scope_changed")
        return reconcile_context(result, org=org, workspace=workspace, environment=environment,
                                 runs=selected, proposal=proposal)
    except Exception:
        return _unknown("research_context_unavailable")
