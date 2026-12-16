"""Collect read-only Goal evidence after Core claims an approved run."""
from __future__ import annotations

from typing import Any

from app.services.objective_qualification_scope import planning_read_context


def observe_approved_goal_research(client: Any, settings: Any, org_id: str, environment_name: str,
                                  run_id: str, reviewer_id: str, market_reader: Any) -> dict | None:
    """Use the shared planner with a current approval, consent and exact Goal revision.

    The original approved revision stays frozen. The observations are advisory
    evidence for the run that requested approval and grant no write authority.
    """
    if environment_name != "staging" or market_reader is None:
        return None
    from app.services.objective_capability_composer import load_objective, plan_objective
    from app.services.objective_continuation import read_continuation_consent
    from app.services.objective_execution_scope import objective_environment_id
    from app.services.objective_public_research import observe_market_context
    from app.workflows.audit import write_audit_event

    rows = (client.table("workflow_runs").select("id,environment_id,triggered_by,parameters")
            .eq("org_id", org_id).eq("id", run_id).eq("environment", environment_name)
            .eq("status", "running").eq("approval_status", "approved").eq("run_type", "execute")
            .limit(2).execute().data or [])
    if len(rows) != 1 or rows[0].get("triggered_by") == reviewer_id:
        return None
    review = (client.table("run_approvals").select("approver_id").eq("org_id", org_id).eq("run_id", run_id)
              .eq("approver_id", reviewer_id).eq("status", "approved").limit(2).execute().data or [])
    if len(review) != 1:
        return None
    run = rows[0]
    requester = run.get("triggered_by")
    context = planning_read_context(client, org_id, environment_name, settings, requester)
    env_id = run.get("environment_id")
    parameters = run.get("parameters") or {}
    if not context or env_id != context.planning_environment_id or parameters.get("_core_objective_environment") != env_id:
        return None
    binding = parameters.get("play") or {}
    objective_id, play_run_id, play_key = (binding.get(k) for k in ("objective_id", "run_id", "key"))
    if not all(isinstance(value, str) and value for value in (objective_id, play_run_id, play_key)):
        return None
    goal = load_objective(client, org_id, objective_id) or {}
    revision = (goal.get("plan") or {}).get("id")
    consent = read_continuation_consent(goal, environment_id=env_id)
    if (not revision or not consent or consent.get("actorId") != requester
            or objective_environment_id(client, org_id, environment_name, goal) != env_id):
        return None
    marker = {"objective_id": objective_id,
              "objective_execution": {"version": 1, "environment_id": env_id, "revision": revision}}
    linked = (client.table("play_runs").select("workflow_run_ids,metadata").eq("org_id", org_id)
              .eq("id", play_run_id).eq("play_key", play_key).eq("created_by", requester)
              .contains("metadata", marker).limit(2).execute().data or [])
    if (len(linked) != 1 or run_id not in (linked[0].get("workflow_run_ids") or [])
            or (linked[0].get("metadata") or {}).get("execution_authority") != "canonical_workflow_runtime"):
        return None

    contract = goal["success_metrics"]["contract"]
    target = contract.get("target") or {}
    brief = plan_objective(
        client, org_id, contract["statement"], metric_key=contract["metricKey"],
        target=target.get("requested") if target.get("relative") else target.get("value"),
        period=target.get("period"), target_window=target.get("window"), constraints=contract.get("constraints"),
        environment_name=environment_name, settings=settings, planning_context=context,
    )
    latest = load_objective(client, org_id, objective_id) or {}
    if (objective_environment_id(client, org_id, environment_name, latest) != env_id
            or (latest.get("plan") or {}).get("id") != revision
            or read_continuation_consent(latest, environment_id=env_id) != consent):
        return None
    evidence = {
        "objectiveId": objective_id, "revisionId": revision, "environmentId": env_id,
        "sourceGrounding": (brief.get("plan") or {}).get("sourceGrounding"),
        "targetProposal": brief.get("targetProposal"),
        "findingRecommendations": brief.get("findingRecommendations") or [],
        "recommendationEvidence": brief.get("recommendationEvidence"),
        "marketResearch": observe_market_context(contract, market_reader),
    }
    write_audit_event(client, org_id, reviewer_id, "objective.approved_research", "workflow_run", run_id, evidence)
    return evidence
